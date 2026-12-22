"""The frozen app check's reading of the macOS version each bundled binary needs."""

import importlib.util
from pathlib import Path
import struct

SPEC = importlib.util.spec_from_file_location(
    "check_app", Path(__file__).resolve().parents[1] / "scripts" / "check_app.py")
check_app = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_app)


def macho(major, minor=0, old=False):
    version = major << 16 | minor << 8
    command = struct.pack("<4I", 0x24, 16, version, 0) if old else struct.pack("<6I", 0x32, 24, 1, version, 0, 0)
    other = struct.pack("<2I", 0x1B, 24) + bytes(16)
    return struct.pack("<8I", 0xFEEDFACF, 0, 0, 6, 2, len(other + command), 0, 0) + other + command


def test_both_load_commands_and_universal_files_are_read():
    assert check_app.macho_minos(macho(27, 3)) == (27, 3)
    assert check_app.macho_minos(macho(10, 13, old=True)) == (10, 13)
    thin = [macho(11), macho(26)]
    at = [64, 64 + len(thin[0])]
    fat = struct.pack(">2I", 0xCAFEBABE, 2) + b"".join(
        struct.pack(">5I", 0, 0, a, len(t), 0) for a, t in zip(at, thin))
    assert check_app.macho_minos(fat.ljust(64, b"\0") + b"".join(thin)) == (26, 0)
    assert check_app.macho_minos(b"\xca\xfe\xba\xbe\0\0\0\x3d" + bytes(40)) is None     # a Java class
    assert check_app.macho_minos(b"text") is None


def test_only_binaries_newer_than_the_promised_macos_are_named(tmp_path):
    (tmp_path / "old.so").write_bytes(macho(12))
    (tmp_path / "new.dylib").write_bytes(macho(12, 1))
    (tmp_path / "notes.txt").write_bytes(b"x")
    assert check_app.too_new(tmp_path) == ["new.dylib needs macOS 12.1"]


def test_the_floor_is_the_one_the_release_notes_and_builds_use():
    root = Path(__file__).resolve().parents[1]
    assert "macOS requires macOS 12 or later" in (root / ".github/release-notes.md").read_text(encoding="utf-8")
    for name in ("build_client.py", "build_unicorn.py"):
        assert 'MACOS_FLOOR = "12.0"' in (root / "scripts" / name).read_text(encoding="utf-8")
