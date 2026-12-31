#!/usr/bin/env python3
"""Check a frozen desktop app without keys or a connected board."""
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


# scripts/build_client.py compiles gui/flet_drop into the client; Flet's own client lacks it.
DROP = b"package:flet_drop"


def pe_subsystem(exe: Path) -> int:
    data = exe.read_bytes()
    pe = int.from_bytes(data[0x3C:0x40], "little")
    return int.from_bytes(data[pe + 24 + 68:pe + 24 + 70], "little")


MACOS_FLOOR = (12, 0)   # what .github/release-notes.md promises


def macho_minos(data: bytes) -> tuple[int, int] | None:
    """The oldest macOS a 64-bit Mach-O image targets, the newest of a universal file's; None for others."""
    if data[:4] == b"\xca\xfe\xba\xbe":
        count = int.from_bytes(data[4:8], "big")
        if count > 8:   # a Java class shares the magic
            return None
        slices = [struct.unpack_from(">5I", data, 8 + 20 * i) for i in range(count)]
        return max(filter(None, (macho_minos(data[at:at + size]) for _, _, at, size, _ in slices)), default=None)
    if data[:4] != b"\xcf\xfa\xed\xfe":
        return None
    at = 32
    for _ in range(int.from_bytes(data[16:20], "little")):
        command, size = struct.unpack_from("<2I", data, at)
        if command in (0x32, 0x24):   # LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX
            version, = struct.unpack_from("<I", data, at + (12 if command == 0x32 else 8))
            return version >> 16, version >> 8 & 0xFF
        at += size
    return None


def too_new(bundle: Path) -> list[str]:
    """The bundle's binaries that need a newer macOS than MACOS_FLOOR."""
    found = []
    for path in sorted(bundle.rglob("*")):
        if path.is_file() and not path.is_symlink():
            minos = macho_minos(path.read_bytes())
            if minos and minos > MACOS_FLOOR:
                found.append(f"{path.relative_to(bundle)} needs macOS {minos[0]}.{minos[1]}")
    return found


def check() -> None:
    from pokeldn import __version__
    from pokeldn import gifts, pokemon
    from pokeldn.app import paths, runner
    import gui.app
    import gui.views.games
    import gui.views.pokemon
    from serial.tools import list_ports

    assert getattr(sys, "frozen", False)
    if sys.platform == "win32":
        assert runner.command("--run", "x")[0] == sys.executable
    root = Path(sys._MEIPASS)
    assert Path(pokemon.HERE) == root / "services/pkhex"
    assert (root / "gui/firmware/pokeldn-radio.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-s2.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-s3.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-c3.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-c6.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-ble.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-ble-c6.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-e32r40t.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-ideaspark19.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-szpi.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-sticks3.bin").is_file()
    assert (root / "gui/firmware/pokeldn-radio-atomecho.bin").is_file()
    assert not (root / "config/host.local.toml").exists()
    assert not (root / "scratchpad").exists()
    assert (root / "LICENSE").is_file()
    assert (root / "vendor/LDN/LICENSE").is_file()
    from pokeldn.frlg.rom import custom_code
    # mov r0, #1; bx lr: Check offline runs it under the bundled Unicorn.
    assert custom_code.check(bytes.fromhex("0100a0e31eff2fe1")).frames == 1
    from pokeldn.ldn import crypto
    packet = b"pokeldn" * 50
    assert crypto.decompress(crypto.compress(packet)) == (packet, True)
    import unicorn
    # scripts/build_unicorn.py's library: ARM and ARM64 only.
    assert unicorn.uc_arch_supported(unicorn.UC_ARCH_ARM64) and not unicorn.uc_arch_supported(unicorn.UC_ARCH_X86)
    if sys.platform.startswith("linux"):
        import flet_desktop
        import tarfile
        assert str(root) not in os.environ.get("LD_LIBRARY_PATH", ""), os.environ["LD_LIBRARY_PATH"]
        client = Path(flet_desktop.get_package_bin_dir()) / flet_desktop.get_artifact_filename()
        with tarfile.open(client) as archive:
            assert DROP in archive.extractfile("flet/lib/libapp.so").read()
    if sys.platform == "win32":
        import flet_desktop
        import zipfile
        with zipfile.ZipFile(Path(flet_desktop.get_package_bin_dir()) / "flet-windows.zip") as archive:
            assert DROP in archive.read("flet/data/app.so")
    if sys.platform == "darwin":
        import plistlib
        import tarfile
        with tempfile.TemporaryDirectory(prefix="pokeldn-view-check-") as folder:
            with tarfile.open(root / "flet_desktop/app/flet-macos.tar.gz") as archive:
                archive.extractall(folder, filter="data")
            bundle, = Path(folder).glob("*.app")
            assert DROP in (bundle / "Contents/Frameworks/App.framework/App").read_bytes()
            result = subprocess.run(["codesign", "--display", "--entitlements", "-", "--xml", str(bundle)],
                                    capture_output=True, check=True)
            entitlements = plistlib.loads(result.stdout) if result.stdout else {}
            assert entitlements.get("com.apple.security.files.user-selected.read-write"), entitlements
            subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)],
                           capture_output=True, check=True)
    # The raid finder scans in the bundled PKHeX helper (services/pkhex/RaidScan.cs), trimmed with it.
    from pokeldn.sv import raid_search
    assert raid_search.FAST
    found = raid_search.search(0, 10_000_000, raid_search.contexts("violet", "paldea", "6star", "standard"),
                               shiny=True)
    assert len(found) == 12 and all(f.is_shiny for f in found), found
    trainer = {"ot": "POKELDN", "tid": 12345, "sid": 54321, "language": 2, "gender": 0}
    with tempfile.TemporaryDirectory(prefix="pokeldn-check-") as folder:
        pokemon.POKEMON = Path(folder)
        for game in pokemon.EXTENSIONS:
            result = pokemon.SERVICE.make(game, 25, trainer)
            assert result["legal"] and pokemon.SERVICE.check(game, result["file"])["legal"]
        for game, script, options in (
                ("frlg", "bin/frlg_mg_host.py", ("--gift", "celebi")),
                ("frlg-code", "bin/frlg_mg_host.py", ("--buffer-script", "save-dump", "--dump-size", "64")),
                ("swsh", "bin/swsh_gift_host.py", ("--species", "25"))):
            source, copy = Path(folder) / f"{game}.pokegift", Path(folder) / f"{game}-copy.pokegift"
            for args in ((*options, "--export-gift", str(source)),
                         ("--gift-file", str(source), "--export-gift", str(copy))):
                subprocess.run(runner.command("--run", script, *args),
                               capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
            assert source.read_bytes() == copy.read_bytes()
            assert gifts.load(copy, game="frlg" if game == "frlg-code" else game).variants
        print("FRLG gifts, console code and Sword/Shield gift files verified")
    list(list_ports.comports())
    # The ROM encoder is a child of the app: the frozen app has no multiprocessing.
    from pokeldn.frlg.gift import rom_transfer
    from pokeldn.switch import cartridge
    assert cartridge.PACKAGES
    image = bytearray(0x1E4000)
    for at, original, _ in rom_transfer.builds.wrapper_patches("BPRE"):
        image[at:at + len(original)] = original
    child = rom_transfer.encoder(bytes(image), b"")
    job = child.submit(rom_transfer._worker_encode, "BPRE", [None] * rom_transfer.BLOCKS, 3, {})
    assert job.result()[0], "the ROM encoder returned no order"
    child.shutdown()
    print("ROM encoder verified")
    scripts = sorted((Path(paths.ROOT) / "bin").glob("*.py"))
    for path in scripts:
        result = subprocess.run(runner.command("--run", str(path), "--help"),
                                capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
        assert "usage:" in result.stdout and not result.stderr, (path.name, result.stdout, result.stderr)
    result = subprocess.run(runner.command("--module", "esptool", "version"),
                            capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    assert "esptool" in result.stdout and not result.stderr, (result.stdout, result.stderr)
    result = subprocess.run(runner.command("--module", "gui.board", "--help"),
                            capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    assert "--firmware" in result.stdout and not result.stderr, (result.stdout, result.stderr)
    print(f"{len(scripts)} launchers and seven Pokemon formats verified")
    print(f"pokeldn {__version__}")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from pokeldn import __version__

        executable = sys.argv[1]
        if sys.platform == "win32":
            # pokeldn.exe opens no console, and its runs are pokeldn.exe itself (scripts/pack_app.py): the
            # run below proves the GUI-subsystem exe keeps the pipes a run's log and Stop need.
            folder = Path(executable).resolve().parent
            assert pe_subsystem(folder / "pokeldn.exe") == 2, "pokeldn.exe must be GUI-subsystem"
            assert not (folder / "pokeldn-run.exe").exists(), "runs start pokeldn.exe itself"
        result = subprocess.run([executable, "--run", str(Path(__file__).resolve())],
                                capture_output=True, text=True, encoding="utf-8", timeout=180)
        assert result.returncode == 0, (hex(result.returncode & 0xFFFFFFFF), result.stdout, result.stderr)
        assert "seven Pokemon formats verified" in result.stdout, (result.stdout, result.stderr)
        assert not result.stderr, result.stderr
        assert f"pokeldn {__version__}\n" in result.stdout, result.stdout
        if sys.platform == "darwin":
            import plistlib
            executable = Path(sys.argv[1]).resolve()
            bundle = next((p for p in executable.parents if p.suffix == ".app"),
                          executable.parent / "pokeldn.app")
            newer = too_new(bundle)
            assert not newer, "\n".join(newer)
            with (bundle / "Contents/Info.plist").open("rb") as source:
                info = plistlib.load(source)
            assert info["CFBundleShortVersionString"] == __version__, info
            assert info["CFBundleVersion"] == __version__, info
            assert info.get("LSBackgroundOnly") is True, info   # one Dock icon: the viewer's
            assert info.get("NSBluetoothAlwaysUsageDescription"), info   # or macOS kills the controller service
            # The controller service runs from a bare-signed copy: as the bundle's main executable macOS 26
            # delivers it no Bluetooth discoveries (scripts/pack_app.py).
            helper = bundle / "Contents/Helpers/pokeldn-bluetooth"
            signature = subprocess.run(["codesign", "-dv", str(helper)], capture_output=True, text=True).stderr
            assert "Identifier=pokeldn-bluetooth" in signature and "Info.plist=not bound" in signature, signature
            started = subprocess.run([str(helper), "--module", "platform"], capture_output=True, text=True, timeout=60)
            assert started.returncode == 0 and "macOS" in started.stdout, (started.stdout, started.stderr)
        print(result.stdout, end="")
    else:
        check()
