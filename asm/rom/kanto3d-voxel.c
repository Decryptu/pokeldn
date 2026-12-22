/* Kanto 3D, the flyover's renderer: ARM code copied over the first-person one in IWRAM, so it calls
 * nothing outside its section. A height field drawn front to back: slices of ground parallel to the
 * screen, nearest first, and in every column only what rises above all that is drawn already. */

#include "kanto3d.h"

#define VOX __attribute__((section(".vox")))

/* 2^30 / x for 1024 <= x < 2^21, to ten bits. */
VOX static inline __attribute__((always_inline)) u32 recip30v(const u16 *table, u32 x) {
    u32 s = 0;
    while (x >= 2048) { x >>= 1; s++; }
    return ((u32)table[x - 1024] << 4) >> s;
}

/* Rows (and columns) one texel spans at distance z, 16.16. */
VOX static __attribute__((noinline)) u32 texel_rows(const u16 *table, s32 z) {
    return ((recip30v(table, (u32)z >> 6) >> 4) * 340) >> 6;
}

/* `count` columns from `c` of a slice, the first at (x, y) of `grid`. */
VOX static __attribute__((noinline, minsize)) void columns(const struct Voxel *v, struct Span *s, const u8 *grid, s32 x, s32 y, u32 c, u32 n) {
    const s32 from = grid - (const u8 *)s->tiles, row = from >> v->shift, col = from - (row << v->shift);
    s->px = v->px + (col << 16);                                /* cells are counted from `tiles` */
    s->py = v->py + (row << 16);
    s->x = x + (col << 16);
    s->y = y + (row << 16);
    s->clip = (u8 *)v->clip + c;
    s->count = (s->count & 0xFFFF0000) | n;
    voxel_span(s);
}

/* Columns `c` to `end` lie past the map's edge: the game's border goes on for ever. */
VOX static __attribute__((noinline, minsize)) void edge_columns(const struct Voxel *v, struct Span *s, s32 x, s32 y, u32 c, u32 end) {
    while (c < end) {
        const u32 n = end - c < BORDER_SPAN ? end - c : BORDER_SPAN;
        const s32 bx = x >> 17, by = y >> 17;                   /* every other cell is the same */
        columns(v, s, v->border - (by << 1 << v->shift) - (bx << 1), x, y, c, n);
        c += n;
        x += s->sx * (s32)n;
        y += s->sy * (s32)n;
    }
}

VOX __attribute__((used, minsize)) void hot_voxel(struct Voxel *v) {
    u8 *const clip = v->clip;
    for (u32 c = 0; c < COLS; c++) clip[c] = VOX_ROWS;
    const u16 *const tiles = v->tiles;
    const s32 eye = v->eye, horizon = v->horizon;
    const u32 w = (u32)v->w, h = (u32)v->h;
    u8 *const page = v->page;
    s32 z = v->znear, last = 0;
    u32 slices = 0;
    volatile u32 *const haze = v->haze_switch;
    *haze = v->haze_off;
    while (z < v->zfar) {
        for (s32 k = 0; k < v->people; k++)                     /* what hides them is what is drawn by now */
            if (v->person_z[k] >= last && v->person_z[k] < z) {
                const u32 *a = (const u32 *)clip;
                u32 *b = (u32 *)v->person_clip[k];
                for (u32 i = 0; i < COLS / 4; i++) b[i] = a[i];
            }
        last = z;
        const s32 inv = (s32)texel_rows(v->recip, z), zz = z >> 8, half = zz * 179 >> 8;
        s32 x = v->px + (zz * v->dx >> 6) + (half * v->dy >> 6);
        s32 y = v->py + (zz * v->dy >> 6) - (half * v->dx >> 6);
        const s32 across = half * 1092;                         /* 2 / COLS, 16.16 */
        const s32 sx = -((across >> 8) * v->dy >> 14), sy = (across >> 8) * v->dx >> 14;
        const u8 *const colours = z < v->zhaze ? v->near : v->haze;
        if (z >= v->zhaze) *haze = v->haze_on;
        const s32 level = (horizon << 16) + eye * inv;
        u32 c = 0, end = COLS;
        s32 ex = x + (COLS - 1) * sx, ey = y + (COLS - 1) * sy;
        s32 first = (level - v->tallest * inv) >> 16;           /* nothing shows over this row */
        if (first < 0) first = 0;
        if (first < VOX_ROWS) {
            struct Span s = {x, y, sx, sy, (u8 *)((u32)page - STRIDE - 2 * ((u32)clip + 1)), tiles, inv, level,
                             clip, (u32)first << 16, colours, v->walls, z * 193 >> 11, 0, 0};
#define INSIDE(x, y) ((u32)(x) >> 16 < w && (u32)(y) >> 16 < h)
            s32 mx = x, my = y;
            while (c + 8 <= end && !INSIDE(mx + 7 * sx, my + 7 * sy) && !INSIDE(mx, my)) { c += 8; mx += 8 * sx; my += 8 * sy; }
            while (c < end && !INSIDE(mx, my)) { c++; mx += sx; my += sy; }
            if (c) edge_columns(v, &s, x, y, 0, c);
            while (end >= c + 8 && !INSIDE(ex - 7 * sx, ey - 7 * sy) && !INSIDE(ex, ey)) { end -= 8; ex -= 8 * sx; ey -= 8 * sy; }
            while (end > c && !INSIDE(ex, ey)) { end--; ex -= sx; ey -= sy; }
            if (end < COLS) edge_columns(v, &s, ex + sx, ey + sy, end, COLS);
            if (end > c) columns(v, &s, v->grid, mx, my, c, end - c);
        }
        if (!(++slices & 7)) {
            u32 open = 0;
            for (u32 i = 0; i < COLS / 4; i++) open |= ((const u32 *)clip)[i];
            if (!open) return;
        }
        const s32 zq = z >> 10;
        s32 dz = (zq * zq >> 4) * v->pace >> 12;
        if (dz < v->least) dz = v->least;
        if (z < v->zground && dz < 16384) dz = 16384;           /* only what is tall shows here */
        if (dz > 32768) dz = 32768;
        z += dz;
    }
}

/* Someone at column `centre` (24.8), a picture by columns, top first. */
VOX __attribute__((used, minsize)) void hot_voxel_person(struct Voxel *v, u32 k, s32 centre, const u8 *tex, u32 width, u32 height, s32 base) {
    const s32 z = v->person_z[k], inv = (s32)texel_rows(v->recip, z), step = z * 193 >> 10;
    const s32 w = (s32)(width & 0xFFFF), tall = (s32)height;
    const s32 feet = v->horizon + ((v->eye - base) * inv >> 16);
    const s32 rows = (tall * inv >> 16) + 1, wide = (w * inv >> 16) + 1;
    s32 c = (centre >> 8) - (wide >> 1), u = step >> 1;
    for (s32 i = 0; i < wide; i++, c++, u += step) {
        if ((u32)c >= COLS || u >= w << 16) continue;
        const s32 column = width >> 31 ? w - 1 - (u >> 16) : u >> 16;
        const u8 *in = tex + column * tall;
        const s32 low = v->person_clip[k][c];
        s32 t = (tall << 16) - (step >> 1);
        volatile u8 *o = v->page + (feet - 1) * STRIDE + c * 2;
        for (s32 r = feet - 1; r >= feet - rows && r >= 0 && t >= 0; r--, t -= step, o -= STRIDE) {
            if (r >= low) continue;
            const u8 p = in[t >> 16];
            if (p) *o = p;
        }
    }
}
