#include "pokeldn.h"

/* Survivors: one Pokemon of the party against waves of wild ones, on a screen of its own.
 *
 * mod_frame() puts play() in the place of the game's callback1 for one frame. play() runs on the main thread, with its own
 * V-blank handler, until the player leaves; the game's return to the field then rebuilds the map. All that changes is in
 * gDecompressionBuffer, 16 KiB that nobody uses while the field idles. Every picture comes from the cartridge: party icons,
 * front pictures, items, the effects of the moves, the tiles of five of its maps. The letters are the mod's. */

/* The machine -------------------------------------------------------------------------------------------------------- */

#define REG16(a)        (*(volatile u16 *)(0x04000000 + (a)))
#define REG32(a)        (*(volatile u32 *)(0x04000000 + (a)))
#define BG_PAL          ((volatile u16 *)0x05000000)
#define OBJ_PAL         ((volatile u16 *)0x05000200)
#define UI_TILES        0x06008000
#define BG_MAP(n)       ((volatile u16 *)(0x0600E000 + (n) * 0x800))
#define OBJ_TILE(n)     (0x06010000 + (n) * 32)
#define RETURN_TO_FIELD 0x354           /* past CB2_Overworld, on every cartridge: back to the map, from black */
#define RGB(r, g, b)    ((r) | (g) << 5 | (b) << 10)

/* Any memory, as words or halves: a struct is cleared and copied through these, which the compiler then knows. */
typedef u32 __attribute__((may_alias)) word;
typedef s16 __attribute__((may_alias)) half;

static inline void unpack(const void *from, void *to) {         /* to memory */
    register const void *r0 __asm__("r0") = from; register void *r1 __asm__("r1") = to;
    __asm__ volatile("swi 0x11" : "+r"(r0), "+r"(r1) : : "r2", "r3", "memory");
}
static inline void unpack_video(const void *from, void *to) {
    register const void *r0 __asm__("r0") = from; register void *r1 __asm__("r1") = to;
    __asm__ volatile("swi 0x12" : "+r"(r0), "+r"(r1) : : "r2", "r3", "memory");
}
static void copy(void *to, const void *from, u32 bytes) {       /* a multiple of 4 */
    volatile word *o = to; const word *i = from;
    for (bytes >>= 2; bytes; bytes--) *o++ = *i++;
}
static void fill(void *to, u32 value, u32 bytes) {
    volatile word *o = to;
    for (bytes >>= 2; bytes; bytes--) *o++ = value;
}

/* The rules ---------------------------------------------------------------------------------------------------------- */

enum { POWER, HASTE, AREA, PICKUP, ARMOR, REGEN, SPEED, CRIT, GROWTH, GREED, HEALTH, LUCK, STATS };
static const char *const STAT_NAMES[STATS] = {"POWER", "ATTACK SPEED", "AREA", "PICKUP RANGE", "ARMOR", "HEALING", "SPEED",
                                              "CRITICAL HITS", "EXP", "COINS", "MAX HP", "LUCK"};
static const u8 STAT_STEP[STATS] = {8, 6, 8, 20, 1, 1, 4, 5, 8, 15, 12, 10};    /* what a shrine adds, times its rarity */

enum { EMBER, LEAF, BUBBLE, SHOCK, ROLLOUT, SMOG, BONE, PSYWAVE, WEAPONS };
struct WeaponInfo {
    const char *name, *evolved, *what;
    u8 type, passive;                   /* what it evolves with */
    u8 power, wait;                     /* wait in 1/30 s */
    u8 shots, shots_more, evolved_shots;        /* one more every `shots_more` levels */
    u8 evolved_power, evolved_wait, song;
};
static const struct WeaponInfo WEAPON[WEAPONS] = {
    {"EMBER", "FIRE BLAST", "BURNS THE NEAREST FOE", 10, 0, 10, 34, 1, 3, 3, 34, 30, 144},
    {"RAZOR LEAF", "PETAL DANCE", "LEAVES WHERE YOU FACE", 12, 1, 7, 30, 2, 2, 3, 20, 5, 129},
    {"BUBBLE", "SURF", "SLOWS THE FOES IT HITS", 11, 2, 7, 42, 3, 2, 14, 30, 50, 117},
    {"THUNDERSHOCK", "THUNDER", "STRIKES FOES ANYWHERE", 13, 3, 14, 36, 1, 2, 9, 38, 34, 111},
    {"ROLLOUT", "ANCIENTPOWER", "ROCKS CIRCLING YOU", 5, 4, 8, 150, 2, 2, 7, 26, 90, 124},
    {"SMOG", "TOXIC", "CLOUDS OF POISON", 3, 5, 4, 80, 1, 3, 6, 10, 60, 141},
    {"BONEMERANG", "BONE RUSH", "FLIES OUT AND BACK", 4, 6, 11, 42, 1, 3, 8, 26, 44, 180},
    {"PSYWAVE", "SHADOW BALL", "FOLLOWS ITS TARGET", 14, 7, 11, 36, 1, 2, 3, 36, 26, 182},
};
#define MAX_LEVEL       8
struct Passive { const char *name; u8 item, stat, step; };
#define PASSIVES        10
#define PASSIVE_MAX     5
static const struct Passive PASSIVE[PASSIVES] = {               /* the first eight each evolve the weapon of the same number */
    {"CHARCOAL", 215, POWER, 10}, {"QUICK CLAW", 183, HASTE, 8}, {"MYSTIC WATER", 209, AREA, 10}, {"MAGNET", 208, PICKUP, 25},
    {"HARD STONE", 204, ARMOR, 1}, {"LEFTOVERS", 200, REGEN, 1}, {"CARBOS", 66, SPEED, 6}, {"SCOPE LENS", 198, CRIT, 8},
    {"LUCKY EGG", 197, GROWTH, 8}, {"AMULET COIN", 189, GREED, 20},
};
#define HELD            4               /* weapons, and passives, at once */

/* Bought with coins, for good. */
#define UPGRADES        8
#define UPGRADE_MAX     5
enum { UP_POWER, UP_HEALTH, UP_SPEED, UP_HASTE, UP_LUCK, UP_GROWTH, UP_REROLL, UP_REVIVE };
static const struct { const char *name; u16 cost; u8 max; } UPGRADE[UPGRADES] = {
    {"POWER +5%", 60, 5}, {"MAX HP +10%", 50, 5}, {"SPEED +3%", 60, 5}, {"ATK SPEED +4%", 90, 5},
    {"LUCK +10%", 70, 5}, {"EXP +5%", 80, 5}, {"REROLL +1", 60, 5}, {"REVIVE", 500, 2},
};

enum { CHASE, SWAY, RUSH, SHOOT };      /* how a foe comes */
#define S(n)            ((n) | SWAY << 12)
#define R(n)            ((n) | RUSH << 12)
#define T(n)            ((n) | SHOOT << 12)
struct Stage {
    const char *name;
    u8 group, num, tough;               /* tough: HP and damage, in tenths */
    u8 round;                           /* its patches are as they are, 3x3 */
    u16 floor, vary[4], patch[2], props[2];
    u16 music, boss_music;
    u16 foes[10][2], bosses[4];         /* each minute's; those of 2:30, 5:00, 7:30 and 10:00 */
    u16 reward;
    const char *reward_name;
};
#define STAGES          5
static const struct Stage STAGE[STAGES] = {
    {"ROUTE 1", 3, 19, 10, 0, 0x10, {0x11, 1, 8, 9}, {0xD3, 0xD3}, {0xD, 4}, 293, 297,
     {{16, 19}, {19, R(21)}, {29, 32}, {10, 13}, {43, S(17)}, {T(69), 52}, {R(58), 39}, {R(20), S(22)}, {T(44), 24}, {R(128), S(83)}},
     {17, 123, 115, 143}, 68, "RARE CANDY"},
    {"MT. MOON", 1, 3, 12, 0, 0x281, {0x281, 0x281, 0x281, 0x281}, {0x2F3, 0x2D0}, {0x282, 0x283}, 288, 296,
     {{S(41), 74}, {46, S(41)}, {27, 74}, {35, S(41)}, {R(66), 46}, {T(104), 74}, {S(42), 28}, {75, T(47)}, {36, S(42)}, {R(67), 75}},
     {47, 36, 76, 95}, 94, "MOON STONE"},
    {"POKEMON TOWER", 1, 93, 14, 1, 0x282, {0x282, 0x282, 0x282, 0x282}, {0x299, 0x299}, {0x291, 0x291}, 306, 341,
     {{S(92), 104}, {S(92), S(41)}, {104, 96}, {S(93), S(92)}, {109, R(19)}, {T(104), S(93)}, {S(198), T(92)}, {S(200), 110},
      {R(105), S(93)}, {T(200), S(42)}},
     {105, 97, 229, 94}, 200, "LEFTOVERS"},
    {"SEAFOAM ISLANDS", 1, 86, 17, 0, 0x281, {0x281, 0x281, 0x281, 0x281}, {0x2D0, 0x2D0}, {0x282, 0x283}, 305, 341,
     {{86, S(54)}, {T(116), 98}, {R(120), 90}, {79, 86}, {S(60), T(72)}, {S(55), R(120)}, {87, T(117)}, {80, R(99)},
      {T(91), S(73)}, {R(121), S(124)}},
     {99, 91, 131, 144}, 71, "PP MAX"},
    {"CERULEAN CAVE", 1, 72, 21, 0, 0x281, {0x281, 0x281, 0x281, 0x281}, {0x2D0, 0x2D0}, {0x282, 0x283}, 295, 340,
     {{T(64), 47}, {132, S(82)}, {S(101), S(42)}, {R(28), 24}, {R(67), T(64)}, {132, 40}, {R(26), 57}, {112, S(49)},
      {S(93), T(65)}, {R(68), 113}},
     {65, 130, 149, 150}, 1, "MASTER BALL"},
};
#undef S
#undef R
#undef T
#define MINUTE          3600

/* What it remembers -------------------------------------------------------------------------------------------------- */

struct Foe {
    s32 x, y;                           /* 1/256 of a pixel */
    s16 vx, vy, kx, ky;                 /* kx, ky: pushed back */
    s32 hp, max_hp;
    s16 sx, sy;                         /* on the screen */
    u8 live, kind, next, flash;
    u8 how, timer, slow, rank;          /* rank: 0, ELITE, MINI, BOSS */
    u8 radius, damage, speed, phase;
};
enum { ELITE = 1, MINI, BOSS };
#define FOES            72
struct Kind { u16 species, hp; u8 speed, damage, exp, how, palette, eff[WEAPONS]; };     /* eff: in tenths */
#define KINDS           8

enum { NONE, STRAIGHT, RETURN, HOMING, ORBIT, CLOUD, BOLT, SHOW, HOSTILE };
struct Shot {
    s32 x, y;
    s16 vx, vy, damage, life;
    u16 tile;
    u8 kind, weapon, pierce, radius;
    u8 hit[4], hits, age, angle;
    u8 frames, shift, big, palette, spin;        /* how it looks: as in LOOK */
    u8 push, flags;
};
enum { EXPLODES = 1, SLOWS = 2, FAINT_LOOK = 4 };
#define SHOTS           40

struct Gem { s16 x, y; u16 value; u8 live, state; };            /* state: 1 on the map, 2 on its way to the player */
#define GEMS            160

enum { BALL = 1, FREE_BALL, BOSS_BALL, CHARGE, CURSE, GREEDY, MAGNETS, BERRY, SMOKE, COINS, THINGS_KINDS };
struct Thing { s16 x, y; u8 kind, progress; u16 chunk; };
#define THINGS          8
#define CHUNKS          64

struct Number { s16 x, y; u8 left, wide; };
#define NUMBERS         12
struct Weapon { u8 id, level, evolved, angle; u16 wait; };
struct Held { u8 id, level; };
enum { C_WEAPON = 1, C_PASSIVE, C_STAT, C_COINS, C_HEAL, C_EVOLVE };
struct Card { u8 kind, id, gain, rarity; };

struct World {
    u32 late, shown;                    /* frames that took too long; `ticks` when the last one was shown */
    volatile u32 ticks;                 /* the V-blank handler's: V-blanks since the start, */
    volatile u8 ready, dim;             /* a frame waits, how dark the ground is, */
    volatile u16 scroll_x, scroll_y;    /* and where it shows */
    u16 panels;                         /* BG1 is the menus' */
    u16 held, pressed;
    u32 seed, run;                      /* run: what decides the ground of this one */
    u32 time, frame;                    /* of play, in frames */
    const struct Stage *stage;
    u8 stage_id, over, cleared, menu_line;
    u16 hero_species;
    u8 hero_place, hero_weapon;
    s32 x, y;                           /* the hero, 1/256 of a pixel */
    s16 cam_x, cam_y, map_x, map_y;
    s16 face_x, face_y;                 /* 256 long */
    u8 mirrored, walking, dash, dash_wait, safe, shake, hero_drawn, revives;
    s32 hp;
    s16 stat[STATS], extra[STATS], base[STATS];
    u16 regen, level;
    u32 exp, need, kills, coins, bank_exp;
    u8 rerolls, ncards, nweapons, npassives, balls, curse, greed, more_levels;
    struct Weapon weapons[HELD];
    struct Held passives[HELD];
    struct Card cards[4];
    u8 bosses, nkinds, foe_count, kind_a, kind_b, quiet, spawn_wait, boss_foe;
    u16 nearest;                        /* index of the nearest foe on the screen, or FOES */
    u8 heads[20] __attribute__((aligned(4)));
    u16 used_chunks[CHUNKS];
    u8 used_at, chunk_turn, toast_left, nobj;
    u16 icon_key[5];
    u8 icon_age[5], icon_clock;
    char line[34];
    s16 room[20];                       /* for sprites, on each 8 lines of the screen */
    u8 spare, turn, counted;            /* what comes now may be left out; which foe comes first when they do not fit;
                                         * the numbers added in this frame */
    struct Kind kinds[KINDS + 1];       /* the last: the boss with its big picture */
    struct Number numbers[NUMBERS];
    struct Thing things[THINGS];
    struct Shot shots[SHOTS];
    struct Foe foes[FOES];
    struct Gem gems[GEMS];
    u32 oam[256];
    u32 scratch[0x400];
};
#define W ((struct World *)0x0201C000)
_Static_assert(sizeof(struct World) <= 0x4000, "past gDecompressionBuffer");

/* Kept in the save, where SaveBlock1 has 64 bytes the game never uses; a Nuzlocke has the first 24. */
struct Record {
    u16 magic;
    u8 cleared, rewarded;               /* a bit for each stage */
    u32 coins, kills;
    u16 best[STAGES];                   /* seconds */
    u8 up[UPGRADES], runs[2];
};
#define RECORD_MAGIC 0x5653
_Static_assert(sizeof(struct Record) <= 40, "past the save's free bytes");
static struct Record *record(void) {
    struct Record *r = (struct Record *)(*game->save1 + 0x3AAC);
    if (r->magic != RECORD_MAGIC) {
        for (u32 i = 0; i < sizeof(*r); i++) ((u8 *)r)[i] = 0;
        r->magic = RECORD_MAGIC;
    }
    return r;
}

static const s16 SINE[65] = {0, 6, 13, 19, 25, 31, 38, 44, 50, 56, 62, 68, 74, 80, 86, 92, 98, 104, 109, 115, 121, 126, 132, 137, 142, 147, 152, 157, 162, 167, 172, 177, 181, 185, 190, 194, 198, 202, 206, 209, 213, 216, 220, 223, 226, 229, 231, 234, 237, 239, 241, 243, 245, 247, 248, 250, 251, 252, 253, 254, 255, 255, 256, 256, 256};
static s32 sine(u32 a) {                /* 256 a turn, 256 high */
    const u32 q = a & 63;
    const s32 v = SINE[a & 64 ? 64 - q : q];
    return a & 128 ? -v : v;
}
static inline s32 cosine(u32 a) { return sine(a + 64); }
static u32 chance(u32 n) {              /* 0 to n - 1 */
    u32 s = W->seed;
    s ^= s << 13, s ^= s >> 17, s ^= s << 5;
    W->seed = s;
    return (s >> 16) * n >> 16;
}
static inline s32 absolute(s32 v) { return v < 0 ? -v : v; }
static u32 far(s32 dx, s32 dy) {        /* about how long */
    dx = absolute(dx), dy = absolute(dy);
    return (u32)(dx > dy ? dx + (dy * 3 >> 3) : dy + (dx * 3 >> 3));
}
static void toward(s32 dx, s32 dy, s32 speed, s16 *vx, s16 *vy) {
    while (absolute(dx) > 4000 || absolute(dy) > 4000) dx >>= 1, dy >>= 1;
    const s32 n = (s32)far(dx, dy);
    if (!n) { *vx = 0, *vy = (s16)speed; return; }
    const s32 k = (speed << 12) / n;
    *vx = (s16)(dx * k >> 12), *vy = (s16)(dy * k >> 12);
}

/* Pictures ----------------------------------------------------------------------------------------------------------- */

/* Where things are in the sprites' memory, in tiles. */
enum { T_HERO = 0, T_KINDS = 32, T_BOSS = 288, T_DIGITS = 352, T_GOLD = 362, T_COIN = 372, T_DOT, T_BULLET = 376, T_ARROW = 380,
       T_HP = 384, T_PUFF = 388, T_WEAPONS = 400, WEAPON_TILES = 96, T_BLAST = 784, T_ICONS = 848, T_NUMBERS = 928 };
enum { P_WHITE = 3, P_BOSS, P_WEAPONS, P_BLAST = 9, P_MISC, P_ICONS };

/* The effects of the moves used: sheet, first tile, frames, 32x32 or 16x16, 1/60 s a frame as a shift, and if it
 * turns, up to which area (in %) it does so within its own square, without a wider and dearer one around. */
static const struct Look { u8 sheet, first, frames, big, shift, spin; } LOOK[WEAPONS * 2] = {
    {29, 16, 2, 1, 3, 0}, {33, 0, 4, 1, 2, 0}, {63, 0, 8, 0, 2, 0}, {96, 0, 4, 0, 3, 0}, {146, 0, 1, 0, 3, 0}, {107, 64, 2, 1, 3, 0},
    {37, 0, 5, 1, 2, 0}, {37, 0, 5, 1, 2, 0}, {58, 32, 1, 1, 3, 140}, {58, 0, 1, 1, 3, 105}, {242, 0, 1, 1, 3, 0}, {150, 0, 2, 0, 4, 0},
    {0, 0, 1, 1, 3, 100}, {0, 0, 1, 1, 3, 100}, {231, 0, 4, 0, 2, 0}, {176, 0, 1, 1, 3, 255},
};

static void load_effect(u32 sheet, u32 first, u32 tiles, u32 to, u32 palette) {
    unpack(game->effect_pics[sheet].data, W->scratch);
    copy((void *)OBJ_TILE(to), (u8 *)W->scratch + first * 32, tiles * 32);
    unpack(game->effect_palettes[sheet].data, W->scratch);
    if (sheet == 242) for (u32 i = 1; i < 16; i++) {            /* a white cloud: SMOG's is purple */
        half *color = (half *)W->scratch + i;
        const u32 light = *color >> 5 & 31;
        *color = (half)RGB(light * 5 / 8, light / 4, light * 3 / 4);
    }
    copy((void *)(OBJ_PAL + palette * 16), W->scratch, 32);
}
static void load_look(u32 id, u32 evolved, u32 to, u32 palette) {
    const struct Look *l = &LOOK[id * 2 + evolved];
    load_effect(l->sheet, l->first, l->frames * (l->big ? 16 : 4), to, palette);
}
static void load_icon(u32 species, u32 to) { copy((void *)OBJ_TILE(to), game->mon_icon((u16)species, 0, 1), 0x400); }

/* The sprite tile of a small picture, kept with the four others used last: an item's, or a weapon's (0x1000 | look). */
#define WEAPON_ICON 0x1000
static u32 icon_of(u32 key) {
    u32 at = 0;
    for (u32 i = 0; i < 5; i++) {
        if (W->icon_key[i] == key) { W->icon_age[i] = ++W->icon_clock; return i; }
        if ((u8)(W->icon_clock - W->icon_age[i]) > (u8)(W->icon_clock - W->icon_age[at])) at = i;
    }
    W->icon_key[at] = (u16)key, W->icon_age[at] = ++W->icon_clock;
    const u32 to = T_ICONS + at * 16;
    if (key & WEAPON_ICON) {
        const struct Look *l = &LOOK[key & 31];
        load_effect(l->sheet, l->first + (l->sheet == 37 ? 32 : 0), l->big ? 16 : 4, to, P_ICONS + at);
        return at;
    }
    unpack(game->item_icons[key][0], W->scratch);
    fill((void *)OBJ_TILE(to), 0, 512);
    for (u32 y = 0; y < 3; y++) copy((void *)OBJ_TILE(to + y * 4), (u8 *)W->scratch + y * 96, 96);
    unpack(game->item_icons[key][1], W->scratch);
    copy((void *)(OBJ_PAL + (P_ICONS + at) * 16), W->scratch, 32);
    return at;
}

/* 5x7 letters from the space to _: < > are arrows, @ [ an empty and a full mark, \ a skull; put() has a picture for ], a coin. */
static const u8 FONT[64][7] = {
    {0x00,0x00,0x00,0x00,0x00,0x00,0x00}, {0x04,0x04,0x04,0x04,0x04,0x00,0x04}, {0x0A,0x0A,0x00,0x00,0x00,0x00,0x00}, {0x0A,0x1F,0x0A,0x0A,0x1F,0x0A,0x00},
    {0x04,0x1E,0x05,0x0E,0x14,0x0F,0x04}, {0x13,0x0B,0x08,0x04,0x02,0x19,0x19}, {0x06,0x09,0x05,0x02,0x15,0x09,0x16}, {0x04,0x04,0x00,0x00,0x00,0x00,0x00},
    {0x08,0x04,0x02,0x02,0x02,0x04,0x08}, {0x02,0x04,0x08,0x08,0x08,0x04,0x02}, {0x00,0x15,0x0E,0x1F,0x0E,0x15,0x00}, {0x00,0x04,0x04,0x1F,0x04,0x04,0x00},
    {0x00,0x00,0x00,0x00,0x06,0x04,0x02}, {0x00,0x00,0x00,0x1F,0x00,0x00,0x00}, {0x00,0x00,0x00,0x00,0x00,0x06,0x06}, {0x10,0x08,0x08,0x04,0x02,0x02,0x01},
    {0x0E,0x11,0x19,0x15,0x13,0x11,0x0E}, {0x04,0x06,0x04,0x04,0x04,0x04,0x0E}, {0x0E,0x11,0x10,0x0C,0x02,0x01,0x1F}, {0x1F,0x08,0x04,0x08,0x10,0x11,0x0E},
    {0x08,0x0C,0x0A,0x09,0x1F,0x08,0x08}, {0x1F,0x01,0x0F,0x10,0x10,0x11,0x0E}, {0x0C,0x02,0x01,0x0F,0x11,0x11,0x0E}, {0x1F,0x10,0x08,0x04,0x02,0x02,0x02},
    {0x0E,0x11,0x11,0x0E,0x11,0x11,0x0E}, {0x0E,0x11,0x11,0x1E,0x10,0x08,0x06}, {0x00,0x06,0x06,0x00,0x06,0x06,0x00}, {0x00,0x06,0x06,0x00,0x06,0x04,0x02},
    {0x18,0x1C,0x1E,0x1F,0x1E,0x1C,0x18}, {0x00,0x00,0x1F,0x00,0x1F,0x00,0x00}, {0x03,0x07,0x0F,0x1F,0x0F,0x07,0x03}, {0x0E,0x11,0x10,0x08,0x04,0x00,0x04},
    {0x00,0x0E,0x11,0x11,0x11,0x0E,0x00}, {0x0E,0x11,0x11,0x1F,0x11,0x11,0x11}, {0x0F,0x11,0x11,0x0F,0x11,0x11,0x0F}, {0x0E,0x11,0x01,0x01,0x01,0x11,0x0E},
    {0x07,0x09,0x11,0x11,0x11,0x09,0x07}, {0x1F,0x01,0x01,0x0F,0x01,0x01,0x1F}, {0x1F,0x01,0x01,0x0F,0x01,0x01,0x01}, {0x0E,0x11,0x01,0x1D,0x11,0x11,0x1E},
    {0x11,0x11,0x11,0x1F,0x11,0x11,0x11}, {0x0E,0x04,0x04,0x04,0x04,0x04,0x0E}, {0x1C,0x08,0x08,0x08,0x08,0x09,0x06}, {0x11,0x09,0x05,0x03,0x05,0x09,0x11},
    {0x01,0x01,0x01,0x01,0x01,0x01,0x1F}, {0x11,0x1B,0x15,0x15,0x11,0x11,0x11}, {0x11,0x11,0x13,0x15,0x19,0x11,0x11}, {0x0E,0x11,0x11,0x11,0x11,0x11,0x0E},
    {0x0F,0x11,0x11,0x0F,0x01,0x01,0x01}, {0x0E,0x11,0x11,0x11,0x15,0x09,0x16}, {0x0F,0x11,0x11,0x0F,0x05,0x09,0x11}, {0x1E,0x01,0x01,0x0E,0x10,0x10,0x0F},
    {0x1F,0x04,0x04,0x04,0x04,0x04,0x04}, {0x11,0x11,0x11,0x11,0x11,0x11,0x0E}, {0x11,0x11,0x11,0x11,0x11,0x0A,0x04}, {0x11,0x11,0x11,0x15,0x15,0x15,0x0A},
    {0x11,0x11,0x0A,0x04,0x0A,0x11,0x11}, {0x11,0x11,0x11,0x0A,0x04,0x04,0x04}, {0x1F,0x10,0x08,0x04,0x02,0x01,0x1F}, {0x00,0x0E,0x1F,0x1F,0x1F,0x0E,0x00},
    {0x0E,0x11,0x1B,0x1F,0x0E,0x0A,0x00}, {0x0E,0x1B,0x1B,0x1B,0x1B,0x1B,0x0E}, {0x04,0x0E,0x1F,0x04,0x04,0x04,0x00}, {0x00,0x00,0x00,0x00,0x00,0x00,0x1F},
};
enum { WHITE, GOLD, RED, GRAY, BLUE, PURPLE, GREEN, ORANGE };
enum { U_EXP = 192, U_BOSS = 201, U_GEMS = 210, U_PANEL = 216, U_COIN = 225 };
static const u8 RARITY_COLOR[4] = {WHITE, BLUE, PURPLE, ORANGE};
static const char *const RARITY[4] = {"COMMON", "RARE", "EPIC", "LEGEND"};

static void letter(u32 to, u32 c, u32 color) {
    const u8 *rows = FONT[c];
    u32 tile[8];
    for (u32 y = 0; y < 8; y++) {
        const u32 ink = y < 7 ? rows[y] << 1 : 0, shade = y ? rows[y - 1] << 2 : 0;
        u32 row = 0;
        for (u32 x = 0; x < 8; x++) row |= (ink >> x & 1 ? color : shade >> x & 1 ? 2 : 0) << x * 4;
        tile[y] = row;
    }
    copy((void *)to, tile, 32);
}
static void plot(u32 tile, u32 wide, s32 x, s32 y, u32 color) { /* in scratch, `wide` tiles a row */
    u32 *row = &W->scratch[(tile + (u32)(y >> 3) * wide + (u32)(x >> 3)) * 8 + (u32)(y & 7)];
    *row = (*row & ~(15u << (x & 7) * 4)) | color << (x & 7) * 4;
}
static void disc(u32 tile, u32 wide, s32 middle, s32 radius, u32 color, u32 edge) {     /* in halves of a pixel */
    for (s32 y = 0; y < (s32)wide * 8; y++) for (s32 x = 0; x < (s32)wide * 8; x++) {
        const s32 dx = 2 * x + 1 - middle, dy = 2 * y + 1 - middle, d = dx * dx + dy * dy;
        if (d < radius * radius) plot(tile, wide, x, y, d < (radius - 3) * (radius - 3) ? color : edge);
    }
}

static void make_letters(void) {
    static const u16 colors[3][16] = {
        {0, RGB(31, 31, 31), RGB(3, 3, 7), RGB(20, 21, 24), RGB(13, 30, 13), RGB(5, 6, 13), RGB(15, 18, 27), RGB(8, 10, 18),
         RGB(4, 4, 8), RGB(9, 20, 31), RGB(12, 29, 12), RGB(30, 7, 7), RGB(10, 22, 31), RGB(12, 30, 14), RGB(31, 11, 12), RGB(31, 31, 31)},
        {0, RGB(31, 27, 8), RGB(3, 3, 7), RGB(12, 24, 31), RGB(31, 19, 5), RGB(8, 11, 22), RGB(31, 27, 8), RGB(20, 13, 3),
         RGB(4, 4, 8), RGB(9, 20, 31), RGB(12, 29, 12), RGB(30, 7, 7), RGB(10, 22, 31), RGB(12, 30, 14), RGB(31, 11, 12), RGB(31, 31, 31)},
        {0, RGB(31, 10, 9), RGB(3, 3, 7), RGB(26, 16, 31), RGB(9, 10, 14), RGB(5, 6, 13), RGB(31, 10, 9), RGB(16, 4, 5),
         RGB(4, 4, 8), RGB(9, 20, 31), RGB(12, 29, 12), RGB(30, 7, 7), RGB(10, 22, 31), RGB(12, 30, 14), RGB(31, 11, 12), RGB(31, 31, 31)}};
    static const u16 misc[16] = {0, RGB(31, 31, 31), RGB(3, 3, 7), RGB(31, 27, 8), RGB(23, 15, 3), RGB(31, 8, 8), RGB(10, 28, 11),
                                 RGB(10, 20, 31), RGB(24, 25, 28), RGB(15, 16, 20), RGB(2, 2, 4), RGB(31, 18, 26), RGB(18, 2, 5),
                                 RGB(10, 22, 31), RGB(12, 30, 14), RGB(31, 11, 12)};
    static const u8 ink[3] = {1, 3, 4};
    for (u32 p = 0; p < 3; p++) for (u32 i = 0; i < 16; i++) BG_PAL[(13 + p) * 16 + i] = colors[p][i];
    for (u32 i = 0; i < 16; i++) OBJ_PAL[P_MISC * 16 + i] = misc[i], OBJ_PAL[P_WHITE * 16 + i] = 0x7FFF;
    for (u32 k = 0; k < 3; k++) for (u32 c = 0; c < 64; c++) letter(UI_TILES + (k * 64 + c) * 32, c, ink[k]);

    fill(W->scratch, 0, sizeof(W->scratch));
    for (u32 bar = 0; bar < 2; bar++) for (u32 n = 0; n < 9; n++) for (s32 y = 1; y < 7; y++) for (s32 x = 0; x < 8; x++)
        plot(bar * 9 + n, 1, x, y, y == 1 || y == 6 ? 2 : (u32)x < n ? bar ? 11 : 9 : 8);
    static const u8 gem[8] = {0x10, 0x38, 0x7C, 0x7C, 0x7C, 0x38, 0x10, 0};
    for (u32 g = 0; g < 3; g++) for (s32 y = 0; y < 8; y++) for (s32 x = 0; x < 8; x++) {
        if (gem[y] >> x & 1) plot(18 + g, 1, x, y, y + x < 7 && y > 1 && y < 4 ? 15 : 12 + g);
        else if (y && gem[y - 1] >> x & 1) plot(18 + g, 1, x, y, 2);
    }
    for (s32 y = 0; y < 24; y++) for (s32 x = 0; x < 24; x++) {
        const s32 d = x < 23 - x ? x : 23 - x, e = y < 23 - y ? y : 23 - y;
        if (d + e < 2) continue;
        plot(24, 3, x, y, !d || !e || d + e < 3 ? 7 : d == 1 || e == 1 ? 6 : 5);
    }
    disc(33, 1, 8, 8, 1, 7);
    copy((void *)(UI_TILES + U_EXP * 32), W->scratch, 34 * 32);

    for (u32 i = 0; i < 10; i++) letter(OBJ_TILE(T_DIGITS + i), 16 + i, 1), letter(OBJ_TILE(T_GOLD + i), 16 + i, 3);
    fill(W->scratch, 0, sizeof(W->scratch));
    disc(0, 1, 8, 7, 3, 4);                                     /* T_COIN, then T_DOT, T_BULLET, T_ARROW */
    disc(1, 1, 8, 5, 1, 13);
    disc(4, 2, 16, 11, 1, 5);
    for (s32 x = 1; x < 16; x++) for (s32 y = 0; y < 16; y++) {
        const s32 off = absolute(2 * y - 15), room = x > 7 ? (16 - x) * 3 / 2 : 5;
        if (off < room) plot(8, 2, x, y, off < room - 2 && x > 1 && (x > 8 || off < 3) ? 3 : 2);
    }
    for (s32 i = 0; i < 3; i++) disc(16 + (u32)i * 4, 2, 16, 14 - i * 4, i ? 8 : 1, i ? 9 : 8);         /* T_PUFF */
    copy((void *)OBJ_TILE(T_COIN), W->scratch, 28 * 32);
}

/* The screen --------------------------------------------------------------------------------------------------------- */

#define HERO_X          120             /* the hero stays there */
#define HERO_Y          84
#define AFFINE          0x100
#define DOUBLE          0x300
#define BLEND           0x400
#define FRONT           0x0000          /* over the menus, or the field's own place */
#define FIELD           0x0400
#define BELOW           0x0800          /* foes, and what must not hide them */
enum { M_ELITE, M_MINI, M_SPIN, M_BACK, M_CLOUD, M_ARROW, M_PULSE };

static void on_vblank(void) {
    W->ticks++;
    if (!W->ready) return;
    REG32(0xD4) = (u32)W->oam;
    REG32(0xD8) = 0x07000000;
    REG32(0xDC) = 0x84000100;
    const u32 x = W->scroll_x, y = W->scroll_y;
    REG16(0x18) = REG16(0x1C) = (u16)x;
    REG16(0x1A) = REG16(0x1E) = (u16)y;
    REG16(0x14) = W->panels ? 0 : (u16)x;
    REG16(0x16) = W->panels ? 0 : (u16)y;
    REG16(0x0A) = W->panels ? 0x1D08 : 0x1D0A;
    REG16(0x50) = W->dim ? 0x2ECC : 0x2E00;
    REG16(0x54) = W->dim;
    W->ready = 0;
}

/* A line has 1210 cycles for its sprites, in the order of the list: one costs its width, 10 + twice its width with a
 * matrix, and in the Switch's emulator 2 when it is not on the line [main 0x28b40]. The ones after that are not drawn on
 * that line. `room` is what is left on each 8 lines, were all the others beside it; once `spare` is set, what does not fit
 * is left out whole. */
static void sprite(s32 x, s32 y, u32 a0, u32 a1, u32 a2) {
    static const u8 wide[12] = {8, 16, 32, 64, 16, 32, 32, 64, 8, 8, 16, 32}, tall[12] = {8, 16, 32, 64, 8, 8, 16, 32, 16, 32, 32, 64};
    const u32 shape = a0 >> 12 & 12 | a1 >> 14, twice = (a0 & DOUBLE) == DOUBLE;
    const s32 w = wide[shape] << twice, h = tall[shape] << twice;
    if (W->nobj >= 128 || x <= -w || x >= 240 || y <= -h || y >= 160) return;
    s16 *band = &W->room[y < 0 ? 0 : y >> 3], *const last = &W->room[y + h > 160 ? 19 : (y + h - 1) >> 3];
    if (W->spare) for (const s16 *b = band; b <= last; b++) if (*b <= 2 * W->nobj) return;
    const s32 cost = a0 & AFFINE ? 8 + 2 * w : w - 2;
    for (; band <= last; band++) *band = (s16)(*band - cost);
    u32 *o = &W->oam[W->nobj++ * 2];
    o[0] = ((u32)y & 255) | a0 | (((u32)x & 511) | a1) << 16;
    *(half *)(o + 1) = (half)a2;
}
static void matrix(u32 n, s32 a, s32 b, s32 c, s32 d) {
    half *at = (half *)W->oam + n * 16;
    at[3] = (half)a, at[7] = (half)b, at[11] = (half)c, at[15] = (half)d;
}

static void clear_room(void) {
    for (u32 i = 0; i < 20; i++) W->room[i] = 1210;
    W->nobj = 0, W->spare = 0, W->counted = 0;
}

/* Show the frame that was drawn, and read the buttons for the next one. */
static void present(void) {
    for (u32 i = W->nobj; i < 128; i++) W->oam[i * 2] = 0x200;
    clear_room();
    W->ready = 1;
    if (W->ticks != W->shown) W->late++;
    while (W->ready) {}
    W->shown = W->ticks;
    const u32 held = keys_held();
    W->pressed = (u16)(held & ~W->held);
    W->held = (u16)held;
}

static void put(u32 x, u32 y, const char *text, u32 color) {
    volatile u16 *to = BG_MAP(0) + y * 32 + x;
    const u32 look = (color / 3) * 64 | (13 + color % 3) << 12;
    for (; *text; text++) *to++ = (u16)(*text == ']' ? U_COIN | 14 << 12 : look + ((u32)(u8)*text - 32));
}
static char *add(char *to, const char *text) {
    while (*text) *to++ = *text++;
    *to = 0;
    return to;
}
static char *add_number(char *to, u32 n, u32 digits) {          /* at least `digits` of them */
    char all[10];
    u32 count = 0;
    do { all[count++] = (char)('0' + n % 10); n /= 10; } while (n || count < digits);
    while (count) *to++ = all[--count];
    *to = 0;
    return to;
}
static u32 length(const char *text) { u32 n = 0; while (text[n]) n++; return n; }
static void put_middle(u32 y, const char *text, u32 color) { put((30 - length(text)) / 2, y, text, color); }
static void put_right(u32 x, u32 y, const char *text, u32 color) { put(x - length(text), y, text, color); }
static char *add_clock(char *to, u32 seconds) {
    return add_number(add(add_number(to, seconds / 60, 2), ":"), seconds % 60, 2);
}
static void clear_text(u32 from, u32 to) { fill((void *)(BG_MAP(0) + from * 32), 0, (to - from) * 64); }

static void panel(u32 x, u32 y, u32 wide, u32 high, u32 look) { /* 0, 1 chosen, 2 red */
    for (u32 j = 0; j < high; j++) for (u32 i = 0; i < wide; i++)
        BG_MAP(1)[(y + j) * 32 + x + i] = (u16)((U_PANEL + (!j ? 0 : j + 1 == high ? 6 : 3) + (!i ? 0 : i + 1 == wide ? 2 : 1)) | (13 + look) << 12);
}
static void draw(void);
static void open_panels(u32 dim) {      /* one frame without them first: they would show at the field's place */
    fill((void *)BG_MAP(1), 0, 0x800);
    W->panels = 1, W->dim = (u8)dim;
    for (u32 i = 0; i < GEMS; i++) if (W->gems[i].state == 1) W->gems[i].state = 0;
    draw();
    present();
}
static void close_panels(void) {
    fill((void *)BG_MAP(1), 0, 0x800);
    W->panels = W->dim = 0;
    W->pressed = 0;                     /* A here is no dash there */
    clear_text(1, 20);
}
static void toast(const char *text, u32 color) {
    clear_text(4, 5);
    put_middle(4, text, color);
    W->toast_left = 130;
}

/* The ground --------------------------------------------------------------------------------------------------------- */

struct Tileset { u8 packed, second, rest[2]; const void *tiles; const u16 *palettes; const u16 *metatiles; };
struct Layout { s32 width, height; const u16 *border, *map; const struct Tileset *sets[2]; };
#define FIRST_TILES     640

static const struct Layout *layout(void) { return game->map_header_of(W->stage->group, W->stage->num)->layout; }

static void load_ground(void) {
    const struct Layout *l = layout();
    for (u32 i = 0; i < 2; i++) {
        const struct Tileset *t = l->sets[i];
        const u32 to = 0x06000000 + i * FIRST_TILES * 32;
        if (t->packed) unpack_video(t->tiles, (void *)to);
        else copy((void *)to, t->tiles, i ? 0x3000 : 0x5000);
        copy((void *)(BG_PAL + i * 7 * 16), t->palettes + i * 7 * 16, i ? 6 * 32 : 7 * 32);
    }
    BG_PAL[0] = 0;
}
static u32 mix(u32 x, u32 y) {
    u32 h = x * 374761393u + y * 668265263u + W->run;
    h = (h ^ h >> 13) * 1274126177u;
    return h ^ h >> 16;
}
/* The metatile at a place of the endless ground: the floor, and in some blocks of 8x8 a patch with its edges. */
static u32 ground_at(s32 x, s32 y, u32 *solid) {
    const struct Stage *s = W->stage;
    const u32 block = mix((u32)(x >> 3), (u32)(y >> 3)), one = mix((u32)x + 77777, (u32)y);
    *solid = 0;
    if (!(block & 3)) {
        const u32 wide = s->round ? 3 : 3 + (block >> 4 & 3), high = s->round ? 3 : 3 + (block >> 6 & 3);
        const u32 i = ((u32)x & 7) - 1, j = ((u32)y & 7) - 1;
        if (i < wide && j < high)
            return s->patch[block >> 8 & 1] + (!i ? 0u : i + 1 == wide ? 2u : 1u) + (!j ? 0u : j + 1 == high ? 16u : 8u);
    }
    if ((one & 63) < 2 && ((u32)x + 1 > 2 || (u32)y + 1 > 2)) {
        *solid = s->props[one >> 8 & 1] >= 0x280;               /* flowers and grass are not in the way */
        return s->props[one >> 8 & 1];
    }
    return one >> 6 & 3 ? s->floor : s->vary[one >> 10 & 3];
}
static void draw_cell(s32 x, s32 y) {
    u32 solid;
    const u32 id = ground_at(x, y, &solid), at = ((u32)y & 15) * 64 + ((u32)x & 15) * 2;
    const struct Tileset *t = layout()->sets[id >= FIRST_TILES];
    const u16 *from = t->metatiles + (id >= FIRST_TILES ? id - FIRST_TILES : id) * 8;
    volatile u16 *low = BG_MAP(3) + at, *high = BG_MAP(2) + at;
    low[0] = from[0], low[1] = from[1], low[32] = from[2], low[33] = from[3];
    high[0] = from[4], high[1] = from[5], high[32] = from[6], high[33] = from[7];
}
static void scroll(void) {
    const s32 x = W->cam_x >> 4, y = W->cam_y >> 4;             /* in 16 bits, as the map comes round */
    const s32 dx = (s16)((x - W->map_x) << 4) >> 4, dy = (s16)((y - W->map_y) << 4) >> 4;
    const s32 wx = ((W->x >> 8) - HERO_X) >> 4, wy = ((W->y >> 8) - HERO_Y) >> 4;
    if (absolute(dx) > 2 || absolute(dy) > 2) {
        for (s32 j = 0; j < 11; j++) for (s32 i = 0; i < 16; i++) draw_cell(wx + i, wy + j);
    } else {
        for (s32 n = 0; n < absolute(dx); n++) for (s32 j = 0; j < 11; j++) draw_cell(dx > 0 ? wx + 15 - n : wx + n, wy + j);
        for (s32 n = 0; n < absolute(dy); n++) for (s32 i = 0; i < 16; i++) draw_cell(wx + i, dy > 0 ? wy + 10 - n : wy + n);
    }
    W->map_x = (s16)x, W->map_y = (s16)y;
}

/* What the hero is worth --------------------------------------------------------------------------------------------- */

static void know_hero(u32 species) {
    const struct SpeciesInfo *s = &game->species_info[species];
    static const u8 first[18] = {ROLLOUT, ROLLOUT, BONE, SMOG, BONE, ROLLOUT, LEAF, PSYWAVE, SHOCK, SMOG, EMBER, BUBBLE, LEAF, SHOCK,
                                 PSYWAVE, BUBBLE, BONE, SMOG};
    const u32 might = s->attack > s->sp_attack ? s->attack : s->sp_attack;
    for (u32 i = 0; i < STATS; i++) W->base[i] = 100;
    W->base[HEALTH] = (s16)(60 + s->hp * 2 / 5);
    W->base[POWER] = (s16)(90 + might / 6);
    W->base[ARMOR] = (s16)((s->defense + s->sp_defense) / 70);
    W->base[SPEED] = (s16)(270 + s->speed * 6 / 10);
    W->base[HASTE] = W->base[REGEN] = 0;
    W->base[CRIT] = 5;
    W->hero_weapon = first[s->types[0] < 18 ? s->types[0] : 0];
}
static void work_out(void) {
    const u8 *up = record()->up;
    s32 *const more = (s32 *)W->scratch;
    for (u32 i = 0; i < STATS; i++) more[i] = W->extra[i];
    for (u32 i = 0; i < W->npassives; i++) {
        const struct Passive *p = &PASSIVE[W->passives[i].id];
        more[p->stat] += p->step * W->passives[i].level;
    }
    more[POWER] += up[UP_POWER] * 5, more[HASTE] += up[UP_HASTE] * 4, more[LUCK] += up[UP_LUCK] * 10;
    more[GROWTH] += up[UP_GROWTH] * 5, more[SPEED] += up[UP_SPEED] * 3;
    for (u32 i = 0; i < STATS; i++) W->stat[i] = (s16)(W->base[i] + more[i]);
    W->stat[SPEED] = (s16)(W->base[SPEED] * (100 + more[SPEED]) / 100);
    W->stat[HEALTH] = (s16)(W->base[HEALTH] * (10 + up[UP_HEALTH]) / 10 + more[HEALTH]);
}
static u32 weapon_shots(u32 id, u32 level, u32 evolved) {
    const struct WeaponInfo *w = &WEAPON[id];
    return evolved ? w->evolved_shots : w->shots + (level - 1) / w->shots_more;
}
static u32 weapon_power(u32 id, u32 level, u32 evolved) {
    const struct WeaponInfo *w = &WEAPON[id];
    return (evolved ? w->evolved_power : w->power * (6 + level) / 7u) * (u32)W->stat[POWER] / 100;
}
static u32 weapon_wait(u32 id, u32 level, u32 evolved) {        /* frames */
    const struct WeaponInfo *w = &WEAPON[id];
    return (evolved ? w->evolved_wait * 2u : w->wait * 2u * (32 - level) / 31) * 100 / (100 + (u32)W->stat[HASTE]);
}

/* Foes --------------------------------------------------------------------------------------------------------------- */

static u32 minutes(void) { const u32 m = W->time / MINUTE; return m > 9 ? 9 : m; }
static u32 growth(void) {               /* of the foes, in tenths */
    const u32 t = W->time / 360;        /* tenths of a minute */
    return 10 + t * 5 / 10 + t * t / 110 + (t > 100 ? (t - 100) * (t - 100) / 12 : 0) + W->curse * 2u;
}
static void know_kind(u32 slot, u32 what) {
    struct Kind *k = &W->kinds[slot];
    const u32 species = what & 0xFFF;
    const struct SpeciesInfo *s = &game->species_info[species];
    const u32 might = s->attack > s->sp_attack ? s->attack : s->sp_attack;
    k->species = (u16)species, k->how = (u8)(what >> 12);
    k->hp = (u16)(5 + s->hp / 9 + s->defense / 20);
    k->speed = (u8)(88 + (s->speed > 130 ? 130 : s->speed) * 6 / 10);
    k->damage = (u8)(4 + might / 14);
    k->palette = game->icon_palette_of[species];
    for (u32 w = 0; w < WEAPONS; w++) {
        u32 worth = 10;
        for (const u8 *c = game->type_chart; *c != 0xFF; c += 3)
            if (*c == WEAPON[w].type && (c[1] == s->types[0] || (c[1] == s->types[1] && s->types[0] != s->types[1])))
                worth = c[2] > 10 ? worth * 3 / 2 : worth * 2 / 3;
        k->eff[w] = (u8)worth;
    }
}
static void load_kind(u32 slot, u32 what) {
    know_kind(slot, what);
    load_icon(what & 0xFFF, T_KINDS + slot * 32);
}
static struct Foe *add_foe(u32 kind, u32 rank, s32 x, s32 y) {  /* x, y: from the hero, in pixels */
    static const u8 times[4] = {1, 9, 28, 55}, radius[4] = {9, 12, 16, 26};
    for (u32 i = 0; i < FOES; i++) {
        struct Foe *f = &W->foes[i];
        if (f->live) continue;
        const struct Kind *k = &W->kinds[kind];
        const u8 next = f->next;        /* somebody beaten this very frame is still in a list */
        for (u32 n = 0; n < sizeof(*f) / 4; n++) ((word *)f)[n] = 0;
        f->next = next;
        f->x = W->x + x * 256, f->y = W->y + y * 256;
        f->live = 1, f->kind = (u8)kind, f->rank = (u8)rank, f->how = k->how, f->phase = (u8)chance(256);
        f->radius = radius[rank], f->speed = rank ? (u8)(k->speed * 9 / 10) : k->speed;
        f->damage = (u8)(k->damage * W->stage->tough / 10 + minutes() + rank * 3);
        f->hp = f->max_hp = (s32)(k->hp * growth() * W->stage->tough * times[rank] / 100);
        f->sx = f->sy = -99;
        W->foe_count++;
        return f;
    }
    return 0;
}
static struct Foe *add_around(u32 kind, u32 rank) {             /* just out of the screen, more often where the hero goes */
    const u32 roll = chance(10);
    s32 x = (s32)chance(300) - 150, y = (s32)chance(230) - 110;
    if (roll < 3 && W->walking) {
        if (W->face_x) x = W->face_x > 0 ? 142 : -142;
        else y = W->face_y > 0 ? 100 : -108;
    } else if (roll & 1) x = roll & 2 ? 142 : -142;
    else y = roll & 2 ? 100 : -108;
    return add_foe(kind, rank, x, y);
}

static void add_number_at(s32 x, s32 y, u32 value, u32 gold) {
    if (W->counted >= 4) return;        /* one blow on a horde: a few tell enough, and each takes time */
    W->counted++;
    u32 at = 0;
    for (u32 i = 0; i < NUMBERS; i++) if (W->numbers[i].left < W->numbers[at].left) at = i;
    struct Number *n = &W->numbers[at];
    if (value > 9999) value = 9999;
    u32 wide = value > 999 ? 4 : value > 99 ? 3 : value > 9 ? 2 : 1;
    n->x = (s16)(x - (s32)wide * 4), n->y = (s16)y, n->left = 34, n->wide = (u8)wide;
    const u32 to = T_NUMBERS + at * 4;
    for (u32 i = wide; i < 4; i++) fill((void *)OBJ_TILE(to + i), 0, 32);
    while (wide--) {
        const u32 tenth = value * 6554 >> 16;                   /* right up to 16388 */
        copy((void *)OBJ_TILE(to + wide), (const void *)OBJ_TILE((gold ? T_GOLD : T_DIGITS) + value - tenth * 10), 32);
        value = tenth;
    }
}

static struct Shot *add_shot(u32 kind, s32 x, s32 y, u32 life) {
    for (u32 i = 0; i < SHOTS; i++) {
        struct Shot *s = &W->shots[i];
        if (s->kind) continue;
        for (u32 n = 0; n < sizeof(*s) / 4; n++) ((word *)s)[n] = 0;
        s->kind = (u8)kind, s->x = x, s->y = y, s->life = (s16)life;
        s->hit[0] = s->hit[1] = s->hit[2] = s->hit[3] = 0xFF;
        return s;
    }
    return 0;
}
static void show(s32 x, s32 y, u32 blast) {                     /* an explosion, or a puff of dust */
    struct Shot *s = add_shot(SHOW, x, y, blast ? 16 : 12);
    if (!s) return;
    s->tile = blast ? T_BLAST : T_PUFF, s->palette = blast ? P_BLAST : P_MISC;
    s->frames = blast ? 4 : 3, s->shift = 2, s->big = (u8)blast;
}

static void drop(u32 kind, s32 x, s32 y) {
    u32 at = THINGS;
    for (u32 i = 0; i < THINGS; i++) if (!W->things[i].kind) { at = i; break; }
    if (at == THINGS) {                 /* full: one that lies there anyway comes back later */
        for (u32 i = 0; i < THINGS; i++) if (W->things[i].chunk) at = i;
        if (at == THINGS) return;
    }
    struct Thing *t = &W->things[at];
    t->kind = (u8)kind, t->x = (s16)(x >> 8), t->y = (s16)(y >> 8), t->progress = 0, t->chunk = 0;
}
static void add_gem(s32 x, s32 y, u32 value) {
    const s16 gx = (s16)((x >> 8) & ~7), gy = (s16)((y >> 8) & ~7);
    const u32 place = (u16)gx | (u32)(u16)gy << 16;             /* both at once: a horde that falls asks this often */
    struct Gem *free = 0;
    for (struct Gem *g = W->gems, *const end = g + GEMS; g < end; g++) {
        if (!g->live) { if (!free) free = g; continue; }
        if (*(const word *)g == place && g->state != 2) {
            g->value = (u16)(g->value + value), g->live = g->value > 11 ? 3 : g->value > 2 ? 2 : 1;
            if (g->state == 1) g->state = 0;
            return;
        }
    }
    if (!free) { W->bank_exp += value; return; }                /* the next one found is worth it all */
    free->x = gx, free->y = gy, free->state = 0;
    free->value = (u16)(value + W->bank_exp), W->bank_exp = 0;
    free->live = free->value > 11 ? 3 : free->value > 2 ? 2 : 1;
}

static void sound_of(u32 n) {           /* not more than one every few frames: they are many */
    if (W->quiet) return;
    W->quiet = 5;
    game->sound((u16)n);
}

static void beat(struct Foe *f) {
    f->live = 0;
    W->foe_count--;
    W->kills++;
    const u32 minute = minutes();
    if (f->rank == BOSS) {
        for (u32 i = 0; i < 6; i++) show(f->x + ((s32)chance(60) - 30) * 256, f->y + ((s32)chance(60) - 30) * 256, 1);
        for (u32 i = 0; i < FOES; i++) {                        /* and everyone else flees */
            struct Foe *o = &W->foes[i];
            if (!o->live || o->rank) continue;
            o->live = 0, W->foe_count--;
            add_gem(o->x, o->y, 3);
            if (i & 1) show(o->x, o->y, 0);
        }
        W->cleared = 1, W->shake = 40;
        game->sound(171);
        drop(BOSS_BALL, f->x, f->y);
        return;
    }
    show(f->x, f->y, f->rank != 0);
    if (f->rank) {
        add_gem(f->x, f->y, f->rank == MINI ? 60 + minute * 10 : 15 + minute * 3);
        drop(f->rank == MINI ? BOSS_BALL : FREE_BALL, f->x, f->y);
        W->shake = 16;
        game->sound(171);
        return;
    }
    add_gem(f->x, f->y, 1 + minute / 2 + (chance(12) ? 0 : 3));
    if (!chance(12)) {
        const u32 won = (1 + minute / 4) * (u32)W->stat[GREED];
        W->coins += won / 100 + (chance(100) < won % 100), sound_of(23);
    }
    const u32 roll = chance(1400) * 100 / (u32)W->stat[LUCK];
    if (roll < 5) drop(BERRY, f->x, f->y);
    else if (roll < 7) drop(MAGNETS, f->x, f->y);
    else if (roll < 9) drop(SMOKE, f->x, f->y);
    else if (roll < 14) drop(COINS, f->x, f->y);
}
static void hurt(struct Foe *f, u32 power, u32 weapon, s32 kx, s32 ky) {
    const u32 worth = W->kinds[f->kind].eff[weapon], crit = chance(100) < (u32)W->stat[CRIT];
    u32 amount = (power * worth * (8 + chance(5)) + 50) / 100;
    if (crit) amount *= 2;
    if (!amount) amount = 1;
    f->hp -= (s32)amount;
    f->flash = 6;
    if (!f->rank) f->kx = (s16)kx, f->ky = (s16)ky;
    add_number_at(f->sx, f->sy - 12, amount, crit || worth > 10);
    if (f->hp <= 0) beat(f);
    else sound_of(crit || worth > 10 ? 14 : 13);
}
/* Everyone within `radius` of a place on the screen. */
static void hurt_around(s32 x, s32 y, s32 radius, u32 power, u32 weapon, s32 push, u32 slow) {
    s32 from = (y - radius + 6) >> 4, to = (y + radius + 58) >> 4;
    from = from < 0 ? 0 : from, to = to > 13 ? 13 : to;
    for (s32 b = from; b <= to; b++) for (u32 i = W->heads[b]; i != 0xFF; ) {
        struct Foe *f = &W->foes[i];
        i = f->next;
        const s32 dx = f->sx - x, dy = f->sy - y, r = radius + f->radius - 3;
        if (!f->live || dx > r || dx < -r || dy > r || dy < -r || (s32)far(dx, dy) > r) continue;
        if (slow) f->slow = 90;
        const s32 n = (s32)far(dx, dy) + 1;
        hurt(f, power, weapon, dx * push / n, dy * push / n);
    }
}

static void hurt_hero(u32 amount) {
    if (W->safe || W->over) return;
    const s32 armor = W->stat[ARMOR];
    amount = (s32)amount > armor + 1 ? amount - (u32)armor : 1;
    W->hp -= (s32)amount;
    W->safe = 26, W->shake = W->shake < 8 ? 8 : W->shake, W->hero_drawn = 0;
    game->sound(12);
    if (W->hp > 0) return;
    if (W->revives) {
        W->revives--;
        W->hp = W->stat[HEALTH] / 2, W->safe = 180;
        hurt_around(HERO_X, HERO_Y, 110, 60 * growth() / 10, ROLLOUT, 1200, 0);
        toast("REVIVED!", GOLD);
        game->sound(25);
        return;
    }
    W->hp = 0, W->over = 1;
}

static void hostile(s32 x, s32 y, s32 vx, s32 vy, u32 damage) {
    struct Shot *s = add_shot(HOSTILE, x, y, 200);
    if (!s) return;
    s->vx = (s16)vx, s->vy = (s16)vy, s->damage = (s16)damage;
    s->tile = T_BULLET, s->palette = P_MISC, s->frames = 1;
}
/* What only the great ones do: rings of bullets, a charge, a call for help. */
static void boss_mind(struct Foe *f, s32 dx, s32 dy) {
    f->timer++;
    const u32 t = f->timer, power = (u32)f->damage * 2 / 3;
    if (t < 150) return;
    if (t == 150) {
        f->phase = (u8)(f->phase + 1 + chance(2));
        game->sound(95);
        return;
    }
    const u32 what = f->phase & 3;
    if (t < 176) { f->vx = f->vy = 0; if (t & 4) f->flash = 2; return; }
    if (what == 0 || (what == 3 && f->rank == MINI)) {          /* a charge */
        if (t == 176) toward(dx, dy, 760, &f->vx, &f->vy);
        if (t < 214) return;
    } else if (what == 1) {                                     /* rings */
        f->vx = f->vy = 0;
        if (t == 176 || (t == 200 && f->rank == BOSS) || (t == 224 && f->rank == BOSS)) {
            const u32 n = f->rank == BOSS ? 12 : 8, turn = t == 200 ? 10 : 0;
            for (u32 i = 0; i < n; i++) hostile(f->x, f->y, cosine(i * 256 / n + turn) * 5 / 4, sine(i * 256 / n + turn) * 5 / 4, power);
            sound_of(54);
        }
        if (t < 226) return;
    } else if (what == 2) {                                     /* one after the other, at the hero */
        f->vx = f->vy = 0;
        if (!(t & 7)) {
            s16 vx, vy;
            toward(dx, dy, 460, &vx, &vy);
            hostile(f->x, f->y, vx, vy, power);
            sound_of(54);
        }
        if (t < 226) return;
    } else for (u32 i = 0; i < 8; i++) add_around(W->kind_b, 0);
    f->timer = 0;
}

static void foes(void) {
    const s32 cam_x = (W->x >> 8) - HERO_X, cam_y = (W->y >> 8) - HERO_Y;
    const u32 frame = W->frame;
    u32 best = 0xFFFF;
    W->nearest = FOES;
    for (u32 b = 0; b < 20; b += 4) *(word *)(W->heads + b) = 0xFFFFFFFF;
    for (u32 i = 0; i < FOES; i++) {
        struct Foe *f = &W->foes[i];
        if (!f->live) continue;
        s32 sx = (f->x >> 8) - cam_x, sy = (f->y >> 8) - cam_y;
        if (sx < -70 || sx > 310 || sy < -70 || sy > 230) {     /* left behind: it comes back on another side */
            const s32 dx = sx - HERO_X, dy = sy - HERO_Y;
            f->x = W->x + (absolute(dx) > absolute(dy) ? (dx > 0 ? -144 : 144) : dx > 140 ? 140 : dx < -140 ? -140 : dx) * 256;
            f->y = W->y + (absolute(dx) > absolute(dy) ? (dy > 100 ? 100 : dy < -100 ? -100 : dy) : dy > 0 ? -110 : 104) * 256;
            sx = (f->x >> 8) - cam_x, sy = (f->y >> 8) - cam_y;
            if (f->how == 7) f->how = CHASE;
        }
        f->sx = (s16)sx, f->sy = (s16)sy;
        if (f->flash) f->flash--;
        const s32 dx = HERO_X - sx, dy = HERO_Y - sy;
        if (f->rank >= MINI) {
            if (!((i ^ frame) & 7) && f->timer < 150) toward(dx, dy, f->speed, &f->vx, &f->vy);
            boss_mind(f, dx, dy);
        } else if (!((i ^ frame) & 7) && f->how != 7) {         /* 7: straight on, a stampede */
            const s32 speed = f->slow ? f->speed / 2 : f->speed;
            f->timer++;
            if (f->slow) f->slow = f->slow > 8 ? f->slow - 8 : 0;
            if (f->how != RUSH || f->timer < 14) toward(dx, dy, speed, &f->vx, &f->vy);
            if (f->how == SWAY) {
                const s32 s = sine(frame * 2 + f->phase), vx = f->vx, vy = f->vy;
                f->vx = (s16)(vx - vy * s / 256), f->vy = (s16)(vy + vx * s / 256);
            } else if (f->how == RUSH && f->timer >= 14) {
                if (f->timer < 18) f->vx = f->vy = 0;
                else if (f->timer == 18) toward(dx, dy, speed * 3, &f->vx, &f->vy);
                else if (f->timer > 23) f->timer = 0;
            } else if (f->how == SHOOT && f->timer > 20 && sx > 0 && sx < 240 && sy > 0 && sy < 160) {
                if (f->timer < 25) f->vx = f->vy = 0;
                else {
                    s16 vx, vy;
                    f->timer = (u8)chance(8);
                    toward(dx, dy, 330, &vx, &vy);
                    hostile(f->x, f->y, vx, vy, f->damage);
                }
            }
        }
        if (f->kx | f->ky) {
            f->x += f->kx, f->y += f->ky;
            f->kx = (s16)(f->kx * 3 / 4), f->ky = (s16)(f->ky * 3 / 4);
        } else f->x += f->vx, f->y += f->vy;

        const s32 b = (sy + 32) >> 4;
        if (b < 0 || b > 13 || sx < -24 || sx > 264) { f->next = 0xFF; continue; }
        u32 other = W->heads[b];
        for (u32 n = 0; n < 3 && other != 0xFF; n++) {          /* they keep some room between them */
            const struct Foe *o = &W->foes[other];
            const s32 ox = sx - o->sx, oy = sy - o->sy;
            if (ox < 13 && ox > -13 && oy < 12 && oy > -12) {
                f->x += ox >= 0 ? 150 : -150, f->y += oy >= 0 ? 110 : -110;
                break;
            }
            other = o->next;
        }
        f->next = W->heads[b], W->heads[b] = (u8)i;
        const u32 d = far(dx, dy);
        if (d < best) best = d, W->nearest = (u16)i;
        if (d < (u32)f->radius + 5u) hurt_hero(f->damage);
    }
}

/* Weapons ------------------------------------------------------------------------------------------------------------ */

static struct Shot *shoot(u32 slot, u32 kind, s32 x, s32 y, s32 vx, s32 vy, u32 life, u32 pierce) {
    const struct Weapon *w = &W->weapons[slot];
    const struct Look *l = &LOOK[w->id * 2 + w->evolved];
    struct Shot *s = add_shot(kind, x, y, life);
    if (!s) return 0;
    s->vx = (s16)vx, s->vy = (s16)vy, s->weapon = w->id, s->pierce = (u8)pierce;
    s->damage = (s16)weapon_power(w->id, w->level, w->evolved);
    s->tile = (u16)(T_WEAPONS + slot * WEAPON_TILES), s->palette = (u8)(P_WEAPONS + slot);
    s->frames = l->frames, s->shift = l->shift, s->big = l->big, s->spin = l->spin;
    s->radius = l->big ? 10 : 7;
    return s;
}
static void strike(u32 slot, struct Foe *f) {
    const struct Weapon *w = &W->weapons[slot];
    struct Shot *s = shoot(slot, BOLT, f->x, f->y - 6 * 256, 0, 0, 20, 0);
    if (!s) return;
    hurt_around(f->sx, f->sy, (w->evolved ? 26 : 15) * W->stat[AREA] / 100, (u32)s->damage, SHOCK, 200, 0);
}
static void fire(u32 slot) {
    struct Weapon *w = &W->weapons[slot];
    const u32 n = weapon_shots(w->id, w->level, w->evolved), e = w->evolved;
    const struct Foe *near = W->nearest < FOES ? &W->foes[W->nearest] : 0;
    s16 vx = 0, vy = 0;
    if (near) toward(near->sx - HERO_X, near->sy - HERO_Y, 256, &vx, &vy);
    else if (w->id != ROLLOUT && w->id != LEAF && w->id != SMOG && w->id != BUBBLE) return;     /* nobody there: it waits */
    w->wait = (u16)weapon_wait(w->id, w->level, e);
    w->angle = (u8)(w->angle + 1);
    switch (w->id) {
    case EMBER: case BONE: case PSYWAVE:
        for (u32 i = 0; i < n; i++) {
            const s32 turn = w->id == BONE ? (s32)(i * 256 / n) : (i & 1 ? 1 : -1) * (s32)((i + 1) / 2) * (w->id == EMBER ? 11 : 24);
            const s32 c = cosine((u32)turn), s = sine((u32)turn), x = (vx * c - vy * s) >> 8, y = (vx * s + vy * c) >> 8;
            const s32 speed = w->id == EMBER ? 11 : w->id == BONE ? 13 : e ? 8 : 10;      /* in quarters of a pixel */
            struct Shot *shot = shoot(slot, w->id == EMBER ? STRAIGHT : w->id == BONE ? RETURN : HOMING, W->x, W->y,
                                      x * speed / 4, y * speed / 4, w->id == PSYWAVE ? 150 : 110, w->id == EMBER ? 0 : w->id == BONE ? 99 : e ? 12 : 1);
            if (!shot) break;
            if (w->id == EMBER && e) shot->flags = EXPLODES;
            if (w->id == PSYWAVE) shot->angle = 0xFF;
            shot->push = w->id == BONE ? 2 : 1;
        }
        break;
    case LEAF:
        for (u32 i = 0; i < n; i++) {
            s32 x = W->face_x, y = W->face_y;
            if (e) x = cosine(w->angle * 11u + i * 256 / n), y = sine(w->angle * 11u + i * 256 / n);
            else {
                const s32 turn = (s32)i * 9 - (s32)(n - 1) * 9 / 2, c = cosine((u32)turn), s = sine((u32)turn), a = x;
                x = (a * c - y * s) >> 8, y = (a * s + y * c) >> 8;
            }
            struct Shot *shot = shoot(slot, STRAIGHT, W->x, W->y, x * (e ? 9 : 15) / 4, y * (e ? 9 : 15) / 4, 90, e ? 2 : w->level / 3u);
            if (!shot) break;
        }
        break;
    case BUBBLE: {
        const u32 from = chance(256);
        for (u32 i = 0; i < n; i++) {
            const u32 a = from + i * 256 / n;
            const s32 speed = e ? 9 : 4 + (s32)chance(3);
            struct Shot *shot = shoot(slot, STRAIGHT, W->x, W->y, cosine(a) * speed / 4, sine(a) * speed / 4, e ? 50 : 130, e ? 99 : 1 + w->level / 3u);
            if (!shot) break;
            shot->flags = SLOWS, shot->push = e ? 6 : 1;
        }
        break;
    }
    case SHOCK: {
        u32 left = n;
        for (u32 tries = 0; tries < 40 && left; tries++) {
            struct Foe *f = &W->foes[tries ? chance(FOES) : W->nearest];
            if (f->live && f->sx > 0 && f->sx < 240 && f->sy > 0 && f->sy < 160) strike(slot, f), left--;
        }
        break;
    }
    case ROLLOUT:
        for (u32 i = 0; i < n; i++) {
            struct Shot *shot = shoot(slot, ORBIT, W->x, W->y, 0, 0, e ? w->wait : 170, 0);
            if (!shot) break;
            shot->angle = (u8)(i * 256 / n), shot->push = 4, shot->pierce = 46;
        }
        if (!e) w->wait = (u16)(w->wait + 120);
        break;
    case SMOG:
        for (u32 i = 0; i < n; i++) {
            struct Shot *shot;
            if (e) {
                shot = shoot(slot, ORBIT, W->x, W->y, 0, 0, w->wait, 0);
                if (!shot) break;
                shot->angle = (u8)(i * 256 / n), shot->pierce = 30, shot->radius = 18;
                continue;
            }
            const struct Foe *f = &W->foes[chance(FOES)];
            s32 x = W->x + ((s32)chance(160) - 80) * 256, y = W->y + ((s32)chance(110) - 55) * 256;
            if (f->live && f->sx > 10 && f->sx < 230 && f->sy > 10 && f->sy < 150) x = f->x, y = f->y;
            shot = shoot(slot, CLOUD, x, y, 0, 0, 170, 0);
            if (!shot) break;
            shot->radius = 19;
        }
        break;
    }
    if (w->id == ROLLOUT || (w->id == SMOG && e) || (w->id == LEAF && e)) return;
    sound_of(WEAPON[w->id].song);
}
static void arm(void) {
    for (u32 i = 0; i < W->nweapons; i++) {
        struct Weapon *w = &W->weapons[i];
        if (w->wait) w->wait--;
        if (!w->wait) fire(i);
    }
}

static void shots(void) {
    const s32 cam_x = (W->x >> 8) - HERO_X, cam_y = (W->y >> 8) - HERO_Y;
    for (u32 i = 0; i < SHOTS; i++) {
        struct Shot *s = &W->shots[i];
        if (!s->kind) continue;
        s->age++;
        if (--s->life <= 0) {
            if (s->flags & EXPLODES) goto blast;
            s->kind = NONE;
            continue;
        }
        if (s->kind == SHOW || s->kind == BOLT) continue;
        const u32 area = (u32)W->stat[AREA];
        if (s->kind == ORBIT) {
            const s32 r = s->pierce * (s32)area / 100, out = s->age < 16 ? s->age * r / 16 : r;
            s->angle = (u8)(s->angle + (s->weapon == SMOG ? 1 : 3));
            s->x = W->x + cosine(s->angle) * out, s->y = W->y + sine(s->angle) * out;
        }
        s->x += s->vx, s->y += s->vy;
        const s32 sx = (s->x >> 8) - cam_x, sy = (s->y >> 8) - cam_y;
        if (s->kind == ORBIT || s->kind == CLOUD) {
            const u32 every = s->kind == ORBIT && s->weapon != SMOG ? 11 : 21;
            if (!((u32)s->age % every)) hurt_around(sx, sy, s->radius * (s32)area / 100, (u32)s->damage, s->weapon, s->push * 100, s->weapon == SMOG);
            continue;
        }
        if (s->kind == HOSTILE) {
            const s32 dx = sx - HERO_X, dy = sy - HERO_Y;
            if (dx < 8 && dx > -8 && dy < 9 && dy > -9) { hurt_hero((u32)s->damage); s->kind = NONE; }
            else if (sx < -20 || sx > 260 || sy < -20 || sy > 180) s->kind = NONE;
            continue;
        }
        if (s->kind == RETURN) {
            if (s->age > 24) {
                if (s->age == 25) s->hits = 0, s->hit[0] = s->hit[1] = s->hit[2] = s->hit[3] = 0xFF;
                if (!(s->age & 3)) toward(HERO_X - sx, HERO_Y - sy, 900, &s->vx, &s->vy);
                if (absolute(sx - HERO_X) + absolute(sy - HERO_Y) < 14) { s->kind = NONE; continue; }
            } else if (s->age > 14) s->vx = (s16)(s->vx * 7 / 8), s->vy = (s16)(s->vy * 7 / 8);
        } else if (s->kind == HOMING && !(s->age & 3)) {
            if (s->angle >= FOES || !W->foes[s->angle].live) {
                const u32 other = chance(FOES);
                s->angle = (u8)(W->foes[other].live && W->foes[other].sx > 0 && W->foes[other].sx < 240 ? other : W->nearest < FOES ? W->nearest : 0xFF);
            }
            if (s->angle < FOES) {
                s16 vx, vy;
                toward(W->foes[s->angle].sx - sx, W->foes[s->angle].sy - sy, 620, &vx, &vy);
                s->vx = (s16)((s->vx * 3 + vx) / 4), s->vy = (s16)((s->vy * 3 + vy) / 4);
            }
        }
        if (sx < -20 || sx > 260 || sy < -20 || sy > 180) { if (s->kind != RETURN) s->kind = NONE; continue; }
        if ((i ^ W->frame) & 1) continue;                       /* each every other frame */
        const s32 r = s->radius * (s32)area / 100;
        s32 from = (sy - r + 16) >> 4, to = (sy + r + 48) >> 4;
        from = from < 0 ? 0 : from, to = to > 13 ? 13 : to;
        for (s32 b = from; b <= to; b++) for (u32 at = W->heads[b]; at != 0xFF; ) {
            struct Foe *f = &W->foes[at];
            const u32 me = at;
            at = f->next;
            const s32 dx = f->sx - sx, dy = f->sy - sy, room = r + f->radius - 3;
            if (dx > room || dx < -room || dy > room || dy < -room || !f->live) continue;
            if (s->hit[0] == me || s->hit[1] == me || s->hit[2] == me || s->hit[3] == me) continue;
            if (s->flags & EXPLODES) goto blast;
            s->hit[s->hits++ & 3] = (u8)me;
            if (s->flags & SLOWS) f->slow = 200;
            hurt(f, (u32)s->damage, s->weapon, s->vx * s->push / 3, s->vy * s->push / 3);
            if (s->pierce != 99 && !s->pierce--) { s->kind = NONE; goto next; }
        }
next:   continue;
blast:  s->kind = NONE;
        hurt_around((s->x >> 8) - cam_x, (s->y >> 8) - cam_y, 30 * (s32)area / 100, (u32)s->damage, s->weapon, 300, 0);
        show(s->x, s->y, 1);
    }
}

/* What lies on the ground -------------------------------------------------------------------------------------------- */

static void gems(void) {
    const s32 px = W->x >> 8, py = W->y >> 8;
    const s32 reach = 32 * W->stat[PICKUP] / 100;
    const u32 left = (u32)(W->cam_x >> 3), top = (u32)(W->cam_y >> 3);
    for (u32 i = 0; i < GEMS; i++) {
        struct Gem *g = &W->gems[i];
        if (!g->live || (g->state != 2 && ((i ^ W->frame) & 3))) continue;
        const s32 dx = (s16)(px - g->x - 4), dy = (s16)(py - g->y - 4);
        volatile u16 *cell = &BG_MAP(1)[((u32)g->y >> 3 & 31) * 32 + ((u32)g->x >> 3 & 31)];
        if (g->state == 2) {
            const s32 d = (s32)far(dx, dy);
            if (d < 7) {
                W->exp += (u32)g->value * (u32)W->stat[GROWTH] / 100 + (chance(100) < (u32)g->value * (u32)W->stat[GROWTH] % 100);
                g->live = 0;
                sound_of(30);
                continue;
            }
            const s32 k = 5 * 4096 / d;
            g->x = (s16)(g->x + dx * k / 4096), g->y = (s16)(g->y + dy * k / 4096);
            continue;
        }
        if (dx < reach && dx > -reach && dy < reach && dy > -reach) {
            if (g->state) *cell = 0;
            g->state = 2;
            continue;
        }
        const u32 in = ((u32)(g->x >> 3) - left & 0x1FFF) < 31 && ((u32)(g->y >> 3) - top & 0x1FFF) < 21;
        if (in && !g->state) *cell = (u16)((U_GEMS + g->live - 1u) | 13 << 12), g->state = 1;
        else if (!in && g->state) *cell = 0, g->state = 0;
    }
}
static void call_gems(void) {
    for (u32 i = 0; i < GEMS; i++) if (W->gems[i].live && W->gems[i].state != 2) W->gems[i].state = 2;
    fill((void *)BG_MAP(1), 0, 0x800);
}

static u32 price(void) { return W->balls ? 5 + W->balls * 10u + W->balls * W->balls * 2u : 0; }

/* One of the nine blocks of 512 pixels around the hero, each frame: what it holds is always the same in one run. */
static void explore(void) {
    if (++W->chunk_turn > 8) W->chunk_turn = 0;
    const s32 cx = (W->x >> 17) + W->chunk_turn % 3 - 1, cy = (W->y >> 17) + W->chunk_turn / 3 - 1;
    const u32 h = mix((u32)cx + 5000, (u32)cy + 900), id = (((u32)cx & 127) << 7 | ((u32)cy & 127)) + 1;
    if ((h & 15) > 10) return;
    for (u32 i = 0; i < CHUNKS; i++) if (W->used_chunks[i] == id) return;
    u32 at = THINGS;
    for (u32 i = 0; i < THINGS; i++) {
        if (W->things[i].kind && W->things[i].chunk == id) return;
        if (!W->things[i].kind) at = i;
    }
    if (at == THINGS) return;
    static const u8 kinds[16] = {BALL, BALL, BALL, BALL, BALL, BALL, CHARGE, CHARGE, CHARGE, CHARGE, CURSE, CURSE, GREEDY, MAGNETS, BERRY, BERRY};
    struct Thing *t = &W->things[at];
    t->kind = kinds[h >> 4 & 15], t->progress = 0, t->chunk = (u16)id;
    t->x = (s16)(cx * 512 + 80 + (s32)(h >> 8 & 255) * 11 / 8), t->y = (s16)(cy * 512 + 80 + (s32)(h >> 16 & 255) * 11 / 8);
}
static void use_up(struct Thing *t) {
    if (t->chunk) W->used_chunks[W->used_at++ % CHUNKS] = t->chunk;
    t->kind = 0;
}

static void open_ball(u32 tier);
static void choose_stat(void);

static void things(void) {
    explore();
    for (u32 i = 0; i < THINGS; i++) {
        struct Thing *t = &W->things[i];
        if (!t->kind) continue;
        const s32 dx = (s16)(t->x - (s16)(W->x >> 8)), dy = (s16)(t->y - (s16)(W->y >> 8));
        const s32 d = (s32)far(dx, dy);
        if (t->chunk && d > 900) { t->kind = 0; continue; }
        if (t->kind == CHARGE || t->kind == CURSE || t->kind == GREEDY) {       /* stand there a while */
            if (d > 34) { if (t->progress && !(W->frame & 1)) t->progress--; continue; }
            if (t->progress < (t->kind == CHARGE ? 150 : 60)) {
                t->progress++;
                if (!(t->progress & 15)) sound_of(55u + t->progress / 24u);
                continue;
            }
            const u32 kind = t->kind;
            use_up(t);
            if (kind == CHARGE) choose_stat();
            else if (kind == CURSE) {
                for (u32 n = 0; n < 3; n++) add_around(n & 1 ? W->kind_a : W->kind_b, ELITE);
                toast("STRONG FOES ARE COMING!", RED);
                game->sound(95);
            } else {
                W->greed++, W->curse += 2;
                W->extra[GREED] += 40, W->extra[GROWTH] += 15;
                work_out();
                toast("MORE COINS, TOUGHER FOES!", GOLD);
                game->sound(25);
            }
            continue;
        }
        if (d > 15) continue;
        const u32 kind = t->kind;
        if (kind == BALL && W->coins < price()) {
            if (!W->toast_left) toast("NOT ENOUGH COINS", GRAY);
            continue;
        }
        use_up(t);
        if (kind == BALL) W->coins -= price(), W->balls++, open_ball(0);
        else if (kind == FREE_BALL) open_ball(1);
        else if (kind == BOSS_BALL) open_ball(2);
        else if (kind == MAGNETS) { call_gems(); toast("EVERY GEM COMES TO YOU", BLUE); game->sound(25); }
        else if (kind == COINS) { W->coins += (10 + minutes() * 2) * (u32)W->stat[GREED] / 100; game->sound(25); }
        else if (kind == BERRY) {
            W->hp += W->stat[HEALTH] * 3 / 10;
            if (W->hp > W->stat[HEALTH]) W->hp = W->stat[HEALTH];
            W->hero_drawn = 0;
            game->sound(1);
        } else if (kind == SMOKE) {
            hurt_around(HERO_X, HERO_Y, 150, 45 * growth() / 10, ROLLOUT, 700, 0);
            W->shake = 24;
            game->sound(171);
        }
    }
}

/* The minutes -------------------------------------------------------------------------------------------------------- */

static void stampede(void) {            /* a crowd that runs across, or a ring that closes */
    const u32 m = minutes();
    if (m & 1) {
        for (u32 i = 0; i < 20; i++) add_foe(W->kind_a, 0, cosine(i * 256 / 20) * 135 / 256, sine(i * 256 / 20) * 110 / 256);
        toast("THEY ARE ALL AROUND!", RED);
    } else {
        const s32 side = chance(2) ? 1 : -1;
        for (u32 i = 0; i < 14; i++) {
            struct Foe *f = add_foe(W->kind_a, 0, side * (145 + (s32)(i & 1) * 18), (s32)i * 14 - 95);
            if (f) f->how = 7, f->vx = (s16)(-side * 420), f->vy = 0;
        }
        toast("A STAMPEDE!", RED);
    }
    game->sound(95);
}
static void send_boss(u32 n) {
    const u32 species = W->stage->bosses[n];
    u32 slot = KINDS;
    if (n < 3) {
        slot = (W->nkinds++) % KINDS;
        load_kind(slot, species);
    } else {
        know_kind(slot, species);
        unpack_video(game->front_pics[species].data, (void *)OBJ_TILE(T_BOSS));
        unpack(game->mon_palettes[species].data, W->scratch);
        copy((void *)(OBJ_PAL + P_BOSS * 16), W->scratch, 32);
    }
    struct Foe *f = add_foe(slot, n < 3 ? MINI : BOSS, 0, -118);
    if (!f) {                           /* no room: somebody gives theirs up */
        for (u32 i = 0; i < FOES; i++) if (W->foes[i].live && !W->foes[i].rank) { W->foes[i].live = 0, W->foe_count--; break; }
        f = add_foe(slot, n < 3 ? MINI : BOSS, 0, -118);
    }
    if (f) W->boss_foe = (u8)(f - W->foes);
    toast(n < 3 ? "SOMETHING BIG IS COMING!" : "THE BOSS IS HERE!", RED);
    W->shake = 30;
    game->cry((u16)species, 0);
    if (n == 3) game->sound(W->stage->boss_music);
}
static void direct(void) {
    const u32 t = W->time++, m = minutes(), second = t / 60;
    if (!(t % MINUTE) && t < 10 * MINUTE) {
        W->kind_a = W->nkinds++ % KINDS, load_kind(W->kind_a, W->stage->foes[m][0]);
        W->kind_b = W->nkinds++ % KINDS, load_kind(W->kind_b, W->stage->foes[m][1]);
    }
    static const u16 boss_at[4] = {150, 300, 450, 600};
    if (W->bosses < 4 && second >= boss_at[W->bosses]) send_boss(W->bosses++);
    if (!(t % 60)) {
        if (second % 60 == 40) add_around(chance(2) ? W->kind_a : W->kind_b, ELITE);
        if (second % 60 == 20 && second > 60) stampede();
        if (W->stat[REGEN] && ++W->regen >= 3) {
            W->regen = 0;
            if (W->hp < W->stat[HEALTH]) W->hp += W->stat[REGEN], W->hero_drawn = 0;
            if (W->hp > W->stat[HEALTH]) W->hp = W->stat[HEALTH];
        }
    }
    if (W->spawn_wait) { W->spawn_wait--; return; }
    u32 wanted = 9 + t / 720 + (second % 60 > 44 ? 8 : 0);      /* more at the end of each minute */
    if (wanted > FOES - 8) wanted = FOES - 8;
    if (W->bosses == 4 && !W->cleared) wanted /= 2;
    W->spawn_wait = (u8)(m < 8 ? 26 - m * 3 : 4);
    for (u32 i = 0; i < 1 + m / 3 && W->foe_count < wanted; i++) add_around(chance(3) ? W->kind_a : W->kind_b, 0);
}

/* The picture of a frame --------------------------------------------------------------------------------------------- */

static void icon_sprite(u32 key, s32 x, s32 y, u32 look) {      /* x, y: its middle */
    const u32 at = icon_of(key), small = key & WEAPON_ICON ? !LOOK[key & 31].big : 0, off = small ? 8 : key & WEAPON_ICON ? 16 : 12;
    sprite(x - (s32)off, y - (s32)off, 0, small ? 0x4000 : 0x8000, (T_ICONS + at * 16) | look | (P_ICONS + at) << 12);
}
static void digits(s32 x, s32 y, u32 n, u32 look) {             /* small ones, ending at x */
    do { sprite(x -= 7, y, 0, 0, (T_DIGITS + n % 10) | look | P_MISC << 12); n /= 10; } while (n);
}
static void draw_hp(void) {
    u32 tile[4][8];
    const s32 full = W->stat[HEALTH], wide = W->hp <= 0 ? 0 : 1 + W->hp * 27 / full;
    const u32 color = W->hp * 4 < full ? 5 : W->hp * 2 < full ? 3 : 6;
    for (u32 t = 0; t < 4; t++) for (u32 y = 0; y < 8; y++) {
        u32 row = 0;
        for (u32 x = 0; x < 8 && y > 1 && y < 6; x++) {
            const s32 at = (s32)(t * 8 + x) - 2;
            const u32 edge = y == 2 || y == 5 || at == -1 || at == 28;
            if (at < -1 || at > 28) continue;
            row |= (edge ? 2 : at < wide ? color : 9) << x * 4;
        }
        tile[t][y] = row;
    }
    copy((void *)OBJ_TILE(T_HP), tile, sizeof(tile));
    W->hero_drawn = 1;
}
static void draw_things(void) {
    static const u8 items[THINGS_KINDS] = {0, 4, 3, 2, 93, 213, 110, 208, 142, 194, 189};
    s32 near_d = 1400, near_x = 0, near_y = 0;
    for (u32 i = 0; i < THINGS; i++) {
        const struct Thing *t = &W->things[i];
        if (!t->kind) continue;
        const s32 dx = (s16)(t->x - (s16)(W->x >> 8)), dy = (s16)(t->y - (s16)(W->y >> 8)), d = (s32)far(dx, dy);
        const s32 sx = dx + HERO_X, sy = dy + HERO_Y;
        if (sx < -40 || sx > 280 || sy < -40 || sy > 200) {
            if (d < near_d) near_d = d, near_x = dx, near_y = dy;
            continue;
        }
        const s32 up = sine(W->frame * 4 + i * 60) / 100;
        icon_sprite(items[t->kind], sx, sy + up, FIELD);
        if (t->kind == BALL && price()) {
            digits(sx + 12, sy + 13, price(), FIELD);
            sprite(sx - 17, sy + 13, 0, 0, T_COIN | FIELD | P_MISC << 12);
        } else if (t->kind >= CHARGE && t->kind <= GREEDY) {
            const u32 full = t->kind == CHARGE ? 150 : 60;
            for (u32 n = 0; n < 12; n++) {
                const u32 lit = t->progress * 12u > n * full && t->progress;
                sprite(sx + cosine(n * 256 / 12 + W->frame / 4) * 32 / 256 - 4, sy + sine(n * 256 / 12 + W->frame / 4) * 32 / 256 - 4, 0, 0,
                       (lit ? T_COIN : T_DOT) | FIELD | P_MISC << 12);
            }
        }
    }
    if (near_d < 1400) {                /* the way to the nearest */
        s16 c, s;
        toward(near_x, near_y, 256, &c, &s);
        matrix(M_ARROW, c, s, -s, c);
        sprite(HERO_X + c * 50 / 256 - 8, HERO_Y + s * 50 / 256 - 8, AFFINE, 0x4000 | M_ARROW << 9, T_ARROW | FIELD | P_MISC << 12);
    }
}
/* 1: what hurts the hero, 0: the moves, 2: clouds and explosions, under the foes. */
static void draw_shots(u32 part) {
    const s32 area = W->stat[AREA];
    for (u32 i = 0; i < SHOTS; i++) {
        const struct Shot *t = &W->shots[i];
        if (!t->kind || (t->kind == HOSTILE ? 1u : t->kind == CLOUD || t->kind == SHOW || (t->weapon == SMOG && t->kind == ORBIT) ? 2u : 0u) != part) continue;
        const s32 x = (t->x >> 8) - W->cam_x, y = (t->y >> 8) - W->cam_y;
        const u32 at = t->frames > 1 ? (u32)(t->age >> t->shift) % t->frames : 0;
        const u32 tile = (t->tile + at * (t->big ? 16 : 4)) | (part == 2 ? BELOW : FIELD) | (u32)t->palette << 12;
        if (t->kind == CLOUD) sprite(x - 32, y - 32, DOUBLE | BLEND, 0x8000 | M_CLOUD << 9, tile);
        else if (t->kind == SHOW && t->big) sprite(x - 32, y - 32, DOUBLE, 0x8000 | M_MINI << 9, tile);
        else if (t->spin >= area) sprite(x - 16, y - 16, AFFINE, 0x8000 | (t->weapon == PSYWAVE ? M_PULSE : M_SPIN) << 9, tile);
        else if (t->spin) sprite(x - 32, y - 32, DOUBLE, 0x8000 | M_SPIN << 9, tile);
        else sprite(x - (t->big ? 16 : 8), y - (t->big ? 16 : 8), 0, t->big ? 0x8000 : 0x4000, tile);
    }
}
static void draw_foe(const struct Foe *f) {
    const u32 white = f->flash > 2 ? P_WHITE : W->kinds[f->kind].palette, frame = W->frame;
    const u32 turned = f->vx > 0 ? 0x1000 : 0, at = T_KINDS + f->kind * 32u + ((frame + f->phase) >> 4 & 1) * 16;
    if (!f->rank) sprite(f->sx - 16, f->sy - 18, 0, 0x8000 | turned, at | BELOW | white << 12);
    else if (f->rank != BOSS) sprite(f->sx - 32, f->sy - 34, DOUBLE, 0x8000 | (f->rank == ELITE ? M_ELITE : M_MINI) << 9, at | BELOW | white << 12);
    else sprite(f->sx - 32, f->sy - 36 + sine(frame * 3) / 80, 0, 0xC000 | turned, T_BOSS | BELOW | (f->flash > 2 ? P_WHITE : P_BOSS) << 12);
}
/* The lowest on the screen are in front. When a line cannot hold them all, they take turns, whole: a shimmer, with
 * the great ones and those near the hero first. */
static u32 is_close(const struct Foe *f) {
    return f->rank > ELITE || (absolute(f->sx - HERO_X) < 52 && absolute(f->sy - HERO_Y) < 52);
}
static void draw_foes(void) {
    const u32 from = W->nobj;
    s16 room[20];
    u32 crowded = 0;
    for (u32 i = 0; i < 20; i++) room[i] = W->room[i];
    for (s32 b = 13; b >= 0; b--) for (u32 i = W->heads[b]; i != 0xFF; i = W->foes[i].next)
        if (W->foes[i].live) draw_foe(&W->foes[i]);
    for (u32 i = 0; i < 20; i++) crowded |= W->room[i] < 2 * W->nobj;
    if (!crowded && W->nobj < 128) return;
    for (u32 i = 0; i < 20; i++) W->room[i] = room[i];
    W->nobj = (u8)from;
    W->spare = 1;
    for (u32 near = 2; near--; ) for (u32 n = 0; n < FOES; n++) {
        const struct Foe *f = &W->foes[W->turn];
        W->turn = W->turn + 1 < FOES ? W->turn + 1 : 0;
        if (f->live && is_close(f) == near) draw_foe(f);
    }
    W->turn = W->turn + 7 < FOES ? W->turn + 7 : W->turn + 7 - FOES;
}
static void draw(void) {
    const s32 cam_x = (W->x >> 8) - HERO_X, cam_y = (W->y >> 8) - HERO_Y;
    const u32 frame = W->frame;
    W->cam_x = (s16)cam_x, W->cam_y = (s16)cam_y;
    scroll();
    W->scroll_x = (u16)cam_x;
    W->scroll_y = (u16)(cam_y + (W->shake ? (W->shake & 2) - 1 : 0));

    const s32 area = W->stat[AREA], c = cosine(frame * 10) * 100 / area, s = sine(frame * 10) * 100 / area, cloud = 20000 / area;
    matrix(M_ELITE, 170, 0, 0, 170), matrix(M_MINI, 122, 0, 0, 122);
    matrix(M_SPIN, c, s, -s, c), matrix(M_CLOUD, cloud, 0, 0, cloud);
    matrix(M_PULSE, c * 5 / 3, s * 5 / 3, -s * 5 / 3, c * 5 / 3);           /* SHADOW BALL, not to hide everything */

    /* The first of the list are in front, and sure to be drawn: the hero, what hurts, the foes, then the rest. */
    if (!W->hero_drawn) draw_hp();
    sprite(HERO_X - 16, HERO_Y + 14, 0x4000, 0x4000, T_HP | FIELD | P_MISC << 12);
    const u32 step = W->walking ? frame >> 3 & 1 : frame >> 5 & 1, turn = 0x8000 | (W->mirrored ? 0x1000 : 0);
    const u32 look = (T_HERO + step * 16) | (u32)game->icon_palette_of[W->hero_species] << 12;
    if (!(W->safe & 4) || W->dash) sprite(HERO_X - 16, HERO_Y - 18, 0, turn, look | FIELD);
    draw_shots(1);
    draw_foes();
    W->spare = 1;
    draw_things();
    draw_shots(0);
    for (u32 i = 0; i < NUMBERS; i++) {
        struct Number *n = &W->numbers[i];
        if (!n->left) continue;
        if (!W->panels) { if (--n->left > 20 || n->left & 1) n->y--; }
        sprite(n->x, n->y, 0x4000, 0x4000, (T_NUMBERS + i * 4) | FIELD | P_MISC << 12);
    }
    if (W->dash) for (s32 i = 1; i < 4; i++)
        sprite(HERO_X - 16 - W->face_x * i * 9 / 256, HERO_Y - 18 - W->face_y * i * 9 / 256, BLEND, turn, look | BELOW);
    draw_shots(2);
    for (u32 i = 0; i < GEMS; i++) {
        const struct Gem *g = &W->gems[i];
        if (g->live && g->state == 2) sprite((s16)(g->x - (s16)cam_x), (s16)(g->y - (s16)cam_y), 0, 0, T_DOT | FIELD | P_MISC << 12);
    }
    W->spare = 0;
}

static void bar(u32 x, u32 y, u32 cells, u32 part, u32 whole, u32 tiles) {
    if (part > whole) part = whole;
    while (whole > 100000) whole >>= 1, part >>= 1;
    u32 left = whole ? part * cells * 8 / whole : 0;
    for (u32 i = 0; i < cells; i++) {
        const u32 n = left > 8 ? 8 : left;
        BG_MAP(0)[y * 32 + x + i] = (u16)((tiles + n) | 13 << 12);
        left -= n;
    }
}
static void draw_status(void) {
    char *at;
    bar(0, 0, 30, W->exp, W->need, U_EXP);
    if (W->frame & 7) return;
    clear_text(1, 3);
    add_number(add(W->line, "LV "), W->level, 1), put(0, 1, W->line, WHITE);
    add_clock(W->line, W->time / 60), put_middle(1, W->line, W->time >= 10 * MINUTE ? RED : WHITE);
    add_number(add(W->line, "]"), W->coins, 1), put_right(30, 1, W->line, GOLD);
    at = add(W->line, "\\"), add_number(at, W->kills, 1), put_right(30, 2, W->line, GRAY);
    const struct Foe *f = &W->foes[W->boss_foe];
    clear_text(19, 20);
    if (W->boss_foe < FOES && f->live && f->rank >= MINI) bar(3, 19, 24, (u32)f->hp, (u32)f->max_hp, U_BOSS);
}

/* Upgrades ----------------------------------------------------------------------------------------------------------- */

static struct Weapon *weapon(u32 id) {
    for (u32 i = 0; i < W->nweapons; i++) if (W->weapons[i].id == id) return &W->weapons[i];
    return 0;
}
static struct Held *passive(u32 id) {
    for (u32 i = 0; i < W->npassives; i++) if (W->passives[i].id == id) return &W->passives[i];
    return 0;
}
static void apply(const struct Card *c) {
    const s32 health = W->stat[HEALTH];
    if (c->kind == C_WEAPON || c->kind == C_EVOLVE) {
        struct Weapon *w = weapon(c->id);
        if (!w) {
            w = &W->weapons[W->nweapons++];
            w->id = c->id, w->level = 0, w->evolved = 0, w->angle = 0;
        }
        const u32 slot = (u32)(w - W->weapons);
        if (c->kind == C_EVOLVE) {
            w->evolved = 1;
            for (u32 i = 0; i < SHOTS; i++) if (W->shots[i].weapon == w->id && W->shots[i].kind != HOSTILE && W->shots[i].kind != SHOW) W->shots[i].kind = NONE;
        } else w->level = (u8)(w->level + c->gain > MAX_LEVEL ? MAX_LEVEL : w->level + c->gain);
        w->wait = 1;
        if (c->kind == C_EVOLVE || w->level == c->gain) load_look(w->id, w->evolved, T_WEAPONS + slot * WEAPON_TILES, P_WEAPONS + slot);
    } else if (c->kind == C_PASSIVE) {
        struct Held *p = passive(c->id);
        if (!p) p = &W->passives[W->npassives++], p->id = c->id, p->level = 0;
        p->level = (u8)(p->level + c->gain > PASSIVE_MAX ? PASSIVE_MAX : p->level + c->gain);
    } else if (c->kind == C_STAT) W->extra[c->id] = (s16)(W->extra[c->id] + STAT_STEP[c->id] * c->gain);
    else if (c->kind == C_COINS) W->coins += 25u * c->gain;
    else W->hp += W->stat[HEALTH] / 2;
    work_out();
    if (W->stat[HEALTH] > health) W->hp += W->stat[HEALTH] - health;
    if (W->hp > W->stat[HEALTH]) W->hp = W->stat[HEALTH];
    W->hero_drawn = 0;
}
static u32 roll_rarity(void) {
    const u32 roll = chance(1000) * 100 / (u32)W->stat[LUCK];
    return roll < 8 ? 3 : roll < 40 ? 2 : roll < 170 ? 1 : 0;
}
/* Up to `n` different cards of what can still grow; `held`: only of what the hero has. */
static u32 deal(struct Card *to, u32 n, u32 held) {
    struct { u8 kind, id, room, weight; } all[WEAPONS + PASSIVES];
    u32 count = 0, total = 0, dealt = 0;
    for (u32 i = 0; i < WEAPONS + PASSIVES; i++) {
        const u32 is_weapon = i < WEAPONS, id = is_weapon ? i : i - WEAPONS;
        const struct Weapon *w = is_weapon ? weapon(id) : 0;
        const struct Held *p = is_weapon ? 0 : passive(id);
        const u32 level = w ? w->level : p ? p->level : 0, most = is_weapon ? MAX_LEVEL : PASSIVE_MAX;
        if (level >= most) continue;
        if (!level && (held || (is_weapon ? W->nweapons : W->npassives) >= HELD)) continue;
        u32 weight = level ? 5 : is_weapon && W->nweapons < 2 ? 9 : 3;       /* a second weapon soon */
        if (!is_weapon && !level && id < WEAPONS && weapon(id)) weight = 6;     /* what its weapon needs to evolve */
        all[count].kind = is_weapon ? C_WEAPON : C_PASSIVE, all[count].id = (u8)id;
        all[count].room = (u8)(most - level), all[count].weight = (u8)weight;
        total += weight, count++;
    }
    while (dealt < n && total) {
        u32 roll = chance(total), i = 0;
        while (roll >= all[i].weight) roll -= all[i++].weight;
        const u32 rarity = roll_rarity();
        to[dealt].kind = all[i].kind, to[dealt].id = all[i].id, to[dealt].rarity = (u8)rarity;
        to[dealt].gain = (u8)(rarity + 1 > all[i].room ? all[i].room : rarity + 1);
        dealt++;
        total -= all[i].weight, all[i].weight = 0;
    }
    return dealt;
}

static const char *card_name(const struct Card *c) {
    switch (c->kind) {
    case C_WEAPON: return WEAPON[c->id].name;
    case C_EVOLVE: return WEAPON[c->id].evolved;
    case C_PASSIVE: return PASSIVE[c->id].name;
    case C_STAT: return STAT_NAMES[c->id];
    case C_COINS: return "COINS";
    }
    return "SITRUS BERRY";
}
static u32 card_icon(const struct Card *c) {
    static const u8 stats[STATS] = {215, 183, 209, 208, 204, 200, 66, 198, 197, 189, 63, 187};
    switch (c->kind) {
    case C_WEAPON: return WEAPON_ICON | c->id * 2u;
    case C_EVOLVE: return WEAPON_ICON | (c->id * 2u + 1);
    case C_PASSIVE: return PASSIVE[c->id].item;
    case C_STAT: return stats[c->id];
    case C_COINS: return 189;
    }
    return 142;
}
static char *add_stat(char *to, u32 stat, u32 n) {
    to = add_number(add(to, "+"), n, 1);
    if (stat != ARMOR && stat != HEALTH && stat != REGEN) to = add(to, "%");
    return add(add(to, " "), STAT_NAMES[stat]);
}
static void write_card(const struct Card *c, u32 y) {
    char *at = W->line;
    put(6, y + 1, card_name(c), RARITY_COLOR[c->rarity]);
    if (c->kind == C_WEAPON) {
        const struct Weapon *w = weapon(c->id);
        if (!w) {
            put(6, y + 2, WEAPON[c->id].what, GRAY);
            put_right(28, y + 1, c->gain > 1 ? add_number(add(at, "NEW! LV "), c->gain, 1), at : "NEW!", GREEN);
            return;
        }
        const u32 now = w->level, then = now + c->gain, n = weapon_shots(c->id, now, 0), m = weapon_shots(c->id, then, 0);
        at = add_number(add(add_number(add(at, "LV "), now, 1), ">"), then, 1), put_right(28, y + 1, W->line, WHITE);
        at = add_number(add(W->line, "POWER "), weapon_power(c->id, now, 0), 1);
        at = add_number(add(at, ">"), weapon_power(c->id, then, 0), 1);
        if (m > n) add_number(add(add_number(add(at, " HITS "), n, 1), ">"), m, 1);
        else if (then == MAX_LEVEL && !passive(WEAPON[c->id].passive)) add(at, " MAX LEVEL");
        put(6, y + 2, W->line, GRAY);
        return;
    }
    if (c->kind == C_PASSIVE) {
        const struct Held *p = passive(c->id);
        const struct Passive *k = &PASSIVE[c->id];
        if (p) add_number(add(add_number(add(at, "LV "), p->level, 1), ">"), p->level + c->gain, 1);
        else add(at, "NEW!");
        put_right(28, y + 1, at, p ? WHITE : GREEN);
        const struct Weapon *w = c->id < WEAPONS ? weapon(c->id) : 0;
        if (!p && w && !w->evolved) {
            add(add(at, "EVOLVES "), WEAPON[c->id].name);
            put(6, y + 2, at, GOLD);
            return;
        }
        add_stat(at, k->stat, k->step * c->gain);
        put(6, y + 2, at, GRAY);
        return;
    }
    put_right(28, y + 1, RARITY[c->rarity], RARITY_COLOR[c->rarity]);
    if (c->kind == C_STAT) add_stat(at, c->id, STAT_STEP[c->id] * c->gain);
    else if (c->kind == C_COINS) add_number(add(at, "+"), 25u * c->gain, 1);
    else add(at, "HALF OF YOUR HP");
    put(6, y + 2, at, GRAY);
}

/* A frame of a menu: the field stands still behind it. */
static void menu_frame(void) { draw(); present(); }

static void choose(const char *title, u32 stats) {
    u32 at = 0, wait = 20;
    open_panels(8);
again:
    clear_text(1, 20);
    fill((void *)BG_MAP(1), 0, 0x800);
    if (stats) {
        u32 seen = 0;
        for (u32 i = 0; i < 3; ) {
            const u32 id = chance(STATS), rarity = roll_rarity();
            if (seen >> id & 1) continue;
            seen |= 1u << id;
            W->cards[i].kind = C_STAT, W->cards[i].id = (u8)id, W->cards[i].rarity = (u8)rarity, W->cards[i++].gain = (u8)(rarity + 1);
        }
        W->ncards = 3;
    } else W->ncards = (u8)deal(W->cards, 3 + (chance(100) < 8 + ((u32)W->stat[LUCK] - 100) / 3), 0);
    if (at >= W->ncards) at = 0;
    put_middle(1, title, GOLD);
    for (u32 i = 0; i < W->ncards; i++) panel(1, 2 + i * 4, 28, 4, i == at), write_card(&W->cards[i], 2 + i * 4);
    if (W->rerolls) add_number(add(W->line, "SELECT: OTHERS ("), W->rerolls, 1), add(W->line + length(W->line), ")"), put_middle(19, W->line, GRAY);
    for (;;) {
        for (u32 i = 0; i < W->ncards; i++) icon_sprite(card_icon(&W->cards[i]), 28, (s32)(2 + i * 4) * 8 + 16, FRONT);
        menu_frame();
        if (wait) { wait--; continue; }                         /* the player was still running about */
        const u32 was = at;
        if (W->pressed & KEY_UP) at = at ? at - 1 : W->ncards - 1u;
        if (W->pressed & KEY_DOWN) at = at + 1 < W->ncards ? at + 1 : 0;
        if (at != was) {
            panel(1, 2 + was * 4, 28, 4, 0), panel(1, 2 + at * 4, 28, 4, 1);
            game->sound(SOUND_SELECT);
        }
        if (W->pressed & KEY_SELECT && W->rerolls) { W->rerolls--; game->sound(85); goto again; }
        if (W->pressed & KEY_A) break;
    }
    apply(&W->cards[at]);
    game->sound(25);
    close_panels();
    if (W->safe < 30) W->safe = 30;
}
static void choose_stat(void) { game->sound(25); choose("THE SHRINE GIVES YOU...", 1); }

static void open_ball(u32 tier) {
    struct Card got[5];
    u32 n = 0;
    for (u32 i = 0; i < W->nweapons; i++) {                     /* a weapon that is ready evolves first */
        const struct Weapon *w = &W->weapons[i];
        if (w->level < MAX_LEVEL || w->evolved || !passive(WEAPON[w->id].passive) || n) continue;
        got[n++] = (struct Card){C_EVOLVE, w->id, 1, 3};
    }
    const u32 roll = chance(100) * 100 / (u32)W->stat[LUCK];
    const u32 many = tier == 2 ? (roll < 25 ? 5 : 3) : tier == 1 ? (roll < 3 ? 5 : roll < 20 ? 3 : 1) : roll < 2 ? 5 : roll < 12 ? 3 : 1;
    const u32 evolves = n;
    open_panels(10);
    clear_text(3, 20);
    static const u8 tier_item[3] = {4, 3, 2};
    panel(9, 6, 12, 7, many > 1 || evolves);
    for (u32 t = 0; t < 90; t++) {                              /* the reel */
        const u32 spin = (t < 50 ? t / 4 : t < 74 ? 12 + (t - 50) / 8 : 15) % PASSIVES;
        if (t < 24) icon_sprite(tier_item[tier], 120 + (t & 4 ? 2 : -2), 76, FRONT);
        else {
            icon_sprite(PASSIVE[spin].item, 120, 76, FRONT);
            if (many > 1) icon_sprite(PASSIVE[(spin + 3) % PASSIVES].item, 92, 76, FRONT), icon_sprite(PASSIVE[(spin + 6) % PASSIVES].item, 148, 76, FRONT);
        }
        if (t == 24) game->sound(15);
        if (t > 24 && !(t & 7)) game->sound(85);
        menu_frame();
        if (t > 24 && W->pressed & (KEY_A | KEY_B)) break;
    }
    for (u32 i = 0; i < n; i++) apply(&got[i]);
    while (n < many && deal(&got[n], 1, 1)) got[n].gain = 1, got[n].rarity = 0, apply(&got[n]), n++;
    if (n < many) got[n] = (struct Card){C_COINS, 0, 1, 0}, apply(&got[n]), n++;
    fill((void *)BG_MAP(1), 0, 0x800);
    const u32 high = n * 2 + 5, y = (20 - high) / 2;
    panel(3, y, 24, high, 1);
    put_middle(y + 1, evolves ? "YOUR MOVE EVOLVED!" : n == 5 ? "JACKPOT!" : n > 1 ? "LUCKY!" : "YOU FOUND", GOLD);
    game->sound(evolves ? 259 : n > 1 ? 268 : 258);
    for (u32 i = 0; i < n; i++) {
        const struct Card *c = &got[i];
        put(5, y + 3 + i * 2, card_name(c), c->kind == C_EVOLVE ? ORANGE : RARITY_COLOR[c->rarity]);
        if (c->kind == C_EVOLVE) add(W->line, "NEW!");
        else if (c->kind == C_COINS) add_number(add(W->line, "+"), 25u * c->gain, 1);
        else add_number(add(W->line, "LV "), c->kind == C_WEAPON ? weapon(c->id)->level : passive(c->id)->level, 1);
        put_right(25, y + 3 + i * 2, W->line, WHITE);
        for (u32 t = 0; t < 14; t++) menu_frame();
    }
    for (u32 t = 0; t < 600 && !(W->pressed & (KEY_A | KEY_B)); t++) menu_frame();
    close_panels();
    if (W->safe < 30) W->safe = 30;
}

/* START: the build so far. -> 1 to give up */
static u32 pause(void) {
    u32 at = 0;
    game->sound(6);
    open_panels(10);
    clear_text(3, 20);
    panel(1, 2, 28, 15, 0);
    for (u32 i = 0; i < W->nweapons; i++) {
        const struct Weapon *w = &W->weapons[i];
        const struct WeaponInfo *k = &WEAPON[w->id];
        put(3, 3 + i, w->evolved ? k->evolved : k->name, w->evolved ? ORANGE : WHITE);
        if (w->evolved) continue;
        add_number(add(W->line, "LV "), w->level, 1), put(16, 3 + i, W->line, w->level == MAX_LEVEL ? GOLD : GRAY);
        if (passive(k->passive)) put(22, 3 + i, w->level == MAX_LEVEL ? "READY" : "", GREEN);
    }
    for (u32 i = 0; i < W->npassives; i++) {
        const struct Held *p = &W->passives[i];
        put(3, 8 + i, PASSIVE[p->id].name, BLUE);
        add_number(add(W->line, "LV "), p->level, 1), put(16, 8 + i, W->line, p->level == PASSIVE_MAX ? GOLD : GRAY);
    }
    add_number(add(W->line, "HP "), (u32)W->hp, 1), add_number(add(W->line + length(W->line), "/"), (u32)W->stat[HEALTH], 1), put(3, 13, W->line, GREEN);
    add_number(add(W->line, "POWER "), (u32)W->stat[POWER], 1), put(15, 13, W->line, WHITE);
    add_number(add(W->line, "ARMOR "), (u32)W->stat[ARMOR], 1), put(3, 14, W->line, WHITE);
    add_number(add(W->line, "CRIT "), (u32)W->stat[CRIT], 1), put(15, 14, W->line, WHITE);
    add_number(add(W->line, "LUCK "), (u32)W->stat[LUCK], 1), put(3, 15, W->line, WHITE);
    add_number(add(W->line, "SPEED "), (u32)W->stat[SPEED] * 100 / 300, 1), put(15, 15, W->line, WHITE);
    for (;;) {
        put(4, 18, at ? "  GO ON" : "> GO ON", at ? GRAY : GOLD);
        put(16, 18, at ? "> GIVE UP" : "  GIVE UP", at ? GOLD : GRAY);
        menu_frame();
        if (W->pressed & (KEY_LEFT | KEY_RIGHT)) at ^= 1, game->sound(SOUND_SELECT);
        if (W->pressed & (KEY_START | KEY_B)) { at = 0; break; }
        if (W->pressed & KEY_A) break;
    }
    game->sound(SOUND_SELECT);
    close_panels();
    return at;
}

/* A run -------------------------------------------------------------------------------------------------------------- */

static void move_hero(void) {
    const u32 held = W->held;
    s32 x = (held & KEY_RIGHT ? 1 : 0) - (held & KEY_LEFT ? 1 : 0), y = (held & KEY_DOWN ? 1 : 0) - (held & KEY_UP ? 1 : 0);
    W->walking = x || y;
    if (W->walking && !W->dash) {
        const s32 k = x && y ? 181 : 256;
        W->face_x = (s16)(x * k), W->face_y = (s16)(y * k);
        if (x) W->mirrored = x > 0;
    }
    if (W->dash_wait) W->dash_wait--;
    if (W->pressed & (KEY_A | KEY_B) && !W->dash_wait) {
        W->dash = 10, W->dash_wait = 75;
        if (W->safe < 16) W->safe = 16;
        game->sound(17);
    }
    if (W->safe) W->safe--;
    if (W->shake) W->shake--;
    if (W->quiet) W->quiet--;
    s32 speed = W->walking ? W->stat[SPEED] : 0;
    if (W->dash) W->dash--, speed = W->stat[SPEED] * 4;
    const s32 nx = W->x + W->face_x * speed / 256, ny = W->y + W->face_y * speed / 256;
    u32 now, solid;
    ground_at(W->x >> 12, (W->y + 2048) >> 12, &now);
    ground_at(nx >> 12, (W->y + 2048) >> 12, &solid);
    if (!solid || now || W->dash) W->x = nx;
    ground_at(W->x >> 12, (ny + 2048) >> 12, &solid);
    if (!solid || now || W->dash) W->y = ny;
}
static void next_need(void) { W->need = 3 + W->level * 4u + (u32)W->level * W->level / 2u; }

static void begin(void) {
    const u8 *up = record()->up;
    const u8 stage = W->stage_id, place = W->hero_place;
    word *from = (word *)&W->time;
    while (from < (word *)W->oam) *from++ = 0;
    W->stage_id = stage, W->hero_place = place;
    W->stage = &STAGE[stage];
    W->hero_species = (u16)of_party(W->hero_place, MON_SPECIES);
    if (*game->party_count <= W->hero_place || W->hero_species == 0 || W->hero_species > 411) W->hero_species = 25;
    know_hero(W->hero_species);
    W->run = W->seed = W->seed * 1103515245u + W->ticks + 12345u;
    if (!W->seed) W->seed = 1;
    W->map_x = 0x4000;
    W->face_x = 256;
    W->level = 1;
    W->boss_foe = FOES, W->nearest = FOES;
    W->rerolls = up[UP_REROLL], W->revives = up[UP_REVIVE];
    for (u32 b = 0; b < 20; b++) W->heads[b] = 0xFF;
    for (u32 i = 0; i < STATS; i++) W->extra[i] = 0;
    work_out();
    W->hp = W->stat[HEALTH];
    next_need();
    load_icon(W->hero_species, T_HERO);
    const struct Card first = {C_WEAPON, W->hero_weapon, 1, 0};
    apply(&first);
    drop(BALL, W->x + 110 * 256, W->y + 30 * 256);
}
static void run(void) {
    begin();
    clear_text(0, 20);
    close_panels();
    load_ground();
    game->sound(W->stage->music);
    toast("HOLD OUT FOR 10 MINUTES!", GOLD);
    u32 after = 0;
    while (!W->over) {
        W->frame++;
        move_hero();
        foes();
        arm();
        shots();
        gems();
        things();
        direct();
        if (W->toast_left && !--W->toast_left) clear_text(4, 5);
        while (W->exp >= W->need && !W->over) {
            W->exp -= W->need;
            W->level++;
            next_need();
            game->sound(257);
            if (deal(W->cards, 1, 0)) choose("LEVEL UP!", 0);
            else {                      /* nothing left to learn */
                W->coins += 5;
                W->hp += W->stat[HEALTH] / 5;
                if (W->hp > W->stat[HEALTH]) W->hp = W->stat[HEALTH];
                W->hero_drawn = 0;
                toast("LEVEL UP! ]5 AND SOME HP", GOLD);
            }
        }
        draw();
        draw_status();
        if (W->pressed & KEY_START && !W->over) { if (pause()) W->over = 2; }
        present();
        if (W->cleared == 1 && ++after > 200) {                 /* time to take what the boss left */
            W->cleared = 2;
            open_panels(10);
            clear_text(3, 20);
            panel(3, 6, 24, 8, 1);
            put_middle(7, "PLACE CLEARED!", GOLD);
            put_middle(9, "A: GO ON, FOES GET", WHITE), put_middle(10, "TOUGHER AND TOUGHER", WHITE);
            put_middle(12, "B: GO BACK A WINNER", WHITE);
            game->sound(312);
            for (u32 t = 0; t < 40 || !(W->pressed & (KEY_A | KEY_B)); t++) menu_frame();
            if (W->pressed & KEY_B) W->over = 3;
            else game->sound(W->stage->music);
            close_panels();
        }
    }
    if (W->over == 1) {                 /* the hero falls */
        game->sound(171);
        for (u32 i = 0; i < 5; i++) show(W->x + ((s32)chance(30) - 15) * 256, W->y + ((s32)chance(30) - 15) * 256, 1);
        for (u32 i = 0; i < 70; i++) {
            W->frame++, W->dim = (u8)(i / 6), W->safe = 4;
            for (u32 n = 0; n < SHOTS; n++) if (W->shots[n].kind == SHOW) { W->shots[n].age++; if (--W->shots[n].life <= 0) W->shots[n].kind = NONE; }
            draw();
            present();
        }
    }
}

static void results(void) {
    struct Record *r = record();
    const u32 seconds = W->time / 60, bit = 1u << W->stage_id;
    const u32 best = seconds > r->best[W->stage_id];
    if (best) r->best[W->stage_id] = (u16)(seconds > 59999 ? 59999 : seconds);
    r->coins += W->coins, r->kills += W->kills;
    if (r->coins > 999999) r->coins = 999999;
    const u32 first = W->cleared && !(r->cleared & bit);
    if (W->cleared) r->cleared = (u8)(r->cleared | bit);
    u32 money_won = 0, item = 0, full = 0;
    if (option(rewards)) {
        money_won = W->kills * 2 + W->coins * 3;
        if (money_won > 5000) money_won = 5000;
        game->add_money(money(), money_won);
        if (r->cleared & bit && !(r->rewarded & bit) && W->cleared) {
            if (game->has_space(W->stage->reward, 1) && game->add_item(W->stage->reward, 1)) item = 1, r->rewarded = (u8)(r->rewarded | bit);
            else full = 1;
        }
    }
    clear_room();
    for (u32 i = 0; i < FOES; i++) W->foes[i].live = 0;
    for (u32 i = 0; i < SHOTS; i++) W->shots[i].kind = NONE;
    for (u32 i = 0; i < THINGS; i++) W->things[i].kind = 0;
    for (u32 i = 0; i < GEMS; i++) W->gems[i].live = 0;
    clear_text(0, 20);
    open_panels(10);
    panel(3, 1, 24, 18, W->cleared ? 1 : 0);
    put_middle(2, W->cleared ? "YOU SURVIVED!" : W->over == 2 ? "YOU GAVE UP" : "YOU FAINTED", W->cleared ? GOLD : RED);
    put_middle(3, W->stage->name, GRAY);
    game->sound(W->cleared ? 312 : 271);
    put(5, 5, "TIME", WHITE), add_clock(W->line, seconds), put_right(25, 5, W->line, best ? GOLD : WHITE);
    put(5, 7, "LEVEL", WHITE), add_number(W->line, W->level, 1), put_right(25, 7, W->line, WHITE);
    put(5, 9, "FOES BEATEN", WHITE), add_number(W->line, W->kills, 1), put_right(25, 9, W->line, WHITE);
    put(5, 11, "COINS", WHITE), add_number(add(W->line, "+"), W->coins, 1), put_right(25, 11, W->line, GOLD);
    if (option(rewards)) put(5, 13, "MONEY", WHITE), add_number(add(W->line, "+$"), money_won, 1), put_right(25, 13, W->line, GOLD);
    if (item) add(W->line, W->stage->reward_name), put_middle(15, W->line, ORANGE), put_middle(16, "IS NOW IN YOUR BAG", ORANGE);
    else if (full) put_middle(15, "NO ROOM FOR YOUR PRIZE:", ORANGE), put_middle(16, "CLEAR IT ONCE MORE", ORANGE);
    else if (first && W->stage_id + 1 < STAGES) put_middle(15, "A NEW PLACE IS OPEN!", ORANGE);
    else if (best) put_middle(15, "YOUR BEST TIME!", ORANGE);
    for (u32 t = 0; t < 40 || !(W->pressed & (KEY_A | KEY_B | KEY_START)); t++) menu_frame();
}

/* Before and between runs -------------------------------------------------------------------------------------------- */

static void drift(void) {               /* the place goes by behind the menu */
    W->x += 90, W->y += 50, W->frame++;
    W->cam_x = (s16)((W->x >> 8) - HERO_X), W->cam_y = (s16)((W->y >> 8) - HERO_Y);
    scroll();
    W->scroll_x = (u16)W->cam_x, W->scroll_y = (u16)W->cam_y;
    present();
}
static u32 upgrade_cost(u32 i, u32 level) { return UPGRADE[i].cost * (level + 1u) * (level + 2u) / 2; }

static void upgrades(void) {
    u32 at = 0, changed = 1;
    fill((void *)BG_MAP(1), 0, 0x800);
    panel(1, 1, 28, 17, 0);
    for (;;) {
        struct Record *r = record();
        if (changed) {
            changed = 0;
            clear_text(0, 20);
            put(1, 0, "UPGRADES", GOLD);
            add_number(add(W->line, "]"), r->coins, 1), put_right(29, 0, W->line, GOLD);
            for (u32 i = 0; i < UPGRADES; i++) {
                const u32 y = 2 + i * 2;
                if (i == at) put(2, y, ">", GOLD);
                put(4, y, UPGRADE[i].name, i == at ? GOLD : WHITE);
                for (u32 n = 0; n < UPGRADE[i].max; n++) put(18 + n, y, n < r->up[i] ? "[" : "@", n < r->up[i] ? GOLD : GRAY);
                if (r->up[i] < UPGRADE[i].max) {
                    const u32 cost = upgrade_cost(i, r->up[i]);
                    add_number(W->line, cost, 1), put_right(28, y, W->line, cost <= r->coins ? GREEN : GRAY);
                }
            }
            put_middle(18, "A: BUY    B: BACK", GRAY), put_middle(19, "SELECT: TAKE ALL COINS BACK", GRAY);
        }
        drift();
        const u32 was = at;
        if (W->pressed & KEY_UP) at = at ? at - 1 : UPGRADES - 1;
        if (W->pressed & KEY_DOWN) at = at + 1 < UPGRADES ? at + 1 : 0;
        if (was != at) changed = 1, game->sound(SOUND_SELECT);
        if (W->pressed & KEY_A) {
            const u32 cost = upgrade_cost(at, r->up[at]);
            if (r->up[at] < UPGRADE[at].max && r->coins >= cost) r->coins -= cost, r->up[at]++, changed = 1, game->sound(25);
            else game->sound(SOUND_FAILURE);
        }
        if (W->pressed & KEY_SELECT) {
            for (u32 i = 0; i < UPGRADES; i++) while (r->up[i]) r->coins += upgrade_cost(i, --r->up[i]);
            changed = 1, game->sound(25);
        }
        if (W->pressed & (KEY_B | KEY_START)) break;
    }
    game->sound(SOUND_SELECT);
}

static u32 can_fight(u32 place) {
    return place < *game->party_count && place < PARTY && !of_party(place, MON_EGG) && of_party(place, MON_SPECIES) - 1u < 411;
}
/* -> 0 to go back to the map */
static u32 menu(void) {
    u32 line = 3, changed = 2;
    if (!can_fight(W->hero_place)) for (u32 i = 0; i < PARTY; i++) if (can_fight(i)) { W->hero_place = (u8)i; break; }
    fill((void *)BG_MAP(1), 0, 0x800);
    clear_text(0, 20);
    W->panels = 1, W->dim = 6;
    game->sound(273);
    for (;;) {
        const struct Record *r = record();
        const u32 open = !W->stage_id || r->cleared >> (W->stage_id - 1) & 1;
        if (changed) {
            if (changed == 2) {
                W->stage = &STAGE[W->stage_id];
                load_ground();
                W->map_x = 0x4000;
            }
            changed = 0;
            const u32 species = can_fight(W->hero_place) ? of_party(W->hero_place, MON_SPECIES) : 25;
            W->hero_species = (u16)species;
            know_hero(species);
            for (u32 i = 0; i < STATS; i++) W->extra[i] = 0;
            W->npassives = 0;
            work_out();
            load_icon(species, T_HERO);
            clear_text(0, 20);
            put(1, 1, "SURVIVORS", GOLD);
            add_number(add(W->line, "]"), r->coins, 1), put_right(29, 1, W->line, GOLD);
            panel(1, 3, 28, 6, line == 0), panel(1, 9, 28, 4, line == 1), panel(1, 13, 28, 3, line == 2), panel(1, 16, 28, 3, line == 3);
            put(7, 4, "YOUR POKEMON", line ? GRAY : GOLD);
            add_number(add(W->line, "HP "), (u32)W->stat[HEALTH], 1), put(7, 5, W->line, WHITE);
            add_number(add(W->line, "POWER "), (u32)W->stat[POWER], 1), put(15, 5, W->line, WHITE);
            add_number(add(W->line, "ARMOR "), (u32)W->stat[ARMOR], 1), put(7, 6, W->line, WHITE);
            add_number(add(W->line, "SPEED "), (u32)W->stat[SPEED] * 100 / 300, 1), put(17, 6, W->line, WHITE);
            put(7, 7, WEAPON[W->hero_weapon].name, ORANGE);
            add(add(add_number(W->line, W->stage_id + 1u, 1), " "), W->stage->name), put(4, 10, W->line, open ? WHITE : GRAY);
            if (!open) put(4, 11, "CLEAR THE PLACE BEFORE IT", RED);
            else {
                add_clock(add(W->line, "BEST "), r->best[W->stage_id]), put(4, 11, W->line, GRAY);
                if (r->cleared >> W->stage_id & 1) put(16, 11, "CLEARED", GREEN);
            }
            if (line == 0) put(2, 5, "<", GOLD), put(27, 5, ">", GOLD);
            if (line == 1) put(2, 10, "<", GOLD), put(27, 10, ">", GOLD);
            put_middle(14, "UPGRADES", line == 2 ? GOLD : WHITE), put_middle(17, "START!", line == 3 ? GOLD : WHITE);
            put_middle(19, "B: BACK TO THE MAP", GRAY);
        }
        sprite(24, 32, 0, 0x8000, (T_HERO + (W->frame >> 4 & 1) * 16) | FRONT | (u32)game->icon_palette_of[W->hero_species] << 12);
        drift();
        const u32 keys = W->pressed;
        if (keys & (KEY_UP | KEY_DOWN)) line = (line + (keys & KEY_UP ? 3 : 1)) & 3, changed = 1, game->sound(SOUND_SELECT);
        if (keys & (KEY_LEFT | KEY_RIGHT) && line < 2) {
            const u32 way = keys & KEY_RIGHT ? 1 : 0;
            if (line == 0) {
                for (u32 i = 0; i < PARTY; i++) {
                    W->hero_place = (u8)((W->hero_place + (way ? 1 : PARTY - 1)) % PARTY);
                    if (can_fight(W->hero_place)) break;
                }
                changed = 1;
            } else W->stage_id = (u8)((W->stage_id + (way ? 1 : STAGES - 1)) % STAGES), changed = 2;
            game->sound(SOUND_SELECT);
        }
        if (keys & KEY_B) return 0;
        if (keys & (KEY_A | KEY_START)) {
            if (line == 2 && keys & KEY_A) { game->sound(SOUND_SELECT); upgrades(); fill((void *)BG_MAP(1), 0, 0x800); changed = 1; }
            else if (line == 3 || keys & KEY_START) {
                if (open) { game->sound(25); return 1; }
                game->sound(SOUND_FAILURE);
            } else line = 3, changed = 1, game->sound(SOUND_SELECT);
        }
    }
}

static void wait_ticks(u32 n) { const u32 t = W->ticks; while (W->ticks - t < n) {} }

static void play(void) {
    volatile u32 *const gmain = (volatile u32 *)game->main;
    for (u32 i = 1; i < 17; i++) {      /* to black, while the map is still there */
        while (REG16(0x06) >= 160) {}
        while (REG16(0x06) < 160) {}
        REG16(0x50) = 0x00FF, REG16(0x54) = (u16)i;
    }
    for (u32 i = 0; i < sizeof(struct World) / 4; i++) ((volatile word *)W)[i] = 0;
    W->seed = *game->rng ^ gmain[8] ^ REG16(0x100) | 1;
    W->held = 0x3FF;
    const u32 vblank = gmain[3];
    gmain[3] = (u32)on_vblank | 1;
    wait_ticks(2);                      /* what the game still had to write is written */
    REG16(0xBA) = 0;                    /* the field's effects line by line */
    REG16(0x00) = 0x0080;
    fill((void *)0x06000000, 0, 0x18000);
    fill((void *)0x07000000, 0x200, 0x400);
    fill((void *)0x05000000, 0, 0x400);
    REG16(0x08) = 0x1C08, REG16(0x0A) = 0x1D0A, REG16(0x0C) = 0x1E03, REG16(0x0E) = 0x1F03;
    REG32(0x10) = 0;
    REG16(0x4C) = 0, REG16(0x52) = 0x060B, REG16(0x54) = 0, REG16(0x50) = 0x2E00;
    make_letters();
    for (u32 i = 0; i < 48; i++) OBJ_PAL[i] = game->icon_palettes[i];
    load_effect(105, 16, 64, T_BLAST, P_BLAST);
    for (u32 i = 0; i < STATS; i++) W->stat[i] = 100;
    const struct Record *r = record();
    while (W->stage_id + 1 < STAGES && r->cleared >> W->stage_id & 1) W->stage_id++;
    u32 shown = 0;
    while (1) {
        if (!shown) W->stage = &STAGE[W->stage_id], load_ground(), W->map_x = 0x4000, drift(), REG16(0x00) = 0x1F40, shown = 1;
        if (!menu()) break;
        run();
        results();
    }
    wait_ticks(1);
    REG16(0x00) = 0, REG16(0x50) = 0;
    BG_PAL[0] = 0;
    fill((void *)0x07000000, 0x200, 0x400);
    const u32 flags = game->avatar->flags;
    game->sound(flags & 6 ? 282 : flags & 8 ? 305 : game->map->music);
    gmain[3] = vblank;
    ((volatile u16 *)gmain)[0x28 / 2] = ((volatile u16 *)gmain)[0x2C / 2] = (u16)keys_held();       /* not news to the field */
    ((void (*)(void))(game->cb2_overworld + RETURN_TO_FIELD))();
}

/* From the map ------------------------------------------------------------------------------------------------------- */

struct Memory { u8 start, held; };

static void instead_of_callback1(void) {
    *(volatile u32 *)game->main = game->cb1_overworld;
    if (is_free()) play();
}
void mod_frame(void) {
    struct Memory *memory = STATE(struct Memory);
    if (!is_free() || *(volatile u32 *)game->main != game->cb1_overworld) return;
    if (option(button) < 2) {
        static const u16 chord[2] = {KEY_L | KEY_R, KEY_L | KEY_SELECT};
        const u32 held = keys_held();
        take_keys(held & KEY_L ? KEY_L | KEY_R | KEY_SELECT : KEY_L | KEY_R);
        const u32 now = (held & chord[option(button)]) == chord[option(button)];
        if (now && !memory->held) memory->start = 1;
        memory->held = (u8)now;
    }
    if (!memory->start || game->avatar->tile_transition == 1) return;           /* 1: between two tiles */
    memory->start = 0;
    *(volatile u32 *)game->main = (u32)instead_of_callback1 | 1;
}
void mod_talk(u32 yes) { STATE(struct Memory)->start = (u8)yes; }
