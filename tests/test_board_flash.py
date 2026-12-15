"""Chip detection and merged-image checks before the first flash write."""
import sys
from pathlib import Path
from queue import Empty, Queue
from types import SimpleNamespace

import esptool
import pytest

from gui import board
from pokeldn.ldn import esp32


# ESP-IDF image format: one four-byte RAM segment, checksum 0xeb, no SHA digest.
# Chip IDs and bootloader offsets come from esptool's ROM definitions.
BOOTLOADERS = {
    "ESP32": bytes.fromhex(
        "e9 01 00 20 00000040 ff000000 0000 00 0000 ffff 00000000 00 "
        "0000fb3f 04000000 01020304 0000000000000000000000 eb"),
    "ESP32-S2": bytes.fromhex(
        "e9 01 00 20 00000040 ff000000 0200 00 0000 ffff 00000000 00 "
        "0000fb3f 04000000 01020304 0000000000000000000000 eb"),
    "ESP32-S3": bytes.fromhex(
        "e9 01 00 20 00000040 ff000000 0900 00 0000 ffff 00000000 00 "
        "0000c93f 04000000 01020304 0000000000000000000000 eb"),
    "ESP32-C3": bytes.fromhex(
        "e9 01 00 20 00000040 ff000000 0500 00 0000 ffff 00000000 00 "
        "0000c83f 04000000 01020304 0000000000000000000000 eb"),
    "ESP32-C6": bytes.fromhex(
        "e9 01 00 20 00000040 ff000000 0d00 00 0000 ffff 00000000 00 "
        "00008040 04000000 01020304 0000000000000000000000 eb"),
}


@pytest.mark.parametrize("protocol,text,release,compatible,ble,kind", [
    (1, b"pokeldn-radio esp32c3 version=1.0.0 idf=v6.1", "1.0.0", True, False, "radio"),
    (1, b"pokeldn-radio esp32 version=0.9.9 idf=v6.1", "0.9.9", True, False, "radio"),
    (1, b"pokeldn-radio esp32s2 version=1.0.0 idf=v6.1", "1.0.0", True, False, "radio"),
    (1, b"pokeldn-radio esp32s3 idf=v6.1", "", True, False, "radio"),
    (2, b"pokeldn-radio esp32 version=2.0.0 idf=v6.1", "2.0.0", False, False, "radio"),
    # What a XIAO ESP32C6 running the Bluetooth build answered over USB.
    (1, b"pokeldn-radio esp32c6 version=1.6.2 idf=v6.1-dirty link=ble", "1.6.2", True, True, "radio_ble"),
    # radio.c send_info in a POKELDN_DISPLAY=E32R40T, IDEASPARK19, SZPI and STICKS3 build.
    (1, b"pokeldn-radio esp32 version=1.7.0 idf=v6.1 display=e32r40t", "1.7.0", True, False, "radio_e32r40t"),
    (1, b"pokeldn-radio esp32 version=1.7.0 idf=v6.1 display=ideaspark19", "1.7.0", True, False, "radio_ideaspark19"),
    (1, b"pokeldn-radio esp32s3 version=1.7.0 idf=v6.1 display=szpi", "1.7.0", True, False, "radio_szpi"),
    (1, b"pokeldn-radio esp32s3 version=1.7.0 idf=v6.1 display=sticks3", "1.7.0", True, False, "radio_sticks3"),
])
def test_identify_preserves_release_and_protocol_across_serial(monkeypatch, protocol, text, release, compatible, ble,
                                                               kind):
    class SerialReply:
        def __init__(self):
            self.inbox = Queue()
            self.closed = False

        def open(self):
            pass

        def write(self, frame):
            [(command, payload)] = esp32.FrameReader().feed(frame)
            assert command == 0x01 and payload == b""
            # INFO's fixed header: protocol, STA MAC, AP MAC, chip revision.
            header = bytes([protocol]) + bytes.fromhex("021122334455 0266778899aa 03")
            self.inbox.put(esp32.encode_frame(0x81, header + text))
            return len(frame)

        def read(self, n):
            try:
                return self.inbox.get(timeout=0.02)
            except Empty:
                return b""

        def close(self):
            self.closed = True

    serial = SerialReply()
    monkeypatch.setattr(board.serial, "Serial", lambda: serial)
    ident = board.identify("COM4", blink=False)
    assert ident.sta_mac == "02:11:22:33:44:55"
    assert ident.ap_mac == "02:66:77:88:99:aa"
    assert ident.chip_revision == 3
    assert ident.firmware == text.decode()
    assert ident.firmware_version == release
    assert ident.protocol == protocol and ident.current is compatible
    assert ident.ble is ble
    assert ident.kind == kind
    assert serial.closed
    if b" esp32s2 " in text:
        assert ident.chip == "ESP32-S2"
        # The fake serial device accepts HELLO only, so an unexpected CMD_BAUD fails here.
        radio = esp32.Radio.open_serial("COM4")
        try:
            assert radio.info.target == "esp32s2"
            assert serial.baudrate == 115200
        finally:
            radio.close()


class Chip:
    def __init__(self, name):
        self.CHIP_NAME = name
        self.BOOTLOADER_FLASH_OFFSET = 0x1000 if name in ("ESP32", "ESP32-S2") else 0
        self.IMAGE_CHIP_ID = {"ESP32": 0, "ESP32-S2": 2, "ESP32-S3": 9, "ESP32-C3": 5, "ESP32-C6": 13}.get(name, -1)
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True


@pytest.fixture
def flasher(monkeypatch, tmp_path):
    images = {}
    for name, header in BOOTLOADERS.items():
        path = tmp_path / f"{name}.bin"
        path.write_bytes((b"\xff" * 0x1000 if name in ("ESP32", "ESP32-S2") else b"") + header)
        images[name] = path
    monkeypatch.setattr(board, "FIRMWARE", str(images["ESP32"]))
    monkeypatch.setattr(board, "FIRMWARE_S2", str(images["ESP32-S2"]))
    monkeypatch.setattr(board, "FIRMWARE_S3", str(images["ESP32-S3"]))
    monkeypatch.setattr(board, "FIRMWARE_C3", str(images["ESP32-C3"]))
    monkeypatch.setattr(board, "FIRMWARE_C6", str(images["ESP32-C6"]))
    writes, connections = [], []

    def detect(port):
        connections.append(port)
        return state.chip

    def write(args, esp):
        writes.append((esp.CHIP_NAME, Path(args[-1]).read_bytes()))

    state = SimpleNamespace(chip=None, images=images, writes=writes, connections=connections)
    monkeypatch.setattr(esptool, "detect_chip", detect)
    monkeypatch.setattr(esptool, "main", write)
    return state


@pytest.mark.parametrize("name", BOOTLOADERS)
def test_flash_uses_the_detected_chip_on_one_connection(flasher, name):
    flasher.chip = Chip(name)
    board.flash("COM4")
    assert flasher.connections == ["COM4"]
    assert flasher.writes == [(name, flasher.images[name].read_bytes())]
    assert flasher.chip.closed


def test_unsupported_chip_is_refused_before_writing(flasher):
    flasher.chip = Chip("ESP32-H2")
    with pytest.raises(esptool.FatalError, match="not supported"):
        board.flash("COM4")
    assert not flasher.writes and flasher.chip.closed


def test_s2_cdc_and_rom_ports_are_native_and_only_rom_uses_no_reset(monkeypatch):
    ids = [board.S2_CDC_USB, board.S2_ROM_USB, (0x10C4, 0xEA60)]
    monkeypatch.setattr(board.list_ports, "comports", lambda: [
        SimpleNamespace(vid=vid, pid=pid, device=f"COM{index}", serial_number="")
        for index, (vid, pid) in enumerate(ids)
    ])
    app, rom, uart = board.ports()
    assert app.native and not app.s2_rom
    assert rom.native and rom.s2_rom
    assert not board.wrong_port(app, "ESP32-S2")
    assert board.wrong_port(uart, "ESP32-S2")
    monkeypatch.setattr(esptool, "detect_chip", lambda port, **options: (port, options))
    assert board._connect(rom.device, "radio") == (rom.device, {"connect_mode": "no-reset"})
    assert board._connect(app.device, "radio") == (app.device, {})


@pytest.mark.parametrize("name,other", [(name, other) for name in BOOTLOADERS
                                       for other in BOOTLOADERS if name != other])
def test_wrong_custom_image_is_refused_before_writing(flasher, name, other):
    flasher.chip = Chip(name)
    with pytest.raises(esptool.FatalError, match="does not match"):
        board.flash("COM4", str(flasher.images[other]))
    assert not flasher.writes and flasher.chip.closed


@pytest.mark.parametrize("name", BOOTLOADERS)
def test_missing_image_does_not_fall_back_to_another_chip(flasher, name):
    flasher.chip = Chip(name)
    flasher.images[name].unlink()
    with pytest.raises(esptool.FatalError, match=f"Missing firmware for {name}"):
        board.flash("COM4")
    assert not flasher.writes and flasher.chip.closed


@pytest.mark.parametrize("damage", ["truncate", "checksum"])
@pytest.mark.parametrize("name", BOOTLOADERS)
def test_damaged_bootloader_is_refused_before_writing(flasher, damage, name):
    flasher.chip = Chip(name)
    path = flasher.images[name]
    data = path.read_bytes()
    path.write_bytes(data[:10] if damage == "truncate" else data[:-1] + b"\x00")
    with pytest.raises(esptool.FatalError):
        board.flash("COM4")
    assert not flasher.writes and flasher.chip.closed


# ioreg -p IOUSB -l -w0 on macOS with an S3 running firmware/pad plugged in, trimmed to the ids.
IOREG = """+-o Root  <class IORegistryEntry, id 0x100000100, retain 32>
  +-o AppleT8132USBXHCI@00000000  <class AppleT8132USBXHCI, id 0x10000037f, registered, matched, active>
  | +-o POKKEN CONTROLLER@00100000  <class IOUSBHostDevice, id 0x1000265a7, registered, matched, active>
  |     {
  |       "idProduct" = 146
  |       "USB Product Name" = "POKKEN CONTROLLER"
  |       "USB Vendor Name" = "HORI CO.,LTD."
  |       "idVendor" = 3853
  |     }
  | +-o USB2.0 Hub@00200000  <class IOUSBHostDevice, id 0x100026600, registered, matched, active>
  |     {
  |       "idProduct" = 146
  |       "idVendor" = 1507
  |     }
  +-o AppleT8132USBXHCI@01000000  <class AppleT8132USBXHCI, id 0x100000383, registered, matched, active>
"""


def test_a_controller_board_is_found_on_usb_where_it_has_no_serial_port(tmp_path):
    """Each platform's listing, with a device that shares only the product id."""
    def run(out):
        return lambda *a, **k: SimpleNamespace(stdout=out)
    assert board.controllers("darwin", run(IOREG)) == 1
    windows = "USB\\VID_0F0D&PID_0092\\5&1A2B&0&3\r\nUSB\\VID_05E3&PID_0092\\6&1\r\nUSB\\ROOT_HUB30\\4&2\r\n"
    assert board.controllers("win32", run(windows), usb_ids=lambda: None) == 1
    assert board.controllers("win32", run(""), usb_ids=lambda: windows.split()) == 1
    for name, ids in (("1-1", ("0f0d", "0092")), ("1-2", ("05e3", "0092")), ("usb1", ("1d6b", "0002"))):
        (tmp_path / name).mkdir()
        (tmp_path / name / "idVendor").write_text(ids[0] + "\n")
        (tmp_path / name / "idProduct").write_text(ids[1] + "\n")
    assert board.controllers("linux", sysfs=str(tmp_path)) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="cfgmgr32 is Windows's")
def test_windows_lists_present_usb_devices_without_a_process():
    ids = board.present_usb_ids()
    assert ids is not None and all(i.upper().startswith("USB\\") for i in ids)


def test_a_board_the_controller_firmware_put_in_the_loader_is_flashed_without_a_reset(flasher, monkeypatch):
    """A reset over USB keeps a forced loader in the loader; only the watchdog boots the radio image."""
    connects, afters = [], []

    def detect(port, **kwargs):
        connects.append(kwargs.get("connect_mode", "default-reset"))
        return Chip("ESP32-S3")

    monkeypatch.setattr(esptool, "detect_chip", detect)
    monkeypatch.setattr(esptool, "main", lambda args, esp: afters.append(args[args.index("--after") + 1]))
    monkeypatch.setattr(board, "_native", lambda port: True)
    monkeypatch.setattr(board.time, "sleep", lambda s: None)
    board.flash("/dev/cu.usbmodem1", kind="radio", from_loader=True)
    board.flash("/dev/cu.usbmodem1", kind="radio")
    assert connects == ["no-reset", "default-reset"]
    assert afters == ["watchdog-reset", "hard-reset"]


# esptool's ESPLoader.run_stub on a classic ESP32 (CP210x, ESP32-D0WDQ6 revision v0.0, MAC
# 00:00:00:00:00:00) whose ROM answers every command but whose stub never sends OHAI.
STUB_SILENT = ("Failed to start stub flasher. There was no response.\n"
               "For troubleshooting steps visit: https://docs.espressif.com/projects/esptool/en/latest/"
               "troubleshooting.html")


@pytest.mark.parametrize("name", BOOTLOADERS)
def test_a_board_whose_stub_never_starts_is_written_through_its_rom_loader(flasher, monkeypatch, name):
    """The stub left running in RAM ends that connection: a fresh one writes with the ROM loader at the
    baud rate it already answered at, compressed: every ESP32 ROM loader inflates."""
    flasher.chip = Chip(name)
    calls = []

    def write(args, esp):
        calls.append(args)
        if "--no-stub" not in args:
            raise esptool.FatalError(STUB_SILENT)
        flasher.writes.append((esp.CHIP_NAME, Path(args[-1]).read_bytes()))

    monkeypatch.setattr(esptool, "main", write)
    board.flash("COM3")
    assert flasher.connections == ["COM3", "COM3"]
    assert flasher.writes == [(name, flasher.images[name].read_bytes())]
    assert "--no-stub" in calls[-1] and "--baud" not in calls[-1] and "--compress" in calls[-1]
    assert calls[-1][calls[-1].index("--after") + 1] == "hard-reset"


@pytest.mark.parametrize("dropped", ["write", "open"])
def test_a_dropped_rom_write_is_tried_again_on_a_fresh_connection(flasher, monkeypatch, dropped):
    """The same board drops about half of its ROM writes within the first few kB, and Windows can refuse
    the port's next open (`Access is denied`); the next connection finishes."""
    flasher.chip = Chip("ESP32")
    rom, detect = [], esptool.detect_chip

    def write(args, esp):
        if "--no-stub" not in args:
            raise esptool.FatalError(STUB_SILENT)
        rom.append(args)
        if dropped == "write" and len(rom) < board.ROM_ATTEMPTS:
            raise esptool.FatalError("No more data to read from the serial port.")
        flasher.writes.append((esp.CHIP_NAME, Path(args[-1]).read_bytes()))

    def reopen(port):
        chip = detect(port)
        if dropped == "open" and 1 < len(flasher.connections) < 1 + board.ROM_ATTEMPTS:
            raise board.serial.SerialException(f"could not open port '{port}': PermissionError(13, 'Access is denied.')")
        return chip

    monkeypatch.setattr(esptool, "main", write)
    monkeypatch.setattr(esptool, "detect_chip", reopen)
    monkeypatch.setattr(board.time, "sleep", lambda seconds: None)
    board.flash("COM3")
    assert len(flasher.connections) == 1 + board.ROM_ATTEMPTS
    assert len(flasher.writes) == 1


def test_another_chip_on_the_rom_connection_ends_the_install_unwritten(flasher, monkeypatch):
    flasher.chip = Chip("ESP32")

    def write(args, esp):
        flasher.chip = Chip("ESP32-S3")
        raise esptool.FatalError(STUB_SILENT)

    monkeypatch.setattr(esptool, "main", write)
    with pytest.raises(esptool.FatalError, match="does not match ESP32-S3"):
        board.flash("COM3")
    assert flasher.connections == ["COM3", "COM3"] and not flasher.writes


def test_a_board_whose_rom_write_never_finishes_reports_the_last_error(flasher, monkeypatch):
    flasher.chip = Chip("ESP32")

    def write(args, esp):
        raise esptool.FatalError("No more data to read" if "--no-stub" in args else STUB_SILENT)

    monkeypatch.setattr(esptool, "main", write)
    with pytest.raises(esptool.FatalError, match="No more data to read"):
        board.flash("COM3")
    assert len(flasher.connections) == 1 + board.ROM_ATTEMPTS and not flasher.writes


def test_a_failed_write_after_the_stub_started_is_not_retried(flasher, monkeypatch):
    flasher.chip = Chip("ESP32")
    calls = []

    def write(args, esp):
        calls.append(args)
        raise esptool.FatalError("Serial data stream stopped: Possible serial noise or corruption.")

    monkeypatch.setattr(esptool, "main", write)
    with pytest.raises(esptool.FatalError, match="Serial data stream stopped"):
        board.flash("COM3")
    assert len(calls) == 1 and flasher.connections == ["COM3"]


def _app_image(path, project: bytes, version: bytes):
    """A merged image's app descriptor, laid out as ESP-IDF's esp_app_desc_t: magic, secure version,
    two reserved words, version[32], project_name[32], at 0x10020."""
    import struct
    desc = struct.pack("<IIII", 0xABCD5432, 0, 0, 0) + version.ljust(32, b"\0") + project.ljust(32, b"\0")
    path.write_bytes(b"\xff" * 0x10020 + desc + b"\xff" * 64)
    return str(path)


@pytest.mark.parametrize("installed, included, offered", [
    ("1.1.0", "1.2.0", "1.2.0"),
    ("1.2.0", "1.2.0", ""),
    ("1.10.0", "1.9.0", ""),     # compared as numbers, never as text
    ("1.9.0", "1.10.0", "1.10.0"),
    ("", "1.2.0", ""),           # a version the board did not say is not out of date
])
def test_an_update_is_offered_only_for_a_newer_included_image(tmp_path, monkeypatch, installed, included, offered):
    image = _app_image(tmp_path / "pad.bin", b"pokeldn_pad", included.encode())
    monkeypatch.setattr(board, "FIRMWARE_PAD", image)
    assert board.image_info(image) == ("pokeldn_pad", included)
    assert board.update_for(installed, "pad", "ESP32-S3") == offered
    assert board.update_for(installed, "pad", "ESP32-C3") == ""    # the controller does not run on a C3


def test_a_screen_board_is_offered_its_own_image_and_never_the_plain_one(tmp_path, monkeypatch):
    from gui.views.boards import Facts
    plain = _app_image(tmp_path / "radio.bin", b"pokeldn_radio", b"9.0.0")
    screen = _app_image(tmp_path / "radio-e32r40t.bin", b"pokeldn_radio", b"8.0.0")
    monkeypatch.setattr(board, "bundled_firmware", lambda chip: plain)
    monkeypatch.setitem(board.FIRMWARE_SCREEN, "radio_e32r40t", screen)
    assert Facts("COM4", kind="radio", version="1.7.0", chip="ESP32", state="ready").update == "9.0.0"
    assert Facts("COM4", kind="radio_e32r40t", version="1.7.0", chip="ESP32", state="ready").update == "8.0.0"
    assert board.image_for("radio_e32r40t", "ESP32") == screen
    # a build for a screen this app does not know is offered nothing
    assert Facts("COM4", kind="radio_other", version="1.7.0", chip="ESP32", state="ready").update == ""


@pytest.mark.parametrize("info, project, kind", [
    (b"pokeldn-radio esp32 version=%s idf=v6.1", b"pokeldn_radio", "radio"),
    (b"pokeldn-radio esp32c6 version=%s idf=v6.1 link=ble", b"pokeldn_radio", "radio_ble"),
    (b"pokeldn-radio esp32s3 version=%s idf=v6.1 display=sticks3", b"pokeldn_radio", "radio_sticks3"),
    (b"", b"pokeldn_pad", "pad"),
    (b"", b"blink", ""),
])
def test_an_image_file_says_which_board_it_is_for(tmp_path, info, project, kind):
    """Installed from a file, a screen or Bluetooth build was taken for the plain one and the page then
    said the board runs a different firmware."""
    path = _app_image(tmp_path / "file.bin", project, b"1.0.0")
    with open(path, "ab") as out:
        out.write(b"\0" + info + b"\0other")
    assert board.image_kind(path) == kind


def test_the_screen_builds_are_the_displays_a_plugin_may_not_take():
    from pokeldn.ldn import esp32
    assert {f"radio_{d}" for d in esp32.DISPLAYS} == set(board.FIRMWARE_SCREEN)
    assert set(board.FIRMWARE_SCREEN) <= set(board.FIRMWARE_BY_KIND)


def test_a_board_that_never_takes_a_write_ends_the_check(monkeypatch):
    """A blank ESP32-C3 on Windows: its USB Serial/JTAG port opens but no firmware drains it, so a write
    with no write_timeout never returns and the Board page stayed on Checking with Install disabled."""
    import threading
    import serial as pyserial
    from pokeldn.pad.serial_link import SerialError
    hung = threading.Event()

    class Undrained:
        def __init__(self):
            self.port, self.baudrate, self.timeout, self.write_timeout = None, 115200, 0.02, None
            self.dtr = self.rts = False
            self.is_open, self.out_waiting = True, 0

        def open(self):
            pass

        def write(self, data):
            if self.write_timeout is None:
                hung.set()
                threading.Event().wait(30)   # stands in for forever
            else:
                threading.Event().wait(self.write_timeout)
            raise pyserial.SerialTimeoutException("Write timeout")

        def read(self, n):
            threading.Event().wait(self.timeout or 0.02)
            return b""

        def reset_input_buffer(self):
            pass

        def close(self):
            self.is_open = False

    monkeypatch.setattr(board.serial, "Serial", Undrained)
    errors = []

    def check():
        for probe in (lambda: board.identify("COM3", blink=False), lambda: board.identify_pad("COM3")):
            try:
                probe()
            except (esp32.RadioError, SerialError, OSError) as error:
                errors.append(error)

    worker = threading.Thread(target=check, daemon=True)
    worker.start()
    worker.join(20)
    assert not hung.is_set()
    assert not worker.is_alive() and len(errors) == 2
