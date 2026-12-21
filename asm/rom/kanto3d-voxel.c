/* Kanto 3D, the flyover's renderer: ARM code copied over the first-person one in IWRAM, so it calls
 * nothing outside its section. A height field drawn front to back: slices of ground parallel to the
 * screen, nearest first, and in every column only what rises above all that is drawn already. */

#include "kanto3d.h"

#define VOX __attribute__((section(".vox")))

/* 2^30 / x for 1024 <= x < 2^21, to ten bits. */
static inline u32 recip30v(const u16 *table, u32 x) {
    u32 s = 0;
    while (x >= 2048) { x >>= 1; s++; }
    return ((u32)table[x - 1024] << 4) >> s;
}

/* Rows (and columns) one texel spans at distance z, 16.16. */
static inline u32 texel_rows(const u16 *table, s32 z) {
    return ((recip30v(table, (u32)z >> 6) >> 4) * 340) >> 6;
}

/* A column past the map's edge: the game's border goes on for ever. */
VOX static __attribute__((noinline)) void edge_column(struct Voxel *v, s32 x, s32 y, u32 c, s32 level, s32 inv, const u8 *colours) {
    const u32 id = v->border[((u32)y >> 16 & 1) << 1 | ((u32)x >> 16 & 1)];
    const u32 t = v->tiles[id << 6 | ((u32)y >> 13 & 7) << 3 | ((u32)x >> 13 & 7)];
    s32 row = (level - (s32)(t >> 8) * inv) >> 16;
    const s32 floor = v->clip[c];
    if (row < 0) row = 0;
    if (row >= floor) return;
    v->clip[c] = (u8)row;
    volatile u8 *o = v->page + (floor - 1) * STRIDE + c * 2;
    const u8 colour = colours[t & 255];
    for (s32 n = floor - row; n; n--, o -= STRIDE) *o = colour;
}

VOX __attribute__((used)) void hot_voxel(struct Voxel *v) {
    u8 *const clip = v->clip;
    for (u32 c = 0; c < COLS; c++) clip[c] = VOX_ROWS;
    const u8 *const grid = v->grid;
    const u16 *const tiles = v->tiles;
    const s32 eye = v->eye, horizon = v->horizon;
    const u32 w = (u32)v->w, h = (u32)v->h;
    u8 *const page = v->page;
    s32 z = v->znear, last = 0;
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
        const s32 level = (horizon << 16) + eye * inv;
        u32 c = 0, end = COLS;
        s32 ex = x + (COLS - 1) * sx, ey = y + (COLS - 1) * sy;
#define INSIDE(x, y) ((u32)(x) >> 16 < w && (u32)(y) >> 16 < h)
        while (c < end && !INSIDE(x, y)) { edge_column(v, x, y, c, level, inv, colours); c++; x += sx; y += sy; }
        while (end > c && !INSIDE(ex, ey)) { end--; edge_column(v, ex, ey, end, level, inv, colours); ex -= sx; ey -= sy; }
        if (end > c) {
            struct Span s = {x, y, sx, sy, grid, tiles, inv, level, clip + c, end - c, colours,
                             (u8 *)((u32)page - STRIDE - 2 * ((u32)clip + 1))};
            voxel_span(&s);
        }
        u32 open = 0;
        for (u32 i = 0; i < COLS / 4; i++) open |= ((const u32 *)clip)[i];
        if (!open) return;
        const s32 zq = z >> 10;
        s32 dz = (zq * zq >> 4) * v->pace >> 12;
        if (dz < v->least) dz = v->least;
        if (z < v->zground && dz < 16384) dz = 16384;           /* only what is tall shows here */
        if (dz > 32768) dz = 32768;
        z += dz;
    }
}

/* Someone at column `centre` (24.8), a picture by columns, top first. */
VOX __attribute__((used)) void hot_voxel_person(struct Voxel *v, u32 k, s32 centre, const u8 *tex, u32 width, u32 height, s32 base) {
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
