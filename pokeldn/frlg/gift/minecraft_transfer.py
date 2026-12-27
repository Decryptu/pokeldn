"""Stream Minecraft (asm/rom/minecraft.c) into 0x08F90000 over Mystery Gift, install its resident V-blank hook, and
bind Mom's RAM script in a single session [docs/frlg_gift.md, Minecraft]."""

import struct
from types import MappingProxyType

from pokeldn.frlg.gift import kanto3d_transfer, roamers_transfer
from pokeldn.frlg.gift.mg_server import _encode_message
from pokeldn.frlg.rom import buffer_script as bs

BLOCK = kanto3d_transfer.BLOCK
FIRST_BLOCK = 0xF90                    # 0x08F90000: 0xFF on all 12 FRLG cartridges, past the roaming Pokemon's blocks
FIRST_PAGE = 0xFA0                     # 0x08FA0000: a page a map, written by the console as one builds
MAX_BLOCKS = FIRST_PAGE - FIRST_BLOCK
BASE = 0x08000000 + FIRST_BLOCK * BLOCK
MAGIC = b"PKMC"
HOOK_OFFSET = 0x100                    # the resident hook again: the V-blank's vector is moved to it
CODE_OFFSET = 0x200
CODE_ADDR = BASE + CODE_OFFSET         # mc_mom, what Mom's script calls
HOOK = "minecraft-hook"

READY_MSG = _encode_message("Time to mine and build!\nPress R on the map.", None)
FAILED_MSG = _encode_message("The transfer went wrong.\nNothing was saved.", None)

# tools/frlg/minecraft.py --addresses, off the 12 cartridges: sFieldCameraOffset, gBGTilemapBuffers1 (2 and 3 follow
# it) and Overworld_GetMapHeaderByGroupAndId. No THUMB bit.
ADDRESSES = MappingProxyType({
    "BPRF": (0x03000F90, 0x03004234, 0x08058B4C),
    "BPGF": (0x03000F90, 0x03004234, 0x08058B4C),
    "BPRE": (0x03000F90, 0x030042E4, 0x080589F0),
    "BPGE": (0x03000F90, 0x030042E4, 0x080589F0),
    "BPRS": (0x03000F90, 0x03004234, 0x08058B60),
    "BPGS": (0x03000F90, 0x03004234, 0x08058B60),
    "BPRD": (0x03000F90, 0x03004234, 0x08058A8C),
    "BPGD": (0x03000F90, 0x03004234, 0x08058A8C),
    "BPRI": (0x03000F90, 0x03004234, 0x08058A78),
    "BPGI": (0x03000F90, 0x03004234, 0x08058A78),
    "BPRJ": (0x03000F90, 0x03004244, 0x08058308),
    "BPGJ": (0x03000F90, 0x03004244, 0x08058308),
})


def header(build, vblank_entry, no_wild=0):
    """struct Header of asm/rom/minecraft.c, for `build`."""
    ew, (camera, tilemaps, map_header) = build.ewram, ADDRESSES[build.game_code]
    words = [
        vblank_entry,
        build.callable_function("VarGet"),
        build.gmain,
        build.vmap,
        ew.get("map_header", 0x02036DF8),
        ew.get("objects", 0x02036E34),
        ew.get("avatar", 0x02037074),
        build.sb1ptr,
        build.sb2ptr,
        build.script_context + 0xEC,            # sLockFieldControls [script.c:34]
        ew.get("pal_unfaded", 0x020375D4) - 0x3E0,      # the build's is OBJ palette 15
        ew.get("pal_faded", 0x020379D4) - 0x3E0,
        ew.get("palette_fade", 0x02037AB4),
        build.intr_vblank,
        camera,
        tilemaps, tilemaps + 4, tilemaps + 8,
        build.cb1_overworld | 1,
        build.cb2_overworld | 1,
        map_header | 1,
        roamers_transfer.ADDRESSES[build.game_code]["sound"] | 1,
        ew.get("flag", 0x020386D8),             # sWildEncountersDisabled
        no_wild,
    ]
    return (MAGIC + struct.pack(f"<{len(words)}I", *words)).ljust(HOOK_OFFSET, b"\0")


def pack(code, vblank_entry):
    """The payload as bundled: `code` behind a header that only has its entry point."""
    return (MAGIC + struct.pack("<I", vblank_entry)).ljust(CODE_OFFSET, b"\0") + bytes(code)


def bundled_payload():
    from importlib import resources
    source = resources.files("pokeldn.frlg").joinpath("data/minecraft.pkmc")
    if not source.is_file():
        raise FileNotFoundError("bundled payload pokeldn/frlg/data/minecraft.pkmc is missing")
    return source.read_bytes()


def _checked(payload):
    raw = bytes(payload)
    if len(raw) <= CODE_OFFSET or raw[:4] != MAGIC:
        raise ValueError("not a Minecraft payload (missing PKMC magic)")
    return raw


def patch_for_build(payload, build, no_wild=0):
    """`payload` with the header and the hook of `build`."""
    raw = _checked(payload)
    blob, entry, original = bs.resident_blob(HOOK, build=build)
    hook = struct.pack("<3I", len(blob), entry, original) + blob
    if len(hook) > CODE_OFFSET - HOOK_OFFSET:
        raise ValueError(f"the hook is {len(blob)} bytes, past its place in the payload")
    return header(build, struct.unpack_from("<I", raw, 4)[0], no_wild) + hook.ljust(CODE_OFFSET - HOOK_OFFSET, b"\0") + raw[CODE_OFFSET:]


def payload_blocks(payload):
    raw = _checked(payload)
    raw = raw.ljust(-(-len(raw) // BLOCK) * BLOCK, b"\xff")
    if len(raw) > MAX_BLOCKS * BLOCK:
        raise ValueError(f"payload is {len(raw) // BLOCK} blocks; at most {MAX_BLOCKS} fit at 0x{BASE:08X}")
    return [raw[at:at + BLOCK] for at in range(0, len(raw), BLOCK)]


class MinecraftTransferServer(kanto3d_transfer.Kanto3DTransferServer):
    """Kanto 3D's session with another payload, hook and script."""

    NAME = "Minecraft"
    FIRST_BLOCK = FIRST_BLOCK
    HOOK = HOOK
    OPTION_HOOK = None
    BESIDE_MODS = False                 # its world is in their memory
    READY_MSG, FAILED_MSG = READY_MSG, FAILED_MSG
    payload_blocks = staticmethod(payload_blocks)
    patch_for_build = staticmethod(patch_for_build)

    @staticmethod
    def mom_script():
        from pokeldn.frlg.gift import wonder_card_events
        return wonder_card_events.build_minecraft_script()
