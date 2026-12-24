"""The board's screen drawn in Python: a frame-for-frame mirror of firmware/esp32/main/scene.c and
screen.c, so the app shows what the OLED shows. docs/hardware_esp32.md, The screen.
"""
from functools import lru_cache
from pathlib import Path

W, H = 128, 64
LIT_RGB, DARK_RGB = 0x47AEFA, 0x0B0B0D   # screen.h SCREEN_LIT_RGB and SCREEN_DARK_RGB
IDLE, JOINING, JOINED, HOSTING, SNIFFING = range(5)
ON, DIM, OFF = range(3)
OP_SHOW, OP_SPRITE, OP_LOBBY, OP_JOINED = range(4)
AUTO, TRADE, TRADED, GIFT, GIFTED, ARRIVED, SHOWS, LOBBY = range(8)
OURS, THEIRS, GIFT_SLOT, SLOTS = range(4)
SPRITE_W = SPRITE_H = 64
SMALL_X, SMALL_Y, SMALL_W, SMALL_H = 30, 24, 72, 40
TEXT_MAX = 22
DOTS = 24
DOT_MS, DOT_GAP_MS, LEAVE_MS, REVEAL_MS, RECEIVED_MS = 900, 70, 2100, 1600, 10000
LAND_MS, DATA_MS, WOBBLE_MS = 600, 1000, 900
(SOUND_NONE, SOUND_LINKED, SOUND_RECALL, SOUND_SEND, SOUND_DATA, SOUND_ARRIVE, SOUND_WOBBLE, SOUND_OPEN,
 SOUND_RECEIVED, SOUND_DELIVERED) = range(10)
DIM_MS, OFF_MS, ORBIT_MS = 60000, 600000, 60000
U32 = 0xFFFFFFFF
ORBIT = ((-1, -1), (1, -1), (1, 1), (-1, 1))
SPOTS = ((4, 40), (98, 14), (2, 72), (100, 80), (56, 2), (40, 96))

# screen.c FONT: ASCII 0x20..0x7e, five columns each, bit 0 at the top.
FONT = bytes.fromhex(
    "000000000000005f00000007000700147f147f14242a7f2a12231308646236495522500005030000001c224100"
    "0041221c0014083e081408083e080800503000000808080808006060000020100804023e5149453e00427f4000"
    "42615149462141454b311814127f1027454545393c4a49493001710905033649494936064949291e0036360000"
    "00563600000814224100141414141400412214080201510906324979413e7e1111117e7f494949363e41414122"
    "7f4141221c7f494949417f090909013e4149497a7f0808087f00417f41002040413f017f081422417f40404040"
    "7f020c027f7f0408107f3e4141413e7f090909063e4151215e7f09192946464949493101017f01013f4040403f"
    "1f2040201f3f4038403f631408146307087008076151494543007f41410002040810200041417f000402010204"
    "4040404040000102040020545454787f484444383844444420384444487f3854545418087e0901020c5252523e"
    "7f0804047800447d40002040443d007f1028440000417f40007c041804787c0804047838444444387c14141408"
    "081414187c7c080404084854545420043f4440203c4040207c1c2040201c3c4030403c44281028440c5050503c"
    "4464544c44000836410000007f000000413608001008081008"
)

ROW = (1 << W) - 1
WINDOW = (1 << SMALL_W) - 1


def _version_text() -> str:
    try:
        return (Path(__file__).resolve().parents[2] / "firmware/esp32/version.txt").read_text(encoding="ascii").strip()
    except OSError:
        return "unknown"


def _cdiv(a: int, b: int) -> int:
    """C's division: towards zero."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _i16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


# ---- screen.c ----

BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
# TONES[level][y & 3]: the row's pixels fb_tone lights.
TONES = tuple(tuple(sum(1 << x for x in range(W) if level > row[x & 3]) for row in BAYER) for level in range(17))
QUARTER = (0, 3, 6, 9, 12, 16, 19, 22, 25, 28, 31, 34, 37, 40, 43, 46, 49, 51, 54, 57, 60, 63, 65, 68, 71, 73,
           76, 78, 81, 83, 85, 88, 90, 92, 94, 96, 98, 100, 102, 104, 106, 107, 109, 111, 112, 113, 115, 116,
           117, 118, 120, 121, 122, 122, 123, 124, 125, 125, 126, 126, 126, 127, 127, 127, 127)


def _tone(level: int, y: int) -> int:
    return TONES[0 if level < 0 else 16 if level > 16 else level][y & 3]


def _sin(a: int) -> int:
    a &= 255
    half = a & 127
    v = QUARTER[128 - half if half > 64 else half]
    return v if a < 128 else -v


def _glyph(c: int) -> bytes:
    g = (c - 0x20 if 0x20 <= c <= 0x7E else ord("?") - 0x20) * 5
    return FONT[g:g + 5]


@lru_cache(256)
def _text_rows(text: bytes) -> tuple[int, ...]:
    return tuple(sum(1 << 6 * i + col for i, c in enumerate(text) for col, bits in enumerate(_glyph(c)) if bits >> row & 1)
                 for row in range(7))


@lru_cache(64)
def _big_rows(text: bytes) -> tuple[int, ...]:
    rows = [0] * 14
    for i, c in enumerate(text):
        g = _glyph(c)
        for col in range(5):
            for row in range(7):
                p, down = g[col] >> row & 1, g[col] >> (row + 1) & 1
                up = g[col] >> (row - 1) & 1 if row else 0
                left = g[col - 1] >> row & 1 if col else 0
                right = g[col + 1] >> row & 1 if col < 4 else 0
                x = 12 * i + 2 * col
                rows[2 * row] |= (up if left == up and left != down and up != right else p) << x
                rows[2 * row] |= (right if up == right and up != left and right != down else p) << x + 1
                rows[2 * row + 1] |= (left if down == left and down != right and left != up else p) << x
                rows[2 * row + 1] |= (down if right == down and right != up and down != left else p) << x + 1
    return tuple(rows)


def _text_width(text: bytes) -> int:
    return 6 * len(text) - 1 if text else 0


@lru_cache(256)
def _disc(r: int, inner: int | None) -> tuple[int, ...]:
    """The rows -r..r of a disc, bit 0 at x = -r, without the pixels at x^2 + y^2 <= inner."""
    return tuple(sum(1 << x + r for x in range(-r, r + 1)
                     if x * x + y * y <= r * r + r and (inner is None or x * x + y * y > inner))
                 for y in range(-r, r + 1))


# ---- scene.c, the parts that keep no state ----

SWING = (-30, 26, -18)
CONSOLE = (".###.################.###.", "####.#..............#.####", "#..#.#..............#.##.#",
           "#..#.#..............#.#.##", "####.#..............#.##.#", "####.#..............#.####",
           "##.#.#..............#.####", "#.##.#..............#.####", "##.#.#..............#.#..#",
           "####.#..............#.#..#", "####.#..............#.####", "####.#..............#.####",
           "####.#..............#.####", ".###.################.###.")
CONSOLE_ROWS = tuple(sum(1 << x for x, c in enumerate(row) if c == "#") for row in CONSOLE)
STAR_ROWS = (0x08, 0x08, 0x7F, 0x3E, 0x1C, 0x36, 0x22)
AROUND = ((-2, 0), (2, 0), (0, -2), (0, 2))
TRADING = (b"trading", b"trading.", b"trading..", b"trading...")


def _part(t: int, start: int, length: int) -> int:
    return 0 if t <= start else 256 if t - start >= length else (t - start) * 256 // length


def _ease(k: int) -> int:
    return k * k * (768 - 2 * k) >> 16


def _lerp(a: int, b: int, k: int) -> int:
    return a + ((b - a) * k >> 8)


def _wobble(t: int) -> int:
    if t >= WOBBLE_MS:
        return 0
    return SWING[t * 3 // WOBBLE_MS] * _sin(t * 3 % WOBBLE_MS * 128 // WOBBLE_MS) >> 7


@lru_cache(512)
def _hash(i: int) -> int:
    i = ((i ^ 0x9E3779B9) * 2654435761) & U32
    i = ((i ^ i >> 15) * 2246822519) & U32
    return i ^ i >> 13


@lru_cache(256)
def _ball_rows(r: int, angle: int, opened: bool) -> tuple[tuple[int, int, int, int, int], ...]:
    """(y, lit and all of the top half, lit and all of the bottom one), bit 0 at x = -r."""
    c, sn = _sin(angle + 64), _sin(angle)
    band, knob, rim = (128 + r * 4, r * 40, r * 40 + 170) if r > 6 else (70, 150, 260)
    shine, shine_r = r // 2 + (r > 6), r // 4 if r > 6 else 0
    rows = []
    for y in range(-r, r + 1):
        lit, every = [0, 0], [0, 0]
        for x in range(-r, r + 1):
            dd = x * x + y * y
            if dd > r * r + r:
                continue
            u, v = x * c + y * sn, y * c - x * sn
            d = u * u + v * v
            if not opened and d <= rim * rim:
                on = d <= knob * knob
            elif -band < v < band:
                on = False
            elif dd >= r * r - r:
                on = True
            elif v < 0:
                on = (x + shine) ** 2 + (y + shine) ** 2 <= shine_r * shine_r + shine_r or (x + y) % 2 == 0
            else:
                on = x + y < r or (x + y) % 2 == 0
            bottom = v >= 0
            every[bottom] |= 1 << x + r
            lit[bottom] |= on << x + r
        rows.append((y, lit[0], every[0], lit[1], every[1]))
    return tuple(rows)


@lru_cache(32)
def _oval(rx: int, ry: int) -> tuple[tuple[int, int], ...]:
    """Each row's inner and outer pixels, bit 0 at x = -rx."""
    rows = []
    for y in range(-ry, ry + 1):
        d = [x * x * 64 // (rx * rx) + y * y * 64 // (ry * ry) for x in range(-rx, rx + 1)]
        rows.append((sum(1 << i for i, v in enumerate(d) if v <= 44), sum(1 << i for i, v in enumerate(d) if 44 < v <= 64)))
    return tuple(rows)


@lru_cache(64)
def _rays(x0, y0, w, h, cx, cy, phase, level, reach) -> tuple[int, ...]:
    rows = []
    for y in range(max(y0, 0), min(y0 + h, H)):
        dy, shades, row = y - cy, BAYER[y & 3], 0
        b = abs(dy)
        for x in range(max(x0, 0), min(x0 + w, W)):
            dx = x - cx
            a = abs(dx)
            if not a + b:
                continue
            turn = b * 64 // (a + b)
            if dy < 0:
                turn = -turn
            if dx < 0:
                turn = 128 - turn
            if (turn + phase) & 31 >= 15:
                continue
            if level - (a + b // 2 if a > b else b + a // 2) * level // reach > shades[x & 3]:
                row |= 1 << x
        rows.append(row)
    return tuple(rows)


class _Sprite:
    """A slot's sprite: its lit rows and its body's, bit 0 at the left."""

    def __init__(self, w: int = 0, h: int = 0, bits: bytes = b""):
        self.w, self.h = w, h
        stride = (w + 7) // 8
        self.bits = [sum(1 << x for x in range(w) if bits[y * stride + x // 8] >> (7 - x % 8) & 1) for y in range(h)]
        self.mask = self._body()
        self.half = self._halved()
        self.shapes: dict[int, list[int]] = {}

    def _body(self) -> list[int]:
        full = (1 << self.w) - 1
        edge = 1 | 1 << self.w - 1 if self.w else 0
        free = [~row & full for row in self.bits]
        out = [f if y in (0, self.h - 1) else f & edge for y, f in enumerate(free)]
        changed = True
        while changed:
            changed = False
            for y in (*range(self.h), *range(self.h - 1, -1, -1)):
                near = out[y] | (out[y - 1] if y else 0) | (out[y + 1] if y < self.h - 1 else 0)
                row = near & free[y]
                while (more := (row | row << 1 | row >> 1) & free[y]) != row:
                    row = more
                if row != out[y]:
                    out[y], changed = row, True
        body = [~row & full for row in out]
        wide = [(row | row << 1 | row >> 1) & full for row in body]
        return [wide[y] | (wide[y - 1] if y else 0) | (wide[y + 1] if y < self.h - 1 else 0) for y in range(self.h)]

    def _halved(self) -> tuple[list[int], list[int]]:
        lit, body = [], []
        for y in range(0, self.h, 2):
            pair, masks = self.bits[y:y + 2], self.mask[y:y + 2]
            lit.append(sum(1 << x for x in range((self.w + 1) // 2) if sum((r >> 2 * x & 3).bit_count() for r in pair) >= 2))
            body.append(sum(1 << x for x in range((self.w + 1) // 2) if any(r >> 2 * x & 3 for r in masks)))
        return lit, body

    def shape(self, size: int) -> list[int]:
        """The body at `size` 256ths of its size."""
        if size not in self.shapes:
            columns = [x * 256 // size for x in range(self.w * size // 256)]
            self.shapes[size] = [sum(1 << i for i, x in enumerate(columns) if self.mask[y * 256 // size] >> x & 1)
                                 for y in range(self.h * size // 256)]
        return self.shapes[size]


# Eight rows of a page: a byte's bits, each in the low bit of its own byte.
SPREAD = tuple(bytes(b >> i & 1 for i in range(8)) for b in range(256))


class _View:
    """scene.c view_t: where each scene puts its parts on one panel."""

    def __init__(self, **k):
        self.__dict__.update(k)


VIEWS = (
    _View(w=W, h=H, compact=False, cx=64, cy=34, ball=10, ball_y=48, sprite_x=96, link_x=0, link_y=33, ball_x=118,
          link_r=9, cable_x0=29, cable_x1=105, bow=9, helix=16, reach=56, splash_x=20, splash_r=11, hill=46),
    _View(w=SMALL_W, h=SMALL_H, compact=True, cx=36, cy=24, ball=7, ball_y=30, sprite_x=36, link_x=0, link_y=20,
          ball_x=65, link_r=6, cable_x0=28, cable_x1=56, bow=6, helix=9, reach=32, splash_x=12, splash_r=8, hill=29),
)


def pixels(frame: bytes) -> list[list[bool]]:
    """The frame as 64 rows of 128 pixels."""
    return [[bool(frame[x + W * (y >> 3)] >> (y & 7) & 1) for x in range(W)] for y in range(H)]


class _Show:
    __slots__ = ("show", "hold_s", "title", "line")

    def __init__(self, show=AUTO, hold_s=0, title=b"", line=b""):
        self.show, self.hold_s, self.title, self.line = show, hold_s, title, line

    def copy(self):
        return _Show(self.show, self.hold_s, self.title, self.line)


class Scene:
    """scene.c's state and drawing; one instance stands for one board. The frame is one integer a row,
    bit x the pixel x."""

    def __init__(self, version: str | None = None):
        self.version = (_version_text() if version is None else version).encode("ascii", "replace")
        self._panel = 0
        self.wake_seen = self.wake_pending = False
        self.wake_presses = self.wake_last = 0
        self.d_at = [0] * DOTS
        self.d_dir = [0] * DOTS
        self.d_rx = self.d_tx = self.d_last = self.d_rx_ms = self.d_tx_ms = 0
        self.rows = [0] * H
        self._clear_state()

    def _clear_state(self):
        self.now = _Show()
        self.next = _Show()
        self.has_next = False
        self.radio_mode = 0
        self.started = 0
        self.reveal = 0
        self.heard = -1
        self.sound = SOUND_NONE
        self.linked = False
        self.linked_ms = self.joined_ms = 0
        self.sprite = [_Sprite()] * SLOTS
        self.stars = self.joined = self.seats = 0
        self.code = b""

    # ---- screen.c ----

    def light(self, x, y, bits):
        """Lights a row's `bits`, bit 0 at x."""
        if 0 <= y < H:
            self.rows[y] |= (bits << x if x >= 0 else bits >> -x) & ROW

    def dark(self, x, y, bits):
        if 0 <= y < H:
            self.rows[y] &= ~(bits << x if x >= 0 else bits >> -x)

    def shade(self, x, y, bits, level):
        """fb_shade over a row's `bits`."""
        if 0 <= y < H and level > 0:
            self.rows[y] |= (bits << x if x >= 0 else bits >> -x) & _tone(level, y)

    def pixel(self, x, y, on=True):
        if 0 <= x < W and 0 <= y < H:
            if on:
                self.rows[y] |= 1 << x
            else:
                self.rows[y] &= ~(1 << x)

    def fill(self, x, y, w, h, on=True):
        x1 = x + w
        x = max(x, 0)
        if x1 <= x:
            return
        bits = (1 << x1) - (1 << x) & ROW
        for j in range(max(y, 0), min(y + h, H)):
            if on:
                self.rows[j] |= bits
            else:
                self.rows[j] &= ~bits

    def rect(self, x, y, w, h):
        self.fill(x, y, w, 1)
        self.fill(x, y + h - 1, w, 1)
        self.fill(x, y, 1, h)
        self.fill(x + w - 1, y, 1, h)

    def line(self, x0, y0, x1, y1):
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while True:
            self.pixel(x0, y0)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def circle(self, cx, cy, r, filled, on):
        for y, bits in enumerate(_disc(r, None if filled else r * r - r - 1), cy - r):
            (self.light if on else self.dark)(cx - r, y, bits)

    def text(self, x, y, text: bytes, on=True, x0=0, x1=W):
        window = (1 << max(x1, 0)) - (1 << max(x0, 0))
        for j, bits in enumerate(_text_rows(text), y):
            bits = (bits << x if x >= 0 else bits >> -x) & window
            (self.light if on else self.dark)(0, j, bits)

    def text_big(self, x, y, text: bytes, on=True):
        for j, bits in enumerate(_big_rows(text), y):
            (self.light if on else self.dark)(x, j, bits)

    # ---- shapes ----

    def poke_ball(self, cx, cy, r, angle, lift):
        self.circle(cx, cy, r + 1, True, False)
        for y, lit, every, low, low_every in _ball_rows(r, angle & 255, lift > 0):
            self.dark(cx - r, cy + y - lift, every)
            self.light(cx - r, cy + y - lift, lit)
            self.dark(cx - r, cy + y, low_every)
            self.light(cx - r, cy + y, low)

    def console_icon(self, x, y, t):
        for j, bits in enumerate(CONSOLE_ROWS):
            self.dark(x, y + j, (1 << 26) - 1)
            self.light(x, y + j, bits)
        for k in range(4 if t else 0):
            h = 5 + (_sin(t // 5 % 256 + k * 60) * 4 >> 7)
            self.fill(x + 7 + 3 * k, y + 12 - h, 2, h)

    def gift_box(self, cx, bottom, lift):
        self.fill(cx - 12, bottom - 12, 25, 12, False)
        for y in range(bottom - 11, bottom):
            self.shade(cx - 10, y, (1 << 10) - 1, 8)
            self.shade(cx, y, (1 << 11) - 1, 5)
        self.rect(cx - 11, bottom - 12, 23, 12)
        self.fill(cx - 3, bottom - 12, 7, 12, False)
        self.fill(cx - 2, bottom - 12, 5, 12)
        top = bottom - 17 - lift
        self.fill(cx - 14, top - 1, 29, 8, False)
        self.fill(cx - 13, top, 27, 6)
        self.fill(cx - 3, top, 1, 6, False)
        self.fill(cx + 3, top, 1, 6, False)
        for side in (-1, 1):
            self.circle(cx + 5 * side, top - 4, 3, True, True)
            self.circle(cx + 5 * side, top - 4, 1, True, False)
        self.fill(cx - 1, top - 3, 3, 3)

    def sparkle(self, x, y, size):
        star = [(i, j) for j in range(-size, size + 1) for i in range(-size, size + 1)
                if abs(i) + abs(j) <= size and (not i or not j or (abs(i) == abs(j) == 1 and size > 2))]
        for i, j in star:
            self.fill(x + i - 1, y + j - 1, 3, 3, False)
        for i, j in star:
            self.pixel(x + i, y + j)

    def sparkles(self, x, y, w, h, t):
        for i, (sx, sy) in enumerate(SPOTS):
            phase = ((t + i * 377) & U32) % 1200
            if phase < 640:
                self.sparkle(x + sx * w // 100, y + sy * h // 100, _sin(phase // 5) * 4 >> 7)

    def sunburst(self, x0, y0, w, h, cx, cy, t, level, reach):
        for y, bits in enumerate(_rays(x0, y0, w, h, cx, cy, (t & U32) // 45 % 256 & 31, level, reach), max(y0, 0)):
            self.rows[y] |= bits

    def confetti(self, x, y, spread, up, t):
        if t > 3000:
            return
        for i in range(26):
            r = _hash(i)
            vx, vy = r % 201 - 100, 60 + (r >> 8) % 41
            px = (x + _cdiv(_cdiv(vx * spread, 100) * min(t, 900), 900) + (_sin(t // 6 + i * 40) * 2 >> 7))
            py = y - vy * up // 100 * t // 260 + t * t // 15000 * up // 24
            if (t // 120 + i) % 3:
                self.fill(px, py, 2, 1 + i % 2)
            else:
                self.pixel(px, py)

    def ground(self, cx, cy, rx, ry, level):
        for y, (inner, outer) in enumerate(_oval(rx, ry), cy - ry):
            self.shade(cx - rx, y, inner, level)
            self.shade(cx - rx, y, outer, level // 2)

    def ring(self, cx, cy, r, thick, level):
        if level <= 0:
            return
        inner = r - thick
        for y, bits in enumerate(_disc(r, None if inner < 0 else inner * inner + inner), cy - r):
            self.shade(cx - r, y, bits, level)

    def strokes(self, cx, cy, start, end):
        for k in range(8):
            c, sn = _sin(k * 32 + 64), _sin(k * 32)
            self.line(cx + _cdiv(c * start, 127), cy + _cdiv(sn * start, 127),
                      cx + _cdiv(c * end, 127), cy + _cdiv(sn * end, 127))

    def star_field(self, w, h, count, t):
        for i in range(count):
            r = _hash(i + 100)
            x, y = r % w, (r >> 10) % h
            phase = (t // 20 + (r >> 20)) % 150
            if phase < 8 and i % 3 == 0:
                self.fill(x - 1, y, 3, 1)
                self.fill(x, y - 1, 1, 3)
            elif phase < 120:
                self.pixel(x, y)

    # ---- sprites ----

    def sprite_height(self, v, slot):
        h = self.sprite[slot].h
        return (h + 1) // 2 if v.compact else h

    def sprite_draw(self, v, slot, cx, bottom):
        p = self.sprite[slot]
        if not p.w:
            return False
        lit, body = p.half if v.compact else (p.bits, p.mask)
        w = (p.w + 1) // 2 if v.compact else p.w
        for y, (bits, mask) in enumerate(zip(lit, body), bottom - len(lit)):
            self.dark(cx - w // 2, y, mask)
            self.light(cx - w // 2, y, bits & mask)
        return True

    def silhouette(self, v, slot, cx, cy, size, level):
        p = self.sprite[slot]
        if v.compact:
            size //= 2
        if size < 4:
            return
        if not p.w:
            self.ring(cx, cy, 24 * size // 256, 24, level)
            return
        rows, x = p.shape(size), cx - p.w * size // 256 // 2
        for y, bits in enumerate(rows, cy - len(rows) // 2):
            self.dark(x, y, bits)
            self.shade(x, y, bits, level)

    def rim(self, v, slot, cx, cy, size):
        for dx, dy in AROUND:
            self.silhouette(v, slot, cx + dx, cy + dy, size, 0)

    def pokemon(self, v, slot, cx, bottom):
        if not self.sprite_draw(v, slot, cx, bottom):
            self.poke_ball(cx, bottom - (13 if v.compact else 24), 9 if v.compact else 14, 0, 0)

    # ---- text ----

    def marquee(self, x0, x1, y, text, centred, t):
        over = _text_width(text) - (x1 - x0)
        x = x0
        if over > 0:
            slide = over * 40
            at = t % (2 * slide + 3000)
            x -= (0 if at < 1500 else (at - 1500) // 40 if at < 1500 + slide else over if at < 3000 + slide
                  else over - (at - 3000 - slide) // 40)
        elif centred:
            x -= _cdiv(over, 2)
        self.text(x, y, text, True, x0, x1)

    def tab(self, x, y, text):
        w = _text_width(text) + 6
        self.fill(x, y, w, 9)
        for k in range(4):
            self.pixel(x + (k & 1) * (w - 1), y + (k >> 1) * 8, False)
        self.text(x + 3, y + 1, text, False)

    def rule(self, end):
        """Every other pixel of the header's rule."""
        for x in range(0, end, 2):
            self.pixel(x, 10)

    def header(self, v, left, right):
        if v.compact:
            self.marquee(0, v.w, 0, right, True, 0)
            return
        x = v.w - _text_width(right) - 6
        self.text(0, 1, left, True, 0, x - 2)
        self.tab(x, 0, right)
        self.rule(x - 2)

    def name_block(self, y, text):
        cols = 10
        if len(text) <= 5:
            self.text_big(0, y, text)
            return
        if len(text) <= cols:
            self.text(0, y + 3, text)
            return
        cut = cols
        while cut > 0 and text[cut] != 0x20:
            cut -= 1
        cut = cut or cols
        self.text(0, y, text[:cut])
        while cut < len(text) and text[cut] == 0x20:
            cut += 1
        self.text(0, y + 9, text[cut:cut + cols])

    # ---- packets ----

    def dot_spawn(self, direction):
        for i in range(DOTS):
            if not self.d_dir[i]:
                self.d_dir[i] = direction
                self.d_at[i] = 0
                return

    def dots_step(self, rx, tx, now):
        dt = (now - self.d_last) & U32 if self.d_last else 0
        self.d_last = now
        step = _i16(((dt * 1000) & U32) // DOT_MS)
        for i in range(DOTS):
            if self.d_dir[i]:
                self.d_at[i] = _i16(self.d_at[i] + step)
                if self.d_at[i] >= 1000:
                    self.d_dir[i] = 0
        if rx != self.d_rx and (now - self.d_rx_ms) & U32 >= DOT_GAP_MS:
            self.dot_spawn(1)
            self.d_rx_ms, self.d_rx = now, rx
        if tx != self.d_tx and (now - self.d_tx_ms) & U32 >= DOT_GAP_MS:
            self.dot_spawn(-1)
            self.d_tx_ms, self.d_tx = now, tx

    def strands(self, x0, x1, y0, bow, helix, t):
        turn, flow = t // 6 % 256, t // 70 % 4

        def at(x, side):
            along, left = x - x0, x1 - x
            if not helix:
                return y0 - side * (_sin(along * 128 // (x1 - x0)) * bow >> 7)
            end = min(along, left)
            return y0 - side * (_sin(along * 5 + turn) * (bow * end // 12 if end < 12 else bow) >> 7)

        for x in range(x0, x1 + 1, 6) if helix else ():
            a, b = sorted((at(x, 1), at(x, -1)))
            for y in range(a + 2, b - 1):
                if y & 1:
                    self.pixel(x, y)
        for x in range(x0, x1 + 1):
            for side in (-1, 1):
                y = at(x, side)
                if not helix:
                    if (x - side * flow) & 2:
                        self.pixel(x, y)
                elif _sin((x - x0) * 5 + turn + 64) * side > 0:
                    self.fill(x, y, 1, 2)
                elif x & 1:
                    self.pixel(x, y)
        for i in range(DOTS):
            side = self.d_dir[i]
            if not side:
                continue
            head = x0 + _cdiv((x1 - x0) * (self.d_at[i] if side > 0 else 1000 - self.d_at[i]), 1000)
            for k in range(7, -1, -1):
                x = head - side * k
                if x < x0 or x > x1:
                    continue
                y = at(x, side)
                if k < 2:
                    self.fill(x - 1, y - 1, 3, 3)
                elif k < 5:
                    self.fill(x, y - 1, 1, 2)
                else:
                    self.pixel(x, y)

    def link_strip(self, v, helix, since, now):
        k = _part(since, 0, 700)
        hop = _sin(k) * 7 >> 7 if k < 256 else 0
        self.strands(v.cable_x0, v.cable_x1, v.link_y, v.helix if helix else v.bow, helix, now)
        self.console_icon(v.link_x, v.link_y - 7, now % 60000 + 1)
        if since < 700:
            self.ring(v.ball_x, v.link_y, v.link_r + 2 + k // 10, 2, 12 - k // 22)
        self.poke_ball(v.ball_x, v.link_y - max(hop, 0), v.link_r, k * 2, 0)

    # ---- scenes ----

    def elapsed(self, now):
        return (now - self.started) & U32

    def idle_scene(self, v, mode, rx, now):
        ox, oy = ORBIT[now // ORBIT_MS % 4]
        t, hill = now % ORBIT_MS, v.hill
        self.star_field(v.w, hill - 2, 9 if v.compact else 22, t)
        fall = t % 10000 - 7000
        if 0 <= fall < 700:
            for k in range(12):
                self.shade(v.w - fall * v.w // 900 + k, 2 + fall // 45 - k // 2, 1, 16 - k)
        tops = [hill + (_sin(x * 2 + 30) * 3 >> 7) + (_sin(x * 5) >> 6) for x in range(v.w)]
        for y in range(min(tops), v.h):
            row = lit = 0
            for x, top in enumerate(tops):
                if y >= top:
                    row |= 1 << x
                    if y == top or 9 - (y - top) > BAYER[y & 3][x & 3]:
                        lit |= 1 << x
            self.rows[y] = self.rows[y] & ~row | lit
            # Each column's grass is drawn after its ground; the next column never reaches back over it.
        for x, top in enumerate(tops):
            if x * 29 % 19 < 2:
                self.fill(x, top - 1 - x % 2, 1, 1 + x % 2)
                lean = _sin(t * 256 // 3000 + x * 3) > 40
                if not (lean and x + 1 < v.w and top - 2 - x % 2 >= tops[x + 1]):
                    self.pixel(x + lean, top - 2 - x % 2)
        angle = _wobble(t % 4000)
        self.poke_ball(v.splash_x + (angle * v.splash_r >> 6), hill - v.splash_r + 3, v.splash_r, angle, 0)
        if WOBBLE_MS <= t % 4000 < WOBBLE_MS + 400:
            self.sparkle(v.splash_x + v.splash_r + 2, hill - 2 * v.splash_r, 1 + (t % 4000 - WOBBLE_MS) // 150)
        if not v.compact:
            shine = t % 5000 // 8 - 40
            for j in (-1, 0, 1):
                for i in (-1, 0, 1):
                    self.text_big(40 + i, 5 + j, b"pokeldn", False)
            self.text_big(40, 5, b"pokeldn")
            for y in range(5, 20):
                self.fill(40 + shine - y, y, 3, 1, False)
        if mode == SNIFFING:
            text = (b"%d fr" if v.compact else b"%d frames") % rx
        else:
            text = b"ready" if v.compact else b"radio ready"
        self.fill(26 if v.compact else 39, 1 if v.compact else 23, _text_width(text) + 2, 19 if v.compact else 9, False)
        if v.compact:
            self.text(27, 2, b"pokeldn")
        self.text(27 if v.compact else 40, 12 if v.compact else 24, text)
        version = b"v" + self.version
        w = _text_width(version)
        x = v.w - w - 2
        self.fill(x - 2, v.h - 10, w + 4, 10, False)
        self.text(x, v.h - 8, version)
        rows = [(r << 1 if ox > 0 else r >> 1) & ROW for r in self.rows]
        self.rows = [0, *rows[:-1]] if oy > 0 else [*rows[1:], 0]

    def radio_scene(self, v, r, now):
        mode, stations, rx, tx = r
        if mode == JOINED or (mode == HOSTING and stations):
            self.header(v, b"joined" if mode == JOINED else b"hosting", b"linked")
            self.link_strip(v, False, (now - self.linked_ms) & U32, now)
            text = b"%d/%d" % (rx, tx) if v.compact else b"in %d  out %d" % (rx, tx)
            self.marquee(0, v.w, v.h - 8, text, True, 0)
            return
        if mode in (JOINING, HOSTING):
            angle, r_ball = _wobble(now % 3000), 7 if v.compact else 10
            self.star_field(v.w, v.h, 8 if v.compact else 24, now)
            for k in range(3):
                wave = ((now + k * 800) & U32) % 2400
                self.ring(v.cx, v.cy, r_ball + wave * v.reach // 2400, 3 if wave < 900 else 2, 15 - wave // 170)
            self.circle(v.cx, v.cy, r_ball + 2, True, False)
            self.poke_ball(v.cx + (angle * r_ball >> 6), v.cy, r_ball, angle, 0)
            self.fill(0, 0, v.w, 9 if v.compact else 12, False)
            self.header(v, b"pokeldn", b"joining" if mode == JOINING else b"hosting")
            if not v.compact:
                self.fill(0, 55, W, 9, False)
                self.marquee(0, v.w, 57, b"looking for a console" if mode == JOINING else b"waiting for a console",
                             True, 0)
            return
        self.idle_scene(v, mode, rx, now)

    def trade_scene(self, v, now):
        t = self.elapsed(now)
        grow = _ease(_part(t, 100, 350))
        cx = v.sprite_x
        self.ground(cx, v.h - 4, 15 if v.compact else 30, 4, 9)
        if t < 450:
            self.silhouette(v, OURS, cx, _lerp(v.cy, v.h - self.sprite_height(v, OURS) // 2, grow), grow, 16)
        else:
            self.pokemon(v, OURS, cx, v.h - t // 500 % 2)
        if t < 600:
            self.ring(cx, v.cy, _part(t, 0, 600) * (18 if v.compact else 34) // 256, 3, 14 - t // 45)
        if v.compact:
            self.fill(0, 0, v.w, 8, False)
            self.marquee(0, v.w, 0, self.now.line or b"offering", True, t)
            return
        self.text(0, 1, self.now.title or b"trade", True, 0, 60)
        self.rule(60)
        self.tab(0, 14, b"offering")
        self.name_block(27, self.now.line)
        self.console_icon(0, 48, (t + 1) & U32)
        self.strands(28, 60, 55, 4, False, now)

    def lobby_scene(self, v, now):
        t = self.elapsed(now)
        width = v.w if v.compact else 61
        if not v.compact:
            for x in range(64, W):
                off, streak = abs(x - 96), ((_hash(x // 2) + t // 40) & U32) % 64
                base = 5 - off // 7
                for y in range(H):
                    if base + (5 if (y + streak) % 64 < 14 else 0) > BAYER[y & 3][x & 3]:
                        self.rows[y] |= 1 << x
            bottom, h = 64 - t // 500 % 2, self.sprite_height(v, OURS)
            self.rim(v, OURS, 96, bottom - h + h // 2, 256)
            self.pokemon(v, OURS, 96, bottom)
            self.marquee(0, width, 1, self.now.title, False, t)
            self.rule(60)
        y, step = (0, 10) if v.compact else (14, 12)
        if self.now.line:
            self.marquee(0, width, y, self.now.line, v.compact, t)
            y += step
        left = _cdiv(v.w - 9 * self.stars + 2, 2) if v.compact else 0
        for i in range(self.stars):
            if t > 200 + 120 * i:
                x = left + 9 * i
                for j, bits in enumerate(STAR_ROWS, y - (t // 120 % 20 == i)):
                    self.dark(54 if x > 55 and not v.compact else x, j, 0x7F)
                    self.light(54 if x > 55 and not v.compact else x, j, bits)
        if self.stars:
            y += step
        seats, since = 14 if v.compact else 0, (now - self.joined_ms) & U32
        for i in range(self.seats):
            cx, cy = seats + 4 + 11 * i, y + 4
            fresh = i == self.joined - 1 and since < 600
            if i < self.joined:
                self.poke_ball(cx, cy - (_sin(since * 128 // 600) * 5 >> 7 if fresh else 0), 4,
                               since * 256 // 600 if fresh else 0, 0)
            else:
                self.circle(cx, cy, 4, False, True)
                if i == self.joined and t // 400 % 2:
                    self.fill(cx - 1, cy - 1, 3, 3)
        self.text(seats + 11 * self.seats + 3, y + 1, b"%d/%d" % (self.joined, self.seats))
        y += step + (0 if v.compact else 1)
        if not self.code:
            return
        if v.compact:
            self.marquee(0, width, y + 1, self.code, True, t)
        elif len(self.code) <= 9:
            self.tab(0, y, self.code)
        else:
            self.marquee(0, width, y, self.code, False, t)

    @staticmethod
    def landing(v, k):
        fall = k * 256 // 380
        up = _cdiv((k - 380) * 256, LAND_MS - 380)
        if k < 380:
            return _lerp(-12, v.cx - 6, fall), _lerp(2, v.ball_y, fall * fall >> 8)
        if k < LAND_MS:
            return _lerp(v.cx - 6, v.cx, up), v.ball_y - (_sin(up // 2) * (6 if v.compact else 14) >> 7)
        return v.cx, v.ball_y

    def traded_scene(self, v, now):
        t = self.elapsed(now)
        cx, r, reveal = v.cx, v.ball, self.reveal
        floor_y = v.ball_y + r
        if t < 1100:
            h, x = self.sprite_height(v, OURS), _lerp(v.sprite_x, cx, _ease(_part(t, 0, 300)))
            back = _ease(_part(t, 700, 280))
            self.ground(x, v.h - 4, 15 if v.compact else 30, 4, 9)
            if t < 400 or (t < 700 and t // 75 % 2 == 0):
                self.pokemon(v, OURS, x, v.h)
            elif t < 700:
                self.silhouette(v, OURS, x, v.h - h // 2, 256, 16)
            else:
                if t < 980:
                    self.sunburst(0, 0, v.w, v.h, cx, v.ball_y, t * 3, 11, 80)
                self.poke_ball(cx, v.ball_y, r, 0, 3 if t < 980 else 0)
                if t < 980:
                    self.silhouette(v, OURS, cx, _lerp(v.h - h // 2, v.ball_y, back), 256 - back, 16)
                else:
                    self.strokes(cx, v.ball_y, r + 3 + (t - 980) // 25, r + 7 + (t - 980) // 14)
            self.fill(0, 0, v.w, 9, False)
            self.marquee(0, v.w, 1, b"see you!", True, 0)
        elif t < LEAVE_MS:
            self.ground(cx, floor_y + 1, r + 2, 2, 9)
            for i in range(9 if t > 1350 else 0):
                n = _hash(i + 40)
                x, y = v.w + 20 - ((n + (t - 1100) // 3) & U32) % (v.w + 40), (n >> 9) % v.h
                self.line(x, y, x + 9, y - 3)
            for k in range(4, -1, -1):
                at = t - 1100 - 45 * k if t - 1100 > 45 * k else 0
                up, dip = _part(at, 200, 760), _sin(at * 128 // 200) * 4 >> 7 if at < 200 else 0
                x, y = _lerp(cx, v.w + 24, up * up >> 8), _lerp(v.ball_y + dip, -10, up)
                if k and up:
                    self.ring(x, y, r - k, r, 11 - 2 * k)
                elif not k:
                    self.poke_ball(x, y, r, up * 2, 0)
        elif t < reveal:
            if v.compact:
                self.header(v, b"", TRADING[t // 400 % 4])
            else:
                self.text(0, 1, TRADING[t // 400 % 4])
                self.rule(v.w)
            if t // 60 % 3 == 0:
                self.dot_spawn(1 if t // 180 % 2 else -1)
            self.link_strip(v, True, 60000, now)
        elif t < reveal + 1000:
            k = t - reveal
            land = k - LAND_MS
            x, y = self.landing(v, k)
            self.ground(cx, floor_y + 1, r + 4 + _cdiv(v.ball_y - y, 8), 3, 9 if k > 200 else 5)
            for n in range(4 if k < 380 else 0, 0, -1):
                px, py = self.landing(v, max(k - 40 * n, 0))
                self.ring(px, py, r - n, r, 11 - 2 * n)
            if 380 <= k < 620:
                for side in (-1, 1):
                    self.ring(cx - 6 + side * (r + (k - 380) // 16), floor_y - (k - 380) // 60, 3, 3,
                              12 - (k - 380) // 22)
            angle = _wobble(land * WOBBLE_MS // (1000 - LAND_MS)) if land > 0 else k * 256 // LAND_MS
            self.poke_ball(x + (angle * r >> 6 if land > 0 else 0), y, r, angle, 0)
        elif t < reveal + REVEAL_MS:
            k, h = t - reveal - 1000, self.sprite_height(v, THEIRS)
            grow = _ease(_part(k, 200, 350))
            self.sunburst(0, 0, v.w, v.h, cx, v.ball_y, k * 4, 8 + k // 40 if k < 300 else 15 - (k - 300) // 50, 90)
            if k < 420:
                self.poke_ball(cx, v.ball_y, r, 0, 1 + k // 25)
            if k < 260:
                self.ring(cx, v.ball_y, k * (26 if v.compact else 46) // 260, 6, 16)
            mid = _lerp(v.ball_y, v.h - h // 2, grow)
            self.rim(v, THEIRS, cx, mid, grow)
            self.silhouette(v, THEIRS, cx, mid, grow, 16)
        else:
            k, h = t - reveal - REVEAL_MS, self.sprite_height(v, THEIRS)
            aside = _ease(_part(k, 350, 350))
            x, text = _lerp(cx, v.sprite_x, aside), _lerp(-64, 0, _ease(_part(k, 450, 350)))
            bottom = v.h - (k // 500 % 2 if k > 900 else 0)
            self.sunburst(0, 0, v.w, v.h, x, v.h // 2, t, 9, _lerp(80, 34 if v.compact else 58, aside))
            if not v.compact:
                self.fill(0, 0, _lerp(0, 62, aside), v.h, False)
            self.rim(v, THEIRS, x, bottom - h + h // 2, 256)
            self.pokemon(v, THEIRS, x, bottom)
            if k < 300 and k // 60 % 2 == 0:
                self.silhouette(v, THEIRS, x, v.h - h // 2, 256, 16)
            if v.compact:
                self.sparkles(14, 10, 44, 30, t)
                self.fill(0, 0, v.w, 9, False)
                self.marquee(0, v.w, 0, self.now.line or b"received", True, k)
                return
            if k > 700:
                self.sparkles(68, 4, 56, 56, t)
            else:
                self.confetti(cx, 40, 60, 30, k + 100)
            if k < 450:
                return
            self.text(text, 1, self.now.title or b"trade", True, 0, 60)
            self.rule(60 + text)
            self.tab(text, 16, b"received!")
            if k > 800:
                self.name_block(32, self.now.line)

    def card(self, v, x, y, t):
        w, h, shine = 38 if v.compact else 58, 31 if v.compact else 48, t % 2600 // 8 - 60
        self.fill(x, y, w, h, False)
        inside = (1 << w - 2) - 4
        for j in range(2, h - 2):
            low = max(shine - j // 2, 0)
            light = (1 << max(shine - j // 2 + 6, low)) - (1 << low) & inside
            self.shade(x, y + j, light, 7)
            self.shade(x, y + j, inside & ~light, _cdiv(j - h * 5 // 8, 3))
        self.rect(x, y, w, h)
        if not v.compact:
            self.rect(x + 2, y + 2, w - 4, h - 4)
            for k in range(4):
                self.fill(x + 1 + (k & 1) * (w - 6), y + 1 + (k >> 1) * (h - 6), 4, 4)
        for k in range(4):
            self.pixel(x + (k & 1) * (w - 1), y + (k >> 1) * (h - 1), False)
        if not self.sprite_draw(v, GIFT_SLOT, x + w // 2, y + h - (2 if v.compact else 4)):
            self.gift_box(x + w // 2, y + h - (4 if v.compact else 11), 0)

    def gift_scene(self, v, now):
        t = self.elapsed(now)
        bob, up = _sin(t // 10 % 256) * 3 >> 8, _lerp(v.h, 0, _ease(_part(t, 0, 450)))
        if v.compact:
            self.card(v, 17, 9 + min(bob, 0) + up, t)
            self.fill(0, 0, v.w, 8, False)
            self.marquee(0, v.w, 0, self.now.line or self.now.title or b"Mystery Gift", True, t)
            return
        self.card(v, 0, 14 + bob + up, t)
        self.sparkles(2, 16 + up, 54, 44, t)
        self.header(v, self.now.title or b"Mystery Gift", b"gift")
        if t > 350:
            p = self.now.line
            for row in range(3):
                n = min(len(p), 10)
                if len(p) > 10:
                    n = next((k for k in range(10, 0, -1) if p[k] == 0x20), 10)
                self.text(64, 16 + 10 * row, p[:n])
                p = p[n:].lstrip(b" ")
        self.strands(64, 98, 55, 4, False, now)
        self.console_icon(102, 48, (t + 1) & U32)

    def gifted_scene(self, v, now):
        t = self.elapsed(now)
        if t < 900:
            w, h = (38, 31) if v.compact else (58, 48)
            k = _part(t, 0, 760)
            go, turn = _ease(k), _sin(k * 2 + 64)
            size, x0, away = 256 - go * 220 // 256, 36 if v.compact else 29, 24 if v.compact else 38
            cx, cy = _lerp(x0, v.w - 14, go), away - (_sin(go // 2) * 10 >> 7)
            wide, tall = w * size // 256 * abs(turn) // 127, h * size // 256
            frame, self.rows = self.rows, [0] * H
            self.card(v, 0, 0, t)
            drawn, self.rows = self.rows, frame
            self.console_icon(v.w - 27, away - 7, t + 1)
            for n in range(1, 6):
                back = go - 14 * n
                if back > 0:
                    self.sparkle(_lerp(x0, v.w - 14, back), away - (_sin(back // 2) * 10 >> 7) + _hash(n) % 13 - 6,
                                 3 - n // 2)
            if t >= 760:
                self.strokes(v.w - 14, away, 12 + (t - 760) // 20, 15 + (t - 760) // 10)
                return
            for y in range(tall):
                for x in range(wide):
                    if turn < 0:
                        on = (x + y) & 3 == 0 or not x or not y or x == wide - 1 or y == tall - 1
                    else:
                        on = bool(drawn[y * h // tall] >> x * w // wide & 1)
                    self.pixel(cx - wide // 2 + x, cy - tall // 2 + y, on)
            return
        k = t - 900
        bottom, drop, opened = 39 if v.compact else 53, _part(k, 0, 220), _part(k, 450, 350)
        land = _sin((k - 220) * 128 // 180) * 4 >> 7 if 220 <= k < 400 else 0
        lift = (opened * (4 if v.compact else 9) >> 8) + (_sin(k // 8 % 256) * 2 >> 7 if opened == 256 else 0)
        self.sunburst(0, 9 if v.compact else 22, v.w, 31 if v.compact else 33, v.cx, bottom - 10, t,
                      opened * 10 >> 8, 60)
        self.ground(v.cx, bottom, 18, 2, 9)
        self.gift_box(v.cx, _lerp(-4, bottom, drop * drop >> 8) - land, lift)
        if k > 450:
            self.confetti(v.cx, bottom - 14, 34 if v.compact else 60, 16 if v.compact else 26, (k - 450) % 3200)
        if v.compact:
            self.fill(0, 0, v.w, 9, False)
            self.marquee(0, v.w, 0, b"delivered!", True, 0)
            return
        self.fill(0, 0, W, 18, False)
        for i, letter in enumerate(b"delivered!"):
            start = 40 * i
            wave = (k + 3000 - start) % 3000
            if k >= start:
                self.text_big(5 + 12 * i, 4 - (_sin(wave * 128 // 300) * 3 >> 7 if wave < 300 else 0), bytes((letter,)))
        self.fill(0, 55, W, 9, False)
        self.marquee(0, W, 57, self.now.line, True, k)

    def to_window(self):
        self.rows = [0] * SMALL_Y + [(row & WINDOW) << SMALL_X for row in self.rows[:SMALL_H]]

    def page_order(self) -> bytes:
        """The frame as the SSD1306 takes it: byte x + 128 * (y / 8), bit y % 8."""
        pages = []
        for top in range(0, H, 8):
            page = 0
            for k in range(8):
                row = b"".join([SPREAD[b] for b in self.rows[top + k].to_bytes(W // 8, "little")])
                page |= int.from_bytes(row, "little") << k
            pages.append(page.to_bytes(W, "little"))
        return b"".join(pages)

    # ---- sounds ----

    def _due(self, at, t):
        return self.heard < at <= t

    def _show_sound(self, t):
        cue = SOUND_NONE
        if self.now.show == TRADED:
            if self._due(700, t):
                cue = SOUND_RECALL
            if self._due(1100, t):
                cue = SOUND_SEND
            first, last = LEAVE_MS + 500, self.reveal - 300
            if t >= first and self.heard < last:
                start = 0 if self.heard < first else (self.heard - first) // DATA_MS + 1
                at = first + start * DATA_MS
                if at <= t and at <= last:
                    cue = SOUND_DATA
            if self._due(self.reveal, t):
                cue = SOUND_ARRIVE
            if self._due(self.reveal + LAND_MS, t):
                cue = SOUND_WOBBLE
            if self._due(self.reveal + 1000, t):
                cue = SOUND_OPEN
            if self._due(self.reveal + REVEAL_MS, t):
                cue = SOUND_RECEIVED
        elif self.now.show == GIFTED:
            if self._due(0, t):
                cue = SOUND_SEND
            if self._due(900, t):
                cue = SOUND_DELIVERED
        return cue

    # ---- commands ----

    @staticmethod
    def _copy_text(p: bytes, i: int) -> tuple[bytes, int]:
        end = p.find(0, i)
        if end < 0:
            return p[i:][:TEXT_MAX - 1], len(p)
        return p[i:end][:TEXT_MAX - 1], end + 1

    def _ends(self):
        if self.now.show == TRADED:
            return (self.reveal + REVEAL_MS + RECEIVED_MS) & U32
        return self.now.hold_s * 1000

    def _start(self, show: _Show, now):
        self.now = show.copy()
        self.started = now
        self.heard = -1
        wait = show.hold_s * 1000
        self.reveal = wait if wait > LEAVE_MS + 1000 else LEAVE_MS + 1000

    def command(self, p: bytes, now_ms: int) -> bool:
        """scene_command: False for a malformed command."""
        now = now_ms & U32
        p = bytes(p)
        n = len(p)
        self.wake_pending = True
        if n < 1:
            return False
        if p[0] == OP_SPRITE:
            if n < 4 or p[1] >= SLOTS or p[2] > SPRITE_W or p[3] > SPRITE_H:
                return False
            size = (p[2] + 7) // 8 * p[3]
            if n != 4 + size:
                return False
            self.sprite[p[1]] = _Sprite(p[2], p[3], p[4:])
            return True
        if p[0] == OP_LOBBY:
            if n < 7 or p[1] > 7 or p[3] < 1 or p[3] > 3 or p[2] > p[3]:
                return False
            title, i = self._copy_text(p, 4)
            line, i = self._copy_text(p, i)
            self.code, i = self._copy_text(p, i)
            self.stars, self.joined, self.seats = p[1], p[2], p[3]
            self.has_next = False
            self._start(_Show(LOBBY, 0, title, line), now)
            return True
        if p[0] == OP_JOINED:
            if n != 2 or self.now.show != LOBBY or p[1] > self.seats:
                return False
            if p[1] > self.joined:
                self.joined_ms = now
            self.joined = p[1]
            return True
        if p[0] != OP_SHOW or n < 4 or p[1] >= SHOWS:
            return False
        if p[1] == ARRIVED:
            e = self.elapsed(now)
            if self.now.show == TRADED and e < self.reveal:
                self.reveal = e if e > LEAVE_MS else LEAVE_MS
            return True
        title, i = self._copy_text(p, 4)
        line, i = self._copy_text(p, i)
        show = _Show(p[1], p[2] | p[3] << 8, title, line)
        timed = show.show in (TRADED, GIFTED)
        if self._ends() and not timed and self.elapsed(now) < self._ends():
            self.next = show
            self.has_next = True
        else:
            self.has_next = False
            self._start(show, now)
        return True

    def panel(self, p: int) -> None:
        """scene_panel: 0 the 128x64 panel, 1 the 72x40 window."""
        self._panel = p & 0xFF

    def reset(self) -> None:
        """scene_reset: the radio's own scenes and no sprites; the panel and the wake clock stay."""
        self._clear_state()
        self.wake_pending = True

    def _power(self, mode, presses, now):
        if (not self.wake_seen or self.wake_pending or presses != self.wake_presses or mode != IDLE
                or self.now.show in (TRADED, GIFTED)):
            self.wake_last = now
        self.wake_seen = True
        self.wake_pending = False
        self.wake_presses = presses
        quiet = (now - self.wake_last) & U32
        return ON if quiet < DIM_MS else DIM if quiet < OFF_MS else OFF

    def draw(self, mode: int, stations: int, rx: int, tx: int, presses: int, now_ms: int) -> tuple[bytes, int]:
        """scene_draw: the frame in the SSD1306 page order and the panel's power (0 on, 1 dim, 2 off);
        `sound` then holds the cue the frame starts (scene_sound)."""
        now, mode, stations = now_ms & U32, mode & 0xFF, stations & 0xFF
        rx, tx, presses = rx & U32, tx & U32, presses & U32
        ends = self._ends()
        if ends and self.elapsed(now) >= ends:
            self._start(self.next if self.has_next else _Show(), now)
            self.has_next = False
        if self.now.show in (TRADE, GIFT, LOBBY) and mode == IDLE and self.radio_mode != IDLE:
            self.now.show = AUTO
        self.radio_mode = mode
        linked = mode == JOINED or (mode == HOSTING and stations)
        timed = self.now.show in (TRADED, GIFTED)
        self.sound = self._show_sound(self.elapsed(now)) if timed else SOUND_NONE
        if linked and not self.linked and self.sound == SOUND_NONE:
            self.sound = SOUND_LINKED
        if linked and not self.linked:
            self.linked_ms = now
        self.linked = bool(linked)
        self.heard = self.elapsed(now) if timed else -1
        self.dots_step(rx, tx, now)
        self.rows = [0] * H
        v = VIEWS[1 if self._panel == 1 else 0]
        radio = (mode, stations, rx, tx)
        {TRADE: lambda: self.trade_scene(v, now), TRADED: lambda: self.traded_scene(v, now),
         GIFT: lambda: self.gift_scene(v, now), GIFTED: lambda: self.gifted_scene(v, now),
         LOBBY: lambda: self.lobby_scene(v, now)}.get(self.now.show, lambda: self.radio_scene(v, radio, now))()
        if self.now.show in (TRADE, GIFT, LOBBY) and self.elapsed(now) < 300:
            level = self.elapsed(now) * 16 // 300
            self.rows = [row & _tone(level, y) for y, row in enumerate(self.rows)]
        if v.compact:
            self.to_window()
        return self.page_order(), self._power(mode, presses, now)
