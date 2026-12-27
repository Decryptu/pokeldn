/* Minecraft on the map of FireRed and LeafGreen: what is in front of the player is mined and placed in blocks, with
 * a hotbar, crafting and TNT, and what was built stays from one map to the next. Written to 0x08F90000 by
 * pokeldn/frlg/gift/minecraft_transfer.py, which fills in struct Header for the cartridge.
 * asm/resident/minecraft-hook.s calls mc_vblank() after the game's own V-blank handler, and that puts mc_cb1() in
 * front of the game's CB1_Overworld. docs/frlg_gift.md, Minecraft.
 *
 * An edit is one cell of the map: what is under (the map's own, cleared, a hole, or a floor of blocks) and the block
 * standing on it. The game's grid gets the collision and a metatile of the map; the block itself is drawn over what
 * the game drew, from tiles and a palette no metatile of the map uses. The grid holds the map's own cells whenever
 * the controls are locked, so nothing built ever gets into a save. */

typedef unsigned char u8;
typedef signed char s8;
typedef unsigned short u16;
typedef signed short s16;
typedef unsigned int u32;
typedef signed int s32;

#include "minecraft-art.h"              /* ART_*: tools/frlg/minecraft_art.py, written by the build */

#define EDITS           336
#define BLOCKS          9
#define DIRT            1
#define SAND            2
#define STONE           3
#define LOG             4
#define PLANKS          5
#define LEAVES          6
#define GLASS           7
#define BRICKS          8
#define TNT             9
#define MOST            99

/* struct World.kind: what is under << 4 | the block on it */
#define CLEARED         1
#define HOLE            2
#define FLOOR           2               /* + the block it is made of */

#define UNDEFINED       0x3FF
#define BLOCKED         0x0C00
#define PRIMARY         640

#define KEY_A       0x001
#define KEY_B       0x002
#define KEY_SELECT  0x004
#define KEY_START   0x008
#define KEY_R       0x100
#define KEY_L       0x200
#define REG_KEYINPUT (*(volatile u16 *)0x04000130)

#define SE_SELECT       5
#define SE_FAILURE      26
#define SE_CLICK        30
#define SE_RUSTLE       31
#define SE_ICE_BREAK    35
#define SE_MUD          71
#define SE_CUT          121
#define SE_ROCK         124
#define SE_FUSE         137
#define SE_EXPLOSION    171
#define SE_SLOT         245
#define SE_CRAFT        25

struct Coords { s16 x, y; };
struct ObjectEvent {                    /* include/global.fieldmap.h */
    u8 flags[4];
    u8 sprite, graphics, movement_type, trainer_type;
    u8 local_id, map_num, map_group, elevation;
    struct Coords initial, current, previous;
    u8 direction, range;
    u8 rest[10];
};
_Static_assert(sizeof(struct ObjectEvent) == 0x24, "the game's size");
struct Tileset { u8 compressed, secondary; const void *tiles, *palettes; const u16 *metatiles; const void *callback; const u32 *attributes; };
struct Layout { s32 width, height; const u16 *border, *map; const struct Tileset *primary, *secondary; };
struct WarpEvent { s16 x, y; u8 elevation, id, num, group; };
struct CoordEvent { u16 x, y; u8 elevation; u16 trigger, index; const u8 *script; };
struct SignEvent { u16 x, y; u8 elevation, kind; u32 what; };
struct Events { u8 objects, warps, coords, signs; const void *object; const struct WarpEvent *warp; const struct CoordEvent *coord; const struct SignEvent *sign; };
struct Connection { u8 direction; s32 offset; u8 group, num; };
struct Connections { s32 count; const struct Connection *list; };
struct MapHeader { const struct Layout *layout; const struct Events *events; const void *scripts; const struct Connections *connections; };
struct VMap { s32 width, height; u16 *map; };
struct Camera { u8 x_pixel, y_pixel, x_tile, y_tile; };

struct World {                          /* 0x0203F780, and in each page of the ROM */
    u32 magic;
    u16 map;
    u16 count;
    u32 age;                            /* one more each time a page is written */
    u8 slot;                            /* of the hotbar */
    u8 trespass;                        /* the player stands where only the edits let one go */
    u8 have[BLOCKS + 1];
    u8 x[EDITS], y[EDITS], kind[EDITS];
};
_Static_assert(sizeof(struct World) <= 0x434, "past newlib's unused state [docs/frlg_rom.md, Where a payload can live]");

struct Area { const struct World *world; const struct Layout *layout; s16 dx, dy; };
struct Fuse { u8 x, y, left; };
struct Chip { s16 x, y; s8 vx, vy; u8 left, tile; };

#define FUSES       8
#define CHIPS       8
#define AREAS       6
#define BG_TILES    64

struct Live {                           /* 0x0203FC80; the tests read it */
    u32 magic;
    u8 open;                            /* the hotbar is out */
    u8 paused;                          /* Mom put it away */
    u8 away;                            /* the overworld was left since */
    u8 natural;                         /* the grid holds the map's own cells */
    u8 redraw;                          /* bit 0: the blocks in view, bit 1: every cell in view */
    u8 changed;                         /* since the page was written */
    u8 palette;                         /* the background's, taken for the blocks */
    u8 general;                         /* the outdoor tileset, whose trees are known */
    u16 keys;
    s16 view_x, view_y;
    u8 aim_x, aim_y;                    /* of the map, what is being mined */
    u8 progress, needed, drop, warp_set;
    u8 clock, flash, shaking, blast;
    s16 blast_x, blast_y;
    u32 seed;
    u8 shown[BLOCKS];                   /* the counts in the sprites' tiles */
    u16 tile[BG_TILES];
    struct Fuse fuse[FUSES];
    struct Chip chip[CHIPS];
    struct Area area[AREAS];            /* this map, then those it borders on */
    u8 view[17][16];
};
_Static_assert(sizeof(struct Live) <= 0x370, "past the end of EWRAM");

#define MAGIC           0x434D4B50      /* "PKMC" */
#define W               ((struct World *)0x0203F780)
#define L               ((struct Live *)0x0203FC80)
#define PAGE_SOURCE     0x0203F000      /* 4 KiB of EWRAM with W in it: what a page is written from */
#define FIRST_PAGE      0xFA0           /* 0x08FA0000 to the end of the ROM */
#define PAGES           96
#define PAGE(n)         ((const struct World *)(0x08FA0780 + ((n) << 12)))

struct Header {
    u32 magic;
    void *vblank_entry;                 /* put there by the build; mc_mom is at 0x08F90200 */
    u16 (*var_get)(u16 var);
    u8 *gmain;
    const struct VMap *vmap;
    const struct MapHeader *map;
    const struct ObjectEvent *objects;
    const u8 *avatar;
    u8 *const *sb1, *const *sb2;
    const u8 *controls_locked;
    u16 *pal_unfaded, *pal_faded;       /* gPlttBuffer*, from background palette 0 */
    const u8 *palette_fade;
    u32 *vblank_vector;
    const struct Camera *camera;
    u16 *const *tilemap[3];             /* gBGTilemapBuffers1, 2 and 3: under people, over them, the bottom */
    u32 cb1_overworld, cb2_overworld;
    const struct MapHeader *(*map_header)(u16 group, u16 num);
    void (*sound)(u16 song);
    u8 *encounters_disabled;
    u32 no_wild;                        /* the option: no wild Pokemon */
};
#define H               ((const struct Header *)0x08F90000)
#define HOOK            ((const u32 *)0x08F90100)       /* asm/resident/minecraft-hook.s for good: size, entry, */
                                                        /* where its original goes, then the code */

#define BG_VRAM         ((volatile u32 *)0x06000000)
#define OBJ_VRAM        ((volatile u32 *)0x06010000)
#define OBJ_FIRST       934             /* the last tiles: the game takes its own from the first */
#define OBJ_FRAME       36
#define OBJ_AIM         40
#define OBJ_CRACK       44
#define OBJ_BLAST       60
#define OBJ_CHIP        72
#define OBJ_COUNT       81
#define OBJ_PALETTE     11              /* the special NPCs' reflection: none on a map with anything to mine */
#define OAM_FIRST       64              /* gOamLimit [src/sprite.c] */
#define OAM_USED        32

static const s8 DX[4] = {0, 0, -1, 1}, DY[4] = {1, -1, 0, 0};
static const u8 TIMES[BLOCKS + 1] = {8, 18, 18, 48, 36, 28, 8, 6, 48, 6};
static const u8 NOISES[BLOCKS + 1] = {SE_RUSTLE, SE_MUD, SE_MUD, SE_ROCK, SE_CUT, SE_CUT, SE_RUSTLE, SE_ICE_BREAK, SE_ROCK, SE_CLICK};
/* What the chosen block is made of, how many it takes and how many it gives. */
static const struct { u8 from, takes, gives; } RECIPES[BLOCKS + 1] = {
    {0, 0, 0}, {LEAVES, 2, 1}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {LOG, 1, 4}, {0, 0, 0}, {SAND, 1, 1}, {DIRT, 2, 1}, {SAND, 4, 1},
};

/* The V-blank's vector goes from the resident hook to its copy in the ROM: ReloadSave, after a link that failed, clears
 * EWRAM and leaves the vector [src/reload_save.c]. */
static u32 hook_in_rom(void) { return (u32)(HOOK + 3) + HOOK[1] + 1; }

static u16 current_map(void) { return *(const u16 *)(*H->sb1 + 4); }     /* location.mapGroup, mapNum */
static u32 in_link_room(void) { return !(current_map() & 0xFF); }        /* map group 0: the colosseum, the Union Room */
static const struct ObjectEvent *player(void) { return &H->objects[H->avatar[5]]; }
static u32 below(u32 n) { L->seed = L->seed * 1103515245 + 12345; return ((L->seed >> 16) * n) >> 16; }

static void clear(void *at, u32 bytes) {
    for (u32 *p = at; bytes; bytes -= 4) *p++ = 0;
}

/* ---- the map ----------------------------------------------------------------------------- */

static const struct Tileset *tileset_of(u32 meta) {
    return meta < PRIMARY ? H->map->layout->primary : H->map->layout->secondary;
}
static const u16 *picture_of(u32 meta) { return tileset_of(meta)->metatiles + (meta < PRIMARY ? meta : meta - PRIMARY) * 8; }
static u32 attributes_of(u32 meta) {
    return meta == UNDEFINED ? 0 : tileset_of(meta)->attributes[meta < PRIMARY ? meta : meta - PRIMARY];
}
static u32 behaviour_of(u32 meta) { return attributes_of(meta) & 0x1FF; }

/* The map a cell of the grid is of, and its place there; 0 outside all of them. */
static const struct Area *area_at(s32 x, s32 y, s32 *mx, s32 *my) {
    const struct Area *a = L->area;
    for (u32 i = 0; i < AREAS && a->layout; i++, a++) {
        *mx = x - 7 - a->dx, *my = y - 7 - a->dy;
        if ((u32)*mx < (u32)a->layout->width && (u32)*my < (u32)a->layout->height) return a;
    }
    return 0;
}

/* The map's own cell, as its layout has it. */
static u32 own_at(s32 x, s32 y) {
    s32 mx, my;
    const struct Area *a = area_at(x, y, &mx, &my);
    return a ? a->layout->map[mx + my * a->layout->width] : UNDEFINED | BLOCKED;
}

static u32 kind_at(s32 x, s32 y) {
    s32 mx, my;
    const struct Area *a = area_at(x, y, &mx, &my);
    if (!a || !a->world) return 0;
    const struct World *w = a->world;
    for (u32 i = 0; i < w->count; i++) if (w->x[i] == mx && w->y[i] == my) return w->kind[i];
    return 0;
}

static u16 *grid_at(s32 x, s32 y) {
    const struct VMap *v = H->vmap;
    return (u32)x < (u32)v->width && (u32)y < (u32)v->height ? &v->map[x + y * v->width] : 0;
}

/* The outdoor tileset's trees: two cells by two, the second row with the tip of the next tree over it. */
enum { NO_TREE, TREE_BODY, TREE_FOOT = 3 };             /* + 1 for the right half */
static u32 tree_part(u32 meta) {
    if (!L->general) return NO_TREE;
    if (meta - 0x1C < 4) return TREE_BODY + (meta & 1);
    if (meta - 0x14 < 4 || meta - 0x24 < 4) return TREE_FOOT + (meta & 1);
    return NO_TREE;
}

/* The outdoor tileset's fences, of wood and of metal, all standing on grass. */
static u32 is_fence(u32 meta) {
    return meta - 0xCE < 2 || meta - 0xD6 < 2 || meta - 0xDE < 2 || meta - 0xE6 < 0x14 || meta - 0xFC < 2;
}

static u32 is_felled(s32 x, s32 y) {
    u32 part = tree_part(own_at(x, y) & 0x3FF);
    return (part == TREE_BODY || part == TREE_BODY + 1) && kind_at(x, y) >> 4;
}

/* `meta` without the tip of the tree south of it. */
static u32 without_tip(u32 meta) {
    if (meta - 0x14 < 4) return meta + 0x10;
    if (meta == 0x0E || meta == 0x0F) return meta + 2;
    if (meta == 0x0B || meta == 0x0C) return 0x0D;
    if (meta == 0xD6 || meta == 0xD7) return meta + 6;
    return meta;
}

static u32 is_soil(u32 behaviour) {     /* walked on, and nothing else: MB_NORMAL, caves, sand */
    return !behaviour || behaviour == 0x08 || behaviour == 0x0A || behaviour == 0x0B || behaviour == 0x0C
        || behaviour == 0x21 || behaviour == 0x2B;
}
static u32 is_plant(u32 behaviour) { return behaviour == 0x02 || behaviour == 0x03 || behaviour == 0xD1; }
static u32 is_water(u32 behaviour) {
    return (behaviour - 0x10 < 3) || behaviour == 0x15 || behaviour == 0x1A || behaviour == 0x1B || behaviour - 0x50 < 4;
}

/* How many of its four corners `cell` has drawn with a tile of `ground`. */
static u32 likeness(const u16 *cell, const u16 *ground) {
    u32 same = 0;
    for (u32 i = 0; i < 4; i++) for (u32 k = 0; k < 8; k++)
        if (ground[i] & 0x3FF && !((cell[k] ^ ground[i]) & 0xFFF)) { same++; break; }
    return same;
}

/* Outdoors, what is drawn over the grass: trees, and all that has one of its tiles in the layer under. */
static u32 is_on_grass(u32 meta) {
    if (!L->general) return 0;
    if (tree_part(meta) || is_fence(meta)) return 1;
    const u16 *picture = picture_of(meta);
    for (u32 i = 0; i < 4; i++) if (picture[i] == 0x13 || (picture[i] & 0xF3CC) == 0x24C) return 1;
    return 0;
}

/* A map's cell as ground to clear a cell to, its tufts of grass all one; 0 when it is not. */
static u32 soil_at(const struct Layout *l, s32 mx, s32 my) {
    if ((u32)mx >= (u32)l->width || (u32)my >= (u32)l->height) return 0;
    u32 own = l->map[mx + my * l->width], meta = own & 0x3FF;
    if (own & BLOCKED || !is_soil(behaviour_of(meta))) return 0;
    if (L->general) {
        if (meta == 4 || without_tip(meta) != meta) return 0;             /* flowers, tree tips */
        if (meta == 1 || meta == 8 || meta == 9 || meta == 0x11) own = (own & 0xF000) | 0x10;
    }
    return own;
}

/* The commonest ground around, the nearest and the likest counting most: what a cleared cell becomes. Outdoors, one
 * that goes on both ways is looked for first: the edge of a path goes on one way only. */
__attribute__((noinline)) static u32 ground_at(s32 x, s32 y) {
    static const u8 REACH[5] = {3, 12, 3, 12, 60};
    s32 cx, cy;
    const struct Area *a = area_at(x, y, &cx, &cy);
    const struct Layout *l = a->layout;
    u32 cleared = own_at(x, y) & 0x3FF, on_grass = is_on_grass(cleared);
    const u16 *cell = picture_of(cleared);
    u16 seen[16];
    u8 like[16];
    u32 times[16], kinds = 0, best = 0;
    for (u32 pass = L->general && !on_grass ? 0 : 2; pass < 5 && !kinds; pass++) {
        s32 reach = REACH[pass];
        for (s32 dy = -reach; dy <= reach; dy++) for (s32 dx = -reach; dx <= reach; dx++) {
            s32 mx = cx + dx, my = cy + dy, ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy;
            u32 own = soil_at(l, mx, my), meta;
            if (!own) continue;
            if (pass < 2 && ((soil_at(l, mx - 1, my) != own && soil_at(l, mx + 1, my) != own)
                          || (soil_at(l, mx, my - 1) != own && soil_at(l, mx, my + 1) != own))) continue;
            if (on_grass) own = (own & 0xF000) | 0x10;
            meta = own & 0x3FF;
            u32 i = 0;
            while (i < kinds && seen[i] != own) i++;
            if (i == kinds) {
                if (kinds == 16) continue;
                seen[kinds] = own, like[kinds] = 0, times[kinds++] = 0;
            }
            u32 same = likeness(cell, picture_of(meta));
            if (same > like[i]) like[i] = same;
            times[i] += reach + 1 - (ax > ay ? ax : ay);
        }
    }
    for (u32 i = 0; i < kinds; i++) times[i] *= 1 + 4 * like[i];
    for (u32 i = 1; i < kinds; i++) if (times[i] > times[best]) best = i;
    u32 ground = kinds ? seen[best] : *grid_at(player()->current.x, player()->current.y) & ~BLOCKED;
    return L->general && (ground & 0x3FF) == 0x10 ? ground | (~x & 1) : ground;
}

/* What the grid holds for a cell of kind `kind`. */
static u32 entry_of(s32 x, s32 y, u32 kind) {
    u32 own = own_at(x, y), meta = own & 0x3FF;
    if (!(kind >> 4)) {
        if (L->general && without_tip(meta) != meta && is_felled(x, y + 1)) own = (own & 0xFC00) | without_tip(meta);
    } else {
        own = ground_at(x, y);
        if (L->general && kind >> 4 == CLEARED && meta - 0x14 < 4 && !is_felled(x, y + 1)) own = (own & 0xF000) | 0x0E | (meta & 1);
    }
    return kind & 15 ? own | BLOCKED : own;
}

static void put_cell(s32 x, s32 y) {
    u16 *cell = grid_at(x, y);
    if (cell) *cell = L->natural ? own_at(x, y) : entry_of(x, y, kind_at(x, y));
}

/* Every edited cell of the grid, as built or as the map has it. */
static void put_all(void) {
    s32 mx, my;
    for (u32 i = 0; i < AREAS && L->area[i].layout; i++) {
        const struct Area *a = &L->area[i];
        if (!a->world) continue;
        for (u32 n = 0; n < a->world->count; n++) {
            s32 x = a->world->x[n] + 7 + a->dx, y = a->world->y[n] + 7 + a->dy;
            if (!grid_at(x, y) || area_at(x, y, &mx, &my) != a) continue;
            put_cell(x, y);
            if (L->general && area_at(x, y - 1, &mx, &my) && tree_part(own_at(x, y) & 0x3FF)) put_cell(x, y - 1);
        }
    }
}

/* -> 0 when there is no room for one more */
static u32 set_kind(s32 x, s32 y, u32 kind) {
    u32 i = 0, mx = x - 7, my = y - 7;
    while (i < W->count && !(W->x[i] == mx && W->y[i] == my)) i++;
    if (!kind) {
        if (i == W->count) return 1;
        u32 last = --W->count;
        W->x[i] = W->x[last], W->y[i] = W->y[last], W->kind[i] = W->kind[last];
    } else {
        if (i == EDITS) return 0;
        W->x[i] = mx, W->y[i] = my, W->kind[i] = kind;
        if (i == W->count) W->count++;
    }
    put_cell(x, y);
    if (tree_part(own_at(x, y) & 0x3FF)) put_cell(x, y - 1);
    L->redraw = 2, L->changed = 1;
    return 1;
}

/* ---- pages of the ROM ---------------------------------------------------------------------- */

static const struct World *page_of(u32 map) {
    for (u32 n = 0; n < PAGES; n++) if (PAGE(n)->magic == MAGIC && PAGE(n)->map == map) return PAGE(n);
    return 0;
}

static void write_block(u32 block, u32 from) {          /* 4 KiB into the ROM [docs/frlg_rom.md, swi 0x48] */
    register u32 r0 __asm__("r0") = 0xFA000 + block, r1 __asm__("r1") = from;
    __asm__ volatile("swi 0x48" : "+r"(r0), "+r"(r1) : : "r2", "r3", "memory", "cc");
}

static void keep_map(void) {
    if (!L->changed || W->map == 0xFFFF) return;
    u32 at = 0, oldest = 0xFFFFFFFF;
    for (u32 n = 0; n < PAGES; n++) {
        const struct World *page = PAGE(n);
        u32 age = page->magic != MAGIC ? 1 : page->map == W->map ? 0 : page->age + 2;
        if (age < oldest) oldest = age, at = n;
    }
    W->age++;
    write_block(FIRST_PAGE + at, PAGE_SOURCE);
    L->changed = 0;
}

/* ---- the screen ------------------------------------------------------------------------------ */

static void mark(u32 *set, u32 n) { set[n >> 5] |= 1u << (n & 31); }
static u32 marked(const u32 *set, u32 n) { return set[n >> 5] >> (n & 31) & 1; }

static void mark_tiles(u32 *tiles, u32 *palettes, u32 meta) {
    const u16 *entry = picture_of(meta);
    for (u32 i = 0; i < 8; i++) mark(tiles, entry[i] & 0x3FF), *palettes |= 1 << (entry[i] >> 12);
}

/* Tiles 64 blocks' parts can have, and a palette: none that a metatile of this map uses, nor what the game's tileset
 * animations and doors write [src/tileset_anims.c, src/field_door.c]. First those no metatile of the tilesets uses. */
static void take_tiles(void) {
    static const u16 KEPT[][2] = {{0, 1}, {416, 66}, {508, 4}, {739, 13}, {880, 7}, {896, 8}, {976, 8}, {1016, 8}};
    u32 metas[32], here[32], any[32], palettes = 0, unused = 0;
    clear(metas, sizeof metas), clear(here, sizeof here), clear(any, sizeof any);
    const struct VMap *v = H->vmap;
    for (s32 i = 0; i < v->width * v->height; i++) mark(metas, v->map[i] & 0x3FF);
    for (u32 i = 0; i < 4; i++) mark(metas, H->map->layout->border[i] & 0x3FF);
    if (L->general) for (u32 m = 0x0B; m < 0x28; m++) mark(metas, m);
    for (u32 m = 0; m < UNDEFINED; m++) if (marked(metas, m)) mark_tiles(here, &palettes, m);
    for (u32 m = 0; m < UNDEFINED; m++) mark_tiles(any, &unused, m);
    for (u32 k = 0; k < sizeof KEPT / 4; k++) for (u32 i = 0; i < KEPT[k][1]; i++) mark(here, KEPT[k][0] + i), mark(any, KEPT[k][0] + i);
    u32 got = 0;
    for (u32 t = 1023; t && got < BG_TILES; t--) if (!marked(any, t) && !marked(here, t)) L->tile[got++] = t;
    for (u32 t = 1023; t && got < BG_TILES; t--) if (marked(any, t) && !marked(here, t)) L->tile[got++] = t;
    L->palette = 12;
    while (L->palette && palettes >> L->palette & 1) L->palette--;
}

static void copy_tile(volatile u32 *to, const u32 *from) { for (u32 i = 0; i < 8; i++) to[i] = from[i]; }
static u32 same_tile(volatile u32 *to, const u32 *from) {
    for (u32 i = 0; i < 8; i++) if (to[i] != from[i]) return 0;
    return 1;
}

/* The pictures in VRAM, put back when the game loaded something over them. */
static void keep_tiles(void) {
    static const u8 PROBES[4] = {0, 21, 42, BG_TILES - 1};
    u32 good = 1;
    for (u32 i = 0; i < 4; i++) good &= same_tile(BG_VRAM + L->tile[PROBES[i]] * 8, ART_BLOCKS + PROBES[i] * 8);
    if (!good) for (u32 i = 0; i < BG_TILES; i++) copy_tile(BG_VRAM + L->tile[i] * 8, ART_BLOCKS + i * 8);
    if (!L->open) return;
    volatile u32 *to = OBJ_VRAM + OBJ_FIRST * 8;
    if (same_tile(to, ART_SPRITES) && same_tile(to + (OBJ_COUNT - 1) * 8, ART_SPRITES + (OBJ_COUNT - 1) * 8)) return;
    for (u32 i = 0; i < OBJ_COUNT; i++) copy_tile(to + i * 8, ART_SPRITES + i * 8);
    for (u32 i = 0; i < BLOCKS; i++) L->shown[i] = 0xFF;
}

/* The buffers' palettes. A finished fade-out stays black: the faded copy is only written at blend 0. */
static void keep_palette(u32 slot) {
    const u16 *from = (const u16 *)ART_PALETTE;
    u16 *to = H->pal_unfaded + 16 * slot, *shown = H->pal_faded + 16 * slot;
    u32 same = 1, blend = *(const u16 *)(H->palette_fade + 4) >> 6 & 31;
    for (u32 c = 1; c < 16; c++) same &= to[c] == from[c];
    if (same) return;
    for (u32 c = 1; c < 16; c++) {
        to[c] = from[c];
        if (!blend) shown[c] = from[c];
    }
}

static void put_tile(u32 layer, u32 at, u32 entry) {    /* the game's buffer, and the screen it has already been copied to */
    static const u16 SCREENS[3] = {0xE000, 0xE800, 0xF000};
    (*H->tilemap[layer])[at] = entry;
    ((volatile u16 *)(0x06000000 + SCREENS[layer]))[at] = entry;
}

static u32 is_lit(s32 x, s32 y) {
    if (!L->flash) return 0;
    for (u32 i = 0; i < FUSES; i++) if (L->fuse[i].left && L->fuse[i].x == x - 7 && L->fuse[i].y == y - 7) return 1;
    return 0;
}

/* A block is as high as half a cell: its top covers half of the cell behind it, people there too, and its front is
 * the lower half of its own. */
static void draw_cell(s32 x, s32 y, u32 kind, u32 south) {
    const struct Camera *c = H->camera;
    const u8 *sb1 = *H->sb1;
    s32 vx = x - ((const s16 *)sb1)[0], vy = y - ((const s16 *)sb1)[1];
    u32 column = (c->x_tile + 2 * vx) & 31, row = (c->y_tile + 2 * vy) & 31;
    const u16 *cell = grid_at(x, y);
    u32 entry = L->natural && kind ? entry_of(x, y, kind) : cell ? *cell : UNDEFINED;
    u32 meta = entry & 0x3FF, under = kind >> 4, block = kind & 15, colours = (u32)L->palette << 12;
    if (meta == UNDEFINED && !kind) return;             /* the border: nobody edits it */
    const u16 *picture = picture_of(meta);
    u32 layer = attributes_of(meta) >> 29 & 3;          /* 0: middle and top, 1: bottom and middle, 2: bottom and top */
    south &= 15;
    for (u32 i = 0; i < 4; i++) {
        u32 at = ((row + (i >> 1)) & 31) * 32 + ((column + (i & 1)) & 31);
        u32 low = picture[i], middle = 0, high = 0;
        if (layer == 0) high = picture[4 + i];
        else if (layer == 1) middle = picture[4 + i];
        else high = picture[4 + i];
        if (under >= HOLE) {
            low = colours | L->tile[under == HOLE ? 54 + i : (under - FLOOR - 1) * 6 + i];
            middle = high = 0;
        }
        if (block) {
            high = 0;
            if (i < 2) middle = colours | L->tile[(block == TNT && is_lit(x, y) ? 58 : (block - 1) * 6) + 2 + i];
            else if (!south) middle = colours | L->tile[(block == TNT && is_lit(x, y) ? 62 : (block - 1) * 6 + 4) + i - 2];
            else middle = colours | L->tile[(south == TNT && is_lit(x, y + 1) ? 58 : (south - 1) * 6) + i - 2];
        } else if (south && i >= 2) high = colours | L->tile[(south == TNT && is_lit(x, y + 1) ? 58 : (south - 1) * 6) + i - 2];
        put_tile(2, at, low);
        put_tile(0, at, middle);
        put_tile(1, at, high);
    }
}

static void draw_view(void) {
    const s16 *pos = (const s16 *)*H->sb1;
    clear(L->view, sizeof L->view);
    if (!L->paused) for (u32 i = 0; i < AREAS && L->area[i].layout; i++) {
        const struct Area *a = &L->area[i];
        if (!a->world) continue;
        s32 dx = 7 + a->dx - pos[0], dy = 7 + a->dy - pos[1];
        for (u32 n = 0; n < a->world->count; n++) {
            u32 vx = a->world->x[n] + dx, vy = a->world->y[n] + dy;
            if (vx < 16 && vy < 17) L->view[vy][vx] = a->world->kind[n];
        }
    }
    for (u32 vy = 0; vy < 16; vy++) for (u32 vx = 0; vx < 16; vx++)
        if (L->redraw & 2 || L->view[vy][vx] || L->view[vy + 1][vx] & 15)
            draw_cell(pos[0] + vx, pos[1] + vy, L->view[vy][vx], L->view[vy + 1][vx]);
    L->view_x = pos[0], L->view_y = pos[1];
    L->redraw = 0;
}

/* ---- the hotbar and what flies about ----------------------------------------------------------- */

static void draw_count(u32 slot) {
    static const u16 DIGITS[10] = {0x7B6F, 0x7492, 0x73E7, 0x79E7, 0x49ED, 0x79CF, 0x7BCF, 0x4927, 0x7BEF, 0x79EF};
    u32 rows[8], count = W->have[slot + 1];
    clear(rows, sizeof rows);
    u32 colour = count ? 14 : 13;
    for (u32 pass = 0; pass < 2; pass++)                /* the shade first */
        for (u32 place = 0, left = count; !place || left; place++, left /= 10) {
            u32 glyph = DIGITS[left % 10];
            for (u32 i = 0; i < 15; i++) {
                if (!(glyph >> i & 1)) continue;
                u32 x = 4 - place * 4 + i % 3 + !pass, y = 1 + i / 3 + !pass;
                rows[y] = (rows[y] & ~(15u << (x * 4))) | (pass ? colour : 1) << (x * 4);
            }
        }
    copy_tile(OBJ_VRAM + (OBJ_FIRST + OBJ_COUNT + slot) * 8, rows);
    L->shown[slot] = count;
}

struct Oam { u16 y, x, tile, affine; };
static struct Oam *sprite(struct Oam *o, s32 x, s32 y, u32 tile, u32 wide, u32 priority) {
    if (x <= -16 || x >= 240 || y <= -16 || y >= 160) return o;
    o->y = y & 0xFF;
    o->x = (x & 0x1FF) | wide << 14;
    o->tile = (OBJ_FIRST + tile) | priority << 10 | OBJ_PALETTE << 12;
    return o + 1;
}

/* Where a cell of the grid is on the screen. */
static void place_of(s32 x, s32 y, s32 *sx, s32 *sy) {
    const struct Camera *c = H->camera;
    const s16 *pos = (const s16 *)*H->sb1;
    *sx = (s8)(((c->x_tile + 2 * (x - pos[0])) * 8 - c->x_pixel - 120) & 0xFF) + 120;
    *sy = (s8)(((c->y_tile + 2 * (y - pos[1])) * 8 - c->y_pixel - 40 - 80) & 0xFF) + 80;
}

static void aim(s32 *x, s32 *y) {
    const struct ObjectEvent *me = player();
    u32 way = ((me->direction & 15) - 1) & 3;
    *x = me->current.x + DX[way], *y = me->current.y + DY[way];
}

static void draw_sprites(void) {
    struct Oam *first = (struct Oam *)(H->gmain + 0x38) + OAM_FIRST, *o = first;
    if (L->open && !*H->controls_locked) {
        s32 x, y, sx, sy;
        o = sprite(o, 48 + 16 * W->slot, 140, OBJ_FRAME, 1, 0);
        for (u32 i = 0; i < BLOCKS; i++) {
            if (L->shown[i] != W->have[i + 1]) draw_count(i);
            o = sprite(o, 55 + 16 * i, 148, OBJ_COUNT + i, 0, 0);
        }
        for (u32 i = 0; i < BLOCKS; i++) o = sprite(o, 48 + 16 * i, 140, i * 4, 1, 0);
        for (u32 i = 0; i < CHIPS; i++)
            if (L->chip[i].left) o = sprite(o, L->chip[i].x >> 4, L->chip[i].y >> 4, OBJ_CHIP + L->chip[i].tile, 0, 1);
        if (L->blast) o = sprite(o, L->blast_x, L->blast_y, OBJ_BLAST + (L->blast > 16 ? 0 : L->blast > 8 ? 4 : 8), 1, 1);
        if (H->avatar[3] != 1) {
            aim(&x, &y);
            place_of(x, y, &sx, &sy);
            if (kind_at(x, y) & 15) sy -= 4;
            o = sprite(o, sx, sy, OBJ_AIM, 1, 1);
            if (L->progress) o = sprite(o, sx, sy, OBJ_CRACK + 4 * (L->progress * 4 / (L->needed + 1)), 1, 1);
        }
    }
    for (; o < first + OAM_USED; o++) o->y = 0x0200, o->x = 0, o->tile = 0;     /* not shown */
}

static void throw_chips(s32 x, s32 y, u32 block, u32 how_many) {
    s32 sx, sy;
    place_of(x, y, &sx, &sy);
    for (u32 i = 0; i < how_many; i++) {
        struct Chip *c = &L->chip[(L->clock + i) % CHIPS];
        c->x = (sx + 2 + below(8)) << 4, c->y = (sy + below(8)) << 4;
        c->vx = (s32)below(33) - 16, c->vy = -10 - (s32)below(16);
        c->left = 14 + below(10), c->tile = block - 1;
    }
}

/* ---- mining and placing -------------------------------------------------------------------------- */

static u32 in_map(s32 x, s32 y) {
    return (u32)(x - 7) < (u32)H->map->layout->width && (u32)(y - 7) < (u32)H->map->layout->height;
}

static u32 is_warp(s32 x, s32 y) {
    const struct Events *e = H->map->events;
    for (u32 i = 0; i < e->warps; i++) if (e->warp[i].x == x - 7 && e->warp[i].y == y - 7) return 1;
    return 0;
}

/* A door, a sign, a hidden item or a trigger: the story needs it as it is. */
static u32 is_kept(s32 x, s32 y) {
    const struct Events *e = H->map->events;
    if (!in_map(x, y) || is_warp(x, y)) return 1;
    for (u32 i = 0; i < e->signs; i++) if (e->sign[i].x == x - 7 && e->sign[i].y == y - 7) return 1;
    for (u32 i = 0; i < e->coords; i++) if (e->coord[i].x == x - 7 && e->coord[i].y == y - 7) return 1;
    return 0;
}

static u32 is_taken(s32 x, s32 y) {
    const struct ObjectEvent *o = H->objects;
    for (u32 i = 0; i < 16; i++, o++)
        if (o->flags[0] & 1 && ((o->current.x == x && o->current.y == y) || (o->previous.x == x && o->previous.y == y))) return 1;
    return 0;
}

/* What a metatile is made of, by its colours as the screen has them: those of what stands on the ground, not of the
 * ground, which is the layer under it or, outdoors, the green of the grass. */
__attribute__((noinline)) static u32 material_of(u32 meta, u32 solid) {
    const u16 *picture = picture_of(meta);
    if (L->general && solid) {
        if (is_fence(meta)) return PLANKS;
        for (u32 i = 0; i < 8; i++) {                                   /* a town's own piece of one, by the tiles it shares */
            u32 tile = picture[i] & 0xF3FF;
            if (tile == 0x1154 || tile - 0x3134 < 2 || ((tile >> 12) - 1 < 2 && (tile & 0x3CE) == 0x00E)) return PLANKS;
        }
        if (meta - 0x58 < 0x68 && meta - 0xB4 > 2) return STONE;                                /* cliffs */
        if (meta == 5) return LEAVES;
    }
    u32 grass = 1u << 16;
    if (L->general && solid) {
        u32 entry = picture_of(0x10)[0];
        grass = H->pal_unfaded[(entry >> 12) * 16 + (((const u8 *)BG_VRAM)[(entry & 0x3FF) * 32] & 15)];
    }
    s32 r = 0, g = 0, b = 0, n = 0;
    for (s32 i = 7; i >= 0; i--) {
        if (i == 3 && solid && n >= 32) break;
        const u8 *tile = (const u8 *)BG_VRAM + (picture[i] & 0x3FF) * 32;
        const u16 *colours = H->pal_unfaded + (picture[i] >> 12) * 16;
        for (u32 p = 0; p < 32; p++) {
            u32 c = tile[p] & 15;
            if (!c || colours[c] == grass) continue;
            r += colours[c] & 31, g += colours[c] >> 5 & 31, b += colours[c] >> 10 & 31, n++;
        }
    }
    if (!n) return solid && grass >> 16 == 0 ? DIRT : STONE;
    if (!solid) return g > r + n && g > b ? DIRT : r > b + 8 * n && r + g > 42 * n ? SAND : r > b + 4 * n ? DIRT : STONE;
    if (g > r + 2 * n && g > b + n) return LEAVES;
    if (b > r + 3 * n) return GLASS;
    if (r > g + 6 * n) return BRICKS;
    if (r > b + 7 * n && r - g < 7 * n) return PLANKS;
    return STONE;
}

static void give(u32 block, u32 many) {
    u32 have = W->have[block] + many;
    W->have[block] = have > MOST ? MOST : have;
    L->changed = 1;
}

/* How a cell can be mined: L->needed and L->drop. */
enum { NOTHING, TAKE_BLOCK, TAKE_FLOOR, CLEAR, FELL, DIG };
static u32 way_to_mine(s32 x, s32 y) {
    u32 kind = kind_at(x, y), under = kind >> 4;
    const u16 *cell = grid_at(x, y);
    if (is_kept(x, y) || is_taken(x, y) || !cell || *cell != entry_of(x, y, kind)) return NOTHING;      /* or a script changed it */
    if (kind & 15) return L->drop = kind & 15, L->needed = TIMES[L->drop], TAKE_BLOCK;
    if (under > FLOOR) return L->drop = under - FLOOR, L->needed = TIMES[L->drop], TAKE_FLOOR;
    if (under == HOLE) return NOTHING;
    u32 entry = *cell, meta = entry & 0x3FF, behaviour = behaviour_of(meta);
    if (entry & BLOCKED) {
        if (meta == UNDEFINED || behaviour >= 0x60 || is_water(behaviour)) return NOTHING;
        if (tree_part(meta)) return L->drop = LOG, L->needed = 48, FELL;
        L->drop = material_of(meta, 1);
        return L->needed = TIMES[L->drop] + 8, CLEAR;
    }
    if (is_plant(behaviour) || (L->general && meta == 4)) return L->drop = 0, L->needed = TIMES[0], CLEAR;
    if (!is_soil(behaviour)) return NOTHING;
    L->drop = material_of(meta, 0);
    return L->needed = TIMES[L->drop], DIG;
}

/* The tree with a part at (x, y), whole. */
static u32 fell(s32 x, s32 y) {
    u32 part = tree_part(own_at(x, y) & 0x3FF) - 1;
    x -= part & 1, y -= part >> 1;
    for (u32 i = 0; i < 4; i++) {
        s32 cx = x + (i & 1), cy = y + (i >> 1);
        if (is_kept(cx, cy) || tree_part(own_at(cx, cy) & 0x3FF) != i + 1 || kind_at(cx, cy)) continue;
        if (!set_kind(cx, cy, CLEARED << 4)) return 0;
    }
    return 1;
}

static void mine(s32 x, s32 y) {
    if (L->aim_x != x - 7 || L->aim_y != y - 7) L->progress = 0;
    L->aim_x = x - 7, L->aim_y = y - 7;
    if (!L->progress && !way_to_mine(x, y)) return;
    if (++L->progress % 8 == 4) {
        H->sound(NOISES[L->drop]);
        if (L->drop) throw_chips(x, y, L->drop, 1);
    }
    if (L->progress <= L->needed) return;
    L->progress = 0;
    u32 kind = kind_at(x, y), done = 1;
    u32 how = way_to_mine(x, y);
    if (how == TAKE_BLOCK) done = set_kind(x, y, kind & 0xF0);
    else if (how == TAKE_FLOOR) done = set_kind(x, y, is_water(behaviour_of(own_at(x, y) & 0x3FF)) ? 0 : HOLE << 4);
    else if (how == CLEAR) done = set_kind(x, y, CLEARED << 4);
    else if (how == DIG) done = set_kind(x, y, HOLE << 4);
    else if (how == FELL) done = fell(x, y);
    if (!done) { H->sound(SE_FAILURE); return; }
    H->sound(NOISES[L->drop]);
    if (!L->drop) return;
    throw_chips(x, y, L->drop, 5);
    give(L->drop, how == FELL ? 2 : 1);
    if (how == FELL) give(LEAVES, 2);
}

static void light(s32 x, s32 y, u32 frames) {
    for (u32 i = 0; i < FUSES; i++) if (L->fuse[i].left && L->fuse[i].x == x - 7 && L->fuse[i].y == y - 7) return;
    for (u32 i = 0; i < FUSES; i++) {
        if (L->fuse[i].left) continue;
        L->fuse[i].x = x - 7, L->fuse[i].y = y - 7, L->fuse[i].left = frames;
        return;
    }
}

static void place(s32 x, s32 y) {
    u32 kind = kind_at(x, y), block = W->slot + 1;
    if ((kind & 15) == TNT) {
        light(x, y, 90);
        H->sound(SE_FUSE);
        return;
    }
    const u16 *cell = grid_at(x, y);
    if (kind & 15 || !W->have[block] || is_kept(x, y) || is_warp(x, y - 1) || is_taken(x, y) || !cell || *cell != entry_of(x, y, kind)) return;
    u32 behaviour = behaviour_of(*cell & 0x3FF);
    if (!(kind >> 4) && is_water(behaviour)) kind = (FLOOR + block) << 4;
    else if (kind >> 4 == HOLE) kind = (FLOOR + block) << 4;
    else if (!(*cell & BLOCKED) && (kind >> 4 || is_soil(behaviour) || is_plant(behaviour))) kind |= block;
    else return;
    if (!set_kind(x, y, kind)) { H->sound(SE_FAILURE); return; }
    W->have[block]--;
    H->sound(SE_CLICK);
}

static void craft(void) {
    u32 block = W->slot + 1, from = RECIPES[block].from;
    if (!from || W->have[from] < RECIPES[block].takes || W->have[block] == MOST) { H->sound(SE_FAILURE); return; }
    W->have[from] -= RECIPES[block].takes;
    give(block, RECIPES[block].gives);
    H->sound(SE_CRAFT);
}

static void explode(s32 x, s32 y) {
    s32 sx, sy;
    place_of(x, y, &sx, &sy);
    L->blast = 24, L->blast_x = sx, L->blast_y = sy;
    throw_chips(x, y, TNT, 4);
    H->sound(SE_EXPLOSION);
    set_kind(x, y, kind_at(x, y) & 0xF0);
    for (s32 dy = -2; dy <= 2; dy++) for (s32 dx = -2; dx <= 2; dx++) {
        s32 cx = x + dx, cy = y + dy;
        if (dx * dx + dy * dy > 5 || is_kept(cx, cy) || is_taken(cx, cy)) continue;
        u32 kind = kind_at(cx, cy);
        if ((kind & 15) == TNT) light(cx, cy, 6 + below(14));
        else if (kind & 15) set_kind(cx, cy, kind & 0xF0);
        else {
            u32 how = way_to_mine(cx, cy);
            if (how == FELL) fell(cx, cy);
            else if (how == CLEAR) set_kind(cx, cy, CLEARED << 4);
            else if (how == DIG && !dx && !dy) set_kind(cx, cy, HOLE << 4);
        }
    }
    L->progress = 0;
}

static void burn(void) {
    u32 any = 0;
    for (u32 i = 0; i < FUSES; i++) {
        struct Fuse *f = &L->fuse[i];
        if (!f->left) continue;
        any = 1;
        s32 x = f->x + 7, y = f->y + 7;
        if ((kind_at(x, y) & 15) != TNT) f->left = 0;
        else if (!--f->left) explode(x, y);
    }
    u32 flash = any && L->clock & 8;
    if (!flash != !L->flash) L->flash = flash, L->redraw |= 1;
}

static void fly(void) {
    if (L->blast) L->blast--;
    for (u32 i = 0; i < CHIPS; i++) {
        struct Chip *c = &L->chip[i];
        if (!c->left) continue;
        c->left--;
        c->x += c->vx, c->y += c->vy, c->vy += 2;
    }
}

/* ---- each frame ------------------------------------------------------------------------------------ */

static void enter_map(void) {
    u32 map = current_map(), n = 1;
    const struct Layout *own = H->map->layout;
    keep_map();
    if (W->map != map || L->away) for (u32 i = 0; i < FUSES; i++) L->fuse[i].left = 0;
    if (W->map != map) {
        if (L->away) W->trespass = 0;                   /* through a door: there is a way back */
        const struct World *page = page_of(map);
        W->count = page ? page->count : 0;
        for (u32 i = 0; i < W->count; i++) W->x[i] = page->x[i], W->y[i] = page->y[i], W->kind[i] = page->kind[i];
        W->map = map;
    }
    clear(L->area, sizeof L->area);
    L->area[0].world = W, L->area[0].layout = own;
    const struct Connections *c = H->map->connections;
    for (s32 i = 0; c && i < c->count && n < AREAS; i++) {
        const struct Connection *to = &c->list[i];
        if (to->direction - 1u > 3) continue;           /* 5 and 6: diving */
        struct Area *a = &L->area[n++];
        a->layout = H->map_header(to->group, to->num)->layout;
        a->world = page_of(to->group | to->num << 8);
        a->dx = to->direction == 3 ? -a->layout->width : to->direction == 4 ? own->width : to->offset;
        a->dy = to->direction == 1 ? own->height : to->direction == 2 ? -a->layout->height : to->offset;
    }
    const u16 *metatiles = own->primary->metatiles;
    L->general = metatiles[0x24 * 8] == 0x049 && metatiles[0x26 * 8] == 0x046 && metatiles[0x1C * 8] == 0x029;
    L->natural = *H->controls_locked;
    L->progress = 0;
    take_tiles();
    put_all();
    L->redraw = 2;
}

/* A save made where only the edits let one go starts again at the last place the party was healed, as after the
 * League [src/post_battle_event_funcs.c]: without the edits there may be no way back. */
static void guard_save(u32 locked) {
    u8 *flags = *H->sb2 + 9;                            /* specialSaveWarpFlags: CONTINUE_GAME_WARP */
    if (locked && W->trespass) {
        u16 *to = (u16 *)(*H->sb1 + 0x0C), *from = (u16 *)(*H->sb1 + 0x1C);     /* continueGameWarp, lastHealLocation */
        for (u32 i = 0; i < 4; i++) to[i] = from[i];
        *flags |= 1;
        L->warp_set = 1;
    } else if (L->warp_set) {
        *flags &= ~1;
        L->warp_set = 0;
    }
}

static void field(u16 *now, u16 *held) {
    u32 locked = *H->controls_locked;
    if (L->away || W->map != current_map()) {
        enter_map();
        L->away = 0;
    }
    if (locked != L->natural) {
        L->natural = locked;
        put_all();
        guard_save(locked);
    }
    L->clock++;
    fly();
    u32 keys = ~REG_KEYINPUT & 0x3FF, pressed = keys & ~L->keys;
    L->keys = keys;
    if (locked) { L->progress = 0; return; }
    burn();

    const struct ObjectEvent *me = player();
    u32 under = kind_at(me->current.x, me->current.y) >> 4;
    if (under) {
        u32 own = own_at(me->current.x, me->current.y);
        if (own & BLOCKED || (is_water(behaviour_of(own & 0x3FF)) && under > FLOOR)) W->trespass = 1;
    }
    if (!L->open) {
        if (pressed & KEY_R) L->open = 1, H->sound(SE_SELECT);
        return;
    }
    if (pressed & KEY_SELECT) {
        L->open = L->progress = 0;
        H->sound(SE_SELECT);
        keep_map();
    }
    if (pressed & KEY_R) W->slot = W->slot == BLOCKS - 1 ? 0 : W->slot + 1, H->sound(SE_SLOT);
    if (pressed & KEY_L) W->slot = W->slot ? W->slot - 1 : BLOCKS - 1, H->sound(SE_SLOT);
    if (pressed & KEY_START) craft();
    *now &= ~(KEY_SELECT | KEY_START | KEY_B | KEY_L | KEY_R);

    if (H->avatar[3] == 1) { L->progress = 0; *now &= ~KEY_A; return; }
    s32 x, y;
    aim(&x, &y);
    const u16 *cell = grid_at(x, y);
    u32 behaviour = cell ? behaviour_of(*cell & 0x3FF) : 0;
    u32 kind = kind_at(x, y);
    /* People, signs, machines, counters and water to surf on: A is the game's. */
    if (!kind && (is_taken(x, y) || is_kept(x, y) || behaviour >= 0x60 || is_water(behaviour))) L->progress = 0;
    else {
        *now &= ~KEY_A, *held &= ~KEY_A;
        if (keys & KEY_A) mine(x, y);
        else L->progress = 0;
    }
    if (pressed & KEY_B) place(x, y);
}

static void mc_cb1(void) {
    u16 *held = (u16 *)(H->gmain + 0x2C), *now = held + 1, was_held = *held, was_now = *now;
    if (*(const u32 *)(H->gmain + 4) == H->cb2_overworld && !L->paused) {
        if (in_link_room()) keep_map(), L->away = 1;
        else field(now, held);
    }
    ((void (*)(void))H->cb1_overworld)();
    *held = was_held, *now = was_now;                   /* what runs after it has its own use for the keys */
}

static void begin(void) {
    clear(L, sizeof *L);
    L->magic = MAGIC;
    L->away = 1;
    L->seed = 0x2F6E2B1;
    if (W->magic == MAGIC && W->count <= EDITS) return;
    clear(W, sizeof *W);
    const struct World *last = 0;                       /* after a soft reset: what one had */
    for (u32 n = 0; n < PAGES; n++) if (PAGE(n)->magic == MAGIC && (!last || PAGE(n)->age > last->age)) last = PAGE(n);
    if (last) {
        W->age = last->age, W->slot = last->slot;
        for (u32 i = 0; i <= BLOCKS; i++) W->have[i] = last->have[i];
    }
    W->map = 0xFFFF;
    W->magic = MAGIC;
}

__attribute__((used)) void mc_vblank(u32 idle_frame) {
    *H->vblank_vector = hook_in_rom();
    if (H->no_wild && !L->paused) *H->encounters_disabled = 1;
    if (L->magic != MAGIC || W->magic != MAGIC) begin();
    if (*(const u32 *)(H->gmain + 4) != H->cb2_overworld) {
        L->away = 1;
        return;
    }
    u32 *cb1 = (u32 *)H->gmain;
    if (*cb1 == H->cb1_overworld) *cb1 = (u32)mc_cb1 | 1;
    if (in_link_room()) { L->away = 1; return; }
    /* R and L never look newly pressed to ReadKeys: they are ours, and would open the help. */
    if (!L->paused && !*H->controls_locked) *(u16 *)(H->gmain + 0x28) |= L->open ? KEY_R | KEY_L : KEY_R;
    if (!idle_frame) return;
    if (L->paused) {
        if (L->redraw) draw_view();
        draw_sprites();
        return;
    }
    if (L->away || W->map != current_map()) return;     /* mc_cb1 has not been in this map yet */
    const s16 *pos = (const s16 *)*H->sb1;
    if (W->count || L->area[1].layout) {
        keep_palette(L->palette);
        if (!(L->clock & 7) || L->redraw) keep_tiles();
    } else if (L->open && (!(L->clock & 7))) keep_tiles();
    if (L->open) keep_palette(16 + OBJ_PALETTE);
    if (pos[0] != L->view_x || pos[1] != L->view_y) L->redraw |= 1;
    if (L->redraw) draw_view();
    draw_sprites();
}

/* Mom's script calls this with her YES or NO in VAR_RESULT: the blocks are there, or the map is as it was. The V-blank
 * is hooked again if a soft reset took the hook out. */
__attribute__((used, section(".text.entry"))) void mc_mom(void) {
    u32 on = H->var_get(0x800D), entry = hook_in_rom();
    if (*H->vblank_vector != entry) {
        if (!on) return;
        L->magic = W->magic = 0;
        *H->vblank_vector = entry;
        return;
    }
    if (L->magic != MAGIC || W->magic != MAGIC || L->paused == !on) return;
    keep_map();
    L->paused = !on, L->open = 0;
    if (H->no_wild) *H->encounters_disabled = on;
    L->redraw = 2;
    if (!on) L->natural = 1, put_all();
    if (on) L->away = 1;                                /* mc_cb1 puts the blocks back */
}
