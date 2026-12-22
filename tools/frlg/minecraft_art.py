"""The pictures of the Minecraft blocks, drawn here by rule: 4bpp tiles on one 16-colour palette, used by the field's
background and by the sprites of the hotbar. Nothing in them comes from a game."""

import struct

RGB = [(0, 0, 0), (28, 24, 32), (84, 56, 36), (124, 86, 58), (156, 114, 78), (104, 172, 64), (56, 108, 40), (230, 214, 160),
       (200, 178, 122), (196, 154, 96), (146, 108, 62), (150, 150, 156), (104, 104, 112), (200, 72, 56), (248, 248, 248),
       (152, 208, 240)]
INK, EARTH, DIRT, CLAY, LEAF, PINE, SAND, DUNE, PLANK, SEAM, STONE, SLATE, RED, WHITE, GLASS = range(1, 16)
NAMES = ("dirt", "sand", "stone", "log", "planks", "leaves", "glass", "bricks", "tnt")
BLOCK_TILES = 6                         # the top face's four, then the front's two
CLEAR = 0


def palette():
    return struct.pack("<16H", *(r >> 3 | g >> 3 << 5 | b >> 3 << 10 for r, g, b in RGB))


def noise(x, y, seed):
    v = (x * 73856093 ^ y * 19349663 ^ seed * 83492791) & 0xFFFFFFFF
    v = (v ^ v >> 13) * 0x5BD1E995 & 0xFFFFFFFF
    return (v ^ v >> 15) & 0xFF


def speckle(seed, base, *spots):
    """`base` with (colour, how many of 256) spots, two pixels wide as the game's own ground has."""
    def at(x, y):
        n = noise(x >> 1, y, seed)
        for colour, odds in spots:
            if n < odds:
                return colour
            n -= odds
        return base
    return at


def _dirt_top(x, y):
    return speckle(3, LEAF, (PINE, 40))(x, y)


def _dirt_front(x, y):
    if y < 2 or (y == 2 and noise(x, 0, 9) & 1):
        return LEAF if y == 0 else PINE
    return speckle(5, DIRT, (EARTH, 50), (CLAY, 50))(x, y)


def _stone_top(x, y):
    joint = (y % 5 == 4) or (x + (y // 5) * 5) % 8 == 7
    return SLATE if joint else speckle(7, STONE, (SLATE, 22), (WHITE, 10))(x, y)


def _stone_front(x, y):
    joint = y % 4 == 3 or (x + (y // 4) * 4) % 8 == 7
    return INK if joint and noise(x, y, 2) & 1 else SLATE if joint or noise(x, y, 8) < 40 else STONE


def _log_top(x, y):
    ring = max(abs(2 * x - 15), abs(2 * y - 15)) // 2
    return EARTH if ring == 7 else (PLANK, SEAM)[ring // 2 % 2] if ring else SEAM


def _log_front(x, y):
    return (EARTH, DIRT, DIRT, EARTH, CLAY, DIRT)[(x + (noise(x // 6, y // 3, 4) & 1)) % 6]


def _planks_top(x, y):
    return SEAM if y % 4 == 3 or (x + (y // 4) * 6) % 16 == 5 else speckle(11, PLANK, (CLAY, 18))(x, y)


def _planks_front(x, y):
    return EARTH if y % 4 == 3 or (x + (y // 4) * 6) % 16 == 5 else speckle(12, SEAM, (CLAY, 60))(x, y)


def _leaves(x, y):
    n = noise(x, y, 21)
    return INK if n < 14 else PINE if n < 120 else LEAF


def _leaves_front(x, y):
    return INK if noise(x, y, 23) < 40 else PINE if noise(x, y, 24) < 190 else LEAF


def _glass(x, y, height=16):
    if x in (0, 15) or y in (0, height - 1):
        return WHITE
    return WHITE if (x + y) % 11 in (4, 5) and 2 < x < 13 else GLASS if (x + y) % 11 == 6 else CLEAR


def _bricks_top(x, y):
    return DUNE if y % 4 == 3 or (x + (y // 4 & 1) * 4) % 8 == 7 else RED


def _bricks_front(x, y):
    return SLATE if y % 4 == 3 or (x + (y // 4 & 1) * 4) % 8 == 7 else RED


def _tnt_top(x, y):
    if 6 <= x <= 9 and 6 <= y <= 9:
        return INK if x in (7, 8) and y in (7, 8) else DUNE
    return WHITE if y in (2, 13) else EARTH if x % 4 == 3 else RED


TNT = ("###.#..#.###", ".#..##.#..#.", ".#..#.##..#.", ".#..#..#..#.")


def _tnt_front(x, y):
    if 2 <= y <= 6:
        return INK if 2 <= x < 14 and y < 6 and TNT[y - 2][x - 2] == "#" else WHITE
    return RED if x % 4 != 3 else EARTH


TOPS = (_dirt_top, speckle(13, SAND, (DUNE, 50), (WHITE, 10)), _stone_top, _log_top, _planks_top, _leaves, _glass,
        _bricks_top, _tnt_top)
FRONTS = (_dirt_front, speckle(14, DUNE, (SAND, 60), (CLAY, 20)), _stone_front, _log_front, _planks_front, _leaves_front,
          lambda x, y: _glass(x, y, 8), _bricks_front, _tnt_front)


def _front(draw):
    """A face in the shade: its own picture, over a line where it meets the ground."""
    return lambda x, y: INK if y == 7 and draw(x, y) else draw(x, y)


def _hole(x, y):
    if x == 0 or y == 0 or x == 15:
        return EARTH
    if y < 4:
        return INK if y < 3 or noise(x, y, 31) & 1 else EARTH
    return speckle(32, EARTH, (DIRT, 60), (INK, 14))(x, y)


def tiles(draw, width, height):
    """`draw(x, y)` as 4bpp tiles, row by row."""
    out = bytearray()
    for ty in range(0, height, 8):
        for tx in range(0, width, 8):
            for y in range(ty, ty + 8):
                for x in range(tx, tx + 8, 2):
                    out.append(draw(x, y) | draw(x + 1, y) << 4)
    return bytes(out)


def background():
    """Every block's top (16x16) and front (16x8), then the hole and TNT about to go off."""
    out = b"".join(tiles(top, 16, 16) + tiles(_front(front), 16, 8) for top, front in zip(TOPS, FRONTS))
    return out + tiles(_hole, 16, 16) + tiles(lambda x, y: DUNE if 5 < x < 10 and 5 < y < 10 else WHITE, 16, 16) \
        + tiles(lambda x, y: INK if y == 7 else WHITE, 16, 8)


def _slot(top, front):
    def at(x, y):
        if x in (0, 15) or y in (0, 15):
            return INK
        if x in (1, 14) or y in (1, 14):
            return SLATE
        return (top(x, y + 6) if y < 8 else front(x, y - 8)) or GLASS
    return at


def _tnt_slot(x, y):
    """The label over the sticks: the count goes under it."""
    if min(x, y, 15 - x, 15 - y) < 2 or y > 7:
        return _slot(_tnt_top, lambda x, y: EARTH if x % 4 == 3 else RED)(x, y)
    return INK if 3 <= y < 7 and TNT[y - 3][x - 2] == "#" else WHITE


def _frame(x, y):
    return WHITE if x in (0, 1, 14, 15) or y in (0, 1, 14, 15) else CLEAR


def _aim(x, y):
    near = lambda v: v < 5 or v > 10
    edge, inner = x in (0, 15) or y in (0, 15), x in (1, 14) or y in (1, 14)
    return (WHITE if edge else INK if inner else CLEAR) if near(x) and near(y) else CLEAR


CRACKS = ((7, 7, 0), (8, 6, 0), (6, 8, 0), (9, 5, 0), (7, 9, 0), (9, 8, 1), (10, 9, 1), (10, 4, 1), (5, 8, 1), (4, 7, 1), (7, 10, 1),
          (8, 11, 1), (11, 4, 2), (12, 3, 2), (3, 7, 2), (2, 6, 2), (8, 12, 2), (9, 13, 2), (11, 10, 2), (12, 10, 2), (6, 5, 2), (5, 4, 2),
          (4, 3, 3), (3, 2, 3), (13, 2, 3), (13, 11, 3), (14, 12, 3), (1, 5, 3), (9, 14, 3), (4, 9, 3), (3, 10, 3), (2, 11, 3), (5, 11, 3),
          (12, 7, 3), (13, 6, 3), (7, 3, 3), (7, 2, 3))


def _crack(stage):
    marks = {(x, y) for x, y, when in CRACKS if when <= stage}
    return lambda x, y: INK if (x, y) in marks or (x - 1, y) in marks else CLEAR


def _blast(stage):
    def at(x, y):
        far = (2 * x - 15) ** 2 + (2 * y - 15) ** 2 + (noise(x // 2, y // 2, 40 + stage) & 63)
        size = (110, 230, 270)[stage]
        if far > size or (stage == 2 and noise(x // 2, y // 2, 50) & 1):
            return CLEAR
        return (WHITE, DUNE if far > size * 2 // 3 else WHITE, SLATE if far > size // 2 else STONE)[stage]
    return at


def sprites():
    """The hotbar's slots, its frame, what is aimed at, four cracks, three blasts, and a chip of each block."""
    out = b"".join(tiles(_slot(top, front), 16, 16) for top, front in zip(TOPS[:-1], FRONTS))
    out += tiles(_tnt_slot, 16, 16)
    out += tiles(_frame, 16, 16) + tiles(_aim, 16, 16)
    out += b"".join(tiles(_crack(stage), 16, 16) for stage in range(4))
    out += b"".join(tiles(_blast(stage), 16, 16) for stage in range(3))
    for front in FRONTS:
        out += tiles(lambda x, y, front=front: (front(x + 3, y) or GLASS) if 2 <= x < 5 and 2 <= y < 5 else CLEAR, 8, 8)
    return out


def header():
    """asm/rom/minecraft.c's pictures, as C."""
    def words(name, data):
        values = ",".join(f"0x{v:X}" for v in struct.unpack(f"<{len(data) // 4}I", data))
        return f"static const u32 {name}[{len(data) // 4}] = {{{values}}};\n"
    return words("ART_PALETTE", palette()) + words("ART_BLOCKS", background()) + words("ART_SPRITES", sprites())
