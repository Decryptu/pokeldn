/* Kanto 3D renderer: ARM code copied to IWRAM, so it calls nothing outside this file and
 * kanto3d-spans.s except through pointers in struct Hot. */

#include "kanto3d.h"

/* 2^30 / x for 1 <= x < 2^27, to ten bits. */
__attribute__((noinline)) u32 recip30(const u16 *table, u32 x) {
    s32 s = 0;
    if (x >= 1 << 19) { x >>= 8; s = 8; }
    if (x >= 1 << 15) { x >>= 4; s += 4; }
    if (x >= 1 << 13) { x >>= 2; s += 2; }
    if (x >= 1 << 12) { x >>= 1; s += 1; }
    if (x >= 1 << 11) { x >>= 1; s += 1; }
    while (x < 1024) { x <<= 1; s--; }
    const u32 r = (u32)table[x - 1024] << 4;
    return s >= 0 ? r >> s : r << -s;
}

/* How far across its cell (0..4095) a ray from `p` going `r` (2.14) is after `d`. */
static inline u32 along(s32 d, s32 p, s32 r) { return (u32)(p + ((d >> 4) * r >> 10)) >> 4 & 4095; }
static inline s32 mul14(s32 a, s32 b) { return (a * b) >> 14; }

/* Write the draw command for one wall column whose top is at row `top` (24.8) and `texels` tall, `dv`
 * of them (8.24) a row, nothing from row `end` down. `at` is the column's first byte, `half` 1 for a texture at half size,
 * `shade` goes in the high half. False when no row shows. */
__attribute__((noinline)) int emit(struct Hit *hit, u32 dv, s32 top, u32 texels, s32 end,
                                   const u8 *tex, u8 *at, u32 half, u32 shade) {
    s32 y = (top + 127) >> 8;
    if (y < 0) y = 0;
    s32 n = end - y;
    if (n <= 0) return 0;
    const u32 v = (u32)((y << 8) + 128 - top) * (dv >> 8);
    while (n && v + (u32)(n - 1) * dv >= texels << 24) n--;         /* rounding past the last texel */
    hit->dst = at + y * STRIDE;
    hit->tex = tex;
    hit->v = v >> half;
    hit->dv = dv >> half;
    hit->rows = (u32)n | shade;
    return n;
}

struct Column {
    s32 clip;                       /* rows from here down are hidden */
    s32 floor_top;
    s32 limit;                      /* farther than this everything is hidden */
    u32 zdist, zclip;
    struct Hit *hit, *end;
    u8 *at;                         /* the column's first byte on the page */
    u32 col, gap;
};

/* Add one face to a column. True when nothing behind it can show. */
static __attribute__((noinline)) u32 place(const struct Hot *h, struct Column *c, const struct Face *f) {
    const s32 d = f->d, size = f->size, rows = h->rows;
    if (d >= c->limit) return 1;
    const u32 id = *(const u8 *)(f->key & 0x7FFFFFFF), shape = h->shape[id], height = shape & 15;
    const u32 far = d > FAR_WALL, u = f->u >> 8;
    const u8 *tex = h->tex[id * 2 + far];
    if (!tex) tex = h->bake(id, far);
    const s32 base = (h->horizon << 8) + ((h->eye * size) >> 8);
    const s32 ground = (base + 128) >> 8;
    tex += far ? (u >> 1) * height << 3 : u * height << 4;
    const u32 front = h->front[id], roof = height - front;      /* a building's upper rows lean back */
    const s32 top = base - (s32)front * size;
    const u32 dark = !far && !(f->key >> 31) && !(shape >> 4 & 3) ? PAL_MAX << 16 : 0;
    if (emit(c->hit, ((u32)(d >> 4) * (u32)h->dv_scale) >> 4, top, front << 4, ground < c->clip ? ground : c->clip,
             tex + (roof << (far ? 3 : 4)), c->at, far, dark))
        c->hit++;
    const u32 occ = h->occ[(id << 4) + u];
    if (occ) {
        const u32 up = occ & 127, wall = front << 4;
        u32 over = roof && up > wall ? wall : up, z = (u32)d >> 8;      /* what hides the rest: how high, how far */
        s32 opaque = base - (s32)((over * (u32)size) >> 4);
        if (over != up) {
            const u32 crest = wall + (roof << 3);               /* half as steep as it is deep */
            const s32 high = (h->horizon << 8) + (((h->eye - (s32)(crest << 4)) * f->rsize) >> 8), tall = top - high;
            if (tall > 256) {
                const s32 edge = (top + 127) >> 8;
                if (c->hit != c->end && emit(c->hit, (roof << 4) * recip30(h->recip, (u32)tall) << 2, high, roof << 4,
                                             edge < c->clip ? edge : c->clip, tex, c->at, far, dark))
                    c->hit++;
                if (up + 10 >= height << 4) { over = crest; z = (u32)f->ridge >> 8; opaque = high; }
            }
        }
        opaque = (opaque + 255) >> 8;
        if (opaque < 0) opaque = 0;
        if (c->zdist == 0xFFFF) {
            c->zdist = (u32)d >> 8;
            c->zclip = opaque > rows ? rows : opaque;
        }
        if (occ & OCC_GAP) { c->gap = 1; c->floor_top = h->horizon; }
        if (opaque < c->clip) {
            c->clip = opaque;
            /* the floor still shows over anything lower than the eye, and under a gap */
            if (opaque <= h->horizon && c->floor_top == h->horizon && !c->gap)
                c->floor_top = ground > rows ? rows : ground - 1;    /* a row under the wall's edge */
            if (opaque == 0) return 1;
            const s32 reach = (s32)(z * h->reach[over]);
            if (reach < c->limit) c->limit = reach;
        }
    }
    return c->hit == c->end;
}

static void open_column(const struct Hot *h, struct Column *c, u32 col) {
    c->col = col;
    c->at = h->page + col * 2;
    c->clip = h->rows;
    c->floor_top = h->horizon;
    c->limit = VIEW_DIST;
    c->zdist = 0xFFFF;
    c->zclip = c->gap = 0;
    c->hit = h->hits + col * MAX_HITS;
    c->end = c->hit + MAX_HITS;
}
static void close_column(struct Hot *h, const struct Column *c) {
    const u32 col = c->col;
    struct Columns *const out = h->columns;
    const u32 bytes = (u32)c->hit - (u32)(h->hits + col * MAX_HITS);
    out->nhits[col] = (u8)(bytes * 205 >> 12);                  /* / sizeof(struct Hit), which may not call a helper */
    out->floor_top[col] = (u8)c->floor_top;
    out->sky_end[col] = (u8)(c->clip > h->horizon ? h->horizon : c->clip);
    h->zdist[col] = (u16)c->zdist;
    h->zclip[col] = (u8)c->zclip;
}

__attribute__((noinline)) void cast(struct Hot *h, u32 col, struct Faces *list) {
    const u16 *recip = h->recip;
    const s32 px = h->px, py = h->py;
    const s32 cam = h->cam[col];
    const s32 rx = h->dx - mul14(h->dy, cam);
    const s32 ry = h->dy + mul14(h->dx, cam);
    const u32 ax = rx < 0 ? -rx : rx, ay = ry < 0 ? -ry : ry;
    const s32 ddx = ax < 256 ? 1 << 22 : (s32)recip30(recip, ax);
    const s32 ddy = ay < 256 ? 1 << 22 : (s32)recip30(recip, ay);
    struct Column c;
    struct Ray ray;
    open_column(h, &c, col);
    ray.ddx = ddx;
    ray.ddy = ddy;
    ray.stepx = rx < 0 ? -1 : 1;
    ray.stepy = ry < 0 ? -h->cell_stride : h->cell_stride;
    ray.sx = (s32)(((u64)(u32)(rx < 0 ? px & 0xFFFF : 65536 - (px & 0xFFFF)) * (u32)ddx) >> 16);
    ray.sy = (s32)(((u64)(u32)(ry < 0 ? py & 0xFFFF : 65536 - (py & 0xFFFF)) * (u32)ddy) >> 16);
    ray.cell = h->cells + ((py >> 16) - h->cell_y0) * h->cell_stride + ((px >> 16) - h->cell_x0);
    ray.last = 0;
    ray.shape = h->shape;
    u32 n = 0;
    for (;;) {
        ray.limit = c.limit;
        const u32 id = march(&ray);
        s32 d = ray.dist;
        if (d >= c.limit || id == END_CELL) break;
        const s32 side = d == ray.sy - ddy;                     /* crossed a north-south step */
        const u32 shape = h->shape[id], kind = shape >> 4;
        u32 u;
        if (kind == KIND_BOX) {
            if (shape <= ray.last) continue;
            ray.last = shape;
            u = along(d, side ? px : py, side ? rx : ry);
            if (side ? ry > 0 : rx < 0) u = 4095 - u;
        } else if (kind == KIND_BILLBOARD) {
            ray.last = 0;
            const s32 at = ray.cell - h->cells;                 /* this cell's centre from the viewer */
            const s32 gx = at & (h->cell_stride - 1), gy = at >> h->cell_shift;
            const s32 ox = (((gx + h->cell_x0) << 16) + 32768 - px) >> 4;
            const s32 oy = (((gy + h->cell_y0) << 16) + 32768 - py) >> 4;
            const s32 z = ((ox * h->dx >> 1) + (oy * h->dy >> 1)) >> 13;       /* both under 15 << 12 */
            const s32 lateral = ((oy * h->dx >> 1) - (ox * h->dy >> 1)) >> 13;
            u = (u32)(mul14(z, cam) - lateral + 2048);
            if (u >= 4096u) continue;
            d = z << 4;
        } else {
            ray.last = 0;
            const s32 leave = ray.sx < ray.sy ? ray.sx : ray.sy;
            const s32 mid = kind == KIND_THIN_H ? ray.sy - (ddy >> 1) : ray.sx - (ddx >> 1);
            if (mid < d || mid > leave) continue;
            d = mid;
            u = along(d, kind == KIND_THIN_H ? px : py, kind == KIND_THIN_H ? rx : ry);
        }
        if (d < 6000) d = 6000;     /* never nearer than the walking margin */
        struct Face spare, *f = list && n < MAX_FACES ? &list->face[n] : &spare;
        n++;
        f->key = (u32)ray.cell | (u32)side << 31;
        f->d = d;
        f->size = (h->scale * (s32)recip30(recip, (u32)d)) >> 6;
        f->u = u;
        const u32 deep = h->deep[*ray.cell];
        if (deep) {                                             /* half its depth farther in, the other way for want of a width */
            s32 in = (s32)(deep * (u32)(side ? ddy : ddx)) >> 1;
            if (in > (s32)deep << 16) in = (s32)deep << 16;
            f->ridge = d + in;
            f->rsize = (h->scale * (s32)recip30(recip, (u32)(d + in))) >> 6;
        }
        if (place(h, &c, f)) break;
    }
    if (list) list->n = n <= MAX_FACES ? n : TOO_MANY;
    close_column(h, &c);
}

/* The column halfway between two others (its faces go to `out` if anyone wants them), from their faces when they agree, else by its own ray. */
static __attribute__((noinline)) void between(struct Hot *h, u32 col, const struct Faces *a, const struct Faces *b,
                                              struct Faces *out) {
    if (a->n != TOO_MANY && b->n != TOO_MANY) {
        struct Column c;
        open_column(h, &c, col);
        const u32 n = a->n < b->n ? a->n : b->n;
        u32 i = 0, done = 0;
        while (i < n) {
            const struct Face *p = &a->face[i], *q = &b->face[i];
            if (p->key != q->key) break;
            struct Face spare, *f = out ? &out->face[i] : &spare;
            i++;
            f->key = p->key;
            f->d = (p->d + q->d) >> 1;
            f->size = (p->size + q->size) >> 1;
            f->u = (p->u + q->u) >> 1;
            f->ridge = (p->ridge + q->ridge) >> 1;
            f->rsize = (p->rsize + q->rsize) >> 1;
            if ((done = place(h, &c, f))) break;
        }
        if (done || (i == n && a->n == b->n)) {
            if (out) out->n = i;
            close_column(h, &c);
            return;
        }
    }
    cast(h, col, out);
}

/* The columns within `half` of `col`, from the ones at both ends. */
__attribute__((minsize, noinline)) void fill(struct Hot *h, u32 col, u32 half, const struct Faces *a,
                                                    const struct Faces *b, struct Faces *mid) {
    between(h, col, a, b, half > 1 ? mid : 0);
    half >>= 1;
    if (!half) return;
    fill(h, col - half, half, a, mid, mid + 1);
    fill(h, col + half, half, mid, b, mid + 1);
}

/* The floor renderer lives apart, in the second borrowed block. */
__attribute__((section(".floor"), minsize))
void hot_floor(struct Hot *h) {
    u8 lo[MAX_ROWS + 1], hi[MAX_ROWS + 1];
    const s32 rows = h->rows, horizon = h->horizon;
    for (s32 y = horizon; y <= rows; y++) { lo[y] = COLS; hi[y] = 0; }
    for (s32 c = 0; c < COLS; c++) {
        const u32 y = h->columns->floor_top[c];
        if (c < lo[y]) lo[y] = (u8)c;
        hi[y] = (u8)c;
    }
    const s32 rx = h->dx - mul14(h->dy, h->cam[0]);
    const s32 ry = h->dy + mul14(h->dx, h->cam[0]);
    /* cam's step from one column to the next, 2.14 with ten more bits */
    const s32 camstep = ((s32)h->cam[COLS - 1] - h->cam[0]) << 10;
    s32 left = COLS, right = 0;
    u8 *dst = h->page + horizon * STRIDE;
    const s32 u0 = h->px >> 5, v0 = h->py >> 5;

    for (s32 y = horizon; y < rows; y++, dst += STRIDE) {
        if (lo[y] < left) left = lo[y];
        if (hi[y] > right) right = hi[y];
        if (left > right) continue;
        left &= ~1;
        const s32 i = y - horizon;
        const u32 count = (u32)(right - left + 1);
        if ((u32)i < h->far_rows) {
            u16 *d = (u16 *)(dst + left * 2);
            for (u32 k = 0; k < count; k++) *d++ = (u16)h->haze_colour;
            continue;
        }
        const s32 dist = (s32)(h->row_dist[i] >> 8) * h->eye;
        const s32 dstep = (s32)(((s64)dist * camstep) >> 24);           /* 16.16 at column COLS-1 */
        /* 1/119 as 8813 / 2^20; keep 11+16 fraction bits until the end */
        const s32 su = -(s32)(((s64)dstep * h->dy * 8813) >> 39);
        const s32 sv = (s32)(((s64)dstep * h->dx * 8813) >> 39);
        const s32 u = u0 + (s32)(((s64)dist * rx) >> 19) + su * left;
        const s32 v = v0 + (s32)(((s64)dist * ry) >> 19) + sv * left;
        const u32 uv = ((u32)v << 16) | ((u32)u & 0xFFFF);
        const u32 duv = ((u32)sv << 16) + (u32)su;
        if (dist > FAR_FLOOR)
            floor_far_span(dst + left * 2, h->floor_far, h->window, uv, duv, count);
        else if (dist < WIDE_FLOOR)
            floor_wide_span(dst + left * 2, h->floor_near, h->window, uv, duv << 1, (count + 1) >> 1);
        else
            floor_near_span(dst + left * 2, h->floor_near, h->window, uv, duv, count);
    }
}

/* Draw a metatile (its eight entries at `e`) into 256 bytes, one palette index a pixel, 0 where
 * nothing is. `ground` is the set of tiles that count as ground. */
__attribute__((section(".floor"), minsize))
void hot_compose(const u16 *e, u32 mode, const u32 *ground, u8 *out) {
    for (u32 q = 0; q < 4; q++) {
        u8 *o = out + ((q & 1) << 3) + ((q >> 1) << 7);
        const u32 bottom = e[q], top = e[q + 4], b = bottom & 0x3FF, t = top & 0x3FF;
        const u32 *bt = (const u32 *)(b < 512 ? TILES_LOW + b * 32 : TILES_HIGH + (b - 512) * 32);
        const u32 *tt = (const u32 *)(t < 512 ? TILES_LOW + t * 32 : TILES_HIGH + (t - 512) * 32);
        const u32 bp = (bottom >> 12) << 4, tp = (top >> 12) << 4;
        const u32 bflip = bottom & 0x800 ? 7 : 0, tflip = top & 0x800 ? 7 : 0;
        const u32 bmirror = bottom & 0x400 ? 28 : 0, tmirror = top & 0x400 ? 28 : 0;
        const u32 show_bottom = mode == COMPOSE_SOLID ? !((ground[b >> 5] >> (b & 31)) & 1) : mode != COMPOSE_CAP;
        for (u32 y = 0; y < 8; y++, o += 16) {
            const u32 under = show_bottom ? bt[y ^ bflip] : 0;
            const u32 over = mode != COMPOSE_BOTTOM ? tt[y ^ tflip] : 0;
            for (u32 x = 0; x < 8; x++) {
                const u32 bx = under >> (x * 4 ^ bmirror) & 15, tx = over >> (x * 4 ^ tmirror) & 15;
                o[x] = (u8)(tx ? tx | tp : bx ? bx | bp : 0);
            }
        }
    }
}
