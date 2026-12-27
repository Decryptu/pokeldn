"""Stream the roaming Pokemon (asm/rom/roamers.c) into 0x08F80000 over Mystery Gift, install their resident
V-blank hook, and bind Mom's RAM script in a single session [docs/frlg_gift.md, Roaming Pokemon]."""

import struct
from types import MappingProxyType

from pokeldn.frlg.gift import kanto3d_transfer
from pokeldn.frlg.gift.mg_server import _encode_message
from pokeldn.frlg.rom import buffer_script as bs

BLOCK = kanto3d_transfer.BLOCK
FIRST_BLOCK = 0xF80                    # 0x08F80000: 0xFF on all 12 FRLG cartridges, past Kanto 3D's blocks
MAX_BLOCKS = 0x1000 - FIRST_BLOCK
BASE = 0x08000000 + FIRST_BLOCK * BLOCK
MAGIC = b"PKRM"
HOOK_OFFSET = 0x100                    # the resident hook again, for Mom to install after a soft reset
CODE_OFFSET = 0x200
CODE_ADDR = BASE + CODE_OFFSET         # roamers_mom, what Mom's script calls
HOOK = "roamers-hook"

READY_MSG = _encode_message("Wild POKéMON roam KANTO!\nTouch one to battle it.", None)
FAILED_MSG = _encode_message("The transfer went wrong.\nNothing was saved.", None)


def _build(**addresses):
    return MappingProxyType(addresses)


# tools/frlg/roamers.py --addresses, off the 12 cartridges. No THUMB bit.
ADDRESSES = MappingProxyType({
    "BPRF": _build(
        choose_land=0x08085FB8, choose_water=0x08086074, choose_level=0x08086164, repel_allows=0x08086978,
        generate=0x08086268, zero_enemies=0x08041130, start_wild=0x08082F5C, start_beast=0x08082FE4,
        beast_at=0x08145CB8, create_beast=0x08145CF8, is_ghost=0x08082F24, task_active=0x0807AECC,
        start_menu_task=0x08072A64, cry=0x08075668, sound=0x08075B44, effect=0x08086CB0,
        enemy_party=0x02024028, wild_headers=0x083C2258, effect_arguments=0x020386DC, mon_palette=0x080477F0),
    "BPGF": _build(
        choose_land=0x08085F8C, choose_water=0x08086048, choose_level=0x08086138, repel_allows=0x0808694C,
        generate=0x0808623C, zero_enemies=0x08041130, start_wild=0x08082F30, start_beast=0x08082FB8,
        beast_at=0x08145C90, create_beast=0x08145CD0, is_ghost=0x08082EF8, task_active=0x0807AECC,
        start_menu_task=0x08072A64, cry=0x08075668, sound=0x08075B44, effect=0x08086C84,
        enemy_party=0x02024028, wild_headers=0x083C2094, effect_arguments=0x020386DC, mon_palette=0x080477F0),
    "BPRE": _build(
        choose_land=0x08085EB0, choose_water=0x08085F6C, choose_level=0x0808605C, repel_allows=0x08086870,
        generate=0x08086160, zero_enemies=0x080411DC, start_wild=0x08082E54, start_beast=0x08082EDC,
        beast_at=0x081459B4, create_beast=0x081459F4, is_ghost=0x08082E1C, task_active=0x0807ADC4,
        start_menu_task=0x0807295C, cry=0x08075560, sound=0x08075A3C, effect=0x08086BA8,
        enemy_party=0x02024028, wild_headers=0x083C77B4, effect_arguments=0x020386DC, mon_palette=0x0804789C),
    "BPGE": _build(
        choose_land=0x08085E84, choose_water=0x08085F40, choose_level=0x08086030, repel_allows=0x08086844,
        generate=0x08086134, zero_enemies=0x080411DC, start_wild=0x08082E28, start_beast=0x08082EB0,
        beast_at=0x0814598C, create_beast=0x081459CC, is_ghost=0x08082DF0, task_active=0x0807ADC4,
        start_menu_task=0x0807295C, cry=0x08075560, sound=0x08075A3C, effect=0x08086B7C,
        enemy_party=0x02024028, wild_headers=0x083C75F0, effect_arguments=0x020386DC, mon_palette=0x0804789C),
    "BPRS": _build(
        choose_land=0x08085FCC, choose_water=0x08086088, choose_level=0x08086178, repel_allows=0x0808698C,
        generate=0x0808627C, zero_enemies=0x08041144, start_wild=0x08082F70, start_beast=0x08082FF8,
        beast_at=0x08145D28, create_beast=0x08145D68, is_ghost=0x08082F38, task_active=0x0807AEE0,
        start_menu_task=0x08072A78, cry=0x0807567C, sound=0x08075B58, effect=0x08086CC4,
        enemy_party=0x02024028, wild_headers=0x083C35D0, effect_arguments=0x020386DC, mon_palette=0x08047804),
    "BPGS": _build(
        choose_land=0x08085FA0, choose_water=0x0808605C, choose_level=0x0808614C, repel_allows=0x08086960,
        generate=0x08086250, zero_enemies=0x08041144, start_wild=0x08082F44, start_beast=0x08082FCC,
        beast_at=0x08145D00, create_beast=0x08145D40, is_ghost=0x08082F0C, task_active=0x0807AEE0,
        start_menu_task=0x08072A78, cry=0x0807567C, sound=0x08075B58, effect=0x08086C98,
        enemy_party=0x02024028, wild_headers=0x083C340C, effect_arguments=0x020386DC, mon_palette=0x08047804),
    "BPRD": _build(
        choose_land=0x08085EF8, choose_water=0x08085FB4, choose_level=0x080860A4, repel_allows=0x080868B8,
        generate=0x080861A8, zero_enemies=0x08041158, start_wild=0x08082E9C, start_beast=0x08082F24,
        beast_at=0x08145BFC, create_beast=0x08145C3C, is_ghost=0x08082E64, task_active=0x0807AE0C,
        start_menu_task=0x080729A4, cry=0x080755A8, sound=0x08075A84, effect=0x08086BF0,
        enemy_party=0x02024028, wild_headers=0x083C7D2C, effect_arguments=0x020386DC, mon_palette=0x08047818),
    "BPGD": _build(
        choose_land=0x08085ECC, choose_water=0x08085F88, choose_level=0x08086078, repel_allows=0x0808688C,
        generate=0x0808617C, zero_enemies=0x08041158, start_wild=0x08082E70, start_beast=0x08082EF8,
        beast_at=0x08145BD4, create_beast=0x08145C14, is_ghost=0x08082E38, task_active=0x0807AE0C,
        start_menu_task=0x080729A4, cry=0x080755A8, sound=0x08075A84, effect=0x08086BC4,
        enemy_party=0x02024028, wild_headers=0x083C7B68, effect_arguments=0x020386DC, mon_palette=0x08047818),
    "BPRI": _build(
        choose_land=0x08085EE4, choose_water=0x08085FA0, choose_level=0x08086090, repel_allows=0x080868A4,
        generate=0x08086194, zero_enemies=0x08041144, start_wild=0x08082E88, start_beast=0x08082F10,
        beast_at=0x08145C3C, create_beast=0x08145C7C, is_ghost=0x08082E50, task_active=0x0807ADF8,
        start_menu_task=0x08072990, cry=0x08075594, sound=0x08075A70, effect=0x08086BDC,
        enemy_party=0x02024028, wild_headers=0x083C0EE8, effect_arguments=0x020386DC, mon_palette=0x08047804),
    "BPGI": _build(
        choose_land=0x08085EB8, choose_water=0x08085F74, choose_level=0x08086064, repel_allows=0x08086878,
        generate=0x08086168, zero_enemies=0x08041144, start_wild=0x08082E5C, start_beast=0x08082EE4,
        beast_at=0x08145C14, create_beast=0x08145C54, is_ghost=0x08082E24, task_active=0x0807ADF8,
        start_menu_task=0x08072990, cry=0x08075594, sound=0x08075A70, effect=0x08086BB0,
        enemy_party=0x02024028, wild_headers=0x083C0D24, effect_arguments=0x020386DC, mon_palette=0x08047804),
    "BPRJ": _build(
        choose_land=0x08085B5C, choose_water=0x08085C18, choose_level=0x08085D08, repel_allows=0x0808651C,
        generate=0x08085E0C, zero_enemies=0x08040934, start_wild=0x0808263C, start_beast=0x080826C4,
        beast_at=0x081461DC, create_beast=0x0814621C, is_ghost=0x08082604, task_active=0x0807A604,
        start_menu_task=0x080721AC, cry=0x08074DAC, sound=0x08075288, effect=0x08086854,
        enemy_party=0x02023F88, wild_headers=0x0838A3E4, effect_arguments=0x02038628, mon_palette=0x08046F40),
    "BPGJ": _build(
        choose_land=0x08085B30, choose_water=0x08085BEC, choose_level=0x08085CDC, repel_allows=0x080864F0,
        generate=0x08085DE0, zero_enemies=0x08040934, start_wild=0x08082610, start_beast=0x08082698,
        beast_at=0x081461B4, create_beast=0x081461F4, is_ghost=0x080825D8, task_active=0x0807A604,
        start_menu_task=0x080721AC, cry=0x08074DAC, sound=0x08075288, effect=0x08086828,
        enemy_party=0x02023F88, wild_headers=0x0838A254, effect_arguments=0x02038628, mon_palette=0x08046F40),
})


def header(build, vblank_entry, shiny_chain=0):
    """struct Header of asm/rom/roamers.c, for `build`."""
    from pokeldn.frlg.mods import resident
    from pokeldn.frlg.mods.addresses import ADDRESSES as MODS
    ew, at = build.ewram, ADDRESSES[build.game_code]
    code = lambda name: at[name] | 1
    words = [
        vblank_entry,
        build.callable_function("VarGet"),
        build.gmain,
        build.vmap,
        ew.get("map_header", 0x02036DF8),
        ew.get("objects", 0x02036E34),
        ew.get("avatar", 0x02037074),
        ew.get("sprites", 0x0202063C),
        build.sb1ptr,
        build.sb2ptr,
        build.script_context + 0xEC,            # sLockFieldControls [script.c:34]
        build.script_context - 8,               # sGlobalScriptContextStatus
        ew.get("flag", 0x020386D8),             # sWildEncountersDisabled
        ew.get("pal_unfaded", 0x020375D4) - 0x1E0,      # the build's is OBJ palette 15
        ew.get("pal_faded", 0x020379D4) - 0x1E0,
        ew.get("palette_fade", 0x02037AB4),
        ew.get("party", 0x02024280),
        at["enemy_party"],
        at["effect_arguments"],
        build.intr_vblank,
        build.cb2_overworld | 1,
        at["wild_headers"],
        build.mon_icon_pal_indices,
        build.mon_icon_palettes,
        code("start_menu_task"),
        build.random | 1,
        build.get_header_id | 1,
        code("choose_land"),
        code("choose_water"),
        code("choose_level"),
        code("repel_allows"),
        code("generate"),
        code("zero_enemies"),
        build.create_mon | 1,
        build.get_mon_data | 1,
        code("start_wild"),
        code("start_beast"),
        code("beast_at"),
        code("create_beast"),
        code("is_ghost"),
        build.get_mon_icon | 1,
        build.spawn_object | 1,
        build.remove_object | 1,
        build.set_held_movement | 1,
        build.clear_held_movement | 1,
        code("task_active"),
        code("cry"),
        code("sound"),
        code("effect"),
        code("mon_palette"),
        build.setup_script | 1,
        resident.HOOK_ENTRY,
        resident.HOOK_ORIGINAL,
        build.cb1_overworld | 1,
        MODS[build.game_code]["battle_outcome"],
        MODS[build.game_code]["script_var_4"],
        shiny_chain,
    ]
    return (MAGIC + struct.pack(f"<{len(words)}I", *words)).ljust(HOOK_OFFSET, b"\0")


def pack(code, vblank_entry):
    """The payload as bundled: `code` behind a header that only has its entry point."""
    return (MAGIC + struct.pack("<I", vblank_entry)).ljust(CODE_OFFSET, b"\0") + bytes(code)


def bundled_payload():
    from importlib import resources
    source = resources.files("pokeldn.frlg").joinpath("data/roamers.pkrm")
    if not source.is_file():
        raise FileNotFoundError("bundled payload pokeldn/frlg/data/roamers.pkrm is missing")
    return source.read_bytes()


def patch_for_build(payload, build, shiny_chain=0):
    """`payload` with the header and the hook of `build`."""
    raw = bytes(payload)
    if len(raw) <= CODE_OFFSET or raw[:4] != MAGIC:
        raise ValueError("not a roaming Pokemon payload (missing PKRM magic)")
    blob, entry, original = bs.resident_blob(HOOK, build=build)
    hook = struct.pack("<3I", len(blob), entry, original) + blob
    if len(hook) > CODE_OFFSET - HOOK_OFFSET:
        raise ValueError(f"the hook is {len(blob)} bytes, past its place in the payload")
    return header(build, struct.unpack_from("<I", raw, 4)[0], shiny_chain) + hook.ljust(CODE_OFFSET - HOOK_OFFSET, b"\0") + raw[CODE_OFFSET:]


def payload_blocks(payload):
    raw = bytes(payload)
    if len(raw) <= CODE_OFFSET or raw[:4] != MAGIC:
        raise ValueError("not a roaming Pokemon payload (missing PKRM magic)")
    raw = raw.ljust(-(-len(raw) // BLOCK) * BLOCK, b"\xff")
    if len(raw) > MAX_BLOCKS * BLOCK:
        raise ValueError(f"payload is {len(raw) // BLOCK} blocks; at most {MAX_BLOCKS} fit at 0x{BASE:08X}")
    return [raw[at:at + BLOCK] for at in range(0, len(raw), BLOCK)]


class RoamersTransferServer(kanto3d_transfer.Kanto3DTransferServer):
    """Kanto 3D's session with another payload, hook and script."""

    NAME = "Roaming Pokemon"
    FIRST_BLOCK = FIRST_BLOCK
    HOOK = HOOK
    OPTION_HOOK = None
    READY_MSG, FAILED_MSG = READY_MSG, FAILED_MSG
    payload_blocks = staticmethod(payload_blocks)
    patch_for_build = staticmethod(patch_for_build)

    @staticmethod
    def mom_script():
        from pokeldn.frlg.gift import wonder_card_events
        return wonder_card_events.build_roamers_script()
