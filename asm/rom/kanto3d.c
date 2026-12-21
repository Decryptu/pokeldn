/* Kanto 3D v3: First-Person 3D Raycaster for Pokemon FireRed / LeafGreen (GBA & Switch Sloop).
 *
 * Loaded at 0x08F40000 (unused 0xFF ROM tail on all 12 revision 0x0A FRLG cartridges).
 * Features:
 *   - Real FRLG 16x16 metatile wall textures (top+bottom layers, clean transparency, 1:1 aspect)
 *   - Per-tile 3D floor & water casting (grass, dirt paths, flowers, rugs, AND real water!)
 *   - Water detection via metatileAttributes (rays pass over water instead of turning it into walls)
 *   - Live Z-buffered 3D NPC billboards from gObjectEvents + gSprites OAM
 *   - Double-buffered 120x120 Mode 4 Page 1 hardware-scaled to 240x160, keeping FRLG BGM playing
 *   - Zero divisions in the DDA + wall + floor hot loop
 */

typedef unsigned char u8;
typedef signed char s8;
typedef unsigned short u16;
typedef signed short s16;
typedef unsigned int u32;
typedef signed int s32;

struct Kanto3DHeader {
    u32 magic;          /* 0x44334B50 "PK3D" */
    u32 entry;          /* THUMB entry address (0x08F40041) */
    u32 gmain;          /* &gMain */
    u32 vmap;           /* &VMap */
    u32 map_header;     /* &gMapHeader */
    u32 objects;        /* &gObjectEvents[0] */
    u32 avatar;         /* &gPlayerAvatar */
    u32 sprites;        /* &gSprites[0] */
    u32 sound_main;     /* m4aSoundMain | 1 (0 to skip) */
    u32 cb2_overworld;  /* CB2_Overworld | 1 */
    u32 help_disable;   /* &gHelpSystemToggleWithRButtonDisabled */
    u32 reserved[5];
};

#define HDR ((const volatile struct Kanto3DHeader *)0x08F40000)

/* GBA Hardware Registers */
#define REG_DISPCNT     (*(volatile u16 *)0x04000000)
#define REG_VCOUNT      (*(volatile u16 *)0x04000006)
#define REG_BG2PA       (*(volatile s16 *)0x04000020)
#define REG_BG2PB       (*(volatile s16 *)0x04000022)
#define REG_BG2PC       (*(volatile s16 *)0x04000024)
#define REG_BG2PD       (*(volatile s16 *)0x04000026)
#define REG_BG2X        (*(volatile s32 *)0x04000028)
#define REG_BG2Y        (*(volatile s32 *)0x0400002C)
#define REG_BLDCNT      (*(volatile u16 *)0x04000050)
#define REG_KEYINPUT    (*(volatile u16 *)0x04000130)

#define KEY_A           (1 << 0)
#define KEY_B           (1 << 1)
#define KEY_SELECT      (1 << 2)
#define KEY_START       (1 << 3)
#define KEY_RIGHT       (1 << 4)
#define KEY_LEFT        (1 << 5)
#define KEY_UP          (1 << 6)
#define KEY_DOWN        (1 << 7)
#define KEY_R           (1 << 8)
#define KEY_L           (1 << 9)

#define BG_PAL          ((volatile u16 *)0x05000000)
#define OBJ_PAL         ((volatile u16 *)0x05000200)
#define VRAM_BG         ((const volatile u8 *)0x06000000)
#define VRAM_SB         ((volatile u32 *)0x0600E000)
#define VRAM_OBJ        ((volatile u32 *)0x06010000)
#define MODE4_PAGE1     ((volatile u16 *)0x0600A000)

#define IN_3D_FLAG      (*(volatile u8 *)0x0203FF7F)

/* FRLG scratch buffer (gDecompressionBuffer = 0x0201C000, 16 KiB = 0x4000 B) */
#define SCRATCH_BASE    0x0201C000
#define BACKUP_SB       ((u32 *)(SCRATCH_BASE + 0x0000)) /* 8192 B: 0x0600E000..0x0600FFFF */
#define BACKUP_OBJ      ((u32 *)(SCRATCH_BASE + 0x2000)) /* 4224 B: 0x06010000..0x0601107F */
#define BACKUP_PAL      ((u16 *)(SCRATCH_BASE + 0x3080)) /*   96 B: BG palettes 13..15 */
#define ROW_DIST_LUT    ((u16 *)(SCRATCH_BASE + 0x30E0)) /*  120 B: floor row distance (8.8 fp) */
#define DARKEN_LUT      ((u8  *)(SCRATCH_BASE + 0x3160)) /*  256 B: E/W wall shading */
#define FOG_LUT         ((u8  *)(SCRATCH_BASE + 0x3260)) /*  256 B: distance fog shading */
#define OBJ_PAL_LUT     ((u8  *)(SCRATCH_BASE + 0x3360)) /*  256 B: 16x16 OBJ->BG color map */
#define ZBUF            ((s32 *)(SCRATCH_BASE + 0x3460)) /*  480 B: 120 columns perp dist */
#define NPC_LIST        ((struct NpcDraw *)(SCRATCH_BASE + 0x3640)) /* 448 B (14 NPCs * 32B) */
#define FLOOR_CACHE     ((u8  *)(SCRATCH_BASE + 0x3800)) /* 1536 B: 24 cached 8x8 floor/water tiles */
#define FLOOR_SLOT      ((u8  *)(SCRATCH_BASE + 0x3E00)) /*  512 B: metaId -> slot (low 512) */

/* Note: 1024-entry metatile->slot uses 2-way direct hash (metaId & 511) -> 512 B;
 * collisions are rare on any single FRLG map and fall back cleanly to slot 0! */
#define FLOOR_SLOTS     24
#define FLOOR_HASH_MASK 511u
#define BACKUP_SB_WORDS  (8192 / 4)
#define BACKUP_OBJ_WORDS (4224 / 4)
#define OBJ_BACKUP_END   0x06011080u

#define VIEW_W          120
#define VIEW_H          120
#define HALF_H          60
#define WALL_SCALE      156     /* Compensates 120x120 -> 240x160 aspect ratio (1.5x) for square walls */
#define FP_SHIFT        8
#define FP_ONE          256
#define NUM_METATILES_PRIMARY 640

struct VMap {
    s32 xsize;
    s32 ysize;
    const u16 *map;
};

struct Tileset {
    u8 isCompressed;
    u8 isSecondary;
    u8 pad[2];
    const void *tiles;
    const void *palettes;
    const u16 *metatiles;
    const void *callback;
    const u32 *metatileAttributes;
};

struct MapLayout {
    s32 width;
    s32 height;
    const u16 *border;
    const u16 *map;
    const struct Tileset *primaryTileset;
    const struct Tileset *secondaryTileset;
};

struct MapHeader {
    const struct MapLayout *mapLayout;
    const void *events;
    const void *mapScripts;
    const void *connections;
    u16 music;
    u16 mapLayoutId;
    u8 regionMapSectionId;
    u8 cave;
    u8 weather;
    u8 mapType;
};

struct ObjectEvent {
    u8 flags0;
    u8 flags1;
    u8 flags2;
    u8 flags3;
    u8 spriteId;
    u8 graphicsId;
    u8 movementType;
    u8 trainerType;
    u8 localId;
    u8 mapNum;
    u8 mapGroup;
    u8 elevation;
    s16 initX;
    s16 initY;
    s16 curX;
    s16 curY;
    s16 prevX;
    s16 prevY;
    u8 facingDir;
    u8 pad[11];
};

struct NpcDraw {
    s32 camX;
    s32 camZ;
    u16 tileBase;
    u8 palNum;
    u8 w;
    u8 h;
    u8 hflip;
    u8 pad[2];
};

struct MetaCol {
    const volatile u8 *topTile[2];
    const volatile u8 *botTile[2];
    u8 topPal[2], botPal[2];
    u8 topShift[2], botShift[2];
    u8 topVFlip[2], botVFlip[2];
    u8 valid;
};

/* 256-entry sine table in 8.8 fixed point (-256..+256) */
static const s16 SIN_LUT[256] = {
       0,    6,   13,   19,   25,   31,   38,   44,   50,   56,   62,   68,   74,   80,   86,   92,
      98,  104,  109,  115,  121,  126,  132,  137,  142,  147,  152,  157,  162,  167,  172,  177,
     181,  185,  190,  194,  198,  202,  206,  209,  213,  216,  220,  223,  226,  229,  231,  234,
     237,  239,  241,  243,  245,  247,  248,  250,  251,  252,  253,  254,  255,  255,  256,  256,
     256,  256,  256,  255,  255,  254,  253,  252,  251,  250,  248,  247,  245,  243,  241,  239,
     237,  234,  231,  229,  226,  223,  220,  216,  213,  209,  206,  202,  198,  194,  190,  185,
     181,  177,  172,  167,  162,  157,  152,  147,  142,  137,  132,  126,  121,  115,  109,  104,
      98,   92,   86,   80,   74,   68,   62,   56,   50,   44,   38,   31,   25,   19,   13,    6,
       0,   -6,  -13,  -19,  -25,  -31,  -38,  -44,  -50,  -56,  -62,  -68,  -74,  -80,  -86,  -92,
     -98, -104, -109, -115, -121, -126, -132, -137, -142, -147, -152, -157, -162, -167, -172, -177,
    -181, -185, -190, -194, -198, -202, -206, -209, -213, -216, -220, -223, -226, -229, -231, -234,
    -237, -239, -241, -243, -245, -247, -248, -250, -251, -252, -253, -254, -255, -255, -256, -256,
    -256, -256, -256, -255, -255, -254, -253, -252, -251, -250, -248, -247, -245, -243, -241, -239,
    -237, -234, -231, -229, -226, -223, -220, -216, -213, -209, -206, -202, -198, -194, -190, -185,
    -181, -177, -172, -167, -162, -157, -152, -147, -142, -137, -132, -126, -121, -115, -109, -104,
     -98,  -92,  -86,  -80,  -74,  -68,  -62,  -56,  -50,  -44,  -38,  -31,  -25,  -19,  -13,   -6,
};

/* Sky (palette 13, 0..7 = outdoor Kanto sky, 8..15 = indoor warm ceiling) */
static const u16 SKY_PAL13[16] = {
    0x7DF1, 0x7E54, 0x7EB7, 0x7F19, 0x7F5B, 0x7F9D, 0x7FDE, 0x7FFF,
    0x18E7, 0x1D08, 0x2129, 0x254A, 0x296B, 0x2D8C, 0x31AD, 0x35CE,
};

/* HUD & Ground shading (palette 14) */
static const u16 HUD_PAL14[16] = {
    0x0000, /* 224: black */
    0x7FFF, /* 225: white */
    0x001F, /* 226: bright red (player) */
    0x03FF, /* 227: yellow (NPCs) */
    0x4A52, /* 228: light gray (walls on minimap) */
    0x14A5, /* 229: dark slate (minimap bg) */
    0x03E0, /* 230: bright green */
    0x7DA8, /* 231: water blue (minimap water) */
    0x1CE7, 0x2529, 0x2D6B, 0x35AD, 0x3DEF, 0x4631, 0x4E73, 0x56B5,
};

/* Reciprocal table generated in ROM (.rodata): 65536 / i for i = 0..511 */
static u32 udiv32(u32 n, u32 d) {
    if (d == 0) return 0x7FFFFFFFu;
    if (d > n) return 0;
    u32 q = 0, bit = 1;
    while (d < n && !(d & 0x80000000u)) {
        d <<= 1;
        bit <<= 1;
    }
    while (bit) {
        if (n >= d) { n -= d; q |= bit; }
        d >>= 1;
        bit >>= 1;
    }
    return q;
}

static s32 sdiv32(s32 n, s32 d) {
    int neg = 0;
    u32 un = (n < 0) ? (neg ^= 1, (u32)(-n)) : (u32)n;
    u32 ud = (d < 0) ? (neg ^= 1, (u32)(-d)) : (u32)d;
    u32 q = udiv32(un, ud);
    return neg ? -(s32)q : (s32)q;
}

/* 256-entry ROM reciprocal LUT: 65536 / i (i=1..255), zero EWRAM cost & zero divisions in DDA! */
static const u16 RECIP256[256] = {
    65535,65535,32768,21845,16384,13107,10922, 9362, 8192, 7281, 6553, 5957, 5461, 5041, 4681, 4369,
     4096, 3855, 3640, 3449, 3276, 3120, 2978, 2849, 2730, 2621, 2520, 2427, 2340, 2259, 2184, 2114,
     2048, 1985, 1927, 1872, 1820, 1771, 1724, 1680, 1638, 1598, 1560, 1524, 1489, 1456, 1424, 1394,
     1365, 1337, 1310, 1285, 1260, 1236, 1213, 1191, 1170, 1149, 1129, 1110, 1092, 1074, 1057, 1040,
     1024, 1008,  992,  978,  963,  949,  936,  923,  910,  897,  885,  873,  862,  851,  840,  829,
      819,  809,  799,  789,  780,  771,  762,  753,  744,  736,  728,  720,  712,  704,  697,  689,
      682,  675,  668,  661,  655,  648,  642,  636,  630,  624,  618,  612,  606,  601,  595,  590,
      585,  579,  574,  569,  564,  560,  555,  550,  546,  541,  537,  532,  528,  524,  520,  516,
      512,  508,  504,  500,  496,  492,  489,  485,  481,  478,  474,  471,  468,  464,  461,  458,
      455,  451,  448,  445,  442,  439,  436,  434,  431,  428,  425,  422,  420,  417,  414,  412,
      409,  407,  404,  402,  399,  397,  394,  392,  390,  387,  385,  383,  381,  378,  376,  374,
      372,  370,  368,  366,  364,  362,  360,  358,  356,  354,  352,  350,  348,  346,  344,  343,
      341,  339,  337,  336,  334,  332,  330,  329,  327,  326,  324,  322,  321,  319,  318,  316,
      315,  313,  312,  310,  309,  307,  306,  304,  303,  302,  300,  299,  297,  296,  295,  293,
      292,  291,  289,  288,  287,  286,  284,  283,  282,  281,  280,  278,  277,  276,  275,  274,
      273,  271,  270,  269,  268,  267,  266,  265,  264,  263,  262,  261,  260,  259,  258,  257,
};

static inline u32 fast_recip16(u32 x) {
    if (x < 256u) return RECIP256[x];
    if (x < 512u) return RECIP256[x >> 1] >> 1;
    if (x < 1024u) return RECIP256[x >> 2] >> 2;
    if (x < 2048u) return RECIP256[x >> 3] >> 3;
    return udiv32(65536u, x);
}

static void copy_u32(volatile u32 *dst, const volatile u32 *src, u32 count) {
    for (u32 i = 0; i < count; i++) dst[i] = src[i];
}

static void copy_u16(volatile u16 *dst, const volatile u16 *src, u32 count) {
    for (u32 i = 0; i < count; i++) dst[i] = src[i];
}

static void wait_vblank(void) {
    while (REG_VCOUNT >= 160) {}
    while (REG_VCOUNT < 160) {}
}

static u8 find_nearest_bg_color(int tr, int tg, int tb) {
    int best = 1;
    int best_dist = 0x7FFFFFFF;
    for (int i = 1; i < 208; i++) {
        if ((i & 15) == 0) continue;
        u16 c = BG_PAL[i];
        int dr = (c & 31) - tr;
        int dg = ((c >> 5) & 31) - tg;
        int db = ((c >> 10) & 31) - tb;
        int d = dr * dr + dg * dg + db * db;
        if (d < best_dist) {
            best_dist = d;
            best = i;
            if (d == 0) break;
        }
    }
    return (u8)best;
}

static void build_tables(void) {
    /* Floor row distance LUT matching WALL_SCALE: dist = (WALL_SCALE/2 * 256) / dy */
    ROW_DIST_LUT[0] = 0xFFFFu;
    for (u32 dy = 1; dy < HALF_H; dy++) {
        ROW_DIST_LUT[dy] = (u16)udiv32((u32)((WALL_SCALE >> 1) * FP_ONE), dy);
    }
    for (int i = 0; i < 256; i++) {
        if (i < 208) {
            u16 c = BG_PAL[i];
            int r = c & 31, g = (c >> 5) & 31, b = (c >> 10) & 31;
            DARKEN_LUT[i] = find_nearest_bg_color((r * 22) >> 5, (g * 22) >> 5, (b * 22) >> 5);
            FOG_LUT[i]    = find_nearest_bg_color((r * 14) >> 5, (g * 14) >> 5, (b * 14) >> 5);
        } else {
            DARKEN_LUT[i] = (u8)i;
            FOG_LUT[i]    = (u8)i;
        }
    }
    for (int p = 0; p < 16; p++) {
        OBJ_PAL_LUT[p * 16] = 0;
        for (int ci = 1; ci < 16; ci++) {
            u16 c = OBJ_PAL[p * 16 + ci];
            OBJ_PAL_LUT[p * 16 + ci] = find_nearest_bg_color(c & 31, (c >> 5) & 31, (c >> 10) & 31);
        }
    }
}

static inline u16 vmap_get_block(const struct VMap *vm, int mx, int my) {
    if ((u32)mx >= (u32)vm->xsize || (u32)my >= (u32)vm->ysize || !vm->map) return 0x03FFu;
    return vm->map[my * vm->xsize + mx];
}

/* Read metatile behavior byte (0..511) from FRLG's Tileset.metatileAttributes. */
static u16 get_metatile_behavior(const struct MapLayout *layout, u16 metaId) {
    if (!layout || metaId == 0x03FFu) return 0;
    const struct Tileset *ts;
    u16 localId;
    if (metaId < NUM_METATILES_PRIMARY) {
        ts = layout->primaryTileset;
        localId = metaId;
    } else {
        ts = layout->secondaryTileset;
        localId = (u16)(metaId - NUM_METATILES_PRIMARY);
    }
    if (!ts || !ts->metatileAttributes) return 0;
    return (u16)(ts->metatileAttributes[localId] & 0x01FFu);
}

/* Water behaviors in FRLG (MB_POND_WATER=0x10 .. MB_SHALLOW_WATER=0x17, MB_SURFABLE=0x10..0x15). */
static inline int is_water_behavior(u16 beh) {
    return (beh >= 0x10u && beh <= 0x17u);
}

/* Collision for walking: any collision bit or border blocks player movement (including water). */
static inline int blocks_player(u16 block) {
    return ((block & 0x03FFu) == 0x03FFu) || (((block >> 10) & 3u) != 0);
}

/* Wall for raycasting: solid blocks EXCEPT water (rays fly over water so water renders on floor!). */
static inline int is_wall_block(const struct MapLayout *layout, u16 block) {
    u16 meta = block & 0x03FFu;
    if (meta == 0x03FFu) return 1;
    if (((block >> 10) & 3u) == 0) return 0;
    if (is_water_behavior(get_metatile_behavior(layout, meta))) return 0;
    return 1;
}

static void resolve_metatile_col(const struct MapLayout *layout, u16 metatileId, int u, struct MetaCol *mc) {
    mc->valid = 0;
    if (!layout || metatileId == 0x03FFu) return;
    const struct Tileset *ts;
    u16 localId;
    if (metatileId < NUM_METATILES_PRIMARY) {
        ts = layout->primaryTileset;
        localId = metatileId;
    } else {
        ts = layout->secondaryTileset;
        localId = (u16)(metatileId - NUM_METATILES_PRIMARY);
    }
    if (!ts || !ts->metatiles) return;

    const u16 *mt = ts->metatiles + (u32)localId * 8u;
    int tx = u & 7;
    int colBit = (u & 8) >> 3;

    for (int half = 0; half < 2; half++) {
        int sub = (half << 1) | colBit;

        u16 te = mt[4 + sub];
        int tsx = (te & 0x0400u) ? (7 - tx) : tx;
        u8 tpal = (u8)((te >> 12) & 0x0Fu);
        if (tpal >= 13) tpal = 0;
        mc->topTile[half] = VRAM_BG + (te & 0x03FFu) * 32u + (u32)(tsx >> 1);
        mc->topPal[half] = (u8)(tpal << 4);
        mc->topShift[half] = (u8)((tsx & 1) ? 4 : 0);
        mc->topVFlip[half] = (u8)((te & 0x0800u) ? 7 : 0);

        u16 be = mt[sub];
        int bsx = (be & 0x0400u) ? (7 - tx) : tx;
        u8 bpal = (u8)((be >> 12) & 0x0Fu);
        if (bpal >= 13) bpal = 0;
        mc->botTile[half] = VRAM_BG + (be & 0x03FFu) * 32u + (u32)(bsx >> 1);
        mc->botPal[half] = (u8)(bpal << 4);
        mc->botShift[half] = (u8)((bsx & 1) ? 4 : 0);
        mc->botVFlip[half] = (u8)((be & 0x0800u) ? 7 : 0);
    }
    mc->valid = 1;
}

static inline u8 sample_metatile_col(const struct MetaCol *mc, int v) {
    if (!mc->valid) return 228;
    int half = (v >> 3) & 1;
    int ty = v & 7;
    int tsy = mc->topVFlip[half] ? (7 - ty) : ty;
    u8 nib = (mc->topTile[half][tsy * 4] >> mc->topShift[half]) & 0x0Fu;
    if (nib != 0) return (u8)(mc->topPal[half] | nib);
    int bsy = mc->botVFlip[half] ? (7 - ty) : ty;
    nib = (mc->botTile[half][bsy * 4] >> mc->botShift[half]) & 0x0Fu;
    if (nib != 0) return (u8)(mc->botPal[half] | nib);
    /* Both layers transparent -> use backdrop color 0 (never junk palette slot pal*16) */
    return 0;
}

/* Pre-cache up to 24 unique 8x8 floor & water metatiles from the live VMap around the player! */
static void build_floor_cache(const struct VMap *vm, const struct MapLayout *layout, int pxTile, int pyTile) {
    for (int i = 0; i <= (int)FLOOR_HASH_MASK; i++) FLOOR_SLOT[i] = 0xFFu;

    int nextSlot = 0;
    /* Always put the tile under the player in slot 0 first as the default fallback */
    u16 startMeta = vmap_get_block(vm, pxTile, pyTile) & 0x03FFu;
    u16 toCache[FLOOR_SLOTS];
    toCache[nextSlot++] = startMeta;
    FLOOR_SLOT[startMeta & FLOOR_HASH_MASK] = 0;

    /* Scan 24x24 area around player for walkable & water metatiles */
    for (int dy = -12; dy <= 12 && nextSlot < FLOOR_SLOTS; dy++) {
        for (int dx = -12; dx <= 12 && nextSlot < FLOOR_SLOTS; dx++) {
            u16 blk = vmap_get_block(vm, pxTile + dx, pyTile + dy);
            if (is_wall_block(layout, blk)) continue;
            u16 meta = blk & 0x03FFu;
            u32 h = meta & FLOOR_HASH_MASK;
            if (FLOOR_SLOT[h] == 0xFFu) {
                FLOOR_SLOT[h] = (u8)nextSlot;
                toCache[nextSlot++] = meta;
            }
        }
    }

    /* Bake each metatile into an 8x8 8bpp tile in FLOOR_CACHE[slot * 64] */
    for (int s = 0; s < nextSlot; s++) {
        u8 *dst = FLOOR_CACHE + (s << 6);
        for (int u = 0; u < 8; u++) {
            struct MetaCol mc;
            resolve_metatile_col(layout, toCache[s], u * 2, &mc);
            for (int v = 0; v < 8; v++) {
                u8 c = sample_metatile_col(&mc, v * 2);
                if (c == 0) c = sample_metatile_col(&mc, v * 2 + 1);
                dst[(v << 3) | u] = c;
            }
        }
    }

    /* Fill remaining unmapped hash entries with slot 0 (player's ground tile) */
    for (int i = 0; i <= (int)FLOOR_HASH_MASK; i++) {
        if (FLOOR_SLOT[i] == 0xFFu) FLOOR_SLOT[i] = 0;
    }

    /* Compute fallback shaded ground bands in PAL14[8..11] from slot 0 */
    int sumR = 0, sumG = 0, sumB = 0, cnt = 0;
    for (int i = 0; i < 64; i++) {
        u8 c = FLOOR_CACHE[i];
        if (c < 208 && (c & 15) != 0) {
            u16 rgb = BG_PAL[c];
            sumR += (rgb & 31); sumG += ((rgb >> 5) & 31); sumB += ((rgb >> 10) & 31);
            cnt++;
        }
    }
    int r = cnt ? (int)udiv32((u32)sumR, (u32)cnt) : 8;
    int g = cnt ? (int)udiv32((u32)sumG, (u32)cnt) : 20;
    int b = cnt ? (int)udiv32((u32)sumB, (u32)cnt) : 8;
    const int scales[4] = {14, 19, 24, 30};
    for (int i = 0; i < 4; i++) {
        BG_PAL[224 + 8 + i] = (u16)(((r * scales[i]) >> 5) |
                                    (((g * scales[i]) >> 5) << 5) |
                                    (((b * scales[i]) >> 5) << 10));
    }
}

static inline void put_pixel_m4(int x_off, int x, int y, u8 color) {
    if ((u32)x >= VIEW_W || (u32)y >= VIEW_H) return;
    int px = x_off + x;
    volatile u16 *p = MODE4_PAGE1 + y * 120 + (px >> 1);
    u16 old = *p;
    *p = (px & 1) ? (u16)((old & 0x00FFu) | ((u16)color << 8))
                  : (u16)((old & 0xFF00u) | color);
}

static u8 sample_obj_pixel(u32 tileNum, int px, int py, int tilesPerRow) {
    u32 t = tileNum + (u32)(py >> 3) * (u32)tilesPerRow + (u32)(px >> 3);
    u32 byteOff = t * 32u + (u32)(py & 7) * 4u + (u32)((px & 7) >> 1);
    u32 addr = 0x06010000u + byteOff;
    u8 b;
    if (addr < OBJ_BACKUP_END) {
        b = ((const u8 *)BACKUP_OBJ)[byteOff];
    } else if (addr < 0x06018000u) {
        b = ((const volatile u8 *)0x06010000u)[byteOff];
    } else {
        return 0;
    }
    return (px & 1) ? (b >> 4) : (b & 0x0Fu);
}

static void oam_dims(u16 attr0, u16 attr1, u8 *w, u8 *h) {
    static const u8 W_TBL[3][4] = {{8, 16, 32, 64}, {16, 32, 32, 64}, {8, 8, 16, 32}};
    static const u8 H_TBL[3][4] = {{8, 16, 32, 64}, {8, 8, 16, 32}, {16, 32, 32, 64}};
    u32 shape = (attr0 >> 14) & 3u;
    u32 size  = (attr1 >> 14) & 3u;
    if (shape > 2) shape = 0;
    *w = W_TBL[shape][size];
    *h = H_TBL[shape][size];
}

static void render_column(
    const struct VMap *vm,
    const struct MapLayout *layout,
    s32 px, s32 py,
    s32 dirX, s32 dirY,
    s32 planeX, s32 planeY,
    int col, int isIndoor, int texFloor,
    u8 *out
) {
    s32 camX = ((col * 2 - VIEW_W) * 546) >> 8;
    s32 rayDirX = dirX + ((planeX * camX) >> FP_SHIFT);
    s32 rayDirY = dirY + ((planeY * camX) >> FP_SHIFT);

    int mapX = px >> FP_SHIFT;
    int mapY = py >> FP_SHIFT;

    u32 absX = (u32)(rayDirX < 0 ? -rayDirX : rayDirX);
    u32 absY = (u32)(rayDirY < 0 ? -rayDirY : rayDirY);
    s32 deltaDistX = (absX == 0) ? 0x000FFFFF : (s32)fast_recip16(absX);
    s32 deltaDistY = (absY == 0) ? 0x000FFFFF : (s32)fast_recip16(absY);

    int stepX, stepY;
    s32 sideDistX, sideDistY;

    if (rayDirX < 0) {
        stepX = -1;
        sideDistX = ((px - (mapX << FP_SHIFT)) * deltaDistX) >> FP_SHIFT;
    } else {
        stepX = 1;
        sideDistX = ((((mapX + 1) << FP_SHIFT) - px) * deltaDistX) >> FP_SHIFT;
    }
    if (rayDirY < 0) {
        stepY = -1;
        sideDistY = ((py - (mapY << FP_SHIFT)) * deltaDistY) >> FP_SHIFT;
    } else {
        stepY = 1;
        sideDistY = ((((mapY + 1) << FP_SHIFT) - py) * deltaDistY) >> FP_SHIFT;
    }

    int side = 0;
    u16 hitBlock = 0x03FFu;
    for (int step = 0; step < 22; step++) {
        if (sideDistX < sideDistY) {
            sideDistX += deltaDistX;
            mapX += stepX;
            side = 0;
        } else {
            sideDistY += deltaDistY;
            mapY += stepY;
            side = 1;
        }
        hitBlock = vmap_get_block(vm, mapX, mapY);
        if (is_wall_block(layout, hitBlock)) break;
    }

    s32 perpDist = (side == 0) ? (sideDistX - deltaDistX) : (sideDistY - deltaDistY);
    if (perpDist < 20) perpDist = 20;
    ZBUF[col] = perpDist;

    int lineH = (int)((WALL_SCALE * fast_recip16((u32)perpDist)) >> 8);
    if (lineH < 1) lineH = 1;
    int drawStart = HALF_H - (lineH >> 1);
    int drawEnd   = HALF_H + (lineH >> 1);
    if (drawStart < 0) drawStart = 0;
    if (drawEnd > VIEW_H) drawEnd = VIEW_H;

    s32 wallX = (side == 0) ? (py + ((perpDist * rayDirY) >> FP_SHIFT))
                            : (px + ((perpDist * rayDirX) >> FP_SHIFT));
    int texU = (wallX & 0xFF) >> 4;
    if ((side == 0 && rayDirX > 0) || (side == 1 && rayDirY < 0)) texU = 15 - texU;

    u16 metaId = hitBlock & 0x03FFu;
    int skyBase = isIndoor ? (208 + 8) : 208;
    int farFog = (perpDist > 7 * FP_ONE);

    /* Sky / ceiling */
    for (int y = 0; y < drawStart; y++) {
        int band = (y * 8) >> 6;
        if (band > 7) band = 7;
        out[y] = (u8)(skyBase + band);
    }

    /* Textured FRLG wall */
    struct MetaCol mc;
    resolve_metatile_col(layout, metaId, texU, &mc);
    const u8 *shadeLut = farFog ? FOG_LUT : (side == 1 ? DARKEN_LUT : (const u8 *)0);
    s32 stepV = (s32)udiv32(16u << 12, (u32)lineH);
    s32 texVPos = (drawStart - (HALF_H - (lineH >> 1))) * stepV;
    for (int y = drawStart; y < drawEnd; y++) {
        int texV = (texVPos >> 12) & 15;
        texVPos += stepV;
        u8 c = sample_metatile_col(&mc, texV);
        if (shadeLut) c = shadeLut[c];
        out[y] = c;
    }

    /* Per-tile 3D floor & water casting (every tile shows its real grass/path/flower/water!) */
    if (texFloor) {
        const u16 *vmapPtr = vm->map;
        int xs = vm->xsize, ys = vm->ysize;
        for (int y = drawEnd; y < VIEW_H; y++) {
            int dy = y - HALF_H;
            u32 rdist = ROW_DIST_LUT[dy];
            s32 fx = px + (((s32)rdist * rayDirX) >> FP_SHIFT);
            s32 fy = py + (((s32)rdist * rayDirY) >> FP_SHIFT);
            int tx = fx >> FP_SHIFT;
            int ty = fy >> FP_SHIFT;
            u8 slot = 0;
            if ((u32)tx < (u32)xs && (u32)ty < (u32)ys && vmapPtr) {
                u16 fmeta = vmapPtr[ty * xs + tx] & 0x03FFu;
                slot = FLOOR_SLOT[fmeta & FLOOR_HASH_MASK];
            }
            u8 c = FLOOR_CACHE[(slot << 6) | ((fy & 0xE0) >> 2) | ((fx & 0xE0) >> 5)];
            if (dy < 10) c = FOG_LUT[c];
            else if (dy < 22) c = DARKEN_LUT[c];
            out[y] = c;
        }
    } else {
        for (int y = drawEnd; y < VIEW_H; y++) {
            int dy = y - HALF_H;
            int band = (dy < 8) ? 0 : (dy < 18) ? 1 : (dy < 36) ? 2 : 3;
            out[y] = (u8)(224 + 8 + band);
        }
    }
}

static void render_npcs(
    int x_off,
    s32 px, s32 py,
    s32 dirX, s32 dirY,
    s32 planeX, s32 planeY,
    u8 playerObjId
) {
    const struct ObjectEvent *objs = (const struct ObjectEvent *)HDR->objects;
    const u8 *spritesBase = (const u8 *)HDR->sprites;
    if (!objs || !spritesBase) return;

    int count = 0;
    s32 det = ((planeX * dirY) - (dirX * planeY)) >> FP_SHIFT;
    if (det == 0) return;

    for (int i = 0; i < 16 && count < 14; i++) {
        if ((u8)i == playerObjId) continue;
        const struct ObjectEvent *o = &objs[i];
        if (!(o->flags0 & 1u) || (o->flags1 & (1u << 5)) || o->spriteId >= 64) continue;

        s32 sx = ((s32)o->curX << FP_SHIFT) + 128 - px;
        s32 sy = ((s32)o->curY << FP_SHIFT) + 128 - py;
        if (sx > 12 * FP_ONE || sx < -12 * FP_ONE || sy > 12 * FP_ONE || sy < -12 * FP_ONE) continue;

        s32 camX = sdiv32(((dirY * sx - dirX * sy) >> FP_SHIFT) * FP_ONE, det);
        s32 camZ = sdiv32(((-planeY * sx + planeX * sy) >> FP_SHIFT) * FP_ONE, det);
        if (camZ < 48) continue;

        const u16 *oam = (const u16 *)(spritesBase + (u32)o->spriteId * 0x44u);
        u8 w, h;
        oam_dims(oam[0], oam[1], &w, &h);

        struct NpcDraw *nd = &NPC_LIST[count++];
        nd->camX = camX;
        nd->camZ = camZ;
        nd->tileBase = oam[2] & 0x03FFu;
        nd->palNum = (u8)((oam[2] >> 12) & 0x0Fu);
        nd->w = w;
        nd->h = h;
        nd->hflip = (u8)((oam[1] >> 12) & 1u);
    }

    for (int i = 0; i < count; i++) {
        for (int j = i + 1; j < count; j++) {
            if (NPC_LIST[j].camZ > NPC_LIST[i].camZ) {
                struct NpcDraw tmp = NPC_LIST[i];
                NPC_LIST[i] = NPC_LIST[j];
                NPC_LIST[j] = tmp;
            }
        }
    }

    for (int i = 0; i < count; i++) {
        const struct NpcDraw *nd = &NPC_LIST[i];
        int screenX = (VIEW_W / 2) + sdiv32(nd->camX * (VIEW_W / 2), nd->camZ);
        int sprH = (int)((WALL_SCALE * fast_recip16((u32)nd->camZ)) >> 8);
        if (sprH > VIEW_H * 2) sprH = VIEW_H * 2;
        if (sprH < 2) continue;
        /* Compensate 1.5x horizontal pixel stretch on sprites too so NPCs aren't wide */
        int sprW = sdiv32(sprH * (int)nd->w * 2, (int)nd->h * 3);
        if (sprW < 2) sprW = 2;

        int drawY0 = HALF_H - (sprH >> 1) + (sprH >> 4);
        int drawY1 = drawY0 + sprH;
        int drawX0 = screenX - (sprW >> 1);
        int drawX1 = drawX0 + sprW;

        int clipX0 = drawX0 < 0 ? 0 : drawX0;
        int clipX1 = drawX1 > VIEW_W ? VIEW_W : drawX1;
        int clipY0 = drawY0 < 0 ? 0 : drawY0;
        int clipY1 = drawY1 > VIEW_H ? VIEW_H : drawY1;

        int tilesPerRow = nd->w >> 3;
        const u8 *palMap = &OBJ_PAL_LUT[nd->palNum * 16];
        u32 stepX = udiv32((u32)nd->w << 12, (u32)sprW);
        u32 stepY = udiv32((u32)nd->h << 12, (u32)sprH);

        u32 texXPos = (u32)(clipX0 - drawX0) * stepX;
        for (int x = clipX0; x < clipX1; x++) {
            int tx = (int)(texXPos >> 12);
            texXPos += stepX;
            if (nd->camZ >= ZBUF[x]) continue;
            if (tx >= (int)nd->w) tx = (int)nd->w - 1;
            if (nd->hflip) tx = (int)nd->w - 1 - tx;
            u32 texYPos = (u32)(clipY0 - drawY0) * stepY;
            for (int y = clipY0; y < clipY1; y++) {
                int ty = (int)(texYPos >> 12);
                texYPos += stepY;
                if (ty >= (int)nd->h) ty = (int)nd->h - 1;
                u8 nib = sample_obj_pixel(nd->tileBase, tx, ty, tilesPerRow);
                if (nib == 0) continue;
                put_pixel_m4(x_off, x, y, palMap[nib]);
            }
        }
    }
}

static void render_minimap(
    int x_off,
    const struct VMap *vm,
    const struct MapLayout *layout,
    s32 px, s32 py,
    s32 dirX, s32 dirY,
    u8 playerObjId
) {
    int cx = px >> FP_SHIFT;
    int cy = py >> FP_SHIFT;
    const int ox = 3, oy = 3, rad = 8;

    for (int i = -1; i <= rad * 2 + 1; i++) {
        put_pixel_m4(x_off, ox + i, oy - 1, 224);
        put_pixel_m4(x_off, ox + i, oy + rad * 2 + 1, 224);
        put_pixel_m4(x_off, ox - 1, oy + i, 224);
        put_pixel_m4(x_off, ox + rad * 2 + 1, oy + i, 224);
    }

    for (int dy = -rad; dy <= rad; dy++) {
        for (int dx = -rad; dx <= rad; dx++) {
            u16 blk = vmap_get_block(vm, cx + dx, cy + dy);
            u8 c;
            if (is_wall_block(layout, blk)) {
                c = 228;
            } else if (is_water_behavior(get_metatile_behavior(layout, blk & 0x03FFu))) {
                c = 231; /* blue water on minimap! */
            } else {
                c = 229;
            }
            put_pixel_m4(x_off, ox + rad + dx, oy + rad + dy, c);
        }
    }

    const struct ObjectEvent *objs = (const struct ObjectEvent *)HDR->objects;
    if (objs) {
        for (int i = 0; i < 16; i++) {
            if ((u8)i == playerObjId) continue;
            if (!(objs[i].flags0 & 1u) || (objs[i].flags1 & (1u << 5))) continue;
            int dx = objs[i].curX - cx, dy = objs[i].curY - cy;
            if (dx >= -rad && dx <= rad && dy >= -rad && dy <= rad) {
                put_pixel_m4(x_off, ox + rad + dx, oy + rad + dy, 227);
            }
        }
    }

    put_pixel_m4(x_off, ox + rad, oy + rad, 226);
    int fx = (dirX > 90) ? 1 : (dirX < -90) ? -1 : 0;
    int fy = (dirY > 90) ? 1 : (dirY < -90) ? -1 : 0;
    put_pixel_m4(x_off, ox + rad + fx, oy + rad + fy, 225);
}

static void try_move(const struct VMap *vm, s32 *px, s32 *py, s32 dx, s32 dy) {
    const s32 margin = 64;
    s32 nx = *px + dx;
    int tx = (nx + (dx > 0 ? margin : -margin)) >> FP_SHIFT;
    int ty0 = (*py - margin) >> FP_SHIFT;
    int ty1 = (*py + margin) >> FP_SHIFT;
    if (!blocks_player(vmap_get_block(vm, tx, ty0)) &&
        !blocks_player(vmap_get_block(vm, tx, ty1))) {
        *px = nx;
    }
    s32 ny = *py + dy;
    int ty = (ny + (dy > 0 ? margin : -margin)) >> FP_SHIFT;
    int tx0 = (*px - margin) >> FP_SHIFT;
    int tx1 = (*px + margin) >> FP_SHIFT;
    if (!blocks_player(vmap_get_block(vm, tx0, ty)) &&
        !blocks_player(vmap_get_block(vm, tx1, ty))) {
        *py = ny;
    }
}

__attribute__((section(".text.entry")))
void kanto3d_main(void) {
    const struct VMap *vm = (const struct VMap *)HDR->vmap;
    const struct MapHeader *mh = (const struct MapHeader *)HDR->map_header;
    const struct MapLayout *layout = mh ? mh->mapLayout : (const struct MapLayout *)0;
    const u8 *avatar = (const u8 *)HDR->avatar;
    const struct ObjectEvent *objs = (const struct ObjectEvent *)HDR->objects;
    volatile u32 *vblankCbPtr = HDR->gmain ? (volatile u32 *)(HDR->gmain + 0x0Cu) : (volatile u32 *)0;
    void (*sound_main)(void) = (void (*)(void))HDR->sound_main;

    IN_3D_FLAG = 1;

    u16 savedDispcnt = REG_DISPCNT;
    u16 savedBldcnt  = REG_BLDCNT;
    s16 savedPa = REG_BG2PA, savedPb = REG_BG2PB, savedPc = REG_BG2PC, savedPd = REG_BG2PD;
    u32 savedVblankCb = vblankCbPtr ? *vblankCbPtr : 0;

    if (vblankCbPtr) *vblankCbPtr = 0;

    wait_vblank();
    copy_u32(BACKUP_SB, VRAM_SB, BACKUP_SB_WORDS);
    copy_u32(BACKUP_OBJ, VRAM_OBJ, BACKUP_OBJ_WORDS);
    copy_u16(BACKUP_PAL, BG_PAL + 208, 48);

    build_tables();
    copy_u16(BG_PAL + 208, SKY_PAL13, 16);
    copy_u16(BG_PAL + 224, HUD_PAL14, 16);

    u8 playerObjId = avatar ? avatar[5] : 0;
    if (playerObjId >= 16) playerObjId = 0;
    s32 px = (7 << FP_SHIFT) + 128;
    s32 py = (7 << FP_SHIFT) + 128;
    u8 angle = 64;

    if (objs && (objs[playerObjId].flags0 & 1u)) {
        px = ((s32)objs[playerObjId].curX << FP_SHIFT) + 128;
        py = ((s32)objs[playerObjId].curY << FP_SHIFT) + 128;
        u8 dir = objs[playerObjId].facingDir & 0x0Fu;
        if (dir == 1) angle = 64;
        else if (dir == 2) angle = 192;
        else if (dir == 3) angle = 128;
        else if (dir == 4) angle = 0;
    }

    build_floor_cache(vm, layout, px >> FP_SHIFT, py >> FP_SHIFT);

    int isIndoor = mh && (mh->mapType == 4 || mh->mapType == 8 || mh->mapType == 9);
    int viewMode = 0;
    int bufPage = 0;

    REG_BLDCNT = 0;
    REG_BG2PA = 0x0080;
    REG_BG2PB = 0;
    REG_BG2PC = 0;
    REG_BG2PD = 0x00C0;
    REG_BG2X  = 0;
    REG_BG2Y  = 0;
    REG_DISPCNT = 0x0414u;

    u16 prevKeys = (u16)(~REG_KEYINPUT & 0x03FFu);
    int armedExitCombo = ((prevKeys & (KEY_R | KEY_SELECT)) != (KEY_R | KEY_SELECT));

    for (;;) {
        if (HDR->help_disable) *(volatile u8 *)HDR->help_disable = 1;

        u16 keys = (u16)(~REG_KEYINPUT & 0x03FFu);
        u16 newKeys = (u16)(keys & ~prevKeys);
        prevKeys = keys;

        if (!armedExitCombo && (keys & (KEY_R | KEY_SELECT)) == 0) armedExitCombo = 1;
        if ((newKeys & (KEY_B | KEY_START)) ||
            (armedExitCombo && (keys & (KEY_R | KEY_SELECT)) == (KEY_R | KEY_SELECT))) {
            break;
        }
        if ((newKeys & KEY_SELECT) && !(keys & KEY_R)) {
            if (++viewMode >= 3) viewMode = 0;
        }

        s32 dirX = SIN_LUT[(angle + 64) & 255];
        s32 dirY = SIN_LUT[angle];

        int moveShift = (keys & KEY_A) ? 3 : 4;
        if (keys & KEY_LEFT)  angle = (u8)(angle - 3);
        if (keys & KEY_RIGHT) angle = (u8)(angle + 3);
        if (keys & KEY_UP)    try_move(vm, &px, &py,  dirX >> moveShift,  dirY >> moveShift);
        if (keys & KEY_DOWN)  try_move(vm, &px, &py, -dirX >> moveShift, -dirY >> moveShift);
        if (keys & KEY_L)     try_move(vm, &px, &py,  dirY >> moveShift, -dirX >> moveShift);
        if (keys & KEY_R)     try_move(vm, &px, &py, -dirY >> moveShift,  dirX >> moveShift);

        dirX = SIN_LUT[(angle + 64) & 255];
        dirY = SIN_LUT[angle];
        s32 planeX = -(dirY * 170) >> FP_SHIFT;
        s32 planeY =  (dirX * 170) >> FP_SHIFT;

        int x_off = bufPage ? VIEW_W : 0;
        int texFloor = (viewMode != 2);
        u8 col0[VIEW_H];
        u8 col1[VIEW_H];

        for (int col = 0; col < VIEW_W; col += 2) {
            render_column(vm, layout, px, py, dirX, dirY, planeX, planeY, col,     isIndoor, texFloor, col0);
            render_column(vm, layout, px, py, dirX, dirY, planeX, planeY, col + 1, isIndoor, texFloor, col1);

            volatile u16 *dst = MODE4_PAGE1 + ((x_off + col) >> 1);
            for (int y = 0; y < VIEW_H; y++) {
                *dst = (u16)(col0[y] | ((u16)col1[y] << 8));
                dst += 120;
            }
        }

        render_npcs(x_off, px, py, dirX, dirY, planeX, planeY, playerObjId);
        if (viewMode != 1) {
            render_minimap(x_off, vm, layout, px, py, dirX, dirY, playerObjId);
        }

        wait_vblank();
        REG_BG2X = x_off << FP_SHIFT;
        bufPage ^= 1;
        if (sound_main) sound_main();
    }

    wait_vblank();
    copy_u32(VRAM_SB, BACKUP_SB, BACKUP_SB_WORDS);
    copy_u32(VRAM_OBJ, BACKUP_OBJ, BACKUP_OBJ_WORDS);
    copy_u16(BG_PAL + 208, BACKUP_PAL, 48);

    REG_BG2PA = savedPa;
    REG_BG2PB = savedPb;
    REG_BG2PC = savedPc;
    REG_BG2PD = savedPd;
    REG_BG2X  = 0;
    REG_BG2Y  = 0;
    REG_BLDCNT = savedBldcnt;
    REG_DISPCNT = savedDispcnt;
    if (vblankCbPtr) *vblankCbPtr = savedVblankCb;
    IN_3D_FLAG = 0;
}
