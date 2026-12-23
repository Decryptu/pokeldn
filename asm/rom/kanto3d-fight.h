/* Kanto 3D, battles: the game's own, fought where the player stands. Included by kanto3d.c.
 *
 * The engine fills video memory and leaves 18 KiB of heap, so nothing is cast during a battle. The place is drawn
 * once, on the way out of first person: a picture of 288x112 pixels, a pixel a ray, with the horizon and the eye where the
 * battle's sprites have them (what stands on the row FAR_FOOT is 3.2 tiles away). It becomes 504 tiles in three
 * palettes, which is what the battle's own scenery has [battle_bg.c, LoadBattleTerrainGfx], and is kept in the ROM's tail
 * (swi 0x48): menus wipe video memory, and the scenery is loaded again after each and after some moves. The battle's
 * tile map tells whose scenery is there.
 *
 * The camera then moves for real: under a camera that goes sideways and turns to keep something in its middle, a row of floor
 * shifts by what is linear in how far it is under the horizon, and so does what stands on it. HBlank DMA gives each
 * scanline of BG3 its shift, and the fighters go with the row their feet are on. What is farther than anything was
 * cleared away moves as one. During moves the camera is back in the middle, where every pixel is the game's.
 */

#define SHOT_BLOCK  0xF70           /* of the ROM: five, up to the roaming Pokemon's */
#define SHOT        ((const struct Shot *)0x08F70000)
#define SHOT_MAGIC  0x544F4853
#define SHOT_LEFT   3               /* of them left of the screen */
#define SHOT_ROWS   (SHOT_H * 8)
#define SHOT_HORIZON 35
#define SHOT_FOCAL  171             /* first person's */
#define FAR_FOOT    70              /* the rows the fighters' feet are on */
#define NEAR_FOOT   111
#define PIVOT       (56 + SHOT_HORIZON)     /* the row that stays put */
#define BACKDROP    (25 + SHOT_HORIZON)     /* from here up nothing shears: 4.5 tiles away */
#define CLEARED     (9 << 15)       /* nothing stands nearer */
#define SKY_ROWS    40              /* how much of the sky first person has over its horizon */
#define SHOT_PAGE   0x06009E00      /* PAGE1 and GAME_PAL, up to TILES_HIGH and over its start, */
#define SHOT_OVER   (0x0600A000 - 0x200 + SHOT_ROWS * STRIDE - TILES_HIGH)      /* this much of it */
#define FIGHT_PAL   2               /* the scenery's: 2, 3 and 4 */
#define PLTT        (*(const volatile u32 *)0x08F40060)     /* gPlttBufferUnfaded; gPlttBufferFaded is 1 KiB on [palette.c] */

struct Shot {
    u8 tiles[SHOT_W * SHOT_H * 32];     /* by columns */
    u32 magic, map;                     /* where it was taken */
    u16 pal[SHOT_SHADES * 16];
    u8 which[SHOT_W * SHOT_H + 8];      /* the palette of each */
};

/* What shoot() works in: the end of the textures' room. */
struct Darkroom {
    u8 page[4096];                      /* of the ROM, being filled; first the counts and errors below */
    u32 over[SHOT_OVER / 4];
    u16 pal[SHOT_SHADES * 16];
    u8 ink[SHOT_SHADES][256];           /* our colours -> theirs */
    u8 which[SHOT_W * SHOT_H + 8];
};
typedef char counts_fit[sizeof(struct Counts) <= 4096 ? 1 : -1];
typedef char shot_fits[sizeof(struct Shot) <= 5 * 4096 ? 1 : -1];

static void write_block(u32 block, const void *from) {          /* 4 KiB of EWRAM into the ROM [docs/frlg_rom.md, swi 0x48] */
    register u32 r0 __asm__("r0") = 0xFA000 + block, r1 __asm__("r1") = (u32)from;
    __asm__ volatile("swi 0x48" : "+r"(r0), "+r"(r1) : : "r2", "r3", "memory", "cc");
}

/* ---- the picture --------------------------------------------------------------------------- */

/* Does a scene come to a battle? Its script moves people about and cannot be read through, but the scripts of a place are in
 * a row, and the two that start one stand out: trainerbattle_no_intro or _earlyrival, and setwildbattle with nothing held.
 * Wrong now and then, which costs a picture nobody sees. */
__attribute__((minsize, noinline)) static int fight_waits(const u8 *p, u32 most) {
    if (!in_rom(p)) return 0;
    for (; most--; p++) {
        const u32 id = read16(p + 2) - 1;
        if (p[0] == 0x5C && (p[1] == 3 || p[1] == 9) && id < 742 && p[9] == 8) return 1;
        if (p[0] == 0xB6 && read16(p + 1) - 1 < 411 && p[3] - 1u < 100 && !read16(p + 4)) return 1;
    }
    return 0;
}

/* How many half tiles are free that way, two tiles wide: up to `most`. With `who`, nobody is there either, nor any
 * land if the player is on the water. */
__attribute__((minsize, noinline)) static s32 fight_free(s32 x, s32 y, u32 angle, s32 from, s32 most, int who) {
    const s32 c = sin14(angle + 0x4000), s = sin14(angle);
    s32 room = 0;
    for (s32 z = from; room < most; z++, room++)
        for (s32 k = -1; k <= 1; k++) {
            const s32 tx = (x + (c * z - s * k * 2) * 2) >> 16, ty = (y + (s * z + c * k * 2) * 2) >> 16;
            if ((u32)tx >= (u32)W->w || (u32)ty >= (u32)W->h || *cell(tx, ty) || nothing(tx, ty)
                || (who && (someone_at(tx, ty) || (W->surfing && !(info_at(tx, ty) & M_WATER))))) return room;
        }
    return room;
}

/* Of eight ways to look, the one with the most room, the nearest to `angle` among equals. A room is small: what is
 * free behind the player counts, for the picture is taken from there [fight_back]. */
#define ROOM        10              /* half tiles, from the first */
__attribute__((minsize, noinline)) static u32 fight_way(s32 x, s32 y, u32 angle) {
    static const s8 TURN[8] = {0, 1, -1, 2, -2, 3, -3, 4};
    u32 best = angle;
    s32 most = -1;
    for (u32 i = 0; i < 8; i++) {
        const u32 a = (angle + (u32)(TURN[i] * 0x2000)) & 0xFFFF;
        s32 room = fight_free(x, y, a, 2, ROOM, 1);
        if (W->indoor && room < ROOM) room += fight_free(x, y, a + 0x8000, 1, ROOM - room, 0);
        if (room > most + (i ? 1 : 0)) { most = room; best = a; }
    }
    return best;
}

/* Away from a wall that is too near, or it would be cleared away and what is behind it seen. */
__attribute__((minsize, noinline)) static void fight_back(struct Hot *h, u32 angle) {
    if (!W->indoor) return;
    const s32 less = ROOM - fight_free(h->px, h->py, angle, 2, ROOM, 0);
    const s32 back = less > 0 ? fight_free(h->px, h->py, angle + 0x8000, 1, less, 0) : 0;
    h->px -= sin14(angle + 0x4000) * back * 2;
    h->py -= sin14(angle) * back * 2;
}

/* Nothing stands between the viewer and the backdrop, and nobody within eight tiles: they would be right behind a fighter. */
__attribute__((minsize, noinline)) static void fight_clear(struct Hot *h) {
    const s32 cx = h->px >> 16, cy = h->py >> 16;
    u32 any = 0;
    for (s32 y = cy - 6; y <= cy + 6; y++) for (s32 x = cx - 6; x <= cx + 6; x++) {
        if ((u32)x >= (u32)W->w || (u32)y >= (u32)W->h) continue;
        const s32 ox = ((x << 16) + 32768 - h->px) >> 8, oy = ((y << 16) + 32768 - h->py) >> 8;
        const s32 z = (ox * h->dx + oy * h->dy) >> 6;
        s32 side = (oy * h->dx - ox * h->dy) >> 6;
        if (side < 0) side = -side;
        if (z < -65536 || z > CLEARED || side > z + (3 << 15)) continue;
        if (z < 7 << 14) W->mini[y * W->w + x] &= 0x8F;         /* a tuft right before the eyes */
        if (!*cell(x, y) || *cell(x, y) == END_CELL) continue;
        *cell(x, y) = 0;
        any = 1;
    }
    for (s32 i = 0; i < W->npeople; i++) {
        struct Person *const p = &W->people[i];
        const s32 ox = (p->x - h->px) >> 8, oy = (p->y - h->py) >> 8;
        if (ox > -2048 && ox < 2048 && oy > -2048 && oy < 2048) p->x = -(100 << 16);
    }
    if (any) slide_window(h, cx, cy, -1000, -1000);
}

/* The room for it: whatever textures there are go. 0 if that leaves too little for new ones. */
__attribute__((minsize, noinline)) static struct Darkroom *fight_room(struct Visit *v) {
    struct Darkroom *const d = (struct Darkroom *)(((u32)v->end - sizeof *d) & ~3u);
    if ((u8 *)d < W->arena + 12 * 1024) return 0;
    for (u32 lap = 0; lap < 2; lap++) {
        const u8 *at = lap ? W->arena : W->arena_next, *const end = lap ? W->arena_at : W->arena_lap;
        while (at < end) {
            const u32 *old = (const u32 *)at;
            *(const u8 **)old[0] = 0;
            at += old[1];
        }
    }
    v->mem = W->arena;
    v->end = (u8 *)d;
    visit_ready(v);
    return d;
}

/* The camera for 120 columns, `pitch` 256ths of a pixel each, the first at pixel `from` of the picture. */
static void fight_lens(struct Hot *h, s16 *cam, s32 from, s32 pitch) {
    const s32 first = from * 256 + (pitch >> 1) - SHOT_W * 4 * 256;
    for (s32 i = 0; i <= COLS; i++) cam[i] = (s16)((first + i * pitch) * 64 / SHOT_FOCAL);     /* 2.14 */
    h->centre = -first * 256 / pitch;
    h->aspect = 65536 / pitch;
}

/* The shade a fighter stands in. */
__attribute__((minsize)) static void fight_shade(u8 *page, s32 from, s32 pitch) {
    static const u8 AT[2][4] = {{176 + SHOT_LEFT * 8, FAR_FOOT, 31, 5}, {72 + SHOT_LEFT * 8, NEAR_FOOT - 3, 46, 8}};
    for (u32 k = 0; k < 2; k++) for (s32 y = -AT[k][3]; y <= AT[k][3]; y++) {
        const s32 row = AT[k][1] + y, rx = AT[k][2], ry = AT[k][3];
        if (row >= SHOT_ROWS) break;
        u8 *o = page + row * STRIDE;
        for (s32 i = 0; i < COLS; i++, o += 2) {
            const s32 x = from + (i * pitch >> 8) - AT[k][0];
            if (x < -rx || x > rx || x * x * ry * ry + y * y * rx * rx > rx * rx * ry * ry) continue;
            const u32 c = W->dark[*o];
            if (c) *o = (u8)c;
        }
    }
}

/* One look through that lens, onto SHOT_PAGE. */
__attribute__((minsize, noinline)) static void fight_look(struct Hot *h, struct Decor *decor, struct Darkroom *d, u32 angle, s32 from, s32 pitch) {
    const HotFn floor_ = (HotFn)(HDR->iwram2 + ((u32)hot_floor - (u32)__floor_start));
    fight_lens(h, (s16 *)h->cam, from, pitch);
    cast_all(h);                                                /* bakes, from TILES_HIGH too */
    for (u32 i = 1; i < PLANTS; i++) if (W->plant[i] && !decor->plant[i].tex) plant_picture(decor, i);
    copy32(d->over, (void *)TILES_HIGH, SHOT_OVER);
    u32 at = ((angle * 1280 >> 16) + (u32)from) % SKY_W << 8;
    for (u32 i = 0; i < COLS; i++, at += (u32)pitch) {
        if (at >= SKY_W << 8) at -= SKY_W << 8;
        const u8 *in = SKY + (SKY_ROWS - SHOT_HORIZON) * SKY_W + (at >> 8);
        u8 *o = h->page + i * 2;
        for (u32 y = 0; y < SHOT_HORIZON; y++, in += SKY_W, o += STRIDE) *o = *in;
    }
    floor_(h);
    ((ColumnsFn)DRAW(draw_columns))(h->hits, h->columns->nhits, COLS, MAX_HITS * sizeof(struct Hit));
    draw_people(h, decor);
    fight_shade(h->page, from, pitch);
}

/* Three palettes, and which each tile has: from a look at all of it at once, 2.4 pixels a column. */
#define MIX(fn)     (IWRAM3 + ((u32)(fn) - (u32)__mix_start))
__attribute__((minsize, noinline)) static void fight_palettes(const u8 *page, struct Darkroom *d) {
    struct Counts *const n = (struct Counts *)(void *)d->page;
    dma_copy(IWRAM3, __mix_start, __mix_end);
    u8 *which = d->which;
    for (u32 col = 0; col < SHOT_W; col++) for (u32 r = 0; r < SHOT_H; r++) *which++ = r < 4 ? 0 : r < 8 ? 1 : 2;
    for (u32 round = 0; round < 3; round++) {
        fill32(n->seen, 0, sizeof n->seen);
        ((void (*)(const u8 *, u8 *, struct Counts *, u32))MIX(mix_sort))(page, d->which, n, round);
        for (u32 k = 0; k < SHOT_SHADES; k++)
            ((void (*)(const u16 *, const u16 *, u16 *, u16 *, u8 *))MIX(mix_pick))(W->pal, n->seen[k], n->off[k], d->pal + k * 16, d->ink[k]);
        for (u32 k = 0; k < SHOT_SHADES; k++) for (u32 i = 1; i < 16; i++) {    /* each is the mean of those it stands for */
            u32 many = 0, r = 0, g = 0, b = 0;
            if (round == 2) for (u32 c = 1; c < 256; c++) if (d->ink[k][c] == i && n->seen[k][c]) {
                const u32 rgb = W->pal[c], m = n->seen[k][c];
                many += m;
                r += (rgb & 31) * m;
                g += (rgb >> 5 & 31) * m;
                b += (rgb >> 10 & 31) * m;
            }
            if (many) d->pal[k * 16 + i] = (u16)((r + many / 2) / many | (g + many / 2) / many << 5 | (b + many / 2) / many << 10);
        }
    }
    dma_copy(IWRAM3, __extra_start, __extra_end);
}

/* Fifteen columns of tiles off the page, on to where the last ones ended. */
__attribute__((noinline)) static void fight_develop(const u8 *page, struct Darkroom *d, u32 *tile) {
    for (u32 col = 0; col < COLS / 8 && *tile < SHOT_W * SHOT_H; col++)
        for (u32 row = 0; row < SHOT_H; row++, ++*tile) {
            const u8 *const ink = d->ink[d->which[*tile]], *at = page + row * 8 * STRIDE + col * 16;
            u32 *o = (u32 *)(void *)(d->page + (*tile * 32 & 4095));
            for (u32 y = 0; y < 8; y++, at += STRIDE) {
                u32 v = 0;
                for (s32 x = 14; x >= 0; x -= 2) v = v << 4 | ink[at[x]];
                *o++ = v;
            }
            if ((*tile & 127) == 127) write_block(SHOT_BLOCK + (*tile >> 7), d->page);
        }
}

/* The place as it is seen from here, for the battle about to start. True when the ROM has it. */
__attribute__((minsize, noinline)) static int shoot(struct Visit *v, struct Hot *h, struct Decor *decor, u32 *row_dist, u32 angle) {
    VIEW->fight = 0;
    hud_show(0);
    visit_wait();
    if (h->page == (u8 *)PAGE1) {                               /* PAGE0 is the one that stays on screen */
        copy32((void *)PAGE0, (void *)PAGE1, 80 * STRIDE);
        SHARED->dispcnt &= (u16)~0x10;
        SHARED->flip = 1;
        visit_wait();
    }
    fight_back(h, angle);
    fight_clear(h);
    struct Darkroom *const d = fight_room(v);
    if (!d) return 0;
    h->page = (u8 *)SHOT_PAGE;
    h->rows = SHOT_ROWS;
    h->horizon = SHOT_HORIZON;
    h->scale = SHOT_FOCAL;
    h->eye = 168;
    h->dv_scale = 1048576 / SHOT_FOCAL;
    h->far_rows = 0;
    for (u32 i = 0; i < SHOT_ROWS - SHOT_HORIZON; i++) {
        row_dist[i] = ((u32)SHOT_FOCAL << 17) / (2 * i + 1);
        if ((row_dist[i] >> 8) * 168 > 15u << 16) h->far_rows = i + 1;
    }
    u32 tile = 0;
    fight_look(h, decor, d, angle, 0, SHOT_W * 8 * 256 / COLS);
    fight_palettes(h->page, d);
    copy32((void *)TILES_HIGH, d->over, SHOT_OVER);
    for (s32 from = 0; from < SHOT_W * 8; from += COLS) {
        fight_look(h, decor, d, angle, from, 256);
        fight_develop(h->page, d, &tile);
        copy32((void *)TILES_HIGH, d->over, SHOT_OVER);
    }
    struct Shot *const s = (struct Shot *)(void *)(d->page - 3 * 4096);     /* the last of its tiles are in the fourth block */
    s->magic = SHOT_MAGIC;
    s->map = *(const u16 *)(save1() + 4);
    copy32(s->pal, d->pal, sizeof s->pal);
    u8 *const which = s->which;
    const u32 here = 4096u - (u32)(which - d->page);            /* what fits of them */
    copy32(which, d->which, here);
    write_block(SHOT_BLOCK + 3, d->page);
    copy32(d->page, d->which + here, sizeof d->which - here);
    write_block(SHOT_BLOCK + 4, d->page);
    /* nothing writes a ROM on a plain emulator: then battles are as they were */
    for (u32 i = 0; i < SHOT_SHADES * 16; i++) if ((i & 15) && SHOT->pal[i] != d->pal[i]) return 0;
    if (SHOT->magic != SHOT_MAGIC) return 0;
    VIEW->fight = FIGHT_READY;
    return 1;
}

/* ---- the battle ---------------------------------------------------------------------------- */

/* In gLink, like the renderer: the cable driver's, which no battle against the game wakes. */
struct Fight {
    u32 magic;
    u32 theirs, ours;               /* what the tile map adds up to with the game's scenery, and with this */
    s32 amount;                     /* 0..64: how much the camera sways */
    u32 clock;
    s32 lean;                       /* 0..64, down towards one's own Pokemon to choose a move */
    u32 which;                      /* the table on screen */
    u32 tint;                       /* what a move makes of black, and of white << 16 */
    u32 intro, ready;               /* the slide; the other table is, for the next frame */
    s32 step, drop;                 /* what it was made for */
    s32 was_step, was_drop;
    u32 was_scroll, same;
    u32 lines[2][161];              /* BG3HOFS | BG3VOFS << 16 */
};
#define F           ((struct Fight *)HDR->iwram)
#define FIGHT_MAGIC 0x54484746
#define BATTLE_MAP  0x0600D000
typedef char fight_fits[sizeof(struct Fight) <= 4096 ? 1 : -1];

static u32 fight_sum(void) {
    const u16 *const m = (const u16 *)BATTLE_MAP;
    u32 s = 1;
    for (u32 i = 0; i < 2048; i += 37) s = s * 33 + m[i];
    return s;
}

/* This place's tiles, map and colours over the game's. */
__attribute__((minsize)) static void fight_dress(void) {
    volatile u16 *const m = (volatile u16 *)BATTLE_MAP;
    fast_copy((void *)0x06008000, SHOT->tiles, sizeof SHOT->tiles);
    for (u32 y = 0; y < 32; y++) for (u32 x = 0; x < 64; x++) {
        s32 c = (s32)(x < 50 ? x : x - 64) + SHOT_LEFT;
        u32 flip = 0;
        if (c < 0) { c = -1 - c; flip = 0x400; }                /* past its edges it is its own mirror */
        if (c >= SHOT_W) { c = 2 * SHOT_W - 1 - c; flip = 0x400; }
        const u32 t = (u32)c * SHOT_H + (y < SHOT_H ? y : y < 24 ? SHOT_H - 1u : 0);
        m[(x & 32) * 32 + y * 32 + (x & 31)] = (u16)(t | flip | (u32)(SHOT->which[t] + FIGHT_PAL) << 12);
    }
    u16 *const pal = (u16 *)PLTT + FIGHT_PAL * 16;
    for (u32 i = 0; i < SHOT_SHADES * 16; i++) BG_PAL[FIGHT_PAL * 16 + i] = pal[i] = pal[i + 512] = i == 16 ? 0x7FFF : SHOT->pal[i];
}

/* While the scenery slides in the opponent does so with it, and tells how far that is: -240 to 0. */
static s32 fight_slide(void) {
    for (u32 i = 0; i < 128; i++) {
        const u32 a0 = OAM[i * 4], a1 = OAM[i * 4 + 1];
        if (a0 >> 14 || a1 >> 14 != 3 || (a0 & 0x300) == 0x200 || (OAM[i * 4 + 2] >> 10 & 3) != 2) continue;
        s32 x = (s32)(a1 << 23) >> 23, y = (s32)(a0 << 24) >> 24;
        if ((a0 & 0x300) == 0x300) { x += 32; y += 32; }
        if (y > 40 || x > 144) continue;
        return x - 144;
    }
    return -240;
}

/* The fighters on their rows. `step` is how far a row shifts more than the one above it, 24.8; `drop` how much farther down. */
static void fight_sprites(s32 step, s32 drop) {
    static const u8 WIDE[16] = {8, 16, 32, 64, 16, 32, 32, 64, 8, 8, 16, 32};
    for (u32 i = 0; i < 128; i++) {
        volatile u16 *const o = OAM + i * 4;
        const u32 a0 = o[0];
        if ((a0 & 255) == 160 || (a0 & 0x300) == 0x200 || (o[2] >> 10 & 3) < 2) continue;  /* unused [gDummyOamData]; boxes and balls are on the lens */
        const u32 a1 = o[1];
        const s32 x = (s32)(a1 << 23) >> 23, half = WIDE[(a0 >> 14) * 4 + (a1 >> 14)] >> ((a0 & 0x300) != 0x300);
        const s32 row = x + half < 124 ? NEAR_FOOT : FAR_FOOT;
        o[1] = (u16)((a1 & 0xFE00) | ((u32)(x + ((PIVOT - row) * step >> 8)) & 511));
        o[0] = (u16)((a0 & 0xFF00) | ((a0 + (u32)((row - SHOT_HORIZON) * drop >> 8)) & 255));
    }
}

/* What moves do to the scenery's colours they do to palettes 1 to 3 [GetBattlePalettesMask]. The third of ours follows: the
 * first colours of the other two are never seen, and were black and white. */
static void fight_tint(void) {
    const u32 black = BG_PAL[FIGHT_PAL * 16], white = BG_PAL[FIGHT_PAL * 16 + 16], tint = black | white << 16;
    if (F->tint == tint) return;                                /* the game's own copy has it already */
    F->tint = tint;
    u16 *const pal = (u16 *)PLTT + 512 + FIGHT_PAL * 16 + 32;
    for (u32 i = 1; i < 16; i++) {
        const u32 c = SHOT->pal[32 + i];
        u32 to = 0;
        for (u32 k = 0; k < 15; k += 5) {
            const s32 low = (s32)(black >> k & 31), high = (s32)(white >> k & 31);
            to |= (u32)(low + ((high - low) * (s32)(c >> k & 31) * 33 + 512) / 1024) << k;
        }
        BG_PAL[FIGHT_PAL * 16 + 32 + i] = pal[i] = (u16)to;
    }
}

/* Every line's shift, for the next frame. */
static void fight_aim(struct Fight *f, s32 step, s32 drop) {
    const u32 scroll = GAME_REGS[0x1C / 2] | (u32)GAME_REGS[0x1E / 2] << 16;     /* moves shake it */
    f->step = step;
    f->drop = drop;
    if (f->same == 2 && f->was_step == step && f->was_drop == drop && f->was_scroll == scroll) return;
    f->same = f->was_step == step && f->was_drop == drop && f->was_scroll == scroll ? f->same + 1 : 0;     /* there are two tables */
    f->was_step = step;
    f->was_drop = drop;
    f->was_scroll = scroll;
    u32 *line = f->lines[f->which ^ 1];
    const s32 hx = (s32)(scroll & 0xFFFF), hy = (s32)(scroll >> 16), less = 256 - 65536 / (256 + drop);
    s32 at = (hx << 8) - (PIVOT - BACKDROP) * step, back = 0;   /* 24.8; how far a line is above itself in the picture */
    const u32 still = ((u32)(at >> 8) & 511) | (u32)(hy & 511) << 16;
    for (u32 y = 0; y < SHOT_HORIZON; y++) *line++ = still;
    const s32 pace = step * (256 - less) >> 8;
    for (s32 y = SHOT_HORIZON; y < SHOT_ROWS; y++) {
        *line++ = ((u32)(at >> 8) & 511) | ((u32)(hy - (back >> 8)) & 511) << 16;
        back += less;
        if (y - (back >> 8) >= BACKDROP) at += pace;
    }
}

static __attribute__((noinline)) void fight_camera(void) {
    struct Fight *const f = F;
    const int taken = REG_DMA0CNT_H >> 15;                      /* a move's effect on scanlines, or the slide */
    if (!taken) f->intro = 0;
    else if (!f->intro) { f->amount = f->lean = f->step = f->drop = f->ready = 0; return; }
    if (f->ready) {                                             /* before the beam is back at the top */
        REG_DMA0CNT_H = 0;
        f->which ^= 1;
        const u32 *const line = f->lines[f->which];
        const u32 beam = REG_VCOUNT, at = beam < 159 ? beam : 0;
        REG32(0x1C) = line[at];
        REG32(0xB0) = (u32)(line + at + 1);
        REG32(0xB4) = 0x0400001C;
        REG32(0xB8) = 0xA6400001;                               /* HBlank, repeat, 32 bits, the same target */
        VIEW->live = LIVE_FIGHT;
    }
    const s32 slide = f->intro ? fight_slide() : 0;
    if (f->ready && !f->intro && (f->step | f->drop)) fight_sprites(f->step, f->drop);
    f->ready = 1;
    const u32 menu = GAME_REGS[0x12 / 2];                       /* 160: what to do; 320: which move [battle_controller_player.c] */
    const int asked = !f->intro && (menu == 160 || menu == 320);
    if (asked) { if (f->amount < 64) f->amount++; f->clock++; }
    else f->amount = f->amount > 5 ? f->amount - 5 : 0;
    if (!f->amount) f->clock = 0;
    const s32 low = asked ? (menu == 320 ? 64 : 24) : 0;
    if (f->lean < low) f->lean += 2;
    else if (f->lean > low) { f->lean -= asked ? 2 : 6; if (f->lean < low) f->lean = low; }
    /* a row's shift grows by `step` a row, and is 0 on PIVOT */
    s32 step = (sin14(f->clock * 200 & 0xFFFF) * f->amount >> 14) * 80 / 64;
    if (f->intro) step = slide < -2 ? (slide + 2) * 256 / (PIVOT - FAR_FOOT) : 0;
    fight_aim(f, step, f->lean / 4);
}

/* CB2_OverworldBasic, which runs the change to a battle, is right before CB2_Overworld. */
static int in_field(void) { return HDR->cb2_overworld - ((const volatile u32 *)HDR->gmain)[1] < 0x40; }

/* Each VBlank outside the field with a picture ready, after the game's own. */
static __attribute__((noinline)) void fight_vblank(u32 idle) {
    struct Fight *const f = F;
    VIEW->live = 0;                                             /* the hook has stopped it */
    if (VIEW->fight == FIGHT_READY) {
        if (!idle || !(((const volatile u8 *)HDR->gmain)[0x439] & 2)) return;       /* gMain.inBattle: its scenery is there */
        fill32(f, 0, sizeof *f);
        f->magic = FIGHT_MAGIC;
        f->theirs = fight_sum();
        f->intro = 1;
        VIEW->fight = FIGHT_ON;
    }
    if (f->magic != FIGHT_MAGIC) return;
    const u32 sum = fight_sum();
    if (sum == f->theirs) {
        if (!idle) return;                                      /* its colours come last */
        fight_dress();
        f->tint = 0x7FFF0000;
        f->ours = fight_sum();
    } else if (sum != f->ours) { f->ready = 0; return; }        /* a move's own scenery, a menu */
    fight_tint();                                               /* first: the beam is on its way back */
    fight_camera();
}

/* Back in the field. */
static void fight_over(void) {
    if (VIEW->fight == FIGHT_ON) {
        VIEW->live = 0;
        fill32(F, 0, sizeof(struct Fight));
        if (AUTO->phase == AUTO_BACK) { VIEW->veil = VEIL_BLACK; VIEW->wait = 0; }    /* not seen in 2D on the way */
        VIEW->fight = 0;
    } else if (!AUTO->phase) VIEW->fight = 0;                   /* it never came to one */
}
