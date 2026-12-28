"""Offline tests for pokeldn FRLG Archipelago: catalog, RFU protocol, HostSession framing,
WebSocket client, APWorld generation across all options, bridge CLI commands, YAML generation,
and archipelago.pokemod build/relocation across all 12 cartridges."""

import ast
import asyncio
import importlib.util
import json
import pathlib
import random
import struct
import sys
import types
import zipfile

import pytest

from pokeldn.frlg.archipelago import BASE_ID, GAME_NAME, catalog, protocol
from pokeldn.frlg.archipelago.apworld import build_apworld
from pokeldn.frlg.archipelago.bridge import ArchipelagoBridge
from pokeldn.frlg.archipelago.tracker import build_state_snapshot
from pokeldn.frlg.archipelago.ws_client import ArchipelagoClient
from pokeldn.frlg.link import host_session
from pokeldn.frlg.mods import kit, package, resident
from pokeldn.frlg.rom import builds
from pokeldn.gba import gbaframe, ni, rfu

ROOT = pathlib.Path(__file__).resolve().parents[1]
MOD_DIR = ROOT / "examples" / "mods" / "archipelago"
APWORLD_SRC = ROOT / "pokeldn" / "frlg" / "archipelago" / "apworld" / "pokeldn_frlg" / "__init__.py"


def _load_apworld_module():
    """Import pokeldn_frlg/__init__.py with lightweight Archipelago BaseClasses/Options stubs."""
    class _ItemClassification:
        progression = "progression"
        useful = "useful"
        filler = "filler"
        trap = "trap"

    class _Item:
        def __init__(self, name, classification, code, player):
            self.name, self.classification, self.code, self.player = name, classification, code, player

    class _Location:
        def __init__(self, player, name, address, parent):
            self.player, self.name, self.address, self.parent = player, name, address, parent
            self.access_rule = None

    class _Region:
        def __init__(self, name, player, multiworld):
            self.name, self.player, self.multiworld = name, player, multiworld
            self.locations = []
            self.exits = []

        def connect(self, target, name=None, rule=None):
            self.exits.append((target.name, rule))

    class _Tutorial:
        def __init__(self, *args):
            self.args = args

    class _OptBase:
        pass

    class _OptionGroup:
        def __init__(self, name, opts):
            self.name, self.opts = name, opts

    base_mod = types.ModuleType("BaseClasses")
    base_mod.Item = _Item
    base_mod.ItemClassification = _ItemClassification
    base_mod.Location = _Location
    base_mod.Region = _Region
    base_mod.Tutorial = _Tutorial

    opt_mod = types.ModuleType("Options")
    for nm in ("Choice", "DefaultOnToggle", "PerGameCommonOptions", "Range", "Toggle"):
        setattr(opt_mod, nm, _OptBase)
    opt_mod.OptionGroup = _OptionGroup

    worlds_pkg = types.ModuleType("worlds")
    auto_mod = types.ModuleType("worlds.AutoWorld")
    auto_mod.WebWorld = type("WebWorld", (), {})
    auto_mod.World = type("World", (), {})

    saved = {k: sys.modules.get(k) for k in ("BaseClasses", "Options", "worlds", "worlds.AutoWorld")}
    sys.modules.update({"BaseClasses": base_mod, "Options": opt_mod, "worlds": worlds_pkg, "worlds.AutoWorld": auto_mod})
    try:
        spec = importlib.util.spec_from_file_location("_test_pokeldn_frlg_apworld", APWORLD_SRC)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def test_catalog_ids_unique_and_match_apworld(tmp_path):
    assert len(catalog.LOCATIONS) == 120
    assert len(catalog.LOCATIONS_BY_BIT) == len(catalog.LOCATIONS)
    assert len(catalog.LOCATIONS_BY_ID) == len(catalog.LOCATIONS)
    assert len(catalog.LOCATIONS_BY_NAME) == len(catalog.LOCATIONS)
    assert len(catalog.ITEMS_BY_CODE) == len(catalog.ITEMS)
    assert len(catalog.ITEMS_BY_ID) == len(catalog.ITEMS)
    assert len(catalog.ITEMS_BY_NAME) == len(catalog.ITEMS)

    apmod = _load_apworld_module()
    assert apmod.GAME_NAME == GAME_NAME
    assert apmod.BASE_ID == BASE_ID
    assert [(b, n, r) for b, n, r in apmod.LOCATIONS] == [(l.bit, l.name, l.region) for l in catalog.LOCATIONS]
    assert [(c, n, k) for c, n, k in apmod.ITEMS] == [(i.code, i.name, i.classification) for i in catalog.ITEMS]

    # Verify .apworld builds with manifest, world module, and setup doc
    apw = build_apworld.build(tmp_path / "pokeldn_frlg.apworld")
    with zipfile.ZipFile(apw) as zf:
        names = set(zf.namelist())
        assert "pokeldn_frlg/__init__.py" in names
        assert "pokeldn_frlg/archipelago.json" in names
        assert "pokeldn_frlg/docs/setup_en.md" in names
        manifest = json.loads(zf.read("pokeldn_frlg/archipelago.json").decode("utf-8"))
        assert manifest["game"] == GAME_NAME


@pytest.mark.parametrize("goal", [0, 1, 2, 3])
@pytest.mark.parametrize("dex,hidden,legs,traps", [
    (True, True, True, False),
    (False, False, False, True),
    (True, False, True, True),
])
def test_apworld_generation_matrix(goal, dex, hidden, legs, traps):
    """Verify APWorld regions, itempool size == location count, and rules across option combos."""
    apmod = _load_apworld_module()

    class _FakeMW:
        def __init__(self):
            self.regions = []
            self.itempool = []
            self.completion_condition = {}

        def get_location(self, name, player):
            for r in self.regions:
                for loc in r.locations:
                    if loc.name == name and loc.player == player:
                        return loc
            raise KeyError(name)

    world = apmod.PokeldnFRLGWorld()
    world.player = 1
    world.multiworld = _FakeMW()
    world.random = random.Random(42)
    world.options = types.SimpleNamespace(
        goal=goal,
        enable_traps=traps,
        trap_chance=25,
        death_link=False,
        include_pokedex_checks=dex,
        include_hidden_items=hidden,
        include_legendaries=legs,
        free_hms=True,
        exp_multiplier=0,
    )
    world.create_regions()
    world.create_items()
    world.set_rules()
    slot_data = world.fill_slot_data()

    all_locs = [loc for r in world.multiworld.regions for loc in r.locations]
    assert len(world.multiworld.itempool) == len(all_locs)
    assert 1 in world.multiworld.completion_condition
    assert slot_data["goal"] == goal
    if goal == 2:
        assert any(loc.name == "Pokedex - 50 Species Caught" for loc in all_locs)
    if goal == 3:
        assert any(loc.name == "Cerulean Cave - Mewtwo" for loc in all_locs)


def test_rfu_protocol_roundtrip_and_goals():
    # Child HELLO
    hello = struct.pack("<HBBIHBB2x", protocol.CHILD_MAGIC, protocol.C_HELLO, 1, 0x12345678, 3, 1, 2)
    pkt = protocol.parse_child_slot(hello)
    assert pkt == {
        "kind": protocol.C_HELLO, "seq": 1, "seed_hash": 0x12345678,
        "recv_idx": 3, "flags": 1, "death_seq": 2,
    }

    # Host STATUS with 2-bit goal_mode (0..3) and goal_done flag
    for gm in range(4):
        status_words = protocol.pack_host_status(True, 5, 17, 2, 0xBEEF, goal_mode=gm, goal_done=True)
        raw = struct.pack("<7H", *status_words)
        magic, cmd, flags, total_recv, total_chk, dseq, seed_lo = struct.unpack_from("<HBBHHBH", raw, 0)
        assert magic == protocol.HOST_MAGIC and cmd == protocol.H_STATUS
        assert (flags & protocol.HSTATUS_CONNECTED) == 1
        assert ((flags >> protocol.HSTATUS_GOAL_SHIFT) & protocol.HSTATUS_GOAL_MASK) == gm
        assert (flags & protocol.HSTATUS_GOAL_DONE) != 0
        assert (total_recv, total_chk, dseq, seed_lo) == (5, 17, 2, 0xBEEF)

    # All 4 goal modes fire on the exact right bits
    for gm, bit_mask in ((0, 1 << 11), (1, 0xFF), (2, 1 << 20), (3, 1 << 26)):
        goals = []
        eng = protocol.ArchipelagoEngine(on_goal=lambda: goals.append(True), log=lambda *a: None)
        eng.set_goal_mode(gm)
        eng.feed_child_slot(struct.pack("<HBBBBQ", protocol.CHILD_MAGIC, protocol.C_CHECK_PAGE, 1, 0, 0, bit_mask))
        assert goals == [True] and eng.goal_reported


def test_rfu_leader_host_session_end_to_end():
    """Simulate a GBA child completing CHILD_NI -> UNI -> C_HELLO -> receiving Rare Candy x3 -> C_ACK_ITEM."""
    checks_seen = []
    engine = protocol.ArchipelagoEngine(on_checks=checks_seen.extend, log=lambda *a: None)
    engine.set_ap_connected(True, seed_hash=0xCAFEBABE)
    engine.set_received_items([
        protocol.QueuedItem.from_ap_id(0, catalog.ITEMS_BY_NAME["Rare Candy x3"].ap_id, sender="Alice"),
        protocol.QueuedItem.from_ap_id(1, catalog.ITEMS_BY_NAME["Master Ball"].ap_id, sender="Bob"),
    ])
    sess = host_session.HostSession(engine=engine, rfu_kwargs={"skip_parent_ni": True}, log=lambda *a: None)

    # Child connects (TYPE_C)
    assert sess.rfu.receive(gbaframe.build_connect(b"\x34\x12")) == "connect"
    # Drain A + link_state(0)
    assert sess.rfu.tick() is not None
    assert sess.rfu.tick() is not None

    # Complete CHILD_NI (START -> DATA -> END -> NULL)
    child_ni = ni.NISender(ni.build_game_data(0x04, 12345, "POKELDN"))
    ts = 1
    while True:
        slot = child_ni.next_slot()
        if slot is None:
            break
        ev = sess.rfu.receive(gbaframe.wrap_t(slot, ts))
        ts += 1
        sess.rfu.tick()
        if ev == "child_ni_complete_no_parent_ni":
            break
    assert sess.rfu.state == "UNI"

    # Child sends C_HELLO (recv_idx=0) over UNI
    hello = struct.pack("<HBBIHBB2x", protocol.CHILD_MAGIC, protocol.C_HELLO, 1, 0, 0, 0, 0)
    assert sess.rfu.receive(gbaframe.wrap_t(rfu.uni_slot(hello), ts)) == "uni"
    engine.feed_child_slot(sess.rfu.child_cmd)
    assert engine.hello_seen and engine.console_recv_idx == 0

    # Drain link_state(1) then verify host emits 3x H_ITEM_TEXT + 1x H_GIVE_ITEM for Rare Candy x3
    sess.rfu.tick()
    seen_cmds = []
    for _ in range(4):
        frame = sess.rfu.tick(engine.tick())
        # Extract parent Row 0 from TYPE_T (header 4B + ts 4B + len/meta 4B + LLSF 3B = offset 15)
        row0 = frame[15:29]
        magic, cmd = struct.unpack_from("<HB", row0, 0)
        assert magic == protocol.HOST_MAGIC
        seen_cmds.append(cmd)
    assert seen_cmds.count(protocol.H_ITEM_TEXT) == 3
    assert seen_cmds.count(protocol.H_GIVE_ITEM) == 1

    # Child sends C_ACK_ITEM(1) -> host advances to Master Ball
    ack = struct.pack("<HBBH8x", protocol.CHILD_MAGIC, protocol.C_ACK_ITEM, 2, 1)
    assert sess.rfu.receive(gbaframe.wrap_t(rfu.uni_slot(ack), ts + 1)) == "uni"
    engine.feed_child_slot(sess.rfu.child_cmd)
    assert engine.console_recv_idx == 1

    # Child sends C_ACK_ITEM(2) so all items are delivered, then test H_TOAST + C_TELEMETRY
    ack2 = struct.pack("<HBBH8x", protocol.CHILD_MAGIC, protocol.C_ACK_ITEM, 3, 2)
    engine.feed_child_slot(ack2)
    tseq = engine.queue_toast("Hint: Surf in Fuchsia")
    toast_cmds = [struct.pack("<7H", *engine.tick())[2] for _ in range(4)]
    assert toast_cmds.count(protocol.H_ITEM_TEXT) == 3 and toast_cmds.count(protocol.H_TOAST) == 1

    # Child sends C_TELEMETRY (Viridian City = 89, party=6, 3 badges, 42 caught, $12345, toast_seq=tseq)
    tel = struct.pack("<HBBBBBBIBB", protocol.CHILD_MAGIC, protocol.C_TELEMETRY, 4, 89, 6, 0x07, 42, 12345, tseq, 0)
    engine.feed_child_slot(tel)
    assert engine.map_name == "Viridian City"
    assert (engine.party_count, engine.badges_mask, engine.dex_caught, engine.money) == (6, 0x07, 42, 12345)
    assert not engine._toast_queue


def test_client_message_handling_and_deathlink_cooldown():
    sent_frames = []

    class FakeWS:
        async def send(self, payload):
            sent_frames.append(json.loads(payload))

    ws = FakeWS()
    deaths = []
    engine = protocol.ArchipelagoEngine(
        on_death=lambda: deaths.append(True),
        log=lambda *a: None,
    )
    client = ArchipelagoClient(
        "ws://127.0.0.1:38281", "Red", death_link=True,
        on_connected=lambda msg: engine.set_ap_connected(True, 0xAABBCCDD),
        on_items=engine.set_received_items,
        on_death=lambda s, c: engine.trigger_death_link(),
        log=lambda *a: None,
    )

    async def drive_ws():
        await client._handle_message(ws, {"cmd": "RoomInfo", "seed_name": "TEST123"})
        assert sent_frames[-1][0]["cmd"] == "Connect"
        await client._handle_message(ws, {
            "cmd": "Connected", "team": 0, "slot": 1,
            "players": [{"slot": 1, "alias": "Red"}, {"slot": 2, "alias": "Alice"}],
        })
        await client._handle_message(ws, {
            "cmd": "Bounced", "tags": ["DeathLink"],
            "data": {"source": "Alice", "cause": "Fell in a pit"},
        })
        # Second DeathLink immediately inside cooldown is ignored
        await client._handle_message(ws, {
            "cmd": "Bounced", "tags": ["DeathLink"],
            "data": {"source": "Alice", "cause": "Bounce loop"},
        })

    asyncio.run(drive_ws())
    assert engine.host_death_seq == 1
    # Console white-out during cooldown does not re-bounce
    engine.feed_child_slot(struct.pack("<HBBB9x", protocol.CHILD_MAGIC, protocol.C_DEATH, 1, 1))
    assert deaths == []


def test_bridge_interactive_commands_and_yaml(tmp_path):
    logs = []
    bridge = ArchipelagoBridge(mock_server=False, over_ip="127.0.0.1", log=logs.append)
    bridge.engine.set_ap_connected(True, seed_hash=0x12345678)
    bridge.handle_command("/give rare candy")
    assert len(bridge.engine.received_items) == 1
    assert bridge.engine.received_items[0].wire_id == catalog.ITEM_RARE_CANDY
    assert bridge.engine.received_items[0].wire_param == 3
    bridge.handle_command("/death test")
    assert bridge.engine.host_death_seq == 1
    for cmd in ("/status", "/goal", "/items", "/checks", "/missing", "/help"):
        bridge.handle_command(cmd)
    assert any("RFU=" in line for line in logs)
    assert any("remaining check(s)" in line for line in logs)

    # Test live tracker state snapshot + /toast command
    bridge.handle_command("/toast Hello Kanto!")
    bridge.engine.set_goal_mode(protocol.GOAL_EIGHT_BADGES)
    snap = build_state_snapshot(bridge)
    assert snap["ap_connected"] is True
    assert snap["total_locations"] == 120
    assert len(snap["items"]) == 1 and snap["items"][0]["label"] == "Rare Candy x3 (Host)"
    assert snap["items"][0]["pocket"] == "ITEMS"
    assert snap["goal"] == "eight_badges"
    assert {loc["region"] for loc in snap["locations"]} == {r["name"] for r in snap["regions"]}
    assert len(snap["telemetry"]["badges"]) == 8
    assert any("Hello Kanto!" in e for e in snap["events"])
    assert "Full Party Heal" in snap["catalog_items"]
    assert "Freeze Trap" in snap["catalog_items"]

    # Test YAML rendering from bin/frlg_ap_host.py
    spec = importlib.util.spec_from_file_location("_frlg_ap_host", ROOT / "bin" / "frlg_ap_host.py")
    host_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host_mod)
    yml = host_mod.render_player_yaml("Red", goal="eight_badges", death_link=True, enable_traps=True)
    assert "name: Red" in yml and f"game: {GAME_NAME}" in yml and "goal: eight_badges" in yml


def test_archipelago_mod_builds_and_checks(tmp_path):
    if kit.ready():
        pytest.skip(kit.ready())
    mod = kit.build(MOD_DIR)
    mod_path = tmp_path / "archipelago.pokemod"
    package.write(mod_path, mod)
    loaded = package.read(mod_path)
    assert loaded.manifest.id == "archipelago"
    assert loaded.blocks <= 4
    assert len(loaded.manifest.options) == 13
    # Verify it relocates cleanly for all 12 cartridges
    program = resident.Program.loads(loaded.program)
    defaults = tuple(opt.default for opt in loaded.manifest.options)
    for build in builds.BUILDS.values():
        image = program.image(0, "archipelago", build, defaults)
        assert image[:4] == b"PKMD"
