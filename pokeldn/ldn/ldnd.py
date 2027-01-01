"""The USB Wi-Fi adapter radio on Windows: ldnd 0.0.5 (docs/hardware_adapters.md).

ldnd runs the adapter's Linux driver inside the Linux kernel library (LKL) and lends the program its kernel
sockets over a named pipe: netlink sockets for nl80211 and rtnetlink, and packet sockets for raw frames. So the
bundled LDN library joins and hosts through it unchanged, as it does on a Linux card; this module only puts the
pipe under it (`use`, through `ldn.wlan.set_factory`, as the ESP32 board does).

Wire format (ldnd src/protocol/protocol.h): a 21-byte little-endian header, then a blob:

    u8 op; u32 socket_id; u32 arg0; u32 arg1; u32 arg2; u32 blob_length; u8 blob[blob_length]

The client numbers its sockets. ldnd answers each SOCKET, BIND, SETSOCKOPT, GETSOCKNAME and START with one
REPLY for that socket, in order, whose arg0 is an error code (0 is success); SENDTO and CLOSE get none, and a
started socket's received data comes as DATA frames. ldnd serves one connection at a time and closes that
connection's sockets when it ends; the interfaces it made stay in its kernel until ldnd stops.
"""
import contextlib
import math
import os
import socket
import struct
import sys
import time

import trio
from ldn import wlan

from pokeldn.ldn import userspace_ip

DEFAULT_PIPE = r"\\.\pipe\ldnd"
PIPE_PREFIX = "\\\\.\\pipe\\"
WAIT_ENV = "POKELDN_LDND_WAIT"     # s a run waits for the pipe of an ldnd.exe the app has just started

OP_SOCKET, OP_BIND, OP_SETSOCKOPT, OP_GETSOCKNAME, OP_START, OP_SENDTO, OP_CLOSE, OP_REPLY, OP_DATA = range(1, 10)
ERRORS = {1: "SID_TAKEN", 2: "MAX_SIDS", 3: "INVALID_SID", 4: "INVALID_OP", 5: "OTHER"}
HEADER = struct.Struct("<BIIIII")
MAX_BLOB = 256 * 1024
MAX_SOCKETS = 32               # LDN_MAX_SIDS in daemon.c

# Linux's numbers, for the sockets made in ldnd's kernel (not this host's socket module's).
AF_NETLINK, AF_PACKET = 16, 17
SOCK_DGRAM, SOCK_RAW = 2, 3
SOL_NETLINK = 270
NETLINK_ROUTE, NETLINK_GENERIC = 0, 16
NETLINK_ADD_MEMBERSHIP, NETLINK_CAP_ACK, NETLINK_EXT_ACK = 1, 10, 11
ETH_P_ALL = 0x0003
ETH_P_ALL_NET = 0x0300         # htons(ETH_P_ALL): a packet socket's protocol is in network order
NL80211_PS_DISABLED = 0


class DaemonError(OSError):
    def __init__(self, operation: str, code: int):
        self.code = code
        super().__init__(f"ldnd {operation} failed: {ERRORS.get(code, code)}")


def pack(op: int, sid: int = 0, a0: int = 0, a1: int = 0, a2: int = 0, blob: bytes = b"") -> bytes:
    if len(blob) > MAX_BLOB:
        raise ValueError(f"a {len(blob)}-byte ldnd frame is over its {MAX_BLOB}-byte limit")
    return HEADER.pack(op, sid, a0 & 0xFFFFFFFF, a1 & 0xFFFFFFFF, a2 & 0xFFFFFFFF, len(blob)) + blob


def sockaddr_nl(pid: int = 0, groups: int = 0) -> bytes:
    return struct.pack("<HHII", AF_NETLINK, 0, pid, groups)


def sockaddr_ll(ifindex: int, protocol: int = ETH_P_ALL) -> bytes:
    return struct.pack("<H", AF_PACKET) + struct.pack(">H", protocol) + struct.pack("<iHBB", ifindex, 0, 0, 0) \
        + bytes(8)


def pipe_path() -> str:
    """The pipe POKELDN_RADIO=ldnd:PIPE names; ldnd's own default when it names none."""
    spec = os.environ.get("POKELDN_RADIO", "")
    return (spec.partition(":")[2] if spec.startswith("ldnd:") else "") or DEFAULT_PIPE


def pipe_exists(path: str = DEFAULT_PIPE) -> bool:
    """Whether the pipe is open now, by listing \\\\.\\pipe\\ (which, unlike opening it, takes no connection)."""
    if sys.platform != "win32" or not path.lower().startswith(PIPE_PREFIX):
        return False
    name = path[len(PIPE_PREFIX):].lower()
    try:
        return any(entry.lower() == name for entry in os.listdir(PIPE_PREFIX))
    except OSError:
        return False


class Pipe:
    """A Windows named pipe opened for overlapped I/O on trio's IOCP."""

    @classmethod
    async def open(cls, path: str) -> "Pipe":
        if sys.platform != "win32":
            raise RuntimeError("The USB Wi-Fi adapter radio (ldnd) needs Windows")
        if not path.lower().startswith(PIPE_PREFIX):
            raise ValueError(f"ldnd's pipe must be a local Windows named pipe, not {path}")
        wait = max(0.0, float(os.environ.get(WAIT_ENV) or 0))
        deadline = time.monotonic() + wait
        busy_deadline = time.monotonic() + max(wait, 2.0)
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                      ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        invalid = ctypes.c_void_p(-1).value
        while True:
            while not pipe_exists(path) and time.monotonic() < deadline:
                await trio.sleep(0.2)
            handle = kernel.CreateFileW(path, 0xC0000000, 0, None, 3, 0x40000000, None)
            if handle not in (None, invalid):
                break
            error = ctypes.get_last_error()
            now = time.monotonic()
            if (error == 231 and now < busy_deadline) or (error == 2 and now < deadline):
                await trio.sleep(0.2)
                continue
            raise OSError(error,
                          "Cannot connect to ldnd. Start ldnd.exe for the USB Wi-Fi adapter, or let pokeldn start it "
                          "(Plugins, Radio).")
        pipe = cls()
        pipe.handle, pipe.kernel = handle, kernel
        try:
            trio.lowlevel.register_with_iocp(handle)
        except BaseException:
            kernel.CloseHandle(handle)
            raise
        return pipe

    async def send_all(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            count = await trio.lowlevel.write_overlapped(self.handle, view)
            if not count:
                raise EOFError("ldnd's pipe closed while writing")
            view = view[count:]

    async def receive_some(self, count: int) -> bytes:
        data = bytearray(count)
        try:
            size = await trio.lowlevel.readinto_overlapped(self.handle, data)
        except BrokenPipeError:
            return b""
        return bytes(data[:size])

    async def aclose(self) -> None:
        handle, self.handle = self.handle, None
        if handle is not None:
            self.kernel.CloseHandle(handle)


class Daemon:
    """One connection to ldnd, carrying any number of its sockets (`open`)."""

    def __init__(self, stream):
        self.stream = stream
        self.next_sid = 1
        self.pending: dict[int, list] = {}       # sid -> [(event, result list)], answered in order
        self.data: dict[int, trio.MemorySendChannel] = {}
        self.out, self._out = trio.open_memory_channel(math.inf)
        self.closed: BaseException | None = None
        self.flushed = trio.Event()

    async def exact(self, count: int) -> bytes | None:
        data = bytearray()
        while len(data) < count:
            chunk = await self.stream.receive_some(count - len(data))
            if not chunk:
                return None
            data.extend(chunk)
        return bytes(data)

    async def reader(self) -> None:
        try:
            while True:
                header = await self.exact(HEADER.size)
                if header is None:
                    break
                op, sid, a0, _, _, size = HEADER.unpack(header)
                if size > MAX_BLOB:
                    raise ValueError(f"ldnd sent a {size}-byte frame, over its own limit")
                blob = await self.exact(size) if size else b""
                if blob is None:
                    break
                if op == OP_REPLY:
                    waiters = self.pending.get(sid)
                    if waiters:
                        event, result = waiters.pop(0)
                        result.append((a0, blob))
                        event.set()
                elif op == OP_DATA:
                    channel = self.data.get(sid)
                    if channel is not None:
                        with contextlib.suppress(trio.WouldBlock, trio.BrokenResourceError, trio.ClosedResourceError):
                            channel.send_nowait(blob)
        except OSError as error:
            self.shutdown(ConnectionError(f"ldnd's pipe failed: {error}"))
        finally:
            self.shutdown(ConnectionError("ldnd closed the connection"))

    async def writer(self) -> None:
        try:
            async for frame in self._out:
                await self.stream.send_all(frame)
        except (OSError, EOFError, trio.BrokenResourceError, trio.ClosedResourceError) as error:
            self.shutdown(ConnectionError(f"ldnd's pipe failed: {error}"))
        finally:
            self.flushed.set()

    def shutdown(self, error: BaseException) -> None:
        if self.closed is None:
            self.closed = error
        for waiters in self.pending.values():
            for event, _ in waiters:
                event.set()
        self.pending.clear()
        for channel in self.data.values():
            channel.close()
        self.data.clear()

    def send(self, op: int, sid: int, a0: int = 0, a1: int = 0, a2: int = 0, blob: bytes = b"") -> None:
        if self.closed is not None:
            raise self.closed
        try:
            self.out.send_nowait(pack(op, sid, a0, a1, a2, blob))
        except trio.ClosedResourceError:
            raise ConnectionError("ldnd's connection is closing") from None

    def expect(self, sid: int):
        """The reply ldnd owes `sid` next: (event, result list)."""
        waiter = trio.Event(), []
        self.pending.setdefault(sid, []).append(waiter)
        return waiter

    async def request(self, name: str, op: int, sid: int, a0: int = 0, a1: int = 0, a2: int = 0,
                      blob: bytes = b"") -> bytes:
        if self.closed is not None:
            raise self.closed
        waiter = self.expect(sid)
        try:
            self.send(op, sid, a0, a1, a2, blob)
        except BaseException:
            waiters = self.pending.get(sid)
            if waiters and waiter in waiters:
                waiters.remove(waiter)
            raise
        event, result = waiter
        await event.wait()
        if not result:
            raise self.closed or ConnectionError("ldnd closed the connection")
        status, body = result[0]
        if status:
            raise DaemonError(name, status)
        return body

    async def open(self, domain: int, kind: int, protocol: int) -> "Channel":
        if len(self.data) >= MAX_SOCKETS:
            raise DaemonError("socket()", 2)
        sid, self.next_sid = self.next_sid, self.next_sid + 1
        send, receive = trio.open_memory_channel(4096)
        self.data[sid] = send
        try:
            await self.request("socket()", OP_SOCKET, sid, domain, kind, protocol)
        except BaseException:
            self.data.pop(sid, None)
            raise
        return Channel(self, sid, receive)


class Channel:
    """One of ldnd's kernel sockets, shaped as the trio socket python-netlink and ldn.wlan read and write."""

    def __init__(self, daemon: Daemon, sid: int, receive: trio.MemoryReceiveChannel):
        self.daemon, self.sid, self.receive = daemon, sid, receive
        self.name = b""

    async def bind(self, address: bytes) -> None:
        await self.daemon.request("bind()", OP_BIND, self.sid, blob=address)

    async def fetch_name(self) -> bytes:
        self.name = await self.daemon.request("getsockname()", OP_GETSOCKNAME, self.sid)
        return self.name

    def getsockname(self) -> tuple[int, int]:
        """(netlink pid, groups) of a bound netlink socket, as python-netlink reads it."""
        return struct.unpack_from("<II", self.name, 4) if len(self.name) >= 12 else (0, 0)

    async def start(self) -> None:
        """From here ldnd sends what the socket receives."""
        await self.daemon.request("start", OP_START, self.sid)

    def setsockopt(self, level: int, option: int, value) -> None:
        """Sent without waiting, as python-netlink calls it from synchronous code; ldnd's reply is read and
        dropped in order, and a failure shows as the request that needed the option failing."""
        blob = struct.pack("<i", int(value)) if isinstance(value, (bool, int)) else bytes(value)
        self.daemon.expect(self.sid)
        self.daemon.send(OP_SETSOCKOPT, self.sid, level, option, 0, blob)

    async def send(self, data: bytes) -> int:
        self.daemon.send(OP_SENDTO, self.sid, blob=bytes(data))
        return len(data)

    async def recv(self, size: int = 65536) -> bytes:
        try:
            return await self.receive.receive()
        except (trio.EndOfChannel, trio.ClosedResourceError):
            raise self.daemon.closed or ConnectionError("ldnd closed the connection") from None

    def close(self) -> None:
        sender = self.daemon.data.pop(self.sid, None)
        for event, _ in self.daemon.pending.pop(self.sid, ()):
            event.set()
        if sender is None:
            return
        sender.close()
        if self.daemon.closed is None:
            with contextlib.suppress(ConnectionError):
                self.daemon.send(OP_CLOSE, self.sid)


@contextlib.asynccontextmanager
async def connect(path: str | None = None, *, stream=None):
    """A connection to ldnd (or to `stream`, in tests)."""
    stream = stream or await Pipe.open(path or pipe_path())
    daemon = Daemon(stream)
    try:
        async with trio.open_nursery() as nursery:
            nursery.start_soon(daemon.reader)
            nursery.start_soon(daemon.writer)
            try:
                yield daemon
            finally:
                # The CLOSE frames a run's sockets sent on the way out go before the pipe does.
                daemon.out.close()
                with trio.move_on_after(1, shield=True):
                    await daemon.flushed.wait()
                nursery.cancel_scope.cancel()
    finally:
        await stream.aclose()


@contextlib.asynccontextmanager
async def _netlink(daemon: Daemon, family: int):
    import netlink
    channel = await daemon.open(AF_NETLINK, SOCK_DGRAM, family)
    try:
        channel.setsockopt(SOL_NETLINK, NETLINK_CAP_ACK, True)
        channel.setsockopt(SOL_NETLINK, NETLINK_EXT_ACK, True)
        await channel.bind(sockaddr_nl())
        await channel.fetch_name()
        await channel.start()
        sock = netlink.NetlinkSocket(channel)
        async with trio.open_nursery() as nursery:
            nursery.start_soon(sock.start)
            try:
                yield sock
            finally:
                nursery.cancel_scope.cancel()
    finally:
        channel.close()


@contextlib.asynccontextmanager
async def route_connect(daemon: Daemon):
    from netlink import route
    async with _netlink(daemon, NETLINK_ROUTE) as sock:
        yield route.RouteController(sock)


@contextlib.asynccontextmanager
async def nl80211_connect(daemon: Daemon):
    from netlink import generic, nl80211
    family = generic.Family({
        generic.CTRL_ATTR_FAMILY_ID: generic.GENL_ID_CTRL,
        generic.CTRL_ATTR_FAMILY_NAME: "nlctrl",
        generic.CTRL_ATTR_VERSION: 2,
        generic.CTRL_ATTR_HDRSIZE: 0,
        generic.CTRL_ATTR_MAXATTR: max(generic.GenericNetlinkController.ATTRIBUTES),
    })
    async with _netlink(daemon, NETLINK_GENERIC) as sock:
        controller = generic.GenericNetlinkController(generic.GenericNetlinkReceiver(sock), family)
        yield await controller.get("nl80211", nl80211.NL80211)


async def packet_channel(daemon: Daemon, ifindex: int) -> Channel:
    """A raw packet socket on ldnd's interface `ifindex`: every frame it carries, both ways."""
    channel = await daemon.open(AF_PACKET, SOCK_RAW, ETH_P_ALL_NET)
    try:
        await channel.bind(sockaddr_ll(ifindex))
        await channel.start()
    except BaseException:
        channel.close()
        raise
    return channel


# -- ldn.wlan on ldnd ------------------------------------------------------------------------------------------

class _NoProc:
    def disable_ipv6(self) -> None:
        """ldnd's kernel has no /proc to write, and is built without IPv6."""


class Monitor(_NoProc, wlan.Monitor):
    """ldn.wlan.Monitor with its packet socket in ldnd's kernel."""

    def __init__(self, daemon: Daemon, wlan_, router, name, index, address):
        wlan.Interface.__init__(self, wlan_, router, name, index, address)
        if self._socket is not None:
            self._socket.close()
        self._daemon = daemon
        self._socket = None
        self._filter = None
        self._lock = trio.Lock()

    async def activate(self, channel: int | None = None) -> None:
        await self._activate_interface()
        if channel is not None:
            await self.set_channel(channel)
        self._socket = await packet_channel(self._daemon, self.index())

    def close(self) -> None:
        if self._socket is not None:
            self._socket.close()


class Station(_NoProc, wlan.Station):
    """ldn.wlan.Station whose IP traffic goes through a userspace stack named after the interface (as the
    ESP32 board's does), bridged to the interface's packet socket in ldnd's kernel."""

    def __init__(self, port, *args):
        super().__init__(*args)
        self._port = port

    async def add_address(self, local: str, broadcast: str, prefix: int = 24) -> None:
        await self._port.add_address(local, broadcast, prefix)

    async def add_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        await self._port.add_neighbor(ipaddr, macaddr)

    async def remove_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        await self._port.remove_neighbor(ipaddr, macaddr)


class AccessPoint(_NoProc, wlan.AccessPoint):
    """ldn.wlan.AccessPoint whose neighbours are the userspace stack's on the factory's tap."""

    def __init__(self, factory: "Factory", *args):
        super().__init__(*args)
        self._factory = factory

    async def add_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        if self._factory.tap is not None:
            await self._factory.tap.add_neighbor(ipaddr, macaddr)

    async def remove_neighbor(self, ipaddr: str, macaddr: wlan.MACAddress) -> None:
        if self._factory.tap is not None:
            await self._factory.tap.remove_neighbor(ipaddr, macaddr)


async def bridge(port, channel: Channel, address: wlan.MACAddress) -> None:
    """Ethernet frames between the userspace stack and ldnd's interface. A packet socket also reads what its
    interface sends, so frames from our own address are not handed back to the stack."""
    own = bytes(address)

    async def inbound():
        while True:
            frame = await channel.recv()
            if len(frame) >= 14 and frame[6:12] != own:
                await port.write(frame)

    async def outbound():
        while True:
            await channel.send(await port.read())

    async with trio.open_nursery() as nursery:
        nursery.start_soon(inbound)
        nursery.start_soon(outbound)


class Factory(wlan.Factory):
    """ldn.wlan.Factory on ldnd's kernel.

    ldnd keeps running between runs, so its interfaces outlive a run: an interface is reused when one of that
    name and type is left over, replaced when its type differs, and other interfaces left on the phy by an
    earlier run are removed so they stop transmitting. None is deleted on the way out, as LDN 0.0.3 does with
    ldnd: a run may end with the pipe already gone."""

    def __init__(self, daemon: Daemon, wlan_, router):
        super().__init__(wlan_, router)
        self._daemon = daemon
        self._in_use: set[int] = set()
        self.tap = None

    @contextlib.asynccontextmanager
    async def create_monitor(self, phyname: str, ifname: str, channel: int | None = None):
        from netlink import nl80211
        flags = {nl80211.NL80211_ATTR_MNTR_FLAGS: {nl80211.NL80211_MNTR_FLAG_OTHER_BSS: True}}
        async with self._create_interface(phyname, ifname, nl80211.NL80211_IFTYPE_MONITOR, flags) as attributes:
            monitor = Monitor(self._daemon, self._wlan, self._router, ifname,
                              attributes[nl80211.NL80211_ATTR_IFINDEX],
                              wlan.MACAddress(attributes[nl80211.NL80211_ATTR_MAC]))
            try:
                await monitor.activate(channel)
                yield monitor
            finally:
                monitor.close()

    @contextlib.asynccontextmanager
    async def connect_network(self, phyname: str, ifname: str, ssid: str, channel: int,
                              key: bytes | None, bssid: wlan.MACAddress | None = None):
        from netlink import nl80211
        async with self._create_interface(phyname, ifname, nl80211.NL80211_IFTYPE_STATION) as attributes:
            index = attributes[nl80211.NL80211_ATTR_IFINDEX]
            address = wlan.MACAddress(attributes[nl80211.NL80211_ATTR_MAC])
            async with userspace_ip.userspace_port(ifname, address) as port:
                station = Station(port, self._wlan, self._router, ifname, index, address, ssid, channel, key)
                async with station.connect():
                    await self._power_save_off(index)
                    packets = await packet_channel(self._daemon, index)
                    try:
                        async with trio.open_nursery() as nursery:
                            nursery.start_soon(bridge, port, packets, address)
                            try:
                                yield station
                            finally:
                                nursery.cancel_scope.cancel()
                    finally:
                        packets.close()

    @contextlib.asynccontextmanager
    async def create_ap(self, phyname: str, ifname: str, ssid: str, channel: int,
                        key: bytes | None, max_stations: int):
        from netlink import nl80211
        async with self._create_interface(phyname, ifname, nl80211.NL80211_IFTYPE_AP) as attributes:
            access_point = AccessPoint(self, self._wlan, self._router, ifname,
                                       attributes[nl80211.NL80211_ATTR_IFINDEX],
                                       wlan.MACAddress(attributes[nl80211.NL80211_ATTR_MAC]),
                                       ssid, channel, key, max_stations)
            async with access_point.create():
                yield access_point

    @contextlib.asynccontextmanager
    async def create_tap(self, ifname: str, address: wlan.MACAddress):
        async with userspace_ip.userspace_port(ifname, address) as port:
            self.tap = port
            try:
                yield port
            finally:
                self.tap = None

    async def _power_save_off(self, index: int) -> None:
        """rtw88 starts a station in 802.11 power save, which wakes only for the console's beacons and holds
        the link to about a dozen exchanges a second; on a Linux card transport.disable_power_save runs iw."""
        from netlink import attributes, nl80211
        nl80211.NL80211.ATTRIBUTES.setdefault(nl80211.NL80211_ATTR_PS_STATE, attributes.u32())
        with contextlib.suppress(OSError):
            await self._wlan.request(nl80211.NL80211_CMD_SET_POWER_SAVE, {
                nl80211.NL80211_ATTR_IFINDEX: index, nl80211.NL80211_ATTR_PS_STATE: NL80211_PS_DISABLED})

    async def _get_wiphy_index(self, name: str) -> int:
        """ldnd drives the one adapter it was started with, so any name that is not one of its kernel's
        phys means that adapter: hosting asks for the radio's name ("ldnd"), joining for phy0."""
        import netlink
        from netlink import nl80211
        messages = await self._wlan.request(nl80211.NL80211_CMD_GET_WIPHY, flags=netlink.NLM_F_DUMP)
        phys = [m.attributes for m in messages if nl80211.NL80211_ATTR_WIPHY in m.attributes]
        for phy in phys:
            if phy.get(nl80211.NL80211_ATTR_WIPHY_NAME) == name:
                return phy[nl80211.NL80211_ATTR_WIPHY]
        if phys:
            return phys[0][nl80211.NL80211_ATTR_WIPHY]
        raise ValueError("ldnd has no Wi-Fi adapter open. Check the USB ID on the Plugins page and restart ldnd.")

    async def _interfaces(self, wiphy: int) -> list[dict]:
        import netlink
        from netlink import nl80211
        messages = await self._wlan.request(nl80211.NL80211_CMD_GET_INTERFACE, flags=netlink.NLM_F_DUMP)
        return [m.attributes for m in messages if m.attributes.get(nl80211.NL80211_ATTR_WIPHY) == wiphy]

    async def _delete(self, index: int) -> None:
        from netlink import nl80211
        with contextlib.suppress(OSError):
            await self._router.update_link(socket.AF_UNSPEC, 0, index, 0, wlan.IFF_UP, {})
        await self._wlan.request(nl80211.NL80211_CMD_DEL_INTERFACE, {nl80211.NL80211_ATTR_IFINDEX: index})

    @contextlib.asynccontextmanager
    async def _create_interface(self, phyname: str, ifname: str, type: int, extra: dict | None = None):
        from netlink import nl80211
        extra = extra or {}
        wiphy = await self._get_wiphy_index(phyname)
        attributes = None
        for found in await self._interfaces(wiphy):
            index = found.get(nl80211.NL80211_ATTR_IFINDEX)
            if index is None or index in self._in_use:
                continue
            if found.get(nl80211.NL80211_ATTR_IFNAME) == ifname and found.get(nl80211.NL80211_ATTR_IFTYPE) == type \
                    and not extra:
                attributes = found
            else:
                await self._delete(index)
        if attributes is None:
            attrs = {nl80211.NL80211_ATTR_WIPHY: wiphy, nl80211.NL80211_ATTR_IFNAME: ifname,
                     nl80211.NL80211_ATTR_IFTYPE: type, **extra}
            attributes = (await self._wlan.request(nl80211.NL80211_CMD_NEW_INTERFACE, attrs))[0].attributes
        index = attributes[nl80211.NL80211_ATTR_IFINDEX]
        self._in_use.add(index)
        try:
            yield attributes
        finally:
            self._in_use.discard(index)


def use(path: str | None = None) -> None:
    """Routes every later `ldn.scan` / `ldn.connect` / `ldn.create_network` through ldnd."""

    @contextlib.asynccontextmanager
    async def factory():
        async with connect(path) as daemon:
            async with nl80211_connect(daemon) as nl, route_connect(daemon) as router:
                yield Factory(daemon, nl, router)

    wlan.set_factory(factory)
