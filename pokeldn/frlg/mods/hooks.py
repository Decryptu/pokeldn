"""The page of ROM that lets mods change the game's own functions [docs/frlg_mods.md, How a hook works].

Each function of HOOKS gets a jump to its entry here, which calls the mods' handlers (asm/field/mod-hooks.s) and holds
the instructions the jump replaced, rewritten to run where they are."""

import struct

from pokeldn.frlg.mods.addresses import ADDRESSES, HOOKED
from pokeldn.frlg.rom import native_script
from pokeldn.frlg.rom.field_stubs import STUBS

BLOCK = 0x1000
BUFFER = 0x0201E000                     # the end of gDecompressionBuffer, on all 12
PAGE_BLOCK = 0x7F8                      # past the slots; 0xFF on all 12 cartridges
PAGE = 0x08000000 + PAGE_BLOCK * BLOCK
NAMES = tuple(HOOKED["BPRF"])           # a hook's number is its place here
PATCH = "<2I12s12s"
ENTRIES, ENTRY = 0x300, 0x40            # never move: a console keeps its jumps when it gets a newer page
RFU_OFFSET = 0x1800                     # struct Rfu inside block 0x7F9; keeps 0x300..0x1800 free for hook entries
RFU_FUNCTIONS = (
    "rfu_init_api", "rfu_lman_init", "rfu_lman_end", "rfu_lman_init_rfu", "rfu_lman_establish", "rfu_lman_connect",
    "rfu_lman_stop", "rfu_lman_sync", "rfu_lman_tick", "rfu_set_recv", "rfu_uni_send", "rfu_uni_ready", "rfu_uni_clear",
    "rfu_req_send", "rfu_req_recv", "rfu_wait_req", "rfu_set_username", "rfu_svc_51",
)
RFU_VARIABLES = ("rfu_req_config", "rfu_link_status", "rfu_slot_uni")


def _symbol(name):
    return PAGE + STUBS["mod-hooks"][2][name]


def _bl(at, to):
    offset = to - at - 4
    return struct.pack("<2H", 0xF000 | offset >> 12 & 0x7FF, 0xF800 | offset >> 1 & 0x7FF)


def jump(at, to):
    """What a hooked function starts with: r3 holds none of its arguments."""
    if at % 4 == 0:
        return struct.pack("<2HI", 0x4B00, 0x4718, to | 1)          # ldr r3, [pc]; bx r3
    return struct.pack("<3HI", 0x4B01, 0x4718, 0x46C0, to | 1)


def moved(code, far, at, back):
    """`code`, taken out of a function, to run at `at` (a word) and go on at `back` with every register as it was."""
    out, literals, offset = bytearray(), [], 0

    def load(register, value):
        literals.append((len(out), register, value))
        out.extend(b"\0\0")

    while offset < len(code):
        half = struct.unpack_from("<H", code, offset)[0]
        if half >> 11 == 0x1E:
            load(3, far[offset])
            out += _bl(at + len(out), _symbol("bx_r3"))
            offset += 4
            continue
        if half >> 11 == 9:
            load(half >> 8 & 7, far[offset])
        else:
            out += code[offset:offset + 2]
        offset += 2
    out += struct.pack("<H", 0xB403)                                # push {r0, r1}
    load(0, back | 1)
    out += struct.pack("<2H", 0x9001, 0xBD01)                       # str r0, [sp, #4]; pop {r0, pc}
    out += b"\xc0\x46" * (len(out) % 4 // 2)
    for where, register, value in literals:
        struct.pack_into("<H", out, where, 0x4800 | register << 8 | (len(out) - (where + 4 & ~3)) // 4)
        out += struct.pack("<I", value)
    return bytes(out)


def page(build):
    """-> the page for `build`, whole blocks."""
    from pokeldn.frlg.mods import resident
    addresses, hooked = ADDRESSES[build.game_code], HOOKED[build.game_code]
    entries, patches = bytearray(), bytearray()
    for number, name in enumerate(NAMES):
        code, far = hooked[name]
        here, function = PAGE + ENTRIES + number * ENTRY, addresses[name]
        entry = struct.pack("<4HI", 0xB50F, 0x2000 | number, 0x4900, 0x4708, _symbol("dispatch") | 1)
        entry += moved(code, far, here + 12, function + len(code))
        if len(entry) > ENTRY:
            raise ValueError(f"the hook of {name} is past its place")
        entries += entry.ljust(ENTRY, b"\0")
        patches += struct.pack(PATCH, function, len(code), code, jump(function, here))
    stub = native_script.stub(
        "mod-hooks", first=resident.slot_base(0), stride=resident.SLOT_BLOCKS * BLOCK, entries=PAGE + ENTRIES + 12 | 1,
        patches=PAGE + ENTRIES + len(entries), buffer=BUFFER,
        install=resident.HOOK_OFFSET + STUBS["mod-hook"][2]["install"] | 1)
    if len(stub) > ENTRIES:
        raise ValueError("the hooks' code is past its place")
    out = stub.ljust(ENTRIES, b"\0") + entries + patches + bytes(4)
    if len(out) > RFU_OFFSET:
        raise ValueError("the hooks' table is past RFU_OFFSET")
    rfu = struct.pack(
        f"<{len(RFU_FUNCTIONS) + len(RFU_VARIABLES)}I",
        *(addresses[name] | 1 for name in RFU_FUNCTIONS),
        *(addresses[name] for name in RFU_VARIABLES),
    )
    out = out.ljust(RFU_OFFSET, b"\xff") + rfu
    return out.ljust(-(-len(out) // BLOCK) * BLOCK, b"\xff")


def apply_address():
    return _symbol("apply")


def rom_write_address():
    return _symbol("rom_write") | 1


def rfu_address():
    return PAGE + RFU_OFFSET
