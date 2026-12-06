"""Starting ldnd.exe for the USB Wi-Fi adapter radio (pokeldn.ldn.ldnd), so the player does not have to.

ldnd 0.0.5 takes ``--usb VID:PID --firmware DIR [--socket PIPE]``: the adapter's USB id, the folder of an
unpacked linux-firmware release, and the pipe (``\\\\.\\pipe\\ldnd`` when left out). It opens the adapter first
and makes the pipe only after that, so the pipe being there means ldnd is ready; a bad id or firmware ends it
before any pipe appears.

The player puts ldnd.exe and the unpacked firmware in the ``ldnd`` folder of pokeldn's data folder, which an
update never touches; pokeldn finds them there. Paths chosen on the Plugins page win over that folder. The
adapter itself needs Zadig's WinUSB driver first, which ``usb_devices`` can tell from the registry.
"""
from __future__ import annotations

import re
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from pokeldn.ldn.ldnd import DEFAULT_PIPE, pipe_exists
from pokeldn.windowless import NO_WINDOW

EXE = "ldnd.exe"
FIRMWARE_GLOB = "linux-firmware*"
FIRMWARE_MARK = "WHENCE"                 # every linux-firmware release has it at its root
USB_ID = re.compile(r"^([0-9A-Fa-f]{4}):([0-9A-Fa-f]{4})$")
HARDWARE_ID = re.compile(r"vid_([0-9a-f]{4})&pid_([0-9a-f]{4})", re.I)     # a device key under Enum\USB
ZADIG_DRIVERS = ("winusb", "libusbk", "libusb0")        # what Zadig installs; ldnd needs one of them
NET_CLASS = "{4d36e972-e325-11ce-bfc1-08002be10318}"     # Windows' network adapter class
# What marks a USB device as a Wi-Fi adapter once Zadig has hidden its class: words in its name, or the vendor
# ids of the Wi-Fi chip makers (Realtek, MediaTek, Ralink, Atheros, TP-Link, ALFA, Netgear, ASUS, D-Link).
WIFI_WORDS = ("802.11", "wlan", "wi-fi", "wifi", "wireless")
WIFI_VENDORS = {"0BDA", "0E8D", "148F", "0CF3", "2357", "0E66", "0846", "0B05", "2001", "7392"}
START_WAIT = 30.0                        # s a run waits for a just-started ldnd's pipe

LDND_URL = "https://gist.github.com/unlimitedcoder2/af2f09694563c6a6cd3d3e9ec45750bd"
ZADIG_URL = "https://zadig.akeo.ie/"
FIRMWARE_URL = "https://gitlab.com/kernel-firmware/linux-firmware/-/tags"
# Setup.problems keys, in English for a run's log; the Plugins page has them translated.
PROBLEMS = {
    "windows": "ldnd.exe is a Windows program.",
    "no_exe": "No ldnd.exe: put it in the ldnd folder, or choose it.",
    "exe_gone": "ldnd.exe is no longer where it was chosen.",
    "no_firmware": "No linux-firmware folder: unzip it into the ldnd folder, or choose it.",
    "firmware_gone": "The linux-firmware folder is no longer where it was chosen.",
    "not_firmware": "The linux-firmware folder chosen has no WHENCE file: choose the folder that holds it.",
    "no_usb": "No adapter chosen: pick it, or type its USB ID.",
}


def folder() -> Path:
    """The ``ldnd`` folder in pokeldn's data folder (it may not exist yet)."""
    from pokeldn.app.paths import DATA
    return DATA / "ldnd"


def find_exe(where: Path | None = None) -> Path | None:
    """ldnd.exe in the folder (or a renamed copy such as ``ldnd (1).exe``); None when there is none."""
    where = folder() if where is None else where
    if (where / EXE).is_file():
        return where / EXE
    try:
        return next(iter(sorted(p for p in where.glob("ldnd*.exe") if p.is_file())), None)
    except OSError:
        return None


def firmware_root(path: Path) -> Path:
    """The folder ldnd wants: an unzip that made ``linux-firmware-X/linux-firmware-X/`` is looked into once."""
    if (path / FIRMWARE_MARK).is_file():
        return path
    try:
        inner = [p for p in path.iterdir() if p.is_dir()]
    except OSError:
        return path
    return inner[0] if len(inner) == 1 and (inner[0] / FIRMWARE_MARK).is_file() else path


def find_firmware(where: Path | None = None) -> Path | None:
    """The newest unpacked ``linux-firmware*`` folder in the folder; None when there is none."""
    where = folder() if where is None else where
    try:
        found = sorted((p for p in where.glob(FIRMWARE_GLOB) if p.is_dir()), key=lambda p: p.name, reverse=True)
    except OSError:
        return None
    return firmware_root(found[0]) if found else None


def packed_firmware(where: Path | None = None) -> Path | None:
    """A ``linux-firmware*.zip`` (or .tar.gz) left packed in the folder: it must be unpacked first."""
    where = folder() if where is None else where
    try:
        return next(iter(sorted((p for p in where.glob(FIRMWARE_GLOB) if p.is_file()), reverse=True)), None)
    except OSError:
        return None


def normal_usb_id(text: str) -> str:
    """``0bda:b812`` -> ``0BDA:B812``; "" for anything else."""
    m = USB_ID.match((text or "").strip())
    return f"{m.group(1).upper()}:{m.group(2).upper()}" if m else ""


@dataclass
class Setup:
    """What ldnd.exe will be started with: the settings' choices, else what the ldnd folder holds."""
    exe: Path | None
    firmware: Path | None
    usb: str
    pipe: str = DEFAULT_PIPE
    exe_from_folder: bool = False
    firmware_from_folder: bool = False

    @classmethod
    def of(cls, settings, where: Path | None = None) -> "Setup":
        where = folder() if where is None else where
        exe = Path(settings.ldnd_exe) if settings.ldnd_exe else find_exe(where)
        firmware = firmware_root(Path(settings.ldnd_firmware)) if settings.ldnd_firmware else find_firmware(where)
        return cls(exe, firmware, normal_usb_id(settings.ldnd_usb),
                   exe_from_folder=not settings.ldnd_exe and exe is not None,
                   firmware_from_folder=not settings.ldnd_firmware and firmware is not None)

    def problems(self) -> list[str]:
        """What stops ldnd.exe being started, as PROBLEMS keys (the Plugins page words them); [] when it can be."""
        out = []
        if sys.platform != "win32":
            out.append("windows")
        if self.exe is None:
            out.append("no_exe")
        elif not self.exe.is_file():
            out.append("exe_gone")
        if self.firmware is None:
            out.append("no_firmware")
        elif not self.firmware.is_dir():
            out.append("firmware_gone")
        elif not (self.firmware / FIRMWARE_MARK).is_file():
            out.append("not_firmware")
        if not self.usb:
            out.append("no_usb")
        return out

    def command(self) -> list[str]:
        """ldnd.exe's command line. The firmware goes by its name from its parent folder (the run's working
        folder), as ldnd joins it to each firmware file's name with a narrow-character path."""
        args = [str(self.exe), "--usb", self.usb, "--firmware", self.firmware.name if self.firmware else ""]
        if self.pipe.lower() != DEFAULT_PIPE.lower():
            args += ["--socket", self.pipe]
        return args

    def cwd(self) -> str:
        return str(self.firmware.parent) if self.firmware else str(folder())


# -- the adapter ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class UsbDevice:
    usb_id: str            # VID:PID, upper case
    name: str
    driver: str            # the Windows service bound to it: WinUSB after Zadig, the vendor's driver before
    network: bool          # Windows sees a network adapter (its own Wi-Fi driver, not Zadig's yet)

    @property
    def zadig(self) -> bool:
        return self.driver.lower() in ZADIG_DRIVERS

    @property
    def wifi(self) -> bool:
        """Looks like a Wi-Fi adapter: Windows calls it one, or its name or chip maker says so."""
        name = self.name.lower()
        return (self.network or any(word in name for word in WIFI_WORDS) or
                (self.usb_id[:4] in WIFI_VENDORS and not any(word in name for word in ("led", "aura", "audio", "bluetooth"))))


def likely_adapter(devices: list[UsbDevice]) -> UsbDevice | None:
    """The one device on a Zadig driver that looks like a Wi-Fi adapter, for a player who has chosen none."""
    found = [d for d in devices if d.zadig and d.wifi]
    return found[0] if len(found) == 1 else None


def _present(instance: str) -> bool:
    import ctypes
    devinst = ctypes.c_ulong(0)
    try:
        return ctypes.windll.cfgmgr32.CM_Locate_DevNodeW(ctypes.byref(devinst), ctypes.c_wchar_p(instance), 0) == 0
    except (AttributeError, OSError):
        return True


def _description(value: str) -> str:
    """``@oem12.inf,%desc%;Realtek 8812BU`` -> ``Realtek 8812BU``."""
    return value.rsplit(";", 1)[-1].strip() if value else ""


def usb_devices() -> list[UsbDevice]:
    """The USB devices plugged in now that are either on a Zadig driver (WinUSB, libusbK, libusb0) or network
    adapters still on their Windows driver: the candidates for ldnd's ``--usb``. Zadig's first. [] off Windows."""
    if sys.platform != "win32":
        return []
    import winreg
    found: dict[str, UsbDevice] = {}
    try:
        usb = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\USB")
    except OSError:
        return []
    with usb:
        for i in range(4096):
            try:
                hardware = winreg.EnumKey(usb, i)
            except OSError:
                break
            m = HARDWARE_ID.match(hardware)
            if not m:
                continue
            usb_id = f"{m.group(1).upper()}:{m.group(2).upper()}"
            try:
                hw = winreg.OpenKey(usb, hardware)
            except OSError:
                continue
            with hw:
                for j in range(256):
                    try:
                        instance = winreg.EnumKey(hw, j)
                    except OSError:
                        break
                    values: dict[str, str] = {}
                    try:
                        with winreg.OpenKey(hw, instance) as key:
                            for name in ("service", "devicedesc", "friendlyname", "classguid"):
                                try:
                                    values[name] = str(winreg.QueryValueEx(key, name)[0])
                                except OSError:
                                    pass
                    except OSError:
                        continue
                    driver = values.get("service", "")
                    network = values.get("classguid", "").lower() == NET_CLASS
                    if driver.lower() not in ZADIG_DRIVERS and not network:
                        continue
                    if not _present(f"USB\\{hardware}\\{instance}"):
                        continue
                    device = UsbDevice(usb_id, _description(values.get("friendlyname") or values.get("devicedesc", ""))
                                       or usb_id, driver, network)
                    if usb_id not in found or (device.zadig and not found[usb_id].zadig):
                        found[usb_id] = device
    return sorted(found.values(), key=lambda d: (not d.zadig, not d.wifi, d.name.lower()))


# -- the process ------------------------------------------------------------------------------------------------

_job = None


def _job_limits_struct():
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION layout (144 bytes on 64-bit Windows)."""
    import ctypes
    from ctypes import wintypes

    class Limits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD), ("IoCounters", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
    return Limits


def _end_with_us(proc: subprocess.Popen) -> None:
    """Puts ldnd.exe in a job Windows closes with this process, so it never outlives pokeldn (a crash or an
    update's restart included) holding the adapter. Best effort: without it, stop() still ends it."""
    global _job
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        if _job is None:
            job = kernel.CreateJobObjectW(None, None)
            if not job:
                return
            limits = _job_limits_struct()(LimitFlags=0x2000)       # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                kernel.CloseHandle(job)
                return
            _job = job
        kernel.AssignProcessToJobObject(_job, int(proc._handle))
    except OSError:
        return

class Daemon:
    """ldnd.exe as a child of the app, kept running across runs (it serves one connection after another) and
    ended when the app closes. Its output is kept (``lines``), passed to ``on_line`` and written to ``log_path``."""

    def __init__(self, log_path: Path | None = None, on_line: Callable[[str], None] | None = None,
                 keep: int = 400) -> None:
        self.log_path = log_path
        self.on_line = on_line
        self.lines: deque[str] = deque(maxlen=keep)
        self.proc: subprocess.Popen | None = None
        self.args: list[str] = []
        self.pipe = DEFAULT_PIPE
        self.exit_code: int | None = None
        self._lock = threading.Lock()

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def state(self) -> str:
        """off (never started, or stopped), starting, ready (its pipe is open) or exited (it ended itself)."""
        if self.proc is None:
            return "exited" if self.exit_code is not None else "off"
        if self.running():
            return "ready" if pipe_exists(self.pipe) else "starting"
        return "exited" if self.exit_code is not None else "off"

    def start(self, setup: Setup) -> None:
        """Start ldnd.exe for ``setup`` (stopping a copy of ours started with other arguments). Raises OSError
        or ValueError when it cannot be started."""
        problems = setup.problems()
        if problems:
            raise ValueError(" ".join(PROBLEMS[key] for key in problems))
        args = setup.command()
        with self._lock:
            if self.running():
                if args == self.args:
                    return
                self._stop_locked()
            log = None
            if self.log_path is not None:
                try:
                    self.log_path.parent.mkdir(parents=True, exist_ok=True)
                    log = self.log_path.open("w", encoding="utf-8")
                except OSError:
                    log = None
            try:
                proc = subprocess.Popen(args, cwd=setup.cwd(), stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="replace", bufsize=1, **NO_WINDOW)
            except BaseException:
                if log is not None:
                    log.close()
                raise
            self.lines.clear()
            self.args, self.pipe, self.exit_code, self.proc = args, setup.pipe, None, proc
        _end_with_us(proc)
        self._take(f"$ {subprocess.list2cmdline(args)}", log)
        threading.Thread(target=self._pump, args=(proc, log), daemon=True, name="ldnd").start()

    def _take(self, line: str, log) -> None:
        self.lines.append(line)
        if log is not None:
            try:
                log.write(line + "\n")
                log.flush()
            except (OSError, ValueError):
                pass
        if self.on_line:
            self.on_line(line)

    def _pump(self, proc: subprocess.Popen, log) -> None:
        try:
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                if line.strip():
                    self._take(line, log)
        except (OSError, ValueError):
            pass
        finally:
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError:
                    pass
        code = proc.wait()
        if proc is self.proc:
            self.exit_code = code
            self.proc = None
            self._take(f"(ldnd.exe exited with code {code})", log)
        if log is not None:
            try:
                log.close()
            except OSError:
                pass

    def last_words(self) -> str:
        """ldnd's last line of its own, for a message saying why it stopped."""
        return next((line for line in reversed(self.lines) if not line.startswith(("(", "$ "))), "")

    def wait_ready(self, timeout: float = START_WAIT) -> bool:
        """Wait until its pipe is open (True), it ends, or ``timeout`` passes."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not self.running():
                return False
            if pipe_exists(self.pipe):
                return True
            time.sleep(0.2)
        return False

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
