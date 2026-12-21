/* Kanto 3D, the flyover: a drone over the current map. Included by kanto3d.c; the renderer is
 * kanto3d-voxel.c.
 *
 * The game draws everything as seen from the south and above, front and top in one picture. Laid on
 * a slope that rises to the north the same picture is right again from there, so a run of solid
 * cells climbs a tile a cell from where it stands, up to a few tiles; where a run repeats itself
 * (rows of trees) every repetition starts over. What covers the player hangs over the ground of the
 * cell behind. The ground itself steps up with the map's elevation.
 */

#define VOX_CODE    2560                                        /* the linker checks */
typedef char voxel_fits[VOX_CODE + sizeof(struct Voxel) <= 4096 ? 1 : -1];
#define VOX_MAX     255
#define VOX_KEEP    96                                          /* tiles for metatiles not met yet */
#define VOX_TOP     60                                          /* nothing is higher: 1/16 tiles */

struct Fly {
    u8 *grid;
    u16 *tiles;
    u32 *keys;
    u32 count;
    s32 shift;                                                  /* log2 of the grid's stride */
    u32 lost[32];                                               /* metatiles that found no room: slot_of has another's */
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

#define VOX_FLAT    1                                           /* the top of something: level */
#define VOX_CAP     2                                           /* only its upper layer is up there */
#define VOX_SOLID   4
#define VOX_TALL    8                                           /* a building: walls rise faster than its roof */

/* No room left: the tile of the same shape that has the most in common with `key`'s. */
static u32 voxel_like(const struct Fly *f, u32 key) {
    const u16 *e = entries(key & 0x3FF);
    u32 best = 0, most = 0;
    for (u32 id = 0; id < f->count; id++) {
        const u32 other = f->keys[id];
        const u16 *o = entries(other & 0x3FF);
        u32 same = ((other ^ key) & 0x3000) ? 0 : 4;            /* VOX_SOLID, _TALL */
        for (u32 q = 0; q < 8; q++) same += (o[q] == e[q]) * 3 + !((o[q] ^ e[q]) & 0xF000);
        if (same > most) { most = same; best = id; }
    }
    return best;
}

/* The voxel tile of metatile `meta`, `up` cells into a solid that stands at `base`. */
static u32 voxel_tile(struct Fly *f, u32 meta, u32 how, u32 up, u32 base) {
    const u32 key = meta | how << 10 | up << 14 | base << 20 | 1u << 31;
    u32 id = W->slot_of[meta];                                  /* the last one of this metatile */
    if (id < f->count && (f->keys[id] == key || (f->lost[meta >> 5] >> (meta & 31) & 1))) return id;
    u32 like = VOX_MAX;
    for (id = 0; id < f->count; id++) {
        if (f->keys[id] == key) { W->slot_of[meta] = (u8)id; return id; }
        if ((f->keys[id] & 0x3FF) == meta && (like == VOX_MAX || ((f->keys[id] ^ key) & 0xFC00) == 0)) like = id;
    }
    if (like < VOX_MAX && id >= VOX_MAX - VOX_KEEP) return like;        /* at another height, but itself */
    if (id == VOX_MAX) {
        f->lost[meta >> 5] |= 1u << (meta & 31);
        return W->slot_of[meta] = (u8)voxel_like(f, key);
    }
    f->keys[id] = key;
    f->count++;
    W->slot_of[meta] = (u8)id;

    u8 *const all = W->px, *const top = W->px + 256;
    if (how) compose(meta, how & VOX_CAP ? COMPOSE_CAP : COMPOSE_SOLID, top);
    compose(meta, how & VOX_CAP ? COMPOSE_BOTTOM : COMPOSE_FLOOR, all);
    u16 *o = f->tiles + (id << 6);
    for (u32 y = 0; y < 8; y++) {
        const u32 deep = (up << 3) + 7 - y;                     /* into it, 8 a tile */
        const u32 slope = how & VOX_FLAT ? 14 : !(how & VOX_TALL) ? 8 + deep * 2 : deep < 16 ? 8 + deep * 3 : 48 + (deep >> 1);
        for (u32 x = 0; x < 8; x++) {
            const u32 at = (y << 5) + (x << 1);
            u32 c = 0, height = base;
            if (how) {
                static const u8 PIXELS[4] = {0, 17, 1, 16};     /* the first with something */
                for (u32 k = 0; k < 4 && !c; k++) c = top[at + PIXELS[k]];
            }
            if (c) {
                height += slope;
                if (height > base + VOX_TOP) height = base + VOX_TOP;
            } else c = all[at + ((x ^ y) & 1)];
            *o++ = (u16)(W->bg_map[c] | height << 8);
        }
    }
    return id;
}

static void build_voxels(struct Fly *f) {
    for (u32 m = 0; m < 1024; m++) W->slot_of[m] = VOX_MAX;
    for (s32 x = 0; x < W->w; x++)
        for (s32 y = W->h - 1; y >= 0; ) {
            const u32 id = *cell(x, y), base = ground_height(x, y);
            u8 *o = f->grid + (y << f->shift) + x;
            if (!id || id > MAX_IDS) {
                const u32 m = meta_at(x, y);
                *o = (u8)voxel_tile(f, m == NO_META ? W->layout->border[0] & 0x3FF : m, 0, 0, base);
                y--;
                continue;
            }
            const struct Facade *g = &W->facades[id];
            const u32 rows = g->height - g->capped;             /* before it repeats */
            u32 before = 99, up = 0;
            while (y >= 0 && *cell(x, y) == id) {
                const u32 m = meta_at(x, y);
                up = 0;
                while (up < rows - 1 && g->meta[up] != m) up++;
                const u32 how = VOX_SOLID | (up == before ? VOX_FLAT : 0) | (rows > 2 ? VOX_TALL : 0);
                *o = (u8)voxel_tile(f, m, how, how & VOX_FLAT ? 0 : up, base);
                before = up;
                o -= 1 << f->shift;
                y--;
            }
            if (g->capped && y >= 0 && !*cell(x, y)) {
                *o = (u8)voxel_tile(f, meta_at(x, y), VOX_CAP | (rows > 2 ? VOX_TALL : 0), up + 1, base);
                y--;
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
static void fly_people(const struct Voxel *v, u8 *order, s32 *depth, s32 *n) {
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

static void fly(void) {
    struct Visit visit, *const v = &visit;
    if (!visit_open(v)) return;
    const struct ObjectEvent *me = player();
    struct Fly f;
    fill32(&f, 0, sizeof f);
    f.shift = W->w > 128 ? 8 : 7;
    f.grid = TAKE(u8, (u32)W->h << f.shift);
    f.tiles = TAKE(u16, VOX_MAX * 64);
    f.keys = TAKE(u32, VOX_MAX);
    if (v->mem + 4096 > v->end) { visit_close(v); return; }     /* for the people's pictures */
    visit_ready(v);
    struct Voxel *const p = (struct Voxel *)(HDR->iwram + VOX_CODE);
    copy32((void *)HDR->iwram, __vox_start, (u32)__vox_end - (u32)__vox_start);
    if (f.shift == 8) *(u32 *)(HDR->iwram + ((u32)voxel_stride - (u32)__vox_start)) ^= 0x780;      /* lsl #7 -> #8 */
#define VOX_FN(type, fn) ((type)(HDR->iwram + ((u32)(fn) - (u32)__vox_start)))
    const VoxelFn draw = VOX_FN(VoxelFn, hot_voxel);
    const VoxelPersonFn person = VOX_FN(VoxelPersonFn, hot_voxel_person);

    build_voxels(&f);
    p->grid = f.grid;
    p->tiles = f.tiles;
    p->w = W->w;
    p->h = W->h;
    p->recip = RECIP;
    for (u32 i = 0; i < 256; i++) {
        p->near[i] = (u8)i;
        p->haze[i] = i >= PAL_BASE && i < PAL_BASE + PAL_MAX ? W->haze[i] : (u8)i;
    }
    for (u32 i = 0; i < 4; i++) {                               /* woods go on as woods */
        const u32 m = W->layout->border[i] & 0x3FF, info = W->meta_info[m];
        const u32 stands = (info & (M_CONTENT | M_WATER)) == M_CONTENT;
        const u32 level = m == (W->layout->border[i ^ 2] & 0x3FF) ? VOX_FLAT : 0;       /* rock */
        p->border[i] = (u8)voxel_tile(&f, m, stands ? VOX_SOLID | level : 0, stands && !level && i < 2, info & M_WATER ? 0 : 4);
    }
    build_sky(SKY_H);

    gather_people(((const u8 *)HDR->avatar)[5] & 15);
    add_person(me->x, me->y, me->graphicsId, me->facing & 15, 0);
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
        p->pace = (3 << 16) / p->eye;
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
        page ^= 1;
        if (!shown) { shown = 1; fade(0); last = SHARED->ticks; SHARED->fresh = 0; }
    }
    visit_dark();
    visit_close(v);
}
