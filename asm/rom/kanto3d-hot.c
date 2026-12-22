/* Kanto 3D renderer: ARM code copied to IWRAM, so it calls nothing outside this file and
 * kanto3d-spans.s except through pointers in struct Hot. */

#include "kanto3d.h"

/* 2^30 / x for 1 <= x < 2^27, to ten bits. */
static inline __attribute__((always_inline)) u32 reciprocal(const u16 *table, u32 x) {
    s32 s = 0;
    if (x >= 1 << 15) { x >>= 5; s = 5; }
    while (x >= 1 << 11) { x >>= 1; s++; }
    while (x < 1024) { x <<= 1; s--; }
    const u32 r = (u32)table[x - 1024] << 4;
    return s >= 0 ? r >> s : r << -s;
}
__attribute__((section(".roof"), noinline)) u32 recip30(const u16 *table, u32 x) { return reciprocal(table, x); }
/* .roof is not there while sprites are drawn. */
__attribute__((section(".aside"))) u32 recip30_aside(const u16 *table, u32 x) { return reciprocal(table, x); }

/* How far across its cell (0..4095) a ray from `p` going `r` (2.14) is after `d`. */
static inline u32 along(s32 d, s32 p, s32 r) { return (u32)(p + ((d >> 4) * r >> 10)) >> 4 & 4095; }
static inline s32 mul14(s32 a, s32 b) { return (a * b) >> 14; }

/* Write the draw command for one wall column whose top is at row `top` (24.8) and `texels` tall, `dv`
 * of them (8.24) a row, nothing from row `end` down. `at` is the column's first byte, `half` 1 for a texture at half size,
 * `shade` goes in the high half. False when no row shows. */
static inline __attribute__((always_inline)) int emit(struct Hit *hit, u32 dv, s32 top, u32 texels, s32 end,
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

/* A column of the picture while faces are added to it, nearest first. */
struct Column {                     /* one while its faces come in, nearest first */
    struct Hit *hit, *end;
    s32 limit;                      /* nothing farther can show */
    s16 floor_top;
    u16 zdist;
    u8 clip, zclip, done, gap;
};
_Static_assert(sizeof(struct Column) == 20, "eight are in the third block");

_Static_assert(ROOF_BYTES + 8 * sizeof(struct Column) + 2 * MAX_FACES * 4 + 5 * sizeof(struct Faces) <= IWRAM3_BYTES, "the third block");

typedef char face_size[sizeof(struct Face) == 28 ? 1 : -1];

/* What all columns of one face share. */
struct Look {
    const u8 *occ, *tex;
    u32 id, strip;
    u32 front, roof, height;        /* rows of metatiles */
    u32 wall, eave, full;           /* texels: the front's, over it in `tex`, all but the ragged top */
    u32 far, shade;
    u32 width;                      /* u ends here */
    u32 wrap;                       /* and starts over past this many texels */
    u32 skin, last;                 /* SKIN(), the wall's last texel */
    u32 other, whole;               /* how much farther on its picture is; whether the roof goes with it */
};
_Static_assert(sizeof(struct Look) <= LOOK_WORDS * 4, "what explore() has for it");

/* What is in .aside runs from VRAM, at half the speed. */
__attribute__((section(".aside"), noinline, minsize)) const u8 *hot_texture(const struct Hot *h, const struct Look *l, u32 strip) {
    const u8 *tex = h->tex[(l->id + strip) * 2 + l->far];
    return tex ? tex : h->bake(l->id + strip, l->far);
}

/* How long a wall with a SKIN() is, if it is a west or an east side: from its near end, where u is 0, to the other. */
__attribute__((section(".aside"), minsize)) void hot_side(const struct Hot *h, const struct Face *f, struct Look *l) {
    l->last = 0xFFF;
    l->other = (l->skin & 255) - l->id;
    l->whole = !l->other || l->skin >> 16 & 15;
    if (f->key >> 31) return;
    const s32 on = f->key >> 30 ? -h->cell_stride : h->cell_stride;
    u32 cells = 1;
    for (const u8 *c = (const u8 *)(f->key & 0x3FFFFFFF); *(c += on) == l->id && cells < 15; ) cells++;
    l->wrap = 255;
    l->last = (cells << 4) - 1;
    l->width = cells << 12;
}

__attribute__((section(".aside"), minsize)) void hot_look(const struct Hot *h, const struct Face *f, struct Look *l) {
    const u32 id = f->id, shape = h->shape[id];
    l->id = id;
    l->strip = 0xFF;
    l->occ = h->occ + (id << 4);
    l->width = f->width;
    l->height = shape & 15;
    l->front = h->front[id];
    l->roof = l->height - l->front;                             /* a building's upper rows lean back */
    l->far = f->d > FAR_WALL;
    l->wall = l->front << 4;
    l->eave = l->roof << 4 >> l->far;
    l->full = (l->height << 4) - 10;
    l->wrap = shape >> 4 == KIND_TREE ? 255 : 15;
    const u32 skin = h->skin[f->key >> 30 << 8 | id];
    l->skin = skin;
    if (skin) h->side(h, f, l);
    l->shade = !(l->far && h->murky) && !(f->key >> 31) && !(shape >> 4 & 3) && shape >> 4 != KIND_TREE ? PAL_MAX << 16 : 0;
}

/* A building's roof over its front. Whether it hides what is behind up to its ridge, whose row goes to `ridge`. */
__attribute__((section(".roof"), minsize)) s32 hot_roof(const struct Hot *h, struct Column *c, const struct Look *l, s32 top, s32 rsize, u32 u,
                                                         u8 *at, const u8 *tex) {
    const u32 crest = ((l->front << 1) + l->roof) << 3;         /* half as steep as it is deep */
    const s32 high = (h->horizon << 8) + (((h->eye - (s32)(crest << 4)) * rsize) >> 8), tall = top - high;
    if (tall <= 256) return 0x7FFFFFFF;
    if (c->hit != c->end) {
        const s32 edge = (top + 127) >> 8;
        tex += l->far ? (u >> 1) * l->height << 3 : u * l->height << 4;
        if (emit(c->hit, (l->roof << 4) * h->recip30(h->recip, (u32)tall) << 2, high, l->roof << 4,
                 edge < c->clip ? edge : c->clip, tex, at, l->far, l->shade)) c->hit++;
    }
    return high;
}

/* A run of the same cells is one face, known by the one at its end. */
__attribute__((section(".roof"), minsize)) void hot_run(struct Face *f, const u8 *cell, s32 back) {
    const u32 id = *cell;
    u32 width = f->width;
    for (; cell[back] == id && width < 15 << 12; width += 4096) { cell += back; f->key += (u32)back; f->u += 4096; }
    f->width = (u16)width;
}

/* Where the ridge over face `f` is: half its depth farther in, `step` a cell; the other way for want of a width. */
__attribute__((section(".aside"), minsize)) void hot_ridge(const struct Hot *h, struct Face *f, s32 step) {
    const s32 deep = h->deep[f->id];
    s32 in = deep * step >> 1;
    if (in > deep << 16) in = deep << 16;
    f->ridge = f->d + in;
    f->rsize = (h->scale * (s32)h->recip30(h->recip, (u32)f->ridge)) >> 6;
}

/* Add one face to a column. True when nothing behind it can show. */
static inline __attribute__((always_inline)) u32 place(const struct Hot *h, struct Column *c, struct Look *l, s32 d, s32 size,
        s32 uu, s32 ridge, s32 rsize, u8 *at) {
    if (d >= c->limit) return 1;
    if ((u32)uu >= l->width) return 0;                          /* beside a tree */
    u32 u = (u32)uu >> 8 & l->wrap, w = u, strip = u >> 4;      /* across the whole of it, across its wall */
    if (l->skin) {
        w ^= l->skin >> 8 & 15;
        if (w > l->last - w) w = l->last - w;
        if (w > (l->skin >> 16 & 15)) w = l->skin >> 16 & 15;
        w ^= l->skin >> 24;
        strip = l->other;
        if (l->whole) u = w;                                    /* else only the wall is another's: the roof goes on */
    }
    const u32 occ = l->occ[u];
    const s32 base = (h->horizon << 8) + ((h->eye * size) >> 8);
    const s32 ground = (base + 128) >> 8;
    const s32 top = base - (s32)l->front * size;
    s32 lid = c->gap;                                           /* nothing shows from here down: a gap is under what hides the rest */
    if (!lid) lid = c->clip;
    if (c->hit != c->end) {
        const s32 end = ground < lid ? ground : lid;
        s32 y = (top + 127) >> 8;
        if (y < 0) y = 0;
        s32 n = end - y;
        if (n > 0) {
            const u32 half = l->far, texels = l->wall;
            if (strip != l->strip) { l->strip = strip; l->tex = h->texture(h, l, strip); }
            const u32 dv = ((u32)(d >> 4) * (u32)h->dv_scale) >> 4;
            const u32 v = (u32)((y << 8) + 128 - top) * (dv >> 8);
            while (n && v + (u32)(n - 1) * dv >= texels << 24) n--;     /* rounding past the last texel */
            if (n) {
                struct Hit *const hit = c->hit++;
                hit->dst = at + y * STRIDE;
                hit->tex = l->tex + (half ? ((w & 15) >> 1) * l->height << 3 : (w & 15) * l->height << 4) + l->eave;
                hit->v = v >> half;
                hit->dv = dv >> half;
                hit->rows = (u32)n | l->shade;
            }
        }
    }
    if (occ) {
        const u32 up = occ & 127, wall = l->wall;
        u32 over = up, z = (u32)d >> 8;                         /* what hides the rest: how high, how far */
        s32 opaque;
        if (l->roof && up > wall) {
            over = wall;
            opaque = top;
            const s32 high = h->roof(h, c, l, top, rsize, u, at, h->texture(h, l, 0));
            if (high != 0x7FFFFFFF && up >= l->full) { over = wall + (l->roof << 3); z = (u32)ridge >> 8; opaque = high; }
        } else opaque = base - (s32)((over * (u32)size) >> 4);
        opaque = (opaque + 255) >> 8;
        if (opaque < 0) opaque = 0;
        if (c->zdist == 0xFFFF) {
            c->zdist = (u32)d >> 8;
            c->zclip = opaque > h->rows ? h->rows : opaque;
        }
        if (occ & OCC_GAP) {
            if (c->clip > h->horizon) c->gap = lid;
        } else if (opaque < lid) {
            if (c->gap) c->gap = opaque;
            /* the floor still shows over anything lower than the eye, and under a gap */
            if (opaque <= h->horizon) {
                c->gap = 0;
                if (c->floor_top == h->horizon) c->floor_top = ground > h->rows ? h->rows : ground - 3 - (size >> 14);     /* under the wall's edge, which rounding may leave short */
            }
        }
        if (opaque < c->clip) {
            c->clip = opaque;
            s32 reach = (s32)(z * h->reach[over]);
            if (c->gap && reach < d * 2) reach = d * 2;         /* about where one sees the ground through it */
            if (reach < c->limit) c->limit = reach;
        }
        if (!(c->clip | c->gap)) return 1;
    }
    return 0;
}

static inline void open_column(const struct Hot *h, struct Column *c, u32 col) {
    c->clip = h->rows;
    c->floor_top = h->horizon;
    c->limit = VIEW_DIST;
    c->zdist = 0xFFFF;
    c->zclip = c->gap = c->done = 0;
    c->hit = h->hits + col * MAX_HITS;
    c->end = c->hit + MAX_HITS;
}
static inline void close_column(struct Hot *h, const struct Column *c, u32 col) {
    struct Columns *const out = h->columns;
    const u32 bytes = (u32)c->hit - (u32)(h->hits + col * MAX_HITS);
    out->nhits[col] = (u8)(bytes * 205 >> 12);                  /* / sizeof(struct Hit), which may not call a helper */
    out->floor_top[col] = (u8)c->floor_top;
    out->sky_end[col] = (u8)(c->clip > h->horizon ? h->horizon : c->clip);
    h->zdist[col] = (u16)c->zdist;
    h->zclip[col] = (u8)c->zclip;
}

/* A ray from the viewer through the column whose tangent is `cam`, before its first step. */
__attribute__((section(".aside"), minsize)) void hot_aim(const struct Hot *h, s32 cam, struct Ray *ray) {
    const s32 px = h->px & 0xFFFF, py = h->py & 0xFFFF;
    const s32 rx = h->dx - mul14(h->dy, cam), ry = h->dy + mul14(h->dx, cam);
    const u32 ax = rx < 0 ? -rx : rx, ay = ry < 0 ? -ry : ry;
    ray->rx = rx;
    ray->ry = ry;
    ray->ddx = ax < 256 ? 1 << 22 : (s32)h->recip30(h->recip, ax);
    ray->ddy = ay < 256 ? 1 << 22 : (s32)h->recip30(h->recip, ay);
    ray->stepx = rx < 0 ? -1 : 1;
    ray->stepy = ry < 0 ? -h->cell_stride : h->cell_stride;
    ray->sx = (s32)((u32)(rx < 0 ? px : 65536 - px) * ((u32)ray->ddx >> 8) >> 8);
    ray->sy = (s32)((u32)(ry < 0 ? py : 65536 - py) * ((u32)ray->ddy >> 8) >> 8);
    ray->cell = h->cells + ((h->py >> 16) - h->cell_y0) * h->cell_stride + ((h->px >> 16) - h->cell_x0);
    ray->last = 0;
    ray->shape = h->shape;
}

/* The faces column `col`'s ray meets until they hide the rest, near enough: a column that needs fewer stops by itself. */
__attribute__((minsize)) void cast(struct Hot *h, u32 col, struct Faces *list) {
    const u16 *recip = h->recip;
    const s32 px = h->px, py = h->py;
    const s32 cam = h->cam[col];
    s32 limit = VIEW_DIST;
    struct Ray ray;
    h->aim(h, cam, &ray);
    const s32 rx = ray.rx, ry = ray.ry, ddx = ray.ddx, ddy = ray.ddy;
    struct Face *f = list->face, *const end = f + MAX_FACES;
    u32 tree = 0;
    s32 clip = h->rows << 8;                                    /* nothing shows from this row down */
    s32 under = 0;                                              /* but up to here walls do, below a tree's crown */
    while (f != end) {
        ray.limit = limit;
        u32 id = h->march(&ray);
        s32 d = ray.dist;
        if (d >= limit || id == END_CELL) break;
        const s32 side = d == ray.sy - ddy;                     /* crossed a north-south step */
        const u32 shape = h->shape[id], kind = shape >> 4;
        u32 key = (u32)ray.cell;
        s32 u, back = 0;
        u32 width = 4096;
        if (kind == KIND_BOX) {
            if (shape <= ray.last) continue;
            ray.last = shape;
            u = (s32)along(d, side ? px : py, side ? rx : ry);
            back = side ? -1 : -h->cell_stride;
            if (side) key |= ry > 0 ? 3u << 30 : 1u << 31;
            else if (rx < 0) { u = 4095 - u; back = -back; key |= 1u << 30; }
        } else if (kind >= KIND_BILLBOARD) {                    /* faces the viewer, its middle at (ox, oy) from here */
            ray.last = 0;
            const s32 at = ray.cell - h->cells;
            const s32 gx = at & (h->cell_stride - 1), gy = at >> h->cell_shift;
            s32 ox = (((gx + h->cell_x0) << 16) + 32768 - px) >> 4;
            s32 oy = (((gy + h->cell_y0) << 16) + 32768 - py) >> 4;
            const struct Part *p = 0;
            if (kind == KIND_TREE) {
                p = &h->part[id];
                key -= p->back;
                if (key == tree) continue;
                ox += p->ox * 2048;
                oy += p->oy * 2048;
            }
            const s32 z = ((ox * h->dx >> 1) + (oy * h->dy >> 1)) >> 13;       /* both under 16 << 12 */
            const s32 lateral = ((oy * h->dx >> 1) - (ox * h->dy >> 1)) >> 13;
            u = mul14(z, cam) - lateral;
            if (p) {
                const s32 leave = ray.sx < ray.sy ? ray.sx : ray.sy;
                if (z << 4 > leave + 64) continue;              /* in another of its cells, if at all */
                tree = key;
                id = p->id;
                if (p->wide == 3) u = u * h->squeeze >> 8;
                u += p->wide << 11;
                width = (u32)p->wide << 12;
            } else {
                u += 2048;
                if ((u32)u >= 4096u) continue;
            }
            if (z <= 0) continue;
            d = z << 4;
        } else {
            ray.last = 0;
            const s32 leave = ray.sx < ray.sy ? ray.sx : ray.sy;
            const s32 mid = kind == KIND_THIN_H ? ray.sy - (ddy >> 1) : ray.sx - (ddx >> 1);
            if (mid < d || mid > leave) continue;
            d = mid;
            u = (s32)along(d, kind == KIND_THIN_H ? px : py, kind == KIND_THIN_H ? rx : ry);
            back = kind == KIND_THIN_H ? -1 : -h->cell_stride;
        }
        if (d < 6000) d = 6000;     /* never nearer than the walking margin */
        f->key = key;
        f->id = (u16)id;
        f->d = f->ridge = d;                                    /* the ridge even of a hidden one: the next ray may see it */
        f->size = f->rsize = (h->scale * (s32)h->recip30(recip, (u32)d)) >> 6;
        f->u = u;
        f->width = (u16)width;
        const s32 base = (h->horizon << 8) + ((h->eye * f->size) >> 8);
        const u32 has = (u32)u < width ? h->occ[(id << 4) + ((u32)u >> 8)] : 0, occ = has & 127;
        u32 most = h->high[id];
        if (!most) most = occ;                                  /* a crown is solid, and highest in its middle */
        if (base - (s32)((most * (u32)f->size) >> 4) >= clip && (d >= under || kind)) { f->width = 0; f++; continue; }
        const u32 deep = h->deep[id];
        if (deep) h->ridge(h, f, side ? ddy : ddx);
        if (back && ray.cell[back] == id) h->run(f, ray.cell, back);
        f++;
        if (!occ) continue;
        u32 over = occ;
        const u32 wall = (u32)h->front[id] << 4;
        s32 size = f[-1].size;
        if (deep && occ > wall) {                               /* see place() */
            over = wall;
            if (occ + 10 >= (shape & 15) << 4) { over = (wall >> 1) + ((shape & 15) << 3); d = f[-1].ridge; size = f[-1].rsize; }
        }
        const s32 opaque = (h->horizon << 8) + ((h->eye * size) >> 8) - (s32)((over * (u32)size) >> 4);
        s32 reach = (s32)(((u32)d >> 8) * h->reach[over]);
        if (has & OCC_GAP) { if (!under) under = d * 2; }       /* about where one sees the ground through it */
        else if (opaque <= h->horizon << 8) under = 0;
        if (opaque <= 0) reach = 0;
        if (opaque < clip) clip = opaque;
        if (reach < under) reach = under;
        if (reach < limit) limit = reach;
    }
    list->n = ((u32)f - (u32)list->face) * 37 >> 10;            /* / sizeof(struct Face) */
}

/* Draw columns `col` to `col + (1 << bits) - 1` from the rays at `a`, the first of them, and `b`, the one past
 * the last: within one face everything runs straight. Where the two saw different things, one between them
 * is cast. A tree is wider than the rays are ever apart, so one that both pass beside is not in between either;
 * what is hidden from both has no width. */
#define FAR_EDGE    (4 << 16)
__attribute__((minsize)) void span(struct Hot *h, u32 col, u32 bits, const struct Faces *a, const struct Faces *b,
                                           struct Faces *spare) {
    for (;;) {
        const u32 count = 1u << bits;
        const struct Faces *const e = bits ? b : a;
        struct Column *const cs = h->work;
        const struct Face *p = a->face, *q = e->face, *const pe = p + a->n, *const qe = q + e->n;
        const struct Face **const pairs = (const struct Face **)(void *)(cs + 8), **o = pairs;     /* done with before this nests */
        for (;;) {
            const int more = p != pe, also = q != qe;
            if (more && also && p->key == q->key && (u32)(p->u - q->u + 6144) < 12288) {
                if ((u32)p->u < p->width || (u32)q->u < q->width) { *o++ = p; *o++ = q; }
                p++;
                q++;
            } else if (more && (u32)p->u >= p->width) p++;
            else if (also && (u32)q->u >= q->width) q++;
            else break;
        }
        const int same = p == pe && q == qe;
        if (same || p == pe || q == qe) {
            u32 left = count;
            for (u32 k = 0; k < count; k++) open_column(h, &cs[k], col + k);
            for (const struct Face *const *i = pairs; i != o && left; i += 2) {
                struct Look *const l = h->shared;               /* one for all: this nests, and the stack is short */
                const struct Face *const f = i[0], *const g = i[1];
                s32 d = f->d, size = f->size, u = f->u, ridge = f->ridge, rsize = f->rsize;
                const s32 dd = (g->d - d) >> bits, ds = (g->size - size) >> bits, dr = (g->ridge - ridge) >> bits, du = (g->u - u) >> bits, drs = (g->rsize - rsize) >> bits;
                h->look(h, f, l);
                if (g->width > l->width) l->width = g->width;
                u8 *at = h->page + col * 2;
                struct Column *c = cs, *const end = c + count;
                for (; c != end; c++, at += 2, d += dd, size += ds, u += du, ridge += dr, rsize += drs) {
                    if (c->done) continue;
                    if (place(h, c, l, d, size, u, ridge, rsize, at)) { c->done = 1; left--; }
                }
            }
            if (same || !left) {
                for (u32 k = 0; k < count; k++) close_column(h, &cs[k], col + k);
                return;
            }
        }
        /* the last one, between two that differ only far off, is like the next: past a list's end `d` is an older
         * ray's, which at worst has one cast for nothing */
        const struct Faces *mid = b;
        if (--bits || p->d < FAR_EDGE || q->d < FAR_EDGE) { cast(h, col + (1u << bits), spare); mid = spare; }
        span(h, col, bits, a, mid, ++spare);
        col += 1u << bits;
        a = mid;
    }
}

/* ---- what stands on the floor: tall grass, flowers, people ---- */

/* `s->dist` away, `s->side` to the right of where we look. */
__attribute__((section(".extra"), minsize, noinline)) void hot_sprite(const struct Hot *h, const struct Sprite *s) {
    const s32 size = (h->scale * (s32)h->recip30_aside(h->recip, (u32)s->dist)) >> 6;    /* rows a tile, 24.8 */
    const s32 wide = (size * h->aspect) >> 8;                   /* columns a tile */
    const s32 centre = h->centre + (((s->side >> 8) * wide) >> 8);
    const s32 across = (s32)((s->wide * (u32)wide) >> 5);       /* half of them */
    s32 x = (centre - across + 255) >> 8, x1 = (centre + across + 255) >> 8;
    if (x1 <= 0 || x >= COLS || x1 <= x) return;
    const u32 du = (s->width * h->recip30_aside(h->recip, (u32)across)) >> 7;        /* texels a column, 16.16 */
    u32 u = (((u32)((x << 8) - centre + across) * (du >> 4)) >> 4) + (du >> 1);
    if (x < 0) { u += (u32)-x * du; x = 0; }
    if (x1 > COLS) x1 = COLS;
    const s32 base = (h->horizon << 8) + (((h->eye - (s32)s->lift * 16) * size) >> 8);
    const s32 rows = (s32)((s->tall * (u32)size) >> 4), top = base - rows;
    s32 y = (top + 127) >> 8;
    if (y < 0) y = 0;
    s32 foot = (base + 128) >> 8;
    if (foot > s->end) foot = s->end;
    if (foot <= y || rows < 128) return;
    const u32 dv = (s->height * h->recip30_aside(h->recip, (u32)rows)) << 2;             /* 8.24 */
    const u32 v = (u32)((y << 8) + 128 - top) * (dv >> 8);
    while (foot > y && v + (u32)(foot - y - 1) * dv >= s->height << 24) foot--;
    const u32 z = (u32)s->dist >> 8;
    u8 *at = h->page + y * STRIDE + x * 2;
    const s32 step = du < 0x10000 ? 2 : 1;                       /* close by, two columns at once */
    const u32 two = step == 2 ? 2u << 16 : 0;
    for (; x < x1; x += step, u += du * (u32)step, at += step * 2) {
        s32 n = foot;
        if (z > h->zdist[x] && n > h->zclip[x]) n = h->zclip[x];
        n -= y;
        if (n <= 0) continue;
        u32 c = u >> 16;
        if (c >= s->width) c = s->width - 1;
        if (s->mirror) c = s->width - 1 - c;
        draw_column(at, s->tex + c * s->height, v, dv, (u32)n | (x + 1 < x1 ? two : 0));
    }
}

/* The cells around the viewer, far ones first: a cell only ever hides what is in one farther on both axes. */
__attribute__((section(".extra"), minsize)) void hot_decor(const struct Hot *h, const struct Decor *d) {
    const s32 cx = h->px >> 16, cy = h->py >> 16;
    struct Sprite s;
    s.end = h->rows;
    for (s32 j = DECOR_R * 2; j >= 0; j--) {
        const s32 y = cy + (j & 1 ? (j + 1) >> 1 : -(j >> 1));
        if ((u32)y >= (u32)d->h) continue;
        const u8 *row = d->map + y * d->w;
        for (s32 i = DECOR_R * 2; i >= 0; i--) {
            const s32 x = cx + (i & 1 ? (i + 1) >> 1 : -(i >> 1));
            if ((u32)x >= (u32)d->w) continue;
            const u32 what = row[x] >> 4;
            if (!what) continue;
            const u32 mess = (u32)(x * 7 + y * 13) ^ (u32)(x * y);
            s32 ox = ((x << 16) + 32768 - h->px) >> 8, oy = ((y << 16) + 32768 - h->py) >> 8;
            if (what & 8) for (u32 k = 0; k < d->people; k++)
                if (d->person[k].cell == ((u32)y << 16 | (u32)x)) hot_sprite(h, &d->person[k].sprite);
            const struct Plant *p = &d->plant[what & 7];
            if (!(what & 7) || !p->tex) continue;
            ox += (s32)(mess & 7) * 10 - 35;
            oy += (s32)(mess >> 3 & 7) * 10 - 35;
            const s32 z = (ox * h->dx + oy * h->dy) >> 6;       /* 16.16 */
            if (z < 26000 || z >= DECOR_R << 16) continue;
            s.dist = z;
            s.side = (oy * h->dx - ox * h->dy) >> 6;
            s.tex = p->tex;
            s.width = p->width;
            s.height = p->height;
            s.wide = p->wide;
            s.tall = p->tall;
            s.lift = p->lift;
            if (z > (DECOR_R - 1) << 16) s.tall = s.tall * (u32)((DECOR_R << 16) - z) >> 16;     /* grows out of the ground */
            s.mirror = mess >> 1 & 1;
            hot_sprite(h, &s);
        }
    }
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
        const u32 show_bottom = mode == COMPOSE_SOLID || mode == COMPOSE_BARE ? !((ground[b >> 5] >> (b & 31)) & 1) : mode != COMPOSE_CAP;
        for (u32 y = 0; y < 8; y++, o += 16) {
            const u32 under = show_bottom ? bt[y ^ bflip] : 0;
            const u32 over = mode != COMPOSE_BOTTOM && mode != COMPOSE_BARE ? tt[y ^ tflip] : 0;
            for (u32 x = 0; x < 8; x++) {
                const u32 bx = under >> (x * 4 ^ bmirror) & 15, tx = over >> (x * 4 ^ tmirror) & 15;
                o[x] = (u8)(tx ? tx | tp : bx ? bx | bp : 0);
            }
        }
    }
}

/* ---- getting ready --------------------------------------------------------------------------
 * The loops that opening first person spends its time in. They have the renderer's place until it is needed. */

#define PREP __attribute__((section(".prep")))

PREP u32 prep_nearest(const u16 *pal, u32 from, u32 to, u32 colour, s32 *how) {
    const s32 red = (s32)(colour & 31), green = (s32)(colour >> 5 & 31), blue = (s32)(colour >> 10 & 31);
    u32 best = from;
    s32 least = 0x7FFFFFFF;
    for (u32 i = from; i < to; i++) {
        const u32 c = pal[i];
        const s32 g = (s32)(c >> 5 & 31) - green;
        s32 d = 4 * g * g;
        if (d >= least) continue;
        const s32 r = (s32)(c & 31) - red, b = (s32)(c >> 10 & 31) - blue;
        d += 2 * r * r + b * b;
        if (d < least) { least = d; best = i; if (!d) break; }
    }
    if (how) *how = least;
    return best;
}

/* Eight pixels of four bits the other way round; the low four of them as bytes; 0xFF in those not 0. */
static inline __attribute__((always_inline)) u32 turned(u32 v) {
    v = v >> 16 | v << 16;
    v = (v >> 8 & 0x00FF00FF) | (v & 0x00FF00FF) << 8;
    return (v >> 4 & 0x0F0F0F0F) | (v & 0x0F0F0F0F) << 4;
}
static inline __attribute__((always_inline)) u32 spread(u32 v) {
    v &= 0xFFFF;
    v = (v | v << 8) & 0x00FF00FF;
    return (v | v << 4) & 0x0F0F0F0F;
}
static inline __attribute__((always_inline)) u32 drawn4(u32 v) {
    const u32 some = (v + 0x0F0F0F0F) >> 4 & 0x01010101;
    return (some << 8) - some;
}

/* hot_compose, four pixels at a time. */
PREP void prep_compose(const u16 *e, u32 mode, const u32 *ground, u8 *out) {
    for (u32 q = 0; q < 4; q++) {
        u32 *o = (u32 *)(out + ((q & 1) << 3) + ((q >> 1) << 7));
        const u32 bottom = e[q], top = e[q + 4], b = bottom & 0x3FF, t = top & 0x3FF;
        const u32 *bt = (const u32 *)(b < 512 ? TILES_LOW + b * 32 : TILES_HIGH + (b - 512) * 32);
        const u32 *tt = (const u32 *)(t < 512 ? TILES_LOW + t * 32 : TILES_HIGH + (t - 512) * 32);
        const u32 bp = (bottom >> 12) << 4, tp = (top >> 12) << 4;
        const u32 bflip = bottom & 0x800 ? 7 : 0, tflip = top & 0x800 ? 7 : 0;
        const u32 show_bottom = mode == COMPOSE_SOLID || mode == COMPOSE_BARE ? !((ground[b >> 5] >> (b & 31)) & 1) : mode != COMPOSE_CAP;
        const u32 show_top = mode != COMPOSE_BOTTOM && mode != COMPOSE_BARE;
        for (u32 y = 0; y < 8; y++, o += 4) {
            u32 under = show_bottom ? bt[y ^ bflip] : 0, over = show_top ? tt[y ^ tflip] : 0;
            if (!(under | over)) { o[0] = o[1] = 0; continue; }
            if (bottom & 0x400) under = turned(under);
            if (top & 0x400) over = turned(over);
            for (u32 half = 0; half < 2; half++, under >>= 16, over >>= 16) {
                const u32 b4 = spread(under), t4 = spread(over), covers = drawn4(t4);
                o[half] = t4 | (tp * 0x01010101 & covers) | ((b4 | (bp * 0x01010101 & drawn4(b4))) & ~covers);
            }
        }
    }
}

/* Marks the colours of a picture as used; how many of its pixels are neither clear nor black. */
PREP u32 prep_lit(const u8 *px, const u16 *was, u8 *used) {
    u32 lit = 0, last = 0, bright = 0;
    for (u32 i = 0; i < 256; i++) {
        const u32 c = px[i];
        if (c != last || !i) { last = c; used[c] = 1; bright = c && (was[c] & 0x7FFF); }
        lit += bright;
    }
    return lit;
}

PREP u32 prep_drawn(const u8 *px) {
    const u32 *w = (const u32 *)px;
    u32 n = 0;
    for (u32 i = 0; i < 64; i++) {
        const u32 v = w[i];
        if (v) n += ((v & 0xFF) != 0) + ((v & 0xFF00) != 0) + ((v & 0xFF0000) != 0) + (v >> 24 != 0);
    }
    return n;
}

/* measure()'s sixteen rows, from the bottom one, `v` rows up. */
PREP void prep_measure(const u8 *px, u32 v, u8 *occ, u32 *open, u32 *gap) {
    for (const u8 *row = px + 240; row >= px && *open; row -= 16, v++)
        for (u32 x = 0; x < 16; x++) {
            if (!(*open >> x & 1)) continue;
            const u32 o = occ[x];
            if (row[x]) occ[x] = (u8)(v + 1);
            else if (o ? v >= o + 5u : v >= 10) *open &= ~(1u << x);    /* pinholes do not count */
            else if (!o) *gap |= 1u << x;
        }
}

/* How much each column of a wall is only wall: how common its colours are on it, less where it changes sideways.
 * `rows` pictures at `px`, 256 counters after them. Returns how many pixels are clear. */
PREP u32 prep_common(u8 *px, u32 rows, const u16 *was, s32 *common) {
    u32 *const count = (u32 *)(px + (rows << 8));
    for (u32 i = 0; i < 256; i++) count[i] = 0;
    for (const u8 *p = px; p != (const u8 *)count; p++) count[*p]++;
    const u32 holes = count[0];
    count[0] = 0;
    for (u32 i = 1; i < 256; i++) {                             /* plants are none of it */
        const u32 c = was[i], green = c >> 5 & 31;
        if (count[i] && green > (c & 31) + 3 && green > (c >> 10 & 31) + 3) count[i] = 0;
    }
    for (u32 x = 0; x < 16; x++) {
        s32 n = 0;
        for (const u8 *p = px + x; p < (const u8 *)count; p += 16) {
            const u32 c = *p;
            n += (s32)count[c] - (x && p[-1] != c ? 16 : 0) - (x < 15 && p[1] != c ? 16 : 0);
        }
        common[x] = n;
    }
    return holes;
}

/* ---- a battle's three palettes ---------------------------------------------------------------- */

/* Give each tile the palette that serves it best (when there are any), and count its colours there. `page` is all of the
 * picture in 120 columns, so a tile is ten thirds of one wide; four are looked at. */
__attribute__((section(".mix"))) void mix_sort(const u8 *page, u8 *which, struct Counts *n, u32 again) {
    for (u32 col = 0, third = 0; col < SHOT_W; col++, third += 10) {
        const u8 *at = page + (third * 171 >> 9) * 2;
        for (u32 row = 0; row < SHOT_H; row++, which++) {
            u8 px[32], *o = px;
            for (u32 y = 0; y < 8; y++, at += STRIDE) { o[0] = at[0]; o[1] = at[2]; o[2] = at[4]; o[3] = at[6]; o += 4; }
            if (again) {
                u32 best = *which, least = 0xFFFFFFFF;
                for (u32 k = 0; k < SHOT_SHADES; k++) {
                    u32 off = k == *which ? 0 : 1;
                    for (const u8 *p = px; p != o; p++) off += n->off[k][*p];
                    if (off < least) { least = off; best = k; }
                }
                *which = (u8)best;
            }
            u16 *const seen = n->seen[*which];
            for (const u8 *p = px; p != o; p++) seen[*p]++;
        }
    }
}

/* Fifteen colours for what `seen` counts, to pal[1] and up: each time the one that is worst served, by how much of it there
 * is. How far off each colour then is goes to `off`, and which it gets to `ink`. */
__attribute__((section(".mix"))) void mix_pick(const u16 *all, const u16 *seen, u16 *off, u16 *pal, u8 *ink) {
    for (u32 c = 0; c < 256; c++) { off[c] = 0x3FFF; ink[c] = 1; }
    for (u32 k = 1; k < 16; k++) {
        u32 worst = 0, at = 0;
        for (u32 c = 1; c < 256; c++) {
            const u32 bad = (u32)seen[c] * off[c];
            if (bad > worst) { worst = bad; at = c; }
        }
        pal[k] = at ? all[at] : 0;
        if (!at) continue;
        const u32 rgb = all[at];
        const s32 red = (s32)(rgb & 31), green = (s32)(rgb >> 5 & 31), blue = (s32)(rgb >> 10 & 31);
        for (u32 c = 1; c < 256; c++) {
            const u32 o = all[c];
            const s32 r = (s32)(o & 31) - red, g = (s32)(o >> 5 & 31) - green, b = (s32)(o >> 10 & 31) - blue;
            const u32 e = (u32)(2 * r * r + 4 * g * g + b * b);
            if (e < off[c]) { off[c] = (u16)e; ink[c] = (u8)k; }
        }
    }
}
