#!/usr/bin/env python3
"""Build a desktop bundle, including PKHeX and the required radio firmware."""
import argparse
import os
import importlib.util
import platform
import plistlib
import shutil
import tempfile
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pokeldn import __version__
from gui.flet_client import CLIENT, MARKER, platform_key

FIRMWARE = ROOT / "gui" / "firmware" / "pokeldn-radio.bin"
FIRMWARE_S2 = ROOT / "gui" / "firmware" / "pokeldn-radio-s2.bin"
FIRMWARE_S3 = ROOT / "gui" / "firmware" / "pokeldn-radio-s3.bin"
FIRMWARE_C3 = ROOT / "gui" / "firmware" / "pokeldn-radio-c3.bin"
FIRMWARE_C6 = ROOT / "gui" / "firmware" / "pokeldn-radio-c6.bin"
FIRMWARE_PAD = ROOT / "gui" / "firmware" / "pokeldn-pad-s3.bin"
FIRMWARE_PAD_ESP32 = ROOT / "gui" / "firmware" / "pokeldn-pad.bin"
FIRMWARE_BLE = ROOT / "gui" / "firmware" / "pokeldn-radio-ble.bin"
FIRMWARE_BLE_C6 = ROOT / "gui" / "firmware" / "pokeldn-radio-ble-c6.bin"
FIRMWARE_SCREEN = (ROOT / "gui" / "firmware" / "pokeldn-radio-e32r40t.bin",
                   ROOT / "gui" / "firmware" / "pokeldn-radio-ideaspark19.bin",
                   ROOT / "gui" / "firmware" / "pokeldn-radio-szpi.bin",
                   ROOT / "gui" / "firmware" / "pokeldn-radio-sticks3.bin",
                   ROOT / "gui" / "firmware" / "pokeldn-radio-atomecho.bin")
APP_ID = "io.github.decryptu.pokeldn"
UNICORN = ROOT / "gui" / "unicorn"
MARKER_UNICORN = "pokeldn-unicorn"
MAC_ICON = ROOT / "gui" / "AppIcon.icon"


def runtime_id() -> str:
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    return {"darwin": f"osx-{arch}", "win32": f"win-{arch}"}.get(sys.platform, f"linux-{arch}")


def compile_mac_icon(folder: Path) -> Path:
    # Needs Xcode 26. Assets.car holds the layered icon for macOS 26 and Apple's grid for 12-15; the
    # .icns is the same grid for whatever reads only CFBundleIconFile (docs/gui.md, The app icon).
    subprocess.run(["xcrun", "actool", str(MAC_ICON), "--compile", str(folder), "--app-icon", "AppIcon",
                    "--platform", "macosx", "--minimum-deployment-target", "12.0",
                    "--output-partial-info-plist", str(folder / "icon.plist")], check=True, stdout=subprocess.DEVNULL)
    return folder


def runtime_files() -> list[str]:
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    # pokeldn and vendor/LDN/ldn Python modules are compiled into the PYZ archive; only their data files
    # stay loose on disk. icon.ico and icon.png are build-time icon inputs, never read at runtime.
    folders = ("bin/", "docs/", "gui/assets/")
    data_only = ("pokeldn/", "vendor/LDN/ldn/")
    skip = {"gui/assets/icon.ico", "gui/assets/icon.png"}
    return [name for name in tracked if name not in skip and (
            name.startswith(folders)
            or (name.startswith(data_only) and not name.endswith(".py"))
            or name in ("config/host.toml", "gui/guide.md", "LICENSE", "vendor/LDN/LICENSE")
            ) and (ROOT / name).is_file()]


def platform_excludes():
    excluded = ["pytest", "_pytest", "PyInstaller", "flet_cli", "pip", "setuptools",
                "pycparser.lextab", "pycparser.yacctab",
                # Flet's web server, auth and raw-image extras; the desktop view uses none of them.
                "flet_web", "flet.security", "fastapi", "starlette", "uvicorn", "uvloop", "httptools",
                "watchfiles", "pydantic", "pydantic_core", "httpx", "httpcore", "oauthlib", "yaml", "PIL",
                # Test suites, optional/unused native backends, and cryptography (only pulled in by
                # trio._tests / flet.security; esptool's flasher does not import it).
                "cryptography", "Crypto.SelfTest", "trio._tests",
                "zstandard._cffi", "zstandard.backend_cffi", "hid",
                # rich's syntax highlighting, Markdown and tracebacks (Pygments, markdown-it, pydoc): esptool
                # prints through rich and rich-click and reaches none of them. No code starts processes.
                "pygments", "rich.syntax", "rich.markdown", "rich.traceback", "rich.__main__",
                "multiprocessing", "_pydecimal"]
    if sys.platform != "win32":
        excluded += ["cffi", "_cffi_backend", "pycparser",
                     "serial.tools.list_ports_windows", "serial.serialwin32", "serial.win32",
                     "flet_desktop.win_taskbar", "click._winconsole"]
    if sys.platform != "darwin":
        excluded.append("serial.tools.list_ports_osx")
    else:
        # East Asian codecs: macOS Python reads and writes UTF-8 whatever the locale.
        excluded += ["_multibytecodec", *(f"_codecs_{c}" for c in ("cn", "hk", "iso2022", "jp", "kr", "tw"))]
    if not sys.platform.startswith("linux"):
        excluded.append("serial.tools.list_ports_linux")
    return excluded


# Standard-library modules pokeldn never imports, bundled so a plugin can (docs/plugins.md, What a plugin
# can import). Developer tools, multiprocessing and the platform-only modules stay out.
PLUGIN_STDLIB = ("cmath", "cmd", "code", "codeop", "dbm", "filecmp", "fileinput", "graphlib", "imaplib",
                 "mailbox", "optparse", "pickletools", "poplib", "sched", "shelve", "smtplib", "socketserver",
                 "sqlite3", "symtable", "syslog", "timeit", "wave", "wsgiref", "xmlrpc", "zipapp", "zoneinfo")


# docs/plugins.md, What a plugin can import: shipped whole, not only what pokeldn imports. flet, bleak
# and unicorn are collected below on their own terms.
PLUGIN_PACKAGES = ("trio", "Crypto", "zstandard", "serial", "websockets", "certifi")
# attrs, which trio needs, imports its submodules on first use, where PyInstaller cannot see them.
LAZY_PACKAGES = ("attr", "attrs")


def plugin_stdlib() -> list[str]:
    return [name for name in PLUGIN_STDLIB if importlib.util.find_spec(name) is not None]


def strip_local_symbols(app: Path, keep: set[Path]) -> None:
    """Drops local symbols from the bundle's Mach-O libraries (1 to 2 MB); the exports stay. Never the
    executable or the PKHeX helper: both carry an archive after their Mach-O image."""
    for path in app.rglob("*"):
        if path.is_file() and not path.is_symlink() and path not in keep:
            with path.open("rb") as f:
                if f.read(4) not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
                    continue
            subprocess.run(["strip", "-x", str(path)], check=True, capture_output=True)


def clear_cfg(exe: Path) -> None:
    """PyInstaller's Windows bootloader enables Control Flow Guard; Unicorn faults in a CFG process
    (unicorn-engine/unicorn#2281), python.exe has it off. Clear GUARD_CF in DllCharacteristics.
    Trap: a stale header CheckSum reads as a tampered file to antivirus heuristics; recompute it."""
    data = bytearray(exe.read_bytes())
    pe = int.from_bytes(data[0x3C:0x40], "little")
    assert data[pe:pe + 4] == b"PE\0\0", exe
    field = pe + 24 + 70
    flags = int.from_bytes(data[field:field + 2], "little")
    data[field:field + 2] = (flags & ~0x4000).to_bytes(2, "little")
    checksum = pe + 24 + 64
    data[checksum:checksum + 4] = pe_checksum(data, checksum).to_bytes(4, "little")
    exe.write_bytes(data)


def mark_windowed(folder: Path) -> None:
    """Marks the console-bootloader pokeldn.exe GUI-subsystem: Windows opens no console for the app, nor for
    its runs, which start pokeldn.exe itself with pipes (pokeldn/app/runner.py, docs/gui.md, Build a desktop app)."""
    set_subsystem(folder / "pokeldn.exe", 2)


def set_subsystem(exe: Path, subsystem: int) -> None:
    """IMAGE_SUBSYSTEM_WINDOWS_GUI is 2, WINDOWS_CUI 3; the CheckSum is recomputed as in clear_cfg."""
    data = bytearray(exe.read_bytes())
    pe = int.from_bytes(data[0x3C:0x40], "little")
    assert data[pe:pe + 4] == b"PE\0\0", exe
    field = pe + 24 + 68
    data[field:field + 2] = subsystem.to_bytes(2, "little")
    checksum = pe + 24 + 64
    data[checksum:checksum + 4] = pe_checksum(data, checksum).to_bytes(4, "little")
    exe.write_bytes(data)


def pe_checksum(data: bytes, field: int) -> int:
    """The PE optional header CheckSum (imagehlp CheckSumMappedFile), skipping its own four bytes."""
    padded = bytes(data[:field]) + b"\0\0\0\0" + bytes(data[field + 4:]) + b"\0" * (len(data) % 2)
    total = sum(memoryview(padded).cast("H"))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total + len(data)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    firmware = (FIRMWARE, FIRMWARE_S2, FIRMWARE_S3, FIRMWARE_C3, FIRMWARE_C6, FIRMWARE_PAD, FIRMWARE_PAD_ESP32, FIRMWARE_BLE,
                FIRMWARE_BLE_C6, *FIRMWARE_SCREEN)
    missing = [str(path) for path in firmware if not path.is_file()]
    if missing:
        raise SystemExit(f"Missing firmware: {', '.join(missing)}. Build the images "
                         "as described in docs/gui.md before packing.")
    client = CLIENT / platform_key()
    if not (client / MARKER).is_file():
        raise SystemExit("Missing the Flet client that takes file drops. Build it with "
                         "python scripts/build_client.py (needs Flutter) before packing.")
    if not (UNICORN / MARKER_UNICORN).is_file():
        raise SystemExit("Missing the ARM-only Unicorn. Build it with python scripts/build_unicorn.py "
                         "(needs CMake) before packing.")
    if importlib.util.find_spec("PyInstaller") is None:
        raise SystemExit("Install desktop build dependencies: python -m pip install -r gui/requirements.txt")
    service = ROOT / "services" / "pkhex"
    subprocess.run(["dotnet", "publish", str(service), "-c", "Release", "-r", runtime_id(),
                    "-o", str(service / "dist"), "-warnaserror"], check=True)
    executable = service / "dist" / ("pokeldn-pkhex.exe" if sys.platform == "win32" else "pokeldn-pkhex")
    with tempfile.TemporaryDirectory(prefix="pokeldn-pack-") as folder:
        stage = Path(folder) / "files"
        stage.mkdir()
        mac_icon = compile_mac_icon(Path(tempfile.mkdtemp(dir=folder))) if sys.platform == "darwin" else None
        icon = mac_icon / "AppIcon.icns" if mac_icon else ROOT / "gui" / "assets" / (
            "icon.ico" if sys.platform == "win32" else "icon.png")
        for name in runtime_files():
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, dest)
        dependencies = stage / "dependencies"
        if sys.platform == "darwin":
            import serial
            shutil.copytree(Path(serial.__file__).parent, dependencies / "serial",
                            ignore=shutil.ignore_patterns("__pycache__"))
            ports = dependencies / "serial/tools/list_ports_osx.py"
            source = ports.read_text().replace("import ctypes\n", "import ctypes\nimport ctypes.util\n")
            for framework in ("IOKit", "CoreFoundation"):
                source = source.replace(f"'/System/Library/Frameworks/{framework}.framework/{framework}'",
                                        f"ctypes.util.find_library('{framework}')")
            ports.write_text(source)
        data = [(stage / name, name) for name in
                ("bin", "pokeldn", "vendor/LDN/ldn", "docs", "config", "gui/assets")
                if (stage / name).exists()]
        data += [(stage / "gui/guide.md", "gui"), (executable, "services/pkhex/dist")]
        data += [(stage / "LICENSE", "."), (stage / "vendor/LDN/LICENSE", "vendor/LDN")]
        data += [(path, "gui/firmware") for path in firmware]
        # scripts/build_unicorn.py's ARM-only library, not the wheel's; unicorn looks in its own lib/.
        data += [(path, "unicorn/lib") for path in (UNICORN / "lib").iterdir()]
        args = [sys.executable, str(ROOT / "scripts/pack_flet.py"), "pack", str(ROOT / "gui" / "main.py"),
                "--name", "pokeldn", "-y",
                "--distpath", str(ROOT / "dist"), "--product-name", "pokeldn",
                "--product-version", __version__, "--file-version", f"{__version__}.0",
                "--bundle-id", APP_ID, "--add-data",
                *[f"{src}{os.pathsep}{dest}" for src, dest in data]]
        if sys.platform in ("darwin", "win32"):
            args += ["--icon", str(icon)]
        scripts = sorted(p.stem for p in (stage / "bin").glob("*.py"))
        # The console bootloader, marked GUI-subsystem after the build (mark_windowed), not --windowed's.
        console = ["--console", "--hide-console=hide-early"] if sys.platform == "win32" else []
        # A single file unpacks all of itself at every launch and every run (docs/gui.md). Flet's own
        # --onedir refuses macOS; this later PyInstaller flag wins over the --onefile Flet passes.
        onedir = ["--onedir"]
        for option in (f"--paths={dependencies}", f"--paths={ROOT}", f"--paths={ROOT / 'bin'}", f"--paths={ROOT / 'vendor' / 'LDN'}",
                       *console, *onedir,
                       *[f"--hidden-import={s}" for s in scripts],
                       *[f"--collect-submodules={m}" for m in plugin_stdlib()],
                       *[f"--collect-submodules={m}" for m in (*PLUGIN_PACKAGES, *LAZY_PACKAGES)],
                       "--collect-binaries=Crypto", "--collect-data=certifi", "--copy-metadata=websockets",
                       *[f"--exclude-module={m}" for m in platform_excludes()],
                       "--collect-submodules=esptool", "--collect-data=esptool",
                       "--collect-submodules=esp_pylib", "--collect-submodules=unicorn",
                       "--collect-submodules=pokeldn", "--collect-submodules=bleak",
                       "--collect-submodules=ldn"):
            args.append(f"--pyinstaller-build-args={option}")
        pythonpath = [str(ROOT)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])
        env = dict(os.environ, FLET_VIEW_PATH=str(client), PYTHONPATH=os.pathsep.join(pythonpath))
        if mac_icon:
            env["POKELDN_ICON_CAR"] = str(mac_icon / "Assets.car")
        result = subprocess.run(args, cwd=folder, env=env).returncode
        expected = ROOT / "dist" / (("pokeldn.app" if sys.platform == "darwin" else "pokeldn"))
        if result == 0 and not expected.exists():
            raise SystemExit("The packer produced no desktop application.")
        if result == 0 and sys.platform == "darwin":
            info_path = expected / "Contents/Info.plist"
            with info_path.open("rb") as source:
                info = plistlib.load(source)
            # The Flet viewer is the window; a one-folder Python process never checks in with the Dock and
            # bounces there forever (docs/gui.md). The single-file bootloader ran as background-only.
            info.update(CFBundleShortVersionString=__version__, CFBundleVersion=__version__, LSBackgroundOnly=True)
            # macOS kills a process that opens Bluetooth without this key: the controller service
            # (pokeldn.pad.service) runs as this app's child.
            info["NSBluetoothAlwaysUsageDescription"] = "pokeldn presses buttons on your Switch through the controller board."
            shutil.copy2(mac_icon / "Assets.car", expected / "Contents/Resources/Assets.car")
            info["CFBundleIconName"] = "AppIcon"
            with info_path.open("wb") as dest:
                plistlib.dump(info, dest)
            strip_local_symbols(expected, {expected / "Contents/MacOS/pokeldn",
                                           expected / "Contents/Frameworks/services/pkhex/dist" / executable.name})
            # macOS 26 gives a background process signed as the bundle's main executable a passive Bluetooth
            # scan with no discoveries; a bare-signed copy gets an active one (docs/gui.md, The controller).
            # The bootloader finds its files in _internal beside it.
            helpers = expected / "Contents/Helpers"
            helpers.mkdir(exist_ok=True)
            helper = helpers / "pokeldn-bluetooth"
            shutil.copy2(expected / "Contents/MacOS/pokeldn", helper)
            (helpers / "_internal").symlink_to("../Frameworks")
            subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(expected)], check=True)
            # macOS keeps a privacy permission for the code meeting the requirement it was granted to. An ad-hoc
            # signature's own names one build's hash, so each update would ask again for Documents, Downloads and Bluetooth.
            for path, identifier in ((helper, "pokeldn-bluetooth"), (expected, info["CFBundleIdentifier"])):
                subprocess.run(["codesign", "--force", "--sign", "-", "--identifier", identifier, "--requirements",
                                f'=designated => identifier "{identifier}"', str(path)], check=True)
        if result == 0 and sys.platform == "win32":
            clear_cfg(expected / "pokeldn.exe")
            mark_windowed(expected)
        if result == 0 and sys.platform.startswith("linux"):
            (ROOT / "dist" / f"{APP_ID}.desktop").unlink(missing_ok=True)
        return result


if __name__ == "__main__":
    sys.exit(main())
