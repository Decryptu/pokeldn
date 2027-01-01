"""The USB Wi-Fi adapter radio: ldnd 0.0.5's wire format against a scripted ldnd, the interface bookkeeping on
its kernel, the station bridge, and the ldnd.exe setup the Plugins page shows."""
import struct
from types import SimpleNamespace

import pytest
import trio

ft = pytest.importorskip("flet")
from ldn import wlan
from netlink import nl80211, route
from trio.testing import memory_stream_pair

from pokeldn.app import settings
from pokeldn.ldn import ldnd, ldnd_daemon, radios

NLMSG_ERROR = 2
PID = 4321


async def exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = await stream.receive_some(size - len(data))
        if not chunk:
            raise EOFError("peer closed")
        data.extend(chunk)
    return bytes(data)


async def frame(stream):
    op, sid, a0, a1, a2, size = ldnd.HEADER.unpack(await exact(stream, ldnd.HEADER.size))
    return op, sid, (a0, a1, a2), await exact(stream, size) if size else b""


async def send(stream, op, sid, a0=0, blob=b""):
    # In 5-byte pieces, so the client must reassemble frames.
    # A client that has closed drops what was still owed to it (a setsockopt's reply it never waits for), as a
    # write to a closed pipe does in daemon.c.
    wire = ldnd.HEADER.pack(op, sid, a0, 0, 0, len(blob)) + blob
    try:
        for start in range(0, len(wire), 5):
            await stream.send_all(wire[start:start + 5])
    except trio.BrokenResourceError:
        pass


class ScriptedLdnd:
    """Answers socket set-up as daemon.c does, records every frame, and answers netlink requests with an ACK."""

    def __init__(self, stream):
        self.stream = stream
        self.frames = []
        self.sockets = {}

    async def run(self):
        while True:
            try:
                op, sid, args, blob = await frame(self.stream)
            except EOFError:
                return
            self.frames.append((op, sid, args, blob))
            if op == ldnd.OP_SOCKET:
                self.sockets[sid] = args
                await send(self.stream, ldnd.OP_REPLY, sid, 1 if sid == 99 else 0)
            elif op in (ldnd.OP_BIND, ldnd.OP_SETSOCKOPT, ldnd.OP_START):
                await send(self.stream, ldnd.OP_REPLY, sid)
            elif op == ldnd.OP_GETSOCKNAME:
                await send(self.stream, ldnd.OP_REPLY, sid, blob=ldnd.sockaddr_nl(PID))
            elif op == ldnd.OP_SENDTO and self.sockets[sid][0] == ldnd.AF_NETLINK:
                length, kind, flags, seq, pid = struct.unpack_from("IHHII", blob)
                ack = struct.pack("IHHII", 36, NLMSG_ERROR, 0, seq, pid) + struct.pack("i", 0) + blob[:16]
                await send(self.stream, ldnd.OP_DATA, sid, blob=ack)


def run_with_peer(body):
    async def main():
        client, server = memory_stream_pair()
        peer = ScriptedLdnd(server)
        with trio.fail_after(10):
            async with trio.open_nursery() as nursery:
                nursery.start_soon(peer.run)
                async with ldnd.connect(stream=client) as daemon:
                    await body(daemon, peer)
                # connect() closed the pipe: the peer reads what was flushed, then sees the end and returns.
        return peer
    return trio.run(main)


def test_frames_are_daemon_c_s_21_byte_header():
    assert ldnd.HEADER.size == 21
    assert ldnd.pack(ldnd.OP_SENDTO, 3, 7, blob=b"ab") == bytes([6]) + struct.pack("<IIIII", 3, 7, 0, 0, 2) + b"ab"
    with pytest.raises(ValueError):
        ldnd.pack(ldnd.OP_SENDTO, 1, blob=bytes(ldnd.MAX_BLOB + 1))


def test_socket_addresses_use_linux_layouts():
    assert ldnd.sockaddr_nl(PID, 0) == struct.pack("<HHII", 16, 0, PID, 0)
    ll = ldnd.sockaddr_ll(5)
    assert len(ll) == 20 and ll[:2] == b"\x11\0" and ll[2:4] == b"\0\x03" and ll[4:8] == b"\5\0\0\0"


def test_netlink_requests_go_through_one_of_ldnd_s_sockets():
    async def body(daemon, peer):
        async with ldnd._netlink(daemon, ldnd.NETLINK_ROUTE) as sock:
            await sock.noop()
            assert sock._pid == PID

    peer = run_with_peer(body)
    ops = [(op, sid) for op, sid, _, _ in peer.frames]
    assert ops[:6] == [(ldnd.OP_SOCKET, 1), (ldnd.OP_SETSOCKOPT, 1), (ldnd.OP_SETSOCKOPT, 1),
                       (ldnd.OP_BIND, 1), (ldnd.OP_GETSOCKNAME, 1), (ldnd.OP_START, 1)]
    assert peer.frames[0][2] == (ldnd.AF_NETLINK, ldnd.SOCK_DGRAM, ldnd.NETLINK_ROUTE)
    assert peer.frames[1][2][:2] == (ldnd.SOL_NETLINK, ldnd.NETLINK_CAP_ACK)
    assert (ldnd.OP_SENDTO, 1) in ops and ops[-1] == (ldnd.OP_CLOSE, 1)


def test_packet_sockets_deliver_data_and_close():
    async def body(daemon, peer):
        channel = await ldnd.packet_channel(daemon, 7)
        assert peer.frames[0][2] == (ldnd.AF_PACKET, ldnd.SOCK_RAW, 0x0300)
        assert peer.frames[1][3] == ldnd.sockaddr_ll(7)
        await send(peer.stream, ldnd.OP_DATA, channel.sid, blob=b"frame")
        assert await channel.recv() == b"frame"
        await channel.send(b"out")
        channel.close()
        with pytest.raises(ConnectionError):
            await channel.recv()

    peer = run_with_peer(body)
    assert (ldnd.OP_SENDTO, 1, (0, 0, 0), b"out") in peer.frames
    assert peer.frames[-1][:2] == (ldnd.OP_CLOSE, 1)


def test_monitor_sets_mtu_over_netlink_before_opening_its_packet_socket():
    async def body(daemon, peer):
        async with ldnd.route_connect(daemon) as router:
            made = factory([])
            made._daemon, made._router = daemon, router
            async with made.create_monitor("phy0", "ldn-mon") as monitor:
                await monitor.send_frame(wlan.DataFrame(payload=bytes(1508)))

    peer = run_with_peer(body)
    commands = [(op, sid, blob) for op, sid, _, blob in peer.frames
                if op in (ldnd.OP_SENDTO, ldnd.OP_SOCKET)]
    _, mtu_sid, mtu_request = commands[1]
    _, up_sid, up_request = commands[2]
    assert mtu_sid == up_sid == 1
    assert struct.unpack_from("=H", mtu_request, 4) == (route.RTM_NEWLINK,)
    assert struct.unpack_from("=iIIHHI", mtu_request, 20) == (10, 0, 0, 8, route.IFLA_MTU, 2304)
    assert struct.unpack_from("=iII", up_request, 20) == (10, wlan.IFF_UP, wlan.IFF_UP)
    assert commands[3][:2] == (ldnd.OP_SOCKET, 2)
    assert commands[4][:2] == (ldnd.OP_SENDTO, 2)
    assert len(commands[4][2]) == 1540


def test_a_refused_socket_is_an_error_and_a_lost_pipe_releases_waiters():
    async def main():
        client, server = memory_stream_pair()
        async with ldnd.connect(stream=client) as daemon:
            daemon.next_sid = 99
            peer = ScriptedLdnd(server)
            async with trio.open_nursery() as nursery:
                nursery.start_soon(peer.run)
                with pytest.raises(ldnd.DaemonError, match="SID_TAKEN"):
                    await daemon.open(ldnd.AF_PACKET, ldnd.SOCK_RAW, 0x0300)
                nursery.cancel_scope.cancel()
            waiting, failed = trio.Event(), []

            async def ask():
                waiting.set()
                with pytest.raises(ConnectionError, match="ldnd closed the connection"):
                    await daemon.request("bind()", ldnd.OP_BIND, 5)
                failed.append(True)

            async with trio.open_nursery() as nursery:
                nursery.start_soon(ask)
                await waiting.wait()
                await server.aclose()
            assert failed
    trio.run(main)


class FakePort:
    def __init__(self):
        self.written = []
        self.out_send, self.out = trio.open_memory_channel(10)

    async def write(self, frame):
        self.written.append(frame)

    async def read(self):
        return await self.out.receive()


class FakeChannel:
    def __init__(self):
        self.sent = []
        self.in_send, self.incoming = trio.open_memory_channel(10)

    async def recv(self):
        return await self.incoming.receive()

    async def send(self, data):
        self.sent.append(data)


def test_the_station_bridge_drops_its_own_echoed_frames():
    own = wlan.MACAddress("02:00:00:00:00:01")
    peer = bytes.fromhex("020000000002")

    async def main():
        port, channel = FakePort(), FakeChannel()
        async with trio.open_nursery() as nursery:
            nursery.start_soon(ldnd.bridge, port, channel, own)
            echo = bytes(6) + bytes(own) + b"\x08\x00" + b"mine"
            theirs = bytes(own) + peer + b"\x08\x00" + b"theirs"
            channel.in_send.send_nowait(echo)
            channel.in_send.send_nowait(theirs)
            port.out_send.send_nowait(b"outbound")
            await trio.testing.wait_all_tasks_blocked()
            nursery.cancel_scope.cancel()
        return port, channel

    port, channel = trio.run(main)
    assert port.written == [bytes(own) + peer + b"\x08\x00" + b"theirs"]
    assert channel.sent == [b"outbound"]


class FakeWlan:
    """nl80211 as ldnd's kernel answers it: phy0 holding `interfaces`."""

    def __init__(self, interfaces):
        self.interfaces = interfaces
        self.deleted, self.created = [], []

    async def request(self, cmd, attrs=None, flags=0):
        if cmd == nl80211.NL80211_CMD_GET_WIPHY:
            return [SimpleNamespace(attributes={nl80211.NL80211_ATTR_WIPHY_NAME: "phy0", nl80211.NL80211_ATTR_WIPHY: 0})]
        if cmd == nl80211.NL80211_CMD_GET_INTERFACE:
            return [SimpleNamespace(attributes=a) for a in self.interfaces]
        if cmd == nl80211.NL80211_CMD_DEL_INTERFACE:
            index = attrs[nl80211.NL80211_ATTR_IFINDEX]
            self.deleted.append(index)
            self.interfaces = [a for a in self.interfaces if a[nl80211.NL80211_ATTR_IFINDEX] != index]
            return []
        if cmd == nl80211.NL80211_CMD_NEW_INTERFACE:
            index = 10 + len(self.created)
            made = {**attrs, nl80211.NL80211_ATTR_IFINDEX: index, nl80211.NL80211_ATTR_MAC: bytes(6)}
            self.created.append(made)
            self.interfaces.append(made)
            return [SimpleNamespace(attributes=made)]
        raise AssertionError(cmd)


class FakeRouter:
    async def update_link(self, *args):
        pass


def interface(index, name, kind):
    return {nl80211.NL80211_ATTR_WIPHY: 0, nl80211.NL80211_ATTR_IFINDEX: index,
            nl80211.NL80211_ATTR_IFNAME: name, nl80211.NL80211_ATTR_IFTYPE: kind}


def factory(interfaces):
    made = ldnd.Factory.__new__(ldnd.Factory)
    made._wlan, made._router, made._in_use, made.tap = FakeWlan(interfaces), FakeRouter(), set(), None
    return made


def test_a_leftover_interface_of_the_same_name_and_type_is_reused_and_others_are_removed():
    station, ap = nl80211.NL80211_IFTYPE_STATION, nl80211.NL80211_IFTYPE_AP
    made = factory([interface(1, "ldn", station), interface(2, "ldn-mon", nl80211.NL80211_IFTYPE_MONITOR)])

    async def main():
        async with made._create_interface("phy0", "ldn", station) as attributes:
            assert attributes[nl80211.NL80211_ATTR_IFINDEX] == 1
        async with made._create_interface("phy0", "ldn", ap) as attributes:
            assert attributes[nl80211.NL80211_ATTR_IFINDEX] == 10
            async with made._create_interface("phy0", "ldn-mon", nl80211.NL80211_IFTYPE_MONITOR, {1: 2}):
                pass          # the AP in use stays; a monitor with flags is always made anew

    trio.run(main)
    assert made._wlan.deleted == [2, 1]
    assert [a[nl80211.NL80211_ATTR_IFNAME] for a in made._wlan.created] == ["ldn", "ldn-mon"]
    assert made._in_use == set()


def test_hosting_s_radio_name_means_the_adapter_ldnd_has_open():
    made = factory([])

    async def main():
        assert await made._get_wiphy_index("ldnd") == 0       # transport.find_ap_phy names the radio
        assert await made._get_wiphy_index("phy0") == 0
        async with made._create_interface("ldnd", "ldn", nl80211.NL80211_IFTYPE_AP) as attributes:
            assert attributes[nl80211.NL80211_ATTR_WIPHY] == 0

    trio.run(main)

    async def empty(cmd, attrs=None, flags=0):
        return []
    made._wlan.request = empty
    with pytest.raises(ValueError, match="no Wi-Fi adapter open"):
        trio.run(made._get_wiphy_index, "ldnd")


def test_ldnrs_settings_and_environment_mean_ldnd(monkeypatch):
    monkeypatch.setenv("POKELDN_RADIO", "ldnrs:")
    assert radios.selected() == "ldnd"
    assert settings.Settings(radio="ldnrs").radio == "ldnd"
    monkeypatch.setenv("POKELDN_RADIO", "ldnd:")
    assert radios.join_timeout(30) == 90
    assert ldnd.pipe_path() == ldnd.DEFAULT_PIPE
    monkeypatch.setenv("POKELDN_RADIO", r"ldnd:\\.\pipe\other")
    assert ldnd.pipe_path() == r"\\.\pipe\other"


def test_use_installs_the_ldnd_factory(monkeypatch):
    installed = []
    monkeypatch.setattr(wlan, "set_factory", installed.append)
    monkeypatch.setenv("POKELDN_RADIO", "ldnd:")
    radios.use_from_environment()
    assert len(installed) == 1 and callable(installed[0])


def test_setup_finds_ldnd_and_firmware_in_the_folder(tmp_path):
    (tmp_path / "ldnd (1).exe").write_bytes(b"MZ")
    outer = tmp_path / "linux-firmware-20260810"
    inner = outer / "linux-firmware-20260810"
    inner.mkdir(parents=True)
    (inner / "WHENCE").write_text("")
    (tmp_path / "linux-firmware-20250101.zip").write_bytes(b"")
    chosen = SimpleNamespace(ldnd_exe="", ldnd_firmware="", ldnd_usb="0bda:b812")
    setup = ldnd_daemon.Setup.of(chosen, tmp_path)
    assert setup.exe == tmp_path / "ldnd (1).exe" and setup.exe_from_folder
    assert setup.firmware == inner and setup.firmware_from_folder
    assert setup.usb == "0BDA:B812"
    assert setup.command() == [str(tmp_path / "ldnd (1).exe"), "--usb", "0BDA:B812", "--firmware",
                               "linux-firmware-20260810"]
    assert setup.cwd() == str(outer)
    assert ldnd_daemon.packed_firmware(tmp_path).name == "linux-firmware-20250101.zip"


def test_setup_names_each_missing_piece(tmp_path, monkeypatch):
    monkeypatch.setattr(ldnd_daemon.sys, "platform", "win32")
    empty = SimpleNamespace(ldnd_exe="", ldnd_firmware="", ldnd_usb="not an id")
    assert ldnd_daemon.Setup.of(empty, tmp_path).problems() == ["no_exe", "no_firmware", "no_usb"]
    (tmp_path / "fw").mkdir()
    gone = SimpleNamespace(ldnd_exe=str(tmp_path / "missing.exe"), ldnd_firmware=str(tmp_path / "fw"),
                           ldnd_usb="2357:012D")
    assert ldnd_daemon.Setup.of(gone, tmp_path).problems() == ["exe_gone", "not_firmware"]
    with pytest.raises(ValueError, match="no WHENCE file"):
        ldnd_daemon.Daemon().start(ldnd_daemon.Setup.of(gone, tmp_path))
    custom = ldnd_daemon.Setup(tmp_path / "ldnd.exe", tmp_path / "fw", "2357:012D", pipe=r"\\.\pipe\other")
    assert custom.command()[-2:] == ["--socket", r"\\.\pipe\other"]


def test_usb_ids_are_normalised():
    assert ldnd_daemon.normal_usb_id(" 0bda:b812 ") == "0BDA:B812"
    assert ldnd_daemon.normal_usb_id("0bda-b812") == ""
    assert ldnd_daemon.UsbDevice("0BDA:B812", "x", "WinUSB", False).zadig
    assert not ldnd_daemon.UsbDevice("0BDA:B812", "x", "rtwlanu", True).zadig


def test_the_one_wifi_adapter_on_winusb_is_told_apart_from_other_winusb_devices():
    led = ldnd_daemon.UsbDevice("0B05:19AF", "AURA LED Controller", "WINUSB", False)
    display = ldnd_daemon.UsbDevice("1908:0102", "USB-Display", "libusb0", False)
    adapter = ldnd_daemon.UsbDevice("0BDA:B812", "USB3.0 802.11ac 1200M Adapter", "WinUSB", False)
    windows = ldnd_daemon.UsbDevice("2357:012D", "Archer T3U", "rtwlanu", True)
    assert [d.wifi for d in (led, display, adapter, windows)] == [False, False, True, True]
    assert ldnd_daemon.likely_adapter([led, display, adapter, windows]) is adapter
    assert ldnd_daemon.likely_adapter([led, display]) is None


def _texts(control):
    out = []

    def walk(c):
        if isinstance(c, ft.Text) and c.value:
            out.append(c.value)
        for name in ("content", "controls", "actions", "trailing", "label"):
            child = getattr(c, name, None)
            for x in (child if isinstance(child, list) else [child] if child is not None else []):
                if isinstance(x, ft.Control):
                    walk(x)
        if isinstance(c, ft.Button) and isinstance(c.content, str):
            out.append(c.content)
    walk(control)
    return out


def _wait_for_lookup():
    """The card lists the adapters on a thread; the test's app runs its UI calls on that thread."""
    import threading
    for thread in threading.enumerate():
        if thread.name == "usb-adapters":
            thread.join(5)


def _app(tmp_path, monkeypatch, **chosen):
    from pokeldn.app import settings as settings_module
    monkeypatch.setattr(settings_module, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    monkeypatch.setattr(ldnd_daemon, "usb_devices", lambda: [
        ldnd_daemon.UsbDevice("0BDA:B812", "Realtek 8812BU", "WinUSB", False)])
    monkeypatch.setattr(ldnd_daemon, "folder", lambda: tmp_path / "ldnd")
    monkeypatch.setattr(radios.sys, "platform", "win32")
    s = settings.Settings(radio="ldnd", **chosen)
    return SimpleNamespace(settings=s, navigate=lambda *a, **k: None, ui=lambda f: f(), plugin_updates={},
                           plugin_update_listeners=[], ldnd_listeners=[], ldnd=ldnd_daemon.Daemon(),
                           page=SimpleNamespace(show_dialog=lambda d: None, pop_dialog=lambda: None))




def test_the_plugins_page_walks_through_the_adapter_setup(tmp_path, monkeypatch):
    from gui.views import plugins as view
    app = _app(tmp_path, monkeypatch)
    page = view.PluginsView(app)
    _wait_for_lookup()
    texts = _texts(page.column)
    assert "USB Wi-Fi adapter" in texts and "Not set up" in texts
    assert "ldnd.exe 0.0.5" in texts and "Zadig" in texts and "linux-firmware" in texts
    assert any(t.startswith("No ldnd.exe yet") for t in texts)
    assert app.settings.ldnd_usb == "0BDA:B812"      # the one adapter on WinUSB is picked for the player
    assert app.ldnd_listeners                         # ldnd's output re-renders the card


def test_the_checklist_says_start_opens_ldnd_once_it_is_set_up(tmp_path, monkeypatch):
    from gui.views.games import SessionPanel
    app = _app(tmp_path, monkeypatch, ldnd_usb="0BDA:B812")
    panel = SimpleNamespace(app=app)
    monkeypatch.setattr(ldnd, "pipe_exists", lambda path=ldnd.DEFAULT_PIPE: False)
    monkeypatch.setattr("gui.board.ports", lambda: [])
    state, what, how, page = SessionPanel.ldnd_check(panel)
    assert (state, page) == ("block", "plugins") and "Finish its setup" in how
    (tmp_path / "ldnd" / "linux-firmware-1").mkdir(parents=True)
    (tmp_path / "ldnd" / "linux-firmware-1" / "WHENCE").write_text("")
    (tmp_path / "ldnd" / "ldnd.exe").write_bytes(b"MZ")
    assert SessionPanel.ldnd_check(panel)[:2] == ("ok", "Radio: USB Wi-Fi adapter (Start opens ldnd.exe)")
    monkeypatch.setattr(ldnd, "pipe_exists", lambda path=ldnd.DEFAULT_PIPE: True)
    assert SessionPanel.ldnd_check(panel)[0] == "ok" and "running" in SessionPanel.ldnd_check(panel)[1]


def test_back_on_the_board_the_page_offers_the_adapter_and_switching_works(tmp_path, monkeypatch):
    from gui.views import plugins as view
    app = _app(tmp_path, monkeypatch)
    page = view.PluginsView(app)
    page.say = lambda *a, **k: None
    _wait_for_lookup()
    for radio in ("", "ldnd", ""):        # board -> adapter -> board, as the dropdown does
        page._set_radio(radio)
        texts = _texts(page.column)
        assert app.settings.radio == radio
        assert ("No board? Use a USB Wi-Fi adapter" in texts) == (radio == "")
        assert ("USB Wi-Fi adapter" in texts) == (radio == "ldnd")


def test_a_pipe_read_error_wakes_waiters_with_its_own_message():
    class BrokenStream:
        async def receive_some(self, count):
            raise OSError("pipe broken")

        async def send_all(self, data):
            pass

        async def aclose(self):
            pass

    async def main():
        async with ldnd.connect(stream=BrokenStream()) as daemon:
            with pytest.raises(ConnectionError, match="ldnd's pipe failed: pipe broken"):
                await daemon.request("bind()", ldnd.OP_BIND, 1)

    trio.run(main)


def test_monitor_closes_its_base_socket_and_setup_unwraps_chosen_firmware(tmp_path):
    import gc

    async def make():
        monitor = ldnd.Monitor(None, FakeWlan([]), FakeRouter(), "ldn-mon", 3, wlan.MACAddress("02:00:00:00:00:01"))
        assert monitor._socket is None

    trio.run(make)
    gc.collect()
    outer = tmp_path / "linux-firmware-20260810"
    inner = outer / "linux-firmware-20260810"
    inner.mkdir(parents=True)
    (inner / "WHENCE").write_text("")
    chosen = SimpleNamespace(ldnd_exe="", ldnd_firmware=str(outer), ldnd_usb="0bda:b812")
    assert ldnd_daemon.Setup.of(chosen, tmp_path).firmware == inner


def test_stopping_while_starting_does_not_overwrite_stopped_message(tmp_path, monkeypatch):
    from gui.views import plugins as view
    app = _app(tmp_path, monkeypatch, ldnd_usb="0BDA:B812")
    page = view.PluginsView(app)
    _wait_for_lookup()
    stop_called = []
    monkeypatch.setattr(app.ldnd, "start", lambda setup: None)
    monkeypatch.setattr(app.ldnd, "stop", lambda: stop_called.append(True))
    monkeypatch.setattr(app.ldnd, "wait_ready", lambda: (page.ldnd._stop(None), False)[1])
    monkeypatch.setattr(app.ldnd, "state", lambda: "off")
    monkeypatch.setattr(app.ldnd, "running", lambda: False)
    page.ldnd._start(None)
    import threading
    for thread in threading.enumerate():
        if thread.name == "ldnd-wait":
            thread.join(5)
    assert stop_called and page.ldnd.message == "Stopped ldnd.exe."
