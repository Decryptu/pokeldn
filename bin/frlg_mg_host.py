#!/usr/bin/env python3
"""Host FireRed/LeafGreen Mystery Gift over LDN: the console picks us from Mystery Gift -> Wonder
Cards -> Friend; the delivery man in any Pokemon Center hands the gift over.

    sudo -E ./.venv/bin/python -u bin/frlg_mg_host.py --live

--news serves Mystery Gift -> Wonder News -> Friend instead (docs/frlg_gift.md).
"""

import argparse
import os
import sys


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

BUNDLED_LDN = os.path.join(PROJECT_ROOT, "vendor", "LDN")
if os.path.isdir(os.path.join(BUNDLED_LDN, "ldn")):
    sys.path.insert(0, BUNDLED_LDN)

from pokeldn.frlg import config as configmod, host_cli  # noqa: E402
from pokeldn.frlg.gift import gift_artifact, gift_registry, places, wonder_news  # noqa: E402
from pokeldn.frlg.link import trade_runtime  # noqa: E402
from pokeldn.frlg.rom import buffer_script, builds, native_script  # noqa: E402
from pokeldn.frlg.text import easychat  # noqa: E402
from pokeldn.frlg.gift.host_mg_app import (  # noqa: E402
    BadAppleHostApplication, BufferScriptHostApplication, DoomHostApplication, Kanto3DHostApplication,
    LinuxHostApplication,
    MinecraftHostApplication, MysteryGiftHostApplication, RoamersHostApplication, RomTransferHostApplication,
    SaveTransferHostApplication, WonderNewsHostApplication)
from pokeldn.frlg.gift import wonder_card_events  # noqa: E402
from pokeldn.frlg.gift.wonder_card import GIFT_BEAST_CUTSCENE  # noqa: E402

HOST_GIFT_CHOICES = gift_registry.GIFT_REGISTRY.live_choices


def _client_ready_idle_frames(value):
    try:
        frames = int(value, 10)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a decimal frame count") from exc
    if not 0 <= frames <= 600:
        raise argparse.ArgumentTypeError("must be between 0 and 600")
    return frames


def _idle_timeout_seconds(value):
    try:
        seconds = int(value, 10)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a decimal number of seconds") from exc
    if not 1 <= seconds <= 24 * 60 * 60:
        raise argparse.ArgumentTypeError("must be between 1 and 86400 seconds")
    return seconds


def build_parser(file_config=None, *, shared_path=None, local_path=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    if file_config is None:
        file_config = configmod.load_project_host_file_config()
    payload_group = parser.add_mutually_exclusive_group()
    payload_group.add_argument(
        "--gift", choices=gift_registry.GIFT_REGISTRY.live_choices,
        default=GIFT_BEAST_CUTSCENE,
        help=gift_registry.GIFT_REGISTRY.format_live_gift_help())
    payload_group.add_argument("--gift-file", help="a complete FRLG .pokegift file, or a .wc3 Wonder Card")
    parser.add_argument("--export-gift", metavar="FILE",
                        help="save a .pokegift file and exit without using the radio")
    parser.add_argument("--save-to-board", action="store_true",
                        help="store the gift on the ESP32 board, which then hosts it for every console "
                             "that joins, with no computer, at every power-up, and exit")
    payload_group.add_argument(
        "--save-backup", metavar="FILE",
        help=("copy the console's whole 128 KB save into FILE (.sav); the console's save is not "
              "changed [docs/frlg_gift.md, Save backup and restore]"))
    payload_group.add_argument(
        "--save-restore", metavar="FILE",
        help=("write the .sav FILE onto the console: beside its newest save, every sector read "
              "back, then the game loads it and saves; anything short of that keeps the old save. "
              "With --version emerald, for a console running a streamed Emerald: a FireRed or LeafGreen "
              ".sav goes beside Emerald's own [docs/rse_switch_build.md, Returning to FireRed]"))
    payload_group.add_argument(
        "--save-restore-emerald", metavar="FILE",
        help=("write the Emerald .sav FILE beside the console's newest save and stop there, for an "
              "Emerald ROM transfer after it; the running game keeps its own save "
              "[docs/rse_switch_build.md, Delivery without Atmosphere]"))
    payload_group.add_argument(
        "--bad-apple", nargs="?", const="hq", default=None, metavar="PAYLOAD",
        help=("write a Bad Apple!! payload (bundled 248 KiB hq by default, compact for 56 KiB, or a .bada from "
              "tools/frlg/bad_apple.py) into 0x08F40000 and bind Mom's RAM script in one Mystery Gift session"))
    payload_group.add_argument(
        "--kanto3d", nargs="?", const="default", default=None, metavar="PAYLOAD",
        help=("write Kanto 3D (bundled 75 KiB by default: tilted field, first person, flyover; or a .pk3d from "
              "tools/frlg/kanto3d.py) into 0x08F40000, install its resident hook, and bind Mom"))
    payload_group.add_argument(
        "--roamers", action="store_true",
        help=("write the roaming Pokemon into 0x08F80000, install their resident hook, and bind Mom: the wild "
              "Pokemon of a map walk about in it, and touching one is the encounter [docs/frlg_gift.md, Roaming Pokemon]"))
    payload_group.add_argument(
        "--minecraft", action="store_true",
        help=("write Minecraft into 0x08F90000, install its resident hook, and bind Mom: R on the map brings out a "
              "hotbar, and what is in front of the player is mined and built [docs/frlg_gift.md, Minecraft]"))
    payload_group.add_argument(
        "--doom", action="store_true",
        help=("write the bundled DOOM (GBADoom E1M1) into ROM the game leaves unused and make the bedroom's "
              "game console start it (--trigger): the console restarts into it [docs/frlg_gift.md, DOOM]"))
    payload_group.add_argument(
        "--linux", action="store_true",
        help=("write Linux 7.4 with BusyBox into ROM the game leaves unused and make the bedroom's PC "
              "start it (--trigger), in place of the game [docs/frlg_gift.md, Linux]"))
    payload_group.add_argument(
        "--rom-transfer", metavar="ROM",
        help=("write the .gba ROM into the console's ROM copy, then soft-reset into it; it lasts "
              "until the game is relaunched [docs/rse_switch_build.md, Delivery without Atmosphere]"))
    parser.add_argument(
        "--trigger", choices=places.CHOICES, default=None,
        help=("what starts the gift: person (Mom or the delivery man, as the gift is written), or a thing in the player's "
              "house: pc (bedroom), console (the game console in the bedroom) or tv (downstairs), until the game is "
              "closed. The default is pc for --linux, console for --doom, person for the rest "
              "[docs/frlg_gift.md, The PC, the game console and the TV]"))
    parser.add_argument(
        "--rom-live", metavar="FILE",
        help=("with --rom-transfer: a JSON {game code: [block, ...]} of the ROM blocks the console's "
              "own session runs from, in place of the measured ones the package carries"))
    parser.add_argument(
        "--rom-base", metavar="ROM",
        help=("with --rom-transfer: the console's own cartridge ROM (from its RomFS); the stream "
              "then goes as LZMA against the console's copy, about a third of the bytes; 'none': "
              "LZMA with no cartridge, about half of them"))
    parser.add_argument(
        "--rom-no-boot", action="store_true",
        help="with --rom-transfer: write and check every block, then end the session without booting")
    parser.add_argument(
        "--rom-homebrew", action="store_true",
        help="with --rom-transfer: boot a standalone homebrew GBA ROM (like GBADoom) with no librfu patch check")
    parser.add_argument(
        "--save-resume-dir", metavar="DIR",
        help="with --save-backup: keep a backup the link cut short here; the next one goes on from it")
    payload_group.add_argument(
        "--news", nargs="?", const=wonder_news.DEFAULT_NEWS, default=None,
        choices=wonder_news.news_choices(), metavar="NAME",
        help=wonder_news.format_news_help())
    payload_group.add_argument(
        "--buffer-script", nargs="?", const=buffer_script.TRAINER_ID_PROBE, default=None,
        choices=buffer_script.script_choices(), metavar="NAME",
        help=("run native ARM code on the console through CLI_RUN_BUFFER_SCRIPT instead of "
              "sending a gift: " + buffer_script.format_script_help()))
    parser.add_argument(
        "--dump-address", type=lambda v: int(v, 0), default=None, metavar="ADDR",
        help=("with --buffer-script memory-dump: the console address to read out (0x02000000 "
              "EWRAM, 0x03000000 IWRAM, 0x08000000 ROM). Accepts 0x hex"))
    parser.add_argument(
        "--dump-scatter", default=None, metavar="A,B,C",
        help=("with --buffer-script memory-dump-scatter: the UNRELATED addresses to read, one "
              "block each, in this order. A plan asks for scattered kilobytes rather than one "
              "long region, and this is the payload that answers it. Accepts 0x hex"))
    parser.add_argument(
        "--dump-blocks", type=int, default=1, metavar="N",
        help=("with --buffer-script memory-dump-multi: how many consecutive blocks to pull in ONE "
              "session. MG_LINK_BUFFER_SIZE caps a message, not a session, so the client script "
              "runs the payload once per block and each pass sends the next one"))
    parser.add_argument(
        "--dump-size", type=int, default=buffer_script.MAX_BUFFER_SCRIPT_SIZE, metavar="N",
        help=("with --buffer-script memory-dump: how many bytes to read, 1..%d "
              "(MG_LINK_BUFFER_SIZE)" % buffer_script.MAX_BUFFER_SCRIPT_SIZE))
    parser.add_argument(
        "--dump-block", choices=buffer_script.SAVE_BLOCKS, default=buffer_script.SAVE_BLOCK_2,
        help=("with --buffer-script save-dump: which save block to read; sav2 is name, trainer "
              "id and pokedex, sav1 is party, bag, money, flags and vars"))
    parser.add_argument(
        "--dump-offset", type=lambda v: int(v, 0), default=0, metavar="N",
        help="with --buffer-script save-dump: byte offset into that block. Accepts 0x hex")
    parser.add_argument(
        "--dump-file", default=None, metavar="PATH",
        help="with a dumping --buffer-script: write the bytes that come back to this file")
    parser.add_argument(
        "--table-delta", type=lambda v: int(v, 0), default=None, metavar="D",
        help=("with --buffer-script table-scan: what each word of the run must exceed the one "
              "before it by. 2 finds a table of pointers to consecutive u16s, which is what "
              "gSpecialVars is. Accepts 0x hex"))
    parser.add_argument(
        "--table-runlen", type=int, default=buffer_script.SPECIAL_VARS_RUN_LENGTH, metavar="N",
        help=("with --buffer-script table-scan: how many words in a row make a run worth "
              "reporting (default %d, the twelve gSpecialVar_0x8000..0x800B entries)"
              % buffer_script.SPECIAL_VARS_RUN_LENGTH))
    parser.add_argument(
        "--table-start", type=lambda v: int(v, 0), default=buffer_script.SCAN_ROM_START,
        metavar="ADDR",
        help=("with --buffer-script table-scan: where to start, 16-byte aligned "
              "(default 0x%08X, the cartridge)" % buffer_script.SCAN_ROM_START))
    parser.add_argument(
        "--table-end", type=lambda v: int(v, 0), default=buffer_script.SCAN_ROM_END,
        metavar="ADDR",
        help=("with --buffer-script table-scan: one past the last address to read "
              "(default 0x%08X)" % buffer_script.SCAN_ROM_END))
    parser.add_argument(
        "--table-blocks", type=int, default=buffer_script.TABLE_SCAN_DEFAULT_BLOCKS, metavar="N",
        help=("with --buffer-script table-scan: 16-byte blocks scanned per frame (default %d, "
              "the same instruction load on the frame that memory-scan's 512 costs)"
              % buffer_script.TABLE_SCAN_DEFAULT_BLOCKS))
    parser.add_argument(
        "--table-max-calls", type=int, default=None, metavar="N",
        help="with --buffer-script table-scan: the watchdog, in calls (= frames)")
    parser.add_argument(
        "--sum-start", type=lambda v: int(v, 0), default=None, metavar="ADDR",
        help=("with --buffer-script rom-checksum: where to start, aligned to --sum-block "
              "(default 0x%08X, the cartridge)" % buffer_script.SCAN_ROM_START))
    parser.add_argument(
        "--sum-end", type=lambda v: int(v, 0), default=None, metavar="ADDR",
        help=("with --buffer-script rom-checksum: one past the last address to sum, a whole "
              "number of blocks after --sum-start (default 0x%08X)" % buffer_script.SCAN_ROM_END))
    parser.add_argument(
        "--sum-block", type=lambda v: int(v, 0), default=None, metavar="BYTES",
        help=("with --buffer-script rom-checksum: the block size, a power of two from 32; the "
              "range holds at most %d blocks (default 0x%X)"
              % (buffer_script.ROM_CHECKSUM_CAPACITY, buffer_script.ROM_CHECKSUM_DEFAULT_BLOCK)))
    parser.add_argument(
        "--sum-budget", type=int, default=None, metavar="N",
        help=("with --buffer-script rom-checksum: 32-byte chunks summed per frame (default %d, "
              "no more load on the frame than memory-scan's 512)"
              % buffer_script.ROM_CHECKSUM_DEFAULT_BUDGET))
    parser.add_argument(
        "--sum-max-calls", type=int, default=None, metavar="N",
        help=("with --buffer-script rom-checksum: the watchdog, in calls (= frames) "
              "(default: what the range needs, plus two)"))
    parser.add_argument(
        "--sum-reference", default=None, metavar="ROM",
        help=("with --buffer-script rom-checksum: the ROM image to compare the sums with "
              "(default: the image config.REFERENCE_ROMS names for the console's build)"))
    parser.add_argument(
        "--scan-word", type=lambda v: int(v, 0), default=None, metavar="VALUE",
        help=("with --buffer-script memory-scan: the 32-bit value to search for. The payload "
              "returns 0 to be called again next frame, so one run scans a whole range instead "
              "of the 1024 bytes a dump reads. Accepts 0x hex"))
    parser.add_argument(
        "--scan-start", type=lambda v: int(v, 0), default=buffer_script.SCAN_ROM_START,
        metavar="ADDR",
        help=("with --buffer-script memory-scan: where to start, 32-byte aligned "
              "(default 0x%08X, the cartridge)" % buffer_script.SCAN_ROM_START))
    parser.add_argument(
        "--scan-end", type=lambda v: int(v, 0), default=buffer_script.SCAN_ROM_END,
        metavar="ADDR",
        help=("with --buffer-script memory-scan: one past the last address to read "
              "(default 0x%08X, the end of a 16 MB cartridge)" % buffer_script.SCAN_ROM_END))
    parser.add_argument(
        "--scan-blocks", type=int, default=buffer_script.SCAN_DEFAULT_BLOCKS, metavar="N",
        help=("with --buffer-script memory-scan: 32-byte blocks scanned per frame, the budget "
              "the console's link has to live with (default %d, about 3 ms of a 16 ms frame)"
              % buffer_script.SCAN_DEFAULT_BLOCKS))
    parser.add_argument(
        "--scan-max-calls", type=int, default=None, metavar="N",
        help=("with --buffer-script memory-scan: the watchdog. A payload that never returns 1 "
              "hangs the Mystery Gift menu, so the scan gives up and answers after this many "
              "frames (default: what the range needs, plus two)"))
    parser.add_argument(
        "--gather-address", type=lambda v: int(v, 0), default=None, metavar="ADDR",
        help=("with --buffer-script string-gather: the address of the first pointer in an array "
              "to follow. The answer is the strings themselves, back to back, so one run carries "
              "a whole table instead of a window of mostly-pointers. Accepts 0x hex"))
    parser.add_argument(
        "--gather-count", type=int, default=1, metavar="N",
        help="with --buffer-script string-gather: how many pointers to follow at most")
    parser.add_argument(
        "--gather-stride", type=int, default=12, metavar="N",
        help=("with --buffer-script string-gather: bytes from one pointer to the next (default "
              "12, struct EasyChatWordInfo, whose `text` is at offset 0; a plain array of "
              "`const u8 *` is 4)"))
    parser.add_argument(
        "--gather-maxlen", type=int, default=buffer_script.GATHER_DEFAULT_MAXLEN, metavar="N",
        help=("with --buffer-script string-gather: longest string accepted, terminator included. "
              "A pointer that is not a string would otherwise be copied until it met an 0xFF "
              "(default %d)" % buffer_script.GATHER_DEFAULT_MAXLEN))
    parser.add_argument(
        "--trace-address", type=lambda v: int(v, 0), default=None, metavar="ADDR",
        help=("with --buffer-script rng-trace: the word to sample once a frame. "
              "gRngValue is 0x%08X on the French cartridges and 0x%08X on the English ones "
              "[builds.py]. Accepts 0x hex" % (builds.BPRF.rng, builds.BPRE.rng)))
    parser.add_argument(
        "--trace-call", type=lambda v: int(v, 0), default=0, metavar="ADDR",
        help=("with --buffer-script rng-trace: a ROM function to call between the two reads of "
              "each sample, as a THUMB pointer (bit 0 set), or 0 for none. Random is 0x%08X "
              "French, 0x%08X English; "
              "the recurrence between the two reads is then the proof that both addresses are "
              "what we say they are" % (builds.BPRF.random | 1, builds.BPRE.random | 1)))
    parser.add_argument(
        "--trace-samples", type=int, default=buffer_script.TRACE_SAMPLE_CAPACITY, metavar="N",
        help=("with --buffer-script rng-trace: how many frames to sample, 1..%d"
              % buffer_script.TRACE_SAMPLE_CAPACITY))
    parser.add_argument(
        "--call-address", type=lambda v: int(v, 0), default=None, metavar="ADDR",
        help=("with --buffer-script call: the ROM function to call, as a THUMB pointer (bit 0 "
              "set). SeedRng is 0x%08X and Random 0x%08X on the French cartridges, 0x%08X and "
              "0x%08X on the English ones [builds.py]. The address is sent as given, so pair it "
              "with --console-build. 0 calls nothing, which checks the send path with the ROM "
              "left out" % (builds.BPRF.seed_rng | 1, builds.BPRF.random | 1,
                            builds.BPRE.seed_rng | 1, builds.BPRE.random | 1)))
    parser.add_argument(
        "--call-arg", type=lambda v: int(v, 0), action="append", default=None, metavar="VALUE",
        help=("with --buffer-script call: one argument word, repeatable, up to eight. The first "
              "four go in r0..r3 and the rest on the stack at [sp+0..12], where CreateMon's own "
              "prologue reads them"))
    parser.add_argument(
        "--call-watch", type=lambda v: int(v, 0), default=0, metavar="ADDR",
        help=("with --buffer-script call: one word read immediately before and immediately after "
              "the call, both returned. gRngValue is 0x%08X French, 0x%08X English. For a "
              "function that returns nothing, such as SeedRng, this is the only evidence the call "
              "did what it was called for" % (builds.BPRF.rng, builds.BPRE.rng)))
    parser.add_argument(
        "--expect-console", choices=("firered", "leafgreen", "emerald"), default=None,
        help=("refuse the session unless the console that joins is this cartridge, checked "
              "against the version in its game data. Nothing is sent on a mismatch"))
    parser.add_argument(
        "--console-build", choices=configmod.CONSOLE_BUILD_CHOICES,
        default=configmod.CONSOLE_BUILD_AUTO, metavar="CODE",
        help=("whose addresses a hook, a stub or a ROM call is built with: %s. auto (the "
              "default) builds for each and sends the one the console's game code names, before "
              "anything address-dependent is sent; another code is refused. A game code serves "
              "only that cartridge. Bytes with no build address go to any console either way"
              % ", ".join(builds.GAME_CODES)))
    parser.add_argument(
        "--chain-step", action="append", default=None, metavar="STEP",
        help=("with --buffer-script call-chain: one step, repeatable, up to %d, run in order in "
              "one frame. `call:NAME_OR_ADDR[,ARG]...` calls a ROM function (%s, or a THUMB "
              "address); `read32|read16|read8:ADDR` reads; `write32|write16|write8:ADDR,VALUE` "
              "writes and reads itself back, and needs --write-unsafe. A target of `prev` is the "
              "PREVIOUS step's result and `prev+N` is N bytes past it, which is how a function "
              "that returns a pointer becomes a write; an op may carry +keep to leave prev alone. "
              "Example: --chain-step call:GetVarPointer,0x4024 --chain-step write16:prev,7. A "
              "named function is resolved on the console's build"
              % (buffer_script.CHAIN_MAX_STEPS, ", ".join(sorted(builds.DEFAULT.callable)))))
    parser.add_argument(
        "--create-mon-call", type=lambda v: int(v, 0), default=None, metavar="ADDR",
        help=("with --buffer-script create-mon: the ROM function to call with eight arguments, a "
              "THUMB pointer. The default is the console build's CreateMon (0x%08X French, "
              "0x%08X English); 0 calls nothing, which checks the send path with the ROM left out"
              % (builds.BPRF.create_mon | 1, builds.BPRE.create_mon | 1)))
    parser.add_argument(
        "--create-mon-species", type=lambda v: int(v, 0), default=1, metavar="N",
        help=("with --buffer-script create-mon: the species number, 1..%d (internal numbering, "
              "not the National Dex)" % buffer_script.MAX_SPECIES))
    parser.add_argument(
        "--create-mon-level", type=lambda v: int(v, 0), default=5, metavar="N",
        help="with --buffer-script create-mon: the level, 1..%d" % buffer_script.MAX_LEVEL)
    parser.add_argument(
        "--create-mon-iv", type=lambda v: int(v, 0), default=buffer_script.USE_RANDOM_IVS,
        metavar="N",
        help=("with --buffer-script create-mon: every IV set to this, 0..31. %d or more rolls "
              "them instead [USE_RANDOM_IVS], which makes the run non-deterministic"
              % buffer_script.USE_RANDOM_IVS))
    parser.add_argument(
        "--create-mon-personality", type=lambda v: int(v, 0), default=None, metavar="VALUE",
        help=("with --buffer-script create-mon: the 32-bit personality value, which fixes the "
              "nature, the gender, the ability slot and, with the trainer ids, "
              "whether the mon is shiny. Omitted, the console rolls one with Random32"))
    parser.add_argument(
        "--create-mon-ot-id-type", type=int, default=buffer_script.OT_ID_PLAYER_ID,
        choices=buffer_script.OT_ID_TYPES,
        help=("with --buffer-script create-mon: %d = the OT is the player and the id comes off "
              "the real save, %d = use --create-mon-ot-id, %d = rolled until not shiny"
              % buffer_script.OT_ID_TYPES))
    parser.add_argument(
        "--create-mon-ot-id", type=lambda v: int(v, 0), default=0, metavar="VALUE",
        help="with --buffer-script create-mon --create-mon-ot-id-type 1: the OT id to use")
    parser.add_argument(
        "--create-mon-append", action="store_true",
        help=("with --buffer-script create-mon: append the finished mon to the player's party. "
              "The slot is computed from gSaveBlock1Ptr, never given, and it is always the first "
              "free one - playerParty[playerPartyCount] - so an occupied slot is never touched and "
              "no Pokemon can be destroyed. A full party writes nothing and says so. This is the "
              "player's live SAVE and the console commits it to flash: needs --write-unsafe"))
    parser.add_argument(
        "--create-mon-append-dry-run", action="store_true",
        help=("with --buffer-script create-mon: the same run as --create-mon-append - the same "
              "call, the same arithmetic on the same gSaveBlock1Ptr - with the two stores that "
              "would change the save left out. It reports the party count and the address it "
              "would have written, and reads that slot's current 100 bytes back so the answer "
              "says what a real run would overwrite. Writes nothing, so it needs no override"))
    parser.add_argument(
        "--create-mon-destination", type=lambda v: int(v, 0), default=0, metavar="ADDR",
        help=("with --buffer-script create-mon: copy the finished 100 bytes to this address in "
              "the console's memory. The mon is built in our own image either way, so without "
              "this nothing on the console is written at all. Needs --write-unsafe"))
    parser.add_argument(
        "--write-text", default=None, metavar="TEXT",
        help=("with --buffer-script save-write: ascii to write into the save block at "
              "--dump-offset. The same region is read back in the same run, so the answer is the "
              "proof. The console saves afterwards, so it reaches flash"))
    parser.add_argument(
        "--write-hex", default=None, metavar="hex",
        help="with --buffer-script save-write: the bytes to write, as hex")
    parser.add_argument(
        "--flash-sector", type=lambda v: int(v, 0), default=None, metavar="N",
        help=("with --buffer-script flash-write: the 4 KB flash sector (0..31) swi 0x48 writes. "
              "Sectors 0..27 are the two save bands and need --write-unsafe; 28..31 are outside "
              "both"))
    parser.add_argument(
        "--rom-fold-n", type=lambda v: int(v, 0), default=None, metavar="N",
        help=("with --buffer-script rom-reset-probe: the 4 KB block in the ROM copy to write, "
              "0..0xFFF; the address is 0x08000000 + N * 0x1000. The payload writes a pattern there "
              "and soft-resets; needs --write-unsafe"))
    parser.add_argument(
        "--rom-fill-base", type=lambda v: int(v, 0), default=0x454D4552, metavar="WORD",
        help="with --buffer-script rom-reset-probe: word[0] of the pattern (default 'EMER')")
    parser.add_argument(
        "--flash-fill-base", type=lambda v: int(v, 0), default=0x46570000, metavar="WORD",
        help="with --buffer-script flash-write: word[0] of the pattern the console composes")
    parser.add_argument(
        "--flash-fill-step", type=lambda v: int(v, 0), default=1, metavar="WORD",
        help="with --buffer-script flash-write: added to each word of the pattern")
    parser.add_argument(
        "--flash-words", type=int, default=buffer_script.FLASH_WRITE_WORDS, metavar="N",
        help="with --buffer-script flash-write: how many words of the sector to compose")
    parser.add_argument(
        "--flash-footer", action="store_true",
        help=("with --buffer-script flash-write: compose a WELL-FORMED save sector instead of a "
              "raw pattern - the console zeroes past the data, computes the game's own checksum "
              "over the 3968-byte data area and lays down id, checksum, signature and counter"))
    parser.add_argument(
        "--flash-id", type=lambda v: int(v, 0), default=0, metavar="N",
        help="with --flash-footer: the sector id written at +0xFF4")
    parser.add_argument(
        "--flash-counter", type=lambda v: int(v, 0), default=0, metavar="N",
        help="with --flash-footer: the save counter written at +0xFFC")
    parser.add_argument(
        "--flash-derive", action="store_true",
        help=("with --flash-footer: read gLastWrittenSector and gSaveCounter on the console and "
              "write the sector the --flash-id actually occupies right now, rather than a "
              "position computed when the payload was built. Needs --write-unsafe"))
    parser.add_argument(
        "--svc-number", type=lambda v: int(v, 0), action="append", metavar="N",
        help="with --buffer-script sloop-svc: a syscall, 0x40..0x62 (0x4D is the bad-word check); "
             "repeat for up to eight, issued in order in one session")
    parser.add_argument(
        "--svc-arg", type=lambda v: int(v, 0), action="append", metavar="WORD",
        help="with --buffer-script sloop-svc: r0, r1, r2, r3 in order (repeatable)")
    parser.add_argument(
        "--svc-text", default=None, metavar="TEXT",
        help="with --buffer-script sloop-svc: up to 256 bytes of UTF-8 data to send")
    parser.add_argument(
        "--svc-hex", default=None, metavar="hex",
        help="with --buffer-script sloop-svc: the data as hex instead")
    parser.add_argument(
        "--resident", default=None, metavar="NAME",
        help="with --buffer-script install-resident: the hook to install (turbo)")
    parser.add_argument(
        "--resident-param", action="append", default=None, metavar="KEY=VALUE",
        help="with --buffer-script install-resident: a hook parameter, e.g. extra=6")
    parser.add_argument(
        "--svc-bkpt", action="store_true",
        help="with --buffer-script sloop-svc: issue THUMB `bkpt N` instead of `swi N` (0xFF is the "
             "one the game never issues; needs --write-unsafe)")
    parser.add_argument(
        "--svc-data-in", choices=("none", "r0", "r1"), default="none",
        help="with --buffer-script sloop-svc: point this register at the console's copy of the data")
    parser.add_argument(
        "--flash-read-offset", type=lambda v: int(v, 0), default=0, metavar="N",
        help="with --buffer-script flash-read: byte offset into the sector to start reading at")
    parser.add_argument(
        "--flash-patch-offset", type=lambda v: int(v, 0), default=0, metavar="N",
        help="with --buffer-script flash-patch: byte offset of the field inside the sector's data")
    parser.add_argument(
        "--flash-patch-hex", default=None, metavar="hex",
        help=("with --buffer-script flash-patch: the replacement bytes for that field, as hex. "
              "Everything else in the sector is whatever the game's own save routine wrote"))
    parser.add_argument(
        "--flash-position", type=int, default=None, metavar="N",
        help=("with --flash-derive: aim at band position N (0..13) and derive the ID from it, "
              "instead of deriving the position from --flash-id. Position 13 is the sector whose "
              "counter GetSaveValidStatus reports for the whole slot"))
    parser.add_argument(
        "--flash-counter-bias", type=lambda v: int(v, 0), default=0, metavar="N",
        help=("with --flash-derive: added to gSaveCounter for the footer. 0 keeps the sector in "
              "its own band; a positive value is what would outrank the live slot"))
    parser.add_argument(
        "--write-unsafe", action="store_true",
        help=("allow a save write outside struct SaveBlock2's never-read filler regions. This is "
              "the player's live save and the console commits it to flash; without this the write "
              "is refused"))
    gift_registry.add_flag_id_argument(parser)
    parser.add_argument(
        "--questionnaire", default=None, metavar="W1,W2,W3,W4",
        help=("require the console to be holding this four-word Easy Chat phrase in its Poke Mart\n"
              "questionnaire before anything is sent [SVR_CHECK_QUESTIONNAIRE]. Each word is an\n"
              "English word name, `species:N`, `move:N`, `group/index`, or a raw id. Word ids are\n"
              "per-language outside the species and move groups, so read the phrase off the target\n"
              "console first: every session logs the four ids it is holding."))
    parser.add_argument(
        "--denied-message", default=None, metavar="TEXT",
        help=("what a console that does not know the phrase reads (max 63 characters); "
              "the default is 'That is not the phrase.'"))
    parser.add_argument(
        "--hunt-nature", default=None, metavar="names",
        help=("with --gift %s: which natures the search will accept, comma separated\n"
              "(%s), or plain ids. Without this it takes any."
              % (wonder_card_events.GIFT_RNG_MON_HUNT, ", ".join(native_script.NATURE_NAMES[:6])
                 + ", ...")))
    parser.add_argument(
        "--hunt-iv", action="append", default=None, metavar="stat=N",
        help=("with --gift %s: a floor under one IV, repeatable (speed=31, attack=20). The stats\n"
              "are %s, named in the order the ROM draws them - which is not the order the summary\n"
              "screen shows."
              % (wonder_card_events.GIFT_RNG_MON_HUNT, ", ".join(native_script.IV_FIELDS))))
    parser.add_argument(
        "--event-pokemon", metavar="NAME", default=None,
        help=("with --gift %s: a fresh copy of a Gen 3 distribution, made by PKHeX by that event's\n"
              "own PID/IV method, e.g. \"WISHMKR Jirachi\", \"10 ANIV Pikachu\", \"Aura Mew\". The\n"
              "release in --language is preferred. Without it the card sends a stored WISHMKR Jirachi."
              % wonder_card_events.GIFT_EVENT_POKEMON))
    parser.add_argument(
        "--hunt-cap", type=lambda v: int(v, 0), default=None, metavar="N",
        help=("with --gift %s: how many states the stub may try before giving up and leaving the\n"
              "rng alone. The default is the smallest cap that finds one %d times in 100."
              % (wonder_card_events.GIFT_RNG_MON_HUNT,
                 round(100 * native_script.SEARCH_CONFIDENCE))))
    parser.add_argument(
        "--hunt-species", type=lambda v: int(v, 0), default=None, metavar="ID",
        help=("with --gift %s: what the stub's own `setwildbattle` puts on the screen. Neither the\n"
              "species nor the level is drawn from the rng, so this changes nothing about the\n"
              "search. The default is a level 5 MAGIKARP, which is catchable in one ball."
              % wonder_card_events.GIFT_RNG_MON_HUNT))
    parser.add_argument(
        "--hunt-level", type=lambda v: int(v, 0), default=None, metavar="N",
        help="with --gift %s: the level that species appears at." % wonder_card_events.GIFT_RNG_MON_HUNT)
    parser.add_argument(
        "--ram-script-map-group", type=lambda v: int(v, 0), default=None, metavar="N",
        help=("which map group the RAM script binds to (a group_order index in\n"
              "[decomp:data/maps/map_groups.json]). The default is the player's house, where the\n"
              "mother never moves. Cerulean Cave B1F is group %d map %d, and MEWTWO is object %d."
              % (wonder_card_events.MAP_GROUP_CERULEAN_CAVE,
                 wonder_card_events.MAP_NUM_CERULEAN_CAVE_B1F,
                 wonder_card_events.CERULEAN_CAVE_B1F_OBJECT_MEWTWO)))
    parser.add_argument(
        "--ram-script-map-num", type=lambda v: int(v, 0), default=None, metavar="N",
        help="which map in that group the RAM script binds to.")
    parser.add_argument(
        "--ram-script-object", type=lambda v: int(v, 0), default=None, metavar="N",
        help=("which object event on that map. Local ids are assigned in map.json order and start\n"
              "at 1. Binding REPLACES that object's own script, so choose one that never moves."))
    parser.add_argument(
        "--hunt-freeze-frames", type=int, default=native_script.MAX_FREEZE_FRAMES, metavar="N",
        help=("with --gift %s: how long the search may block the overworld in the worst case,\n"
              "in frames (default %d, about %.0f s). The field engine has not returned while it\n"
              "searches, so the player sees a still frame with the music playing; criteria whose\n"
              "search could take longer than this are refused before the card is built."
              % (wonder_card_events.GIFT_RNG_MON_HUNT, native_script.MAX_FREEZE_FRAMES,
                 native_script.MAX_FREEZE_FRAMES / 59.7275)))
    parser.add_argument(
        "--news-id", type=int, default=None, metavar="ID",
        help=("override the news id (1..65535). A console keeps news only when it differs from "
              "what it already holds [IsWonderNewsSameAsSaved], so bump this to re-send the same "
              "text to the same console"))
    parser.add_argument(
        "--client-ready-idle-frames", type=_client_ready_idle_frames,
        default=None, metavar="N",
        help=("diagnostic: quiet child polls after LinkPlayer standby before "
             "the first Mystery Gift message; default is the built-in timing"))
    parser.add_argument(
        "--inter-block-gap-frames", type=_client_ready_idle_frames,
        default=None, metavar="N",
        help=("diagnostic: idle VBlanks between the blocks of one Mystery Gift "
              "message; raise it if a run stalls part-way through a message "
              "(default is the built-in timing)"))
    parser.add_argument(
        "--block-repeat", type=int, default=None, metavar="N", choices=range(1, 9),
        help=("emit each block fragment N times (1-8, default 2); "
              "bounded redundancy against the console's silent datagram drops"))
    parser.add_argument(
        "--ram-script-block-repeat", type=int, default=None, metavar="N", choices=range(1, 9),
        help=("fragment redundancy for the ident-25 delivery script alone (1-8, default 3); "
              "the console never reflects gift blocks, so a lost fragment cannot be resent"))
    parser.add_argument(
        "--end-on-success", action=argparse.BooleanOptionalAction, default=False,
        help=("stop after the post-delivery RFU close sequence; used by the "
              "supervised run_mystery_gift.sh host"))
    parser.add_argument(
        "--idle-timeout", type=_idle_timeout_seconds, metavar="seconds", default=None,
        help=("stop after this many seconds without meaningful Switch traffic "
              "(join or Pia/RFU datagram); default: disabled"))
    parser.add_argument(
        "--attempt-log-dir", metavar="DIR", default=None,
        help=("append completed joined-attempt records to daily csv files in DIR; "
              "default: disabled (the supervised shell host enables logs/)"))
    parser.add_argument(
        "--game-data-log", metavar="PATH", default=None,
        help=("append what the console says about itself - its card counters, its four "
              "questionnaire words and its Easy Chat battle profile - to this jsonl ledger. "
              "tools/frlg/game_data_read.py reads it back and says what moved between sessions"))
    parser.add_argument(
        "--make-artifact", action=argparse.BooleanOptionalAction, default=False,
        help=("write an annotated listing for the exact Mystery Gift bytes that "
              "will be sent (default: disabled)"))
    parser.add_argument(
        "--artifact-dir", metavar="DIR", default="artifacts",
        help="directory for --make-artifact output (default: artifacts)")
    host_cli.add_host_config_arguments(
        parser, shared_path=shared_path, local_path=local_path)
    host_cli.add_host_arguments(
        parser,
        option_defaults=file_config.to_host_options(),
        ldn_defaults=file_config.to_ldn_config(),
        trust_pia_default=file_config.trust_pia,
        live_default=file_config.live,
        scene_help="LDN scene; default is the known FRLG scene",
    )
    return parser


def _hunt_bind(args):
    """-> the map and object the RAM script binds to, empty when the default (the mother) stands."""
    named = {"map_group": args.ram_script_map_group, "map_num": args.ram_script_map_num,
             "object_id": args.ram_script_object}
    given = {key: value for key, value in named.items() if value is not None}
    if given and len(given) != 3:
        missing = sorted(set(named) - set(given))
        raise native_script.NativeScriptError(
            "a binding is a map group, a map number and an object id together; "
            f"--ram-script-* is missing {', '.join(missing)}")
    return given


def _scatter_addresses(parser, text):
    """-> the --dump-scatter list as addresses. One block per address, in the order given."""
    if not text:
        return ()
    try:
        return tuple(int(part, 0) for part in text.replace(" ", "").split(",") if part)
    except ValueError:
        parser.error(f"--dump-scatter takes a comma-separated list of addresses, got {text!r}")


def _hunt_asked(args):
    return any(value is not None for value in (args.hunt_nature, args.hunt_iv, args.hunt_cap,
                                               args.hunt_species, args.hunt_level,
                                               args.ram_script_map_group, args.ram_script_map_num,
                                               args.ram_script_object))


def _event_definition(parser, args):
    """-> the event Pokemon card for --event-pokemon NAME, made now so a bad name fails here."""
    if args.event_pokemon is None:
        return None
    if args.gift != wonder_card_events.GIFT_EVENT_POKEMON:
        parser.error(f"--event-pokemon belongs to --gift {wonder_card_events.GIFT_EVENT_POKEMON}")
    from pokeldn.pokemon import SERVICE, BuilderError
    try:
        pk3, summary = SERVICE.event(args.event_pokemon, configmod.LANGUAGES.get(args.language, 0))
    except BuilderError as exc:
        parser.error(str(exc))
    print(f"event Pokemon: {summary}")
    return wonder_card_events.build_event_pokemon_gift(pk3, name=args.event_pokemon)


def _hunt_definition(parser, args):
    """-> the card the command line asked for, composed, or None to send the registered one.
    The cost is printed before anything is on the air [native_script.search_cost]."""
    if not _hunt_asked(args):
        return None
    hunts = (wonder_card_events.GIFT_RNG_MON_HUNT, wonder_card_events.GIFT_RNG_MON_HUNT_FAR,
             wonder_card_events.GIFT_RNG_MON_HUNT_BOTH, wonder_card_events.GIFT_RNG_MON_HUNT_LOG)
    if args.gift not in hunts:
        parser.error(f"--hunt-* belong to --gift {' or --gift '.join(hunts)}; "
                     f"--gift {args.gift} has no search to steer")
    try:
        criteria = native_script.MonCriteria(
            natures=native_script.parse_natures(args.hunt_nature),
            iv_minimums=native_script.parse_iv_minimums(args.hunt_iv))
        cap = (native_script.cap_for(criteria) if args.hunt_cap is None else args.hunt_cap)
        cost = native_script.search_cost(criteria, cap)
        # Composed here, so a search too slow or a stub too big to stage fails on the command line,
        # not when a console joins.
        compose = {
            wonder_card_events.GIFT_RNG_MON_HUNT_FAR: wonder_card_events.build_rng_mon_hunt_far_gift,
            wonder_card_events.GIFT_RNG_MON_HUNT_BOTH: wonder_card_events.build_rng_mon_hunt_both_gift,
            wonder_card_events.GIFT_RNG_MON_HUNT_LOG: wonder_card_events.build_rng_mon_hunt_log_gift,
        }.get(args.gift, wonder_card_events.build_rng_mon_hunt_gift)
        definition = compose(criteria, species=args.hunt_species, level=args.hunt_level,
                             cap=args.hunt_cap, max_freeze_frames=args.hunt_freeze_frames,
                             **_hunt_bind(args))
    except native_script.NativeScriptError as exc:
        parser.error(str(exc))
    print(f"hunting: {criteria.describe()} - 1 state in {1 / cost['probability']:,.0f}, "
          f"cap {cost['cap']:,}")
    print(f"  the overworld stops while it searches: about {cost['expected_seconds']:.1f} s "
          f"typically, {cost['worst_seconds']:.1f} s at the cap "
          f"(found {100 * cost['found_within_cap']:.1f}% of the time). ESTIMATED from the clock.")
    return definition


def build_run_config(parser, args):
    profile, ldn, role = host_cli.build_host_config(parser, args)
    emerald = args.version == "emerald" or args.expect_console == "emerald"
    if args.version in ("ruby", "sapphire"):
        parser.error("Ruby and Sapphire have no Mystery Gift menu, only the e-Reader's Mystery "
                     "Event (docs/rse.md)")
    save_session = args.save_backup or args.save_restore
    if emerald and args.save_restore_emerald:
        parser.error("--save-restore-emerald runs from FireRed or LeafGreen; under Emerald, --save-restore puts "
                     "a FireRed save back")
    if emerald and not args.gift_file and not save_session and (args.news is not None or args.buffer_script is not None
                                           or args.gift != wonder_card_events.GIFT_EVENT_POKEMON):
        parser.error("an Emerald console takes an Emerald --gift-file or --gift event-pokemon; the "
                     "other presets, news and console code are FireRed's (docs/rse.md, Mystery Gift)")
    try:
        if args.gift_file and emerald:
            from pokeldn import gifts
            from pokeldn.rse.gifts import EmeraldPayload
            payload = EmeraldPayload(gifts.load(args.gift_file, game="rse"), dump_file=args.dump_file)
        elif args.gift_file:
            from pokeldn import gifts
            from pokeldn.frlg.gift.file import FilePayload
            payload_prefixes = ("dump_", "create_mon_", "write_", "flash_", "scan_", "sum_",
                                "table_", "trace_", "call_", "chain_", "svc_", "resident", "hunt_")
            overrides = any(value != parser.get_default(key) for key, value in vars(args).items()
                            if key != "dump_file" and (key.startswith(payload_prefixes)
                            or key in ("questionnaire", "denied_message", "news_id")))
            if overrides or getattr(args, "_flag_id_explicit", False):
                parser.error("A gift file already defines its card, scripts and options; use it without payload overrides")
            payload = FilePayload(gifts.load(args.gift_file, game="frlg"), dump_file=args.dump_file)
        elif args.news is not None:
            if args.questionnaire is not None:
                parser.error(
                    "--questionnaire gates a Wonder Card session; the News server script has no "
                    "SVR_CHECK_QUESTIONNAIRE branch")
            if getattr(args, "_flag_id_explicit", False):
                parser.error("--flag-id belongs to a Wonder Card; Wonder News has no flagId")
            if _hunt_asked(args):
                parser.error(f"--hunt-* steer --gift {wonder_card_events.GIFT_RNG_MON_HUNT}; "
                             "Wonder News carries no field script")
            payload = configmod.WonderNewsPayload(
                news=args.news, news_id=args.news_id)
        elif args.buffer_script is None and args.dump_address is not None:
            parser.error("--dump-address needs --buffer-script memory-dump")
        elif args.buffer_script is None and args.dump_blocks != 1:
            parser.error("--dump-blocks needs --buffer-script memory-dump-multi")
        elif args.buffer_script is None and args.dump_scatter is not None:
            parser.error("--dump-scatter needs --buffer-script memory-dump-scatter")
        elif args.buffer_script is not None:
            if args.questionnaire is not None:
                parser.error(
                    "--questionnaire gates a Wonder Card session; the buffer script server "
                    "script has no SVR_CHECK_QUESTIONNAIRE branch")
            if getattr(args, "_flag_id_explicit", False):
                parser.error("--flag-id belongs to a Wonder Card; a buffer script has no flagId")
            if _hunt_asked(args):
                parser.error(f"--hunt-* steer --gift {wonder_card_events.GIFT_RNG_MON_HUNT}; "
                             "a buffer script runs in the Mystery Gift menu, not the overworld")
            if args.news_id is not None:
                parser.error("--news-id is only meaningful with --news")
            if args.write_text is not None and args.write_hex is not None:
                parser.error("--write-text and --write-hex are two ways to say the same thing")
            write_data = None
            if args.write_text is not None:
                write_data = args.write_text.encode("ascii", "strict")
            elif args.write_hex is not None:
                try:
                    write_data = bytes.fromhex(args.write_hex.replace(" ", ""))
                except ValueError:
                    parser.error("--write-hex takes hex digits")
            if write_data is not None and args.buffer_script != buffer_script.SAVE_WRITE:
                parser.error(f"--write-* belongs to --buffer-script {buffer_script.SAVE_WRITE}")
            if args.write_unsafe and args.buffer_script not in (
                    buffer_script.SAVE_WRITE, buffer_script.CREATE_MON,
                    buffer_script.CALL_CHAIN, buffer_script.FLASH_WRITE,
                    buffer_script.FLASH_PATCH, buffer_script.SLOOP_SVC,
                    buffer_script.INSTALL_RESIDENT, buffer_script.ROM_RESET_PROBE):
                parser.error(
                    f"--write-unsafe belongs to --buffer-script {buffer_script.SAVE_WRITE}, "
                    f"{buffer_script.CREATE_MON}, {buffer_script.CALL_CHAIN} and "
                    f"{buffer_script.FLASH_WRITE}, the four that write the console's memory")
            if args.rom_fold_n is not None and args.buffer_script != buffer_script.ROM_RESET_PROBE:
                parser.error(f"--rom-fold-n belongs to --buffer-script {buffer_script.ROM_RESET_PROBE}")
            if args.flash_sector is not None and args.buffer_script not in (
                    buffer_script.FLASH_WRITE, buffer_script.FLASH_READ):
                parser.error(
                    f"--flash-* belongs to --buffer-script {buffer_script.FLASH_WRITE}")
            if args.buffer_script != buffer_script.CREATE_MON \
                    and (args.create_mon_call is not None or args.create_mon_destination
                         or args.create_mon_append or args.create_mon_append_dry_run):
                parser.error(
                    f"--create-mon-* belongs to --buffer-script {buffer_script.CREATE_MON}")
            if args.buffer_script != buffer_script.MEMORY_SCAN and args.scan_word is not None:
                parser.error(f"--scan-* belongs to --buffer-script {buffer_script.MEMORY_SCAN}")
            sum_args = (args.sum_start, args.sum_end, args.sum_block, args.sum_budget,
                        args.sum_max_calls, args.sum_reference)
            if args.buffer_script != buffer_script.ROM_CHECKSUM \
                    and any(value is not None for value in sum_args):
                parser.error(f"--sum-* belongs to --buffer-script {buffer_script.ROM_CHECKSUM}")
            if args.buffer_script != buffer_script.TABLE_SCAN and args.table_delta is not None:
                parser.error(f"--table-* belongs to --buffer-script {buffer_script.TABLE_SCAN}")
            if args.buffer_script != buffer_script.RNG_TRACE \
                    and (args.trace_address is not None or args.trace_call):
                parser.error(f"--trace-* belongs to --buffer-script {buffer_script.RNG_TRACE}")
            if args.buffer_script != buffer_script.CALL \
                    and (args.call_address is not None or args.call_arg or args.call_watch):
                parser.error(f"--call-* belongs to --buffer-script {buffer_script.CALL}")
            if args.buffer_script != buffer_script.CALL_CHAIN and args.chain_step:
                parser.error(f"--chain-step belongs to --buffer-script {buffer_script.CALL_CHAIN}")
            if args.buffer_script != buffer_script.SLOOP_SVC and (
                    args.svc_number or args.svc_arg or args.svc_text is not None
                    or args.svc_hex is not None or args.svc_data_in != "none"):
                parser.error(f"--svc-* belongs to --buffer-script {buffer_script.SLOOP_SVC}")
            if args.svc_text is not None and args.svc_hex is not None:
                parser.error("--svc-text and --svc-hex are two ways to say the same thing")
            svc_data = (args.svc_text.encode("utf-8") if args.svc_text is not None
                        else bytes.fromhex(args.svc_hex.replace(" ", "")) if args.svc_hex
                        else b"")
            if args.buffer_script not in (buffer_script.INSTALL_RESIDENT, buffer_script.SAVE_WRITE) \
                    and (args.resident or args.resident_param):
                parser.error(f"--resident* belongs to --buffer-script {buffer_script.INSTALL_RESIDENT} "
                             f"or {buffer_script.SAVE_WRITE}")
            resident_params = []
            for item in args.resident_param or ():
                key, sep, value = item.partition("=")
                if not sep:
                    parser.error(f"--resident-param takes KEY=VALUE, got {item!r}")
                resident_params.append((key, int(value, 0)))
            write_resident = None
            if args.buffer_script == buffer_script.SAVE_WRITE and args.resident:
                # the hook kept in the save for MOM's loader (--gift resident-save)
                if write_data is not None:
                    parser.error("--resident is what save-write writes; drop --write-*")
                write_resident = (args.resident, tuple(resident_params))
                args.resident, resident_params = None, []
                args.dump_block = buffer_script.SAVE_BLOCK_2         # filler_B20
                args.dump_offset = native_script.SAVE_PAYLOAD_OFFSET
            chain_steps = tuple(buffer_script.parse_chain_step(step)
                                for step in (args.chain_step or ()))
            if args.buffer_script != buffer_script.STRING_GATHER \
                    and args.gather_address is not None:
                parser.error(
                    f"--gather-* belongs to --buffer-script {buffer_script.STRING_GATHER}")
            payload = configmod.BufferScriptPayload(
                script=args.buffer_script, dump_address=args.dump_address,
                dump_block=args.dump_block, dump_offset=args.dump_offset,
                dump_size=args.dump_size, dump_blocks=args.dump_blocks,
                dump_addresses=_scatter_addresses(parser, args.dump_scatter),
                dump_file=args.dump_file,
                write_data=write_data, write_resident=write_resident,
                write_unsafe=args.write_unsafe,
                flash_sector=args.flash_sector, flash_fill_base=args.flash_fill_base,
                flash_fill_step=args.flash_fill_step, flash_words=args.flash_words,
                flash_footer=args.flash_footer, flash_id=args.flash_id,
                flash_counter=args.flash_counter, flash_derive=args.flash_derive,
                flash_counter_bias=args.flash_counter_bias,
                rom_fold_n=args.rom_fold_n, rom_fill_base=args.rom_fill_base,
                flash_position=args.flash_position,
                flash_read_offset=args.flash_read_offset,
                flash_patch_offset=args.flash_patch_offset,
                flash_patch_data=(bytes.fromhex(args.flash_patch_hex.replace(' ', ''))
                                  if args.flash_patch_hex else None),
                scan_word=args.scan_word, scan_start=args.scan_start,
                scan_end=args.scan_end, scan_blocks=args.scan_blocks,
                scan_max_calls=args.scan_max_calls,
                table_delta=args.table_delta, table_runlen=args.table_runlen,
                table_start=args.table_start, table_end=args.table_end,
                table_blocks=args.table_blocks, table_max_calls=args.table_max_calls,
                sum_start=(buffer_script.SCAN_ROM_START if args.sum_start is None
                           else args.sum_start),
                sum_end=buffer_script.SCAN_ROM_END if args.sum_end is None else args.sum_end,
                sum_block=(buffer_script.ROM_CHECKSUM_DEFAULT_BLOCK if args.sum_block is None
                           else args.sum_block),
                sum_budget=(buffer_script.ROM_CHECKSUM_DEFAULT_BUDGET if args.sum_budget is None
                            else args.sum_budget),
                sum_max_calls=args.sum_max_calls, sum_reference=args.sum_reference,
                trace_address=args.trace_address, trace_call=args.trace_call,
                trace_samples=args.trace_samples,
                call_address=args.call_address, call_args=tuple(args.call_arg or ()),
                call_watch=args.call_watch, chain_steps=chain_steps,
                svc_numbers=tuple(args.svc_number or ()), svc_args=tuple(args.svc_arg or ()),
                svc_data=svc_data, svc_bkpt=args.svc_bkpt,
                resident_name=args.resident, resident_params=tuple(resident_params),
                svc_data_in={"none": 0, "r0": 1, "r1": 2}[args.svc_data_in],
                gather_address=args.gather_address, gather_count=args.gather_count,
                gather_stride=args.gather_stride, gather_maxlen=args.gather_maxlen,
                create_mon_call=args.create_mon_call,
                create_mon_species=args.create_mon_species,
                create_mon_level=args.create_mon_level,
                create_mon_fixed_iv=args.create_mon_iv,
                create_mon_personality=args.create_mon_personality,
                create_mon_ot_id_type=args.create_mon_ot_id_type,
                create_mon_ot_id=args.create_mon_ot_id,
                create_mon_destination=args.create_mon_destination,
                create_mon_append=args.create_mon_append,
                create_mon_append_dry_run=args.create_mon_append_dry_run)
        else:
            if args.news_id is not None:
                parser.error("--news-id is only meaningful with --news")
            phrase = (None if args.questionnaire is None
                      else easychat.parse_phrase(args.questionnaire))
            definition = _event_definition(parser, args) or _hunt_definition(parser, args)
            if emerald and not save_session:
                if phrase is not None or args.denied_message is not None:
                    parser.error("--questionnaire gates a FireRed session; an Emerald session sends "
                                 "no questionnaire check")
                from pokeldn.rse.gifts import EmeraldPayload
                payload = EmeraldPayload.composed(
                    definition or gift_registry.GIFT_REGISTRY.entry(args.gift).definition,
                    name=args.event_pokemon or wonder_card_events.DEFAULT_EVENT_POKEMON,
                    flag_id=gift_registry.resolve_flag_id(args), dump_file=args.dump_file)
            else:
                payload = configmod.MysteryGiftPayload(
                    gift=args.gift, flag_id=gift_registry.resolve_flag_id(args),
                    questionnaire=phrase, denied_message=args.denied_message, definition=definition)
        return configmod.MysteryGiftRunConfig(
            profile=profile, ldn=ldn, role=role,
            payload=payload, expect_console=args.expect_console,
            console_build=args.console_build, console_version=args.version,
            trust_pia=args.trust_pia,
            client_ready_idle_frames=args.client_ready_idle_frames,
            inter_block_gap_frames=args.inter_block_gap_frames,
            block_repeat=args.block_repeat,
            ram_script_block_repeat=args.ram_script_block_repeat,
            end_on_success=args.end_on_success,
            idle_timeout_seconds=args.idle_timeout,
            attempt_log_dir=args.attempt_log_dir,
            game_data_log=args.game_data_log)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


def _save_to_board(parser, args, config, plan):
    """Stores the gift on the board as a portable beacon that answers each console's join itself
    (docs/hardware_esp32.md, Portable beacon)."""
    from pokeldn.frlg.gift import portable
    from pokeldn.host_support import resolve_keys
    from pokeldn.ldn import api, esp32, esp32_wlan
    from pokeldn.app import screen
    try:
        app = portable.application(config, plan)
        title, line, species = app._screen_card()
        display = [*screen.gift_payloads(title, line, species=species),
                   esp32.display_show_payload("gifted", screen.GIFTED_HOLD_S, "", screen.ascii_text(line))]
        image = portable.build(config, plan, api.load_keys(resolve_keys(config.ldn.keys_path)),
                               display=display)
    except (OSError, ValueError, KeyError) as exc:
        print(f"--save-to-board: {exc}", file=sys.stderr)
        return 1
    radio = esp32_wlan.use_from_environment(log=print)
    if radio is None:
        print("--save-to-board needs the ESP32 board: POKELDN_RADIO=esp32:auto", file=sys.stderr)
        return 1
    try:
        if esp32.firmware_version(esp32_wlan.board_info(radio)) < esp32.BEACON_HOST_FIRMWARE:
            print("the board's firmware hosts no FireRed or LeafGreen gift; install radio firmware "
                  f"{'.'.join(map(str, esp32.BEACON_HOST_FIRMWARE))} or later from the Board page",
                  file=sys.stderr)
            return 1
        state = radio.store_beacon(image)
    except (OSError, RuntimeError, esp32.RadioError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"saved on the board: {state.length} bytes. Unplug it and power it from any USB charger; "
          "3 s after power-up it hosts the gift for every console that joins, until a computer "
          "opens it.")
    return 0


def _save_session(parser, args, config):
    if args.export_gift:
        parser.error("--export-gift saves a gift; a save session sends none")
    if args.save_restore_emerald:
        from pokeldn.frlg.save import sav
        try:
            with open(args.save_restore_emerald, "rb") as handle:
                sav.emerald_first(handle.read())
        except (OSError, sav.SaveError) as exc:
            parser.error(f"--save-restore-emerald: {exc}")
    if args.save_restore:
        from pokeldn.frlg.save import sav
        try:
            with open(args.save_restore, "rb") as handle:
                summary = sav.describe(handle.read())
        except (OSError, sav.SaveError) as exc:
            parser.error(f"--save-restore: {exc}")
        if not summary.sound:
            parser.error("--save-restore: the save has no whole copy of a game in it")
    app = SaveTransferHostApplication(
        config, backup=args.save_backup, restore=args.save_restore or args.save_restore_emerald,
        emerald=bool(args.save_restore_emerald),
        resume_dir=args.save_resume_dir, transport_factory=host_cli.transport_factory(parser, args),
        log=trade_runtime.ConsoleLog(args.verbose))
    app.run()
    if app.interrupted:
        return 130
    if app.idle_timed_out:
        return 124
    return 0 if app.delivery_succeeded else 1


def _bad_apple_session(parser, args, config):
    from pokeldn.frlg.gift import bad_apple_transfer
    if args.export_gift or args.save_to_board:
        parser.error("--bad-apple streams to a live console; it sends no static gift")
    try:
        if args.bad_apple in bad_apple_transfer.BUNDLED:
            payload = bad_apple_transfer.bundled_payload(args.bad_apple)
        else:
            with open(args.bad_apple, "rb") as handle:
                payload = handle.read()
        bad_apple_transfer.payload_blocks(payload)
    except (OSError, ValueError) as exc:
        parser.error(f"--bad-apple: {exc}")
    app = BadAppleHostApplication(
        config, payload=payload,
        transport_factory=host_cli.transport_factory(parser, args),
        log=trade_runtime.ConsoleLog(args.verbose))
    if args.trigger:
        app.place = args.trigger
    app.run()
    if app.interrupted:
        return 130
    if app.idle_timed_out:
        return 124
    return 0 if app.delivery_succeeded else 1


def _kanto3d_session(parser, args, config):
    from pokeldn.frlg.gift import kanto3d_transfer
    if args.export_gift or args.save_to_board:
        parser.error("--kanto3d streams to a live console; it sends no static gift")
    try:
        if args.kanto3d == "default":
            payload = kanto3d_transfer.bundled_payload("default")
        else:
            with open(args.kanto3d, "rb") as handle:
                payload = handle.read()
        kanto3d_transfer.payload_blocks(payload)
    except (OSError, ValueError) as exc:
        parser.error(f"--kanto3d: {exc}")
    app = Kanto3DHostApplication(
        config, payload=payload,
        transport_factory=host_cli.transport_factory(parser, args),
        log=trade_runtime.ConsoleLog(args.verbose))
    if args.trigger:
        app.place = args.trigger
    app.run()
    if app.interrupted:
        return 130
    if app.idle_timed_out:
        return 124
    return 0 if app.delivery_succeeded else 1


def _roamers_session(parser, args, config):
    from pokeldn.frlg.gift import roamers_transfer
    if args.export_gift or args.save_to_board:
        parser.error("--roamers streams to a live console; it sends no static gift")
    try:
        payload = roamers_transfer.bundled_payload()
    except (OSError, ValueError) as exc:
        parser.error(f"--roamers: {exc}")
    app = RoamersHostApplication(
        config, payload=payload,
        transport_factory=host_cli.transport_factory(parser, args),
        log=trade_runtime.ConsoleLog(args.verbose))
    if args.trigger:
        app.place = args.trigger
    app.run()
    if app.interrupted:
        return 130
    if app.idle_timed_out:
        return 124
    return 0 if app.delivery_succeeded else 1


def _minecraft_session(parser, args, config):
    from pokeldn.frlg.gift import minecraft_transfer
    if args.export_gift or args.save_to_board:
        parser.error("--minecraft streams to a live console; it sends no static gift")
    try:
        payload = minecraft_transfer.bundled_payload()
    except (OSError, ValueError) as exc:
        parser.error(f"--minecraft: {exc}")
    app = MinecraftHostApplication(
        config, payload=payload,
        transport_factory=host_cli.transport_factory(parser, args),
        log=trade_runtime.ConsoleLog(args.verbose))
    if args.trigger:
        app.place = args.trigger
    app.run()
    if app.interrupted:
        return 130
    if app.idle_timed_out:
        return 124
    return 0 if app.delivery_succeeded else 1


def _doom_session(parser, args, config):
    from pokeldn.frlg.gift import doom_transfer
    if args.export_gift or args.save_to_board:
        parser.error("--doom streams to a live console; it sends no static gift")
    try:
        image = doom_transfer.stored_image(doom_transfer.without_save_access(doom_transfer.bundled_doom()))
    except (OSError, ValueError) as exc:
        parser.error(f"--doom: {exc}")
    app = DoomHostApplication(
        config, image=image,
        transport_factory=host_cli.transport_factory(parser, args),
        log=trade_runtime.ConsoleLog(args.verbose))
    if args.trigger:
        app.place = args.trigger
    app.run()
    if app.interrupted:
        return 130
    if app.idle_timed_out:
        return 124
    return 0 if app.delivery_succeeded else 1


def _linux_session(parser, args, config):
    from pokeldn.frlg.gift import linux_transfer
    if args.export_gift or args.save_to_board:
        parser.error("--linux streams to a live console; it sends no static gift")
    try:
        image = linux_transfer.bundled_linux()
    except (OSError, ValueError) as exc:
        parser.error(f"--linux: {exc}")
    app = LinuxHostApplication(
        config, image=image,
        transport_factory=host_cli.transport_factory(parser, args),
        log=trade_runtime.ConsoleLog(args.verbose))
    if args.trigger:
        app.place = args.trigger
    app.run()
    if app.interrupted:
        return 130
    if app.idle_timed_out:
        return 124
    return 0 if app.delivery_succeeded else 1


def _rom_session(parser, args, config):
    import json
    from pokeldn.frlg.gift import rom_transfer
    if args.export_gift or args.save_to_board:
        parser.error("--rom-transfer writes a ROM; it sends no gift")
    try:
        with open(args.rom_transfer, "rb") as handle:
            image = handle.read()
        base = None
        if args.rom_base == "none":
            base = b""
        elif args.rom_base:
            with open(args.rom_base, "rb") as handle:
                base = handle.read()
        rom_transfer.blocks_of(image)
        live = rom_transfer.live_blocks(args.rom_live)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(f"--rom-transfer: {exc}")
    app = RomTransferHostApplication(
        config, image=image, live=live, back=None if args.rom_live else rom_transfer.return_blocks(),
        boot=not args.rom_no_boot, base=base,
        patch_librfu=not args.rom_homebrew,
        transport_factory=host_cli.transport_factory(parser, args),
        log=trade_runtime.ConsoleLog(args.verbose))
    app.run()
    if app.interrupted:
        return 130
    if app.idle_timed_out:
        return 124
    return 0 if app.delivery_succeeded else 1


def main(argv=None):
    try:
        file_config, shared_path, local_path = \
            host_cli.load_host_file_config_from_argv(argv)
    except (ValueError, SystemExit) as exc:
        print(f"bin/frlg_mg_host.py: error: {exc}", file=sys.stderr)
        return 2
    parser = build_parser(
        file_config, shared_path=shared_path, local_path=local_path)
    args = parser.parse_args(argv)
    runs_session = (
        args.bad_apple or args.kanto3d or args.roamers or args.minecraft or args.doom or args.linux or args.rom_transfer
        or args.save_backup or args.save_restore or args.save_restore_emerald or not (args.export_gift or args.save_to_board)
    )
    if args.verbose and runs_session and not args.over_ip and not args.print_effective_config:
        parser.error("--verbose is unavailable in live mode; use --capture")
    if args.print_effective_config:
        host_cli.build_host_config(parser, args)
        print(host_cli.format_effective_config(args), end="")
        return 0
    if not args.live and not args.export_gift:
        parser.error("hosting only supports live mode; omit --no-live")
    if args.save_resume_dir and not args.save_backup:
        parser.error("--save-resume-dir goes with --save-backup")
    if (args.rom_live or args.rom_no_boot or args.rom_base or args.rom_homebrew) and not args.rom_transfer:
        parser.error("--rom-live, --rom-base, --rom-no-boot and --rom-homebrew go with --rom-transfer")
    placed = args.trigger not in (None, places.PERSON)
    if placed and (args.news is not None or args.buffer_script is not None or args.rom_transfer or args.save_backup
                   or args.save_restore or args.save_restore_emerald or args.export_gift or args.save_to_board):
        parser.error("--trigger goes with a gift someone hands over, sent from here")
    if placed and (args.version == "emerald" or args.expect_console == "emerald"):
        parser.error("--trigger knows the house of FireRed and LeafGreen only")
    config = build_run_config(parser, args)
    if args.bad_apple:
        return _bad_apple_session(parser, args, config)
    if args.kanto3d:
        return _kanto3d_session(parser, args, config)
    if args.roamers:
        return _roamers_session(parser, args, config)
    if args.minecraft:
        return _minecraft_session(parser, args, config)
    if args.doom:
        return _doom_session(parser, args, config)
    if args.linux:
        return _linux_session(parser, args, config)
    if args.rom_transfer:
        return _rom_session(parser, args, config)
    if args.save_backup or args.save_restore or args.save_restore_emerald:
        if args.save_to_board:
            parser.error("--save-to-board keeps a gift; a save session sends none")
        return _save_session(parser, args, config)
    try:
        plan = configmod.plan_builds(config.payload, config.console_build, config.console_version)
    except ValueError as exc:
        parser.error(str(exc))
    if args.save_to_board:
        if args.export_gift:
            parser.error("--save-to-board and --export-gift are two different ends; pick one")
        return _save_to_board(parser, args, config, plan)
    if args.export_gift:
        from pokeldn import gifts
        from pokeldn.frlg.gift.file import from_payload
        try:
            gift = from_payload(config.payload, console_build=config.console_build,
                                version=config.console_version)
            gifts.save(args.export_gift, gift,
                       build=None if config.console_build == "auto" else config.console_build)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(f"Saved {args.export_gift}: {gift.summary}")
        return 0
    distribution = None
    if args.make_artifact and plan.distribution.is_news:
        parser.error("--make-artifact disassembles a delivery RAM script; Wonder News has none")
    if args.make_artifact and plan.distribution.buffer_code is not None:
        parser.error(
            "--make-artifact disassembles a delivery RAM script; a buffer script has none")
    if args.make_artifact:
        if plan.per_build is not None and plan.build is None:
            parser.error("--make-artifact describes one cartridge's bytes and these differ by "
                         "build; name it with --console-build")
        distribution = plan.distribution
        # --hunt-* composes its own definition; the registry holds the default one.
        definition = (config.payload.definition or
                      (gift_registry.GIFT_REGISTRY.entry(args.gift).definition if not args.gift_file else None))
        try:
            artifact_path = gift_artifact.write_artifact(
                args.artifact_dir, gift=args.gift, flag_id=config.payload.flag_id,
                distribution=distribution, definition=definition)
        except OSError as exc:
            parser.error(f"could not write --artifact-dir {args.artifact_dir!r}: {exc}")
        print(f"wrote Mystery Gift artifact: {artifact_path}")
    factory = host_cli.transport_factory(parser, args)
    application = (WonderNewsHostApplication if plan.distribution.is_news
                   else BufferScriptHostApplication if plan.distribution.buffer_code is not None
                   else MysteryGiftHostApplication)
    app = application(
        config, plan=plan, transport_factory=factory,
        log=trade_runtime.ConsoleLog(args.verbose))
    if args.trigger:
        app.place = args.trigger
    app.run()
    if app.interrupted:
        return 130
    if app.idle_timed_out:
        return 124
    return 0 if app.delivery_succeeded else 1


if __name__ == "__main__":
    sys.exit(main())
