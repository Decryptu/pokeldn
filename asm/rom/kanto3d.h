/* Kanto 3D: declarations shared by the THUMB set-up code (kanto3d.c, runs from ROM) and the ARM
 * renderer (kanto3d-hot.c, copied to IWRAM). */
#ifndef KANTO3D_H
#define KANTO3D_H

typedef unsigned char u8;
typedef signed char s8;
typedef unsigned short u16;
typedef signed short s16;
typedef unsigned int u32;
typedef signed int s32;
typedef signed long long s64;
typedef unsigned long long u64;

#define COLS        120             /* one column is two screen pixels: a byte write to bitmap VRAM
                                       lands in both halves of the halfword */
#define MAX_ROWS    100             /* tile graphics live right after row 100 of each page */
#define STRIDE      240
#define MAX_HITS    3
#define END_CELL    255             /* the grid's rim: rays stop */
#define MAX_IDS     250
#define VIEW_DIST   (14 << 16)
#define FAR_WALL    (7 << 16)       /* walls from here on are hazed, with half-size textures */
#define FAR_FLOOR   (5 << 16)
#define WIDE_FLOOR  (5 << 15)       /* nearer than this a floor texel is over two columns wide */
#define OCC_GAP     0x80
#define PAL_BASE    1               /* our palette: colours as they are, */
#define PAL_MAX     104             /* then the same ones darkened */

/* The tile graphics move out of the two pages' way: 512 tiles behind row 100 of page 0, the other
 * 512 in the first half of OBJ VRAM. OBJ tiles 512 and up are the HUD's. */
#define TILES_LOW   0x06005E00
#define TILES_HIGH  0x06010000

/* What hot_compose draws of a metatile. */
#define COMPOSE_FLOOR   0           /* both layers */
#define COMPOSE_BOTTOM  1           /* under an overhead layer */
#define COMPOSE_SOLID   2           /* both layers without the ground */
#define COMPOSE_CAP     3           /* the overhead layer alone */

/* A solid's shape. */
#define KIND_BOX        0           /* fills its cell */
#define KIND_THIN_H     1           /* a sheet through the cell's middle, west to east (fences) */
#define KIND_THIN_V     2           /* the same, north to south */
#define KIND_BILLBOARD  3           /* turns to the viewer (signs, lone trees) */

/* One piece of wall in one column, ready to draw. */
struct Hit {
    u8 *dst;
    const u8 *tex;                  /* texture column, top texel first */
    u32 v, dv;                      /* 8.24 texels */
    u32 rows;                       /* and in the high half what to add to every colour */
};

/* A ray on its way through the grid; march() knows the order of the fields. */
struct Ray {
    s32 sx, sy;                     /* distance to the next west-east and north-south cell edge, 16.16 */
    s32 ddx, ddy;                   /* and from one to the next */
    s32 stepx, stepy;               /* cell offsets */
    const u8 *cell;
    u32 last;                       /* height of the box the ray is inside, or 0 */
    const u8 *shape;
    s32 limit;
    s32 dist;                       /* where it entered the cell */
};

/* What the rays leave for the other passes, by column. */
struct Columns {
    u8 nhits[COLS + 1];
    u8 floor_top[COLS + 1];             /* first row where the floor shows */
    u8 sky_end[COLS + 1];               /* first row where the sky is hidden */
};

/* Per-frame state, in IWRAM. */
struct Hot {
    /* view */
    s32 px, py;                     /* 16.16 tiles, map-grid coordinates */
    s32 dx, dy;                     /* view direction, 2.14 */
    s32 rows, horizon;
    s32 scale;                      /* rows a tile spans at distance 1 */
    s32 eye;                        /* eye height, 8.8 tiles */
    s32 dv_scale;                   /* texels per row at distance 1, see emit */
    s32 aspect;                     /* columns to a row, 24.8 */
    u8 *page;
    /* world */
    const u8 *cells;                /* grid of solid ids with an END_CELL rim */
    s32 cell_stride, cell_shift;
    s32 cell_x0, cell_y0;
    const u16 *recip;               /* 2^26 / (1024 + i) */
    const u8 *floor_near;           /* 16x16 texels per slot */
    const u8 *floor_far;            /* 8x8 texels per slot, hazed */
    const u32 *row_dist;            /* 16.16, one per row under the horizon, for an eye one tile up */
    const u8 *occ;                  /* 16 per id, by column: how many texels up from the ground
                                       hide what is behind, | OCC_GAP if the ground shows below */
    const u8 **tex;                 /* 2 per id: near, far */
    const u8 *(*bake)(u32 id, u32 far);
    const u16 *reach;               /* by occ: how many times farther the tallest solid stays hidden, 8.8 */
    const u8 *shape;                /* by id: height in tiles | KIND_* << 4; END_CELL's is 255 */
    u16 *zdist;                     /* by column, for people: first opaque solid, 8.8 tiles, */
    u8 *zclip;                      /* and the row its top is at */
    struct Hit *hits;               /* MAX_HITS per column */
    u8 *window;                     /* 32x32, IWRAM: floor slot of every cell around the player */
    u32 far_rows;                   /* rows under the horizon in the flat haze colour */
    u32 haze_colour;                /* that colour in both halves */
    s16 cam[COLS + 1];              /* tangent of each column's angle, 2.14; the last is only cast */
    struct Columns *columns;
};

/* The flyover's frame, in IWRAM after its code. Heights and texels: 16 a tile. */
#define VOX_ROWS    80
#define VOX_PEOPLE  6
struct Voxel {
    const u8 *grid;                 /* voxel tile of every cell */
    const u16 *tiles;               /* 8x8 of them each: colour | height << 8 */
    s32 w, h;                       /* the map's size; the grid's stride is in voxel_stride */
    const u16 *recip;
    u8 *page;
    s32 px, py;                     /* 16.16 tiles */
    s32 dx, dy;                     /* 2.14 */
    s32 eye, horizon;               /* height; the row the view is level at, which is how it looks down */
    s32 znear, zground, zhaze, zfar;    /* 16.16: first slice, first that can show flat ground, hazed ones, end */
    s32 pace, least;                /* a slice's depth: 3 * 65536 / eye makes it one row of ground; at least this */
    s32 people;
    s32 person_z[VOX_PEOPLE];
    u8 border[4];                   /* voxel tiles past the map's edge */
    u8 clip[COLS];                  /* by column: rows from here down are drawn */
    u8 person_clip[VOX_PEOPLE][COLS];
    u8 near[256], haze[256];        /* the palette, and hazed */
};

/* kanto3d-spans.s: some columns of a slice, fields as voxel_span loads them. */
struct Span {
    s32 x, y, sx, sy;
    const u8 *grid;
    const u16 *tiles;
    s32 inv, level;
    u8 *clip;
    u32 count;
    const u8 *colours;
    u8 *base;
};
void voxel_span(const struct Span *s);
extern u32 voxel_stride[];

/* kanto3d-voxel.c */
void hot_voxel(struct Voxel *v);
void hot_voxel_person(struct Voxel *v, u32 k, s32 centre, const u8 *tex, u32 width, u32 height, s32 base);

/* kanto3d-spans.s */
u32 march(struct Ray *ray);
void draw_columns(const struct Hit *hits, const u8 *counts, u32 columns, u32 bytes);
void floor_near_span(u8 *dst, const u8 *tex, const u8 *window, u32 uv, u32 duv, u32 count);
void floor_wide_span(u8 *dst, const u8 *tex, const u8 *window, u32 uv, u32 duv, u32 count);
void floor_far_span(u8 *dst, const u8 *tex, const u8 *window, u32 uv, u32 duv, u32 count);

/* kanto3d-hot.c */
void hot_compose(const u16 *e, u32 mode, const u32 *ground, u8 *out);
void hot_paint(const u32 *a, const u32 *b, u32 key, u32 *out);
void hot_cast(struct Hot *h);
void hot_floor(struct Hot *h);
void hot_sprite(struct Hot *h, s32 dist, s32 centre, const u8 *tex, u32 width, u32 height);

#endif
