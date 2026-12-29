"""The host side of the ESP32 radio (`firmware/esp32/`): serial framing, message set, and a link
object that owns the port. A frame is COBS(type | payload | crc32-le(type | payload)) then 0x00;
the message set is `firmware/esp32/main/radio.c`, documented in docs/hardware_esp32.md.
"""

from pokeldn.host_support import open_output
import collections
import os
import re
import struct
import sys
import threading
import time
import zlib
from dataclasses import dataclass

PROTOCOL_VERSION = 1

CMD_HELLO = 0x01
CMD_BAUD = 0x02
CMD_CHANNEL = 0x03
CMD_STA_JOIN = 0x04
CMD_STOP = 0x05
CMD_AP_START = 0x06
CMD_AP_KICK = 0x07
CMD_ETH_TX = 0x08
CMD_RAW_TX = 0x09
CMD_SNIFF = 0x0A
CMD_STATUS = 0x0B
CMD_BENCH = 0x0C
CMD_LED = 0x0D
CMD_DISPLAY = 0x0E
# Sent every ALIVE_EVERY s to firmware ALIVE_FIRMWARE and later, which leaves the network once it
# stops for 5 s; older firmware answers an unknown command. docs/hardware_esp32.md, The host watchdog.
CMD_ALIVE = 0x0F
ALIVE_FIRMWARE = (1, 4, 0)
# The portable beacon (pokeldn/ldn/portable.py): u8 op, then WRITE u32 offset and bytes, COMMIT u16
# length; QUERY answers MSG_BEACON. docs/hardware_esp32.md, Portable beacon.
CMD_BEACON = 0x10
BEACON_FIRMWARE = (1, 8, 0)
# A host image (portable.KIND_HOST): the board answers the join and plays the session itself.
BEACON_HOST_FIRMWARE = (1, 9, 0)
BEACON_WRITE, BEACON_COMMIT, BEACON_ERASE, BEACON_START, BEACON_QUERY = range(5)
BEACON_CHUNK = 1024
ALIVE_EVERY = 1.0
WRITE_TIMEOUT = 1.0
LINK_PROBE_AFTER = 1.0
LINK_SILENCE = 3.0
# The run rates the app's Settings offer (gui/views/settings.py); open_serial looks for a board
# left at any of them.
RUN_BAUDS = (921600, 1500000, 460800, 230400)
# WCH CH340 USB-to-UART bridge: macOS's built-in AppleUSBCHCOM driver drops framing after switching
# to 921600 baud (issue #106), so Automatic keeps 115200 there unless the user overrides it.
CH340_USB = (0x1A86, 0x7523)


def _port_usb_id(port: str) -> tuple[int, int] | None:
    """(vid, pid) of `port` from pyserial's port list, or None when unavailable."""
    try:
        from serial.tools import list_ports
        for info in list_ports.comports():
            if info.device == port and info.vid is not None and info.pid is not None:
                return (info.vid, info.pid)
    except Exception:
        pass
    return None


def default_baud(port: str) -> int:
    """Default run baud rate for `port`: 0 (keep 115200) for a CH340 on macOS, else 921600."""
    if sys.platform == "darwin" and port and not (port == "ble" or port.startswith(("ble:", "socket://"))):
        if _port_usb_id(port) == CH340_USB:
            return 0
    return 921600

# The LED's patterns (firmware/esp32/main/led.h); "auto" hands the LED back to the radio's state.
LED_PATTERNS = ("auto", "off", "on", "breathe", "blink", "flash3", "ramp-up", "ramp-down", "pulse")


def led_payload(pattern: str, peak: int = 255, period_ms: int = 0, duration_ms: int = 0) -> bytes:
    return struct.pack("<BBHH", LED_PATTERNS.index(pattern), peak, period_ms, duration_ms)


# The screen's shows and sprite slots (firmware/esp32/main/scene.h).
DISPLAY_SHOWS = ("auto", "trade", "traded", "gift", "gifted", "arrived")
DISPLAY_SLOTS = ("ours", "theirs", "gift")
SPRITE_MAX = (64, 64)
DISPLAY_TEXT = 21


def display_show_payload(show: str, hold_s: int = 0, title: str = "", line: str = "") -> bytes:
    """SHOW: the scene, how long it holds (0: until the next show) and two lines of ASCII text."""
    text = b"".join(t.encode("ascii", "replace")[:DISPLAY_TEXT] + b"\0" for t in (title, line))
    return struct.pack("<BBH", 0, DISPLAY_SHOWS.index(show), hold_s) + text


# The colour screen boards this repository builds, INFO's display=NAME (firmware radio.c send_info).
DISPLAYS = ("e32r40t", "ideaspark19", "szpi", "sticks3", "atomecho")
# DISPLAY ops from here up are a plugin firmware's own; the built-in firmware refuses them.
PLUGIN_DISPLAY_OP = 0x80
DISPLAY_LIMIT = 1024        # firmware display.c display_command


def display_sprite_payload(slot: str, rows: list[list[bool]]) -> bytes:
    """SPRITE: one-bit rows, MSB first, each padded to whole bytes."""
    height, width = len(rows), len(rows[0]) if rows else 0
    if width > SPRITE_MAX[0] or height > SPRITE_MAX[1]:
        raise ValueError(f"a {width}x{height} sprite is larger than {SPRITE_MAX}")
    bits = bytearray()
    for row in rows:
        for start in range(0, width, 8):
            bits.append(sum(0x80 >> i for i, on in enumerate(row[start:start + 8]) if on))
    return struct.pack("<BBBB", 1, DISPLAY_SLOTS.index(slot), width, height) + bytes(bits)


def display_lobby_payload(title: str, name: str, joined: int, seats: int, stars: int = 0,
                          code: str = "") -> bytes:
    """LOBBY: a hosted raid or adventure, its Pokemon in the ours slot; stars 0 draws none."""
    if not 0 <= stars <= 7 or not 0 <= joined <= seats <= 3 or seats < 1:
        raise ValueError(f"a lobby of {joined}/{seats} at {stars} stars")
    text = b"".join(t.encode("ascii", "replace")[:DISPLAY_TEXT] + b"\0" for t in (title, name, code))
    return bytes((2, stars, joined, seats)) + text


def display_joined_payload(joined: int) -> bytes:
    """JOINED: the consoles in the lobby on show now."""
    return bytes((3, joined))


MSG_INFO = 0x81
MSG_RESULT = 0x82
MSG_LOG = 0x83
MSG_RX_MGMT = 0x84
MSG_RX_ETH = 0x85
MSG_LINK = 0x86
MSG_STA_JOINED = 0x87
MSG_STA_LEFT = 0x88
MSG_STATUS = 0x89
MSG_BENCH = 0x8A
MSG_RX_SNIFF = 0x8C
MSG_CREDIT = 0x8B
MSG_BUTTON = 0x8E
MSG_RX_CENSUS = 0x8F
MSG_TX_DONE = 0x8D
MSG_BEACON = 0x90

# The board handles a command on the task that reads the UART, so an ETH_TX waiting on a full Wi-Fi
# queue stops the reading; past 16 KB its RX ring overflows and commands are lost. Once the board
# reports CREDIT the host keeps under FLOW_WINDOW bytes in flight. docs/hardware_esp32.md.
FLOW_WINDOW = 8192
# The window stays shut: a board repeating one count past FLOW_STALL is idle and the rest was lost
# on the line. Wait up to FLOW_BLIND for a busy reader; silence after that ends the link.
FLOW_STALL = 0.3
FLOW_BLIND = 5.0
QUEUE_LIMIT = 512  # ETH_TX and RAW_TX beyond it are dropped here

AP_FLAG_STOCK_JOIN = 1
AP_FLAG_NO_QOS = 2
AP_FLAG_NO_DATA_TRACE = 4
AP_FLAG_LONG_BEACON = 0x40
AP_FLAG_NO_PROMISC = 0x80
AP_FLAG2_NO_NOISE_CHECK = 1
# Bits 3..5 pin the AP's data rate (AP_FLAG_RATE_* << 3); 0 leaves the driver's rate control on.
AP_FLAG_RATE_SHIFT = 3
AP_FLAG_RATES = {1: "1M", 2: "11M", 3: "6M", 4: "12M", 5: "24M", 6: "36M", 7: "54M"}

LINK_TIMEOUT = 0xFFFF
LINK_KEY_FAILED = 0xFFFE


def cobs_encode(data: bytes) -> bytes:
    out = bytearray()
    for block in data.split(b"\x00"):
        while len(block) >= 254:
            out.append(255)
            out += block[:254]
            block = block[254:]
        out.append(len(block) + 1)
        out += block
    return bytes(out)


def cobs_decode(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        code = data[i]
        block = data[i + 1:i + code]
        if code == 0 or len(block) != code - 1:
            raise ValueError("bad COBS block")
        out += block
        i += code
        if code != 255 and i < len(data):
            out.append(0)
    return bytes(out)


def encode_frame(msg_type: int, payload: bytes = b"") -> bytes:
    body = bytes([msg_type]) + payload
    return cobs_encode(body + struct.pack("<I", zlib.crc32(body))) + b"\x00"


def decode_frame(encoded: bytes) -> tuple[int, bytes]:
    """`encoded` excludes the 0x00 delimiter. Raises ValueError on a bad block or checksum."""
    body = cobs_decode(encoded)
    if len(body) < 5:
        raise ValueError("frame too short")
    if struct.unpack("<I", body[-4:])[0] != zlib.crc32(body[:-4]):
        raise ValueError("bad frame checksum")
    return body[0], body[1:-4]


def link_report(status: str) -> list[str]:
    """The run's radio health from a STATUS reply, for a player's log. docs/hardware_esp32.md, Radio report."""
    f = {k: int(v, 0) for k, v in (w.split("=", 1) for w in status.split() if "=" in w) if v[:1].isdigit()}
    sent, acked, unacked = f.get("tx_eth", 0), f.get("tx_acked", 0), f.get("tx_unacked", 0)
    if not sent:
        return []
    retried, failed = f.get("tx_eth_retried", 0), f.get("tx_eth_failed", 0)
    lines = [f"[esp32] radio report: {sent} frames sent, {failed} dropped, {retried} waited on a full queue, "
             f"average {f.get('tx_eth_total_us', 0) // sent / 1000:.1f} ms, worst {f.get('tx_eth_max_us', 0) / 1000:.0f} ms; "
             f"over the air {acked} answered, {unacked} unanswered"]
    lost = unacked / (acked + unacked) if acked + unacked else 0.0
    if retried * 10 > sent or failed or lost > 0.2:
        lines.append("[esp32] the board could not get its packets to the console fast enough. The Wi-Fi link is "
                     "weak or the channel is crowded: move the board next to the console, away from routers "
                     "and the computer, on a short cable or a USB extension, and plug it straight into the computer.")
    return lines


class FrameReader:
    """Accumulates bytes and yields whole frames; noise and boot text before a 0x00 are dropped."""

    def __init__(self):
        self._buffer = bytearray()
        self.rejected = 0

    def feed(self, data: bytes):
        if 0 not in data:
            self._buffer += data
            return
        frames = bytes(data).split(b"\x00")
        frames[0] = bytes(self._buffer) + frames[0]
        self._buffer = bytearray(frames.pop())
        for frame in frames:
            if frame:
                try:
                    yield decode_frame(frame)
                except ValueError:
                    self.rejected += 1


def mac_bytes(mac) -> bytes:
    if isinstance(mac, (bytes, bytearray)):
        return bytes(mac)
    if hasattr(mac, "encode") and not isinstance(mac, str):
        return mac.encode()
    return bytes.fromhex(str(mac).replace(":", ""))


def sta_join_payload(channel: int, bssid, ssid: str, key: bytes, mac=bytes(6), rate: int = 0,
                     power: int = 0, flags: int = 0) -> bytes:
    ssid_bytes = ssid.encode("ascii")
    if len(ssid_bytes) != 32 or len(key) != 16:
        raise ValueError("an LDN SSID is 32 hex characters and the key 16 bytes")
    # The rate byte (the AP flag bits 3..5 table) and the TX power byte (0.25 dBm) go only when set.
    tail = (bytes([rate, power, flags]) if flags else bytes([rate, power]) if power
            else bytes([rate]) if rate else b"")
    return bytes([channel]) + mac_bytes(bssid) + ssid_bytes + key + mac_bytes(mac) + tail


def ap_start_payload(channel: int, bssid, ssid: str, key: bytes, max_stations: int = 7,
                     flags: int = 0, flags2: int = 0, power: int = 0) -> bytes:
    ssid_bytes = ssid.encode("ascii")
    if len(ssid_bytes) != 32 or len(key) != 16:
        raise ValueError("an LDN SSID is 32 hex characters and the key 16 bytes")
    # The second flag byte and the TX power byte (0.25 dBm) go only when set, so firmware without
    # them still accepts the rest.
    tail = bytes([flags2, power]) if power else bytes([flags2]) if flags2 else b""
    return bytes([channel]) + mac_bytes(bssid) + ssid_bytes + key + bytes([max_stations, flags]) + tail


@dataclass
class Info:
    version: int
    sta_mac: bytes
    ap_mac: bytes
    chip_revision: int
    text: str

    @property
    def target(self) -> str:
        """The IDF target HELLO names: "pokeldn-radio esp32c3 version=..." gives "esp32c3"."""
        words = self.text.split()
        return words[1] if len(words) > 1 and "=" not in words[1] else ""

    @property
    def firmware_version(self) -> str:
        return next((part.removeprefix("version=") for part in self.text.split()
                     if part.startswith("version=")), "")

    @classmethod
    def parse(cls, payload: bytes) -> "Info":
        return cls(payload[0], payload[1:7], payload[7:13], payload[13], payload[14:].decode(errors="replace"))


def firmware_version(info: "Info") -> tuple:
    """The board's "version=1.4.0" as (1, 4, 0); () when it names none."""
    try:
        return tuple(int(part) for part in info.firmware_version.split("."))
    except ValueError:
        return ()


@dataclass
class Link:
    up: bool
    reason: int
    mac: bytes

    @classmethod
    def parse(cls, payload: bytes) -> "Link":
        return cls(bool(payload[0]), struct.unpack_from("<H", payload, 1)[0], payload[3:9])


@dataclass
class StationJoined:
    mac: bytes
    aid: int
    key_result: int
    port_opened: bool

    @classmethod
    def parse(cls, payload: bytes) -> "StationJoined":
        return cls(payload[0:6], payload[6], struct.unpack("b", payload[7:8])[0], bool(payload[8]))


@dataclass
class StationLeft:
    mac: bytes
    reason: int

    @classmethod
    def parse(cls, payload: bytes) -> "StationLeft":
        return cls(payload[0:6], struct.unpack_from("<H", payload, 6)[0])


@dataclass
class ManagementFrame:
    channel: int
    rssi: int
    frame: bytes      # the 802.11 frame without its FCS

    @classmethod
    def parse(cls, payload: bytes) -> "ManagementFrame":
        return cls(payload[0], struct.unpack("b", payload[1:2])[0], payload[2:])


@dataclass
class BeaconState:
    stored: bool
    running: bool
    fragments: int
    length: int
    crc: int

    @classmethod
    def parse(cls, payload: bytes) -> "BeaconState":
        length, crc = struct.unpack_from("<HI", payload, 3)
        return cls(bool(payload[0]), bool(payload[1]), payload[2], length, crc)


class RadioError(Exception):
    pass


class Radio:
    """Owns one byte stream to a board (`read(n)` with a short timeout, `write(data)`). Events go to
    every subscriber from the reader thread; `request` waits for a command's reply."""

    def __init__(self, stream, log=None, on_lost=None):
        self._stream = stream
        self._log = log
        self._on_lost = on_lost   # called once, from the reader or writer thread, on link failure
        self.lost = None
        self._state_lock = threading.Lock()
        self._seen_at = time.monotonic()
        self._monitor_link = False   # enabled after open_serial finishes negotiating the rate
        self._probing = False
        self.info: Info | None = None
        self._write_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._reader = FrameReader()
        self._subscribers: list = []
        self._subscribers_lock = threading.Lock()
        self._replies: dict[int, list] = {}
        self._reply_cv = threading.Condition()
        self._closed = False
        self._out: collections.deque = collections.deque()
        self._out_cv = threading.Condition()
        self._written = self._credited = 0
        self._sending = 0  # the frame on the line; the board credits it before the write returns
        self._credit_seen = 0.0
        self._lost = 0  # bytes a resync wrote off; the board's count stays behind by them
        self._flow = False
        self.tx_dropped = self.flow_resyncs = 0
        self._usbwatch_seen: set[bytes] = set()
        # POKELDN_ESP32_TRACE=FILE records every message both ways: time, direction, type, hex.
        trace = os.environ.get("POKELDN_ESP32_TRACE")
        self._trace = open_output(trace, "a", buffering=1) if trace else None
        self._thread = threading.Thread(target=self._read_loop, name="esp32-radio", daemon=True)
        self._thread.start()
        self._writer = threading.Thread(target=self._write_loop, name="esp32-writer", daemon=True)
        self._writer.start()

    @classmethod
    def open_serial(cls, port: str, baud: int = 115200, fast_baud: int | None = None, log=None,
                    on_lost=None, check_protocol: bool = True, left_at=()):
        """`fast_baud` defaults to POKELDN_ESP32_BAUD, else `default_baud(port)` (921600, or 0 on a
        CH340 on macOS); 0 keeps the rate the board answers at. `left_at`: more rates an earlier
        process may have left the board at. `radio.info` is the board's HELLO reply."""
        env_baud = os.environ.get("POKELDN_ESP32_BAUD", "").strip()
        auto_ch340 = False
        if fast_baud is None:
            if not env_baud or env_baud.lower() == "auto":
                run_baud = default_baud(port)
                auto_ch340 = run_baud == 0
            else:
                run_baud = int(env_baud)
            fast_baud = run_baud
        else:
            run_baud = int(env_baud) if env_baud and env_baud.lower() != "auto" else 921600
        if port == "ble" or port.startswith("ble:"):
            # Bluetooth LE has no line rate: the board's BAUD would be acknowledged and ignored.
            from pokeldn.ldn import esp32_ble
            s = esp32_ble.BleStream(port[4:] or esp32_ble.NAME)
            fast_baud, left_at = 0, ()
        elif port.startswith("socket://"):
            # The iOS app's Bluetooth bridge (examples/ios): a byte stream with no line rate.
            import serial
            s = serial.serial_for_url(port, timeout=0.02, write_timeout=WRITE_TIMEOUT)
            fast_baud, left_at = 0, ()
        else:
            import serial
            s = serial.Serial()
            s.port = port
            s.baudrate = baud
            s.timeout = 0.02
            s.write_timeout = WRITE_TIMEOUT
            # Most ESP32 boards reset on a DTR/RTS edge; keep both released so opening does not.
            s.dtr = False
            s.rts = False
            s.open()
        radio = cls(s, log=log, on_lost=on_lost)
        # Windows opens a COM port exclusively: a handle left open here refuses the retry
        # (PermissionError 13, Access is denied).
        try:
            # A classic board keeps the last run's BAUD until it resets, and opening the port does
            # not reset it. docs/hardware_esp32.md, Running.
            info = radio._find_rate([baud, fast_baud, run_baud, *RUN_BAUDS, *left_at])
            if log and s.baudrate != baud:
                log(f"[esp32] the board answered at {s.baudrate} baud")
            if log and auto_ch340 and info.target != "esp32s2":
                log(f"[esp32] CH340 on macOS: keeping {s.baudrate} baud (set Serial speed in Settings or POKELDN_ESP32_BAUD to override)")
            # The S2's TinyUSB CDC has no line rate: its BAUD would be acknowledged and ignored.
            if info.target != "esp32s2" and fast_baud and fast_baud != s.baudrate:
                prev_baud = s.baudrate
                radio.request(CMD_BAUD, struct.pack("<I", fast_baud), MSG_RESULT)
                radio._set_rate(fast_baud)
                # A HELLO that reaches the board while it is still switching is lost (one open in four
                # at 1500000), so retry it as the first one is.
                for attempt in range(5):
                    try:
                        info = Info.parse(radio.request(CMD_HELLO, b"", MSG_INFO, timeout=0.5))
                        break
                    except RadioError:
                        if attempt == 4:
                            raise RadioError(
                                f"board did not answer after switching from {prev_baud} to {fast_baud} baud "
                                "(try a lower Serial speed in Settings or POKELDN_ESP32_BAUD=0)"
                            ) from None
            if check_protocol and info.version != PROTOCOL_VERSION:
                raise RadioError(f"board speaks protocol {info.version}, host speaks {PROTOCOL_VERSION}")
        except BaseException:
            radio.close()
            raise
        radio.info = info
        radio._seen_at = time.monotonic()
        radio._monitor_link = True
        if firmware_version(info) >= ALIVE_FIRMWARE:
            threading.Thread(target=radio._keep_alive, name="esp32-alive", daemon=True).start()
        if radio._trace:
            # The board's counters (tx_eth_failed, wire_dropped) land in the trace every 5 s.
            threading.Thread(target=radio._poll_status, name="esp32-status", daemon=True).start()
        return radio

    def _find_rate(self, rates) -> Info:
        """HELLO at each rate in turn. Five passes also outlast a board that resets on open (a
        CP2102 on macOS): a HELLO sent during its boot is lost."""
        rates = [rate for rate in dict.fromkeys(rates) if rate]
        for attempt in range(5):
            for rate in rates:
                if self._stream.baudrate != rate:
                    self._set_rate(rate)
                try:
                    return Info.parse(self.request(CMD_HELLO, b"", MSG_INFO, timeout=0.5))
                except RadioError:
                    if self.lost is not None or (attempt == 4 and rate == rates[-1]):
                        raise

    def _set_rate(self, rate: int) -> None:
        if not self.drain():
            raise RadioError(f"USB output did not drain: {self.lost or 'timed out'}")
        # Serial.flush() has no timeout, even with write_timeout set. Wait for the driver's
        # output queue explicitly so a silent but still enumerated device cannot hang rate search.
        deadline = time.monotonic() + WRITE_TIMEOUT
        while getattr(self._stream, "out_waiting", 0):
            if self._closed or time.monotonic() >= deadline:
                raise RadioError(f"USB output did not drain: {self.lost or 'timed out'}")
            time.sleep(0.01)
        self._stream.baudrate = rate

    def _keep_alive(self) -> None:
        while not self._closed:
            try:
                self.send(CMD_ALIVE)
            except Exception:
                return
            time.sleep(ALIVE_EVERY)

    def _poll_status(self) -> None:
        while not self._closed:
            time.sleep(5)
            try:
                self.send(CMD_STATUS)
            except Exception:
                return

    def close(self) -> None:
        if self._log and self.info is not None and not self._closed and self.lost is None:
            try:
                for line in link_report(self.request(CMD_STATUS, b"", MSG_STATUS, timeout=1.0).decode(errors="replace")):
                    self._log(line)
            except Exception:
                pass
        with self._state_lock:
            self._closed = True
        with self._out_cv:
            self._out_cv.notify_all()
        self._writer.join(timeout=1)
        self._thread.join(timeout=1)
        close = getattr(self._stream, "close", None)
        if close:
            close()
        if self._trace:
            self._trace.close()
            self._trace = None

    def subscribe(self, callback) -> None:
        with self._subscribers_lock:
            self._subscribers.append(callback)

    def unsubscribe(self, callback) -> None:
        with self._subscribers_lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def send(self, msg_type: int, payload: bytes = b"") -> None:
        """Queue one command for the writer thread; never blocks."""
        frame = encode_frame(msg_type, payload)
        if msg_type == CMD_HELLO:
            # Ends a partial frame a closed client or a HELLO at another rate left in the board's
            # decoder; the firmware skips an empty frame (wire.c reader).
            frame = b"\x00" + frame
        with self._out_cv:
            if self._closed:
                return
            if len(self._out) >= QUEUE_LIMIT and msg_type in (CMD_ETH_TX, CMD_RAW_TX):
                self.tx_dropped += 1
                return
            self._out.append((msg_type, payload, frame))
            self._out_cv.notify_all()

    def drain(self, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + timeout
        with self._out_cv:
            while self._out or self._writing:
                left = deadline - time.monotonic()
                if left <= 0 or self._closed:
                    return False
                self._out_cv.wait(left)
        return not self._closed

    _writing = False

    def _write_loop(self) -> None:
        while True:
            silent = False
            with self._out_cv:
                while not self._out and not self._closed:
                    self._out_cv.wait()
                if self._closed:
                    return
                msg_type, payload, frame = self._out.popleft()
                self._writing = True
                last, since = self._credited, time.monotonic()
                # A HELLO restarts the board's count, so it waits until nothing is in flight.
                while (self._flow and not self._closed
                       and (self._written > self._credited if msg_type == CMD_HELLO
                            else self._written - self._credited + len(frame) > FLOW_WINDOW)):
                    quiet = time.monotonic() - since
                    if self._credited != last:
                        last, since = self._credited, time.monotonic()
                    elif ((quiet > FLOW_STALL and self._credit_seen > since + FLOW_STALL * 2 / 3)
                          or quiet > FLOW_BLIND):
                        if time.monotonic() - self._seen_at > FLOW_BLIND:
                            silent = True
                            break
                        # Bytes the board never counted (lost on the line) would hold the window
                        # shut for good.
                        self.flow_resyncs += 1
                        self._record("!", MSG_CREDIT, struct.pack("<II", self._written & 0xFFFFFFFF,
                                                                  self._credited & 0xFFFFFFFF))
                        self._lost += self._written - self._credited
                        self._credited = self._written
                        break
                    self._out_cv.wait(0.05)
                if self._closed:
                    self._writing = False
                    self._out_cv.notify_all()
                    return
                self._sending = len(frame)
            if silent:
                self._lose(RadioError("The board stopped answering over USB"))
                return
            self._record(">", msg_type, payload)
            try:
                with self._write_lock:
                    written = self._stream.write(frame)
                    # In-process streams may return None; pyserial returns the number written.
                    if written is not None and written != len(frame):
                        raise RadioError(f"short USB write: {written} of {len(frame)} bytes")
            except Exception as e:
                self._lose(e)
                return
            with self._out_cv:
                self._written += len(frame)
                self._sending = 0
                if msg_type == CMD_HELLO:
                    # The board restarts its count after a HELLO's delimiter and answers CREDIT 0
                    # (firmware wire_credit_reset); the window stays shut across it.
                    self._written = self._credited = self._lost = 0
                self._writing = False
                self._out_cv.notify_all()

    def request(self, msg_type: int, payload: bytes, reply_type: int, timeout: float = 3.0) -> bytes:
        """Sends a command and returns the payload of the next `reply_type` message. A MSG_RESULT
        reply is checked: it must name this command and carry code 0."""
        with self._request_lock:
            return self._request(msg_type, payload, reply_type, timeout)

    def _request(self, msg_type: int, payload: bytes, reply_type: int, timeout: float) -> bytes:
        with self._reply_cv:
            if self.lost is not None:
                raise RadioError(f"the board left USB: {self.lost}")
            self._replies[reply_type] = []
        self.send(msg_type, payload)
        deadline = time.monotonic() + timeout
        with self._reply_cv:
            while True:
                pending = self._replies.get(reply_type, [])
                while pending:
                    reply = pending.pop(0)
                    if reply_type != MSG_RESULT:
                        del self._replies[reply_type]
                        return reply
                    if reply[0] != msg_type:
                        continue
                    del self._replies[reply_type]
                    code = struct.unpack_from("<i", reply, 1)[0]
                    if code:
                        raise RadioError(f"command 0x{msg_type:02x} failed: {code:#x}")
                    return reply
                if self.lost is not None:
                    self._replies.pop(reply_type, None)
                    raise RadioError(f"the board left USB: {self.lost}")
                left = deadline - time.monotonic()
                if left <= 0 or not self._reply_cv.wait(left):
                    self._replies.pop(reply_type, None)
                    raise RadioError(f"no reply 0x{reply_type:02x} to command 0x{msg_type:02x}")

    def _read_loop(self) -> None:
        while not self._closed:
            try:
                # pyserial's read(n) waits for n bytes or the timeout (31.25 ms on Windows).
                data = self._stream.read(getattr(self._stream, "in_waiting", 4096) or 1)
            except Exception as e:
                if not self._closed:
                    self._lose(e)
                return
            for msg_type, payload in self._reader.feed(data):
                self._dispatch(msg_type, payload)
            if self._monitor_link and not self._closed:
                quiet = time.monotonic() - self._seen_at
                if quiet > LINK_SILENCE:
                    self._lose(RadioError("The board stopped answering over USB"))
                    return
                if quiet > LINK_PROBE_AFTER and not self._probing:
                    self._probing = True
                    self.send(CMD_STATUS)

    def _lose(self, error: Exception) -> None:
        # Read, write and liveness failures share one transition and notify the run once.
        with self._state_lock:
            if self._closed:
                return
            self.lost = error
            self._closed = True
        if self._log:
            self._log(f"[esp32] USB link failed: {error}")
        with self._out_cv:
            self._out.clear()
            self._writing = False
            self._out_cv.notify_all()
        with self._reply_cv:
            self._reply_cv.notify_all()
        if self._on_lost:
            self._on_lost(error)

    def _record(self, direction: str, msg_type: int, payload: bytes) -> None:
        if self._trace:
            self._trace.write(f"{time.time():.6f} {direction} {msg_type:02x} {payload.hex()}\n")

    def _dispatch(self, msg_type: int, payload: bytes) -> None:
        self._seen_at = time.monotonic()
        self._probing = False
        if msg_type == MSG_CREDIT and len(payload) == 4:
            credit = struct.unpack("<I", payload)[0]
            self._record("<", msg_type, payload)
            with self._out_cv:
                # A CREDIT may count part of the frame still on the line (docs/hardware_esp32.md).
                sent = self._written + self._sending
                # The board counts in a u32 (wire.c s_consumed): one update stream passes 4 GiB.
                credit += max(0, sent - credit) >> 32 << 32
                self._credit_seen = time.monotonic()
                # More than was written since the HELLO is a count from before it. A count past
                # what the written-off bytes allow means a resync wrote off bytes the board had.
                if credit <= sent:
                    self._lost = min(self._lost, sent - credit)
                    self._credited = max(self._credited, credit + self._lost)
                    self._flow = True
                    self._out_cv.notify_all()
            return
        self._record("<", msg_type, payload)
        if msg_type == MSG_LOG and self._log and not self._repeated(payload):
            self._log(f"[esp32] {payload.decode(errors='replace')}")
        if msg_type == MSG_BUTTON and len(payload) == 6 and self._log:
            self._log(f"[esp32] BOOT button, mark {struct.unpack_from('<H', payload, 4)[0]}")
        with self._reply_cv:
            if msg_type in self._replies:
                self._replies[msg_type].append(payload)
                self._reply_cv.notify_all()
        with self._subscribers_lock:
            subscribers = list(self._subscribers)
        for callback in subscribers:
            callback(msg_type, payload)

    def _repeated(self, line: bytes) -> bool:
        """True for a usbwatch report line this link already logged: every HELLO repeats it."""
        if not line.startswith(b"usbwatch:"):
            return False
        # "reset reason N, up T ms" carries the uptime at this HELLO: the same reset each time.
        key = re.sub(rb", up \d+ ms$", b"", line)
        if key in self._usbwatch_seen:
            return True
        self._usbwatch_seen.add(key)
        return False

    def hello(self) -> Info:
        info = Info.parse(self.request(CMD_HELLO, b"", MSG_INFO))
        if info.version != PROTOCOL_VERSION:
            raise RadioError(f"board speaks protocol {info.version}, host speaks {PROTOCOL_VERSION}")
        return info

    def set_channel(self, channel: int) -> None:
        self.request(CMD_CHANNEL, bytes([channel]), MSG_RESULT)

    def sta_join(self, channel: int, bssid, ssid: str, key: bytes, mac=bytes(6), rate: int = 0,
                 power: int = 0, flags: int = 0) -> None:
        self.request(CMD_STA_JOIN, sta_join_payload(channel, bssid, ssid, key, mac, rate, power, flags),
                     MSG_RESULT)

    def ap_start(self, channel: int, bssid, ssid: str, key: bytes, max_stations: int = 7,
                 flags: int = 0, flags2: int = 0, power: int = 0) -> None:
        self.request(CMD_AP_START, ap_start_payload(channel, bssid, ssid, key, max_stations, flags, flags2,
                                                    power), MSG_RESULT, timeout=5.0)

    def stop(self) -> None:
        self.request(CMD_STOP, b"", MSG_RESULT, timeout=5.0)

    def beacon_state(self) -> BeaconState:
        return BeaconState.parse(self.request(CMD_BEACON, bytes([BEACON_QUERY]), MSG_BEACON))

    def store_beacon(self, image: bytes) -> BeaconState:
        """Writes a portable beacon image in place of the stored one and reads it back."""
        for offset in range(0, len(image), BEACON_CHUNK):
            self.request(CMD_BEACON, struct.pack("<BI", BEACON_WRITE, offset)
                         + image[offset:offset + BEACON_CHUNK], MSG_RESULT)
        self.request(CMD_BEACON, struct.pack("<BH", BEACON_COMMIT, len(image)), MSG_RESULT, timeout=5.0)
        state = self.beacon_state()
        if (state.length, state.crc) != (len(image), zlib.crc32(image)):
            raise RadioError(f"the board kept {state.length} bytes, crc {state.crc:#010x}, "
                             f"not the {len(image)} sent")
        return state

    def erase_beacon(self) -> None:
        self.request(CMD_BEACON, bytes([BEACON_ERASE]), MSG_RESULT, timeout=5.0)

    def start_beacon(self) -> None:
        self.request(CMD_BEACON, bytes([BEACON_START]), MSG_RESULT, timeout=5.0)

    def kick(self, mac, reason: int = 1) -> None:
        self.request(CMD_AP_KICK, mac_bytes(mac) + struct.pack("<H", reason), MSG_RESULT)

    def send_ethernet(self, frame: bytes) -> None:
        self.send(CMD_ETH_TX, frame)

    def send_raw(self, frame: bytes) -> None:
        self.send(CMD_RAW_TX, frame)

    def sniff(self, channel: int, mac) -> None:
        """Every management and data frame to or from `mac` on `channel`, whole, as RX_MGMT."""
        self.request(CMD_SNIFF, bytes([channel]) + mac_bytes(mac), MSG_RESULT, timeout=5.0)

    def bench(self, total: int, size: int = 1400, timeout: float = 60.0) -> dict:
        """Asks the board for `total` bytes in `size`-byte messages as fast as the link carries
        them. -> {bytes, messages, missing, rejected, seconds, board_seconds, rate}."""
        got, done = [], threading.Event()
        state = {"first": None, "last": None, "board_us": None}
        rejected = self._reader.rejected

        def on_message(msg_type, payload):
            if msg_type != MSG_BENCH:
                return
            now = time.monotonic()
            seq = struct.unpack_from("<I", payload)[0]
            if seq == 0xFFFFFFFF:
                state["board_us"] = struct.unpack_from("<I", payload, 4)[0]
                done.set()
                return
            state["first"] = state["first"] or now
            state["last"] = now
            got.append((seq, len(payload)))

        self.subscribe(on_message)
        try:
            self.request(CMD_BENCH, struct.pack("<IH", total, size), MSG_RESULT)
            done.wait(timeout)
        finally:
            self.unsubscribe(on_message)
        received = sum(n for _, n in got)
        expected = -(-total // size)
        seconds = (state["last"] - state["first"]) if len(got) > 1 else 0.0
        return {"bytes": received, "messages": len(got),
                "missing": expected - len({seq for seq, _ in got}),
                "rejected": self._reader.rejected - rejected, "seconds": seconds,
                "board_seconds": (state["board_us"] or 0) / 1e6,
                "rate": received / seconds if seconds else 0.0}

    def led(self, pattern: str, peak: int = 255, period_ms: int = 0, duration_ms: int = 0) -> None:
        """Shows `pattern` for duration_ms (0: until the next call); a period of 0 is the pattern's
        default. A board flashed before the LED command answers RadioError 0x106."""
        self.request(CMD_LED, led_payload(pattern, peak, period_ms, duration_ms), MSG_RESULT)

    def status(self) -> str:
        return self.request(CMD_STATUS, b"", MSG_STATUS).decode(errors="replace")
