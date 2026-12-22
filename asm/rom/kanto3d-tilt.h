/* Kanto 3D, the live camera: the running game's own overworld seen from a camera that can lean.
 * Included by kanto3d.c. THUMB, run from ROM inside the VBlank hook; the field keeps playing.
 *
 * The field's text backgrounds become two affine ones in 256-colour tiles, and HBlank DMA gives every
 * scanline its own scale and origin. Straight down at the right height that is the game's picture to
 * the pixel; leaning back it is a perspective one (the tilt), and swooping to the player's eyes it
 * ends where first person starts (the flip). Sprites are moved to where their feet project and scaled
 * by affine matrices.
 *
 * An affine background has 256 tiles and no flips, so a town does not fit in one. BG3 is the ground,
 * under the sprites; BG2 is what covers the player (treetops, roofs), over them. Measured over every
 * town and seven other maps, leaning 27 degrees back: ground 211 combinations of tiles at most (Lavender 279), tops
 * 155 [docs/frlg_gift.md, Kanto 3D]. Combinations that make the same picture share a tile.
 *
 * VRAM: the ground's tiles take the message windows' pixels (charblock 2), free while no window is
 * open. The map name (tiles 1 to 0x36) and the message box (0x198 up) keep theirs, and show through a
 * change of video mode at their scanlines; anything else on BG0 sends us back to the flat picture
 * until it closes. The tops take the primary tileset's first 13 KiB, which nothing writes to between
 * two map loads (its animated tiles start at 416); a heap block keeps the original.
 * EWRAM: gDecompressionBuffer, only while the camera is on. A field move's cut-in and a script's Pokemon
 * picture are unpacked there: `mark` goes first, and the camera waits until the script is over.
 */

#define GROUND      0
#define TOPS        1
#define VT_GROUND_TILES 0x06008000
#define VT_GROUND_MAP   0x0600D000  /* 64x64, a ring */
#define VT_FIRST    28              /* 8bpp tiles 28..255 of charblock 2; the first is blank */
#define BORROWED    0x3400          /* bytes of charblock 0 */
#define TOPS_MAP    0x2000          /* in them: 64x64, then more tiles */
#define TOPS_CNT    (1 | 0 << 2 | 4 << 8 | 0x2000 | 2 << 14)
#define GROUND_CNT  (3 | 2 << 2 | 26 << 8 | 0x2000 | 2 << 14)
#define BG0_MAP     0x0600F800
#define GAME_REGS   ((const volatile u16 *)0x03000000)      /* sGpuRegBuffer, on every build */

/* The heap block: the game's tiles, then room to draw the tops off screen; once they are up that
 * room holds what the next picture is made of. */
#define BLOCK_BYTES (3 * BORROWED + 0x400)
#define STILL_PAGE  (240 * 80)
#define STILL_BYTES (STILL_PAGE + 1024)
#define SPARE       (VIEW->block + BORROWED)
#define TABLE_BYTES (sizeof(struct WideLine) * 161)
#define SPRITES     ((u16 *)(SPARE + 2 * BORROWED))

#define VIEW_MAGIC  0x4B33
struct View {                       /* small, and nobody else's: 0x0203FF5C to FF7D */
    u16 magic;
    u8 level;                       /* 0 flat, 1 and 2 leaning */
    u8 live;                        /* our HBlank DMA runs; read by the hook */
    u8 flip;                        /* FLIP_* */
    u8 go;                          /* GO_*: what callback1 does next */
    u8 keys;                        /* a chord is still down */
    u8 lean;                        /* from straight down, in 1/512 turns; eases to the level's */
    u8 dive;                        /* 0..64, to the player's eyes */
    u8 ready;                       /* struct Tilt holds this map */
    u8 wait;
    u8 hold;                        /* the game took struct Tilt's memory: not before it lets go of the player */
    u8 *block;                      /* our heap block, or 0 */
    u16 yaw;                        /* where the dive ends looking */
    u8 dark;                        /* frames the field has been hidden for the way out */
    u8 veil;                        /* VEIL_*: the field runs, unseen, on the way from 3D to 3D */
    u8 *still;                      /* the picture shown meanwhile, its colours, and the game's */
    u8 fight;                       /* FIGHT_* */
    u8 clock;                       /* frames of VEIL_FIGHT */
};
#define VIEW        ((volatile struct View *)0x0203FF5C)
#define VEIL_STILL  1               /* over a map's edge */
#define VEIL_BLACK  2               /* through a door */
#define VEIL_FIGHT  3               /* into a battle: the picture falls towards whoever jumped out */
#define FIGHT_READY 1               /* the ROM has a picture of where it will be, */
#define FIGHT_ON    2               /* and it is under way */
#define LIVE_FIGHT  2               /* `live` when the DMA is the battle's */
#define FLIP_IN     1
#define FLIP_OUT    2
#define FLIP_EYES   3               /* arrived */
#define GO_FIRST    1
#define GO_FLY      2

struct Line { u16 pa, pb, pc, pd; s32 x, y; };
struct Lines { struct Line tops, ground; };
struct WideLine { u32 regs[8]; struct Lines at; };              /* 0x04000000 to 3F */
struct Tiles {
    u32 key[256];                   /* bottom | top << 16 map entries of each tile */
    u8 find[512];                   /* key -> tile, open addressing */
    s32 count;                      /* the next one never used */
    s32 hole;                       /* past that, none before this one is free: a full set is asked often */
    u32 to;                         /* where they are drawn, and their map */
    u32 map;
    u8 head[64], next[256];         /* the still ones by a sum of their pixels: many keys make one picture */
};
#define TILT_MARK   0x544C4954
#define QUAD_LIKE   0x8000u         /* in a Quad's meta: no room for one of its tiles */
#define NO_ROOM     0xFFFD          /* a stamp: some of the cell's tiles are only like it */
struct Tilt {
    u32 mark;                       /* TILT_MARK until the game unpacks something here */
    u32 which;                      /* the table that is ready; the other is being written */
    struct Table {
        u32 wide;                   /* made of WideLines: a window is open */
        s32 x, y;                   /* what it was aimed at, */
        u32 pose;                   /* with which camera, */
        u32 regs;                   /* and a sum of its regs */
    } table[2];
    s32 scale[160];                 /* pixels of ground a screen pixel spans, 20.12; 0 is sky */
    s32 ahead[160];                 /* and how far ahead of the camera, 24.8 */
    u16 stamp[1024];                /* metatile drawn in each cell of the ring */
    struct Quad { u16 meta; u8 tile[8]; } quad[64];
    struct Tiles set[2];
    u16 sum[2][256];                /* of the pixels: the game's for animated ones, else as drawn */
    u32 from;                       /* the game's tiles 0 to 415 */
    s32 rx, ry;                     /* ring position of the map's (0, 0): crossing into the next map moves it */
    s32 cx, cy;                     /* the cell the camera is over */
    s32 row;                        /* next row of the ring to look at, */
    s32 passes;                     /* whole rounds */
    s32 behind;                     /* and how many are due since the last step */
    u32 *stack;                     /* room for hot_paint, */
    u32 painter;                    /* and whether it is there */
    u32 failed;                     /* a tile found no room */
    u32 sweep, swept, stuck;        /* what is left of a sweep, the sets it made room in, and that it made none */
    u32 outer[32];                  /* by metatile: someone may stand on one of its cells, or right in front */
    s32 scan;                       /* the ground is full for good: the next row of the map to look at for that, + 1; */
    u32 tight;                      /* then the others may go to the tops */
    u32 aimed;                      /* the first table is made */
    u32 pose;                       /* counts the camera's */
    s32 check;                      /* tile being checked for animation */
    s32 widen;                      /* how the kept cells spread to the north */
    const struct Layout *layout;
    s32 dcos, dsin;                 /* camera: pitch, */
    s32 fx, fy;                     /* looking, 2.14 */
    s32 height, back, focal;        /* 24.8, 24.8, pixels */
    u32 text;                       /* a window shows */
    u8 row_kind[21];                /* and what each row of tiles has of it */
    u16 map;
};
#define T           ((struct Tilt *)0x0201C000)
typedef char tilt_fits[sizeof(struct Tilt) <= 0x3F80 ? 1 : -1];
typedef char view_fits[sizeof(struct View) <= 0x22 ? 1 : -1];
typedef char table_fits[TABLE_BYTES <= BORROWED ? 1 : -1];

#define VMAP        ((const struct VMap *)HDR->vmap)
#define CAMERA      ((const volatile s32 *)(HDR->vmap + 0x10))      /* gFieldCamera; x, y in words 4, 5 */
#define CB1_OVERWORLD (HDR->cb2_overworld - 0x80)

static inline s32 sin14(u32 a);

static void fast_copy(void *to, const void *from, u32 bytes) {  /* CpuFastSet; multiples of 32 bytes */
    register const void *r0 __asm__("r0") = from;
    register void *r1 __asm__("r1") = to;
    register u32 r2 __asm__("r2") = bytes >> 2;
    __asm__ volatile("swi 0xC" : "+r"(r0), "+r"(r1), "+r"(r2) : : "r3", "memory", "cc");
}

/* ---- the game's heap [malloc.c] ------------------------------------------------------------- */

struct Block { u16 used, magic; u32 size; struct Block *prev, *next; };
#define HEAP        ((struct Block *)0x02000000)
#define HEAP_MAGIC  0xA3A3

/* The largest free block. */
static struct Block *heap_largest(void) {
    struct Block *b = HEAP, *best = 0;
    for (u32 i = 0; i < 256; i++) {
        if (b->magic != HEAP_MAGIC) return 0;
        if (!b->used && (!best || b->size > best->size)) best = b;
        b = b->next;
        if (b <= HEAP || (u32)b >= 0x0201C000) break;
    }
    return best;
}
/* Only between two frames of the main loop: it allocates too. */
static u8 *heap_take(u32 bytes) {
    struct Block *b = heap_largest();
    if (!b || b->size < bytes + 64) return 0;
    struct Block *n = (struct Block *)((u8 *)(b + 1) + b->size - bytes) - 1;     /* its far end */
    n->used = 1;
    n->magic = HEAP_MAGIC;
    n->size = bytes;
    n->prev = b;
    n->next = b->next;
    if (n->next != HEAP) n->next->prev = n;
    b->next = n;
    b->size -= bytes + sizeof *n;
    return (u8 *)(n + 1);
}
static void heap_give(u8 *p) {
    struct Block *b = HEAP, *const mine = (struct Block *)p - 1;
    for (u32 i = 0; b != mine; i++) {                           /* gone with a reset of the heap? */
        if (b->magic != HEAP_MAGIC || i == 256) return;
        b = b->next;
        if (b <= HEAP || (u32)b >= 0x0201C000) return;
    }
    if (!b->used || b->magic != HEAP_MAGIC || (b->size != BLOCK_BYTES && b->size != STILL_BYTES)) return;
    b->used = 0;
    struct Block *n = b->next;
    if (n != HEAP && !n->used) {
        b->size += sizeof *n + n->size;
        n->magic = 0;
        b->next = n = n->next;
        if (n != HEAP) n->prev = b;
    }
    if (b != HEAP && !b->prev->used) {
        b->prev->next = n;
        if (n != HEAP) n->prev = b->prev;
        b->magic = 0;
        b->prev->size += sizeof *b + b->size;
    }
}

/* ---- tiles --------------------------------------------------------------------------------- */

static inline const u32 *tile_4bpp(u32 entry) {
    entry = (entry & 0x3FF) << 5;
    return (const u32 *)(entry < BORROWED ? T->from + entry : 0x06000000 + entry);
}
/* What the game may redraw: 416 to 511 of the primary tiles, and the secondary ones from 736 (the first
 * it animates is 744; doors open in the last 8). Measured over the maps of groups 1 to 3. */
static int moves(u32 tile) { tile &= 0x3FF; return tile - 416 < 96 || tile >= 736; }
static int animated(u32 key) { return moves(key) || moves(key >> 16); }

static u32 tile_sum(u32 key) {
    const u32 *a = tile_4bpp(key), *b = tile_4bpp(key >> 16);
    const u32 s = a[1] + a[3] * 3 + a[4] * 5 + a[6] * 7 + b[2] + b[5] * 3;
    return (s ^ s >> 16) & 0xFFFF;
}

/* Both layers of a map tile as one 256-colour tile: hot_paint, from the stack of tilt_vblank (it is
 * IWRAM) while the game owns the rest; there from its first use in a frame. */
typedef void (*PaintFn)(const u32 *, const u32 *, u32, u32 *);
#define PAINT_WORDS 84
static void paint_to(u32 key, u32 *to) {
    if (!T->painter) {
        copy32(T->stack, __live_start, PAINT_WORDS * 4);
        T->painter = 1;
    }
    ((PaintFn)T->stack)(tile_4bpp(key), tile_4bpp(key >> 16), key, to);
}
static void paint(u32 set, u32 t) {
    const u32 key = T->set[set].key[t];
    paint_to(key, (u32 *)(T->set[set].to + (t << 6)));
    if (animated(key)) T->sum[set][t] = (u16)tile_sum(key);
}

static inline void chain(u32 set, u32 t) {                      /* a still tile, by its sum */
    struct Tiles *s = &T->set[set];
    u8 *head = &s->head[T->sum[set][t] & 63];
    s->next[t] = *head;
    *head = (u8)t;
}

/* The still tile that looks like `px`, or 0; *sum is what it goes by. */
static u32 twin(u32 set, const u32 *px, u32 *sum) {
    const struct Tiles *s = &T->set[set];
    u32 h = 0;
    for (u32 i = 0; i < 16; i++) h = (h ^ px[i]) * 0x01000193u;
    *sum = h >> 16;
    for (u32 t = s->head[h >> 16 & 63]; t; t = s->next[t]) {
        if (T->sum[set][t] != h >> 16) continue;
        const u32 *at = (const u32 *)(s->to + (t << 6));
        u32 i = 0;
        while (i < 16 && at[i] == px[i]) i++;
        if (i == 16) return t;
    }
    return 0;
}

static inline u32 blank_of(u32 set) { return set == GROUND ? VT_FIRST : 0; }
/* The tile after `t`: the tops' map lies among their tiles. */
static inline s32 after(u32 set, s32 t) { return set == TOPS && t == TOPS_MAP / 64 - 1 ? (TOPS_MAP + 0x1000) / 64 : t + 1; }
static inline s32 end_of(u32 set) { return set == GROUND ? 256 : BORROWED / 64; }

static void tiles_clear(u32 set, u32 to, u32 map) {
    struct Tiles *s = &T->set[set];
    s->to = to;
    s->map = map;
    s->count = s->hole = after(set, (s32)blank_of(set));
    fill32((void *)(to + (blank_of(set) << 6)), 0, 64);
    fill32((void *)map, blank_of(set) * 0x01010101u, 4096);
}

static u32 slot(u32 key) { return ((key ^ key >> 9 ^ key >> 19) * 0x9E3Bu >> 5) & 511; }

/* Forget the tiles no cell shows any more. True if there were some: then tiles_index() must follow. */
static int tiles_drop(u32 set) {
    struct Tiles *s = &T->set[set];
    u8 *const used = (u8 *)T->quad;                             /* room for it; empty again after */
    const u32 *g = (const u32 *)s->map, *const last = g + 1024;
    int any = 0;
    fill32(used, 0, 256);
    for (u32 was = ~*g; g < last; g++) {
        const u32 v = *g;
        if (v == was) continue;                                 /* most of it is blank */
        was = v;
        used[v & 255] = used[v >> 8 & 255] = used[v >> 16 & 255] = used[v >> 24] = 1;
    }
    for (s32 t = after(set, (s32)blank_of(set)); t < s->count; t = after(set, t))
        if (s->key[t] && !used[t]) { s->key[t] = 0; any = 1; }
    s->hole = after(set, (s32)blank_of(set));
    fill32(T->quad, 0, sizeof T->quad);
    return any;
}

static void tiles_index(u32 set) {
    struct Tiles *s = &T->set[set];
    fill32(s->find, 0, sizeof s->find);
    fill32(s->head, 0, sizeof s->head);
    for (s32 t = after(set, (s32)blank_of(set)); t < s->count; t = after(set, t)) {
        if (!s->key[t]) continue;
        u32 i = slot(s->key[t]);
        while (s->find[i]) i = (i + 1) & 511;
        s->find[i] = (u8)t;
        if (!animated(s->key[t])) chain(set, (u32)t);
    }
}

#define FULL        256
static u32 tile_for(u32 set, u32 bottom, u32 top) {
    struct Tiles *s = &T->set[set];
    if (!(bottom & 0x3FF)) bottom = 0;
    if (!(top & 0x3FF)) top = 0;
    const u32 key = bottom | top << 16;
    if (!key) return blank_of(set);
    u32 i = slot(key);
    for (; s->find[i]; i = (i + 1) & 511) if (s->key[s->find[i]] == key) return s->find[i];
    u32 px[16], sum;
    const int still = !animated(key);
    if (still) {
        paint_to(key, px);
        const u32 same = twin(set, px, &sum);
        if (same) return same;
    }
    const s32 end = end_of(set);
    s32 t = s->count;
    if (t < end) s->count = after(set, t);
    else {
        for (t = s->hole; t < end && s->key[t]; t = after(set, t)) {}
        s->hole = t;
        if (t >= end) return FULL;
    }
    s->key[t] = key;
    s->find[i] = (u8)t;
    if (still) {
        copy32((void *)(s->to + ((u32)t << 6)), px, sizeof px);
        T->sum[set][t] = (u16)sum;
        chain(set, (u32)t);
    } else paint(set, (u32)t);
    return (u32)t;
}

/* When a set is full: some tile of the same ground, or at least of its colours, or any: blank is black. */
static u32 like(u32 set, u32 bottom) {
    const struct Tiles *s = &T->set[set];
    u32 best = blank_of(set), alike = 0;
    for (s32 t = after(set, (s32)best); t < end_of(set); t = after(set, t)) {
        if (!s->key[t]) continue;
        if ((s->key[t] ^ bottom) << 22 == 0) return (u32)t;
        const u32 near = (s->key[t] ^ bottom) & 0xF000 ? 1 : 2;
        if (near > alike) { alike = near; best = (u32)t; }
    }
    return best;
}

/* A few more rows of the map looked at for `outer`. A town like Lavender has more ground than the ground has tiles, and
 * room among the tops: what nobody is ever in front of can go there and hide no one. */
static void outer_scan(s32 rows) {
    const struct VMap *const vm = VMAP;
    const s32 w = vm->w;
    for (; rows && T->scan <= vm->h; rows--, T->scan++) {
        const u16 *const row = vm->map + (T->scan - 1) * w, *const south = T->scan < vm->h ? row + w : 0;
        for (s32 x = 0; x < w; x++) {
            const u32 m = row[x] & 0x3FF, open = m != NO_META && !(row[x] & 0xC00);
            if (open || (south && (south[x] & 0x3FF) != NO_META && !(south[x] & 0xC00))) T->outer[m >> 5] |= 1u << (m & 31);
        }
    }
    if (T->scan <= vm->h) return;
    T->scan = 0;
    T->tight = 1;
    fill32(T->stamp, 0xFFFFFFFF, sizeof T->stamp);              /* all of it again, each cell in its place */
    fill32(T->quad, 0, sizeof T->quad);
    T->failed = T->stuck = 0;
    T->row = 0;
    T->behind = 32;
    if (!VIEW->live) T->passes = 0;
}
#define TOPS_SPARE  12              /* tiles the tops keep for what is theirs */

/* ---- cells --------------------------------------------------------------------------------- */

/* The tiles of metatile `m`, both layers; a small table of the last ones. */
static const u8 *quads(u32 m) {
    struct Quad *c = &T->quad[(m ^ m >> 6) & 63];
    if ((c->meta & ~QUAD_LIKE) == m + 1) return c->tile;
    const struct Tileset *from = T->layout->tilesets[m >= PRIMARY_TILES];
    const u32 k = m >= PRIMARY_TILES ? m - PRIMARY_TILES : m;
    const u16 *e = from->metatiles + k * 8;
    const u32 over = ((from->attributes[k] >> 29) & 3) != 1;    /* its top layer covers the player */
    c->meta = (u16)(m + 1);
    const u32 inner = !over && T->tight && !(T->outer[m >> 5] >> (m & 31) & 1);
    for (u32 q = 0; q < 4; q++) {
        if (inner && T->set[TOPS].count < end_of(TOPS) - TOPS_SPARE) {
            const u32 up = tile_for(TOPS, e[q], e[q + 4]);
            if (up != FULL) { c->tile[q] = VT_FIRST; c->tile[q + 4] = (u8)up; continue; }
        }
        u32 a = tile_for(GROUND, e[q], over ? 0 : e[q + 4]);
        u32 b = over ? tile_for(TOPS, 0, e[q + 4]) : 0;
        if (b == FULL) {                                        /* one layer then; whoever walks here is not hidden */
            b = 0;
            a = tile_for(GROUND, e[q], e[q + 4]);
        } else if (a == FULL && !over) {                        /* or it hides whoever stands before it */
            b = tile_for(TOPS, e[q], e[q + 4]);
            if (b == FULL) b = 0;
            else a = VT_FIRST;
        }
        if (a == FULL) {
            a = like(GROUND, e[q]);
            c->meta |= QUAD_LIKE;                               /* try again after a sweep that makes room */
            T->failed = 1;
        }
        c->tile[q] = (u8)a;
        c->tile[q + 4] = (u8)b;
    }
    return c->tile;
}

/* On screen, and too far down it to start on more: the next VBlank has to find us done, or the HBlank DMA runs off its
 * table and the picture is a frame of garbage. */
static int late(u32 line) { return VIEW->live && REG_VCOUNT - line < 160 - line; }

/* Bring one row of the ring up to date, `oy` cells south of the camera; at most `most` cells of it.
 * True when it is. */
static int row_draw(s32 oy, u32 *most) {
    const struct VMap *vm = VMAP;
    const int wide = T->widen > 8;
    s32 half = wide ? 13 : oy < 0 ? 9 + ((4 - oy * T->widen) >> 3) : 9;         /* what the camera can see */
    if (half > 13) half = 13;
    if (oy < (wide ? -13 : -11) || oy > (wide ? 13 : 6)) half = -1;
    const s32 cx = T->cx, y = T->cy + oy, w = vm->w;
    const u16 *const map = (u32)y < (u32)vm->h ? vm->map + y * w : 0;
    const u32 ry = (u32)(y + T->ry) & 31, rx = (u32)(cx + T->rx);
    u16 *const stamp = T->stamp + (ry << 5);
    for (s32 ox = -16; ox < 16; ox++) {
        u32 m = 0xFFFE;
        if (ox >= -half && ox <= half) {
            const s32 x = cx + ox;
            const int inside = map && (u32)x < (u32)w;
            if (!inside && stamp[(rx + (u32)ox) & 31] < NO_META) continue;     /* of the map we came from */
            m = inside ? map[x] & 0x3FF : NO_META;
            if (m == NO_META) m = T->layout->border[((x + 1) & 1) + ((y + 1) & 1) * 2] & 0x3FF; /* [fieldmap.c GetBorderBlockAt] */
        }
        const u32 i = (rx + (u32)ox) & 31;
        if (stamp[i] == m || stamp[i] == NO_ROOM) continue;
        if (!*most || late(64)) return 0;
        --*most;
        const u32 at = (ry << 7) + (i << 1);
        volatile u16 *g = (volatile u16 *)(T->set[GROUND].map + at), *t = (volatile u16 *)(T->set[TOPS].map + at);
        if (m == 0xFFFE) {
            stamp[i] = (u16)m;
            g[0] = g[32] = VT_FIRST * 0x101;
            t[0] = t[32] = 0;
            continue;
        }
        const u8 *q = quads(m);
        stamp[i] = T->quad[(m ^ m >> 6) & 63].meta & QUAD_LIKE ? NO_ROOM : (u16)m;
        g[0] = (u16)(q[0] | q[1] << 8);
        g[32] = (u16)(q[2] | q[3] << 8);
        t[0] = (u16)(q[4] | q[5] << 8);
        t[32] = (u16)(q[6] | q[7] << 8);
    }
    return 1;
}

/* Some rows of the ring, round and round: after a step what came into view, and at leisure all of it,
 * for the game changes the map under us (a tree cut, a gate, the next map loading). */
static __attribute__((noinline)) void rows_draw(u32 rows, u32 cells) {
    if (late(64)) return;
    if (T->scan) { outer_scan(VIEW->live ? 1 : 4); return; }
    if (T->sweep) {                                             /* a bit a frame: past the next VBlank, the HBlank DMA would */
        const u32 set = --T->sweep >> 1;                        /* run off its table */
        if (T->sweep & 1) {
            if (tiles_drop(set)) T->swept |= 1u << set;
            return;
        }
        if (T->swept >> set & 1) tiles_index(set);
        if (T->sweep) return;
        if (T->swept) {
            for (u32 i = 0; i < 1024; i++) if (T->stamp[i] == NO_ROOM) T->stamp[i] = 0xFFFF;
            T->failed = 0;
            if (!VIEW->live) T->row = T->passes = 0;            /* and they are drawn before anyone sees the ground */
        } else {                                                /* all are in use: not again before the next step */
            T->stuck = 1;
            if (!T->tight) T->scan = 1;
        }
        T->swept = 0;
        return;
    }
    for (; rows; rows--) {
        if (!row_draw(T->row - 16, &cells)) return;
        if (T->behind) T->behind--;
        if (++T->row < 32) continue;
        T->row = 0;
        T->passes++;
        if (T->failed && !T->stuck) {
            T->sweep = 4;
            return;
        }
    }
}

/* Where the field's camera is: the pixel of the map grid under the screen's middle. */
static void camera_at(s32 *x, s32 *y) {
    const s16 *pos = *(const s16 *const *)HDR->sb1ptr;
    const s32 sx = CAMERA[4], sy = CAMERA[5];                   /* pos moves on as a step starts */
    *x = pos[0] * 16 + 120 + (sx > 0 ? sx - 16 : sx < 0 ? sx + 16 : 0);
    *y = pos[1] * 16 + 120 + (sy > 0 ? sy - 16 : sy < 0 ? sy + 16 : 0);
}

/* ---- the camera ---------------------------------------------------------------------------- */

static s32 ease(s32 t) { return t * t * (192 - 2 * t) >> 10; }  /* 0..64 -> 0..256, soft at both ends */

/* a * 2^shift / x for a < 2^16, x > 0, to 16 bits. */
static u32 over_(u32 a, u32 x, s32 shift) {
    s32 s = 36 - shift;
    while (x >= 1u << 21) { x >>= 1; s++; }
    while (x < 1u << 16) { x <<= 4; s -= 4; }
    while (x < 1u << 20) { x <<= 1; s--; }
    const u32 i = (x >> 10) - 1024, f = x & 1023;
    const u32 r = RECIP[i], next = i == 1023 ? 32768 : RECIP[i + 1];
    const u32 p = a * (r - ((r - next) * f >> 10));
    return s >= 0 ? p >> s : p << -s;
}

/* From the lean and the dive to a camera, and from that to what each scanline sees. */
static void camera_set(void) {
    const s32 dive = ease(VIEW->dive);
    const s32 pitch = (0x4000 - VIEW->lean * 0x80) * (256 - dive) >> 8;         /* from the horizon down */
    const s32 focal = 200 - (29 * dive >> 8);
    const s32 distance = focal * (256 - dive);                  /* 24.8 */
    const s32 turn = (s16)(VIEW->yaw - 0xC000) * dive >> 8;
    const u32 yaw = (0xC000 + (u32)turn) & 0xFFFF;
    T->dsin = sin14((u32)pitch);
    T->dcos = sin14((u32)pitch + 0x4000);
    T->fx = sin14(yaw + 0x4000);
    T->fy = sin14(yaw);
    T->focal = focal;
    T->pose++;
    T->height = (distance * T->dsin >> 14) + (2700 * dive >> 8);        /* the eyes: 0.66 tiles up */
    T->back = distance * T->dcos >> 14;
    T->widen = VIEW->flip ? 32 : VIEW->level == 2 ? 4 : 3;
    const s32 far = VIEW->flip ? 13 * 16 * 256 : 0x7FFFFFFF;
    for (s32 row = 0; row < 160; row++) {
        const s32 up = 80 - row;
        const s32 fall = focal * T->dsin - up * T->dcos;        /* .14 */
        T->scale[row] = 0;
        if (fall < 40000) continue;
        const s32 s = (s32)over_((u32)T->height, (u32)fall, 18);        /* 20.12 */
        const s32 y = (s >> 2) * ((focal * T->dcos + up * T->dsin) >> 8) >> 8;           /* 24.8 */
        if (y > far || s > 40 << 12) continue;
        T->scale[row] = s;
        T->ahead[row] = y;
    }
}

static inline u32 *table_of(u32 k) { return (u32 *)(SPARE + (k ? BORROWED : 0)); }

/* What each scanline sees, for the camera over pixel (px, py) of the map: the table for the next frame.
 * With a window open the scanlines also differ in video mode, for BG0 needs mode 0 or 1. */
static __attribute__((noinline)) void aim(s32 px, s32 py) {
    const s32 fx = T->fx, fy = T->fy;
    const s32 gx = (px << 8) - (fx * (T->back >> 4) >> 10) + (T->rx << 12);
    const s32 gy = (py << 8) - (fy * (T->back >> 4) >> 10) + (T->ry << 12);
    const u32 k = T->which ^ 1, wide = T->text;
    struct Table *const t = &T->table[k];
    u32 *const base = table_of(k), *const at = base + (wide ? 8 : 0);
    const u32 stride = wide ? 16 : 8;
    const s32 ex = gx - t->x, ey = gy - t->y;
    if (t->pose == T->pose && t->wide == wide && !VIEW->flip) { /* the same camera, elsewhere */
        s32 *o = (s32 *)at + 2;
        if (ex | ey) for (u32 row = 0; row < 160; row++, o += stride) {
            const s32 x = o[0] + ex, y = o[1] + ey;
            o[0] = o[4] = x;
            o[1] = o[5] = y;
        }
    } else {
        const s32 sky_x = ((T->cx + T->rx + 16) << 12) + 1024, sky_y = ((T->cy + T->ry + 16) << 12) + 1024;
        u32 *o = at;
        for (u32 row = 0; row < 160; row++, o += stride) {
            const s32 s = T->scale[row];
            s32 pa = 0, pc = 0, x = sky_x, y = sky_y;           /* sky: the ring's far side is always blank */
            if (s) {
                const s32 a = T->ahead[row] >> 2;
                pa = -(fy * s >> 14);                           /* the right hand is (-fy, fx) */
                pc = fx * s >> 14;
                x = gx + (fx * a >> 12) - (120 * pa >> 4);
                y = gy + (fy * a >> 12) - (120 * pc >> 4);
            }
            o[0] = o[4] = (u16)(pa >> 4);                       /* PA, PB */
            o[1] = o[5] = (u16)(pc >> 4);
            o[2] = o[6] = (u32)x;
            o[3] = o[7] = (u32)y;
        }
        t->regs = 0;
    }
    t->x = gx;
    t->y = gy;
    t->pose = T->pose;
    t->wide = wide;
    T->which = k;
    if (!wide) return;

    const u32 dispcnt = GAME_REGS[0] & 0xE0F8, scroll = GAME_REGS[0x12 / 2] & 7;
    u32 regs[8], sum = dispcnt + 1;
    regs[1] = REG16(4) & 0xFFF8;
    regs[2] = GAME_REGS[4] | (u32)GAME_REGS[5] << 16;
    for (u32 i = 4; i < 8; i++) regs[i] = GAME_REGS[i * 2] | (u32)GAME_REGS[i * 2 + 1] << 16;
    for (u32 i = 1; i < 8; i++) if (i != 3) sum = sum * 33 + regs[i];
    for (u32 i = 0; i < 21; i++) sum = sum * 3 + T->row_kind[i];
    if (t->regs == sum) return;
    t->regs = sum;
    u32 *o = base;
    for (u32 row = 0; row <= 160; row++, o += 16) {             /* one is loaded after the last line too */
        const u32 kind = T->row_kind[(row + scroll) >> 3];
        o[0] = dispcnt | 0x1D00 | (kind ? 1 : 2);               /* always on: a layer takes lines to come back */
        o[1] = regs[1];
        o[2] = regs[2];
        o[3] = (kind ? GROUND_CNT : TOPS_CNT) | (u32)GROUND_CNT << 16;
        o[4] = regs[4];
        o[5] = regs[5];
        o[6] = regs[6];
        o[7] = regs[7];
    }
}

/* The registers for the line the beam is on (the first, unless the game's own VBlank work ran over),
 * and HBlank DMA for the others. */
static void ground_dma(void) {
    const u32 wide = T->table[T->which].wide, words = wide ? 16 : 8;
    REG_DMA0CNT_H = 0;
    if (!wide) {
        REG_BG2CNT = TOPS_CNT;
        REG16(0x0E) = GROUND_CNT;
        REG_DISPCNT = (GAME_REGS[0] & 0xE0F8) | 0x1D02;
    }
    const u32 beam = REG16(6);
    const u32 *const line = table_of(T->which) + (beam < 159 ? beam * words : 0);
    volatile u32 *const to = (volatile u32 *)(wide ? 0x04000000 : 0x04000020);
    for (u32 i = 0; i < words; i++) to[i] = line[i];
    REG32(0xB0) = (u32)(line + words);
    REG32(0xB4) = (u32)to;
    REG32(0xB8) = 0xA6600000 | words;                           /* HBlank, repeat, 32 bits, reload the target */
}

/* Every sprite to where its feet are in the new picture, for the next VBlank. */
static __attribute__((noinline)) void aim_sprites(void) {
    static const u8 WIDE[12] = {8, 16, 32, 64, 16, 32, 32, 64, 8, 8, 16, 32};
    static const u8 TALL[12] = {8, 16, 32, 64, 8, 8, 16, 32, 16, 32, 32, 64};
    const u16 *in = (const u16 *)(HDR->gmain + 0x38);
    u16 *const oam = SPRITES, *out = oam;
    fast_copy(oam, in, 1024);
    u16 matrix[20];
    u32 made = 0;
    s32 foot = 0;                                               /* of the pieces of one figure */
    for (u32 i = 0; i < 128; i++, in += 4, out += 4) {
        const u32 a0 = in[0], a1 = in[1];
        s32 oy = a0 & 255;
        const u32 shape = a0 >> 14;
        if ((oy >= 160 && oy < 192 && !(a0 & 0x100)) || (a0 & 0x300) == 0x200 || shape == 3) continue;
        const u32 size = shape * 4 + (a1 >> 14);
        const s32 w = WIDE[size], h = TALL[size];
        if (w == 64) continue;                                  /* fog, clouds: on the lens */
        if (oy >= 160) oy -= 256;
        const s32 ox = (s32)(a1 << 23) >> 23;
        const u32 grow = (a0 & 0x300) == 0x300;
        const s32 half_w = grow ? w : w >> 1, tall = grow ? h * 2 : h;
        if (!foot) {
            foot = oy + tall;
            const u16 *next = in + 4;                           /* another piece right under it */
            for (u32 k = i + 1; k < 128 && (s32)(next[0] & 255) == (foot & 255) && !((next[1] ^ a1) & 511)
                 && !((next[2] ^ in[2]) & 0xF000) && !(next[0] & 0x100); k++, next += 4) {
                const s32 more = TALL[(next[0] >> 14 & 3) * 4 + (next[1] >> 14)];
                if (foot + more - oy > 32) break;               /* no: somebody else */
                foot += more;
            }
        }
        const s32 feet = foot, above = feet - (oy + tall);      /* how far this piece is over the ground */
        if (!above) foot = 0;
        const s32 east = ox + half_w - 120, south = feet - 2 - 80;
        const s32 ahead = (((east * T->fx + south * T->fy) >> 6) + T->back);    /* 24.8 */
        const s32 side = (south * T->fx - east * T->fy) >> 6;
        const s32 z = (ahead * (T->dcos >> 2) + T->height * (T->dsin >> 2)) >> 12;
        if (z < 14 * 256) { out[0] = 0x200; continue; }
        const s32 rise = (ahead * (T->dsin >> 2) - T->height * (T->dcos >> 2)) >> 12;
        s32 scale = (s32)over_((u32)T->focal, (u32)z, 16);         /* 8.8 */
        if (scale > 512) { out[0] = 0x200; continue; }
        const s32 sx = 120 + (side * scale >> 16), sy = 80 - (rise * scale >> 16);
        const int plain = scale > 240 && scale < 274;
        if (plain) scale = 256;
        const s32 my = sy + 2 * scale / 256 - ((above + (tall >> 1)) * scale >> 8);        /* middle */
        if (sx < -64 || sx > 304 || my < -64 || my > 224) { out[0] = 0x200; continue; }
        if (plain || (a0 & 0x100)) {                            /* as it is; reflections have their own matrix */
            out[0] = (u16)((a0 & 0xFF00) | ((u32)(my - (tall >> 1)) & 255));
            out[1] = (u16)((a1 & 0xFE00) | ((u32)(sx - half_w) & 511));
            continue;
        }
        const u32 want = ((over_(256, (u32)scale, 8) + 4) & ~7u) | (a1 >> 12 & 1);       /* 256 / scale, 8.8 */
        u32 k = 0;
        while (k < made && matrix[k] != want) k++;
        if (k == made) {
            if (made == 20) k = 19;
            else {
                matrix[made++] = (u16)want;
                u16 *m = oam + (12 + k) * 16;
                const u16 p = (u16)(want & ~7u);
                m[3] = (want & 1) ? (u16)-p : p;
                m[7] = m[11] = 0;
                m[15] = p;
            }
        }
        out[0] = (u16)((a0 & 0xFC00) | 0x300 | ((u32)(my - h) & 255));
        out[1] = (u16)((a1 & 0xC000) | (12 + k) << 9 | ((u32)(sx - w) & 511));
    }
}

/* ---- on and off ---------------------------------------------------------------------------- */

/* What BG0 shows, by row of tiles: anything or nothing. True when our tiles or the
 * missing tops would be in its way. Until we are on screen anything is, and `T` is somebody else's
 * (a game being saved from the menu goes through the same buffer). */
static __attribute__((noinline)) int windows(void) {
    const int on = VIEW->live;
    const u32 scroll = (GAME_REGS[0x12 / 2] >> 3) & 31;
    u32 any = 0, part = 0, clash = 0;
    const u32 first = VT_FIRST * 2, last = on ? (u32)T->set[GROUND].count * 2 : 0;
    for (u32 r = 0; r < 21; r++) {
        const u32 *e = (const u32 *)(BG0_MAP + (((r + scroll) & 31) << 6));
        u32 n = 0;
        if (!((e[0] | e[1] | e[2] | e[3] | e[4] | e[5] | e[6] | e[7] | e[8] | e[9] | e[10] | e[11] | e[12] | e[13] | e[14]) & 0x03FF03FF)) {
            if (on) T->row_kind[r] = 0;
            continue;
        }
        for (u32 i = 0; i < 15; i++) {
            const u32 v = e[i] & 0x03FF03FF;
            if (!v) continue;
            const u32 a = v & 0xFFFF, b = v >> 16;
            n += (a != 0) + (b != 0);
            clash |= (a >= first && a < last) | (b >= first && b < last);
        }
        if (on) T->row_kind[r] = n != 0;
        any |= n;
        part += n && n < 30;
    }
    if (!on) return any != 0;
    T->text = any != 0;
    return clash || part > 5;
}

static void flat(int restore) {                                 /* the game's picture back */
    if (VIEW->live) {
        REG_DMA0CNT_H = 0;
        VIEW->live = 0;
        if (restore) {
            REG_DISPCNT = GAME_REGS[0];
            for (u32 i = 4; i < 16; i++) REG16(i * 2) = GAME_REGS[i];
            fast_copy((void *)0x06000000, VIEW->block, BORROWED);
        }
    }
    VIEW->ready = 0;
}

static void tilt_open(void) {
    fill32(T, 0, sizeof(struct Tilt) & ~3u);
    T->mark = TILT_MARK;
    fill32(T->stamp, 0xFFFFFFFF, sizeof T->stamp);
    T->layout = ((const struct MapHeader *)HDR->map_header)->layout;
    s32 x, y;
    camera_at(&x, &y);
    T->cx = x >> 4;
    T->cy = y >> 4;
    T->from = 0x06000000;
    tiles_clear(GROUND, VT_GROUND_TILES, VT_GROUND_MAP);
    tiles_clear(TOPS, (u32)SPARE, (u32)SPARE + TOPS_MAP);
    T->map = *(const u16 *)(*(const u8 *const *)HDR->sb1ptr + 4);
    T->pose = 1;                                                /* the first table is 1: 0 lies under the tops */
    camera_set();
    VIEW->ready = 1;
}

/* Everything is drawn: the game's tiles go to the block, */
static void tilt_keep(void) {
    fast_copy(VIEW->block, (const void *)0x06000000, BORROWED);
    T->from = (u32)VIEW->block;
}
/* and the tops take their place, */
static void tilt_start(void) {
    static const u16 PART[3][2] = {{TOPS_MAP, 0x1000}, {0, TOPS_MAP}, {TOPS_MAP + 0x1000, BORROWED - TOPS_MAP - 0x1000}};
    for (u32 i = 0; i < 3; i++) {                               /* CpuFastSet is not done by the first line; the map first */
        REG32(0xD4) = (u32)SPARE + PART[i][0];
        REG32(0xD8) = 0x06000000 + PART[i][0];
        REG32(0xDC) = 0x84000000 | PART[i][1] / 4u;
    }
    T->set[TOPS].to = 0x06000000;
    T->set[TOPS].map = 0x06000000 + TOPS_MAP;
}

static int view_step(void) {                                    /* ease towards what is asked; true if anything moved */
    volatile struct View *v = VIEW;
    const u32 before = v->lean | (u32)v->dive << 8 | (u32)v->flip << 16;
    if (v->flip == FLIP_IN) {
        if (v->dive < 62) v->dive += 2;
        else { v->dive = 64; v->flip = FLIP_EYES; }
    } else if (v->flip == FLIP_OUT) {
        if (v->wait) v->wait--;
        else if (v->dive > 2) v->dive -= 2;
        else v->dive = v->flip = 0;
    }
    static const u8 LEAN[3] = {0, 38, 57};                      /* 0, 27 and 40 degrees */
    const s32 way = LEAN[v->level] - v->lean, by = way < 0 ? -way : way;
    const s32 step = by > 12 ? 3 : (by + 3) >> 2;
    v->lean = (u8)(v->lean + (way < 0 ? -step : step));
    return before != (v->lean | (u32)v->dive << 8 | (u32)v->flip << 16);
}

static __attribute__((noinline)) void tiles_animate(void) {     /* water, flowers */
    for (u32 n = 0, drawn = 0; n < 32 && drawn < 4; n++) {
        const u32 set = (u32)T->check >> 8, t = T->check & 255;
        const u32 key = T->set[set].key[t];
        if (key && animated(key) && tile_sum(key) != T->sum[set][t]) { paint(set, t); drawn++; }
        if (++T->check == 256 + BORROWED / 64) T->check = VT_FIRST + 1;
    }
}

static void tilt_frame(u32 idle);
/* Each VBlank, after the game's own. */
static void tilt_vblank(u32 idle) {
    tilt_frame(idle);
    volatile struct View *v = VIEW;
    if (v->flip != FLIP_OUT || v->live) { v->dark = 0; return; }
    /* The field is back: not a word yet. But a dark cave's circle of light never lets the camera up, and a
     * window or a full heap may not. */
    const int field = ((const volatile u32 *)HDR->gmain)[1] == HDR->cb2_overworld;
    if (field && ((REG_DMA0CNT_H & 0x8000) || (idle && ++v->dark > 60))) {
        v->flip = v->dive = v->dark = 0;
        REG_DISPCNT = GAME_REGS[0];
    } else REG_DISPCNT = GAME_REGS[0] & 0xE0F8;
}
static void tilt_frame(u32 idle) {
    volatile struct View *v = VIEW;
    const int field = ((const volatile u32 *)HDR->gmain)[1] == HDR->cb2_overworld;
    if (!field || !(v->level || v->lean || v->flip) || (REG_DMA0CNT_H & 0x8000)) {     /* or a scanline effect */
        flat(field);
        if (v->block && idle) { heap_give(v->block); v->block = 0; }
        return;
    }
    if (v->ready && T->mark != TILT_MARK) {
        flat(1);
        v->lean = 0;
        v->hold = 1;
    }
    if (v->hold) {
        if (*(const volatile u8 *)HDR->field_lock) return;
        v->hold = 0;
    }
    if (v->live) ground_dma();                                  /* what the last frame got ready */
    if (windows()) {
        flat(1);
        if (v->flip != FLIP_OUT) v->lean = 0;
        return;
    }
    if (!v->block) {
        if (!idle) return;
        v->block = heap_take(BLOCK_BYTES);
        if (!v->block) return;
    }
    if (!v->ready) tilt_open();
    u32 code[PAINT_WORDS];
    T->stack = code;
    T->painter = 0;
    s32 x, y;
    camera_at(&x, &y);
    const u16 map = *(const u16 *)(*(const u8 *const *)HDR->sb1ptr + 4);
    if (map != T->map && !idle) return;                         /* halfway into the next map: pos is a step behind */
    const s32 dx = (x >> 4) - T->cx, dy = (y >> 4) - T->cy;
    T->cx += dx;
    T->cy += dy;
    if (dx | dy) T->stuck = 0;
    if (map != T->map) {                                        /* walked over a map's edge: the grid's coordinates */
        T->map = map;                                           /* jump, the ground */
        T->rx -= dx + (CAMERA[4] < 0);                          /* does not, but for a first pixel west or north */
        T->ry -= dy + (CAMERA[5] < 0);
        T->layout = ((const struct MapHeader *)HDR->map_header)->layout;
        T->row = 0;
        T->scan = 0;
        T->tight = 0;
        fill32(T->outer, 0, sizeof T->outer);
    }
    if (!T->passes) {
        rows_draw(5, 60);
        if (T->passes) tilt_keep();
        return;
    }
    if (!v->live) {
        if (T->sweep || T->scan) { rows_draw(0, 0); return; }
        if (T->aimed++) {                                       /* before the beam is back at the top, */
            v->live = 1;
            ground_dma();
            tilt_start();
        }
        aim(x, y);                                              /* which this is too long for */
        if (v->live) aim_sprites();
        return;
    }
    fast_copy((void *)OAM, SPRITES, 1024);
    if (v->dive) {                                              /* the sky over the horizon */
        const u32 type = ((const struct MapHeader *)HDR->map_header)->type;
        const u32 light = v->flip == FLIP_OUT && v->wait ? 32 - v->wait * 3u : v->dive >> 1;
        if (type != 4 && type != 8 && type != 9) BG_PAL[0] = (u16)mix(0, 0x7F9A, light);
    }
    /* The rest may run into the picture. */
    if (view_step()) camera_set();
    aim(x, y);
    aim_sprites();
    if (dx || dy) {                                             /* the window is a cell larger than the view: */
        T->behind = dy > 0 ? 32 : 20;                           /* there is time until the next step */
        T->row = dy > 0 ? 20 : 4;                               /* 4 cells south, or 12 north */
    }
    rows_draw(v->flip ? 4 : T->behind ? 4 : 1, v->flip ? 40 : 10);
    tiles_animate();
}
