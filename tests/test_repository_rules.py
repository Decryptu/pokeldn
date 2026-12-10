import ast
from importlib.util import resolve_name
from pathlib import Path
import re
import subprocess

import pytest

import frlg_mg_client
import frlg_mg_host
import frlg_trade_host
import frlg_trade_join
from pokeldn.ldn import esp32


ROOT = Path(__file__).resolve().parents[1]
GAME_PACKAGES = {"bdsp", "frlg", "gba", "lgpe", "pla", "rse", "sv", "swsh", "za"}
PRIVATE_SUFFIXES = {
    ".keys", ".pk3", ".ek3", ".pb7", ".pk8", ".pb8", ".pa8", ".pk9", ".pa9",
    ".wc8", ".log", ".jsonl", ".pcap", ".pcapng", ".trace",
}


def test_wireless_layer_does_not_import_game_code():
    violations = []
    for source in sorted((ROOT / "pokeldn/ldn").rglob("*.py")):
        package = ".".join(source.relative_to(ROOT).parent.parts)
        for node in ast.walk(ast.parse(source.read_bytes())):
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                module = resolve_name("." * node.level + (node.module or ""), package)
                imports = [f"{module}.{alias.name}" for alias in node.names]
            else:
                continue
            for name in imports:
                root, _, rest = name.partition(".")
                if root == "pokeldn" and rest.split(".")[0] in GAME_PACKAGES:
                    violations.append(f"{source.relative_to(ROOT)}:{node.lineno}: {name}")
    assert not violations, violations


def test_git_index_excludes_local_keys_records_and_traces():
    if not (ROOT / ".git").exists():
        pytest.skip("requires a Git checkout")
    listed = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT, text=True)
    private = []
    for name in filter(None, listed.split("\0")):
        path = Path(name.lower())
        if (path.parts[0] in {"captures", "scratchpad"} or
                ".switch" in path.parts or path.suffix in PRIVATE_SUFFIXES):
            private.append(name)
    assert not private, private


def test_esp32_firmware_and_host_agree_on_serial_protocol_ids():
    firmware = ROOT / "firmware/esp32/main"
    names = r"(?:CMD_\w+|MSG_\w+|PROTOCOL_VERSION)"
    entries = []
    for path in (firmware / "radio.c", firmware / "wire.c"):
        entries.extend(re.findall(
            rf"\b({names})(?:\s*=\s*|[ \t]+)(0[xX][\da-fA-F]+|\d+)\b",
            path.read_text(encoding="utf-8"),
        ))
    board = {name: int(value, 0) for name, value in entries}
    host = {name: value for name, value in vars(esp32).items() if re.fullmatch(names, name)}
    assert len(board) == len(entries), entries
    assert board == host
    for prefix in ("CMD_", "MSG_"):
        values = [value for name, value in host.items() if name.startswith(prefix)]
        assert len(values) == len(set(values))


@pytest.mark.parametrize(("main", "args"), [
    (frlg_trade_join.main, ["--live", "--verbose"]),
    (frlg_mg_client.main, ["--verbose"]),
    (frlg_trade_host.main, ["--verbose"]),
    (frlg_mg_host.main, ["--verbose"]),
])
def test_live_frlg_commands_refuse_packet_logging_before_opening_a_radio(main, args, capsys):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert "--capture" in capsys.readouterr().err


@pytest.mark.parametrize("main", [frlg_trade_host.main, frlg_mg_host.main])
def test_frlg_host_config_preview_accepts_verbose_without_a_radio(main, capsys):
    assert main(["--print-effective-config", "--verbose"]) == 0
    assert capsys.readouterr().out


def test_frlg_gift_export_accepts_verbose_without_a_radio(tmp_path):
    gift = tmp_path / "gift.pokegift"
    assert frlg_mg_host.main(["--gift", "celebi", "--export-gift", str(gift), "--verbose"]) == 0
    assert gift.is_file()
