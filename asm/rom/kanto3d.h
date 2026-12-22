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
#define MAX_ROWS    112             /* a battle's picture; tile graphics live right after row 100 of each page */
#define STRIDE      240
#define MAX_HITS    6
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
#define COMPOSE_BARE    4           /* what is under the overhead layer, without the ground */

/* A solid's shape. */
#define KIND_BOX        0           /* fills its cell */
#define KIND_THIN_H     1           /* a sheet through the cell's middle, west to east (fences) */
#define KIND_THIN_V     2           /* the same, north to south */
#define KIND_BILLBOARD  3           /* turns to the viewer (signs, bushes) */
#define KIND_TREE       4           /* does so too, about the middle of the two by two or three by two cells it stands on */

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
    s32 rx, ry;                     /* its way, 2.14 */
};

/* A wall as one column's ray met it. Within one face everything but `key` runs (nearly) straight
 * from column to column, so columns between two rays that met the same faces are interpolated. */
struct Face {
    u32 key;                        /* its cell, bits 30 and 31 for the side (SKIN_*); a tree's first cell */
    s32 d;                          /* 16.16 */
    s32 size;                       /* rows a tile there, 24.8 */
    s32 u;                          /* 4096 a cell */
    s32 ridge, rsize;               /* under a roof: how far its ridge is, and its size there */
    u16 id;
    u16 width;                      /* u goes from 0 to this across a run of the same, or a tree, and beyond beside it; 0: hidden */
};
#define MAX_FACES   7

/* The game draws a building from the south only. How its other sides look: a u32 by side << 8 | facade, 0 for just like
 * its front. The texel across is ^ TURN, then no farther from the wall's nearer end than KEEP, then ^ BACK: the corner's
 * post at both ends and one plain column of the wall all the way between them. */
#define SKIN_WEST   0
#define SKIN_EAST   1
#define SKIN_SOUTH  2
#define SKIN_NORTH  3
#define SKIN(id, turn, keep, back) ((id) | (turn) << 8 | (keep) << 16 | (u32)(back) << 24)
struct Faces { u32 n; struct Face face[MAX_FACES]; };

/* A column of the picture while faces are added to it, nearest first. place_run knows the order. */
struct Column {
    struct Hit *hit, *end;
    s32 limit;                      /* nothing farther can show */
    s16 floor_top;
    u16 zdist;
    u8 clip, zclip, done, gap;
};
typedef char column_size[sizeof(struct Column) == 20 ? 1 : -1];         /* eight are in the third block */

/* What all columns of one face share. */
struct FaceLook {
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
struct Hot;
/* One face over some columns: kanto3d-spans.s loads these in groups, so the order is its. */
struct Run {
    struct FaceLook look;
    s32 d, size, u;                 /* 72: at the first column, */
    struct Column *c;
    u8 *at;                         /* whose first byte this is */
    u32 width, wrap;                /* 92 */
    const u8 *occ;
    s32 level, eye;                 /* the horizon's row, 24.8; the eye's height: from cast_all() on the same */
    u32 front;
    s32 dd, ds, du;                 /* 116: from one column to the next */
    const struct Column *end;
    u32 texels, stride;             /* 132: of the wall, << 24; from one texel column to the next */
    const u8 *tex;                  /* 140: the wall's texture, where the wall starts in it */
    u8 *first;                      /* 144: `at` as it was */
    s32 ridge, rsize, dr, drs;      /* 148 */
    s32 dv_scale;                   /* 164: these too are cast_all()'s */
    s32 rows, horizon;
    const u16 *reach;
    const struct Hot *h;
    const u8 *(*texture)(const struct Hot *, const struct FaceLook *, u32);
    s32 (*roof)(const struct Hot *, struct Column *, const struct FaceLook *, s32, s32, u32, u8 *, const u8 *);
    u32 full;                       /* 192: how many columns are done now */
    u32 kept[4];                    /* 196 */
};
typedef char run_size[sizeof(struct Run) == 212 ? 1 : -1];
/* Add the face to every column it shows in. How many nothing behind it can show in any more. */
u32 place_run(struct Run *r);

/* A tree's cell, by the id in it. */
struct Part {
    u8 id;                          /* of its picture's first column of metatiles */
    u8 wide;                        /* and how many there are */
    s8 ox, oy;                      /* from the cell's middle to the tree's, in half tiles */
    s32 back;                       /* from its first cell to this one */
};

/* Something flat that stands on the floor and faces the viewer. */
struct Sprite {
    s32 dist, side;                 /* 16.16 */
    const u8 *tex;                  /* by columns */
    u32 width, height;              /* of the picture */
    u32 wide, tall;                 /* of the thing, 1/16 tiles */
    u32 mirror, lift;               /* 1/16 tiles off the ground */
    s32 end;                        /* no row from here down */
};
#define DECOR_R     4               /* cells around the viewer whose plants stand up */
#define PLANTS      8
struct Plant { const u8 *tex; u8 width, height, wide, tall, lift; };
struct Decor {
    const u8 *map;                  /* by cell: a plant << 4, | 0x80 where someone stands */
    s32 w, h;
    struct Plant plant[PLANTS];
    u32 people;
    struct { u32 cell; struct Sprite sprite; } person[16];
};

/* The third IWRAM block: hot_roof() and its kin, struct Hot's work, span()'s pairs, its faces. */
#define IWRAM3_BYTES 0x800
#define ROOF_BYTES   832

/* What the rays leave for the other passes, by column. */
struct Columns {
    u8 nhits[COLS + 1];
    u8 floor_top[COLS + 1];             /* first row where the floor shows */
    u8 sky_end[COLS + 1];               /* first row where the sky is hidden */
};

s32 hot_roof(const struct Hot *h, struct Column *c, const struct FaceLook *l, s32 top, s32 rsize, u32 u, u8 *at, const u8 *tex);
void hot_look(const struct Hot *h, const struct Face *f, struct FaceLook *l);
void hot_side(const struct Hot *h, const struct Face *f, struct FaceLook *l);
void hot_run(struct Face *f, const u8 *cell, s32 back);
void hot_ridge(const struct Hot *h, struct Face *f, s32 step);
const u8 *hot_texture(const struct Hot *h, const struct FaceLook *l, u32 strip);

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
    s32 centre;                     /* the column straight ahead, 24.8 */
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
    const u8 *front, *deep;         /* by id: the rows of its picture that stand upright; under a roof the
                                       cells it is deep, else 0 */
    const u32 *skin;                /* SKIN() */
    const u8 *high;                 /* by id: its height, 1/16 tiles; 0 for a tree, whose occ tells */
    u16 *zdist;                     /* by column, for people: first opaque solid, 8.8 tiles, */
    u8 *zclip;                      /* and the row its top is at */
    struct Hit *hits;               /* MAX_HITS per column */
    u8 *window;                     /* 32x32, IWRAM: floor slot of every cell around the player */
    u32 far_rows;                   /* rows under the horizon in the flat haze colour */
    u32 haze_colour;                /* that colour in both halves */
    const s16 *cam;                 /* tangent of each column's angle, 2.14; the last is only cast */
    struct Columns *columns;
    const struct Part *part;
    s32 squeeze;                    /* a tree three cells by two, seen from here: 24.8 of its width */
    struct Column *work;            /* eight of them, */
    struct Faces *faces;            /* and five of these: in the third IWRAM block */
    u32 murky;                      /* far walls have no shaded sides */
    u32 (*recip30)(const u16 *, u32), (*recip30_aside)(const u16 *, u32);
    void (*ridge)(const struct Hot *, struct Face *, s32);
    const u8 *(*texture)(const struct Hot *, const struct FaceLook *, u32);
    u32 (*march)(struct Ray *);
    void (*aim)(const struct Hot *, s32, struct Ray *);
    struct Run *shared;             /* span()'s */
    void (*run)(struct Face *, const u8 *, s32);
    void (*look)(const struct Hot *, const struct Face *, struct FaceLook *);
    void (*side)(const struct Hot *, const struct Face *, struct FaceLook *);
    s32 (*roof)(const struct Hot *, struct Column *, const struct FaceLook *, s32, s32, u32, u8 *, const u8 *);
};

/* The flyover's frame, in IWRAM after its code. Heights and texels: 16 a tile. */
#define VOX_ROWS    80
#define VOX_PEOPLE  6
#define BORDER_CELLS 14             /* more than BORDER_SPAN columns reach */
#define BORDER_SPAN 30
struct Voxel {
    const u8 *grid;                 /* voxel tile of every cell; both grids are near `tiles` */
    const u16 *tiles;               /* 8x8 of them each: colour | height << 8 */
    const u32 *walls;               /* by voxel tile: its side, 8 columns of 32 texels from height 0 up
                                       (0: its colour) | WALL_SIDES; or 0 */
    s32 tallest;                    /* height */
    s32 w, h;                       /* the map's size; the grid's stride is in voxel_stride, */
    s32 shift;                      /* and this is its log2 */
    const u16 *recip;
    u8 *page;
    s32 px, py;                     /* 16.16 tiles */
    s32 dx, dy;                     /* 2.14 */
    s32 eye, horizon;               /* height; the row the view is level at, which is how it looks down */
    s32 znear, zground, zhaze, zfar;    /* 16.16: first slice, first that can show flat ground, hazed ones, end */
    s32 pace, least;                /* a slice's depth: 3 * 65536 / eye makes it one row of ground; at least this */
    s32 people;
    s32 person_z[VOX_PEOPLE];
    const u8 *border;               /* a grid of what is past the map's edge, BORDER_CELLS around (0, 0) */
    u8 clip[COLS];                  /* by column: rows from here down are drawn */
    u8 person_clip[VOX_PEOPLE][COLS];
    volatile u32 *haze_switch;      /* voxel_haze, where it was copied, */
    u32 haze_off, haze_on;          /* and what goes there */
    u8 *near, *haze;                /* the palette, and hazed: 256 each, in the other IWRAM block */
};

/* kanto3d-spans.s: some columns of a slice, fields as voxel_span loads them. */
struct Span {
    s32 x, y, sx, sy;
    const u8 *base;                 /* page - STRIDE - 2 * (clip + 1): with r8 and a row, a pixel */
    const u16 *tiles;
    s32 inv, level;
    u8 *clip;
    u32 count;                      /* | the row of the greatest height << 16 */
    const u8 *colours;
    const u32 *walls;
    s32 wall_step;                  /* wall texels a row, 16.16 */
    s32 px, py;                     /* the eye, as x and y */
};
#define WALL_SIDES  0x40000000      /* its east and west sides run along y */
void voxel_span(const struct Span *s);
extern u32 voxel_stride[], voxel_haze[], voxel_hazed[];

/* kanto3d-voxel.c */
void hot_voxel(struct Voxel *v);
void hot_voxel_person(struct Voxel *v, u32 k, s32 centre, const u8 *tex, u32 width, u32 height, s32 base);

/* kanto3d-spans.s */
u32 march(struct Ray *ray);
void hot_aim(const struct Hot *h, s32 cam, struct Ray *ray);
void draw_column(u8 *dst, const u8 *tex, u32 v, u32 dv, u32 rows);
void draw_columns(const struct Hit *hits, const u8 *counts, u32 columns, u32 bytes);
void floor_near_span(u8 *dst, const u8 *tex, const u8 *window, u32 uv, u32 duv, u32 count);
void floor_wide_span(u8 *dst, const u8 *tex, const u8 *window, u32 uv, u32 duv, u32 count);
void floor_far_span(u8 *dst, const u8 *tex, const u8 *window, u32 uv, u32 duv, u32 count);

/* kanto3d-fight.h's picture, in tiles, and what its colours are chosen by. */
#define SHOT_W      36
#define SHOT_H      14
#define SHOT_SHADES 3
struct Counts { u16 seen[SHOT_SHADES][256], off[SHOT_SHADES][256]; };
void mix_sort(const u8 *page, u8 *which, struct Counts *n, u32 again);
void mix_pick(const u16 *all, const u16 *seen, u16 *off, u16 *pal, u8 *ink);

/* kanto3d-hot.c */
void hot_compose(const u16 *e, u32 mode, const u32 *ground, u8 *out);
u32 prep_nearest(const u16 *pal, u32 from, u32 to, u32 colour, s32 *how);
void prep_compose(const u16 *e, u32 mode, const u32 *ground, u8 *out);
u32 prep_lit(const u8 *px, const u16 *was, u8 *used);
u32 prep_drawn(const u8 *px);
void prep_measure(const u8 *px, u32 v, u8 *occ, u32 *open, u32 *gap);
u32 prep_common(u8 *px, u32 rows, const u16 *was, s32 *common);
void hot_paint(const u32 *a, const u32 *b, u32 key, u32 *out);
void cast(struct Hot *h, u32 col, struct Faces *list);
void span(struct Hot *h, u32 col, u32 bits, const struct Faces *a, const struct Faces *b, struct Faces *spare);
void hot_sprite(const struct Hot *h, const struct Sprite *s);
void hot_decor(const struct Hot *h, const struct Decor *d);
void hot_floor(struct Hot *h);
u32 recip30(const u16 *table, u32 x);
u32 recip30_aside(const u16 *table, u32 x);

#endif
