/* Kanto 3D, the flyover: a drone over the current map. Included by kanto3d.c; the renderer is
 * kanto3d-voxel.c.
 *
 * The game draws everything as seen from the south and above, front and top in one picture. A run of
 * solid cells going north is taken apart again: the lower half of its picture is the front, which
 * stands upright where the run begins, the upper half is the roof, which lies over the cells behind.
 * Its outline shapes it: what is see-through at the sides is lower there, and what is round from the
 * front (a tree) is round from the side as well. Where a run repeats itself every repetition stands
 * alone (rows of trees), or is level if it is one metatile over and over (rock). The ground steps up
 * with the map's elevation. Upright faces show the front's picture (struct Voxel.walls).
 */

#define VOX_CODE    3008                                        /* the linker checks */
typedef char voxel_fits[VOX_CODE + sizeof(struct Voxel) <= 4096 ? 1 : -1];
#define VOX_MAX     255
typedef char keys_fit[VOX_MAX * sizeof(u32) <= 1024 ? 1 : -1];     /* W->slot_of */
#define PEOPLE_BYTES 6144                                       /* of the heap block, for their pictures */
#define VOX_TOP     60                                          /* nothing is higher: 1/16 tiles */

/* Behind row 80 of the two pages. */
#define VRAM_GRID   (PAGE0 + VOX_ROWS * STRIDE)
#define VRAM_GRID_BYTES (PAGE1 - VRAM_GRID)
#define VRAM_TILES  (PAGE1 + VOX_ROWS * STRIDE)
#define VRAM_TILES_BYTES (OBJ_HUD - VRAM_TILES)

struct Look { u8 tall, kind; u16 part[6]; };
struct Room {                                                   /* where the people's pictures go later */
    struct Look look[VOX_MAX + 1];
    struct Mean { u16 meta, half[2]; } mean[256];
    struct Other { u32 key, id; } other[64];                    /* a tile that shares another's */
};
typedef char room_fits[sizeof(struct Room) <= PEOPLE_BYTES ? 1 : -1];
struct Fly {
    u8 *grid;
    u16 *tiles;
    struct Room *room;
    const u16 *pal;
    u32 want, seen;                                             /* different tiles in the map, and so far */
    int counting;
    u32 *keys;
    u32 *walls;                                                 /* by voxel tile, struct Voxel.walls */
    u8 *side_of;                                                /* by facade: its picture's number + 1 */
    u8 *sides;                                                  /* those that found no room in VRAM */
    u32 nsides, max_sides;
    u32 tallest;
    u32 count;
    s32 shift;                                                  /* log2 of the grid's stride */
    u8 plain[64];                                               /* colours of the plain ground, 0 for none */
    u8 recent[64];                                              /* the last tile of each hash of a key */
};

/* How high the ground is; water is lower, and what has no elevation of its own asks its south. */
static u32 ground_height(s32 x, s32 y) {
    for (u32 k = 0; k < 8; k++, y++) {
        const u32 b = block_at(x, y), e = b >> 12;
        if ((b & 0x3FF) == NO_META) return 4;
        if (W->meta_info[b & 0x3FF] & M_WATER) return 0;
        if (e == 0 || e == 15 || *cell(x, y)) continue;
        return e <= 3 ? 4 : e > 5 ? 36 : (e - 3) * 12 + 4;
    }
    return 4;
}

/* A voxel tile's key: a facade or a metatile, and what of it. */
#define VOX_GROUND  (1u << 31)                                  /* metatile `low`, flat */
#define VOX_LEVEL   (2u << 30 | 1u << 30)                       /* metatile `low`, on top of something */
#define VOX_MODEL   (1u << 30)                                  /* cell `up` of facade `low` */
#define VOX_KEY(kind, low, up, base) ((kind) | (low) | (up) << 10 | (base) << 13)
#define VRAM_SIDES  54                                          /* at FLOOR_NEAR, which the flyover has no floor in */
#define SIDE_BYTES  256

/* Facade `id` in half size, by columns, bottom first; as high as its front, or all of it. */
__attribute__((minsize)) static u32 side_picture(struct Fly *f, u32 id) {
    const struct Facade *g = &W->facades[id];
    if (!f->side_of[id]) {
        if (f->nsides == f->max_sides) return 0;
        const u32 n = f->nsides++;
        u8 *const px = W->px, *const out = W->px + 256;
        f->side_of[id] = (u8)(n + 1);
        u32 tall = (is_round(g, id) ? g->height : front_of(g)) << 3;
        if (tall > 30) tall = 30;
        fill32(out, 0, SIDE_BYTES);
        for (u32 v = 0; v < tall; v++) {
            const u32 r = v >> 3;
            if (!(v & 7)) compose(g->meta[r], g->capped && r == g->height - 1u ? COMPOSE_CAP : COMPOSE_SOLID, px);
            const u8 *in = px + ((7 - (v & 7)) << 5);
            for (u32 x = 0; x < 8; x++, in += 2) {
                const u32 k = (x ^ v) & 1, c = in[k] ? in[k] : in[17 - k];
                out[(x << 5) + v] = c ? W->bg_map[c] : v ? out[(x << 5) + v - 1] : 0;
            }
        }
        if (n < VRAM_SIDES) copy16((void *)(FLOOR_NEAR + n * SIDE_BYTES), out, SIDE_BYTES);
        else copy32(f->sides + (n - VRAM_SIDES) * SIDE_BYTES, out, SIDE_BYTES);
    }
    const u32 n = f->side_of[id] - 1u;
    return (n < VRAM_SIDES ? FLOOR_NEAR + n * SIDE_BYTES : (u32)f->sides + (n - VRAM_SIDES) * SIDE_BYTES)
        | (g->kind == KIND_THIN_H || g->kind == KIND_BILLBOARD ? 0 : WALL_SIDES);
}

/* The mean colours of a metatile's left and right half. */
__attribute__((minsize)) static void halves(struct Fly *f, u32 meta, u32 mode, u16 *out) {
    struct Mean *const m = &f->room->mean[(meta ^ mode << 6) & 255];
    if (m->meta != meta + 1) {
        m->meta = (u16)(meta + 1);
        compose(meta, mode, W->px);
        for (u32 side = 0; side < 2; side++) {
            u32 r = 0, g = 0, b = 0, n = 0;
            for (u32 i = side * 8; i < 256; i += (i & 7) == 6 ? 10 : 2) {
                if (!W->px[i]) continue;
                const u32 c = f->pal[W->bg_map[W->px[i]]];
                r += c & 31; g += c >> 5 & 31; b += c >> 10 & 31; n++;
            }
            m->half[side] = (u16)(n ? r / n | g / n << 5 | b / n << 10 : 0);
        }
    }
    out[0] = m->half[0];
    out[1] = m->half[1];
}

/* What the tile of `key` looks like from afar. */
__attribute__((minsize)) static void look_at(struct Fly *f, struct Look *l, u32 key, u32 deep, u32 side) {
    const u32 low = key & 0x3FF, up = key >> 10 & 7, base = key >> 13 & 63, kind = key >> 30;
    const struct Facade *g = &W->facades[side];
    fill32(l, 0, sizeof *l);
    l->kind = (u8)kind;
    l->tall = (u8)base;
    if (kind == VOX_MODEL >> 30) {
        const u32 front = front_of(g), high = g->height;
        const int round = is_round(g, side);
        const u32 row = round ? (up * 2 + 1) * high / (deep * 2) : front + (up * 2 + 1) * (high - front) / (deep * 2);
        l->kind |= (u8)(round << 2 | g->kind << 3 | (round ? up << 5 : up ? 0 : 1 << 5));
        l->tall += (u8)(high * 12);
        halves(f, g->meta[row < high ? row : high - 1], COMPOSE_SOLID, l->part);
    } else {
        l->tall += (u8)(kind == VOX_LEVEL >> 30 ? up * 16 : 0);
        halves(f, low, COMPOSE_FLOOR, l->part);
    }
    if (kind != VOX_GROUND >> 30) {
        halves(f, g->meta[0], COMPOSE_SOLID, l->part + 2);
        halves(f, g->meta[front_of(g) - 1], COMPOSE_SOLID, l->part + 4);
    }
}

/* A town can have twice as many tiles as there is room for. Those that look most alike share one: the
 * tile for a new one like that, or VOX_MAX to draw it. The room is spread evenly over the map. */
static u32 voxel_like(struct Fly *f, u32 key, u32 deep, u32 side) {
    struct Look *const look = f->room->look, *const l = &look[f->count];
    u32 best = VOX_MAX;
    look_at(f, l, key, deep, side);
    f->seen++;
    const s32 ahead = (s32)f->count - (s32)(VOX_MAX * f->seen / f->want);
    s32 least = f->count == VOX_MAX ? 0x7FFFFFFF : ahead > 0 && key >> 30 != VOX_GROUND >> 30 ? ahead * 24 : 0;     /* a path's edges are all alike */
    for (u32 id = 0; id < f->count; id++) {
        const struct Look *o = &look[id];
        const s32 h = o->tall - l->tall;
        s32 d = (h < 0 ? -h : h) * 32 + (o->kind != l->kind ? 4000 : 0);
        for (u32 k = 0; k < 6 && d < least; k++) d += distance(o->part[k], l->part[k]) >> (k > 1 && !(l->kind >> 5));
        if (d < least) { least = d; best = id; }
    }
    return best;
}

/* Cell `up` of the `deep` that facade `id` stands on. */
static void voxel_model(const u8 *under, u16 *o, u32 id, u32 up, u32 deep, u32 base) {
    /* how high something round is, a sixteenth of the way in at a time: the root of 1 - t * t */
    static const u8 ROUND[8] = {89, 151, 189, 214, 232, 244, 252, 255};
    const struct Facade *g = &W->facades[id];
    const u8 *occ = W->occ + (id << 4);
    const u32 total = (u32)g->height << 4, cells = deep << 3, front = front_of(g) << 4;
    const int round = is_round(g, id), sheet = g->kind == KIND_THIN_H || (g->kind == KIND_BILLBOARD && !round);
    u32 have[2] = {99, 99};                                     /* the rows of the picture in W->px, odd and even */
    for (u32 y = 0; y < 8; y++) {
        const u32 in = (up << 3) + 7 - y, out = cells - 1 - in, edge = in < out ? in : out;     /* from the south, the north */
        const u32 v = round ? (in * 2 + 1) * total / (cells * 2)
                    : total > front ? front + (in * 2 + 1) * (total - front) / (cells * 2) : (in * 2 + 1) * total / (cells * 2);
        const u32 curve = ROUND[edge * 16 / cells];
        for (u32 x = 0; x < 8; x++) {
            const u32 a = occ[x * 2] & 127, b = occ[x * 2 + 1] & 127, tall = a > b ? a : b;
            u32 height = 0, c = 0;
            if (round) height = tall * curve >> 8;
            else if (sheet) height = in - 3 < 2 ? tall : 0;
            else {
                height = front;
                if (g->height > 2) height += edge > 4 ? 10 : edge * 2 + 1;       /* eaves, then a level roof */
                if (height > tall) height = tall;
            }
            if (height > VOX_TOP) height = VOX_TOP;
            if (height) {
                s32 t = (s32)(v < tall ? v : tall - 1);
                if (sheet) t = (s32)tall - 1;
                for (; t >= 0 && !c; t--) {                     /* the picture there, or the first thing below */
                    const u32 r = (u32)t >> 4;
                    u8 *const px = W->px + ((r & 1) << 8);
                    if (r != have[r & 1]) {
                        compose(g->meta[r], g->capped && r == g->height - 1u ? COMPOSE_CAP : COMPOSE_SOLID, px);
                        have[r & 1] = r;
                    }
                    const u8 *at = px + ((15 - (t & 15)) << 4) + x * 2;
                    c = at[(x ^ y) & 1] ? at[(x ^ y) & 1] : at[~(x ^ y) & 1];
                }
            }
            if (!c) {
                height = 0;
                c = under[(y << 3) + x];
            }
            *o++ = (u16)(W->bg_map[c] | (base + height) << 8);
        }
    }
}

/* Metatile `meta` lying flat at `height`. */
static void voxel_flat(const u8 *under, u16 *o, u32 meta, u32 height, int bare) {
    const u8 *px = W->px;
    compose(meta, bare ? COMPOSE_BOTTOM : COMPOSE_FLOOR, W->px);
    for (u32 y = 0; y < 8; y++, px += 16)
        for (u32 x = 0; x < 8; x++, px += 2) {
            const u32 c = px[(x ^ y) & 1];
            *o++ = (u16)(W->bg_map[c ? c : *under] | height << 8);
            under++;
        }
}

/* The voxel tile of `key`; `deep` and `side` go with a model, `side` (a facade) and `up` with a level top. */
static u32 voxel_tile(struct Fly *f, u32 key, u32 deep, u32 side) {
    const u32 low = key & 0x3FF, up = key >> 10 & 7, base = key >> 13 & 63, kind = key >> 30;
    if (f->counting) {
        const u32 bit = (key ^ key >> 13) * 0x9E3779B1u >> 18;
        u32 *const w = (u32 *)f->room + (bit >> 5);
        if (!(*w >> (bit & 31) & 1)) f->want++;
        *w |= 1u << (bit & 31);
        return 0;
    }
    const u32 hash = (key ^ key >> 6 ^ key >> 11) & 63;
    u8 *const recent = &f->recent[hash];
    struct Other *const other = &f->room->other[hash];
    u32 id = *recent;
    if (id < f->count && f->keys[id] == key) return id;
    if (other->key == key) return other->id;                    /* no key is 0 */
    for (id = 0; id < f->count; id++) if (f->keys[id] == key) return *recent = (u8)id;
    if (f->want > VOX_MAX || id == VOX_MAX) {
        const u32 like = voxel_like(f, key, deep, side);
        if (like < VOX_MAX) { other->key = key; return other->id = like; }
    }
    f->keys[id] = key;
    f->count++;
    u16 *const o = f->tiles + (id << 6);
    u32 top = base;
    if (kind == VOX_MODEL >> 30) {
        voxel_model(f->plain, o, low, up, deep, base);
        top += (u32)W->facades[low].height * 16 > VOX_TOP ? VOX_TOP : (u32)W->facades[low].height * 16;
    } else {
        if (kind == VOX_LEVEL >> 30) top += up * 16 - 2;
        voxel_flat(f->plain, o, low, top, kind == VOX_GROUND >> 30 && (W->meta_info[low] & M_OVERHEAD));
    }
    if (top > f->tallest) f->tallest = top;
    f->walls[id] = kind == VOX_GROUND >> 30 ? 0 : side_picture(f, side);
    if (f->walls[id]) f->walls[id] -= base >> 1;                /* heights are counted from 0 */
    return *recent = (u8)id;
}

__attribute__((minsize)) static void build_voxels(struct Fly *f) {
    if (W->plain != NO_META) {
        compose(W->plain, COMPOSE_FLOOR, W->px);
        for (u32 i = 0; i < 64; i++) f->plain[i] = W->px[(i >> 3 << 5) + ((i & 7) << 1) + ((i ^ i >> 3) & 1)];
    } else fill32(f->plain, 0, sizeof f->plain);
    for (s32 x = 0; x < W->w; x++)
        for (s32 y = W->h - 1; y >= 0; ) {
            const u32 id = *cell(x, y), base = ground_height(x, y);
            u8 *o = f->grid + (y << f->shift) + x;
            if (!id || id > MAX_IDS) {
                const u32 m = meta_at(x, y);
                *o = (u8)voxel_tile(f, VOX_KEY(VOX_GROUND, m == NO_META ? W->layout->border[0] & 0x3FFu : m, 0, base), 0, 0);
                y--;
                continue;
            }
            const struct Facade *g = &W->facades[id];
            const s32 rows = g->height - g->capped;             /* before it repeats */
            s32 run = 1;
            while (y - run >= 0 && *cell(x, y - run) == id) run++;
            s32 again = 0;                                      /* what the row after them is again */
            if (run > rows) while (again < rows && g->meta[again] != meta_at(x, y - rows)) again++;
            const int level = run > rows && again == rows - 1;
            const u32 high = level && rows > 1 ? (u32)(rows > 4 ? 3 : rows - 1) : 1;
            for (s32 k = 0; k < run; k++, y--, o -= 1 << f->shift) {
                const s32 left = run - (k - k % rows);          /* the last repetition may be cut short */
                if (level || again == rows || left < rows) {
                    u32 m = meta_at(x, y);
                    if (level && k < rows) m = g->meta[rows - 1];
                    *o = (u8)voxel_tile(f, VOX_KEY(VOX_LEVEL, m, high, base), 0, id);
                } else *o = (u8)voxel_tile(f, VOX_KEY(VOX_MODEL, id, (u32)(k % rows), base), (u32)rows, id);
            }
        }
}

static u32 height_at(const struct Fly *f, s32 x, s32 y) {
    x >>= 16;
    y >>= 16;
    if ((u32)x >= (u32)W->w || (u32)y >= (u32)W->h) return 4;
    return f->tiles[((u32)f->grid[(y << f->shift) + x] << 6) + 28] >> 8;
}

/* The sky down to row `end`, where the farthest ground begins. */
static void fly_sky(u8 *page, u32 angle, s32 end) {
    const u32 at = ((angle * 1280 >> 16) % SKY_W) & ~1u;
    const u32 first = SKY_W - at < 240 ? SKY_W - at : 240;
    for (s32 y = 0; y < end; y++) {
        const s32 row = SKY_H - end + y;
        const u8 *src = SKY + (row < 0 ? 0 : row) * SKY_W;
        u8 *dst = page + y * STRIDE;
        REG32(0xD4) = (u32)src + at;
        REG32(0xD8) = (u32)dst;
        REG32(0xDC) = 0x80000000 | first >> 1;
        if (first < 240) {
            REG32(0xD4) = (u32)src;
            REG32(0xD8) = (u32)dst + first;
            REG32(0xDC) = 0x80000000 | (240 - first) >> 1;
        }
    }
}

typedef void (*VoxelFn)(struct Voxel *);
typedef void (*VoxelPersonFn)(struct Voxel *, u32, s32, const u8 *, u32, u32, s32);

/* Who is in view, nearest last. */
__attribute__((minsize)) static void fly_people(const struct Voxel *v, u8 *order, s32 *depth, s32 *n) {
    *n = 0;
    for (s32 i = 0; i < W->npeople; i++) {
        const s32 ox = (W->people[i].x - v->px) >> 8, oy = (W->people[i].y - v->py) >> 8;
        if (ox > 6000 || ox < -6000 || oy > 6000 || oy < -6000) continue;
        const s32 z = (ox * v->dx + oy * v->dy) >> 6, side = (oy * v->dx - ox * v->dy) >> 6;
        if (z < v->znear + 32768 || z > v->zfar - 65536 || side > z || side < -z) continue;
        if (*n == VOX_PEOPLE) {                                 /* the farthest goes */
            if (z >= depth[0]) continue;
            for (s32 k = 1; k < VOX_PEOPLE; k++) { depth[k - 1] = depth[k]; order[k - 1] = order[k]; }
            --*n;
        }
        s32 k = (*n)++;
        while (k && depth[k - 1] < z) { depth[k] = depth[k - 1]; order[k] = order[k - 1]; k--; }
        depth[k] = z;
        order[k] = (u8)i;
    }
}

__attribute__((minsize, noinline)) static void fly(void) {
    struct Visit visit, *const v = &visit;
    if (!visit_open(v, 0)) return;
    build_cells(0);
    const struct ObjectEvent *me = player();
    struct Fly f;
    fill32(&f, 0, sizeof f);
    f.shift = 5;                                                /* the border's grid is BORDER_CELLS * 2 wide */
    while (1 << f.shift < W->w) f.shift++;
    if ((u32)(W->h + 2 * BORDER_CELLS) << f.shift > VRAM_GRID_BYTES) { visit_close(v, 0); return; }     /* no map is as large */
    u8 *const border = TAKE(u8, (2 * BORDER_CELLS) << f.shift) + (BORDER_CELLS << f.shift) + BORDER_CELLS;
    f.grid = TAKE(u8, (u32)W->h << f.shift);
    f.tiles = TAKE(u16, VOX_MAX * 64);
    f.keys = (u32 *)W->slot_of;                                 /* first person's floor; still zeros */
    f.walls = TAKE(u32, VOX_MAX);
    f.side_of = TAKE(u8, MAX_IDS + 2);
    W->occ = TAKE(u8, 16 * (MAX_IDS + 1));
    if (v->mem + PEOPLE_BYTES > v->end) { visit_close(v, 0); return; }
    f.sides = v->mem;
    f.max_sides = VRAM_SIDES + (u32)(v->end - v->mem - PEOPLE_BYTES) / SIDE_BYTES;
    if (f.max_sides > 250) f.max_sides = 250;
    struct Voxel *const p = (struct Voxel *)(HDR->iwram + VOX_CODE);
    copy32((void *)HDR->iwram, __vox_start, (u32)__vox_end - (u32)__vox_start);
    *(u32 *)(HDR->iwram + ((u32)voxel_stride - (u32)__vox_start)) ^= (u32)(7 ^ f.shift) << 7;      /* lsl #7 */
#define VOX_FN(type, fn) ((type)(HDR->iwram + ((u32)(fn) - (u32)__vox_start)))
    const VoxelFn draw = VOX_FN(VoxelFn, hot_voxel);
    const VoxelPersonFn person = VOX_FN(VoxelPersonFn, hot_voxel_person);

    for (s32 i = 1; i <= W->ids; i++) measure((u32)i);
    f.room = (struct Room *)((u32)(v->end - PEOPLE_BYTES) & ~3u);
    f.pal = v->pal;
    f.counting = 1;
    build_voxels(&f);
    f.counting = 0;
    fill32(f.room, 0, sizeof *f.room);
    build_voxels(&f);
    p->haze_switch = VOX_FN(volatile u32 *, voxel_haze);
    p->haze_off = *p->haze_switch;
    p->haze_on = 0xEA000000 | ((u32)(voxel_hazed - voxel_haze) - 2);         /* b voxel_hazed */
    p->shift = f.shift;
    p->grid = f.grid;
    p->border = border;
    p->tiles = f.tiles;
    p->walls = f.walls;
    p->w = W->w;
    p->h = W->h;
    p->recip = RECIP;
    u8 edge[4];
    for (u32 i = 0; i < 4; i++) {                               /* woods go on as woods */
        const u32 m = W->layout->border[i] & 0x3FF, info = W->meta_info[m];
        const u32 level = info & M_WATER ? 0 : 4;
        if ((info & (M_CONTENT | M_WATER)) != M_CONTENT) {
            edge[i] = (u8)voxel_tile(&f, VOX_KEY(VOX_GROUND, m, 0, level), 0, 0);
            continue;
        }
        const u32 low = W->layout->border[i | 2] & 0x3FF, high = W->layout->border[i & 1] & 0x3FF;
        struct Facade g = {0};
        g.meta[0] = (u16)low;
        g.meta[1] = (u16)high;
        g.height = low == high ? 1 : 2;
        const s32 had = W->ids;
        const u32 id = facade_id(&g);
        if (W->ids != had) measure(id);
        edge[i] = (u8)voxel_tile(&f, low == high ? VOX_KEY(VOX_LEVEL, m, 1, level) : VOX_KEY(VOX_MODEL, id, i < 2, level), 2, id);
    }
    for (s32 cy = -BORDER_CELLS; cy < BORDER_CELLS; cy++)
        for (s32 cx = -BORDER_CELLS; cx < BORDER_CELLS; cx++)
            border[(cy << f.shift) + cx] = edge[(cy & 1) << 1 | (cx & 1)];
    /* The tile graphics have done their work too: what the renderer reads most goes where they were, for
     * VRAM is two cycles faster. Both or neither: cells are counted from the tiles. */
    if (f.count << 7 <= VRAM_TILES_BYTES) {
        u8 *const all = f.grid - ((2 * BORDER_CELLS) << f.shift);       /* the border's, then the map's */
        copy32((void *)VRAM_GRID, all, (u32)(W->h + 2 * BORDER_CELLS) << f.shift);
        copy32((void *)VRAM_TILES, f.tiles, f.count << 7);
        p->border = border + (VRAM_GRID - (u32)all);
        p->grid = f.grid += VRAM_GRID - (u32)all;
        p->tiles = f.tiles = (u16 *)VRAM_TILES;
    }
    p->near = (u8 *)HDR->iwram2;                                /* hot_compose has done its work */
    p->haze = p->near + 256;
    for (u32 i = 0; i < 256; i++) {
        p->near[i] = (u8)i;
        p->haze[i] = i >= PAL_BASE && i < PAL_BASE + PAL_MAX ? W->haze[i]
                   : i - PAL_BASE - PAL_MAX < PAL_MAX ? W->haze[i - PAL_MAX] : (u8)i;      /* as light in the haze */
    }
    p->tallest = (s32)f.tallest;
    f.sides += f.nsides > VRAM_SIDES ? (f.nsides - VRAM_SIDES) * SIDE_BYTES : 0;
    v->mem = f.sides;
    visit_ready(v);                                             /* people's pictures get the rest */
    build_sky(SKY_H);

    gather_people(((const u8 *)HDR->avatar)[5] & 15);
    add_person(me->x, me->y, me->graphicsId, me->facing & 15, 0, 0);
    hud_colours();
    hud_init();
    fill32((void *)OBJ_HUD, 0, 2048);
    hud_map(me->x, me->y);
    int hud = 1;
    hud_show(hud);
    visit_screen(v);

    u32 angle = 0xC000, page = 0, shown = 0;                    /* north: how the map is drawn */
    s32 x = (me->x << 16) + 32768, y = (me->y << 16) + (21 << 15);
    s32 eye = 200 << 8, want = 112 << 8;                         /* 1/16 tiles, 24.8 */
    s32 cx = me->x, cy = me->y;
    s32 vf = 0, vs = 0, va = 0;
    int armed = 0;
    u32 last = SHARED->ticks;
    for (;;) {
        if (HDR->help_disable) *(volatile u8 *)HDR->help_disable = 1;
        const u32 keys = SHARED->held, fresh = SHARED->fresh;
        SHARED->fresh = 0;
        if (!(keys & (KEY_R | KEY_START))) armed = 1;
        if (armed && (fresh & KEY_START)) break;
        if ((fresh & KEY_SELECT) && !(keys & KEY_R)) hud_show(hud = !hud);

        const u32 now = SHARED->ticks;
        u32 steps = now - last;
        last = now;
        if (steps > 6) steps = 6;
        while (steps--) {
            const s32 top = 3000 + (eye >> 2);                  /* faster the higher */
            const s32 want_f = (keys & KEY_UP) ? top : (keys & KEY_DOWN) ? -top : 0;
            const s32 want_s = (keys & KEY_R) ? top : (keys & KEY_L) ? -top : 0;
            const s32 want_a = (keys & KEY_RIGHT) ? 420 : (keys & KEY_LEFT) ? -420 : 0;
            vf += (want_f - vf) / 8;
            vs += (want_s - vs) / 8;
            va += (want_a - va) / 8;
            angle = (angle + (u32)va) & 0xFFFF;
            const s32 c = sin14(angle + 0x4000), s = sin14(angle);
            x += (vf * c - vs * s) >> 14;
            y += (vf * s + vs * c) >> 14;
            const s32 most_x = (W->w + 4) << 16, most_y = (W->h + 4) << 16;
            if (x < -(4 << 16)) x = -(4 << 16); else if (x > most_x) x = most_x;
            if (y < -(4 << 16)) y = -(4 << 16); else if (y > most_y) y = most_y;
            if (keys & KEY_A) want += 1 << 8;
            if (keys & KEY_B) want -= 1 << 8;
            if (want > 208 << 8) want = 208 << 8;
            if (want < 36 << 8) want = 36 << 8;
            const s32 over = (s32)(height_at(&f, x, y) + 28) << 8;      /* clear of what is below */
            const s32 to = want < over ? over : want;
            eye += (to - eye) >> 4;
        }

        p->px = x;
        p->py = y;
        p->dx = sin14(angle + 0x4000);
        p->dy = sin14(angle);
        p->eye = eye >> 8;
        p->horizon = 24 - (eye >> 10);                           /* the higher, the more it looks down */
        const s32 over = p->eye - 4;                            /* the ground is at 4 */
        p->znear = 65536;
        p->zground = over * 348160 / (VOX_ROWS - p->horizon);   /* 85 rows a tile at distance 1 */
        p->zfar = (18 << 16) + (eye << 4);
        p->zhaze = p->zfar - (7 << 16);
        p->pace = (15 << 14) / over;
        p->least = 8192;
        if (p->zground > (2 + (VOX_TOP >> 4)) << 16) p->znear = p->zground - ((VOX_TOP >> 4) << 16);
        p->page = (u8 *)(page ? PAGE1 : PAGE0);
        u8 order[VOX_PEOPLE];
        s32 n;
        fly_people(p, order, p->person_z, &n);
        p->people = n;
        for (s32 k = 0; k < n; k++) fill32(p->person_clip[k], VOX_ROWS * 0x01010101u, COLS);

        const s32 far = p->horizon + (p->eye * 340 >> 6) * 65536 / (p->zfar >> 0) + 3;
        fly_sky(p->page, angle, far < 0 ? 0 : far > 60 ? 60 : far);
        draw(p);
        for (s32 k = 0; k < n; k++) {
            const struct Person *q = &W->people[order[k]];
            const s32 ox = (q->x - x) >> 8, oy = (q->y - y) >> 8;
            const s32 side = (oy * p->dx - ox * p->dy) >> 6;
            const s32 centre = (s32)(((side >> 4) * 5486 / (p->person_z[k] >> 8)) >> 2) + (60 << 8);
            static const s8 FX[5] = {0, 0, 0, -1, 1}, FY[5] = {1, 1, -1, 0, 0};
            const u32 facing = q->facing > 4 ? 1 : q->facing;
            const s32 along = -(ox * FX[facing] + oy * FY[facing]), across = ox * FY[facing] - oy * FX[facing];
            const s32 aa = along < 0 ? -along : along, ac = across < 0 ? -across : across;
            const u32 view = ac > aa ? 2 : along > 0 ? 0 : 1;
            const struct GraphicsInfo *g = graphics(q->gfx);
            const u8 *tex = person_texture(order[k], view);
            person(p, (u32)k, centre, tex, (u32)g->width | (u32)(view == 2 && across > 0) << 31, (u32)g->height,
                   (s32)ground_height(q->x >> 16, q->y >> 16));
        }
        if ((x >> 16) != cx || (y >> 16) != cy) hud_map(cx = x >> 16, cy = y >> 16);
        visit_show(page, VOX_ROWS, angle);
        visit_wait();
        page ^= 1;
        if (!shown) { shown = 1; fade(0); last = SHARED->ticks; SHARED->fresh = 0; }
    }
    visit_dark();
    visit_close(v, 0);
}
