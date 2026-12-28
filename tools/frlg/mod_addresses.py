#!/usr/bin/env python3
"""Find what mods hook and call in each of the 12 cartridges -> pokeldn/frlg/mods/addresses.py.

    ./.venv/bin/python tools/frlg/mod_addresses.py            # write the table
    ./.venv/bin/python tools/frlg/mod_addresses.py --check    # fail when the table is not what the cartridges say

A function is the French one's code found again [roamers.pattern]. Where a language's own code differs, it is what the
same caller calls at the same place, or the same entry of the script command and specials tables.

HOOKED holds what a hook moves out of the way: a function's first 8 bytes, 10 when it is not on a word, each `bl` and
`ldr rX, [pc]` with what it calls or loads. A function is refused when a branch is in there or comes back into it.
"""

import argparse
import collections
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools" / "frlg")]

import roamers  # noqa: E402

from pokeldn.frlg.gift import kanto3d_transfer  # noqa: E402
from pokeldn.frlg.rom import builds  # noqa: E402

OUT = ROOT / "pokeldn" / "frlg" / "mods" / "addresses.py"
ROM, CODE_END = 0x08000000, 0x200000

# name: (French FireRed address, bytes compared, which match when several are alike) [english_names.py]
FUNCTIONS = {
    "play_starts": (0x0805814C, 0x18), "new_game": (0x08059F64, 0x40), "field_input": (0x0807033C, 0x60),
    "repel_step": (0x08086924, 0x40), "running_disallowed": (0x080C0E8C, 0x30), "text_printers": (0x08002D50, 0x50),
    "remove_bag_item": (0x0809DBC4, 0x50), "check_party_move": (0x0806F91C, 0x60), "party_has_surf": (0x0806013C, 0x40),
    "party_actions": (0x08126768, 0xA0), "evolution_target": (0x080465C0, 0x60), "show_move_type": (0x0803403C, 0x64),
    "choose_action": (0x080362D0, 0x50, 0), "storage_full": (0x08044668, 0x34), "use_ball": (0x080A5820, 0x3C),
    "bag_message": (0x0810C914, 0x40), "start_wild_battle": (0x08082F5C, 0x44), "poison_step": (0x080A4024, 0x60),
    "trainer_party": (0x08014A68, 0x60), "create_mon": (0x08041150, 0x60), "generate_wild": (0x08086268, 0x60),
    "script_give_mon": (0x080A3B28, 0x60), "scripted_wild": (0x080A3CA8, 0x60), "script_mon_pic": (0x0806F45C, 0x40),
    "script_species_name": (0x0806F548, 0x30), "script_cry": (0x0806FD7C, 0x30), "script_call_std": (0x0806DA40, 0x26, 1),
    "field_message": (0x0806CD2C, 0x28), "hidden_item": (0x080CFF68, 0x50), "mart": (0x0809FB50, 0x30),
    "trade_mon": (0x0805745C, 0x50), "trade_info": (0x080573B0, 0x34), "white_out": (0x080584DC, 0x30),
    "dex_flag": (0x0808C860, 0x18), "dex_number": (0x08046994, 0x30), "national_dex": (0x08071AD0, 0x30),
    "can_learn_machine": (0x08047328, 0x40), "set_mon_data": (0x08043A78, 0x10), "mon_level": (0x08041EC0, 0x60, 0),
    "boxed_mon": (0x0808F73C, 0x3C), "box_name": (0x0808F778, 0x20), "set_box_mon": (0x0808F5C0, 0x3C),
    "open_storage": (0x080900C8, 0x30), "zero_mon": (0x08041090, 0x20), "compact_party": (0x080971FC, 0x40),
    "count_party": (0x08044338, 0x30, 0), "calculate_stats": (0x08041B78, 0x60), "map_name": (0x080C8848, 0x40),
    "is_shiny": (0x08047B6C, 0x40), "fast_fade": (0x080746BC, 0x20), "battle_text": (0x080DC344, 0x50),
    "item_pocket": (0x0809E3C4, 0x1E), "item_price": (0x0809E2EC, 0x1E), "save_game": (0x080DDE3C, 0x50),
    "string_copy": (0x0800C894, 0x20), "string_append": (0x0800C8B4, 0x20), "number_text": (0x0800C988, 0x50),
    "item_name": (0x0809D89C, 0x1A), "species_text": (0x080446CC, 0x40), "learned_move": (0x081299CC, 0x50),
    "heal_party": (0x080A3A64, 0x30), "is_ghost": (0x08082F24, 0x38), "render_text": (0x08009110, 0x40),
    "battle_exp": (0x080251F0, 0x40), "battle_caught": (0x080310E4, 0x40), "battle_nickname": (0x080314C0, 0x40),
    "rfu_init_api": (0x080FC258, 0x30), "rfu_lman_init": (0x08101044, 0x40), "rfu_lman_end": (0x08101098, 0x20),
    "rfu_lman_init_rfu": (0x081010C4, 0x2C), "rfu_lman_establish": (0x0810114C, 0x40),
    "rfu_lman_connect": (0x08101228, 0x40), "rfu_lman_stop": (0x0810137C, 0x18), "rfu_lman_sync": (0x08101630, 0x18),
    "rfu_lman_tick": (0x0810164C, 0x40), "rfu_set_recv": (0x080076DC, 0x40), "rfu_uni_send": (0x08007768, 0x38),
    "rfu_uni_ready": (0x08007C58, 0x28), "rfu_uni_clear": (0x08007C84, 0x18), "rfu_req_send": (0x08101004, 0x38),
    "rfu_req_recv": (0x08008284, 0x30), "rfu_wait_req": (0x08006154, 0x0C), "rfu_set_username": (0x080FEA98, 0x18),
    "rfu_svc_51": (0x0800C71C, 0x08),
}
# RAM and tables, by their French address: the literal every French instruction that loads it loads elsewhere.
VARIABLES = {
    "battle_struct": 0x02023FE4, "battle_scripting": 0x02023FC0, "battle_script": 0x02023D70, "battler_fainted": 0x02023D69,
    "sent_out": 0x02023F4A, "battle_damage": 0x02023D4C, "battler": 0x02023BC0, "battler_party": 0x02023BCA,
    "battle_mons": 0x02023BE0, "battle_kind": 0x02022B48, "battle_weather": 0x02023F18, "action_cursor": 0x02023FF4,
    "move_cursor": 0x02023FF8, "battle_shown_text": 0x02022988, "battle_buffer": 0x02022BC0, "leveled_up": 0x030041F4,
    "battle_message": 0x02023E7E, "script_result": 0x020370CC, "script_var_4": 0x020370BC, "item_used": 0x0203AD2C,
    "party_menu": 0x0203B09C, "party_menu_inside": 0x0203B098, "storage": 0x03004230, "text_1": 0x02021CD0, "text_2": 0x02021CF0,
    "species_info": 0x0824CDFC, "learnsets": 0x08255E2C, "evolutions": 0x08251DCC, "battle_moves": 0x0824927C,
    "exp_tables": 0x0824C15C,
    "battle_busy": 0x02023BC4, "battle_controllers": 0x03004200, "battle_outcome": 0x02023E86,
    "type_chart": 0x08247684, "trades": 0x08265604,
    "rfu_link_status": 0x03003060, "rfu_slot_uni": 0x03003040, "rfu_req_config": 0x084352B0,
}
# How far past another variable, where only code that differs loads it
PAST = {"shared_exp": ("sent_out", 4)}
# Which literal of a function in FUNCTIONS, where too little of the code that loads it is the same in Japanese
LITERALS = {"trainers": ("trainer_party", 2), "species_names": ("trainer_party", 4), "bag_again": ("use_ball", 2)}
# What a mod can hook, in the order of the hooks' numbers: add at the end only. None reads r3, which the jump uses.
HOOKS = (
    "play_starts", "new_game", "field_input", "repel_step", "running_disallowed", "render_text", "remove_bag_item",
    "check_party_move", "party_has_surf", "party_actions", "evolution_target", "show_move_type", "choose_action", "use_ball",
    "start_wild_battle", "poison_step", "trainer_party", "generate_wild", "script_give_mon", "scripted_wild",
    "script_mon_pic", "script_species_name", "script_cry", "script_call_std", "field_message", "hidden_item", "mart",
    "trade_mon", "trade_info", "white_out", "learned_move", "battle_exp", "battle_caught", "battle_nickname",
)
SHOW_MON_PIC = 0x0806F45C, 0x40         # in the script command table, like the others a script calls
BATTLE_EXP = 0x080251F0, 0x40           # in the battle command table


def word(rom, at):
    return struct.unpack_from("<I", rom, at - ROM)[0]


def words_equal(rom, value):
    """-> where the aligned word `value` is."""
    raw, out, at = struct.pack("<I", value), [], -1
    while (at := rom.find(raw, at + 1)) >= 0:
        if at % 4 == 0:
            out.append(at + ROM)
    return out


def bl_target(rom, at):
    one, two = struct.unpack_from("<2H", rom, at - ROM)
    if one >> 11 != 0x1E or two >> 11 != 0x1F:
        return None
    offset = (one & 0x7FF) << 12 | (two & 0x7FF) << 1
    return at + 4 + offset - (1 << 23 if offset & 1 << 22 else 0)


def calls(rom):
    """-> {function: where it is called from}."""
    out = collections.defaultdict(list)
    for at in range(ROM, ROM + CODE_END, 2):
        if (target := bl_target(rom, at)) is not None:
            out[target].append(at)
    return out


def function_start(rom, at):
    """The `push {..., lr}` above `at`."""
    while struct.unpack_from("<H", rom, at - ROM)[0] >> 8 != 0xB5:
        at -= 2
    return at


class Finder:
    def __init__(self, french, build):
        self.french, self.build, self.rom = french, build, roamers.cartridge(build).read_bytes()

    def matches(self, at, size):
        return [m.start() + ROM for m in roamers.pattern(self.french, at, size).finditer(self.rom, 0, CODE_END)]

    def by_code(self, at, size, which=None):
        found = self.matches(at, size)
        if which is None:
            return found[0] if len(found) == 1 else None
        expected = self.matches_french(at, size)
        return found[which] if len(found) == expected else None

    def matches_french(self, at, size):
        return len(list(roamers.pattern(self.french, at, size).finditer(self.french, 0, CODE_END)))

    def by_caller(self, at, callers):
        votes = collections.Counter()
        for caller in callers[:40]:
            start = function_start(self.french, caller)
            for size in (0x60, 0x40, 0x30, 0x20):
                found = self.matches(start, max(size, caller - start + 4))
                if len(found) == 1:
                    if (target := bl_target(self.rom, found[0] + caller - start)) is not None:
                        votes[target] += 1
                    break
        return next(iter(votes)) if len(votes) == 1 else None

    def by_table(self, at):
        specials = kanto3d_transfer.SPECIALS
        for entry in words_equal(self.french, at | 1):
            for known, size in (SHOW_MON_PIC, BATTLE_EXP):
                base, mine = words_equal(self.french, known | 1), words_equal(self.rom, self.matches(known, size)[0] | 1)
                if abs(entry - base[0]) < 0x400:
                    return word(self.rom, mine[0] + entry - base[0]) & ~1
            if 0 <= entry - specials["BPRF"] < 0x800:
                return word(self.rom, specials[self.build.game_code] + entry - specials["BPRF"]) & ~1
        return None


def displaced(rom, at, code):
    """-> (the instructions a jump at `at` replaces, {offset: what it calls or loads})."""
    half = lambda a: struct.unpack_from("<H", rom, a - ROM)[0]
    end, need, far = at, at + (8 if at % 4 == 0 else 10), {}
    while end < need:
        x = half(end)
        if x >> 11 == 0x1E:
            far[end - at] = bl_target(rom, end) | 1
            end += 4
            continue
        if x >> 11 == 9:
            far[end - at] = word(rom, (end + 4 & ~3) + (x & 255) * 4)
        elif x >> 12 == 0xD or x >> 11 in (0x1C, 0x14) or x >> 8 in (0x47, 0xBD) or x >> 10 == 0x11 and (x >> 3 & 15) == 15:
            raise SystemExit(f"{code}: 0x{at:08X} cannot be hooked: 0x{end:08X} depends on where it is")
        end += 2
    for p in range(end, at + 0x400, 2):
        x = half(p)
        if x >> 8 == 0xB5 and p > end + 8:
            break
        to = None
        if x >> 12 == 0xD and (x >> 8 & 15) < 14:
            to = p + 4 + ((x & 255) - (256 if x & 128 else 0)) * 2
        elif x >> 11 == 0x1C:
            to = p + 4 + ((x & 2047) - (2048 if x & 1024 else 0)) * 2
        if to is not None and at < to < end:
            raise SystemExit(f"{code}: 0x{at:08X} cannot be hooked: 0x{p:08X} jumps into it")
    return rom[at - ROM:end - ROM], far


def loads(rom, wanted):
    """-> {value: the instructions `ldr rX, [pc]` that load it}, for the values `wanted`."""
    out = {value: [] for value in wanted}
    for at in range(ROM, ROM + CODE_END, 2):
        half = struct.unpack_from("<H", rom, at - ROM)[0]
        if half >> 11 == 9 and (value := word(rom, (at + 4 & ~3) + (half & 255) * 4)) in out:
            out[value].append(at)
    return out


def read_variables(code, french, french_loads):
    """Each place of the French code that loads a variable, found again here, says where it is: at least two, all agreeing."""
    finder, out, wrong = Finder(french, builds.BUILDS[code]), {}, []
    for name, value in VARIABLES.items():
        votes = collections.Counter()
        for at in french_loads[value]:
            start = function_start(french, at)
            if at - start > 0x300:
                continue
            size = max(0x20, at - start + 2)
            found = finder.matches(start, size)
            if len(found) == 1:
                here = found[0] + at - start
                votes[word(finder.rom, (here + 4 & ~3) + (struct.unpack_from("<H", finder.rom, here - ROM)[0] & 255) * 4)] += 1
                if votes.total() == 8:
                    break
        if len(votes) != 1 or votes.total() < 2:
            wrong.append(f"{code}: {name} is {({hex(k): v for k, v in votes.items()})}")
            continue
        out[name] = next(iter(votes))
    return out, wrong


def read_pictures(code, rom):
    """The tables of pictures, by what they hold: gMonFrontPicTable is the first whose sheets are 0x800 bytes and tagged 0, 1,
    2; the palettes are past it, its coordinates, the back pictures and theirs [src/data.c]. sItemIconTable is a run of
    packed 24x24 pictures and palettes, gBattleAnimPicTable 289 sheets tagged from 10000, their palettes behind it."""
    def packed(at, size):
        at -= ROM
        return 0 <= at < len(rom) - 4 and rom[at] == 0x10 and int.from_bytes(rom[at + 1:at + 4], "little") == size
    words = struct.unpack_from(f"<{0x800000 // 4}I", rom)
    front = next((i for i in range(len(words) - 5) if words[i + 1:i + 6:2] == (0x800, 0x10800, 0x20800)), 0) * 4 + ROM
    palettes, items = front + 0x2260, []
    icon = lambda i: words[i] >> 24 == 8 and packed(words[i], 0x120) and packed(words[i + 1], 0x20)
    for i in range(len(words) - 1):
        if icon(i) and not (i > 1 and icon(i - 2)) and all(icon(i + 2 * n) for n in range(376)):
            items.append(i * 4 + ROM)
    effect = next((i for i in range(len(words) - 41) if all(words[i + 2 * n + 1] >> 16 == 10000 + n for n in range(20))), 0)
    effect = effect * 4 + ROM
    if front == ROM or len(items) != 1 or not all(packed(word(rom, palettes + 8 * n), 0x20) for n in range(252)) \
            or effect == ROM or not all(word(rom, effect + 8 * (289 + n) + 4) == 10000 + n for n in range(20)):
        raise SystemExit(f"{code}: the tables of pictures were not found")
    return {"front_pics": front, "mon_palettes": palettes, "item_icons": items[0], "effect_pics": effect,
            "effect_palettes": effect + 8 * 289}


def read_addresses(build, french, french_calls):
    finder, out = Finder(french, build), {}
    for name, (at, size, *which) in FUNCTIONS.items():
        found = finder.by_code(at, size, *which) or finder.by_caller(at, french_calls[at]) or finder.by_table(at)
        if found is None:
            raise SystemExit(f"{build.game_code}: {name} was not found")
        out[name] = found
    return out


def render():
    french = roamers.cartridge(builds.BPRF).read_bytes()
    french_calls, french_loads = calls(french), loads(french, VARIABLES.values())
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(4) as pool:
        variables = dict(zip(builds.BUILDS, pool.map(read_variables, builds.BUILDS, [french] * 12, [french_loads] * 12)))
    if wrong := [line for _, lines in variables.values() for line in lines]:
        raise SystemExit("\n".join(wrong))
    hooked = ["# What each hook moves out of the way: (code, {offset: what it calls or loads})", "HOOKED = {"]
    lines = ['"""Where mods hook and call the game, by cartridge. Written by tools/frlg/mod_addresses.py."""', "", "ADDRESSES = {"]
    for build in builds.BUILDS.values():
        found = {**read_addresses(build, french, french_calls), **variables[build.game_code][0]}
        rom = roamers.cartridge(build).read_bytes()
        found |= {name: roamers.literals(rom, found[function], 0x140)[n] for name, (function, n) in LITERALS.items()}
        found |= {name: found[other] + far for name, (other, far) in PAST.items()}
        found |= read_pictures(build.game_code, rom)
        items = [f"{k}=0x{v:08X}" for k, v in found.items()]
        hooked.append(f'    "{build.game_code}": {{')
        for name in HOOKS:
            code, far = displaced(rom, found[name], build.game_code)
            far = ", ".join(f"{k}: 0x{v:08X}" for k, v in far.items())
            hooked.append(f'        "{name}": (bytes.fromhex("{code.hex()}"), {{{far}}}),')
        hooked.append("    },")
        lines.append(f'    "{build.game_code}": dict(')
        lines += ["        " + ", ".join(items[i:i + 4]) + ("," if i + 4 < len(items) else "),") for i in range(0, len(items), 4)]
    return "\n".join([*lines, "}", "", *hooked, "}", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render()
    if args.check:
        if OUT.read_text(encoding="utf-8") != text:
            raise SystemExit(f"{OUT.name} is not what the cartridges say: run this without --check")
        return
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT}: {len(FUNCTIONS)} functions and {len(VARIABLES)} variables on {len(builds.BUILDS)} cartridges")


if __name__ == "__main__":
    main()
