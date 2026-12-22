"""Stream Linux into ROM the game does not use, over Mystery Gift, and bind a place to it, as
doom_transfer.py does. The game runs on; the player's answer there starts it where it is, and it makes the rest of the
ROM copy its memory [docs/frlg_gift.md, Linux; asm/rom/linux; tools/frlg/linux.py]."""

import struct

from pokeldn.frlg.gift import doom_transfer, wonder_card_events
from pokeldn.frlg.gift.mg_server import _encode_message
from pokeldn.frlg.gift import rom_transfer

FIRST_BLOCK = 0x800                     # 0x08800000, where it is linked to run
TAG = b"LINX"
IMAGE_AT = 0x8000                       # the kernel, after the program
RAM_BLOCK = 0xA00                       # 0x08A00000: Linux's memory; a restart loads the kernel again


def bundled_linux():
    """-> what goes to 0x08800000: the program and the kernel."""
    from importlib import resources
    source = resources.files("pokeldn.frlg").joinpath("data/linux.pklx")
    if not source.is_file():
        raise FileNotFoundError("bundled Linux pokeldn/frlg/data/linux.pklx is missing")
    return checked(source.read_bytes())


def checked(image):
    """-> `image`, if it is a program of tools/frlg/linux.py with all of its kernel."""
    if len(image) <= IMAGE_AT or image[4:8] != TAG:
        raise ValueError("not a Linux of tools/frlg/linux.py")
    at, size = struct.unpack_from("<II", image, 8)
    if at != 0x08000000 + FIRST_BLOCK * rom_transfer.BLOCK + IMAGE_AT or IMAGE_AT + size != len(image):
        raise ValueError("this Linux is not whole")
    if FIRST_BLOCK + len(rom_transfer.blocks_of(image)) > doom_transfer.FIRST_BLOCK:
        raise ValueError("this Linux reaches into DOOM's blocks")
    return image


class LinuxTransferServer(doom_transfer.DoomTransferServer):
    NAME = "Linux"
    READY_MSG = _encode_message("Linux is ready!\nTalk to MOM in PALLET TOWN.", None)
    OCCUPIED_MSG = _encode_message("No room for Linux.\nClose the game and try again.", None)
    FIRST_BLOCK = FIRST_BLOCK
    mom_script = staticmethod(wonder_card_events.build_linux_script)
    field_script = staticmethod(wonder_card_events.linux_field_script)
