"""A cartridge image in mGBA, driven from Python: pad, memory, save states, pictures. For offline runs
of code sent to the game. Needs clang and Homebrew's libmgba (`brew install mgba`); no window, no sound.

    gba = Gba("FireRed_e.gba", "copy_of.sav")
    gba.run(600); gba.run(8, A); gba.png("out.png")

mGBA is not the Switch's wrapper: no `swi 0x48` and up, no wrapper timing; Gba.rom_writes() adds `swi 0x48` and
`0x56`, which write 4 KiB of the ROM copy or a sector of the save [docs/frlg_rom.md]. Without it a SAVE in the game
goes nowhere. The save file is loaded as a temporary copy and never written.
"""

import atexit
import ctypes
import pathlib
import shutil
import struct
import subprocess
import tempfile
import zlib

A, B, SELECT, START, RIGHT, LEFT, UP, DOWN, R, L = (1 << i for i in range(10))
WIDTH, HEIGHT = 240, 160

SHIM = r"""
#include <mgba/core/core.h>
#include <mgba/core/log.h>
#include <mgba/core/timing.h>
#include <mgba-util/vfs.h>
#include <mgba/internal/arm/arm.h>
#include <mgba/internal/gba/gba.h>
#include <fcntl.h>
static void quiet(struct mLogger *l, int c, enum mLogLevel v, const char *f, va_list a) {}
static struct mLogger logger = {.log = quiet};
struct mCore *gba_open(const char *rom, const char *save, color_t *video) {
    mLogSetDefaultLogger(&logger);
    struct mCore *c = mCoreFind(rom);
    if (!c || !c->init(c)) return 0;
    mCoreInitConfig(c, 0);
    c->setVideoBuffer(c, video, 240);
    if (!mCoreLoadFile(c, rom)) return 0;
    if (save) {
        struct VFile *f = VFileOpen(save, O_RDONLY);
        if (!f || !c->loadTemporarySave(c, f)) return 0;
    }
    c->reset(c);
    return c;
}
void gba_run(struct mCore *c, int frames, unsigned keys) { c->setKeys(c, keys); while (frames--) c->runFrame(c); }
void gba_steps(struct mCore *c, int n) { while (n--) c->step(c); }
void gba_cycles(struct mCore *c, unsigned n) {
    struct mTiming *t = &((struct GBA *)c->board)->timing;
    uint32_t from = mTimingCurrentTime(t);
    while (mTimingCurrentTime(t) - from < n) c->step(c);
}
/* Until the next instruction is one of `n` addresses: which, or -1 after `max` steps. */
int gba_until(struct mCore *c, const unsigned *at, int n, int max) {
    while (max--) {
        int pc = 0, cpsr = 0;
        c->step(c);
        c->readRegister(c, "pc", &pc);
        c->readRegister(c, "cpsr", &cpsr);
        unsigned here = (unsigned)pc - (cpsr & 32 ? 2 : 4);
        for (int i = 0; i < n; i++) if (here == (at[i] & ~1u)) return i;
    }
    return -1;
}
unsigned gba_read(struct mCore *c, unsigned a) { return c->busRead8(c, a); }
void gba_write8(struct mCore *c, unsigned a, unsigned v) { c->rawWrite8(c, a, -1, v); }
void gba_write16(struct mCore *c, unsigned a, unsigned v) { c->busWrite16(c, a, v); }
void *gba_block(struct mCore *c, unsigned a, size_t *n) { return mCoreGetMemoryBlock(c, a, n); }
int gba_reg(struct mCore *c, const char *name) { int v = 0; c->readRegister(c, name, &v); return v; }
size_t gba_state_size(struct mCore *c) { return c->stateSize(c); }
int gba_save(struct mCore *c, void *s) { return c->saveState(c, s); }
int gba_load(struct mCore *c, const void *s) { return c->loadState(c, s); }
static void (*bios_swi16)(struct ARMCore *, int);
static struct mCore *writable;
static int rom_writes;
static void swi16(struct ARMCore *cpu, int number) {
    unsigned block = (unsigned)cpu->gprs[0] - 0xFA000, from = cpu->gprs[1];
    if (number != 0x48 && number != 0x56) { bios_swi16(cpu, number); return; }
    unsigned sector = cpu->gprs[0];
    if (sector >= 32 && block >= 0x1000) return;
    size_t size;
    unsigned char *to = mCoreGetMemoryBlock(writable, 0x08000000, &size);
    if (sector < 32) {                  /* the save, from its start: a memory block is the bank in use */
        struct GBASavedata *save = &((struct GBA *)writable->board)->memory.savedata;
        if (save->type != SAVEDATA_FLASH1M) return;
        to = save->data, block = sector;
    }
    for (int i = 0; i < 0x1000; i++) to[block * 0x1000 + i] = writable->rawRead8(writable, from + i, -1);
    if (number == 0x56) to[block * 0x1000 + 0xFF8] = 0xFF;
    rom_writes += sector >= 32;
}
void gba_rom_writes(struct mCore *c) {
    struct ARMCore *cpu = c->cpu;
    if (cpu->irqh.swi16 != swi16) bios_swi16 = cpu->irqh.swi16;
    cpu->irqh.swi16 = swi16;
    writable = c;
}
int gba_rom_written(void) { return rom_writes; }
void gba_close(struct mCore *c) { c->deinit(c); }
"""


def _library():
    prefix = pathlib.Path(shutil.which("mgba") or "/opt/homebrew/bin/mgba").parent.parent
    folder = pathlib.Path(tempfile.mkdtemp(prefix="mgba_run_"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    (folder / "shim.c").write_text(SHIM, encoding="utf-8")
    subprocess.run(["clang", "-O2", "-shared", "-w", "-o", str(folder / "shim.dylib"), str(folder / "shim.c"),
                    f"-I{prefix}/include", f"-L{prefix}/lib", "-lmgba", f"-Wl,-rpath,{prefix}/lib"], check=True)
    lib = ctypes.CDLL(str(folder / "shim.dylib"))
    lib.gba_open.restype = lib.gba_block.restype = ctypes.c_void_p
    lib.gba_state_size.restype = ctypes.c_size_t
    for name in ("run", "steps", "cycles", "until", "read", "write8", "write16", "block", "reg", "state_size", "save", "load", "close",
                 "rom_writes"):
        getattr(lib, "gba_" + name).argtypes = [ctypes.c_void_p] + {
            "run": [ctypes.c_int, ctypes.c_uint], "steps": [ctypes.c_int], "cycles": [ctypes.c_uint],
            "until": [ctypes.c_void_p, ctypes.c_int, ctypes.c_int], "read": [ctypes.c_uint],
            "write8": [ctypes.c_uint] * 2, "write16": [ctypes.c_uint] * 2,
            "block": [ctypes.c_uint, ctypes.c_void_p], "reg": [ctypes.c_char_p],
            "save": [ctypes.c_void_p], "load": [ctypes.c_char_p]}.get(name, [])
    return lib


class Gba:
    _lib = None

    def __init__(self, rom, save=None):
        Gba._lib = Gba._lib or _library()
        self.video = (ctypes.c_uint32 * (WIDTH * HEIGHT))()
        self.core = self._lib.gba_open(str(rom).encode(), str(save).encode() if save else None, self.video)
        if not self.core:
            raise RuntimeError(f"mGBA could not open {rom}")

    def rom_writes(self):
        """From now on `swi 0x48` writes the ROM copy and the save (in memory), as the Switch's wrapper has it. One Gba at
        a time."""
        self._lib.gba_rom_writes(self.core)

    def run(self, frames=1, keys=0):
        self._lib.gba_run(self.core, frames, keys)

    def cycles(self, count):
        """Run for `count` cycles, to the end of an instruction: to sample where the time goes."""
        self._lib.gba_cycles(self.core, count)

    def until(self, *addresses, steps=4_000_000):
        """Run until the next instruction is one of `addresses`; its index, or -1."""
        return self._lib.gba_until(self.core, (ctypes.c_uint * len(addresses))(*addresses), len(addresses), steps)

    def reg(self, name):
        return self._lib.gba_reg(self.core, name.encode()) & 0xFFFFFFFF

    def _at(self, address):
        return self._lib.gba_block(self.core, address, ctypes.byref(ctypes.c_size_t()))

    def read(self, address, size):
        if address >> 24 in (2, 3, 5, 6, 7, 8, 9):
            return ctypes.string_at(self._at(address), size)
        return bytes(self._lib.gba_read(self.core, address + i) & 255 for i in range(size))

    def write(self, address, data):
        if address >> 24 in (2, 3, 8, 9):
            ctypes.memmove(self._at(address), bytes(data), len(data))
            return
        for i in range(0, len(data), 2):
            self._lib.gba_write16(self.core, address + i, data[i] | data[i + 1] << 8)

    def u8(self, address):
        return self.read(address, 1)[0]

    def u16(self, address):
        return struct.unpack("<H", self.read(address, 2))[0]

    def u32(self, address):
        return struct.unpack("<I", self.read(address, 4))[0]

    def save(self):
        state = ctypes.create_string_buffer(self._lib.gba_state_size(self.core))
        self._lib.gba_save(self.core, state)
        return state.raw

    def load(self, state):
        self._lib.gba_load(self.core, state)

    def rgb(self):
        out = bytearray(WIDTH * HEIGHT * 3)
        raw = bytes(self.video)
        out[0::3], out[1::3], out[2::3] = raw[0::4], raw[1::4], raw[2::4]
        return bytes(out)

    def png(self, path, scale=1):
        write_png(path, [self.rgb()], 1, scale)


def write_png(path, pictures, columns=1, scale=1):
    """`pictures` (each from Gba.rgb) on one sheet, `columns` wide."""
    pictures = list(pictures) + [bytes(WIDTH * HEIGHT * 3)] * (-len(pictures) % columns)
    rows = []
    for at in range(0, len(pictures), columns):
        for y in range(HEIGHT):
            line = b"".join(p[y * WIDTH * 3:(y + 1) * WIDTH * 3] for p in pictures[at:at + columns])
            if scale > 1:
                line = b"".join(line[i:i + 3] * scale for i in range(0, len(line), 3))
            rows += [b"\0" + line] * scale
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    head = struct.pack(">IIBBBBB", WIDTH * columns * scale, len(rows), 8, 2, 0, 0, 0)
    pathlib.Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head)
                                   + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))
