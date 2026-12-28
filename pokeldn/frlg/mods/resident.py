"""Small mods: C code that runs beside the game, one call a frame [docs/frlg_mods.md, How a small mod runs].

Eight slots of 112 KiB in ROM no cartridge uses, each with 128 bytes of memory. A mod is linked for no address in
particular and moved to the slot it gets; asm/field/mod-hook.s, in every slot, calls them all."""

import struct
import zlib
from dataclasses import dataclass

from pokeldn.frlg.gift import kanto3d_transfer, minecraft_transfer, roamers_transfer
from pokeldn.frlg.mods import hooks
from pokeldn.frlg.mods.addresses import ADDRESSES
from pokeldn.frlg.mods.manifest import ModError
from pokeldn.frlg.rom import native_script
from pokeldn.frlg.rom.field_stubs import STUBS

BLOCK = 0x1000
FIRST_BLOCK = 0x718                     # 0xFF from here to 0x7FF on all 12 cartridges; Linux starts at 0x800
SLOT_BLOCKS, SLOTS = 28, 8
STATE, STATE_BYTES = 0x0203F780, 0x80   # newlib's unused state [docs/frlg_rom.md, Where a payload can live]
MAGIC = b"PKMD"
GAME_OFFSET, OPTIONS_OFFSET, OFF_OFFSET, HOOK_OFFSET, CODE_OFFSET = 0x20, 0x240, 0x27C, 0x280, 0x400
HOOK_DEST = 0x03002980                  # IWRAM past the game's IntrMain, before the other hooks' place
HOOK_ROOM = 0x03002B00 - HOOK_DEST
HOOK_ENTRY = HOOK_DEST + STUBS["mod-hook"][2]["hook"] | 1
HOOK_ORIGINAL = HOOK_DEST + STUBS["mod-hook"][2]["p_original"]
FILE_MAGIC = b"PKMOD\x02\0\0"
FILE_HEADER = "<8s5I"                   # magic, code bytes, mod_frame, mod_talk, the list of hooks (0: none), relocations


# The rest of struct Game, after rom_write: functions of addresses.py
GAME_FUNCTIONS = (
    "set_mon_data", "mon_level", "zero_mon", "calculate_stats", "is_shiny", "count_party", "compact_party", "storage_full",
    "boxed_mon", "set_box_mon", "box_name", "open_storage", "dex_number", "dex_flag", "national_dex", "can_learn_machine",
    "map_name", "string_copy", "string_append", "number_text", "item_name", "species_text", "item_pocket", "item_price",
    "field_message", "bag_message", "battle_text", "fast_fade", "save_game", "is_ghost",
)


GAME_VARIABLES = (
    "battle_struct", "battle_scripting", "battle_script", "battler_fainted", "sent_out", "battle_damage", "battler",
    "battler_party", "battle_mons", "battle_kind", "battle_weather", "action_cursor", "move_cursor", "battle_shown_text",
    "battle_buffer", "leveled_up", "battle_message", "script_result", "script_var_4", "item_used", "party_menu",
    "party_menu_inside", "storage", "text_1", "text_2",
    "species_info", "learnsets", "evolutions", "battle_moves", "exp_tables", "type_chart", "trades", "trainers",
    "species_names", "battle_busy", "shared_exp", "battle_controllers", "battle_outcome", "bag_again",
)

GAME_PICTURES = ("front_pics", "mon_palettes", "item_icons", "effect_pics", "effect_palettes")


def slot_block(slot):
    return FIRST_BLOCK + slot * SLOT_BLOCKS


def slot_base(slot):
    return 0x08000000 + slot_block(slot) * BLOCK


def mod_word(mod_id):
    """What a slot's header and a mod's memory say the mod is: never 0 or 0xFFFFFFFF."""
    return zlib.crc32(mod_id.encode()) & 0x7FFFFFFF | 1


def game_table(build):
    """struct Game of the kit's pokeldn.h, for `build`: (name, word) in order."""
    ew, more = build.ewram, roamers_transfer.ADDRESSES[build.game_code]
    call = lambda name: build.callable_function(name) | 1
    return (
        ("gmain", build.gmain), ("map_grid", build.vmap), ("map", ew.get("map_header", 0x02036DF8)),
        ("objects", ew.get("objects", 0x02036E34)), ("avatar", ew.get("avatar", 0x02037074)),
        ("sprites", ew.get("sprites", 0x0202063C)), ("save1", build.sb1ptr), ("save2", build.sb2ptr),
        ("controls_locked", build.script_context + 0xEC),
        ("palette", ew.get("pal_unfaded", 0x020375D4) - 0x3E0),         # the build's is OBJ palette 15
        ("palette_shown", ew.get("pal_faded", 0x020379D4) - 0x3E0), ("palette_fade", ew.get("palette_fade", 0x02037AB4)),
        ("party", ew.get("party", 0x02024280)), ("party_count", ew.get("party_count", 0x02024025)),
        ("enemy_party", more["enemy_party"]), ("rng", build.rng),
        ("cb1_overworld", build.cb1_overworld | 1), ("cb2_overworld", build.cb2_overworld | 1),
        ("cb1_battle", build.battle_cb1 | 1), ("cb2_battle", build.battle_cb2 | 1),
        ("specials", kanto3d_transfer.SPECIALS[build.game_code]),
        ("var_get", call("VarGet")), ("var_set", call("VarSet")), ("flag_get", call("FlagGet")),
        ("flag_set", call("FlagSet")), ("flag_clear", call("FlagClear")), ("random", call("Random")),
        ("sound", more["sound"] | 1), ("cry", more["cry"] | 1), ("run_script", build.setup_script | 1),
        ("create_mon", build.create_mon | 1), ("get_mon_data", build.get_mon_data | 1),
        ("add_item", call("AddBagItem")), ("remove_item", call("RemoveBagItem")), ("has_item", call("CheckBagHasItem")),
        ("has_space", call("CheckBagHasSpace")), ("get_money", call("GetMoney")), ("add_money", call("AddMoney")),
        ("remove_money", call("RemoveMoney")), ("map_header_of", minecraft_transfer.ADDRESSES[build.game_code][2] | 1),
        ("remove_object", build.remove_object | 1), ("hold_movement", build.set_held_movement | 1),
        ("clear_movement", build.clear_held_movement | 1),
        ("cartridge", int.from_bytes(build.game_code.encode(), "little")),
        ("rom_write", hooks.rom_write_address()), *((name, ADDRESSES[build.game_code][name] | 1) for name in GAME_FUNCTIONS),
        *((name, ADDRESSES[build.game_code][name]) for name in GAME_VARIABLES), ("wild_headers", more["wild_headers"]),
        ("mon_icon", build.get_mon_icon | 1), ("icon_palettes", build.mon_icon_palettes),
        ("icon_palette_of", build.mon_icon_pal_indices),
        *((name, ADDRESSES[build.game_code][name]) for name in GAME_PICTURES),
        ("rfu", hooks.rfu_address()),
    )


def hook(build):
    """asm/field/mod-hook.s for `build`."""
    blob = native_script.stub(
        "mod-hook", table=build.intr_vblank, entry=HOOK_ENTRY, dest=HOOK_DEST,
        length=len(STUBS["mod-hook"][0]), original=build.vblank_intr | 1, gmain=build.gmain,
        var_get=build.callable_function("VarGet") | 1, first=slot_base(0), stride=SLOT_BLOCKS * BLOCK,
        rom_write=hooks.rom_write_address())
    if len(blob) > min(HOOK_ROOM, CODE_OFFSET - HOOK_OFFSET):
        raise ValueError(f"the mods' hook is {len(blob)} bytes, past its place")
    return blob


def talk_address(slot):
    """What a script calls, in Thumb, with YES or NO in VAR_RESULT."""
    return slot_base(slot) + HOOK_OFFSET + STUBS["mod-hook"][2]["talk"]


def install_address(slot):
    return slot_base(slot) + HOOK_OFFSET + STUBS["mod-hook"][2]["install"]


@dataclass(frozen=True)
class Program:
    """A mod's machine code: `code` as linked at 0, the offsets of its two functions, those of the words that hold an
    address in it, and that of its list of hooks: {number, handler} until 0xFFFFFFFF."""
    code: bytes
    frame: int
    talk: int = 0
    relocations: tuple = ()
    hooks: int = 0

    def __post_init__(self):
        size = len(self.code)
        if not size or size % 4 or size > SLOTS * SLOT_BLOCKS * BLOCK - CODE_OFFSET:
            raise ModError("The mod's code is empty or too large.")
        if not self.frame & 1 or self.frame > size or self.talk and (not self.talk & 1 or self.talk > size):
            raise ModError("The mod's functions are not in its code.")
        if self.hooks and not self._hooks_end():
            raise ModError("The mod's hooks are damaged.")
        if len(set(self.relocations)) != len(self.relocations):
            raise ModError("The mod's code is damaged.")
        for at in self.relocations:
            if at % 4 or not 0 <= at <= size - 4 or not self._own(at):
                raise ModError("The mod's code is damaged: an address points outside it.")

    def _hooks_end(self):
        """The hooks are known ones, each with a handler that moves with the code, and their list ends."""
        for at in range(self.hooks, len(self.code) - 3, 8):
            number = int.from_bytes(self.code[at:at + 4], "little")
            if number == 0xFFFFFFFF:
                return self.hooks % 4 == 0
            if number >= len(hooks.NAMES) or at + 4 not in self.relocations or not self.code[at + 4] & 1:
                return False
        return False

    def _own(self, at):
        """An address of the mod: its header, or its code up to the end."""
        return int.from_bytes(self.code[at:at + 4], "little") <= CODE_OFFSET + len(self.code)

    @property
    def blocks(self):
        return -(-(CODE_OFFSET + len(self.code)) // BLOCK)

    @property
    def slots(self):
        return -(-self.blocks // SLOT_BLOCKS)

    def dumps(self):
        return (struct.pack(FILE_HEADER, FILE_MAGIC, len(self.code), self.frame, self.talk, self.hooks, len(self.relocations))
                + struct.pack(f"<{len(self.relocations)}I", *self.relocations) + self.code)

    @classmethod
    def loads(cls, data):
        head = struct.calcsize(FILE_HEADER)
        if len(data) < head or data[:8] != FILE_MAGIC:
            raise ModError("The program was not made by the mod kit.")
        _, size, frame, talk, hooked, count = struct.unpack_from(FILE_HEADER, data)
        if count > 1 << 18 or len(data) != head + 4 * count + size:
            raise ModError("The mod's program is cut short or damaged.")
        return cls(bytes(data[head + 4 * count:]), frame, talk, struct.unpack_from(f"<{count}I", data, head), hooked)

    def image(self, slot, mod_id, build, options=()):
        """-> what goes to `slot`: header, the game's addresses, `options`, the hook, the code moved there."""
        if slot + self.slots > SLOTS:
            raise ModError("The mod does not fit there.")
        base, code = slot_base(slot), bytearray(self.code)
        for at in self.relocations:
            struct.pack_into("<I", code, at, struct.unpack_from("<I", code, at)[0] + base)
        at = base + CODE_OFFSET
        words = [word for _, word in game_table(build)]
        head = MAGIC + struct.pack("<7I", at + self.frame, at + self.talk if self.talk else 0, STATE + slot * STATE_BYTES,
                                   mod_word(mod_id), self.slots * STATE_BYTES, self.blocks, at + self.hooks if self.hooks else 0)
        head = head.ljust(GAME_OFFSET, b"\0") + struct.pack(f"<{len(words)}I", *words)
        if len(head) > OPTIONS_OFFSET:
            raise ValueError("struct Game is past its place")
        head = head.ljust(OPTIONS_OFFSET, b"\0") + struct.pack(f"<{len(options)}H", *options)
        if len(head) > OFF_OFFSET:
            raise ValueError("the options are past their place")
        return head.ljust(HOOK_OFFSET, b"\0") + hook(build).ljust(CODE_OFFSET - HOOK_OFFSET, b"\0") + bytes(code)


@dataclass(frozen=True)
class Held:
    """What a slot of a console holds."""
    word: int
    blocks: int

    @property
    def slots(self):
        return -(-self.blocks // SLOT_BLOCKS)


def read_slot(header):
    """-> the mod whose first bytes `header` holds, or None."""
    if len(header) < 0x1C or header[:4] != MAGIC:
        return None
    word, _, blocks = struct.unpack_from("<3I", header, 0x10)
    return Held(word, blocks) if 0 < blocks <= SLOTS * SLOT_BLOCKS else None


def choose_slot(headers, mod_id, slots=1):
    """Given each slot's first bytes: -> (the slot for the mod, the slots of an older copy to clear), or ModError when
    there is no room. A mod already there keeps its slot."""
    word, taken, old = mod_word(mod_id), set(), []
    for slot, header in enumerate(headers):
        held = read_slot(header)
        if held is None:
            continue
        if held.word == word:
            old.append(slot)
        else:
            taken.update(range(slot, min(SLOTS, slot + held.slots)))
    for slot in [*old, *range(SLOTS)]:
        if slot + slots <= SLOTS and not taken.intersection(range(slot, slot + slots)):
            return slot, [s for s in old if s != slot]
    raise ModError("There is no room left for another mod. Close the game and open it again to take them all out.")
