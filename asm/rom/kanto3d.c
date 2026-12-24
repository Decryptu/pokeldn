/* Kanto 3D: the FireRed / LeafGreen overworld in first person, live from the game's own map.
 *
 * Loaded at 0x08F40000 (the unused 0xFF tail of every revision 0x0A cartridge) and entered from
 * the overworld's callback1 (asm/resident/kanto3d-hook.s) or MOM's script. This file is the THUMB
 * side, run from ROM: it reads the map once and turns it into something a ray caster can draw
 * (a grid of solids, facades, floor tiles, a palette), then walks, turns and leaves. The renderer
 * is ARM code in IWRAM (kanto3d-hot.c, kanto3d-spans.s).
 *
 * The 2D map is a picture of buildings seen from the front, so a vertical run of solid metatiles
 * is a facade: its bottom metatile stands on the ground and the others stack on top of it. Pixels
 * of the bottom layer that also cover walkable ground are ground, and become transparent; the
 * overhead layer of the walkable cell behind (a tree's crown, a roof's ridge) caps the facade.
 *
 * Memory: EWRAM comes from the largest free block of the game's heap and from
 * gDecompressionBuffer, neither of which holds anything while the field idles. The renderer runs
 * from IWRAM borrowed from gLink (the cable driver) and gRfu (the wireless one), saved and put back. The game's return-to-field routine rebuilds
 * the screen on the way out. VBlankIntr keeps running the sound engine; do not call it from here.
 */

#include "kanto3d.h"

struct Header {
    u32 magic;                      /* "PK3D" */
    u32 entry;
    u32 gmain;
    u32 vmap;
    u32 map_header;                 /* gMapHeader */
    u32 objects;                    /* gObjectEvents */
    u32 avatar;                     /* gPlayerAvatar */
    u32 sb1ptr;                     /* &gSaveBlock1Ptr */
    u32 field_lock;                 /* sLockFieldControls */
    u32 cb2_overworld;
    u32 help_disable;               /* gHelpSystemToggleWithRButtonDisabled */
    u32 iwram;                      /* 4 KiB to borrow */
    u32 flag_get;                   /* FlagGet */
    u32 gfx_info;                   /* gObjectEventGraphicsInfoPointers */
    u32 update_objects;             /* UpdateObjectEventsForCameraUpdate */
    u32 iwram2;                     /* and IWRAM2_BYTES more */
};
#define IWRAM2_BYTES 0x7A0
/* gDma3Requests, the queue of copies the game's VBlank handler makes, on every build. While the rays are
 * cast its start is hot_roof and the rest what they work on; then the code that draws goes over both.
 * The byte after it keeps the handler from taking any of that for a copy to make. */
#define IWRAM3       0x030000C8
#define DMA3_LOCKED  (*(volatile u8 *)(IWRAM3 + IWRAM3_BYTES))
#define HDR ((const volatile struct Header *)0x08F40000)
/* CB2_ReturnToFieldFromDiploma, a return to the field that fades in from black, is this far behind
 * CB2_Overworld in every build. */
#define RETURN_TO_FIELD 0x354

#define REG16(a)        (*(volatile u16 *)(0x04000000 + (a)))
#define REG32(a)        (*(volatile u32 *)(0x04000000 + (a)))
#define REG_DISPCNT     REG16(0x00)
#define REG_BG2CNT      REG16(0x0C)
#define REG_BG2PA       REG16(0x20)
#define REG_BG2PB       REG16(0x22)
#define REG_BG2PC       REG16(0x24)
#define REG_BG2PD       REG16(0x26)
#define REG_BG2X        REG32(0x28)
#define REG_BG2Y        REG32(0x2C)
#define REG_MOSAIC      REG16(0x4C)
#define REG_BLDCNT      REG16(0x50)
#define REG_BLDALPHA    REG16(0x52)
#define REG_BLDY        REG16(0x54)
#define REG_VCOUNT      REG16(0x06)
#define REG_DMA0CNT_H   REG16(0xBA)
#define REG_KEYINPUT    REG16(0x130)

#define KEY_A       0x001
#define KEY_B       0x002
#define KEY_SELECT  0x004
#define KEY_START   0x008
#define KEY_RIGHT   0x010
#define KEY_LEFT    0x020
#define KEY_UP      0x040
#define KEY_DOWN    0x080
#define KEY_R       0x100
#define KEY_L       0x200

#define BG_PAL      ((volatile u16 *)0x05000000)
#define OBJ_PAL     ((volatile u16 *)0x05000200)
#define OAM         ((volatile u16 *)0x07000000)
#define PAGE0       0x06000000
#define PAGE1       0x0600A000
/* OBJ tiles 512 and up, behind the moved tile graphics, are the HUD's. */
#define OBJ_HUD     0x06014000
#define GAME_PAL    0x06009E00      /* between the tiles kept for baking and PAGE1 */
#define ASIDE       0x06004B00      /* behind row 80 of PAGE0: the renderer's rarer parts */
#define FLOOR_NEAR  0x06014900      /* near floor textures: VRAM reads two cycles faster than EWRAM */

/* gDecompressionBuffer: the sky, then what the VBlank handler shares. */
#define SKY         ((u8 *)0x0201C000)
#define SKY_W       320
#define SKY_H       50
struct Shared {
    volatile u32 ticks;             /* VBlanks since the start */
    volatile u16 dispcnt;
    volatile u8 flip;               /* a finished page waits */
    volatile u8 rows;
    volatile u32 frames;            /* pages shown */
    volatile s16 pa, pb;            /* HUD map rotation */
    volatile u16 held, fresh;       /* keys now, and those pressed since last asked */
    volatile u32 flash;             /* frames since a wild Pokemon came, + 1: the screen flashes meanwhile. 0: none did */
};
#define SHARED      ((struct Shared *)0x0201FF80)
#define IN_3D_FLAG  (*(volatile u8 *)0x0203FF7F)

/* How the player goes on when something has to happen in 2D: through a door, talking. The hook
 * calls us every frame while `phase` is set, and the field keeps running underneath. */
struct Auto {
    u8 phase, key, timer, quiet;
    s16 fx, fy;                     /* gSaveBlock1.pos when 3D was left */
    u8 group, num;
    u16 angle;
    s32 x, y;
};
#define AUTO        ((volatile struct Auto *)0x0203FF48)
#define AUTO_WALK   1               /* hold `key` until somewhere else */
#define AUTO_TALK   2               /* press A once */
#define AUTO_BACK   3               /* back to 3D as soon as the field is idle */
#define AUTO_FIGHT  4               /* a wild Pokemon */
#define AUTO_STEP   5               /* the script waiting for a step here */

#define NEED_HEAP       (88 * 1024)
#define FLOOR_SLOTS     54
#define NO_SLOT         255
#define PRIMARY_TILES   640
#define NO_META         0x3FF

struct Tileset {
    u8 isCompressed, isSecondary, pad[2];
    const void *tiles;
    const void *palettes;
    const u16 *metatiles;
    const void *callback;
    const u32 *attributes;
};
struct Layout {
    s32 width, height;
    const u16 *border, *map;
    const struct Tileset *tilesets[2];
};
struct Events {
    u8 objects, warps, coords, bgs;
    const u8 *objectEvents;         /* 0x18 each */
    const struct Warp { s16 x, y; u8 elevation, id, num, group; } *warpEvents;
    const void *coordEvents;
    const u8 *bgEvents;             /* 12 each: x, y, elevation, kind, what */
};
struct MapHeader {
    const struct Layout *layout;
    const struct Events *events;
    const void *scripts, *connections;
    u16 music, layoutId;
    u8 section, cave, weather, type;
};
struct VMap { s32 w, h; u16 *map; };
struct ObjectEvent {
    u8 flags[4];
    u8 spriteId, graphicsId, movementType, trainerType, localId, mapNum, mapGroup, elevation;
    s16 initX, initY, x, y, prevX, prevY;
    u8 facing, ranges, more[10];
};
struct GraphicsInfo {
    u16 tileTag, palTag, reflTag, size;
    s16 width, height;
    u8 slot, tracks, pad[2];
    const void *oam, *subsprites, *anims;
    const struct Image { const u8 *data; u16 size, pad; } *images;
};

/* What a metatile is, worked out once per id. */
#define M_KNOWN     0x01
#define M_CONTENT   0x02            /* shows something besides ground */
#define M_OVERHEAD  0x04            /* its top layer covers the player */
#define M_HOLES     0x08            /* see-through once the ground is gone */
#define M_BLACK     0x10            /* nothing drawn at all: outside a room */
#define M_WATER     0x20
#define M_GRASS     0x40
#define M_TIP       0x80            /* its overhead layer is the top of the tree south of it */

#define STACK_MAX   6
#define FIXED       1               /* a facade's `repeats`: never a building, */
#define PIPE        2               /* its picture on its side, */
#define DESK        3               /* without what is over it, */
#define ROCK        4               /* or whole, whatever counts as ground here, */
#define FLANK       5               /* or only for a building's sides, without the grass before it */
#define BUSH        6               /* the Safari Zone's, without the grass behind it, */
#define SHRUBS      7               /* or only the upper half of that, on the ground */
struct Facade { u8 height, kind; u8 capped, repeats; u16 meta[STACK_MAX]; u8 left, right; };  /* a tree's `repeats`: its width << 4 | which column;
                                       left, right: columns at its edges that nothing is drawn in, see mend() */

struct Person {
    s32 x, y;                       /* 16.16 */
    u8 gfx, facing, moves, seen;    /* facing: 1 south, 2 north, 3 west, 4 east */
    u16 lift;                       /* 1/16 tiles off the ground: a step behind a counter */
    u16 id;                         /* its number on this map, 0 for a neighbour's */
};
#define MAX_PEOPLE  32
#define BAKE_STACK  1024

struct World {
    u32 stack[BAKE_STACK / 4];      /* bake()'s, see bake_apart() */
    const struct VMap *vm;
    const struct MapHeader *map;
    const struct Layout *layout;
    s32 w, h;
    u8 *cells;
    s32 shift;                      /* log2 of the cell grid's stride */
    u8 *meta_info;                  /* M_* by metatile id */
    u8 *slot_of;                    /* floor slot by metatile id */
    u8 *odd;                        /* ODD_* by metatile id, in first person */
    u8 *floor_far;
    s32 slots;
    u16 slot_id[FLOOR_SLOTS], want[FLOOR_SLOTS];     /* whose each is; who should have one, for a moment */
    u16 *mean;                      /* average colours by slot id, 0 until worked out */
    u8 prep;                        /* the prep_ functions are where the renderer goes */
    u8 sea_slot, crowded;           /* crowded: more metatiles around than slots, some share */
    s16 filled_x, filled_y;         /* where the player was when they were last handed out */
    u32 plain;                      /* the metatile walked on most */
    u32 lawn;                       /* the one around most trees */
    struct Facade *facades;
    s32 ids;
    u8 *occ;
    const u8 *front, *deep;         /* by facade id, as in struct Hot */
    const u8 **tex;
    u8 *bg_map, *obj_map;           /* 256 each: hardware palette index -> ours */
    u8 *dark, *haze;                /* 256 each: ours -> shaded */
    u8 *soft;                       /* haze for walls, whose shaded sides want a colour that has a dark twin */
    u8 *arena, *arena_at, *arena_end;   /* the texture ring; [next, lap) is last lap's */
    u8 *arena_next, *arena_lap;
    u32 ground[32];                 /* bitset of bottom-layer tiles seen on walkable cells */
    struct Person people[MAX_PEOPLE];
    s32 npeople;
    const u8 *people_tex[MAX_PEOPLE][3];
    u8 indoor, cave, shade, elevation, surfing, flowers;     /* flowers: which of plant_trees()'s tilesets this is */
    s32 colours;
    const u16 *pal;                 /* ours */
    const u16 *was;                 /* the game's palette, which ours replaces */
    u8 blade[3];                    /* our colours for tall grass: dark, green, light */
    u32 sea, drift;                 /* the commonest metatile of open water, how far it has moved, */
    u8 sea_px[256];                 /* and its picture */
    u8 yellow;                      /* the leaves here are, as in Berry Forest: see is_leaf() */
    u8 grass, afoot;                /* its place in `plant`, or 0; whether the player is at_foot() */
    u8 px[512] __attribute__((aligned(4)));                     /* scratch: the stack is short */
    u8 *mini;                       /* the HUD map's colour of every cell, | struct Decor.map */
    struct Part *part;              /* by facade id */
    u16 plant[PLANTS];              /* metatiles that are drawn standing */
};

#include "kanto3d-odd.h"
static const s16 SIN[320];
static const u16 RECIP[1024];
extern const u32 __vox_start[], __vox_end[], __hot_start[], __hot_end[], __prep_start[], __prep_end[], __roof_start[], __roof_end[], __extra_start[], __extra_end[], __floor_start[], __floor_end[], __aside_start[], __aside_end[], __live_start[], __live_end[], __mix_start[], __mix_end[];

/* There is no .bss: the one global pointer follows struct Shared. */
#define W           (*(struct World **)0x0201FFE0)

static void copy32(void *d, const void *s, u32 bytes) {
    volatile u32 *o = d; const u32 *i = s;
    for (bytes >>= 2; bytes; bytes--) *o++ = *i++;
}
static void copy16(void *d, const u8 *s, u32 bytes) {            /* OBJ VRAM ignores byte writes */
    volatile u16 *o = d;
    for (; bytes; bytes -= 2, s += 2) *o++ = (u16)(s[0] | s[1] << 8);
}
static void fill32(void *d, u32 v, u32 bytes) {
    volatile u32 *o = d;
    for (bytes >>= 2; bytes; bytes--) *o++ = v;
}

/* ---- metatiles --------------------------------------------------------------------------- */

static inline const struct Tileset *tileset_of(u32 meta) {
    return W->layout->tilesets[meta >= PRIMARY_TILES];
}
static inline u32 attributes(u32 meta) {
    const struct Tileset *t = tileset_of(meta);
    if (!t || !t->attributes || meta == NO_META) return 0;
    return t->attributes[meta >= PRIMARY_TILES ? meta - PRIMARY_TILES : meta];
}
static inline u32 behaviour(u32 meta) { return attributes(meta) & 0x1FF; }
#define MB_COUNTER 0x80
static inline u32 layer_type(u32 meta) { return (attributes(meta) >> 29) & 3; }
static inline const u16 *entries(u32 meta) {
    return tileset_of(meta)->metatiles + (meta >= PRIMARY_TILES ? meta - PRIMARY_TILES : meta) * 8;
}
#define PREPARE(fn) (HDR->iwram + ((u32)(fn) - (u32)__prep_start))
static void compose(u32 meta, u32 mode, u8 *out) {
    typedef void (*Fn)(const u16 *, u32, const u32 *, u8 *);
    ((Fn)(W->prep ? PREPARE(prep_compose) : HDR->iwram2 + ((u32)hot_compose - (u32)__floor_start)))(entries(meta), mode, W->ground, out);
}

static inline u32 block_at(s32 x, s32 y) {
    if ((u32)x >= (u32)W->w || (u32)y >= (u32)W->h) return NO_META;
    return W->vm->map[y * W->w + x];
}
static inline u32 meta_at(s32 x, s32 y) { return block_at(x, y) & 0x3FF; }
static inline u32 info_at(s32 x, s32 y) {
    const u32 m = meta_at(x, y);
    return m == NO_META ? 0 : W->meta_info[m];
}
static inline int collides(s32 x, s32 y) { return (block_at(x, y) >> 10) & 3; }

/* Leaves have little blue in them, unlike the grass around a tree in its picture. The Berry Forest's are yellow. */
static int is_leaf(u32 c) {
    const s32 r = c & 31, g = c >> 5 & 31, b = c >> 10 & 31;
    return (g > r + 1 || (W->yellow && g + 1 >= r)) && b * 5 <= g * 3 + 2;
}
static int is_green(u32 c) {
    const s32 r = c & 31, g = c >> 5 & 31, b = c >> 10 & 31;
    return g > r + 2 && g > b + 1;
}
/* The ground in the picture of one of the Safari Zone's trees, whose leaves, trunk and outlines all have less blue. */
static int is_mint(u32 c) {
    const s32 g = c >> 5 & 31, b = c >> 10 & 31;
    return g > 14 && b * 3 > g * 2;
}
static int is_bark(u32 c) {
    const s32 r = c & 31, g = c >> 5 & 31, b = c >> 10 & 31;
    return c && r >= g && r - g < 6 && b + 3 >= g;
}

/* A tree's: its picture ends in the shade around the trunk, seen from above. Here the crown is rounded off
 * and the trunk goes down to the ground, TREE_SINK rows higher up. One of the Safari Zone's (SAFARI) shows its
 * trunk and the bushes around it as they are; its picture is a few rows higher, and those come from a fourth metatile. */
#define TREE_SINK   5
#define SAFARI      3               /* a tree's `capped`: 1, or 2 for the fountain, or this */
__attribute__((minsize)) static void tree_picture(const struct Facade *f, u32 r, u8 *px) {
    u8 *const raw = W->px + 256;
    u32 have = 99;
    const s32 strip = f->repeats & 15, wide = f->repeats >> 4, safari = f->capped == SAFARI;
    for (s32 y = 0; y < 16; y++) {
        const s32 t = (s32)(f->height - 1u - r) * 16 + y - TREE_SINK + safari, v = t & 15;
        u8 *const o = px + y * 16;
        const u32 row = f->height - 1u - (u32)(t >> 4);
        if (safari) {
            if (row != have) { have = row; compose(f->meta[row], row == 3 ? COMPOSE_CAP : COMPOSE_FLOOR, raw); }
            for (s32 x = 0; x < 16; x++) {
                const u32 c = raw[v * 16 + x];
                s32 off = strip * 16 + x - 24;
                if (off < 0) off = -1 - off;
                o[x] = is_mint(W->was[c]) || (row == 1 && v > 6 && v < 15 && off > 12) ? 0 : (u8)c;     /* bushes farther back */
            }
            continue;
        }
        if (t >= 0 && row != have) { have = row; compose(f->meta[row], COMPOSE_FLOOR, raw); }
        for (s32 x = 0; x < 16; x++) {
            u32 c = t < 0 ? 0 : raw[v * 16 + x];
            const u32 rgb = W->was[c];
            if (!is_leaf(rgb) || (W->yellow && (rgb >> 5 & 31) > (rgb & 31) + 1 && rgb >> 10 > 7)) c = 0;     /* the ground's edge shows among yellow */
            if (t >= 0 && !row) {
                s32 off = 2 * (strip * 16 + x) + 1 - wide * 16;
                if (off < 0) off = -off;
                if (v >= 7 - (off * off >> (wide == 3 ? 8 : 7))) c = 0;
                if (v >= 4 && off < 10 && !c)                   /* bark, the column's lowest */
                    for (u32 k = 4; k < 13; k++) if (is_bark(W->was[raw[k * 16 + (u32)x]])) c = raw[k * 16 + (u32)x];
            }
            o[x] = (u8)c;
        }
    }
}

/* A round basin of water, three metatiles by four seen from above: here as low as it looks from beside it, its jet upright. */
__attribute__((minsize)) static void fountain_picture(const struct Facade *f, u32 r, u8 *px) {
    u8 *const raw = W->px + 256;
    const s32 across = (s32)(f->repeats & 15);
    u32 have = 99;
    fill32(px, 0, 256);
    for (u32 jet = 0; jet < 2; jet++)
        for (s32 y = 0; y < 16; y++) {
            const s32 t = (s32)(1 - r) * 16 + y - 12;           /* rows of the basin, */
            const s32 v = jet ? t + 27 : t * 16 / 5 + 3;        /* its picture's; the jet's end in its middle */
            if (v < (jet ? 16 : 0) || v > (jet ? 38 : 63)) continue;
            const u32 m = f->meta[0] + (u32)(v >> 4) * 3 + (u32)across;
            if (m != have) { have = m; compose(m, COMPOSE_SOLID, raw); }
            for (u32 x = 0; x < 16; x++) {
                const u32 c = raw[(v & 15) * 16 + x], rgb = W->was[c];
                if (c && (!jet || (across == 1 && (rgb >> 10 & 31) > 27 && (rgb & 31) > 15))) px[y * 16 + x] = (u8)c;
            }
        }
}

/* By what kind of rock: what its foot, the wall over that and its top look like. The top leans back like a roof. */
static const u16 ROCKS[3][3] = {{0x79, 0x7C, 0x71}, {0x299, 0x299, 0x291}, {0x35C, 0x35C, 0x351}};

/* Row `r` of a rock wall: no two rows alike, and no edge between them. */
__attribute__((minsize)) static void rock_picture(const struct Facade *f, u32 r, u8 *px) {
    const u32 m = f->meta[r], top = f->height - 1u;
    u8 *const raw = W->px + 256;
    compose(m, m == 0x79 ? COMPOSE_CAP : COMPOSE_FLOOR, px);
    if (r == top || (!r && m != ROCKS[0][0] && m != ROCKS[1][0] && m != ROCKS[2][0])) return;
    copy32(raw, px, 256);
    for (u32 y = 0; y < 16; y++) {
        const u32 from = r + 1 < top && y < 4 ? 8 - y : r && y > 12 ? 24 - y : y;
        for (u32 x = 0; x < 16; x++) px[y * 16 + x] = raw[from * 16 + ((x + r * 6) & 15)];
    }
}

/* The foot of a front that ends half way down its cell, each column drawn out to the ground. */
__attribute__((minsize)) static void foot_picture(u8 *px) {
    for (u32 x = 0; x < 16; x++) {
        u32 rows = 16;
        while (rows && !px[(rows - 1) * 16 + x]) rows--;
        if (rows > 3) for (u32 y = 16; y--; ) px[y * 16 + x] = px[(y * rows >> 4) * 16 + x];
    }
}

/* A rail that runs north, seen from above: from its side, half as tall again as it is wide. */
__attribute__((minsize)) static void pipe_picture(u32 m, u8 *px) {
    u8 *const raw = W->px + 256;
    u32 from = 16, to = 0;
    compose(m, COMPOSE_SOLID, raw);
    fill32(px, 0, 256);
    for (u32 i = 0; i < 256; i++) if (raw[i]) { if ((i & 15) < from) from = i & 15; if ((i & 15) >= to) to = (i & 15) + 1; }
    const u32 tall = (to - from) * 3 >> 1;
    for (u32 y = 0; y < tall && y < 16; y++) for (u32 x = 0; x < 16; x++) px[(16 - tall + y) * 16 + x] = raw[x * 16 + from + y * 2 / 3];
}

/* A cell that stands up from the ground. */
#define BRICKS      0x5D            /* of the gates' walls; Viridian Forest's has some that one could walk on */
static inline int solid(s32 x, s32 y) {
    const u32 b = block_at(x, y);
    if ((b & 0x3FF) == NO_META || !((b >> 10) & 3 || ((b & 0x3FF) == BRICKS && !W->indoor))) return 0;
    return (W->meta_info[b & 0x3FF] & (M_CONTENT | M_WATER)) == M_CONTENT;
}

__attribute__((minsize)) static void survey(u8 *used) {
    u8 *const px = W->px;
    const s32 n = W->w * W->h;
    const u16 *map = W->vm->map;
    /* ground first: which tiles lie under the cells one can walk on */
    for (s32 i = 0; i < n; i++) {
        const u32 b = map[i], m = b & 0x3FF;
        if (m == NO_META || (b & 0xC00) || W->meta_info[m]) continue;
        W->meta_info[m] = M_KNOWN;
        if (!W->indoor && (behaviour(m) - 0x60u < 16 || m == BRICKS)) continue;     /* a doorway is made of its wall */
        const u16 *e = entries(m);
        for (u32 q = 0; q < 4; q++) W->ground[(e[q] & 0x3FF) >> 5] |= 1u << (e[q] & 31);
    }
    for (u32 m = 0; m < 1024; m++) W->meta_info[m] = 0;
    u16 *const seen_times = (u16 *)W->arena;                    /* nothing is baked yet */
    fill32(seen_times, 0, 2048);
    W->plain = W->sea = NO_META;
    for (s32 i = 0; i < n; i++) {
        const u32 b = map[i], m = b & 0x3FF;
        if (m == NO_META) continue;
        if (!(b & 0xC00) && layer_type(m) == 1 && behaviour(m) - 0x10u > 11 && ++seen_times[m] > (W->plain == NO_META ? 0 : seen_times[W->plain]))
            W->plain = m;
        if (behaviour(m) - 0x10u < 12 && layer_type(m) == 1 && ++seen_times[m] > (W->sea == NO_META ? 0 : seen_times[W->sea])) W->sea = m;
        if (W->meta_info[m]) continue;
        u32 info = M_KNOWN;
        const u32 beh = behaviour(m);
        if (beh >= 0x10 && beh <= 0x1B) info |= M_WATER;
        if (beh == 0x02) info |= M_GRASS;
        compose(m, COMPOSE_FLOOR, px);
        const u32 lit = ((u32 (*)(const u8 *, const u16 *, u8 *))PREPARE(prep_lit))(px, W->was, used);
        if (!lit || (W->indoor && lit < 150 && (b & 0xC00))) {  /* also the far end of a doormat */ W->meta_info[m] = M_KNOWN | M_BLACK; continue; }
        compose(m, COMPOSE_SOLID, px);
        u32 (*const drawn)(const u8 *) = (u32 (*)(const u8 *))PREPARE(prep_drawn);
        const u32 seen = drawn(px);
        if (seen > 12) info |= M_CONTENT;
        if (seen < 236) info |= M_HOLES;
        if (layer_type(m) != 1) {
            compose(m, COMPOSE_CAP, px);
            if (drawn(px)) info |= M_OVERHEAD;
        }
        W->meta_info[m] = (u8)info;
    }
}

/* ---- palette ------------------------------------------------------------------------------ */

#define PAL_SKY     (PAL_BASE + 2 * PAL_MAX)
#define PAL_EXTRA   (PAL_SKY + 16)

static inline s32 distance(u32 a, u32 b) {
    const s32 r = (s32)(a & 31) - (s32)(b & 31);
    const s32 g = (s32)((a >> 5) & 31) - (s32)((b >> 5) & 31);
    const s32 l = (s32)((a >> 10) & 31) - (s32)((b >> 10) & 31);
    return 2 * r * r + 4 * g * g + l * l;
}
static u32 mix(u32 a, u32 b, u32 t) {                           /* t of 32 parts b */
    u32 r = 0;
    for (u32 s = 0; s < 15; s += 5)
        r |= ((((a >> s) & 31) * (32 - t) + ((b >> s) & 31) * t + 16) >> 5) << s;
    return r;
}
static u32 nearest(const u16 *pal, u32 from, u32 to, u32 colour, s32 *how) {
    if (W->prep) return ((u32 (*)(const u16 *, u32, u32, u32, s32 *))PREPARE(prep_nearest))(pal, from, to, colour, how);
    u32 best = from; s32 bd = 0x7FFFFFFF;
    for (u32 i = from; i < to; i++) {
        const s32 d = distance(pal[i], colour);
        if (d < bd) { bd = d; best = i; if (!d) break; }
    }
    if (how) *how = bd;
    return best;
}

static const u16 SKY_DAY[16] = {
    0x7E8C, 0x7EAD, 0x7ECE, 0x7EF0, 0x7F12, 0x7F34, 0x7F56, 0x7F78, 0x7F9A, /* zenith to horizon */
    0x7FFF, 0x7FBD, 0x7F7B,                                     /* clouds */
    0x5F0F, 0x4ECB, 0x4287,                                     /* far hills */
    0x0000,
};
static const u16 SKY_WOODS[16] = {
    0x0CC2, 0x0CE3, 0x1104, 0x1525, 0x1946, 0x1D67, 0x2188, 0x25A9, 0x29CA,
    0x1D67, 0x1946, 0x1525, 0x1525, 0x1104, 0x0CE3, 0x0000,
};
static const u16 SKY_CAVE[16] = {                               /* rock, darker the farther */
    0x1D2A, 0x1909, 0x14E8, 0x14C7, 0x10A6, 0x0C85, 0x0C64, 0x0863, 0x0843,
    0x0C64, 0x0863, 0x0843, 0x0843, 0x0843, 0x0843, 0x0000,
};
static const u16 SKY_ROOM[16] = {
    0x4E95, 0x4A74, 0x4653, 0x4232, 0x3E11, 0x39F0, 0x35CF, 0x31AE, 0x2D8D,
    0x4E95, 0x4A74, 0x4653, 0x2D8D, 0x2D8D, 0x2D8D, 0x0000,
};

static const u16 *sky_palette(void) {
    return W->indoor ? SKY_ROOM : W->cave ? SKY_CAVE : W->shade ? SKY_WOODS : SKY_DAY;
}

/* Fit the colours in use, their dark halves, the sky and the haze into 256 entries. */
__attribute__((minsize)) static void build_palette(const u8 *used, u16 *pal) {
    static const u8 STEPS[] = {0, 4, 10, 20, 36, 60, 100};
    s32 n = 0;
    for (u32 step = 0; step < sizeof STEPS; step++) {           /* merge more until they fit */
        n = 0;
        for (u32 i = 1; i < 256 && n <= PAL_MAX; i++) {
            if (!used[i] || !(i & 15)) continue;
            const u32 c = W->was[i] & 0x7FFF;
            s32 d = 0x7FFFFFFF;
            u32 at = n ? nearest(pal, PAL_BASE, PAL_BASE + (u32)n, c, &d) : 0;
            if (d > STEPS[step]) {
                if (n == PAL_MAX) { n++; break; }
                at = PAL_BASE + (u32)n++;
                pal[at] = (u16)c;
            }
            W->bg_map[i] = (u8)at;
        }
        if (n <= PAL_MAX - 16) break;                           /* leave some for people */
    }
    if (n > PAL_MAX) n = PAL_MAX;
    for (u32 i = 1; i < 256; i++) {                             /* slots 0..5: player and people */
        if (!(i & 15)) continue;
        const u32 c = OBJ_PAL[i] & 0x7FFF;
        s32 d;
        u32 at = nearest(pal, PAL_BASE, PAL_BASE + (u32)n, c, &d);
        if (d > 12 && n < PAL_MAX && i < 96) { at = PAL_BASE + (u32)n++; pal[at] = (u16)c; }
        W->obj_map[i] = (u8)at;
    }
    W->colours = n;
    for (s32 i = 0; i < PAL_MAX; i++) {
        const u32 c = i < n ? pal[PAL_BASE + i] : 0;
        pal[PAL_BASE + i] = (u16)c;
        pal[PAL_BASE + PAL_MAX + i] = (u16)mix(c, W->cave ? 0 : 0x2042, 11);
        W->dark[PAL_BASE + i] = (u8)(PAL_BASE + PAL_MAX + i);
    }
    const u16 *sky = sky_palette();
    for (u32 i = 0; i < 16; i++) pal[PAL_SKY + i] = sky[i];
    u32 extra = PAL_EXTRA;
    const u32 far = sky[8];
    for (s32 i = 0; i < n; i++) {
        const u32 c = mix(pal[PAL_BASE + i], far, W->cave ? 14 : 7);
        s32 d;
        u32 at = nearest(pal, PAL_BASE, extra, c, &d);
        if (d > 24 && extra < 256) { at = extra++; pal[at] = (u16)c; }
        W->haze[PAL_BASE + i] = (u8)at;
        if (W->soft) W->soft[PAL_BASE + i] = (u8)nearest(pal, PAL_BASE, PAL_BASE + (u32)n, mix(pal[PAL_BASE + i], far, 3), 0);
    }
    pal[0] = 0;
}

/* ---- facades ------------------------------------------------------------------------------ */

static u32 facade_id(const struct Facade *f) {
    for (s32 i = 1; i <= W->ids; i++) {
        const struct Facade *g = &W->facades[i];
        if (g->height != f->height || g->kind != f->kind || g->capped != f->capped || g->repeats != f->repeats) continue;
        u32 k = 0;
        while (k < f->height && g->meta[k] == f->meta[k]) k++;
        if (k == f->height) return (u32)i;
    }
    if (W->ids == MAX_IDS) return (u32)MAX_IDS;
    W->facades[++W->ids] = *f;
    return (u32)W->ids;
}

#define BARE_CELL   254             /* solid, but nothing stands there; 0 once all is built */
static inline u8 *cell(s32 x, s32 y) { return W->cells + ((y + 1) << W->shift) + x + 1; }

static int nothing(s32 x, s32 y) { return meta_at(x, y) == NO_META || (info_at(x, y) & M_BLACK); }

static inline u32 odd_at(s32 x, s32 y) { const u32 m = meta_at(x, y); return m == NO_META ? 0 : W->odd[m]; }

static int is_rock(s32 x, s32 y) { return odd_at(x, y) - ODD_ROCK_W <= ODD_EMBER - ODD_ROCK_W; }

/* A cell one can walk on that a building's front reaches down to: an open doorway, or where the front stands back a little
 * beside the entrance. The front goes on there, as flat as the rest; one only walks through the doorway. */
static int in_front(s32 x, s32 y) {
    if (!W->odd || W->indoor || W->cave || y < 1 || collides(x, y) || !solid(x, y - 1) || is_rock(x, y - 1)) return 0;
    return behaviour(meta_at(x, y)) == 0x60 || odd_at(x, y) == ODD_FOOT;
}

/* Solid, and no tree of plant_trees() nor anything of odd_cells(). */
static int stands(s32 x, s32 y) { return (solid(x, y) || in_front(x, y)) && !*cell(x, y); }

/* Whether metatile `m` is mostly leaves. */
static int leafy(u32 m) {
    u32 n = 0;
    compose(m, COMPOSE_FLOOR, W->px);
    for (u32 i = 0; i < 256; i++) n += is_leaf(W->was[W->px[i]]);
    return n > 140;
}

/* 1 for the left half of the foot of a tree, 2 for the right one. */
static u32 foot_at(s32 x, s32 y) {
    const u32 m = meta_at(x, y);
    return (m & ~0x33u) == 0x04 && m - 0x14u < 0x14 ? 1 + (m & 1) : 0;
}

/* The game's trees stand on two or three cells by two and are one picture three metatiles high, which the
 * tree in front of it covers in part. Whole, by the numbers of the outdoor tileset: 1C to 1F are the middle
 * of a tree, FA and FB one in water; of Viridian Forest's and the Pattern Bush's, 290 to 292 and 2A0 to 2A2;
 * the Safari Zone's, whose middle has one of SAFARI_MIDDLE in each column, over a crown of SAFARI_CROWN. */
static const u16 SAFARI_MIDDLE[3][5] = {{0x305, 0x30B, 0x2F5, 0x320, 0x320}, {0x306, 0x2F6, 0x321, 0x321, 0x321}, {0x307, 0x30C, 0x2F7, 0x2FC, 0x322}};
static const u16 SAFARI_CROWN[] = {0x2FD, 0x2FE, 0x2FF, 0x304, 0x318, 0x319, 0x31A, 0x31D, 0x31E, 0x31F, 0x323};
/* The fence before one has its grass and the top of the tree in its picture: the same fence without. */
#define FENCE       0xE6
static u32 fenced(u32 m) { return m - 0x308 < 3 && W->flowers & 16 ? FENCE : m; }
/* How many columns of such a tree start at (x,y): the map may end in the middle of one. */
static int safari_tree(s32 x, s32 y) {
    int n = 0;
    for (s32 i = 0; i < 3; i++) {
        const u32 m = meta_at(x + i, y);
        if (m == NO_META) continue;
        u32 k = 0;
        while (k < 5 && SAFARI_MIDDLE[i][k] != m) k++;
        if (k == 5) return 0;
        n++;
    }
    return n;
}
__attribute__((minsize)) static void plant_trees(void) {
    static const u16 PICTURE[8][4] = {{0x26, 0x1E, 0x0E}, {0x27, 0x1F, 0x0F},
                                      {0x2A3, 0x2A0, 0x288}, {0x2A4, 0x2A1, 0x299}, {0x2A5, 0x2A2, 0x28A},
                                      {0x30D, 0x305, 0x318, 0x308}, {0x30E, 0x306, 0x319, 0x309}, {0x30F, 0x307, 0x31A, 0x30A}};
    u8 first[5] = {0};                                          /* by kind, its width or 4: its picture's facade, */
    u8 parts[5][2] = {{0}};                                     /* and, by depth, its first cell's */
    W->yellow = W->shade && !leafy(0x291);
    const u32 kinds = (leafy(0x1E) && leafy(0x1D) ? 4u : 0) | (leafy(0x291) && leafy(0x2A1) ? 8u : 0)
        | (leafy(0x2FE) && leafy(0x319) ? 16u : 0);
    W->flowers = (u8)kinds;
    if (!(kinds & 8)) W->yellow = 0;
    if (!kinds) return;
    for (s32 y = 0; y < W->h; y++)
        for (s32 x = kinds & 16 ? -2 : 0; x + 1 < W->w; x++) {
            const u32 m = meta_at(x, y), n = meta_at(x + 1, y);
            u32 wide = 0, kind;
            if (kinds & 16 && safari_tree(x, y)) { wide = 3; kind = 4; goto found; }
            if (x < 0 || !collides(x, y) || *cell(x, y)) continue;
            const int left = m == 0x1C || m == 0x1E || m == 0xFA, right = n == 0x1D || n == 0x1F || n == 0xFB;
            /* one half may be a metatile of the town's own, over an ordinary foot */
            if ((left && right) || (left && collides(x + 1, y) && foot_at(x + 1, y + 1) == 2)
                || (right && foot_at(x, y + 1) == 1)) wide = 2;
            else if ((m == 0x290 || m == 0x2A0) && (n == 0x291 || n == 0x2A1) && x + 2 < W->w
                     && (meta_at(x + 2, y) == 0x292 || meta_at(x + 2, y) == 0x2A2)) wide = 3;
            kind = wide;
            if (!wide || !(kinds >> wide & 1)) continue;
        found:;
            u32 deep = 2;
            for (s32 i = 0; i < (s32)wide; i++) if (meta_at(x + i, y) != NO_META && (!collides(x + i, y + 1) || !solid(x + i, y + 1))) deep = 1;
            if (!parts[kind][deep - 1]) {
                if ((u32)W->ids + wide * (deep + 1) > MAX_IDS) continue;
                if (!first[kind]) {
                    first[kind] = (u8)(W->ids + 1);
                    for (u32 i = 0; i < wide; i++) {
                        struct Facade *const f = &W->facades[++W->ids];
                        f->height = 3;
                        f->kind = KIND_TREE;
                        f->capped = kind == 4 ? SAFARI : 1;
                        f->repeats = (u8)(wide << 4 | i);
                        for (u32 k = 0; k < 4; k++) f->meta[k] = PICTURE[(kind == 4 ? 5 : kind == 3 ? 2 : 0) + i][k];
                    }
                }
                parts[kind][deep - 1] = (u8)(W->ids + 1);
                for (u32 j = 0; j < deep; j++) for (u32 i = 0; i < wide; i++) {
                    W->facades[++W->ids] = W->facades[first[kind]];
                    struct Part *const p = &W->part[W->ids];
                    p->id = first[kind];
                    p->wide = (u8)wide;
                    p->ox = (s8)(wide - 1 - 2 * i);
                    p->oy = (s8)(deep - 1 - 2 * j);
                    p->back = (s32)((j << W->shift) + i);
                }
            }
            for (u32 j = 0; j < deep; j++) for (u32 i = 0; i < wide; i++)
                if (kind != 4 || meta_at(x + (s32)i, y) != NO_META) *cell(x + (s32)i, y + (s32)j) = (u8)(parts[kind][deep - 1] + j * wide + i);
        }
    if (kinds & 16) for (u32 i = 0; i < sizeof SAFARI_CROWN / 2; i++) W->odd[SAFARI_CROWN[i]] = ODD_FOUNTAIN_RIM;       /* plain floor under them */
    if (kinds & 16) for (u32 m = 0x308; m < 0x30B; m++) { W->odd[m] = ODD_LOW; W->meta_info[m] |= M_HOLES; }
    for (s32 y = 1; y < W->h; y++)                              /* where only their tops are */
        for (s32 x = 0; x < W->w; x++) {
            const u32 id = *cell(x, y), m = meta_at(x, y - 1);
            if (!id || id == END_CELL || W->part[id].back >= 1 << W->shift || *cell(x, y - 1)) continue;
            if (m == 0x288 || m == 0x299 || m == 0x28A || (kinds & 16 && W->odd[m] == ODD_FOUNTAIN_RIM)) *cell(x, y - 1) = BARE_CELL;
            else if (m != NO_META && layer_type(m) != 1) W->meta_info[m] |= M_TIP;
        }
}

/* Which of the metatiles here are in ODD. */
__attribute__((minsize)) static void find_odd(void) {
    for (u32 m = 0; m < NO_META; m++) {
        if (!(W->meta_info[m] & M_KNOWN)) continue;
        const u16 *e = entries(m);
        u32 n = 0, low = 0, high = sizeof ODD / 4;
        for (u32 i = 0; i < 8; i++) n = (n ^ e[i]) * ODD_MUL;
        n &= ~0xFFu;
        while (low < high) { const u32 mid = (low + high) >> 1; if (ODD[mid] < n) low = mid + 1; else high = mid; }
        if (low < sizeof ODD / 4 && !((ODD[low] ^ n) >> 8)) W->odd[m] = (u8)ODD[low];
    }
}

static u8 odd_facade(u32 height, u32 kind, u32 how, u32 a, u32 b, u32 c) {
    struct Facade f = {0};
    f.height = (u8)height;
    f.kind = (u8)kind;
    f.repeats = (u8)how;
    f.capped = kind == KIND_BILLBOARD || kind == KIND_THIN_H;
    f.meta[0] = (u16)a;
    f.meta[1] = (u16)b;
    f.meta[2] = (u16)c;
    return (u8)facade_id(&f);
}
static u8 rock_facade(u32 foot, u32 kind, int upper) {
    struct Facade f = {0};
    f.height = (u8)(upper ? 4 : 3);
    f.repeats = ROCK;
    f.meta[0] = (u16)foot;
    f.meta[1] = f.meta[2] = ROCKS[kind][1];
    f.meta[f.height - 1] = ROCKS[kind][2];
    return (u8)facade_id(&f);
}
static u32 rock_kind(s32 x, s32 y) { const u32 o = odd_at(x, y); return o == ODD_CAVE ? 1 : o == ODD_EMBER ? 2 : 0; }

/* What stands otherwise than a wall seen from the south. Rock is a wall all around, higher where it stands
 * on more rock; what is set into it, a way in or a ladder, keeps its picture at the foot.
 * Every map with such cells has the colours of ROCKS, even where it has not got the metatiles. */
__attribute__((minsize)) static void odd_cells(void) {
    static const u16 BESIDE[] = {0xE7, 0xE6, 0x30D, 0x87, 0x8F, 0x97};      /* what such a fence or ledge looks like from the south */
    for (s32 y = 0; y < W->h; y++)
        for (s32 x = 0; x < W->w; x++) {
            const u32 m = meta_at(x, y), odd = odd_at(x, y);
            u8 *const c = cell(x, y);
            if (*c) continue;
            if (W->flowers & 16 && collides(x, y)) {
                if (m == 0x2F4 || m == 0x29F) *c = odd_facade(1, KIND_BILLBOARD, BUSH, 0x2F4, 0, 0);
                else if (m - 0x315 < 3) *c = odd_facade(1, KIND_BILLBOARD, SHRUBS, m, 0, 0);
            }
            if (*c) continue;
            if (y && !is_rock(x, y) && is_rock(x, y - 1)
                && (behaviour(m) == 0x60 || (W->cave && collides(x, y) && !(W->meta_info[m] & (M_HOLES | M_WATER | M_BLACK)))))
                *c = rock_facade(m, rock_kind(x, y - 1), 0);
            if (*c) continue;
            const int awning = odd == ODD_AWNING || (odd_at(x - 1, y) == ODD_AWNING && odd_at(x + 1, y) == ODD_AWNING);
            if (!odd && !awning) continue;
            if (odd <= ODD_DESK_SEAT || awning) {
                if (collides(x, y)) continue;
                *c = awning ? odd_facade(3, KIND_THIN_H, FIXED, m, meta_at(x, y - 1), meta_at(x, y - 2))
                    : odd_facade(1, KIND_BILLBOARD, odd == ODD_SEAT ? FIXED : DESK, m, 0, 0);
                if (odd) W->meta_info[m] |= M_OVERHEAD;                  /* the floor is what is under it */
            }
            if (!collides(x, y)) continue;
            if (odd == ODD_CROWN) {                             /* behind the tree south of it */
                const u32 id = *cell(x, y + 1);
                if (id && id < BARE_CELL && W->part[id].wide) { *c = BARE_CELL; W->meta_info[m] |= M_OVERHEAD; }
            } else if (is_rock(x, y)) {
                static const s8 OUT[] = {-1, 0, 1, 0, 0, 1, 0, -1};
                const u32 k = (odd - ODD_ROCK_W) * 2, kind = rock_kind(x, y);
                int upper = kind != 0;
                if (kind) { for (s32 i = 0; i < 9 && upper; i++) upper = is_rock(x + i % 3 - 1, y + i / 3 - 1); }
                else upper = odd != ODD_ROCK && is_rock(x + OUT[k], y + OUT[k + 1]) && (k < 4 || (is_rock(x - 1, y) && is_rock(x + 1, y)));
                *c = rock_facade(ROCKS[kind][0], kind, upper);
            } else if (odd == ODD_BUSH || odd == ODD_BUSH_DARK) {   /* one each, however close they are */
                *c = odd_facade(2, KIND_BILLBOARD, FIXED, odd == ODD_BUSH ? 0x295 : 0x2BE, odd == ODD_BUSH ? 0x285 : 0x2BB, 0);
            } else if (odd >= ODD_RAIL_METAL && odd <= ODD_LEDGE_SAND) *c = odd_facade(1, KIND_THIN_V, FIXED, BESIDE[odd - ODD_RAIL_METAL], 0, 0);
            else if (odd == ODD_PIPE) *c = odd_facade(1, KIND_THIN_V, PIPE, m, 0, 0);
            else if (odd == ODD_FOUNTAIN && W->ids + 9 <= MAX_IDS) {
                const u32 first = (u32)W->ids + 1;
                for (u32 i = 0; i < 9; i++) {                   /* its picture, then its cells: see plant_trees() */
                    struct Facade *const f = &W->facades[++W->ids];
                    f->height = 2;
                    f->kind = KIND_TREE;
                    f->capped = 2;
                    f->repeats = (u8)(3 << 4 | i % 3);
                    f->meta[0] = (u16)(m - 3);
                    if (i < 3) continue;
                    struct Part *const p = &W->part[W->ids];
                    p->id = (u8)first;
                    p->wide = 3;
                    p->ox = (s8)(2 - 2 * (i % 3));
                    p->oy = (s8)(3 - 2 * (i / 3));
                    p->back = (s32)(((i / 3 - 1) << W->shift) + i % 3);
                    *cell(x + (s32)(i % 3), y + (s32)(i / 3) - 1) = (u8)W->ids;
                }
            }
        }
}

__attribute__((minsize)) static void build_cells(int trees) {
    fill32(W->cells, 0xFFFFFFFF, (u32)(W->h + 2) << W->shift);
    for (s32 y = 0; y < W->h; y++) for (s32 x = 0; x < W->w; x++) *cell(x, y) = 0;
    if (trees) {
        find_odd();
        plant_trees();
        odd_cells();
    }
    for (s32 x = 0; x < W->w; x++) {
        for (s32 y = W->h - 1; y >= 0; ) {
            if (!stands(x, y)) { y--; continue; }
            struct Facade f = {0};
            s32 run = 1;                                        /* cells this facade covers */
            s32 repeat = 0;
            f.meta[0] = (u16)fenced(meta_at(x, y));
            const int alone = trees && odd_at(x, y) == ODD_LOW;  /* a fence before a wall is no part of it */
            while (!alone && run < STACK_MAX - 1 && stands(x, y - run) && !(trees && odd_at(x, y - run) == ODD_LOW)) {
                const u16 m = (u16)meta_at(x, y - run);
                for (s32 k = 0; k < run; k++) if (f.meta[k] == m) { repeat = run - k; break; }
                if (repeat == 1 && run > 1 && trees && !W->indoor && !W->cave) {     /* a row of a roof or a storey twice, not a wall without end */
                    s32 n = run;
                    while (n < STACK_MAX && stands(x, y - n)) n++;
                    if (n < STACK_MAX) repeat = 0;
                }
                if (repeat) break;
                f.meta[run++] = m;
            }
            s32 height = run;
            if (repeat)                                         /* the same thing over and over: rows of trees, cliffs */
                while (stands(x, y - run) && meta_at(x, y - run) == meta_at(x, y - run + repeat)) run++;
            if (!alone && (info_at(x, y - run) & M_OVERHEAD) && !collides(x, y - run)) {
                f.meta[height++] = (u16)meta_at(x, y - run);
                f.capped = 1;
            }
            if (W->indoor && run > 1 && !repeat && y - run >= 0 && !nothing(x, y - run) && !collides(x, y - run)) {
                height = 1;                                     /* furniture seen from above: a table */
                f.capped = 0;
            }
            for (s32 k = 1; k < run; k++)                       /* a counter running north */
                if (behaviour(meta_at(x, y - k)) == MB_COUNTER) { height = 1; f.capped = 0; }
            f.height = (u8)height;
            f.repeats = repeat != 0;
            if (info_at(x, y) & M_HOLES) {
                const int beside = solid(x - 1, y) || solid(x + 1, y);
                if (run == 1 && beside) f.kind = KIND_THIN_H;
                else if (!beside && run <= 2 && !repeat) f.kind = KIND_BILLBOARD;
                else if (!beside && height <= 2) f.kind = KIND_THIN_V;
            }
            const u8 id = (u8)facade_id(&f);
            for (s32 k = 0; k < run; k++) *cell(x, y - k) = id;
            y -= run;
        }
    }
    for (s32 y = 0; y < W->h; y++) for (s32 x = 0; x < W->w; x++) if (*cell(x, y) == BARE_CELL) *cell(x, y) = 0;
}

/* Row `r`, from the ground, of facade `f`'s metatiles, 0 where one sees through. */
static void picture(const struct Facade *f, u32 r, u8 *px) {
    if (f->kind != KIND_TREE) {
        const u32 m = f->meta[r];
        if (f->repeats == PIPE) { pipe_picture(m, px); return; }
        if (f->repeats == ROCK) { rock_picture(f, r, px); return; }
        compose(m, f->repeats >= BUSH ? COMPOSE_FLOOR : f->capped && r == f->height - 1u ? COMPOSE_CAP : W->meta_info[m] & M_TIP ? COMPOSE_BARE : COMPOSE_SOLID, px);
        if (!r && W->odd && W->odd[m] == ODD_FOOT) foot_picture(px);
        if (f->left | f->right) for (u8 *row = px; row < px + 256; row += 16) {
            for (u32 x = 0; x < f->left; x++) row[x] = row[f->left];
            for (u32 x = 0; x < f->right; x++) row[15 - x] = row[15 - f->right];
        }
        if (f->repeats == DESK) fill32(px, 0, 5 * 16);
        if (f->repeats >= BUSH) for (s32 i = 255; i >= 0; i--) {
            const s32 from = f->repeats == BUSH ? i : i - 8 * 16;
            px[i] = from < 0 || is_mint(W->was[px[from]]) ? 0 : px[from];
        }
        if (f->repeats == FLANK && !r) for (u32 x = 0; x < 16; x++) {
            u32 y = 0;
            while (y < 15 && is_green(W->was[px[y * 16 + x]])) y++;
            u8 last = px[y * 16 + x];
            for (y = 0; y < 16; y++) if (is_green(W->was[px[y * 16 + x]])) px[y * 16 + x] = last; else last = px[y * 16 + x];
        }
        return;
    }
    (f->capped == 2 ? fountain_picture : tree_picture)(f, r, px);
}

/* A ring of textures: the oldest make room. Each starts with where its pointer is kept. */
static u8 *arena_take(u32 bytes, const u8 **owner) {
    bytes = ((bytes + 3) & ~3u) + 8;
    if (W->arena_at + bytes > W->arena_end) {                   /* next lap; nothing of the last is dropped yet */
        while (W->arena_next < W->arena_lap) {
            const u32 *old = (const u32 *)W->arena_next;
            *(const u8 **)old[0] = 0;
            W->arena_next += old[1];
        }
        W->arena_lap = W->arena_at;
        W->arena_at = W->arena_next = W->arena;
    }
    while (W->arena_next < W->arena_at + bytes && W->arena_next < W->arena_lap) {
        const u32 *old = (const u32 *)W->arena_next;
        *(const u8 **)old[0] = 0;
        W->arena_next += old[1];
    }
    u32 *p = (u32 *)W->arena_at;
    p[0] = (u32)owner;
    p[1] = bytes;
    W->arena_at += bytes;
    return (u8 *)(p + 2);
}

/* Paint facade `id` by columns, top texel first: 16x16 a metatile, or 8x8 and hazed when far. */
__attribute__((used)) static const u8 *bake(u32 id, u32 far) {
    const struct Facade *f = &W->facades[id];
    const u32 tall = (u32)f->height << 4;
    const u8 *map = W->bg_map, *const haze = f->kind || W->cave || !W->soft ? W->haze : W->soft;
    u8 *const px = W->px;
    u8 *tex = arena_take(far ? tall << 2 : tall << 4, &W->tex[id * 2 + far]);
    for (u32 r = 0; r < f->height; r++) {
        picture(f, f->height - 1u - r, px);
        if (far) {
            for (u32 y = 0; y < 8; y++) {
                const u8 *in = px + (y << 5);
                u8 *o = tex + (r << 3) + y;
                for (u32 x = 0; x < 8; x++, in += 2, o += tall >> 1) {
                    const u32 k = (x ^ y) & 1, c = in[k] ? in[k] : in[17 - k];
                    *o = c ? haze[map[c]] : 0;
                }
            }
        } else {
            for (u32 x = 0; x < 16; x++) {
                const u8 *in = px + x;
                u8 *o = tex + x * tall + (r << 4);
                for (u32 y = 0; y < 16; y++, in += 16) *o++ = map[*in];
            }
        }
    }
    /* what counts as hiding the view must hide it: close pinholes, and the cracks halving leaves */
    const u32 rows = far ? tall >> 1 : tall;
    for (u32 x = 0; x < (far ? 8u : 16u); x++) {
        const u8 *o = W->occ + (id << 4) + (far ? x * 2 : x);
        const u32 a = o[0], b = far ? o[1] : a;
        if (!(a | b)) continue;                                 /* one is enough: the other relies on it */
        const u32 hides = (a & 127) > (b & 127) ? a & 127 : b & 127;
        u8 *t = tex + x * rows, last = 0;
        u32 y = (tall - hides) >> far, end = rows;
        if ((a | b) & OCC_GAP) while (end > y && !t[end - 1]) end--;
        for (u32 k = y; k < end && !last; k++) last = t[k];
        for (; y < end; y++) if (t[y]) last = t[y]; else t[y] = last;
    }
    W->tex[id * 2 + far] = tex;
    return tex;
}

/* bake() for the renderer, which calls it from deep down: IWRAM's stack ends at the sound driver's memory and
 * an interrupt mixes sound on top of whatever is there, so it gets one of its own. */
__attribute__((naked)) static const u8 *bake_apart(u32 id, u32 far) {
    __asm__("push {r4, r5, lr}\n mov r5, sp\n ldr r4, =0x0201FFE0\n ldr r4, [r4]\n movs r3, #128\n lsls r3, r3, #3\n"
            " adds r4, r4, r3\n mov sp, r4\n bl bake\n mov sp, r5\n pop {r4, r5}\n pop {r1}\n bx r1\n .pool\n");
}
typedef char bake_stack_fits[BAKE_STACK == 128 << 3 ? 1 : -1];

/* How much of what is behind each column of facade `id` hides. A gap of up to ten texels at the
 * bottom (the ground around a trunk) only lets the floor through. */
static void measure(u32 id) {
    const struct Facade *f = &W->facades[id];
    const u32 tall = (u32)f->height << 4;
    u8 *const px = W->px;
    u8 *occ = W->occ + (id << 4);
    u32 open = 0xFFFF, gap = 0;                                 /* columns still counting */
    for (u32 v = 0; v < tall && open; v += 16) {
        picture(f, v >> 4, px);
        /* the flyover's come later: the cartridge's own copy of it will do */
        ((void (*)(const u8 *, u32, u8 *, u32 *, u32 *))(W->prep ? PREPARE(prep_measure) : (u32)prep_measure))(px, v, occ, &open, &gap);
    }
    for (u32 x = 0; x < 16; x++) if (occ[x] && ((gap >> x) & 1)) occ[x] |= OCC_GAP;
}

/* The rows of a facade's picture that are its front. */
static u32 front_of(const struct Facade *g) { return (g->height + 1u) >> 1; }

/* Whether it is narrower at the top or the sides, like a tree or a boulder. */
static int is_round(const struct Facade *g, u32 id) {
    const u8 *occ = W->occ + (id << 4);
    u32 low = 127, high = 0;
    const u32 rows = g->height - g->capped;
    if (rows > 3 || g->kind == KIND_THIN_H || (rows == 3 && !(W->meta_info[g->meta[0]] & M_HOLES))) return 0;
    for (u32 i = 0; i < 16; i++) {
        const u32 v = occ[i] & 127;
        if (v < low) low = v;
        if (v > high) high = v;
    }
    return high > low + 5;
}

/* How good a facade is as the plain side of a room: little drawn on it, no black, level along its top. */
static u32 plainness(u32 id) {
    const struct Facade *f = &W->facades[id];
    const u8 *occ = W->occ + (id << 4);
    u8 *const px = W->px;
    u32 edges = 4;
    if (f->kind || f->height < 2 || f->height > 4) return 0;
    u32 low = 127, high = 0;
    for (u32 i = 0; i < 16; i++) {
        const u32 v = occ[i] & 127;
        if (v < low) low = v;
        if (v > high) high = v;
    }
    for (u32 k = 0; k < f->height; k++) {
        compose(f->meta[k], COMPOSE_SOLID, px);
        for (u32 i = 0; i < 256; i++) edges += (px[i] != px[(i & 0xF0) | ((i + 1) & 15)]) + (px[i] && !(W->was[px[i]] & 0x7FFF)) * 4;
    }
    return 1 + ((u32)f->height << 14) / (edges * (4 + high - low));
}

/* A wall fills its cell, but its picture often starts a pixel or two in: one saw the sky between it and the
 * wall round the corner. */
__attribute__((minsize)) static void mend(u32 id) {
    struct Facade *const f = &W->facades[id];
    u8 *const occ = W->occ + (id << 4);
    if (f->kind || f->repeats || is_round(f, id)) return;
    u32 l = 0, r = 0;
    while (l < 4 && !(occ[l] & 127)) l++;
    while (r < 4 && !(occ[15 - r] & 127)) r++;
    if (l < 4 && occ[l] >= 16 && !(occ[l] & OCC_GAP)) { f->left = (u8)l; for (u32 i = 0; i < l; i++) occ[i] = occ[l]; }
    if (r < 4 && occ[15 - r] >= 16 && !(occ[15 - r] & OCC_GAP)) { f->right = (u8)r; for (u32 i = 0; i < r; i++) occ[15 - i] = occ[15 - r]; }
}

/* How far from the west or (`back` 15) the east edge of a facade the first column is that is as good as only wall; past the corner's post. */
static u32 plain_column(const s32 *common, u32 back) {
    s32 best = common[15 ^ back];
    u32 k = 5;
    for (u32 i = 5; i < 15; i++) if (common[i ^ back] > best) best = common[i ^ back];
    while (common[k ^ back] < best - (best >> 4)) k++;
    return k;
}

/* The sides the game never draws: see SKIN(). */
__attribute__((minsize, noinline)) static void skin_walls(u32 *skin) {
    const u8 *const deep = W->deep;
    for (s32 y = 0; y < W->h; y++) {                            /* those whose west or east side shows somewhere */
        const u8 *c = cell(0, y);
        for (s32 x = 0; x < W->w; x++, c++) if (*c && *c <= MAX_IDS && (!c[-1] || !c[1])) skin[*c] = 1;
    }
    for (u32 i = 1, all = (u32)W->ids; i <= all; i++) {
        const struct Facade *const f = &W->facades[i];
        s32 common[16];
        const u32 side = skin[i];
        skin[i] = 0;
        if (!deep[i] || f->repeats) continue;
        for (u32 r = 0; r < W->front[i]; r++) picture(f, r, W->arena + (r << 8));
        if (((u32 (*)(u8 *, u32, const u16 *, s32 *))PREPARE(prep_common))(W->arena, W->front[i], W->was, common) > 24) continue;    /* a bush */
                u32 green = 0, of = i;
        for (u32 v = 0, k = plain_column(common, 0); v < 16; v++) green += is_green(W->was[W->arena[v * 16 + k]]);
        if (green > 3 && W->ids < MAX_IDS) {                    /* what grows before it is no part of its side */
            struct Facade bare = *f;
            bare.repeats = FLANK;
            of = facade_id(&bare);
        }
        skin[SKIN_SOUTH << 8 | i] = SKIN(of, 0, 0, plain_column(common, 0));    /* for its back, for now */
        if (!side) continue;
        skin[SKIN_WEST << 8 | i] = SKIN(of, 0, plain_column(common, 0), 0);
        skin[SKIN_EAST << 8 | i] = SKIN(of, 0, plain_column(common, 15), 15);
    }
    /* a building's back: its two ends as they are, and between them only wall */
    u32 *const north = skin + (SKIN_NORTH << 8);
    for (u32 ends = 1; ends < 2; ends--)
        for (s32 y = 1; y < W->h; y++)
            for (s32 x = 0; x < W->w; ) {
                s32 n = 0;
                while (x + n < W->w) {
                    const u32 id = *cell(x + n, y);
                    if (!id || id > MAX_IDS || !deep[id] || W->facades[id].repeats || *cell(x + n, y - 1)) break;
                    n++;
                }
                if (n > 1) {
                    const u32 a = *cell(x, y), b = *cell(x + n - 1, y);
                    const u32 west = skin[SKIN_WEST << 8 | a], east = skin[SKIN_EAST << 8 | b];     /* 0: no plain wall */
                    const u32 from = west ? a : b, wall = west ? SKIN(west & 255, 0, 0, west >> 16 & 15) : east ? SKIN(east & 255, 0, 0, (east >> 16 & 15) ^ 15) : 0;
                    if (ends) {
                        north[a] = west;
                        north[b] = east ? east | 15 << 8 : 0;
                    } else for (s32 k = 1; k < n - 1; k++) {
                        const u32 id = *cell(x + k, y);
                        if (north[id]) continue;
                        if (wall && W->front[id] == W->front[from] && W->facades[id].height == W->facades[from].height) north[id] = wall;
                        else if (wall) north[id] = skin[SKIN_SOUTH << 8 | id];
                    }
                }
                x += n + 1;
            }
    fill32(skin + (SKIN_SOUTH << 8), 0, 1024);
}

/* A room's map is only drawn from the south, so its other three sides are nothing at all. Give the
 * nothing around the floor the room's plainest common north wall. */
__attribute__((minsize)) static void close_rooms(void) {
    u8 count[MAX_IDS + 1];
    for (u32 i = 0; i <= MAX_IDS; i++) count[i] = 0;
    for (s32 y = 0; y + 1 < W->h; y++)
        for (s32 x = 0; x < W->w; x++) {
            const u32 id = *cell(x, y);
            if (!id || id > MAX_IDS || *cell(x, y + 1)) continue;
            const s32 up = y - W->facades[id].height;
            if (!nothing(x, up) && !nothing(x, up + 1)) continue;
            if (count[id] < 6) count[id]++;
        }
    u32 best = 0, most = 0;
    for (u32 i = 1; i <= (u32)W->ids; i++) {
        const u32 score = count[i] ? count[i] * plainness(i) : 0;
        if (score > most) { most = score; best = i; }
    }
    if (!best) return;
    for (s32 y = 0; y < W->h; y++)
        for (s32 x = 0; x < W->w; x++) {
            if (*cell(x, y) || !nothing(x, y)) continue;
            int near = 0;
            for (s32 k = 0; k < 9; k++) {
                if (!nothing(x + k % 3 - 1, y + k / 3 - 1)) near = 1;
            }
            if (near) *cell(x, y) = (u8)best;
        }
}

/* ---- floor -------------------------------------------------------------------------------- */

static u32 noise(u32 x) { x = (x ^ 61) * 9; x ^= x >> 4; x *= 0x27D4EB2D; return x ^ (x >> 15); }

/* The ground under a tree has numbers past every metatile's: SHADE, | 4 under one three cells wide, + its cell. */
#define SHADE       1024
#define SLOT_IDS    (SHADE + 10)
__attribute__((minsize)) static void shade_picture(u32 cell_, u8 *px) {
    const s32 wide = cell_ >= 4 ? 3 : 2, k = (s32)(wide == 3 ? cell_ - 4 : cell_);
    const s32 rx = wide == 3 ? 21 : 14, ry = 12;
    for (s32 y = 0; y < 16; y++) for (s32 x = 0; x < 16; x++) {
        const s32 dx = (k % wide) * 16 + x - wide * 8, dy = (k / wide) * 16 + y - 16;
        if (dx * dx * ry * ry + dy * dy * rx * rx < rx * rx * ry * ry) px[y * 16 + x] = W->dark[px[y * 16 + x]];
    }
}

/* A colour in the haze; the darkened ones' are looked up when first wanted. */
static u8 hazed(u32 c) {
    if (!W->haze[c]) W->haze[c] = (u8)nearest(W->pal, PAL_BASE, 256, mix(W->pal[c], sky_palette()[8], W->cave ? 14 : 7), 0);
    return W->haze[c];
}

/* Open water drifts: its floor texture, `W->drift` texels on. */
static void pour(u32 slot, const u8 *from) {
    u8 *const px = W->px, *far = W->floor_far + (slot << 6);
    for (u32 y = 0; y < 16; y++) for (u32 x = 0; x < 16; x++)
        px[y * 16 + x] = from[((y + W->drift) & 15) * 16 + ((x + (W->drift >> 1)) & 15)];
    copy16((void *)(FLOOR_NEAR + (slot << 8)), px, 256);
    for (u32 y = 0; y < 8; y++) for (u32 x = 0; x < 8; x++) *far++ = W->haze[px[(y << 5) + (x << 1) + ((x ^ y) & 1)]];
}

static u32 plant_of(u32 m);
/* Floor `id` (a metatile, or SHADE and up) in our colours, to W->px. */
static void floor_picture(u32 id) {
    u8 *const near = W->px;
    const u32 shade = id - SHADE, meta = shade < 10 ? W->lawn : id;
    compose(meta, W->meta_info[meta] & M_OVERHEAD ? COMPOSE_BOTTOM : COMPOSE_FLOOR, near);
    u32 bare = 0;
    for (u32 i = 0; i < 256; i++) bare += !near[i];
    if (bare && W->plain != NO_META) {                          /* the game draws nothing under a roof */
        u8 *const px = W->px + 256;
        compose(W->plain, COMPOSE_FLOOR, px);
        for (u32 i = 0; i < 256; i++) if (!near[i]) near[i] = px[i];
    }
    if (W->plain != NO_META && (W->odd[meta] == ODD_FOUNTAIN_RIM || (meta == 0x04 && W->flowers & 4) || (meta == 0x282 && W->flowers & 8)))
        compose(W->plain, COMPOSE_FLOOR, near);                 /* the flower stands on it */
    for (u32 i = 0; i < 256; i++) near[i] = W->bg_map[near[i]];
    if (W->grass && W->meta_info[meta] & M_GRASS)               /* down between the blades */
        for (u32 i = 0; i < 256; i++) { const u32 n = noise((i >> 5) * 16 + (i & 15) + 7) & 7; near[i] = W->blade[n < 6 ? 0 : 1]; }
    if (shade < 10) shade_picture(shade, near);
    if (W->mean[id]) return;
    u32 red = 0, green = 0, blue = 0;                           /* a texel in four is plenty */
    for (u32 i = 0; i < 256; i += 3) { const u32 c = W->pal[near[i]]; red += c & 31; green += c >> 5 & 31; blue += c >> 10 & 31; }
    W->mean[id] = (u16)(0x8000 | red * 3 >> 8 | (green * 3 >> 8) << 5 | (blue * 3 >> 8) << 10);
}

static void bake_slot(u32 s, u32 id) {
    u8 *const near = W->px, *far = W->floor_far + (s << 6);
    W->slot_of[id] = (u8)s;
    W->slot_id[s] = (u16)id;
    floor_picture(id);
    if (id == W->sea) { copy32(W->sea_px, near, 256); W->sea_slot = (u8)s; }
    copy16((void *)(FLOOR_NEAR + (s << 8)), near, 256);
    for (u32 y = 0; y < 8; y++)
        for (u32 x = 0; x < 8; x++)
            *far++ = hazed(near[(y << 5) + (x << 1) + ((x ^ y) & 1)]);
}

static s32 apart(u32 a, u32 b) { const s32 d = (s32)(a & 31) - (s32)(b & 31); return d < 0 ? -d : d; }

/* The first slot from `s` on that is nobody's. */
static u32 free_slot(u32 s) {
    while (s < (u32)W->slots && W->slot_of[W->slot_id[s]] == s) s++;
    if (s == (u32)W->slots && s < FLOOR_SLOTS) W->slots++;
    return s;
}

static u32 floor_slot(u32 id) {
    u32 s = W->slot_of[id];
    if (s != NO_SLOT) return s;
    if (!W->crowded && (s = free_slot(0)) < FLOOR_SLOTS) { bake_slot(s, id); return s; }
    W->crowded = 1;                                             /* far off, one of the same colour will do */
    if (!W->mean[id]) floor_picture(id);
    const u32 c = W->mean[id];
    s32 best = 0x7FFFFFFF;
    for (u32 i = 0; i < FLOOR_SLOTS; i++) {
        const u32 o = W->mean[W->slot_id[i]];
        const s32 off = apart(c, o) + apart(c >> 5, o >> 5) + apart(c >> 10, o >> 10);
        if (off < best) { best = off; s = i; }
    }
    W->slot_of[id] = (u8)s;
    return s;
}

/* A solid's own floor: the ground it stands on is the nearest walkable cell's. */
static u32 ground_meta(s32 x, s32 y) {
    static const s8 NEAR[][2] = {{0, 1}, {0, -1}, {1, 0}, {-1, 0}, {0, 2}, {1, 1}, {-1, 1}, {2, 0}, {-2, 0}};
    if (!*cell(x, y) || (!collides(x, y) && !nothing(x, y) && behaviour(meta_at(x, y)) != 0x60 && !in_front(x, y))) return meta_at(x, y);
    for (u32 i = 0; i < sizeof NEAR / 2; i++) {
        const s32 nx = x + NEAR[i][0], ny = y + NEAR[i][1];
        if ((u32)nx < (u32)W->w && (u32)ny < (u32)W->h && !*cell(nx, ny)
            && !(info_at(nx, ny) & M_WATER)) return meta_at(nx, ny);
    }
    return W->plain != NO_META && !W->indoor && !W->cave ? W->plain : meta_at(x, y);     /* inside a building: never seen */
}

/* Whether metatile `m` is mostly grass. */
static int verdant(u32 m) {
    u32 n = 0;
    compose(m, COMPOSE_FLOOR, W->px);
    for (u32 i = 0; i < 256; i++) n += is_green(W->was[W->px[i]]);
    return n > 128;
}

/* What trees stand on: the commonest grass beside them, for a pier may run along them; failing that, whatever is. */
__attribute__((minsize)) static void find_lawn(void) {
    u16 *const seen = (u16 *)W->arena;                          /* nothing is baked yet */
    W->lawn = NO_META;
    for (u32 pass = 0; pass < 3 && W->lawn == NO_META; pass++) {        /* or the commonest at all */
        const u32 any = pass == 2;
        fill32(seen, 0, 2048);
        for (s32 y = 0; y < W->h; y++) for (s32 x = 0; x < W->w; x++) {     /* nor the cells that are only a treetop */
            if (meta_at(x, y) == NO_META || *cell(x, y) || info_at(x, y) & (any ? M_GRASS | M_WATER : M_GRASS | M_WATER | M_OVERHEAD) || plant_of(meta_at(x, y)) || odd_at(x, y) == ODD_FOUNTAIN_RIM) continue;
            u32 beside = any;
            for (s32 k = 0; k < 4; k++) {
                const u32 id = *cell(x + (k == 0) - (k == 1), y + (k == 2) - (k == 3));
                beside |= id && id < END_CELL && W->part[id].wide;
            }
            const u32 m = meta_at(x, y);
            if (!beside || seen[m] == 0xFFFF) continue;
            if (!pass && !seen[m] && !verdant(m)) { seen[m] = 0xFFFF; continue; }
            if (++seen[m] > (W->lawn == NO_META ? 0 : seen[W->lawn])) W->lawn = m;
        }
    }
}

/* What floor (x,y) shows. */
static u32 floor_id(s32 x, s32 y) {
    if ((u32)x >= (u32)W->w || (u32)y >= (u32)W->h) {
        x = x < 0 ? 0 : x >= W->w ? W->w - 1 : x;
        y = y < 0 ? 0 : y >= W->h ? W->h - 1 : y;
    }
    const struct Part *p = W->part && *cell(x, y) < END_CELL ? &W->part[*cell(x, y)] : 0;
    if (p && p->wide && p->oy && W->lawn != NO_META)
        return SHADE + (p->wide == 3 ? 4u : 0) + (u32)((1 - p->oy) / 2 * p->wide + (p->wide - 1 - p->ox) / 2);
    return ground_meta(x, y);
}

/* The slots go to those nearest to (cx, cy); what has one already keeps it. */
static void deal_slots(s32 cx, s32 cy) {
    u32 *const seen = (u32 *)W->px;
    u32 n = 0;
    fill32(seen, 0, SLOT_IDS / 8 + 4);
    for (s32 r = 2; r < 16 && n < FLOOR_SLOTS; r += 2)          /* rings two wide */
        for (s32 y = cy - r; y <= cy + r; y++)
            for (s32 x = cx - r; x <= cx + r; x++) {
                if (y > cy - r + 1 && y < cy + r - 1 && x == cx - r + 2 && r > 2) x = cx + r - 1;
                const u32 id = floor_id(x, y);
                if (id == NO_META || seen[id >> 5] >> (id & 31) & 1 || n == FLOOR_SLOTS) continue;
                seen[id >> 5] |= 1u << (id & 31);
                W->want[n++] = (u16)id;
            }
    for (u32 i = 0; i < SLOT_IDS; i++) {
        const u32 s = W->slot_of[i];
        if (s == NO_SLOT) continue;
        if (W->slot_id[s] == i && seen[i >> 5] >> (i & 31) & 1) continue;
        W->slot_of[i] = NO_SLOT;                                /* shared one, or is not near */
    }
    if (W->sea != NO_META && W->slot_of[W->sea] == NO_SLOT) W->sea_slot = NO_SLOT;
    W->crowded = 0;
    u32 s = 0;
    for (u32 i = 0; i < n; i++) {
        if (W->slot_of[W->want[i]] != NO_SLOT) continue;
        s = free_slot(s);
        bake_slot(s, W->want[i]);
    }
}

/* Fill the 32x32 window around (cx, cy); (ox, oy) is the previous centre, or -1000 for all of it. */
static void slide_window(struct Hot *h, s32 cx, s32 cy, s32 ox, s32 oy) {
    const s32 mx = cx - W->filled_x, my = cy - W->filled_y;
    if (W->crowded && mx * mx + my * my >= 9) ox = -1000;       /* those that shared may be near now */
    for (;;) {
        const int all = ox == -1000;
        if (all) {
            deal_slots(cx, cy);
            W->filled_x = (s16)cx;
            W->filled_y = (s16)cy;
        }
        const u32 was = W->crowded;
        for (s32 y = cy - 16; y < cy + 16; y++) {
            const int row_known = !all && y >= oy - 16 && y < oy + 16;
            for (s32 x = cx - 16; x < cx + 16; x++) {
                if (row_known && x >= ox - 16 && x < ox + 16) { x = ox + 15; continue; }
                const u32 id = floor_id(x, y);
                h->window[((y & 31) << 5) | (x & 31)] = (u8)(id == NO_META ? 0 : floor_slot(id));
            }
        }
        if (all || was == W->crowded) return;
        ox = -1000;                                             /* full just now, of what was left behind too */
    }
}

/* ---- sky ---------------------------------------------------------------------------------- */


/* A smooth 0..255 curve through random heights every `step` pixels, repeating every SKY_W. */
static u32 ridge(u32 x, u32 shift, u32 seed) {
    const u32 i = x >> shift, f = x & ((1u << shift) - 1);
    const u32 count = SKY_W >> shift;
    const u32 a = noise(i + seed) & 255, b = noise((i + 1 == count ? 0 : i + 1) + seed) & 255;
    return a + (((s32)(b - a) * (s32)f) >> shift);
}

__attribute__((minsize)) static void build_sky(s32 rows) {
    static const u8 CLOUD[][4] = {{40, 12, 26, 5}, {58, 9, 16, 5}, {150, 22, 22, 4}, {168, 19, 14, 4},
                                  {250, 8, 30, 5}, {232, 11, 18, 4}, {100, 31, 16, 2}, {206, 34, 20, 2}};
    for (s32 y = 0; y < SKY_H; y++) {
        u8 *o = SKY + y * SKY_W;
        const s32 t = (y * 32 * 9) / rows;                      /* nine bands in 32nds */
        for (s32 x = 0; x < SKY_W; x++) {
            static const u8 DITHER[4] = {4, 20, 28, 12};
            s32 band = (t + DITHER[((y & 1) << 1) | (x & 1)]
                        + (W->cave ? (s32)(noise((u32)(x >> 3) + (u32)(y * y >> 5) * 97) & 63) - 32 : 0)) >> 5;
            if (band < 0) band = 0;
            o[x] = (u8)(PAL_SKY + (band > 8 ? 8 : band));
        }
    }
    if (W->indoor || W->cave || rows > SKY_H) return;
    if (!W->shade)
        for (u32 i = 0; i < sizeof CLOUD / 4; i++) {
            const s32 cx = CLOUD[i][0], cy = CLOUD[i][1], rx = CLOUD[i][2], ry = CLOUD[i][3];
            for (s32 y = -ry; y <= ry / 2; y++) {
                if (cy + y < 0 || cy + y >= rows) continue;
                for (s32 x = -rx; x <= rx; x++) {
                    const s32 d = x * x * ry * ry + y * y * rx * rx + (s32)(noise((u32)(x >> 2) + i * 64) & 63) * ry * ry;
                    if (d > rx * rx * ry * ry) continue;
                    s32 px = cx + x;
                    if (px < 0) px += SKY_W; else if (px >= SKY_W) px -= SKY_W;
                    SKY[(cy + y) * SKY_W + px] = (u8)(PAL_SKY + (y < -ry / 3 ? 9 : y < ry / 5 ? 10 : 11));
                }
            }
        }
    for (s32 x = 0; x < SKY_W; x++) {                           /* two ranges of hills, a tree line */
        const s32 far = 5 + (s32)(ridge((u32)x, 5, 11) * 9 >> 8) + (s32)(ridge((u32)x, 3, 71) >> 7);
        const s32 mid = 3 + (s32)(ridge((u32)x, 4, 37) * 5 >> 8);
        const s32 near = 1 + (s32)(ridge((u32)x, 2, 5) * 3 >> 8);
        for (s32 k = 1; k <= far && k <= rows; k++)
            SKY[(rows - k) * SKY_W + x] = (u8)(PAL_SKY + (k <= near ? 14 : k <= mid ? 13 : 12));
    }
}

/* ---- people ------------------------------------------------------------------------------- */

static const struct GraphicsInfo *graphics(u32 id) {
    if (id >= 240) return 0;                                    /* variable graphics */
    const u32 p = ((const u32 *)HDR->gfx_info)[id];
    return (p >> 24) == 8 ? (const struct GraphicsInfo *)p : 0;
}

__attribute__((minsize)) static void add_person(s32 x, s32 y, u32 gfx, u32 facing, u32 movement, u32 id) {
    /* the last sixteen are whatever a script put in VAR_OBJ_GFX_ID_0 and up */
    if (gfx >= 240) gfx = *(const u16 *)(*(const u8 **)HDR->sb1ptr + 0x1020 + (gfx - 240) * 2) & 255;
    if (gfx >= 240) return;
    const struct GraphicsInfo *g = graphics(gfx);
    if (!g || W->npeople == MAX_PEOPLE || g->width > 32 || g->height > 32 || !g->images) return;
    struct Person *p = &W->people[W->npeople++];
    p->x = (x << 16) + 32768;
    p->y = (y << 16) + 32768;
    p->gfx = (u8)gfx;
    p->id = (u16)id;
    p->facing = (u8)facing;
    p->moves = movement >= 1 && movement <= 6 && !(g->slot & 0x40);
    p->seen = 0;
    const s32 fx = x + (facing == 4) - (facing == 3), fy = y + (facing == 1) - (facing == 2);
    p->lift = behaviour(meta_at(fx, fy)) == MB_COUNTER ? 18 : 0;
}

/* Those on the field as they stand, and those the game would show if the player came closer. */
__attribute__((minsize)) static void gather_people(u32 player) {
    const struct ObjectEvent *o = (const struct ObjectEvent *)HDR->objects;
    int (*flag_get)(u16) = (int (*)(u16))HDR->flag_get;
    u32 live[8] = {0};
    const u8 *const save1_ = *(const u8 **)HDR->sb1ptr;         /* where we are */
    W->npeople = 0;
    for (u32 i = 0; i < 16; i++) {
        if (!(o[i].flags[0] & 1) || i == player) continue;
        live[o[i].localId >> 5] |= 1u << (o[i].localId & 31);
        if (o[i].flags[1] & 0x20) continue;                     /* invisible */
        add_person(o[i].x, o[i].y, o[i].graphicsId, o[i].facing & 15, o[i].movementType,
                   o[i].mapNum == save1_[5] && o[i].mapGroup == save1_[4] ? o[i].localId : 0);
    }
    const struct Events *ev = W->map->events;
    if (!ev) return;
    const u8 *t = save1_ + 0x8E0;                               /* the game's own copy: scripts move people in it */
    for (u32 i = 0; i < ev->objects; i++, t += 0x18) {
        if (t[2] || (live[t[0] >> 5] >> (t[0] & 31)) & 1) continue;     /* a clone, or already there */
        const u16 flag = *(const u16 *)(t + 0x14);
        if (flag && flag_get(flag)) continue;
        const u32 move = t[9];
        const u32 facing = move == 7 ? 2 : move == 9 ? 3 : move == 10 ? 4 : 1;
        add_person(*(const s16 *)(t + 4) + 7, *(const s16 *)(t + 6) + 7, t[1], facing, move, t[0]);
    }
}

/* The person's picture from the front, back or side, by columns. */
static const u8 *person_texture(u32 i, u32 view) {
    if (W->people_tex[i][view]) return W->people_tex[i][view];
    const struct GraphicsInfo *g = graphics(W->people[i].gfx);
    const u8 *src = g->images[(g->slot & 0x40) ? 0 : view].data;
    if ((u32)src >> 24 != 8) src = g->images[0].data;
    const u32 w = (u32)g->width, hgt = (u32)g->height;
    const u8 *map = W->obj_map + ((g->slot & 15) << 4);
    u8 *tex = arena_take(w * hgt, &W->people_tex[i][view]);
    for (u32 y = 0; y < hgt; y++)
        for (u32 x = 0; x < w; x++) {
            const u8 b = src[((y >> 3) * (w >> 3) + (x >> 3)) * 32 + ((y & 7) << 2) + ((x & 7) >> 1)];
            const u32 c = (x & 1) ? b >> 4 : b & 15;
            tex[x * hgt + y] = c ? map[c] : 0;
        }
    W->people_tex[i][view] = tex;
    return tex;
}

/* ---- plants -------------------------------------------------------------------------------- */

/* The metatiles drawn standing: tall grass, all of it as the first, and flowers. */
static u32 plant_of(u32 m) {
    if (m == NO_META) return 0;
    const u32 grass = W->meta_info[m] & M_GRASS;
    if (!grass && !(m == 0x04 && W->flowers & 4) && !(m == 0x282 && W->flowers & 8)) return 0;
    for (u32 i = 1; i < PLANTS; i++) {
        if (!W->plant[i]) W->plant[i] = (u16)m;
        if (W->plant[i] == m || (grass && W->meta_info[W->plant[i]] & M_GRASS)) return i;
    }
    return 0;
}

/* What tall grass is made of: the darkest green of its metatile, the commonest, and that one in the sun. */
__attribute__((minsize)) static void grass_shades(const u16 *pal) {
    u8 *const px = W->px;
    for (u32 i = 1; i < PLANTS; i++) if (W->plant[i] && W->meta_info[W->plant[i]] & M_GRASS) W->grass = (u8)i;
    if (!W->grass) return;
    compose(W->plant[W->grass], COMPOSE_FLOOR, px);
    u32 dark = 0x7FFF, green = 0, most = 0;
    for (u32 i = 0; i < 256; i++) {
        const u32 c = W->was[px[i]] & 0x7FFF;
        if (!is_leaf(c)) continue;
        u32 n = 0;
        for (u32 k = 0; k < 256; k++) n += px[k] == px[i];
        if ((c >> 5 & 31) < (dark >> 5 & 31)) dark = c;
        if ((c >> 5 & 31) > 13 && n > most) { most = n; green = c; }
    }
    const u32 shade[3] = {mix(dark, green, 14), green, mix(green, 0x2BB4, 18)};
    for (u32 i = 0; i < 3; i++) W->blade[i] = (u8)nearest(pal, PAL_BASE, PAL_BASE + (u32)W->colours, shade[i], 0);
}

/* A tuft of blades, 32 columns of TUFT rows: those behind first, each wider and darker towards the ground. */
#define BLADES      18
#define TUFT        15
__attribute__((minsize)) static void grass_picture(u8 *tex) {
    for (u32 b = 0; b < BLADES; b++) {
        const u32 n = noise(b * 29 + 3), front = b >= BLADES / 2;
        const s32 x0 = (s32)(((b % (BLADES / 2)) * 64 + 32 * front) / BLADES + (n & 1));
        const s32 tall = 16 - (s32)front * 4 - (s32)(n >> 4 & 3), lean = (s32)(n >> 8 & 7) - 3;
        for (s32 t = 16 - TUFT; t < tall; t++) {
            const s32 x = x0 + lean * t * t / 100;
            const u32 c = t * 3 < tall ? 0 : t * 4 < tall * 3 - 4 * !front ? 1 : 2;
            tex[(x & 31) * TUFT + 15 - t] = W->blade[c];
            if (t * 2 < tall + 2) tex[((x + 1) & 31) * TUFT + 15 - t] = W->blade[c ? c - 1 : 0];
        }
    }
}

/* Its picture, by columns: the metatile without the colours of its corners, which are the ground's. */
__attribute__((minsize)) static void plant_picture(struct Decor *d, u32 i) {
    u8 *const px = W->px;
    struct Plant *const p = &d->plant[i];
    const u32 m = W->plant[i], grass = i == W->grass;
    p->width = grass ? 32 : 16;
    p->height = grass ? TUFT : 16;
    p->lift = 0;
    p->wide = grass ? 20 : 12;
    p->tall = 7;
    u8 *const tex = arena_take((u32)p->width * p->height, &p->tex);
    if (grass) {
        fill32(tex, 0, 32 * TUFT);
        grass_picture(tex);
    } else {
        const int net = m == 0x282;                             /* two flowers and two halves on a net of leaves: */
        compose(m, net ? COMPOSE_CAP : W->meta_info[m] & M_OVERHEAD ? COMPOSE_BOTTOM : COMPOSE_FLOOR, px);
        for (u32 y = 0; y < 16; y++) for (u32 x = 0; x < 16; x++) {
            const u32 c = px[y * 16 + x];
            int out = 0;
            if (net) {                                          /* its leaves by the ground only, and stalks to there */
                const int petal = c && !is_green(W->was[c]) && y - 2 < 13 && x < 15;
                tex[x * 16 + y] = petal ? W->bg_map[c] : (c && y > 10) || (y > 4 && 0x2110u >> x & 1) || (y > 10 && 0x0008u >> x & 1) ? W->bg_map[px[2 * 16 + 6]] : 0;
                continue;
            }
            for (u32 k = 0; k < 4; k++) out |= W->was[px[(k & 1) * 15 + (k >> 1) * 240]] == W->was[c];
            tex[x * 16 + y] = out ? 0 : W->bg_map[c];
        }
    }
    p->tex = tex;
}

typedef void (*HotFn)(struct Hot *);
typedef void (*ColumnsFn)(const struct Hit *, const u8 *, u32, u32);
#define HOT(fn) (HDR->iwram + ((u32)(fn) - (u32)__hot_start))

#define DRAW(fn) (IWRAM3 + ((u32)(fn) - (u32)__extra_start))
typedef void (*SpriteFn)(const struct Hot *, const struct Sprite *);
typedef void (*DecorFn)(const struct Hot *, const struct Decor *);

/* People and plants, over the walls. */
static void draw_people(struct Hot *h, struct Decor *d) {
    u8 *const order = W->px;                                    /* the stack is short */
    s32 *const depth = (s32 *)(void *)(W->px + MAX_PEOPLE), n = 0;
    d->people = 0;
    for (s32 i = 0; i < W->npeople; i++) {
        const s32 ox = (W->people[i].x - h->px) >> 8, oy = (W->people[i].y - h->py) >> 8;
        if (ox > 4000 || ox < -4000 || oy > 4000 || oy < -4000) continue;
        s32 z = (ox * h->dx + oy * h->dy) >> 6;                 /* 16.16 */
        if (z < 24000 || z > (15 << 16)) continue;
        const s32 px = W->people[i].x >> 16, py = W->people[i].y >> 16;
        if ((u32)px < (u32)W->w && (u32)py < (u32)W->h && *cell(px, py)) z -= in_front(px, py) ? 0x9800 : 0x1800;       /* before a wall, on a chair */
        s32 k = n++;
        while (k && depth[k - 1] < z) { depth[k] = depth[k - 1]; order[k] = order[k - 1]; k--; }
        depth[k] = z;
        order[k] = (u8)i;
    }
    for (s32 k = 0; k < n; k++) {
        struct Person *p = &W->people[order[k]];
        const s32 ox = (p->x - h->px) >> 8, oy = (p->y - h->py) >> 8;
        const s32 side = (oy * h->dx - ox * h->dy) >> 6;        /* 16.16 to the right */
        if (side > depth[k] + 65536 || side < -depth[k] - 65536) continue;
        /* which way it faces as seen from here */
        static const s8 FX[5] = {0, 0, 0, -1, 1}, FY[5] = {1, 1, -1, 0, 0};
        const s32 fx = FX[p->facing > 4 ? 1 : p->facing], fy = FY[p->facing > 4 ? 1 : p->facing];
        const s32 along = -(ox * fx + oy * fy), across = ox * fy - oy * fx;
        const s32 aa = along < 0 ? -along : along, ac = across < 0 ? -across : across;
        const u32 view = ac > aa ? 2 : along > 0 ? 0 : 1;
        const struct GraphicsInfo *g = graphics(p->gfx);
        const u8 *tex = person_texture(order[k], view);
        const u32 flip = view == 2 && across > 0;
        const s32 cx = p->x >> 16, cy = p->y >> 16, nx = cx - (h->px >> 16), ny = cy - (h->py >> 16);
        struct Sprite far;
        /* in between the plants around us, or behind them all */
        const int near = nx <= DECOR_R && nx >= -DECOR_R && ny <= DECOR_R && ny >= -DECOR_R && d->people < sizeof d->person / sizeof *d->person;
        struct Sprite *const s = near ? &d->person[d->people].sprite : &far;
        s->dist = depth[k];
        s->side = side;
        s->tex = tex;
        s->width = s->wide = (u32)g->width;
        s->height = s->tall = (u32)g->height;
        s->mirror = flip;
        s->lift = p->lift;
        s->end = h->rows;
        if (near) d->person[d->people++].cell = (u32)cy << 16 | (u32)cx;
        else ((SpriteFn)DRAW(hot_sprite))(h, s);
    }
    ((DecorFn)DRAW(hot_decor))(h, d);
}

/* ---- HUD: a round map that turns with the view --------------------------------------------- */

#define HUD_R 14                    /* cells */
__attribute__((minsize)) static void hud_init(void) {
    static const u16 PAL[16] = {0, 0x0842, 0x3E10, 0x1CE7, 0x7E0A, 0x03FF, 0x2B0A, 0x1C9F, 0x7FFF, 0x5294, 0x1964};
    for (u32 i = 0; i < 16; i++) OBJ_PAL[240 + i] = PAL[i];
    for (u32 i = 0; i < 128; i++) { OAM[i * 4] = 0x0200; }
    /* tile 512+64: the player's arrow, 8x8 */
    static const u32 ARROW[8] = {0x00011000, 0x00188100, 0x00188100, 0x01888810, 0x01888810, 0x18811881, 0x11100111, 0};
    for (u32 i = 0; i < 8; i++) ((volatile u32 *)(OBJ_HUD + 64 * 32))[i] = ARROW[i];
    REG_BLDALPHA = 0x050B;
}

/* The map's colour of every cell, worked out once. */
__attribute__((minsize)) static void hud_colours(void) {
    u8 *o = W->mini;
    for (s32 y = 0; y < W->h; y++)
        for (s32 x = 0; x < W->w; x++) {
            const u32 info = info_at(x, y);
            *o++ = nothing(x, y) ? 1 : *cell(x, y) && collides(x, y) ? (W->part && *cell(x, y) < END_CELL && W->part[*cell(x, y)].wide ? 10 : 2) : info & M_WATER ? 4 : info & M_GRASS ? 6
                 : behaviour(meta_at(x, y)) - 0x60u < 16 ? 7 : 3;
        }
    for (s32 i = 0; W->map->events && i < W->map->events->warps; i++) {     /* doors */
        const struct Warp *w = &W->map->events->warpEvents[i];
        const s32 x = w->x + 7, y = w->y + 7;
        if ((u32)x < (u32)W->w && (u32)y < (u32)W->h) W->mini[y * W->w + x] = 7;
    }
}

__attribute__((minsize)) static void hud_map(s32 cx, s32 cy) {
    static const u8 HALF[HUD_R + 1] = {14, 14, 14, 14, 13, 13, 13, 12, 12, 11, 10, 9, 8, 6, 4};
    u32 people[2 * HUD_R + 1];
    for (u32 i = 0; i <= 2 * HUD_R; i++) people[i] = 0;
    for (s32 i = 0; i < W->npeople; i++) {
        const s32 x = (W->people[i].x >> 16) - cx + HUD_R, y = (W->people[i].y >> 16) - cy + HUD_R;
        if ((u32)x <= 2 * HUD_R && (u32)y <= 2 * HUD_R) people[y] |= 1u << x;
    }
    for (s32 y = -HUD_R; y <= HUD_R; y++) {                     /* in place: it is on screen */
        u32 line[8] = {0};
        const s32 half = HALF[y < 0 ? -y : y], my = cy + y;
        const s32 in = y == HUD_R || y == -HUD_R ? -1 : HALF[y < 0 ? 1 - y : 1 + y] == half ? half - 1 : HALF[y < 0 ? 1 - y : 1 + y];
        const u8 *row = (u32)my < (u32)W->h ? W->mini + my * W->w : 0;
        for (s32 x = -half; x <= half; x++) {
            const s32 mx = cx + x;
            u32 c = 1;                                          /* the rim, and past the map */
            if (row && (u32)mx < (u32)W->w && x <= in && x >= -in) c = (people[y + HUD_R] >> (x + HUD_R)) & 1 ? 5 : row[mx] & 15;
            for (u32 px = (u32)(31 + 2 * x), k = 0; k < 2; k++, px++) line[px >> 3] |= c << ((px & 7) << 2);
        }
        for (u32 k = 0; k < 2; k++) {                           /* two pixels a cell */
            const u32 Y = (u32)(31 + 2 * y) + k;
            volatile u32 *t = (volatile u32 *)(OBJ_HUD + ((Y >> 3) << 8) + ((Y & 7) << 2));
            for (u32 x = 0; x < 8; x++) t[x << 3] = line[x];
        }
    }
}

static void hud_show(int on) {
    volatile u16 *o = OAM;
    if (!on) { o[0] = o[4] = 0x0200; return; }
    o[0] = 8 + 24 - 4 - 0; o[1] = 240 - 36; o[2] = (512 + 64) | 0xF000;       /* arrow */
    o[4] = (u16)(((8 + 24 - 32) & 255) | 0x0100 | 0x0400);                  /* map: affine, see-through */
    o[5] = (u16)((240 - 32 - 32) | 0xC000);
    o[6] = 512 | 0xF000;
}

/* ---- the live camera ----------------------------------------------------------------------- */

#include "kanto3d-tilt.h"

/* ---- VBlank -------------------------------------------------------------------------------- */

/* Frame `t` of flashes 16 long. */
static void flash(u32 t) {
    REG_BLDCNT = 0x00BF;
    REG_BLDY = (u16)((t & 8 ? 7 - (t & 7) : t & 7) * 2);
}

static void on_vblank(void) {
    struct Shared *s = SHARED;
    s->ticks++;
    if (s->flash) flash(s->flash++ - 1);
    if (VIEW->live) ground_dma();                               /* the flip's last picture, fading */
    const u16 keys = (u16)(~(u32)REG_KEYINPUT & 0x3FF);
    s->fresh |= keys & ~s->held;
    s->held = keys;
    if (!s->flip) return;
    REG_DISPCNT = s->dispcnt;
    REG_BG2PD = (u16)(s->rows * 256 / 160);
    OAM[3] = OAM[15] = (u16)s->pa;
    OAM[7] = (u16)s->pb;
    OAM[11] = (u16)-s->pb;
    s->frames++;
    s->flip = 0;
}
static void wait_ticks(u32 n) {
    const u32 t = SHARED->ticks;
    while (SHARED->ticks - t < n) {}
}

/* ---- walking ------------------------------------------------------------------------------- */

static inline s32 sin14(u32 a) {                                /* 65536 a turn */
    const u32 i = (a >> 8) & 255, f = a & 255;
    return SIN[i] + (((SIN[i + 1] - SIN[i]) * (s32)f) >> 8);
}

/* At the foot of a front, which only first person has a wall over; nobody who comes from there is held. */
static int at_foot(s32 x, s32 y) { return W->odd && odd_at(x, y) == ODD_FOOT && *cell(x, y); }

static int blocked(s32 x, s32 y) {
    const u32 b = block_at(x, y);
    if ((b & 0x3FF) == NO_META || (b & 0xC00) || (!W->afoot && at_foot(x, y))) return 1;
    if (W->surfing) return !(W->meta_info[b & 0x3FF] & M_WATER);
    if (W->meta_info[b & 0x3FF] & M_WATER) {
        const u32 beh = behaviour(b & 0x3FF);
        if (beh != 0x16 && beh != 0x17) return 1;               /* puddles and shallows are fine */
    }
    const u32 e = b >> 12;
    return e && e != 15 && W->elevation && W->elevation != e;
}

#define RADIUS  15000
static int free_at(s32 x, s32 y) {
    if (blocked((x - RADIUS) >> 16, (y - RADIUS) >> 16) || blocked((x + RADIUS) >> 16, (y - RADIUS) >> 16)
        || blocked((x - RADIUS) >> 16, (y + RADIUS) >> 16) || blocked((x + RADIUS) >> 16, (y + RADIUS) >> 16))
        return 0;
    for (s32 i = 0; i < W->npeople; i++) {
        const s32 ox = (W->people[i].x - x) >> 8, oy = (W->people[i].y - y) >> 8;
        if (ox < 160 && ox > -160 && oy < 160 && oy > -160 && ox * ox + oy * oy < 150 * 150) return 0;
    }
    return 1;
}

/* Directions, the game's order: 1 south, 2 north, 3 west, 4 east. */
static const s8 DX[5] = {0, 0, 0, -1, 1}, DY[5] = {0, 1, -1, 0, 0};
static const u8 PAD[5] = {0, KEY_DOWN, KEY_UP, KEY_LEFT, KEY_RIGHT};

static int warp_at(s32 x, s32 y) {
    const struct Events *ev = W->map->events;
    for (s32 i = 0; ev && i < ev->warps; i++)
        if (ev->warpEvents[i].x + 7 == x && ev->warpEvents[i].y + 7 == y) return 1;
    return 0;
}
/* The way to push on a mat or stairs for them to work, 0 for warps that take whoever steps in. */
static u32 push_of(u32 beh) {
    static const u8 WAY[14] = {4, 3, 2, 1, 0, 0, 0, 0, 0, 0, 4, 3, 4, 3};       /* 0x62 to 0x6F */
    return beh - 0x62u < 14 ? WAY[beh - 0x62] : 0;
}
static int off_map(s32 x, s32 y) { return x < 7 || y < 7 || x >= W->w - 8 || y >= W->h - 7; }

#define GO_NOWHERE  0
#define GO_WARP     1
#define GO_HOP      2
/* What walking `way` out of cell (x, y) into (tx, ty) sets off. */
__attribute__((minsize)) static u32 going(s32 x, s32 y, s32 tx, s32 ty, u32 way) {
    if (warp_at(x, y) && push_of(behaviour(meta_at(x, y))) == way) return GO_WARP;
    if (warp_at(tx, ty) && (!push_of(behaviour(meta_at(tx, ty))) || push_of(behaviour(meta_at(tx, ty))) == way)) return GO_WARP;
    if (off_map(tx, ty) && !off_map(x, y) && !blocked(tx, ty)) return GO_WARP;
    static const u8 LEDGE[5] = {0, 0x3B, 0x3A, 0x39, 0x38};
    if (behaviour(meta_at(tx, ty)) == LEDGE[way] && !blocked(tx + DX[way], ty + DY[way])) return GO_HOP;
    return GO_NOWHERE;
}

/* Whether A does something towards `way`: someone there, a sign, anything with a use. */
__attribute__((noinline)) static int someone_at(s32 x, s32 y) {
    for (s32 i = 0; i < W->npeople; i++)
        if (W->people[i].x >> 16 == x && W->people[i].y >> 16 == y) return 1;
    return 0;
}

__attribute__((minsize)) static int answers(s32 x, s32 y, u32 way) {
    const s32 tx = x + DX[way], ty = y + DY[way];
    if ((u32)tx >= (u32)W->w || (u32)ty >= (u32)W->h) return 0;
    if (someone_at(tx, ty)) return 1;
    const struct Events *ev = W->map->events;
    for (s32 i = 0; ev && i < ev->bgs; i++) {
        const u16 *b = (const u16 *)(ev->bgEvents + i * 12);
        if (b[0] + 7 == tx && b[1] + 7 == ty) return 1;
    }
    return behaviour(meta_at(tx, ty)) >= MB_COUNTER;
}

#include "kanto3d-talk.h"

/* ---- wild Pokemon -------------------------------------------------------------------------- */

#define WILD        (*(const volatile u32 *)0x08F40054)     /* StandardWildEncounter [wild_encounter.c] */
#define WILD_HEADER 0x388                                       /* GetCurrentMapWildMonHeaderId is this far before it */
#define WILD_ODDS   12                                          /* one step in so many, about the game's in tall grass */
#define WILD_CALM   4                                           /* steps without any after the last */

/* Does something jump out here? Which one is the game's to say, once we are back in 2D. */
__attribute__((minsize)) static int ambush(s32 x, s32 y, u32 rng) {
    const u8 *const save1_ = *(const u8 **)HDR->sb1ptr;
    if (!WILD || !(attributes(meta_at(x, y)) >> 24 & 7) || (rng >> 8) % WILD_ODDS) return 0;
    if (*(const u16 *)(save1_ + 0x1040)) return 0;              /* VAR_REPEL_STEP_COUNT */
    if (!((int (*)(u16))HDR->flag_get)(0x828)) return 0;        /* FLAG_SYS_POKEMON_GET */
    return ((u32 (*)(void))(WILD - WILD_HEADER))() << 16 != 0xFFFFu << 16;
}

/* Would a trainer who has not lost yet, and only ever looks one way, see someone at (x,y)? The game looks
 * for that every frame, so the field is all it takes. [trainer_see.c] */
__attribute__((minsize)) static int spotted(s32 x, s32 y) {
    int (*const flag_get)(u16) = (int (*)(u16))HDR->flag_get;
    const struct Events *ev = W->map->events;
    if (!ev || !flag_get(0x828)) return 0;
    const u8 *t = *(const u8 **)HDR->sb1ptr + 0x8E0;
    for (u32 k = 0; k < ev->objects; k++, t += 0x18) {
        const u8 *const script = *(const u8 **)(t + 0x10);
        if (*(const u16 *)(t + 0xC) != 1 || t[9] < 7 || t[9] > 10 || !in_rom(script) || script[0] != 0x5C) continue;
        if (flag_get((u16)(TRAINER_FLAGS + read16(script + 2)))) continue;
        for (s32 i = 0; i < W->npeople; i++) {
            const struct Person *p = &W->people[i];
            if (p->id != t[0]) continue;
            const s32 range = *(const u16 *)(t + 0xE);
            s32 tx = p->x >> 16, ty = p->y >> 16;
            for (s32 n = 0; n < range; n++) {
                tx += DX[p->facing];
                ty += DY[p->facing];
                if (tx == x && ty == y) return t[8] == W->elevation || !t[8];
                if ((u32)tx >= (u32)W->w || (u32)ty >= (u32)W->h || *cell(tx, ty) || someone_at(tx, ty)) break;
            }
        }
    }
    return 0;
}

/* ---- the whole thing ----------------------------------------------------------------------- */

static u8 *heap_block(u32 *bytes) {
    struct Block *best = heap_largest();
    if (!best || best->size < NEED_HEAP) return 0;
    *bytes = best->size;
    return (u8 *)(best + 1);
}

static void fade(int out) {
    REG_BLDCNT = 0x00FF;
    for (u32 i = 0; i <= 8; i++) {
        REG_BLDY = (u16)(out ? i * 2 : 16 - i * 2);
        wait_ticks(1);
    }
    if (!out) { REG_BLDCNT = 0x0440; REG_BLDY = 0; }
}

static void set_quality(struct Hot *h, u32 *row_dist, s32 rows) {
    h->rows = rows;
    h->horizon = rows >> 1;
    h->scale = rows * 137 >> 7;                                 /* 171 pixels at distance 1 */
    h->eye = 168;                                               /* 0.66 tiles */
    h->dv_scale = (s32)(1048576u / (u32)h->scale);
    h->aspect = 80 * 256 / rows;
    h->centre = COLS / 2 << 8;
    h->far_rows = 0;
    for (s32 i = 0; i < rows - h->horizon; i++) {
        row_dist[i] = ((u32)h->scale << 17) / (u32)(2 * i + 1);
        if ((row_dist[i] >> 8) * (u32)h->eye > (15u << 16)) h->far_rows = (u32)i + 1;
    }
    build_sky(h->horizon);
}

static void draw_sky(struct Hot *h, u32 angle) {
    s32 end = 0;
    for (u32 c = 0; c < COLS; c++) if (h->columns->sky_end[c] > end) end = h->columns->sky_end[c];
    const u32 at = ((angle * 1280 >> 16) % SKY_W) & ~1u;
    const u32 first = SKY_W - at < 240 ? SKY_W - at : 240;
    for (s32 y = 0; y < end; y++) {
        const u32 src = (u32)SKY + (u32)y * SKY_W, dst = (u32)h->page + (u32)y * STRIDE;
        REG32(0xD4) = src + at;
        REG32(0xD8) = dst;
        REG32(0xDC) = 0x80000000 | first >> 1;
        if (first < 240) {
            REG32(0xD4) = src;
            REG32(0xD8) = dst + first;
            REG32(0xDC) = 0x80000000 | (240 - first) >> 1;
        }
    }
}

/* The screen goes black, the live camera lets go of its memory and we take what is free. */
__attribute__((minsize)) static u8 *take_over(u32 *bytes, u32 *vblank) {
    volatile u32 *gmain = (volatile u32 *)HDR->gmain;
    volatile struct View *v = VIEW;
    const u32 veil = v->veil;
    if (veil == VEIL_STILL) {                                   /* it stays on screen, from the page alone */
        IN_3D_FLAG = 1;
        copy32((void *)GAME_PAL, v->still + STILL_PAGE + 512, 512);
        heap_give(v->still);
    }
    if (veil == VEIL_BLACK) {                                   /* the game's next VBlank brings its colours back */
        IN_3D_FLAG = 1;
        while (REG_VCOUNT >= 160) {}
        while (REG_VCOUNT < 160) {}
        while (REG_VCOUNT >= 160) {}
    }
    v->veil = 0;
    const struct Block *best = heap_largest();
    if (!best || best->size + (v->block ? BLOCK_BYTES : 0) < NEED_HEAP) {
        IN_3D_FLAG = veil != 0;                                 /* then visit_open brings the field back */
        *vblank = gmain[3];
        return 0;
    }
    IN_3D_FLAG = 1;
    SHARED->ticks = SHARED->frames = SHARED->flash = 0;
    SHARED->flip = 0;
    SHARED->held = 0x3FF;                                       /* what is down already is not news */
    *vblank = gmain[3];
    gmain[3] = (u32)on_vblank | 1;
    if (!veil) fade(1);
    if (veil != VEIL_STILL) REG_DISPCNT = 0;
    if (v->live) {
        REG_DMA0CNT_H = 0;
        v->live = 0;
        fast_copy((void *)0x06000000, v->block, BORROWED);      /* the engine reads the game's tiles */
    }
    REG_DMA0CNT_H = 0;                                          /* or the field's scanline effects */
    v->ready = 0;
    if (v->block) heap_give(v->block);
    v->block = 0;
    return heap_block(bytes);
}

/* Until the page handed over shows, and the other one is free to draw on. */
__attribute__((noinline)) static void visit_wait(void) { while (SHARED->flip) {} }

/* With the picture gone or kept, the field goes on underneath from where it was: its tiles are back, the rest of
 * its screen is not, so what follows is 3D again, another map, or RETURN_TO_FIELD. */
__attribute__((minsize)) static void veil_drop(u32 veil, u32 shown) {
    volatile struct View *const v = VIEW;
    visit_wait();
    if (veil != VEIL_BLACK && !(v->still = heap_take(STILL_BYTES))) veil = VEIL_BLACK;
    if (veil != VEIL_BLACK) {                                   /* the end of our block: textures, done with */
        copy32(v->still, (void *)(shown ? PAGE1 : PAGE0), STILL_PAGE);
        for (u32 i = 0; i < 256; i++) ((u16 *)(v->still + STILL_PAGE))[i] = BG_PAL[i];
        copy32(v->still + STILL_PAGE + 512, W->was, 512);
        if (!shown) copy32((void *)PAGE1, v->still, STILL_PAGE);
        SHARED->dispcnt = 0x0414;
        SHARED->flip = 1;
        visit_wait();
    } else {
        fade(1);
        REG_DISPCNT = 0;
    }
    copy32((void *)0x06000000, (void *)TILES_LOW, 0x4000);      /* in this order: the second lands on the first */
    copy32((void *)0x06004000, (void *)TILES_HIGH, 0x4000);
    v->wait = 0;
    v->clock = (u8)(((SHARED->flash - 2) & 15) + 1);            /* on with the flash that shows, if any does */
    v->veil = (u8)veil;
}

/* Into a battle: the last flash of those since shoot() began, then the picture turns and falls towards us into the dark. */
static void veil_fall(void) {
    volatile struct View *const v = VIEW;
    const u32 t = v->clock;
    if (t < 255) v->clock = (u8)(t + 1);
    if (t < 16) { flash(t); return; }
    const s32 k = t < 80 ? ((s32)t - 16) * 3 / 4 : 48;          /* the game's own way in takes 84 frames underneath */
    const s32 size = 256 - (k * k * 210 / (48 * 48));           /* of a screen pixel in the picture, 24.8 */
    const u32 turn = (u32)(k * k * 5);
    const s32 c = sin14(turn + 0x4000) * size >> 14, s = sin14(turn) * size >> 14;
    REG_BG2PA = (u16)c;
    REG_BG2PB = (u16)-s;
    REG_BG2PC = (u16)(s >> 1);
    REG_BG2PD = (u16)(c >> 1);
    REG_BG2X = (u32)((120 << 8) - 120 * c + 80 * s);
    REG_BG2Y = (u32)((40 << 8) - 120 * (s >> 1) - 80 * (c >> 1));
    REG_BLDCNT = 0x00FF;
    REG_BLDY = (u16)(k > 16 ? (k - 16) / 2 : 0);
}

static void veil_vblank(void) {                                 /* after the game's own handler */
    const volatile struct View *const v = VIEW;
    REG_DMA0CNT_H = 0;
    if (v->veil == VEIL_BLACK) {
        REG_DISPCNT = 0;
        fill32((void *)0x05000000, 0, 1024);                    /* a map's first frame starts halfway down the screen */
        REG_BLDCNT = 0x00FF;
        REG_BLDY = 16;
        return;
    }
    u16 *const ours = (u16 *)(v->still + STILL_PAGE);
    u32 theirs = 0;
    for (u32 i = 0; i < 256 && !theirs; i++) theirs = BG_PAL[i] != ours[i];
    if (theirs) fast_copy(ours + 256, (const void *)0x05000000, 512);   /* the new map's colours, for later */
    fast_copy((void *)0x05000000, ours, 512);
    REG_DISPCNT = 0x0414;
    REG_BG2CNT = 0;
    REG_BG2PA = 0x100;
    REG_BG2PB = REG_BG2PC = 0;
    REG_BG2PD = 0x80;
    REG_BG2X = REG_BG2Y = 0;
    REG_MOSAIC = 0;
    REG_BLDCNT = 0;
    if (v->veil == VEIL_FIGHT) {
        veil_fall();
        if (v->clock > 81) return;
    }
    fast_copy((void *)PAGE1, v->still, STILL_PAGE);             /* the game wrote its windows there */
}

/* Something is about to happen in 2D after all. */
static void veil_lift(int reload) {
    volatile struct View *const v = VIEW;
    const u32 veil = v->veil;
    v->veil = 0;
    if (!veil) return;
    if (veil != VEIL_BLACK) heap_give(v->still);
    if (reload) { ((void (*)(void))(HDR->cb2_overworld + RETURN_TO_FIELD))(); return; }
    REG_DISPCNT = GAME_REGS[0];
    for (u32 i = 4; i < 16; i++) REG16(i * 2) = GAME_REGS[i];
    REG_BLDCNT = GAME_REGS[0x50 / 2];
    REG_BLDY = GAME_REGS[0x54 / 2];
}

/* What both ways of leaving the field share. */
struct Visit {
    u32 *iwram, *iwram2, *iwram3;   /* what was there */
    u32 vblank;
    u16 *pal;
    u8 *used;
    u8 *mem, *end;                  /* what is left of the heap block */
};
#define TAKE(type, n) ({ void *p_ = v->mem; v->mem += ((n) * sizeof(type) + 3) & ~3u; (type *)p_; })

static struct ObjectEvent *player(void) {
    return &((struct ObjectEvent *)HDR->objects)[((const u8 *)HDR->avatar)[5] & 15];
}

__attribute__((minsize)) static int visit_open(struct Visit *v, int walk) {
    u32 bytes = 0;
    const u32 veil = VIEW->veil;
    v->mem = take_over(&bytes, &v->vblank);
    if (!v->mem) {
        if (IN_3D_FLAG) {
            ((volatile u32 *)HDR->gmain)[3] = v->vblank;
            ((void (*)(void))(HDR->cb2_overworld + RETURN_TO_FIELD))();
        }
        AUTO->phase = 0;
        return 0;
    }
    v->end = v->mem + bytes;
    AUTO->phase = 0;
    const struct ObjectEvent *me = player();
    v->iwram = TAKE(u32, 1024);
    v->iwram2 = TAKE(u32, IWRAM2_BYTES / 4);
    v->iwram3 = 0;
    copy32(v->iwram, (void *)HDR->iwram, 4096);
    copy32(v->iwram2, (void *)HDR->iwram2, IWRAM2_BYTES);
    fill32(v->mem, 0, (u32)(v->end - v->mem) & ~3u);
    if (!walk) v->mem -= BAKE_STACK;                            /* the flyover bakes nothing: its World starts past the stack */
    W = TAKE(struct World, 1);
    W->vm = (const struct VMap *)HDR->vmap;
    W->map = (const struct MapHeader *)HDR->map_header;
    W->layout = W->map->layout;
    W->w = W->vm->w;
    W->h = W->vm->h;
    W->indoor = W->map->type == 8 || W->map->type == 9;
    W->cave = W->map->type == 4;
    W->shade = W->map->weather == 11;
    W->elevation = me->elevation & 15;
    W->surfing = ((const u8 *)HDR->avatar)[0] >> 3 & 1;
    W->meta_info = TAKE(u8, 1024);
    W->slot_of = TAKE(u8, SLOT_IDS);
    W->bg_map = TAKE(u8, 256);
    W->obj_map = TAKE(u8, 256);
    W->dark = TAKE(u8, 256);
    W->haze = TAKE(u8, 256);
    W->soft = walk ? TAKE(u8, 128) : 0;                         /* a flyover is short of memory */
    W->facades = TAKE(struct Facade, MAX_IDS + 1);
    W->shift = 5;
    while ((1 << W->shift) < W->w + 2) W->shift++;
    W->cells = TAKE(u8, (u32)(W->h + 2) << W->shift);
    W->mini = TAKE(u8, W->w * W->h);
    v->pal = TAKE(u16, 256);
    /* in first person gMain.oamBuffer holds the floor's window */
    u16 *const was = walk ? TAKE(u16, 256) : (u16 *)(HDR->gmain + 0x38);
    const volatile u16 *const game = veil == VEIL_STILL ? (const volatile u16 *)GAME_PAL : BG_PAL;
    for (u32 i = 0; i < 256; i++) was[i] = game[i];
    W->was = was;
    if (veil != VEIL_STILL) BG_PAL[0] = 0;

    copy32((void *)HDR->iwram2, __floor_start, (u32)__floor_end - (u32)__floor_start);     /* hot_compose is in it */
    copy32((void *)HDR->iwram, __prep_start, (u32)__prep_end - (u32)__prep_start);
    W->prep = 1;
    /* tile graphics out of the pages' way */
    copy32((void *)TILES_HIGH, (void *)0x06004000, 0x4000);
    copy32((void *)TILES_LOW, (void *)0x06000000, 0x4000);
    W->arena = v->mem;                                          /* a scratch until something is baked */
    W->pal = v->pal;
    v->used = W->haze;                                          /* free until the palette is built */
    survey(v->used);
    build_palette(v->used, v->pal);
    if (!walk) W->prep = 0;
    return 1;
}

/* The rest of the block is for textures. */
static void visit_ready(struct Visit *v) {
    W->arena = W->arena_at = W->arena_next = W->arena_lap = v->mem;
    W->arena_end = v->end;
}

static void visit_screen(struct Visit *v) {
    for (u32 i = 0; i < 256; i++) BG_PAL[i] = v->pal[i];
    REG_BG2CNT = 0;
    REG_BG2PA = 0x100;
    REG_BG2PB = REG_BG2PC = 0;
    REG_BG2X = REG_BG2Y = 0;
    REG_MOSAIC = 0;
}

/* Hand a finished page over. */
static void visit_show(u32 page, u32 rows, u32 angle) {
    SHARED->pa = (s16)-(sin14(angle) >> 6);                     /* screen to map: up is (cos, sin), right (-sin, cos) */
    SHARED->pb = (s16)-(sin14(angle + 0x4000) >> 6);
    SHARED->rows = (u8)rows;
    SHARED->dispcnt = (u16)(0x1444 | page << 4);
    SHARED->flip = 1;
}

static void visit_dark(void) {
    visit_wait();
    fade(1);
    REG_DISPCNT = 0;
    BG_PAL[0] = 0;
    REG_BLDCNT = 0;
    for (u32 i = 0; i < 128; i++) OAM[i * 4] = 0x0200;
}

static void visit_close(struct Visit *v, int veiled) {
    volatile u32 *gmain = (volatile u32 *)HDR->gmain;
    copy32((void *)HDR->iwram, v->iwram, 4096);
    if (v->iwram3) {
        copy32((void *)IWRAM3, v->iwram3, IWRAM3_BYTES);
        DMA3_LOCKED = 0;
    }
    copy32((void *)HDR->iwram2, v->iwram2, IWRAM2_BYTES);
    gmain[3] = v->vblank;
    ((volatile u16 *)gmain)[0x28 / 2] = ((volatile u16 *)gmain)[0x2C / 2] = (u16)(~(u32)REG_KEYINPUT & 0x3FF);   /* not news to the field */
    /* gCamera.active stays set from a map's edge to the next step, and we take none: update_objects would move
     * everyone by a map's length once more, the player too. [fieldmap.c, event_object_movement.c] */
    *(volatile u32 *)(HDR->objects - 0x20) = 0;
    ((void (*)(s32, s32))HDR->update_objects)(0, 0);            /* people near here in, far ones out */
    if (!veiled) ((void (*)(void))(HDR->cb2_overworld + RETURN_TO_FIELD))();
}

static void dma_copy(u32 to, const u32 *from, const u32 *end) {
    REG32(0xD4) = (u32)from;
    REG32(0xD8) = to;
    REG32(0xDC) = 0x84000000 | (u32)(end - from);
}

/* One ray every eight columns, more where they disagree. Only something over ten tiles away is
 * narrow enough to slip between two that agree. */
static void cast_all(struct Hot *h) {
    typedef void (*CastFn)(struct Hot *, u32, struct Faces *);
    typedef void (*SpanFn)(struct Hot *, u32, u32, const struct Faces *, const struct Faces *, struct Faces *);
    const CastFn ray = (CastFn)HOT(cast);
    const SpanFn between = (SpanFn)HOT(span);
    struct Faces *a = &h->faces[0], *b = &h->faces[1];
    struct Run *const r = h->shared;
    r->level = h->horizon << 8;
    r->eye = h->eye;
    r->dv_scale = h->dv_scale;
    r->rows = h->rows;
    r->horizon = h->horizon;
    r->reach = h->reach;
    r->h = h;
    r->texture = h->texture;
    r->roof = h->roof;
    dma_copy(IWRAM3, __roof_start, __roof_end);
    ray(h, 0, a);
    for (u32 col = 0; col < COLS; col += 8) {
        ray(h, col + 8, b);
        between(h, col, 3, a, b, &h->faces[2]);
        struct Faces *t = a; a = b; b = t;
    }
    dma_copy(IWRAM3, __extra_start, __extra_end);
}

#include "kanto3d-fight.h"

__attribute__((minsize, noinline)) static void explore(int resume) {
    struct Visit visit, *const v = &visit;
    const u32 kept = VIEW->veil == VEIL_STILL;
    if (!visit_open(v, 1)) return;
    W->mean = TAKE(u16, SLOT_IDS);
    v->iwram3 = TAKE(u32, IWRAM3_BYTES / 4);                    /* the flyover needs the room more */
    DMA3_LOCKED = 1;
    copy32(v->iwram3, (void *)IWRAM3, IWRAM3_BYTES);
    struct ObjectEvent *me = player();
    W->part = TAKE(struct Part, MAX_IDS + 1);
    W->odd = TAKE(u8, 1024);
    build_cells(1);
    u8 *const window = (u8 *)HDR->gmain + 0x38;                 /* gMain.oamBuffer, unused until the exit rebuilds it */
    W->occ = TAKE(u8, 16 * (MAX_IDS + 1));
    W->tex = TAKE(const u8 *, 2 * (MAX_IDS + 1));
    struct Hit *hits = TAKE(struct Hit, (COLS + 1) * MAX_HITS);
    u32 *row_dist = TAKE(u32, MAX_ROWS);
    u8 *shape = TAKE(u8, 256), *front = TAKE(u8, 256), *high = TAKE(u8, 256), *deep = TAKE(u8, 256);
    u32 *skin = TAKE(u32, 4 << 8);
    s16 *cam = TAKE(s16, COLS + 1);                             /* not in `hot`: the stack is short */
    u16 *zdist = TAKE(u16, COLS + 1);
    u16 *reach = TAKE(u16, 128);
    u8 *zclip = TAKE(u8, COLS + 1);
    W->floor_far = TAKE(u8, FLOOR_SLOTS * 64);
    struct Decor *const decor = TAKE(struct Decor, 1);
    visit_ready(v);
    for (s32 i = 1; i <= W->ids; i++) if (!W->part[i].wide) { measure((u32)i); mend((u32)i); }
    if (W->indoor || W->cave) close_rooms();
    for (u32 m = 0; m < SLOT_IDS; m++) W->slot_of[m] = NO_SLOT;
    W->sea_slot = NO_SLOT;
    gather_people(((const u8 *)HDR->avatar)[5] & 15);
    hud_colours();
    decor->map = W->mini;
    decor->w = W->w;
    decor->h = W->h;
    for (s32 y = 0; y < W->h; y++) for (s32 x = 0; x < W->w; x++)
        if (!*cell(x, y)) W->mini[y * W->w + x] |= (u8)(plant_of(meta_at(x, y)) << 4);
    grass_shades(v->pal);
    find_lawn();
    if (W->lawn != NO_META && !W->indoor) W->plain = W->lawn;
    for (s32 i = 0; i < W->npeople; i++) {
        const s32 x = W->people[i].x >> 16, y = W->people[i].y >> 16;
        if ((u32)x < (u32)W->w && (u32)y < (u32)W->h) W->mini[y * W->w + x] |= 0x80;
    }

    struct Run shared;
    struct Hot hot, *const h = &hot;                            /* the stack is IWRAM too */
    const HotFn floor_ = (HotFn)(HDR->iwram2 + ((u32)hot_floor - (u32)__floor_start));
    const ColumnsFn columns = (ColumnsFn)DRAW(draw_columns);
    h->part = W->part;
    h->recip30 = (void *)(IWRAM3 + ((u32)recip30 - (u32)__roof_start));
    h->aim = (void *)(ASIDE + ((u32)hot_aim - (u32)__aside_start));
    h->murky = W->cave;
    h->shared = &shared;
    h->recip30_aside = (void *)(ASIDE + ((u32)recip30_aside - (u32)__aside_start));
    h->roof = (void *)(IWRAM3 + ((u32)hot_roof - (u32)__roof_start));
    h->march = (void *)(IWRAM3 + ((u32)march - (u32)__roof_start));
    h->look = (void *)(ASIDE + ((u32)hot_look - (u32)__aside_start));
    h->run = (void *)(IWRAM3 + ((u32)hot_run - (u32)__roof_start));
    h->side = (void *)(ASIDE + ((u32)hot_side - (u32)__aside_start));
    h->ridge = (void *)(ASIDE + ((u32)hot_ridge - (u32)__aside_start));
    h->texture = (void *)(ASIDE + ((u32)hot_texture - (u32)__aside_start));
    h->work = (struct Column *)(IWRAM3 + ROOF_BYTES);
    h->faces = (struct Faces *)(IWRAM3 + IWRAM3_BYTES - 5 * sizeof(struct Faces));
    h->columns = (struct Columns *)(HDR->iwram2 + ((u32)__floor_end - (u32)__floor_start));
    h->cells = W->cells;
    h->cell_stride = 1 << W->shift;
    h->cell_shift = W->shift;
    h->cell_x0 = h->cell_y0 = -1;
    h->recip = RECIP;
    h->floor_near = (const u8 *)FLOOR_NEAR;
    h->floor_far = W->floor_far;
    h->row_dist = row_dist;
    h->occ = W->occ;
    h->tex = W->tex;
    h->bake = bake_apart;
    h->hits = hits;
    h->window = window;
    h->haze_colour = (PAL_SKY + 14) * 0x101;
    for (s32 i = 0; i <= COLS; i++) cam[i] = (s16)((2 * i + 1 - COLS) * 11469 / COLS);     /* 0.70 */
    h->cam = cam;
    for (s32 i = 1; i <= W->ids; i++) shape[i] = (u8)(W->facades[i].height | W->facades[i].kind << 4);
    for (u32 i = 1; i <= (u32)W->ids; i++) {
        const struct Facade *g = &W->facades[i];
        front[i] = g->height;
        if (g->repeats == ROCK) { front[i]--; deep[i] = 1; continue; }
        if (g->kind || g->repeats || g->height < 3 || W->indoor || W->cave || is_round(g, i)) continue;
        front[i] = (u8)front_of(g);
        deep[i] = g->height - g->capped;
    }
    for (s32 i = 1; i <= W->ids; i++) high[i] = W->facades[i].kind == KIND_TREE ? 0 : (u8)((front[i] + W->facades[i].height) << 3);
    h->high = high;
    W->front = h->front = front;
    W->deep = h->deep = deep;
    skin_walls(skin);
    h->skin = skin;
    s32 tallest = 16;
    for (s32 i = 1; i <= W->ids; i++) {
        const s32 top = (front[i] + W->facades[i].height) << 3;        /* a roof rises half a tile a row */
        if (top > tallest) tallest = top;
    }
    tallest -= 10;                                              /* above the eye, in 1/16 tiles */
    for (s32 i = 0; i < 128; i++) {
        const s32 above = i - 11;                               /* the bob lifts the eye by a half */
        const s32 r = above > 0 ? (tallest << 8) / above + 16 : 0xFFFF;
        reach[i] = (u16)(r > 0xFFFF ? 0xFFFF : r);
    }
    h->reach = reach;
    shape[END_CELL] = 255;
    h->shape = shape;
    h->zdist = zdist;
    h->zclip = zclip;
    s32 rows = 80;
    set_quality(h, row_dist, rows);

    /* where the player stands */
    s32 x = (me->x << 16) + 32768, y = (me->y << 16) + 32768;
    static const u16 FACING[5] = {0x4000, 0x4000, 0xC000, 0x8000, 0x0000};
    const u32 dir = me->facing & 15;
    u32 angle = FACING[dir > 4 ? 0 : dir];
    s32 cx = me->x, cy = me->y;
    if (resume && AUTO->x >> 16 == cx && AUTO->y >> 16 == cy) {
        x = AUTO->x;
        y = AUTO->y;
        angle = AUTO->angle;
    }
    slide_window(h, cx, cy, -1000, -1000);
    hud_init();
    fill32((void *)OBJ_HUD, 0, 2048);
    hud_map(cx, cy);
    int hud = 1;
    hud_show(hud);
    W->prep = 0;
    copy32((void *)ASIDE, __aside_start, (u32)__aside_end - (u32)__aside_start);
    copy32((void *)HDR->iwram, __hot_start, (u32)__hot_end - (u32)__hot_start);     /* the renderer */

    if (!kept) visit_screen(v);

    s32 vf = 0, vs = 0, va = 0;                                 /* forward, sideways, turning */
    u32 stride = 0, page = 0, shown = 0;
    int armed = 0;
    u32 way = 0, phase = 0, veil = 0;                           /* how to leave */
    u32 due = 0, ahead = 0;                                     /* the phase of a battle, once we look `ahead` at where it will be */
    u32 hop = 0, idle = 0, rng = 1, poured = 0, calm = 0;
    u32 last = SHARED->ticks;
    for (;;) {
        if (HDR->help_disable) *(volatile u8 *)HDR->help_disable = 1;
        const u32 keys = due ? 0 : SHARED->held, fresh = due ? 0 : SHARED->fresh;
        SHARED->fresh = 0;
        if (!(keys & (KEY_R | KEY_SELECT))) armed = 1;
        if ((fresh & KEY_START) || (armed && (keys & (KEY_R | KEY_SELECT)) == (KEY_R | KEY_SELECT))) break;
        if ((fresh & KEY_SELECT) && !(keys & KEY_R)) hud_show(hud = !hud);
        static const u8 TO_WAY[4] = {4, 1, 3, 2};               /* from the angle: east, south, west, north */
        const u32 facing = TO_WAY[((angle + 0x2000) >> 14) & 3];
        struct Talk said;
        said.n = 0;
        struct Person *who = 0;
        u32 looked = 0;
        if ((fresh & KEY_A) && !hop && answers(cx, cy, facing)) {
            const u8 *const script = script_at(cx + DX[facing], cy + DY[facing], facing, &who);
            if (!FONT || !script || !read_script(script, who ? who->id : 0, &said)) {
                way = facing;
                if (!script || !((FONT && said.fight) || fight_waits(script, 300))) { phase = AUTO_TALK; break; }
                due = AUTO_TALK;                                /* it comes to a battle */
                ahead = fight_way(x, y, angle);
                said.n = 0;
                last = SHARED->ticks;
                continue;
            }
            static const u8 BACK[5] = {0, 2, 1, 4, 3};
            if (who) looked = who->facing;
            if (who && !(graphics(who->gfx)->slot & 0x40)) who->facing = BACK[facing];
            vf = vs = va = 0;
        }

        const u32 now = SHARED->ticks;
        u32 steps = now - last;
        last = now;
        if (steps > 6) steps = 6;
        idle += steps;
        if (idle > 80 && W->npeople) {                          /* people look around */
            idle = 0;
            rng = noise(rng + now);
            struct Person *p = &W->people[(rng >> 8) % (u32)W->npeople];
            if (p->moves) p->facing = (u8)(1 + (rng & 3));
        }
        if (due) {
            const s32 turn = (s16)(ahead - angle), most = turn < 0 ? -turn : turn;
            if (!most) { phase = due; break; }
            s32 by = (most >> 3) * (s32)steps;
            by = by < 160 ? 160 : by > most ? most : by;
            if (by > most) by = most;
            angle = (angle + (u32)(turn < 0 ? -by : by)) & 0xFFFF;
            vf = vs = va = 0;
        }
        while (steps-- && !phase && !due) {
            if (hop) {                                          /* over a ledge, two cells in half a second */
                hop--;
                x += DX[way] << 12;
                y += DY[way] << 12;
                if (DX[way]) y += ((s32)((y & ~0xFFFF) + 32768) - y) >> 3;
                else x += ((s32)((x & ~0xFFFF) + 32768) - x) >> 3;
                continue;
            }
            const s32 top = (keys & KEY_B) ? 8200 : 4400;       /* the game's run and walk, 1/65536 tile a frame */
            const s32 want_f = (keys & KEY_UP) ? top : (keys & KEY_DOWN) ? -top * 3 / 4 : 0;
            const s32 want_s = (keys & KEY_R) ? top * 3 / 4 : (keys & KEY_L) ? -top * 3 / 4 : 0;
            const s32 want_a = (keys & KEY_RIGHT) ? 480 : (keys & KEY_LEFT) ? -480 : 0;
            vf += (want_f - vf) >> 2;
            vs += (want_s - vs) >> 2;
            va += (want_a - va) >> 2;
            if (!want_f && vf < 0 && vf > -8) vf = 0;
            if (!want_s && vs < 0 && vs > -8) vs = 0;
            if (!want_a && va < 0 && va > -8) va = 0;
            angle = (angle + (u32)va) & 0xFFFF;
            const s32 c = sin14(angle + 0x4000), s = sin14(angle);
            const s32 mx = (vf * c - vs * s) >> 14, my = (vf * s + vs * c) >> 14;
            const s32 ox = x, oy = y;
            W->afoot = 0;                                       /* until clear of it, or the way out would stick */
            for (s32 i = -RADIUS; i <= RADIUS; i += 2 * RADIUS)
                W->afoot |= (u8)(at_foot((x + i) >> 16, (y - RADIUS) >> 16) | at_foot((x + i) >> 16, (y + RADIUS) >> 16));
            if (mx && free_at(x + mx, y)) x += mx;
            if (my && free_at(x, y + my)) y += my;
            const s32 went = (x > ox ? x - ox : ox - x) + (y > oy ? y - oy : oy - y);
            stride += (u32)went;
            if (!(keys & (KEY_UP | KEY_DOWN | KEY_L | KEY_R))) continue;
            const s32 ax = mx < 0 ? -mx : mx, ay = my < 0 ? -my : my;
            if (ax + ay < 1000) continue;
            const u32 to = ax > ay ? (mx > 0 ? 4 : 3) : my > 0 ? 1 : 2;
            const s32 fx = ox >> 16, fy = oy >> 16;
            const int crossed = x >> 16 != fx || y >> 16 != fy;
            if (!crossed && (ax > ay ? x != ox : y != oy)) continue;
            u32 dir = to;
            if (crossed) dir = x >> 16 > fx ? 4 : x >> 16 < fx ? 3 : y >> 16 > fy ? 1 : 2;
            const u32 what = going(fx, fy, fx + DX[dir], fy + DY[dir], dir);
            if (what == GO_NOWHERE) continue;
            x = ox;
            y = oy;
            way = dir;
            if (what == GO_WARP) {
                phase = AUTO_WALK;
                veil = !warp_at(fx, fy) && off_map(fx + DX[dir], fy + DY[dir]) ? VEIL_STILL : VEIL_BLACK;
            }
            else { hop = 32; vf = vs = 0; }
        }
        if (phase) break;
        if (!due && ((x >> 16) != cx || (y >> 16) != cy)) {
            const s32 ox = cx, oy = cy;
            cx = x >> 16;
            cy = y >> 16;
            const u32 e = block_at(cx, cy) >> 12;
            if (e && e != 15) W->elevation = (u8)e;
            slide_window(h, cx, cy, ox, oy);
            hud_map(cx, cy);
            rng = noise(rng + now);
            const u8 *const scene = hop ? 0 : step_script(cx, cy, W->elevation);
            if (scene) {
                way = facing;
                if (!fight_waits(scene, 620)) { phase = AUTO_STEP; break; }
                due = AUTO_STEP;
            }
            else if (!hop && spotted(cx, cy)) { way = facing; due = AUTO_BACK; }
            if (++calm > WILD_CALM && !hop && !due && ambush(cx, cy, rng)) { way = facing; due = AUTO_FIGHT; }
            if (due) ahead = fight_way(x, y, angle);
        }

        if (now - poured > 9 && W->sea_slot != NO_SLOT) {
            poured = now;
            W->drift++;
            pour(W->sea_slot, W->sea_px);
        }

        h->px = x;
        h->py = y;
        h->dx = sin14(angle + 0x4000);
        h->dy = sin14(angle);
        h->eye = 168 + (sin14(stride >> 1) >> 11) + (hop ? sin14(hop << 10) >> 8 : 0);       /* a step's bob, a hop */
        const s32 ew = h->dx < 0 ? -h->dx : h->dx, ns = h->dy < 0 ? -h->dy : h->dy, broad = ew * 3 / 2 > ns ? ew * 3 / 2 : ns;
        h->squeeze = broad < 0x4000 ? 256 : broad >> 6;
        h->page = (u8 *)(page ? PAGE1 : PAGE0);
        cast_all(h);                                            /* touches no page, so it need not wait for one */
        visit_wait();
        draw_sky(h, angle);
        floor_(h);
        columns(hits, h->columns->nhits, COLS, MAX_HITS * sizeof(struct Hit));
        for (u32 i = 1; i < PLANTS; i++) if (W->plant[i] && !decor->plant[i].tex) plant_picture(decor, i);
        draw_people(h, decor);

        visit_show(page, (u32)rows, angle);
        page ^= 1;
        if (said.n) {                                           /* the picture stays while they talk */
            visit_wait();
            talk(&said, (void *)(page ? PAGE1 : PAGE0));
            keep_notes(&said);
            if (said.notes && frame_script()) { way = facing; phase = AUTO_BACK; break; }
            if (who && !who->moves) who->facing = (u8)looked;   /* back to what they were at */
            last = SHARED->ticks;
            SHARED->fresh = 0;
        }
        if (!shown) {
            shown = 1;
            visit_wait();
            if (kept) { visit_screen(v); REG_BLDCNT = 0x0440; REG_BLDY = 0; }   /* its colours, before the beam is back */
            else fade(0);
            last = SHARED->ticks;
            SHARED->fresh = 0;
        }
    }

    if (due) {
        SHARED->flash = due == AUTO_FIGHT;                      /* the picture takes most of a second */
        const int shot = shoot(v, h, decor, row_dist, angle);
        if (due == AUTO_FIGHT && shot) veil = VEIL_FIGHT;
        else {
            SHARED->flash = 0;
            REG_BLDCNT = 0x0440;
            REG_BLDY = 0;
        }
        page = 1;
    }
    if (veil) veil_drop(veil, page ^ 1);
    else visit_dark();

    /* the 2D player stands where we stopped, facing the same way */
    me->initX = me->x = me->prevX = (s16)cx;
    me->initY = me->y = me->prevY = (s16)cy;
    static const u8 TO_DIR[4] = {4, 1, 3, 2};                   /* east, south, west, north */
    me->facing = (u8)((phase ? way : TO_DIR[((angle + 0x2000) >> 14) & 3]) * 0x11);
    me->elevation = (u8)(W->elevation * 0x11);
    s16 *pos = *(s16 **)HDR->sb1ptr;
    pos[0] = (s16)(cx - 7);
    pos[1] = (s16)(cy - 7);
    AUTO->fx = pos[0];
    AUTO->fy = pos[1];
    AUTO->group = ((const u8 *)pos)[4];
    AUTO->num = ((const u8 *)pos)[5];
    AUTO->x = x;
    AUTO->y = y;
    AUTO->angle = (u16)angle;
    AUTO->key = PAD[way];
    AUTO->timer = 60;
    AUTO->quiet = 0;
    AUTO->phase = (u8)phase;
    if (!phase) {                                               /* rise back out of the player's eyes */
        VIEW->flip = FLIP_OUT;
        VIEW->dive = 64;
        VIEW->wait = 10;
        VIEW->yaw = (u16)angle;
    }

    visit_close(v, veil != 0);
}

#include "kanto3d-fly.h"

/* sGlobalScriptContextStatus [script.c] is no longer CONTEXT_SHUTDOWN. */
static int scripted(void) { return *(const volatile u8 *)(HDR->field_lock - 0xF4) != 2; }

/* One field frame with the player's part played for them. True when 3D can go on. */
__attribute__((minsize)) static int autopilot(volatile u32 *gmain, const u8 *avatar) {
    volatile u16 *held = (volatile u16 *)gmain + 0x2C / 2, *fresh = held + 1;
    const s16 *pos = *(const s16 *const *)HDR->sb1ptr;
    const int locked = *(const volatile u8 *)HDR->field_lock;
    const int still = !locked && avatar[3] != 1;
    const int elsewhere = ((const u8 *)pos)[4] != AUTO->group || ((const u8 *)pos)[5] != AUTO->num;
    const int moved = elsewhere || pos[0] != AUTO->fx || pos[1] != AUTO->fy;
    if (!locked) *held = *fresh = 0;
    struct ObjectEvent *const me = player();
    volatile u8 *const flags = (volatile u8 *)me;               /* of its movement: 0x40 under way, 0x80 done */
    if (VIEW->veil == VEIL_STILL) {
        if (elsewhere ? (flags[0] & 0xC0) == 0x40 : AUTO->timer && !locked) {
            AUTO->quiet = 0;
            if (!elsewhere) { AUTO->timer--; *held = (u16)(AUTO->key | (avatar[0] & 6 ? 0 : KEY_B)); }     /* run, if they can */
            if (AUTO->timer == 59) *fresh = AUTO->key;
            ((void (*)(void))gmain[0])();
            return 0;
        }
        if (elsewhere && !AUTO->quiet++) return 0;              /* the game's camera is a frame behind the player */
        /* There, and the game has not looked yet at what waits here. */
        const u32 way = AUTO->key == KEY_RIGHT ? 4 : AUTO->key == KEY_LEFT ? 3 : AUTO->key == KEY_DOWN ? 1 : 2;
        if (locked || (elsewhere && (frame_script() || step_script(me->x, me->y, me->elevation & 15)))) {
            AUTO->phase = locked ? AUTO_BACK : AUTO_STEP;
            veil_lift(1);
            return 0;
        }
        flags[0] &= 0x3F;                                       /* ObjectEventClearHeldMovement */
        flags[0x1C] = 0xFF;
        ((volatile u8 *)avatar)[2] = ((volatile u8 *)avatar)[3] = 0;
        if (elsewhere) {                                        /* just inside, still looking the same way */
            AUTO->x = DX[way] ? (me->x << 16) + (DX[way] > 0 ? 1000 : 64500) : (me->x << 16) + (AUTO->x & 0xFFFF);
            AUTO->y = DY[way] ? (me->y << 16) + (DY[way] > 0 ? 1000 : 64500) : (me->y << 16) + (AUTO->y & 0xFFFF);
        }
        AUTO->phase = 0;
        return 1;
    }
    if (VIEW->veil && !(VIEW->veil == VEIL_FIGHT && AUTO->phase == AUTO_FIGHT) && ((locked && scripted()) || ++VIEW->wait == 0)) {  /* a scene starts behind the door */
        veil_lift(!elsewhere);
        AUTO->phase = AUTO_BACK;
    }
    switch (AUTO->phase) {
    case AUTO_STEP:
        if (!still) break;
        AUTO->phase = AUTO_BACK;
        AUTO->quiet = 0;
        {
            const u8 *const script = step_script(me->x, me->y, me->elevation & 15);
            if (script && SETUP_SCRIPT) ((void (*)(const u8 *))SETUP_SCRIPT)(script);
        }
        break;
    case AUTO_WALK:
        if (locked) break;
        if (elsewhere || !AUTO->timer || (moved && AUTO->timer < 40)) { AUTO->phase = AUTO_BACK; break; }
        AUTO->timer--;
        *held = AUTO->key;
        if (AUTO->timer == 59) *fresh = AUTO->key;
        break;
    case AUTO_TALK:
        if (!still) break;
        *held = *fresh = KEY_A;
        AUTO->phase = AUTO_BACK;
        break;
    case AUTO_FIGHT:
        if (!still) break;
        AUTO->phase = AUTO_BACK;
        {
            /* the odds were ours: ask until the game agrees, or shows it never will */
            const struct MapHeader *const map = (const struct MapHeader *)HDR->map_header;
            const struct VMap *const vm = (const struct VMap *)HDR->vmap;
            const u32 m = vm->map[(pos[1] + 7) * vm->w + pos[0] + 7] & 0x3FF, far = m >= PRIMARY_TILES;
            const u32 what = map->layout->tilesets[far]->attributes[far ? m - PRIMARY_TILES : m];
            int (*const wild)(u32, u32) = (int (*)(u32, u32))WILD;
            u32 i = 0;
            while (i < 250 && !(wild(what, what & 0x1FF) & 255)) i++;
            if (i == 250) veil_lift(1);
        }
        break;
    case AUTO_BACK:
        AUTO->quiet = still ? AUTO->quiet + 1 : 0;
        if (AUTO->quiet > 8) { AUTO->phase = 0; return 1; }
        break;
    default:
        AUTO->phase = 0;
    }
    ((void (*)(void))gmain[0])();                               /* CB1_Overworld, back in place */
    return 0;
}

/* The hook and Mom's script know these two addresses: 0x08F40041 and 0x08F40049. */
__attribute__((section(".text.entry"), naked, used))
void entries_(void) {
    __asm__(".align 2\n ldr r3, 1f\n bx r3\n .align 2\n 1: .word kanto3d_main\n"
            " ldr r3, 2f\n bx r3\n .align 2\n 2: .word kanto3d_vblank\n"
            " .word 0, 0, 0, 0, 0\n");                              /* FONT, WILD, SETUP_SCRIPT, SPECIALS, PLTT */
}

__attribute__((used))
void kanto3d_main(u32 from) {                                   /* 1 from the hook; MOM's script passes our address */
    const u8 *avatar = (const u8 *)HDR->avatar;
    volatile u32 *gmain = (volatile u32 *)HDR->gmain;
    if (gmain[1] != HDR->cb2_overworld) return;
    int resume = 0;
    if (from == 1) {
        if (AUTO->phase) {
            if (!autopilot(gmain, avatar)) return;
            resume = 1;
        } else if (*(const volatile u8 *)HDR->field_lock) return;       /* a menu, a script */
    }
    if (avatar[3] == 1) return;                                 /* between two tiles */
    if (from == 1 && VIEW->go == GO_FLY) fly();
    else explore(resume);
    VIEW->go = 0;
    IN_3D_FLAG = 0;
}

/* callback1 while something of ours is about to start: the field stands still. */
static void our_callback1(void) {
    volatile struct View *v = VIEW;
    ((volatile u32 *)HDR->gmain)[0] = CB1_OVERWORLD;
    if (AUTO->phase) { kanto3d_main(1); return; }
    if (v->go == GO_FIRST && v->flip == FLIP_IN && ++v->wait < 90) return;
    v->flip = v->dive = 0;
    kanto3d_main(1);
    v->go = 0;
}

/* R with SELECT, START or B. */
__attribute__((minsize)) static void chords(void) {
    volatile struct View *v = VIEW;
    volatile u32 *gmain = (volatile u32 *)HDR->gmain;
    const u32 keys = ~(u32)REG_KEYINPUT & 0x3FF;                /* by the time gMain has them the field has used them */
    if (gmain[0] != CB1_OVERWORLD) return;
    if (!AUTO->phase && !v->go) {
        if (!(keys & KEY_R) || !(keys & (KEY_SELECT | KEY_START | KEY_B))) { v->keys = 0; return; }
        if (v->keys || v->flip || *(const volatile u8 *)HDR->field_lock) return;
        if (keys & KEY_B) {
            v->keys = 1;
            v->level = v->level == 2 ? 0 : v->level + 1;
            return;
        }
        const u8 *avatar = (const u8 *)HDR->avatar;
        if (avatar[3] == 1) return;                             /* between two tiles: as soon as they are done */
        v->keys = 1;
        v->go = keys & KEY_START ? GO_FLY : GO_FIRST;
        v->flip = v->go == GO_FIRST ? FLIP_IN : 0;
        v->wait = 0;
        static const u8 LOOK[5] = {0x40, 0x40, 0xC0, 0x80, 0x00};
        const u32 dir = ((const struct ObjectEvent *)HDR->objects)[avatar[5] & 15].facing & 15;
        v->yaw = (u16)(LOOK[dir > 4 ? 0 : dir] << 8);
    }
    gmain[0] = (u32)our_callback1 | 1;
}

/* From the hook, every VBlank after the game's own handler; `idle` when the field had finished its frame. */
__attribute__((noinline)) static void field_vblank(u32 idle);
__attribute__((used))
void kanto3d_vblank(u32 idle) {                                 /* apart: in 3D the stack has no room for the live camera's */
    if (IN_3D_FLAG) return;
    if (VIEW->fight && VIEW->magic == VIEW_MAGIC) {
        if (!in_field()) {
            if (VIEW->veil == VEIL_FIGHT) VIEW->veil = 0;       /* its memory went with the field's heap [CB2_InitBattle] */
            fight_vblank(idle);
            return;
        }
        fight_over();
    }
    if (VIEW->veil && VIEW->magic == VIEW_MAGIC) {
        *(volatile u8 *)HDR->help_disable = 1;
        veil_vblank();
        if (idle) chords();
    } else field_vblank(idle);
}
static void field_vblank(u32 idle) {
    if (VIEW->magic != VIEW_MAGIC) {
        for (u32 i = 0; i < sizeof(struct View); i++) ((volatile u8 *)VIEW)[i] = 0;
        VIEW->magic = VIEW_MAGIC;
    }
    *(volatile u8 *)HDR->help_disable = 1;                      /* R opens the Help System */
    tilt_vblank(idle);
    if (idle) chords();
}

#include "kanto3d-tables.h"
