"""An `ldn.wlan` factory backed by the ESP32 radio, so `ldn.scan`, `ldn.connect` and
`ldn.create_network` run unchanged. LDN authentication frames (0x88B7) become interface events;
other frames go to an L2 port: a Linux TAP, a userspace IP stack, or a `MemoryPort` for tests.
"""

import _thread
import contextlib
import math
import os
import random
import struct
import sys
import threading
import time

import trio

from ldn import wlan

import pokeldn.ldn
from pokeldn.ldn import esp32, userspace_ip

ETH_P_LDN = 0x88B7
# A console still advertising refused one join (0xc9, 0x2) and took the next [docs/hardware_esp32.md].
JOIN_ATTEMPTS = 3
# ESP32-C3 Super Mini boards associate only at 8.5 dBm [docs/hardware_esp32.md, Transmit power].
LOW_TX_POWER = 34   # 0.25 dBm
BROADCAST = wlan.MACAddress("ff:ff:ff:ff:ff:ff")


def _random_mac() -> wlan.MACAddress:
    b = bytearray(random.randbytes(6))
    b[0] = (b[0] & 0xFC) | 0x02
    return wlan.MACAddress(bytes(b))


def _ethernet(target, source, protocol: int, payload: bytes) -> bytes:
    return esp32.mac_bytes(target) + esp32.mac_bytes(source) + struct.pack(">H", protocol) + payload


class MemoryPort:
    """An L2 port with no kernel behind it. Frames the radio delivers are read with `received`;
    frames written with `transmit` go to the radio. Addresses and neighbours are recorded."""

    def __init__(self, name: str, address: wlan.MACAddress):
        self._name = name
        self._address = address
        self._to_host_send, self._to_host_recv = trio.open_memory_channel(math.inf)
        self._to_air_send, self._to_air_recv = trio.open_memory_channel(math.inf)
        self.addresses: list[tuple[str, str]] = []
        self.neighbors: dict[str, wlan.MACAddress] = {}

    def name(self) -> str:
        return self._name

    def index(self) -> int:
        return 0

    def address(self) -> wlan.MACAddress:
        return self._address

    async def up(self) -> None:
        pass

    def disable_ipv6(self) -> None:
        pass

    async def update_link(self, address: wlan.MACAddress) -> None:
        self._address = address

    async def add_address(self, local: str, broadcast: str, prefix: int = 24) -> None:
        self.addresses.append((local, broadcast))

    async def add_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        self.neighbors[ipaddr] = macaddr

    async def remove_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        self.neighbors.pop(ipaddr, None)

    async def write(self, frame: bytes) -> None:
        self._to_host_send.send_nowait(frame)

    async def read(self) -> bytes:
        return await self._to_air_recv.receive()

    async def received(self) -> bytes:
        return await self._to_host_recv.receive()

    def transmit(self, frame: bytes) -> None:
        self._to_air_send.send_nowait(frame)


class _Router:
    """Carries the radio's reader-thread callbacks into trio channels, one per consumer."""

    def __init__(self, radio: esp32.Radio):
        self.radio = radio
        self._token = trio.lowlevel.current_trio_token()
        self.mgmt_send, self.mgmt = trio.open_memory_channel(math.inf)
        self.control_send, self.control = trio.open_memory_channel(math.inf)
        self.data_send, self.data = trio.open_memory_channel(math.inf)
        radio.subscribe(self._callback)

    def close(self) -> None:
        self.radio.unsubscribe(self._callback)

    def _callback(self, msg_type: int, payload: bytes) -> None:
        if msg_type == esp32.MSG_RX_MGMT:
            # A whole data frame with no DS bits is a station's broadcast to the BSS; it goes to
            # the monitor's data path. A to-DS data frame here is a 40-byte header for the trace.
            frame = payload[2:]
            is_data = len(frame) >= 24 and (frame[0] >> 2) & 3 == 2
            if is_data and frame[1] & 3:
                return
            target = self.data_send if is_data else self.mgmt_send
        elif msg_type == esp32.MSG_RX_ETH:
            is_control = len(payload) >= 14 and payload[12:14] == b"\x88\xb7"
            target = self.control_send if is_control else self.data_send
        elif msg_type in (esp32.MSG_LINK, esp32.MSG_STA_JOINED, esp32.MSG_STA_LEFT):
            target = self.control_send
        else:
            return
        try:
            self._token.run_sync_soon(target.send_nowait, (msg_type, payload))
        except trio.RunFinishedError:
            pass


def _action_event(payload: bytes) -> tuple[wlan.ActionFrame, int] | None:
    mgmt = esp32.ManagementFrame.parse(payload)
    action = wlan.ActionFrame()
    try:
        action.decode(mgmt.frame)
    except Exception:
        return None
    return action, wlan.Channels.get(mgmt.channel, 0)


class EspMonitor:
    """Scanning, and the access point's raw path: action frames out, data frames in and out."""

    def __init__(self, factory: "EspFactory", address: wlan.MACAddress):
        self._factory = factory
        self._address = address
        self._filter = None

    def name(self) -> str:
        return "esp32-monitor"

    def address(self) -> wlan.MACAddress:
        return self._address

    def set_filter(self, filter) -> None:
        self._filter = wlan.MACAddress(filter) if isinstance(filter, str) else filter

    async def set_channel(self, channel: int) -> None:
        # The ESP32 is 2.4 GHz only and refuses 36-165, which would fail the whole scan; a 5 GHz
        # dwell stays on the previous channel instead (docs/hardware_esp32.md, Running).
        if channel > 14:
            return
        await trio.to_thread.run_sync(self._factory.radio.set_channel, channel)

    async def recv(self) -> wlan.RadiotapFrame:
        while True:
            _, payload = await self._factory.router.mgmt.receive()
            mgmt = esp32.ManagementFrame.parse(payload)
            radiotap = wlan.RadiotapFrame(mgmt.frame)
            radiotap.frequency = wlan.Channels.get(mgmt.channel)
            radiotap.channel_flags = 0
            if radiotap.frequency is not None:
                return radiotap

    async def recv_frame(self):
        while True:
            msg_type, payload = await self._factory.router.data.receive()
            if msg_type == esp32.MSG_RX_MGMT:
                # Still encrypted with the group key; the LDN library decrypts it.
                frame = wlan.DataFrame()
                try:
                    frame.decode(esp32.ManagementFrame.parse(payload).frame)
                except ValueError:
                    continue
                return frame
            ethernet = wlan.EthernetFrame()
            ethernet.decode(payload)
            snap = wlan.SNAPHeader()
            snap.protocol = ethernet.protocol
            snap.payload = ethernet.payload
            frame = wlan.DataFrame()
            frame.target = ethernet.target
            frame.source = ethernet.source
            frame.bssid = self._address
            frame.tods = True
            frame.payload = snap.encode()
            return frame

    async def send_frame(self, frame, *, encrypt: bool = False) -> None:
        radio = self._factory.radio
        if isinstance(frame, wlan.DataFrame):
            if frame.protected:
                # The board encrypts with the key it holds; undo the library's software CCMP.
                frame.decrypt(self._factory.ap_key)
            snap = wlan.SNAPHeader()
            snap.decode(frame.payload)
            radio.send_ethernet(_ethernet(frame.target, frame.source, snap.protocol, snap.payload))
        else:
            radio.send_raw(frame.encode())


class EspStation:
    def __init__(self, factory: "EspFactory", port, address: wlan.MACAddress, ssid: str,
                 channel: int, key: bytes, bssid: wlan.MACAddress):
        self._factory = factory
        self._port = port
        self._address = address
        self._ssid = ssid
        self._channel = channel
        self._key = key
        self._bssid = bssid
        self._events_send, self._events = trio.open_memory_channel(math.inf)

    def name(self) -> str:
        return self._port.name()

    def index(self) -> int:
        return self._port.index()

    def address(self) -> wlan.MACAddress:
        return self._address

    async def next_event(self):
        return await self._events.receive()

    async def send_custom_frame(self, addr: wlan.MACAddress, frame: bytes) -> None:
        self._factory.radio.send_ethernet(_ethernet(addr, self._address, ETH_P_LDN, frame))

    async def set_authorized(self) -> None:
        pass

    async def add_address(self, local: str, broadcast: str, prefix: int = 24) -> None:
        await self._port.add_address(local, broadcast, prefix)

    async def add_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        await self._port.add_neighbor(ipaddr, macaddr)

    async def remove_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        await self._port.remove_neighbor(ipaddr, macaddr)

    @contextlib.asynccontextmanager
    async def connect(self):
        radio, router = self._factory.radio, self._factory.router
        factory = self._factory
        # After the full-power attempts, one more at LOW_TX_POWER when the user chose no power.
        powers = [factory.tx_power] * JOIN_ATTEMPTS + ([LOW_TX_POWER] if factory.tx_power == 0 else [])
        with trio.fail_after(factory.join_timeout):
            for attempt, power in enumerate(powers, 1):
                if power != factory.tx_power:
                    print(f"[esp32] The board could not join at full power; trying {power / 4:g} dBm.",
                          flush=True)
                await trio.to_thread.run_sync(
                    radio.sta_join, self._channel, self._bssid, self._ssid, self._key, self._address,
                    0, power)
                while True:
                    msg_type, payload = await router.control.receive()
                    if msg_type == esp32.MSG_LINK:
                        break
                link = esp32.Link.parse(payload)
                if link.up:
                    factory.tx_power = power   # the host's later networks in this run use it too
                    break
                if attempt == len(powers):
                    # A refused join leaves the station connecting; the next scan's CHANNEL would fail.
                    await trio.to_thread.run_sync(radio.stop)
                    raise ConnectionError(f"the board could not join (reason {link.reason:#x})")
        try:
            async with trio.open_nursery() as nursery:
                nursery.start_soon(self._pump_control)
                nursery.start_soon(self._pump_mgmt)
                nursery.start_soon(self._pump_data_in)
                nursery.start_soon(self._pump_data_out)
                try:
                    yield
                finally:
                    nursery.cancel_scope.cancel()
        finally:
            with trio.CancelScope(shield=True):
                await trio.to_thread.run_sync(radio.stop)

    async def _pump_control(self) -> None:
        while True:
            msg_type, payload = await self._factory.router.control.receive()
            if msg_type == esp32.MSG_RX_ETH:
                ethernet = wlan.EthernetFrame()
                ethernet.decode(payload)
                self._events_send.send_nowait(wlan.CustomFrameEvent(ethernet.source, ethernet.payload))
            elif msg_type == esp32.MSG_LINK and not esp32.Link.parse(payload).up:
                self._events_send.send_nowait(wlan.DisassociationEvent(self._bssid))

    async def _pump_mgmt(self) -> None:
        while True:
            _, payload = await self._factory.router.mgmt.receive()
            event = _action_event(payload)
            if event is not None:
                self._events_send.send_nowait(wlan.ActionFrameEvent(*event))

    async def _pump_data_in(self) -> None:
        while True:
            _, payload = await self._factory.router.data.receive()
            await self._port.write(payload)

    async def _pump_data_out(self) -> None:
        while True:
            frame = await self._port.read()
            self._factory.radio.send_ethernet(frame)


class EspAccessPoint:
    def __init__(self, factory: "EspFactory", address: wlan.MACAddress, ssid: str, channel: int,
                 key: bytes, max_stations: int):
        self._factory = factory
        self._address = address
        self._ssid = ssid
        self._channel = channel
        self._key = key
        self._max_stations = max_stations
        self._events_send, self._events = trio.open_memory_channel(math.inf)

    def name(self) -> str:
        return "esp32-ap"

    def address(self) -> wlan.MACAddress:
        return self._address

    async def next_event(self):
        return await self._events.receive()

    async def send_custom_frame(self, addr: wlan.MACAddress, frame: bytes) -> None:
        self._factory.radio.send_ethernet(_ethernet(addr, self._address, ETH_P_LDN, frame))

    async def remove_station(self, addr: wlan.MACAddress) -> None:
        await trio.to_thread.run_sync(self._factory.radio.kick, addr)

    async def set_authorized(self, addr: wlan.MACAddress) -> None:
        pass

    async def add_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        if self._factory.tap is not None:
            await self._factory.tap.add_neighbor(ipaddr, macaddr)

    async def remove_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        if self._factory.tap is not None:
            await self._factory.tap.remove_neighbor(ipaddr, macaddr)

    @contextlib.asynccontextmanager
    async def create(self):
        if self._key is None:
            raise NotImplementedError("the ESP32 access point runs protected networks only")
        radio, router = self._factory.radio, self._factory.router
        self._factory.ap_key = self._key
        await trio.to_thread.run_sync(
            radio.ap_start, self._channel, self._address, self._ssid, self._key,
            self._max_stations, self._factory.ap_flags, self._factory.ap_flags2, self._factory.tx_power)
        with trio.fail_after(5):
            while True:
                msg_type, payload = await router.control.receive()
                if msg_type == esp32.MSG_LINK:
                    if not esp32.Link.parse(payload).up:
                        raise ConnectionError("the board could not start the access point")
                    break
        try:
            async with trio.open_nursery() as nursery:
                nursery.start_soon(self._pump_control)
                try:
                    yield
                finally:
                    nursery.cancel_scope.cancel()
        finally:
            with trio.CancelScope(shield=True):
                await trio.to_thread.run_sync(radio.stop)

    async def _pump_control(self) -> None:
        while True:
            msg_type, payload = await self._factory.router.control.receive()
            if msg_type == esp32.MSG_RX_ETH:
                ethernet = wlan.EthernetFrame()
                ethernet.decode(payload)
                self._events_send.send_nowait(wlan.CustomFrameEvent(ethernet.source, ethernet.payload))
            elif msg_type == esp32.MSG_STA_JOINED:
                joined = esp32.StationJoined.parse(payload)
                self._events_send.send_nowait(wlan.AssociationEvent(wlan.MACAddress(joined.mac)))
            elif msg_type == esp32.MSG_STA_LEFT:
                left = esp32.StationLeft.parse(payload)
                self._events_send.send_nowait(
                    wlan.DisassociationEvent(wlan.MACAddress(left.mac), left.reason, "deauthentication"))


class EspFactory:
    """Stands in for `wlan.Factory`; `port_factory(name, address)` is an async context manager
    yielding the L2 port."""

    def __init__(self, radio: esp32.Radio, port_factory=None, join_timeout: float = 20.0,
                 ap_flags: int = 0, ap_flags2: int = 0, tx_power: int = 0):
        self.radio = radio
        self.router = _Router(radio)
        self.port_factory = port_factory or default_port_factory()
        self.join_timeout = join_timeout
        self.ap_flags = ap_flags
        self.ap_flags2 = ap_flags2
        self.tx_power = tx_power   # 0.25 dBm, 0 leaves the driver's maximum
        self.tap = None
        self.ap_key = None
        self._ap_address = None

    @contextlib.asynccontextmanager
    async def create_monitor(self, phyname: str, ifname: str, channel: int | None = None):
        address = self._ap_address or wlan.MACAddress(bytes(board_info(self.radio).sta_mac))
        monitor = EspMonitor(self, address)
        pokeldn.ldn.show_link("waiting")
        if channel is not None:
            await monitor.set_channel(channel)
        yield monitor

    @contextlib.asynccontextmanager
    async def connect_network(self, phyname: str, ifname: str, ssid: str, channel: int,
                              key: bytes | None, bssid: wlan.MACAddress | None = None):
        if key is None or bssid is None:
            raise NotImplementedError("the ESP32 station joins protected networks by BSSID")
        address = station_mac or _random_mac()
        async with self.port_factory(ifname, address) as port:
            station = EspStation(self, port, address, ssid, channel, key, bssid)
            async with station.connect():
                yield station

    @contextlib.asynccontextmanager
    async def create_ap(self, phyname: str, ifname: str, ssid: str, channel: int,
                        key: bytes | None, max_stations: int):
        self._ap_address = _random_mac()
        access_point = EspAccessPoint(self, self._ap_address, ssid, channel, key, max_stations)
        pokeldn.ldn.show_link("waiting")
        async with access_point.create():
            yield access_point

    @contextlib.asynccontextmanager
    async def create_tap(self, ifname: str, address: wlan.MACAddress):
        async with self.port_factory(ifname, address) as port:
            self.tap = port
            try:
                yield port
            finally:
                self.tap = None


@contextlib.asynccontextmanager
async def memory_port(name: str, address: wlan.MACAddress):
    yield MemoryPort(name, address)


@contextlib.asynccontextmanager
async def kernel_tap(name: str, address: wlan.MACAddress):
    """A Linux TAP named `name` carrying the radio's frames, so sockets bound to it work."""
    from netlink import route
    async with route.connect() as router:
        factory = wlan.Factory.__new__(wlan.Factory)
        factory._router = router
        factory._wlan = None
        async with wlan.Factory.create_tap(factory, name, address) as tap:
            await tap.up()
            tap.disable_ipv6()
            yield tap


def default_port_factory():
    """`POKELDN_L2=tap` opts into a Linux kernel TAP, which needs CAP_NET_ADMIN; the app runs unprivileged."""
    choice = os.environ.get("POKELDN_L2") or "userspace"
    return kernel_tap if choice == "tap" else userspace_ip.userspace_port


_radio: esp32.Radio | None = None
# DISPLAY commands queued before the board opens: a launcher shows its offer first and opens the board
# only when it creates the network, so `use` sends them after the open's HELLO resets the screen.
_pending_display: list[tuple] = []   # display() arguments
PENDING_DISPLAY_LIMIT = 16
_display_lock = threading.Lock()   # the screen's thread queues while `use` opens the board
station_mac: wlan.MACAddress | None = None
# The app draws the board's screen itself (pokeldn.app.screen_render): each DISPLAY command and the
# radio's state go to stdout as `[screen]` lines (docs/gui.md, The board's screen).
MIRROR_PREFIX = "[screen] "


def mirroring() -> bool:
    return os.environ.get("POKELDN_SCREEN_MIRROR") == "1"


def _mirror(radio: esp32.Radio) -> None:
    """Prints `[screen] radio MODE STATIONS RX TX PRESSES` from STATUS once a second, the counters
    radio.c's display_state reads; mode is radio.c's enum mode, which scene.h's matches."""
    seen = {"stations": 0, "presses": 0}

    def on_message(msg_type, payload):
        if msg_type == esp32.MSG_STA_JOINED:
            seen["stations"] += 1
        elif msg_type == esp32.MSG_STA_LEFT:
            seen["stations"] = max(0, seen["stations"] - 1)
        elif msg_type == esp32.MSG_BUTTON:
            seen["presses"] += 1
        elif msg_type == esp32.MSG_STATUS:
            fields = dict(f.split("=", 1) for f in payload.decode(errors="replace").split() if "=" in f)
            try:
                mode, rx = int(fields["mode"]), int(fields["rx_eth"])
                tx = int(fields["tx_acked"]) + int(fields["tx_unacked"])
            except (KeyError, ValueError):
                return
            if mode != 3:
                seen["stations"] = 0
            print(f"{MIRROR_PREFIX}radio {mode} {seen['stations']} {rx} {tx} {seen['presses']}", flush=True)

    def poll():
        while not radio._closed:
            time.sleep(1)
            try:
                radio.send(esp32.CMD_STATUS)
            except Exception:
                return

    print(f"{MIRROR_PREFIX}reset", flush=True)     # a HELLO resets the board's scene (radio.c CMD_HELLO)
    radio.subscribe(on_message)
    threading.Thread(target=poll, name="esp32-mirror", daemon=True).start()


def _link_message(msg_type: int, payload: bytes) -> None:
    if msg_type == esp32.MSG_STA_JOINED:
        pokeldn.ldn.show_link("joined")
    elif msg_type == esp32.MSG_STA_LEFT:
        pokeldn.ldn.show_link("left")
    elif msg_type == esp32.MSG_LINK:
        pokeldn.ldn.show_link("joined" if esp32.Link.parse(payload).up else "left")


def set_station_mac(mac) -> None:
    """The address the board's station joins with, in place of a random one (`--mac`)."""
    global station_mac
    station_mac = None if mac is None else wlan.MACAddress(mac)


def board_lost(log=None, error=None) -> None:
    """Ends the run as the app's Stop does: a board that left USB never comes back to this process."""
    import pokeldn.ldn
    detail = f" ({error})" if error else ""
    pokeldn.ldn._radio_lost = f"The board's USB connection failed{detail}."
    (log or print)(f"[esp32] The board's USB connection failed{detail}. Unplug it and plug it back in. "
                   "If it happens again, try another USB port or cable; if a screen is wired to "
                   "the board, try without it.")
    _thread.interrupt_main()


def use(port: str | None = None, *, radio: esp32.Radio | None = None, port_factory=None,
        ap_flags: int = 0, ap_flags2: int = 0, tx_power: int = 0, log=None) -> esp32.Radio:
    """Routes every later `ldn.scan` / `ldn.connect` / `ldn.create_network` through the board.
    The serial port is opened once and kept, since opening it can reset the board."""
    global _radio
    if radio is None:
        if _radio is None:
            opened = esp32.Radio.open_serial(port, log=log, on_lost=lambda error: board_lost(log, error))
            with _display_lock:
                _radio = opened
        radio = _radio
    else:
        with _display_lock:
            _radio = radio
    if not getattr(radio, "_linked", False):
        radio._linked = True          # as _mirrored below
        radio.subscribe(_link_message)
    if mirroring() and not getattr(radio, "_mirrored", False):
        radio._mirrored = True        # an in-process run keeps the board across runs
        _mirror(radio)
    with _display_lock:
        pending = _pending_display[:]
        _pending_display.clear()
        for payload, sprite in pending:
            _send_display(radio, payload, sprite)

    @contextlib.asynccontextmanager
    async def factory():
        esp = EspFactory(radio, port_factory=port_factory, ap_flags=ap_flags, ap_flags2=ap_flags2,
                         tx_power=tx_power or board_tx_power(radio))
        try:
            yield esp
        finally:
            esp.router.close()

    wlan.set_factory(factory)
    return radio


# A CH9102 or CH343 bridge enumerates as CDC ACM: /dev/ttyACM* on Linux, cu.usbmodem* on macOS.
SERIAL_PORT_GLOBS = ("/dev/cu.usbserial-*", "/dev/cu.SLAB_USBtoUART*", "/dev/cu.wchusbserial*",
                     "/dev/cu.usbmodem*", "/dev/ttyUSB*", "/dev/ttyACM*")


def auto_port(candidates=None):
    """The one USB serial port present; refuses to choose between several, since opening a port
    resets its board."""
    import glob
    if candidates is None:
        if sys.platform == "win32":
            # Windows has no /dev nodes; a board's COM port comes from the USB serial enumeration.
            from serial.tools import list_ports
            candidates = sorted(p.device for p in list_ports.comports() if p.vid is not None)
        else:
            candidates = sorted({p for g in SERIAL_PORT_GLOBS for p in glob.glob(g)})
    if len(candidates) != 1:
        raise RuntimeError(f"POKELDN_RADIO=esp32:auto needs exactly one USB serial port, found "
                           f"{candidates or 'none'}; name the radio's port instead")
    return candidates[0]


# A completed trade or delivery: full brightness held 3 s, then the radio's own look; flash3 is the
# error look.
DONE_LOOK = ("ramp-up", 255, 800, 3000)


def led(pattern: str, peak: int = 255, period_ms: int = 0, duration_ms: int = 0) -> bool:
    """Queues an LED look on this process's board and never waits for the reply, so a trio loop
    can call it. False when the process has no board."""
    if _radio is None:
        return False
    _radio.send(esp32.CMD_LED, esp32.led_payload(pattern, peak, period_ms, duration_ms))
    return True


def forget() -> esp32.Radio | None:
    """-> the board, no longer this process's, and drops the screen commands still waiting for one:
    what a child process takes with it when an in-process run (Android, iOS) ends."""
    global _radio
    with _display_lock:
        radio, _radio = _radio, None
        _pending_display.clear()
    return radio


def display(payload: bytes, sprite: tuple | None = None) -> bool:
    """Queues a DISPLAY command (esp32.display_*_payload) and never waits; a board without a screen
    answers ESP_ERR_NOT_FOUND. Before the board opens it is kept for `use` to send, and False.
    `sprite`: (slot, a function -> its RGBA rows) of a SPRITE payload, for a plugin's firmware."""
    with _display_lock:
        if _radio is None:
            _pending_display.append((payload, sprite))
            del _pending_display[:-PENDING_DISPLAY_LIMIT]
            return False
        _send_display(_radio, payload, sprite)
    return True


def _send_display(radio: esp32.Radio, payload: bytes, sprite: tuple | None = None) -> None:
    if mirroring():
        print(f"{MIRROR_PREFIX}cmd {payload.hex()}", flush=True)
    radio.send(esp32.CMD_DISPLAY, payload)
    if sprite:
        for extra in _plugin_sprite(radio, *sprite):
            radio.send(esp32.CMD_DISPLAY, extra)


PLUGIN_SPRITE_COMMANDS = 4      # with the sprite and its show, below the 8 the board queues


def _plugin_sprite(radio: esp32.Radio, slot: str, rows) -> list[bytes]:
    """What the plugin whose firmware runs on this board adds to a sprite; nothing on any other board,
    and nothing from a plugin that fails (docs/plugins.md, A board firmware)."""
    info = getattr(radio, "info", None)
    name = next((w[8:] for w in info.text.split() if w.startswith("display=")), "") if info is not None else ""
    if not name or name in esp32.DISPLAYS:
        return []
    from pokeldn import plugins
    firmware = plugins.firmware(name)
    if firmware is None or firmware.sprite is None:
        return []
    try:
        commands = [bytes(c) for c in firmware.sprite(slot, rows()) or ()]
        if len(commands) > PLUGIN_SPRITE_COMMANDS or any(
                not 0 < len(c) <= esp32.DISPLAY_LIMIT or c[0] < esp32.PLUGIN_DISPLAY_OP for c in commands):
            raise ValueError(f"at most {PLUGIN_SPRITE_COMMANDS} commands of 1 to {esp32.DISPLAY_LIMIT} bytes, "
                             f"each starting at {esp32.PLUGIN_DISPLAY_OP:#x} or above")
        return commands
    except Exception as error:      # the screen never stops a trade
        print(f"[plugin] {firmware.name}: its sprite function failed: {type(error).__name__}: {error}", flush=True)
        return []


def show_done() -> bool:
    """Flashes the board's LED for a completed trade or delivery (docs/hardware_esp32.md)."""
    return led(*DONE_LOOK)


def use_from_environment(log=None) -> esp32.Radio | None:
    """`POKELDN_RADIO=esp32:PORT` selects the board for the whole process; `esp32:auto` finds it."""
    spec = os.environ.get("POKELDN_RADIO", "")
    if not spec.startswith("esp32:"):
        return None
    port = spec[len("esp32:"):]
    if port == "auto":
        port = auto_port()
    # POKELDN_ESP32_AP_FLAGS / _AP_FLAGS2: AP_START's two flag bytes, for bisecting the softAP.
    ap_flags = int(os.environ.get("POKELDN_ESP32_AP_FLAGS", "0"), 0)
    ap_flags2 = int(os.environ.get("POKELDN_ESP32_AP_FLAGS2", "0"), 0)
    return use(port, ap_flags=ap_flags, ap_flags2=ap_flags2, tx_power=tx_power_from_environment(), log=log)


def board_info(radio: esp32.Radio) -> esp32.Info:
    """The HELLO reply the port open kept; a new HELLO would reset the board's screen."""
    info = getattr(radio, "info", None)
    return info if info is not None else radio.hello()


def board_tx_power(radio: esp32.Radio) -> int:
    """The power a board gets when the user chose none: LOW_TX_POWER for an ESP32-C3, whose Super
    Mini boards never associate at full power; 0 (the driver's maximum) for the others. Reads the
    HELLO reply the port open kept: a new HELLO resets the board's screen and host watchdog."""
    info = getattr(radio, "info", None)
    return LOW_TX_POWER if info is not None and info.target == "esp32c3" else 0


def tx_power_from_environment() -> int:
    """POKELDN_ESP32_TX_POWER, a cap in dBm (2 to 20), in the board's 0.25 dBm units; 0 when unset.
    docs/hardware_esp32.md, Transmit power"""
    text = os.environ.get("POKELDN_ESP32_TX_POWER", "").strip()
    if not text:
        return 0
    dbm = float(text)
    if not 2 <= dbm <= 20:
        raise ValueError(f"POKELDN_ESP32_TX_POWER is {text} dBm; the board takes 2 to 20")
    return round(dbm * 4)
