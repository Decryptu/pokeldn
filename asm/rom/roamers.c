/* Roaming Pokemon: the wild Pokemon of the map walk about in its grass, caves and water, and touching one
 * is the encounter. Written to 0x08F80000 by pokeldn/frlg/gift/roamers_transfer.py, which fills in struct
 * Header for the cartridge; asm/resident/roamers-hook.s calls roamers_vblank() after the game's own V-blank
 * handler. docs/frlg_gift.md, Roaming Pokemon.
 *
 * Each one is an object event of the game's (local id LOCAL_ID + its slot) that wears Snorlax's 32x32 frame
 * with its images, animations and palette changed to the species' party icon, and is moved by the game's
 * movement actions. Its elevation is NO_ELEVATION, which no tile has: nothing collides with it or talks to
 * it (the game looks up the template of what A is pressed on, and there is none). What it is, its level and
 * its personality come from the game's own routines when it appears, and the battle is the game's own. */

typedef unsigned char u8;
typedef signed char s8;
typedef unsigned short u16;
typedef signed short s16;
typedef unsigned int u32;
typedef signed int s32;

#define SLOTS           6
#define LOCAL_ID        0xE0            /* to 0xE5: no map uses them */
#define NO_ELEVATION    14
#define GFX_SNORLAX     109             /* OBJ_EVENT_GFX_SNORLAX: 32x32, on an NPC palette every map has loaded */
#define OBJECTS         16
#define SPARE_OBJECTS   3               /* object events left to the game */
#define VIEW_X          8
#define VIEW_Y          6
#define SPECIES_UNOWN   201
#define ICON_BYTES      0x200
#define SHINY_COLOURS   3               /* a Mon's palette past the game's three: State.shiny_colours */
#define STAY            1800            /* it leaves after 30 to 60 seconds, a shiny one never */
#define SHINE           600             /* a shiny one sparkles and chimes when it comes and every 10 seconds */
#define UNDER           24              /* pixels from hidden to standing */
#define FEET            29              /* the row of the sprite its lowest pixel is put on */
#define MB_TALL_GRASS   0x02
#define MB_ROAD_GRASS   0xD1            /* the Cycling Road's */
#define VRAM_SPRITES    ((volatile u32 *)0x06010000)
#define OAM             ((volatile u16 *)0x07000000)
#define NONE            0xFF

enum { LAND = 1, WATER = 2 };           /* TILE_ENCOUNTER_* [include/global.fieldmap.h] */
enum { DOWN, UP, LEFT, RIGHT };         /* the order of every family of movement actions */

/* include/constants/event_object_movement.h */
#define ACT_FACE            0x00
#define ACT_WALK_SLOW       0x0C
#define ACT_WALK            0x10
#define ACT_WALK_FAST       0x1D
#define ACT_EXCLAMATION     0x62

struct Coords { s16 x, y; };

struct ObjectEvent {                    /* include/global.fieldmap.h */
    u8 flags[4];
    u8 sprite, graphics, movement_type, trainer_type;
    u8 local_id, map_num, map_group, elevation;
    struct Coords initial, current, previous;
    u8 direction, range;
    u8 effect_sprite, warp_arrow, action, trainer_range;
    u8 behaviour, previous_behaviour, previous_direction, sequence, copyable, pad;
};
#define OBJ_ACTIVE          0x01        /* flags[0] */
#define OBJ_HELD            0x40
#define OBJ_FINISHED        0x80

struct FrameImage { const u8 *data; u16 size, pad; };

struct Sprite {                         /* include/sprite.h */
    u16 attr0, attr1, attr2, affine;
    const u32 *const *anims;
    const struct FrameImage *images;
    u32 more[5];
    s16 x2, y2;
    s8 corner_x, corner_y;
    u8 anim_num, anim_cmd, anim_delay, anim_loops;
    s16 data[8];
    u16 flags;
    u16 sheet;
    u8 subsprites, subpriority;
};
_Static_assert(sizeof(struct ObjectEvent) == 0x24 && sizeof(struct Sprite) == 0x44, "the game's sizes");
#define SPRITE_ANIM_PAUSED      0x40    /* anim_delay */
#define SPRITE_ANIM_BEGINNING   0x0400  /* flags */

struct Tileset { u8 compressed, secondary; const void *tiles, *palettes, *metatiles, *callback; const u32 *attributes; };
struct Layout { s32 width, height; const u16 *border, *map; const struct Tileset *primary, *secondary; };
struct WarpEvent { s16 x, y; u8 elevation, id, num, group; };
struct CoordEvent { u16 x, y; u8 elevation; u16 trigger, index; const u8 *script; };
struct Events { u8 objects, warps, coords, signs; const void *object; const struct WarpEvent *warp; const struct CoordEvent *coord; };
struct MapHeader { const struct Layout *layout; const struct Events *events; };
struct VMap { s32 width, height; const u16 *map; };
struct WildMon { u8 low, high; u16 species; };
struct WildInfo { u8 rate; const struct WildMon *mons; };
struct WildHeader { u8 group, num; const struct WildInfo *land, *water, *rocks, *fishing; };

struct Mon {
    u8 kind;                            /* LAND, WATER, 0 for a free slot */
    u8 object;                          /* its object event, NONE while the start menu is open */
    u8 level;
    u8 beast;                           /* the one the game itself has roaming Kanto */
    u16 species;
    u8 palette;                         /* gMonIconPaletteIndices */
    u8 timer;                           /* frames until it does something */
    u32 personality;
    struct Coords at;                   /* where to put it back */
    u8 seen;                            /* it has seen the player */
    u8 leaving;                         /* it goes back where it came from */
    u8 shiny;
    u8 top, bottom;                     /* the icon's rows with anything in them, of its 32 */
    u8 under;                           /* how many more pixels of it are hidden while it comes up or goes down */
    u16 life;                           /* frames it has been about, menus and battles not counted */
    struct FrameImage frames[2];
};

struct State {                          /* 0x0203FD00; the tests read it */
    u32 magic;
    u16 map;
    u8 hosting;                         /* this map's encounters are ours */
    u8 paused;                          /* Mom turned it off */
    u8 wait;                            /* frames until another may appear */
    u8 grace;                           /* frames after a battle in which none starts another */
    u8 fighting;                        /* the slot whose battle is on, or NONE */
    u8 away;                            /* the overworld was left since */
    u8 palettes[2];                     /* what PALETTE_SLOTS hold, or NONE */
    u16 header;                         /* gWildMonHeaders index */
    u32 clock;
    struct Mon mon[SLOTS];
    u16 shiny_colours[16];
    u16 chain, chain_species;           /* the Shiny chain option: how many of one species in a row */
    u16 held;                           /* the keys of the last frame */
};
_Static_assert(sizeof(struct State) <= 0x180, "past what is free there");
#define STATE_MAGIC     0x4D524B50      /* "PKRM" */
#define S               ((struct State *)0x0203FD00)

struct Header {
    u32 magic;
    void *vblank_entry;                 /* put there by the build; roamers_mom is at 0x08F80200 */
    u16 (*var_get)(u16 var);
    /* RAM */
    u8 *gmain;
    const struct VMap *vmap;
    const struct MapHeader *map;
    struct ObjectEvent *objects;
    const u8 *avatar;
    struct Sprite *sprites;
    u8 *const *sb1, *const *sb2;
    const u8 *controls_locked, *script_status;
    u8 *encounters_disabled;
    u16 *pal_unfaded, *pal_faded;       /* OBJ palette 0 */
    const u8 *palette_fade;
    const u8 *party;
    u8 *enemy_party;
    u32 *effect_arguments;
    u32 *vblank_vector;
    /* ROM */
    u32 cb2_overworld;
    const struct WildHeader *wild_headers;
    const u8 *icon_palette_of;
    const u16 *icon_palettes;
    u32 start_menu_task;
    u16 (*random)(void);
    u16 (*header_id)(void);
    u8 (*choose_land)(void);
    u8 (*choose_water)(void);
    u8 (*choose_level)(const struct WildMon *);
    u8 (*repel_allows)(u8 level);
    void (*generate)(u16 species, u8 level, u8 slot);
    void (*zero_enemies)(void);
    void (*create_mon)(void *mon, u16 species, u8 level, u8 ivs, u8 fixed, u32 personality, u8 ot_type, u32 ot);
    u32 (*get_mon_data)(const void *mon, s32 field, void *to);
    void (*start_wild)(void);
    void (*start_beast)(void);
    u8 (*beast_at)(u8 group, u8 num);
    void (*create_beast)(void);
    u8 (*is_ghost)(u16 group, u16 num);
    const u8 *(*icon)(u16 species, u32 personality, u32 deoxys);
    s32 (*spawn)(u8 graphics, u8 movement, u8 local_id, s16 x, s16 y, u8 elevation);
    void (*remove)(struct ObjectEvent *);
    u8 (*move)(struct ObjectEvent *, u8 action);
    void (*stop_moving)(struct ObjectEvent *);
    u8 (*task_active)(u32 function);
    void (*cry)(u16 species, s8 pan);
    void (*sound)(u16 song);
    u32 (*effect)(u8 id);
    const u32 *(*mon_palette)(u16 species, u32 ot, u32 personality);        /* LZ77 */
    void (*run_script)(const u8 *script);
    u32 mods_hook;                      /* the small mods' V-blank hook [asm/field/mod-hook.s] */
    u32 *mods_original;                 /* and the handler it calls first: ours, when they came later */
    u32 cb1_overworld;
    u8 *battle_outcome;
    u16 *script_vars;                   /* gSpecialVar_0x8004 and up */
    u32 shiny_chain;                    /* the option */
};
#define H               ((const struct Header *)0x08F80000)
#define HOOK            ((const u32 *)0x08F80100)       /* a copy of asm/resident/roamers-hook.s: size, entry, */
#define RESIDENT        ((u32 *)0x03002B00)             /* where its original is, then the code; to IWRAM */

#define KEY_INPUT           (*(volatile u16 *)0x04000130)
#define KEY_L               0x200
#define WON                 1           /* gBattleOutcome */
#define FLED                6
#define CAUGHT              7
#define LONGEST             30          /* the chain the odds stop improving at: 1 in 64 */

#define SE_SHINY            95
#define FLDEFF_SPARKLE      54
#define MON_DATA_SPECIES    11
#define MON_DATA_LEVEL      56

/* An animation command is frame:16 duration:6 hflip:1; every one here has the four the step code seeks in. */
#define F(n, t)     ((n) | (t) << 16)
#define FX(n, t)    ((n) | (t) << 16 | 1 << 22)
#define AGAIN       0x0000FFFE          /* ANIMCMD_JUMP(0) */
static const u32 idle[] = {F(0, 20), F(1, 20), F(0, 20), F(1, 20), AGAIN};
static const u32 idle_east[] = {FX(0, 20), FX(1, 20), FX(0, 20), FX(1, 20), AGAIN};
static const u32 step[] = {F(1, 8), F(0, 8), F(1, 8), F(0, 8), AGAIN};
static const u32 step_east[] = {FX(1, 8), FX(0, 8), FX(1, 8), FX(0, 8), AGAIN};
static const u32 run[] = {F(1, 4), F(0, 4), F(1, 4), F(0, 4), AGAIN};
static const u32 run_east[] = {FX(1, 4), FX(0, 4), FX(1, 4), FX(0, 4), AGAIN};
/* sAnimTable_Standard's order: standing, going, fast, faster, fastest, each south north west east; raising a hand. */
static const u32 *const anims[] = {
    idle, idle, idle, idle_east, step, step, step, step_east, run, run, run, run_east,
    run, run, run, run_east, run, run, run, run_east, idle,
};

/* Special NPCs' palette and its reflection [src/event_object_movement.c]: free where there are none, and the only
 * wild maps are such. The four past them are left to the game's effects, weather and field moves. */
static const u8 PALETTE_SLOTS[2] = {11, 10};

static const s8 DX[4] = {0, 0, -1, 1}, DY[4] = {1, -1, 0, 0};

static inline s32 absolute(s32 v) { return v < 0 ? -v : v; }

static u32 below(u32 n) { return (H->random() * n) >> 16; }

static u16 current_map(void) { return *(const u16 *)(*H->sb1 + 4); }     /* location.mapGroup, mapNum */

static const struct ObjectEvent *player(void) { return &H->objects[H->avatar[5]]; }

static struct ObjectEvent *object_of(u32 slot) {
    struct ObjectEvent *o = H->objects;
    for (u32 i = 0; i < OBJECTS; i++, o++)
        if (o->flags[0] & OBJ_ACTIVE && o->local_id == LOCAL_ID + slot) return o;
    return 0;
}

static u32 cell_at(s32 x, s32 y) {
    const struct VMap *v = H->vmap;
    if (x < 0 || y < 0 || x >= v->width || y >= v->height) return 0x3FF;
    return v->map[x + y * v->width];
}

static u32 attributes_at(s32 x, s32 y) {
    u32 meta = cell_at(x, y) & 0x3FF;
    if (meta == 0x3FF) return 0;
    const struct Layout *l = H->map->layout;
    const struct Tileset *t = meta < 640 ? l->primary : l->secondary;
    return t->attributes[meta < 640 ? meta : meta - 640];
}

/* TILE_ENCOUNTER_* where it can be walked or swum on, or 0. */
static u32 kind_at(s32 x, s32 y) { return cell_at(x, y) & 0xC00 ? 0 : attributes_at(x, y) >> 24 & 7; }

/* Whether one could step between the two tiles: AreElevationsCompatible, and 15 is a bridge. */
static u32 level_with(s32 x, s32 y, s32 x2, s32 y2) {
    u32 a = cell_at(x, y) >> 12, b = cell_at(x2, y2) >> 12;
    return a == b || !a || !b || a == 15 || b == 15;
}

/* A tile where stepping on it runs something: nobody is fought there, so the game's own step code is never cut short. */
static u32 is_trigger(s32 x, s32 y) {
    const struct Events *e = H->map->events;
    x -= 7, y -= 7;
    for (u32 i = 0; i < e->warps; i++) if (e->warp[i].x == x && e->warp[i].y == y) return 1;
    for (u32 i = 0; i < e->coords; i++) if (e->coord[i].x == x && e->coord[i].y == y) return 1;
    return 0;
}

static u32 is_taken(s32 x, s32 y) {
    const struct ObjectEvent *o = H->objects;
    for (u32 i = 0; i < OBJECTS; i++, o++)
        if (o->flags[0] & OBJ_ACTIVE && ((o->current.x == x && o->current.y == y)
                                         || (o->previous.x == x && o->previous.y == y))) return 1;
    return 0;
}

/* A tile one of ours has set off for: the game moves its object event a frame later. Or where a shiny one waits. */
static u32 is_claimed(s32 x, s32 y) {
    for (u32 i = 0; i < SLOTS; i++)
        if (S->mon[i].kind && S->mon[i].at.x == x && S->mon[i].at.y == y) return 1;
    return 0;
}

static u32 can_stand(u32 kind, s32 x, s32 y) {
    return kind_at(x, y) == kind && !is_trigger(x, y) && !is_taken(x, y) && !is_claimed(x, y);
}

/* The ferry, the ship and the meteorite are drawn with the special palette, and reload it when they appear. */
static u32 special_npc(void) {
    const struct ObjectEvent *o = H->objects;
    for (u32 i = 0; i < OBJECTS; i++, o++)
        if (o->flags[0] & OBJ_ACTIVE && (u8)(o->local_id - LOCAL_ID) >= SLOTS
            && (H->sprites[o->sprite].attr2 >> 12) == PALETTE_SLOTS[1]) return 1;
    return 0;
}

/* -> which of PALETTE_SLOTS shows icon palette `p`, taking one no live Pokemon needs, or NONE. */
static u32 palette_slot(u32 p) {
    for (u32 i = 0; i < 2; i++) if (S->palettes[i] == p) return i;
    for (u32 i = 0; i < 2; i++) {
        u32 used = i && special_npc();
        for (u32 n = 0; n < SLOTS; n++)
            if (S->mon[n].kind && S->mon[n].palette == S->palettes[i]) used = 1;
        if (used) continue;
        S->palettes[i] = p;
        return i;
    }
    return NONE;
}

/* What the game's palette buffers must hold, put back after a battle or a menu dropped it. A finished fade-out stays
 * black: the faded copy is only written at blend 0. */
static void keep_palettes(void) {
    u32 blend = *(const u16 *)(H->palette_fade + 4) >> 6 & 31;
    for (u32 i = 0; i < 2; i++) {
        if (S->palettes[i] == NONE) continue;
        u32 wanted = 0;
        for (u32 n = 0; n < SLOTS; n++) wanted |= S->mon[n].kind && S->mon[n].palette == S->palettes[i];
        if (!wanted) continue;
        const u16 *from = S->palettes[i] == SHINY_COLOURS ? S->shiny_colours : H->icon_palettes + 16 * S->palettes[i];
        u16 *to = H->pal_unfaded + 16 * PALETTE_SLOTS[i], *shown = H->pal_faded + 16 * PALETTE_SLOTS[i];
        u32 same = 1;
        for (u32 c = 1; c < 16; c++) same &= to[c] == from[c];
        if (same) continue;
        for (u32 c = 0; c < 16; c++) {
            to[c] = from[c];
            if (!blend) shown[c] = from[c];
        }
    }
}

static void forget(u32 slot) {
    struct ObjectEvent *o = object_of(slot);
    if (o) H->remove(o);
    S->mon[slot].kind = 0;
    if (S->fighting == slot) S->fighting = NONE;
}

/* Its object event, wearing the icon. */
static u32 appear(u32 slot) {
    struct Mon *m = &S->mon[slot];
    u32 id = H->spawn(GFX_SNORLAX, 0, LOCAL_ID + slot, m->at.x, m->at.y, cell_at(m->at.x, m->at.y) >> 12);
    if (id >= OBJECTS) return 0;
    m->object = id;
    return 1;
}

/* How deep it stands: water hides its lower part and tall grass its feet; a cave's floor hides nothing. */
static u32 depth_at(const struct Mon *m, const struct ObjectEvent *o) {
    u32 behaviour = attributes_at(o->current.x, o->current.y) & 0x1FF, third = (m->bottom + 1 - m->top) / 3;
    u32 depth = m->kind == WATER ? 7 : behaviour == MB_TALL_GRASS || behaviour == MB_ROAD_GRASS ? 5 : 0;
    return depth < third ? depth : third;
}

/* What is under the surface, cleared from the sprite's own tiles after each time the game may have copied them. The
 * edge is uneven, as blades and ripples are. */
static void sink(void) {
    for (u32 i = 0; i < SLOTS; i++) {
        struct Mon *m = &S->mon[i];
        struct ObjectEvent *o = m->kind ? object_of(i) : 0;
        if (!o || H->sprites[o->sprite].images != m->frames) continue;
        s32 row = m->bottom + 1 - (s32)(depth_at(m, o) + m->under);
        u32 mask = m->kind == WATER ? 0x00FFFF00 : 0xF0FF0F0F;
        volatile u32 *tiles = VRAM_SPRITES + (H->sprites[o->sprite].attr2 & 0x3FF) * 8;
        if (row < 0) row = 0, mask = 0;
        for (; row <= m->bottom; row++, mask = 0)
            for (u32 x = 0; x < 4; x++) tiles[((row >> 3) * 4 + x) * 8 + (row & 7)] &= mask;
    }
}

/* A reflection shares its Pokemon's tiles, and the game gives it palette 11 whichever of the two the Pokemon is on
 * (gReflectionEffectPaletteMap [src/field_effect_helpers.c]): its own again, in the OAM the game has just copied. */
static void colour_reflections(void) {
    for (u32 i = 0; i < SLOTS; i++) {
        struct Mon *m = &S->mon[i];
        struct ObjectEvent *o = m->kind ? object_of(i) : 0;
        if (!o || H->sprites[o->sprite].images != m->frames) continue;
        u32 attr2 = H->sprites[o->sprite].attr2;
        if (attr2 >> 12 != PALETTE_SLOTS[1]) continue;
        for (u32 n = 0; n < 128; n++) {
            volatile u16 *shown = OAM + n * 4 + 2;
            if ((*shown & 0x3FF) == (attr2 & 0x3FF)) *shown = (*shown & 0x0FFF) | PALETTE_SLOTS[1] << 12;
        }
    }
}

/* Every frame: the game makes the sprite again after a battle, and gives the object its tile's elevation at each step. */
static void dress(struct Mon *m, struct ObjectEvent *o) {
    struct Sprite *s = &H->sprites[o->sprite];
    if (s->images != m->frames) {
        s->images = m->frames;
        s->anims = anims;
        s->flags |= SPRITE_ANIM_BEGINNING;
    }
    u32 slot = palette_slot(m->palette);
    if (slot != NONE) s->attr2 = (s->attr2 & 0x0FFF) | PALETTE_SLOTS[slot] << 12;
    s->y2 = FEET - m->bottom + (s32)(depth_at(m, o) + m->under);
    o->elevation = (o->elevation & 0xF0) | NO_ELEVATION;
}

static void unpack_palette(const u32 *from, u16 *to) {
    register const u32 *r0 __asm__("r0") = from;
    register u16 *r1 __asm__("r1") = to;
    __asm__ volatile("swi 0x11" : "+r"(r0), "+r"(r1) : : "r2", "r3", "memory", "cc");       /* LZ77UnCompWram */
}

/* The icons have no shiny colours. Each of the icon's is moved by what the nearest colour of the species' battle
 * palette becomes in its shiny one; the outline stays. */
static void shiny_colours(const struct Mon *m) {
    u16 plain[16], shiny[16];
    const u16 *icon = H->icon_palettes + 16 * m->palette;
    unpack_palette(H->mon_palette(m->species, m->personality ^ 0xFFFF, m->personality), plain);
    unpack_palette(H->mon_palette(m->species, m->personality, m->personality), shiny);
    S->shiny_colours[0] = icon[0];
    for (u32 c = 1; c < 16; c++) {
        s32 r = icon[c] & 31, g = icon[c] >> 5 & 31, b = icon[c] >> 10 & 31, best = 0x7FFFFFFF;
        u32 nearest = 1;
        for (u32 n = 1; n < 16; n++) {
            s32 dr = r - (plain[n] & 31), dg = g - (plain[n] >> 5 & 31), db = b - (plain[n] >> 10 & 31);
            s32 far = 2 * dr * dr + 4 * dg * dg + 3 * db * db;
            if (far < best) best = far, nearest = n;
        }
        u32 colour = icon[c];
        if (r > 9 || g > 9 || b > 9) {
            colour = 0;
            for (u32 shift = 0; shift < 15; shift += 5) {
                s32 v = (icon[c] >> shift & 31) + (shiny[nearest] >> shift & 31) - (plain[nearest] >> shift & 31);
                colour |= (v < 0 ? 0 : v > 31 ? 31 : v) << shift;
            }
        }
        S->shiny_colours[c] = colour;
    }
}

/* The game's sparkle, somewhere on it. */
static void sparkle(const struct ObjectEvent *o) {
    u32 before[2] = {0, 0};
    for (u32 i = 0; i < 64; i++) before[i >> 5] |= (H->sprites[i].flags & 1) << (i & 31);
    H->effect_arguments[0] = o->current.x - 7, H->effect_arguments[1] = o->current.y - 7;
    H->effect_arguments[2] = 1;
    H->effect(FLDEFF_SPARKLE);
    for (u32 i = 0; i < 64; i++) {
        struct Sprite *s = &H->sprites[i];
        if (!(s->flags & 1) || before[i >> 5] >> (i & 31) & 1) continue;
        s->x2 = (s32)below(21) - 10, s->y2 = 2 - (s32)below(17);
        s->subpriority = 0;
        s->attr2 = (s->attr2 & ~0x0C00) | (H->sprites[o->sprite].attr2 & 0x0C00);
    }
}

static void set_icon(struct Mon *m) {
    u16 map = current_map();
    u32 shown = H->is_ghost(map & 0xFF, map >> 8) ? 0 : m->species;      /* a question mark in the TOWER */
    const u8 *icon = H->icon(shown, m->personality, 1);
    m->palette = H->icon_palette_of[shown];
    for (u32 i = 0; i < 2; i++) {
        m->frames[i].data = icon + i * ICON_BYTES;
        m->frames[i].size = ICON_BYTES;
    }
    m->top = 32, m->bottom = 0;
    for (u32 y = 0; y < 32; y++) {
        const u32 *row = (const u32 *)icon + (y >> 3) * 32 + (y & 7);
        u32 any = 0;
        for (u32 x = 0; x < 4; x++) any |= row[x * 8] | row[x * 8 + ICON_BYTES / 4];
        if (!any) continue;
        if (m->top == 32) m->top = y;
        m->bottom = y;
    }
    if (!m->shiny || !shown) return;
    for (u32 i = 0; i < SLOTS; i++) if (S->mon[i].kind && S->mon[i].palette == SHINY_COLOURS) return;
    shiny_colours(m);
    m->palette = SHINY_COLOURS;
}

static u32 personality_of(const void *mon) { return *(const u32 *)mon; }

static u32 live_objects(void) {
    u32 live = 0;
    for (u32 i = 0; i < OBJECTS; i++) live += H->objects[i].flags[0] & OBJ_ACTIVE;
    return live;
}

/* Of 65536. */
static u32 shiny_odds(u16 species) {
    u32 chain = species == S->chain_species ? S->chain : 0;
    return 32 * ((chain < LONGEST ? chain : LONGEST) + 2);
}

/* A catch counts for 2 and a win for 1; another species starts again, and one that flees ends it. */
static void count_battle(u16 species) {
    u32 outcome = *H->battle_outcome, more = outcome == CAUGHT ? 2 : outcome == WON;
    if (outcome == FLED) S->chain = 0;
    if (!more) return;
    if (species != S->chain_species) S->chain = 0;
    S->chain_species = species;
    if (S->chain < 999) S->chain += more;
}

/* lockall, "PIDGEY chain: 5!", releaseall. The game's letters. */
__asm__(".section .rodata.chain, \"a\"\n"
        "chain_script: .byte 0x69, 0x7D, 0, 0x05, 0x80, 0x83, 1, 0x06, 0x80, 0x0F, 0\n .4byte chain_text\n .byte 0x09, 4, 0x6B, 2\n"
        "none_script:  .byte 0x69, 0x0F, 0\n .4byte none_text\n .byte 0x09, 4, 0x6B, 2\n"
        "chain_text:   .byte 0xFD, 2, 0, 0xD7, 0xDC, 0xD5, 0xDD, 0xE2, 0xF0, 0, 0xFD, 3, 0xAB, 0xFF\n"
        "none_text:    .byte 0xC8, 0xE3, 0, 0xD7, 0xDC, 0xD5, 0xDD, 0xE2, 0, 0xED, 0xD9, 0xE8, 0xAD, 0xFF\n"
        ".previous");
extern const u8 chain_script[], none_script[];

/* L on the map says how long the chain is. */
static void show_chain(u32 free) {
    u32 held = ~KEY_INPUT & KEY_L, pressed = held & ~S->held;
    S->held = held;
    if (!free || *(const u32 *)H->gmain != H->cb1_overworld) return;
    *(u16 *)(H->gmain + 0x28) |= KEY_L;                         /* the game never sees it: it opens the help */
    if (!pressed) return;
    H->script_vars[1] = S->chain_species, H->script_vars[2] = S->chain;
    H->run_script(S->chain ? chain_script : none_script);
}

/* One more on a tile in view, if chance finds one. */
static void try_spawn(void) {
    u32 slot = 0;
    const struct ObjectEvent *me = player();
    if (live_objects() >= OBJECTS - SPARE_OBJECTS) return;
    while (S->mon[slot].kind) if (++slot == SLOTS) return;

    struct Mon *m = &S->mon[slot];
    const struct WildHeader *wild = &H->wild_headers[S->header];
    for (u32 tries = 0; tries < 6; tries++) {
        s32 x = me->current.x + (s32)below(2 * VIEW_X + 1) - VIEW_X, y = me->current.y + (s32)below(2 * VIEW_Y + 1) - VIEW_Y;
        if (absolute(x - me->current.x) + absolute(y - me->current.y) < 4) continue;
        u32 kind = kind_at(x, y);
        const struct WildInfo *info = kind == LAND ? wild->land : kind == WATER ? wild->water : 0;
        if (!info || !can_stand(kind, x, y)) continue;

        u16 map = current_map();
        u32 beast = H->beast_at(map & 0xFF, map >> 8);
        for (u32 i = 0; i < SLOTS; i++) if (S->mon[i].kind && S->mon[i].beast) beast = 0;
        if (beast && !(H->random() & 3)) {                      /* TryStartRoamerEncounter's odds */
            H->create_beast();
            m->species = H->get_mon_data(H->enemy_party, MON_DATA_SPECIES, 0);
            m->level = H->get_mon_data(H->enemy_party, MON_DATA_LEVEL, 0);
            m->beast = 1;
            if (!H->repel_allows(m->level)) { H->zero_enemies(); return; }
        } else {
            u32 n = kind == LAND ? H->choose_land() : H->choose_water();
            m->species = info->mons[n].species;
            m->level = H->choose_level(&info->mons[n]);
            m->beast = 0;
            if (!m->species || !H->repel_allows(m->level)) return;
            H->generate(m->species, m->level, n);               /* its nature, and an UNOWN's letter */
        }
        m->personality = personality_of(H->enemy_party);
        H->zero_enemies();
        const u16 *id = (const u16 *)(*H->sb2 + 10);            /* a word there is not aligned */
        u32 mix = (u32)(id[0] ^ id[1]) ^ m->personality, value = (mix ^ mix >> 16) & 0xFFFF;
        /* The beast is the save's own, and an UNOWN's letter is in its personality. */
        if (H->shiny_chain && !m->beast && m->species != SPECIES_UNOWN && value >= 8 && value < shiny_odds(m->species)) {
            u32 wanted = below(8);
            m->personality ^= (value ^ wanted) << 16;           /* the low half has its gender and ability */
            value = wanted;
        }
        m->shiny = value < 8;
        set_icon(m);
        if (palette_slot(m->palette) == NONE) {
            if (!m->shiny) return;                              /* a third icon palette: another time */
            u32 taken = S->palettes[!special_npc()];            /* but a shiny one is not missed: others make room */
            for (u32 i = 0; i < SLOTS; i++)
                if (S->mon[i].kind && S->mon[i].palette == taken && !S->mon[i].shiny) forget(i);
            if (palette_slot(m->palette) == NONE) return;
        }
        m->at.x = x, m->at.y = y;
        if (!appear(slot)) return;
        m->kind = kind;
        m->under = UNDER, m->leaving = 0;
        m->seen = m->life = 0;
        m->timer = 20 + below(40);
        dress(m, object_of(slot));
        return;
    }
}

static u32 toward(s32 dx, s32 dy) {
    return absolute(dx) > absolute(dy) ? (dx < 0 ? LEFT : RIGHT) : (dy < 0 ? UP : DOWN);
}

static u32 try_step(struct Mon *m, struct ObjectEvent *o, u32 way, u32 action) {
    s32 x = o->current.x + DX[way], y = o->current.y + DY[way];
    if (!can_stand(m->kind, x, y) || !level_with(o->current.x, o->current.y, x, y)) return 0;
    H->move(o, action + way);
    m->at.x = x, m->at.y = y;
    return 1;
}

static void start_battle(u32 slot) {
    struct Mon *m = &S->mon[slot];
    if (m->beast) {
        H->create_beast();
        S->fighting = slot, S->away = 0;
        H->start_beast();
        return;
    }
    H->zero_enemies();
    H->create_mon(H->enemy_party, m->species, m->level, 32, 1, m->personality, 0, 0);
    S->fighting = slot, S->away = 0;
    H->start_wild();                                            /* the Safari Zone's and the TOWER's kinds are its choice */
}

/* What it does next. Its nature says how it takes the player: one that raises ATTACK gives chase, one that raises SPEED
 * runs away. -> 1 when it caught the player. */
static u32 act(struct Mon *m, struct ObjectEvent *o) {
    const struct ObjectEvent *me = player();
    s32 dx = me->current.x - o->current.x, dy = me->current.y - o->current.y;
    u32 distance = absolute(dx) + absolute(dy), nature = m->personality % 25 / 5;
    u32 shy = m->beast || nature == 2, bold = !shy && nature == 0 && !S->grace;
    u32 same = kind_at(me->current.x, me->current.y) == m->kind;

    if (m->seen && distance > 7) m->seen = 0;
    if (!m->seen && (bold ? same && distance <= 5 : shy && distance <= 3)) {
        m->seen = 1;
        m->timer = bold ? 24 : 4;
        H->move(o, ACT_FACE + toward(dx, dy));
        if (bold) m->seen = 2;                                  /* then the mark over its head */
        return 0;
    }
    if (m->seen == 2) {
        m->seen = 1;
        m->timer = 10;
        H->move(o, ACT_EXCLAMATION);
        if (m->frames[0].data != H->icon(0, 0, 1)) H->cry(m->species, 0);
        return 0;
    }
    u32 way = toward(dx, dy), other = absolute(dx) > absolute(dy) ? (dy < 0 ? UP : DOWN) : (dx < 0 ? LEFT : RIGHT);
    if (m->seen && bold) {
        m->timer = 6;
        if (distance == 1)
            return level_with(o->current.x, o->current.y, me->current.x, me->current.y) && !is_trigger(me->current.x, me->current.y);
        if (!try_step(m, o, way, ACT_WALK) && (!(dx && dy) || !try_step(m, o, other, ACT_WALK))) m->timer = 30;
        return 0;
    }
    if (m->seen && shy) {
        m->timer = 2;
        if (try_step(m, o, way ^ 1, ACT_WALK_FAST) || try_step(m, o, other ^ 1, ACT_WALK_FAST)
            || try_step(m, o, other, ACT_WALK_FAST)) return 0;
        m->timer = 20;                                          /* cornered */
        return 0;
    }
    m->timer = 30 + below(90);
    way = below(4);
    if (below(3) && try_step(m, o, way, ACT_WALK_SLOW)) return 0;
    H->move(o, ACT_FACE + way);
    return 0;
}

static u32 touches(const struct ObjectEvent *o, const struct ObjectEvent *me) {
    if (o->current.x == me->current.x && o->current.y == me->current.y) return 1;
    return o->current.x == me->previous.x && o->current.y == me->previous.y         /* they changed places */
        && o->previous.x == me->current.x && o->previous.y == me->current.y;
}

static u32 begin_map(void) {
    u32 id = H->header_id();
    S->header = id;
    S->map = current_map();
    S->wait = 10;
    for (u32 i = 0; i < SLOTS; i++) if (!S->mon[i].kind) forget(i);     /* an object left by a state since cleared */
    if (id == 0xFFFF) return 0;
    const struct WildHeader *w = &H->wild_headers[id];
    return w->land || w->water;
}

static void set_hosting(u32 on) {
    if (on) *H->encounters_disabled = 1;
    else if (S->hosting) *H->encounters_disabled = 0;           /* only what this put there */
    S->hosting = on;
}

static u32 has_party(void) { return H->party[0x13] & 2; }       /* BoxPokemon.hasSpecies */

__attribute__((used)) void roamers_vblank(u32 idle_frame) {
    if (S->magic != STATE_MAGIC) {
        for (u32 *p = (u32 *)S, i = 0; i < sizeof(struct State) / 4; i++) p[i] = 0;
        S->magic = STATE_MAGIC;
        S->map = 0xFFFF;
        S->fighting = S->palettes[0] = S->palettes[1] = NONE;
    }
    if (*(const u32 *)(H->gmain + 4) != H->cb2_overworld) {
        S->away = 1;
        set_hosting(0);
        return;
    }
    sink();
    colour_reflections();
    if (!idle_frame) return;
    /* The recap after CONTINUE ("Previously on your quest") turns encounters off itself [src/quest_log.c]: not a field to
     * walk in. The flag is only ours while hosting, which ends whenever the overworld does. */
    if (!S->hosting && *H->encounters_disabled) return;
    S->clock++;

    if (S->paused || !has_party()) {
        for (u32 i = 0; i < SLOTS; i++) if (S->mon[i].kind) forget(i);
        set_hosting(0);
        S->map = 0xFFFF;
        return;
    }
    if (S->map != current_map()) {
        for (u32 i = 0; i < SLOTS; i++)                         /* over a border on foot they stay, but for the beast */
            if (S->mon[i].kind && (S->mon[i].beast || !object_of(i))) forget(i);
        set_hosting(begin_map());
    }
    if (S->away) {
        S->away = 0;
        set_hosting(begin_map());
        if (S->fighting != NONE) {
            if (H->shiny_chain && !S->mon[S->fighting].beast) count_battle(S->mon[S->fighting].species);
            forget(S->fighting);
            S->grace = 90;
        }
    }
    if (S->hosting) *H->encounters_disabled = 1;

    u32 locked = *H->controls_locked;
    if (H->shiny_chain) show_chain(!locked);
    u32 menu = locked && *H->script_status == 2 && H->task_active(H->start_menu_task);
    const struct ObjectEvent *me = player();
    u32 special = special_npc(), caught = NONE;
    if (S->grace) S->grace--;
    u32 crowded = live_objects() > OBJECTS - SPARE_OBJECTS; /* people came into view: the farthest of ours leaves */
    s32 farthest = 0;
    u32 leaves = NONE;

    for (u32 i = 0; i < SLOTS; i++) {
        struct Mon *m = &S->mon[i];
        if (!m->kind) continue;
        struct ObjectEvent *o = object_of(i);
        if (menu) {                                             /* SAVE keeps the object events: none of ours */
            if (o) {
                m->at = o->current;
                H->remove(o);
                m->object = NONE;
            }
            continue;
        }
        if (!o) {
            if (m->shiny && m->object != NONE) m->object = NONE;        /* the game dropped it out of view: it waits */
            if (m->object != NONE || locked || absolute(m->at.x - me->current.x) > VIEW_X + 1
                || absolute(m->at.y - me->current.y) > VIEW_Y + 1 || is_taken(m->at.x, m->at.y) || !appear(i)) {
                if (!m->shiny && (m->object != NONE || !locked)) forget(i);
                continue;
            }
            o = object_of(i);
        }
        if (special && palette_slot(m->palette) == 1) { forget(i); continue; }
        dress(m, o);
        if (locked) continue;

        s32 dx = absolute(o->current.x - me->current.x), dy = absolute(o->current.y - me->current.y);
        m->at = o->current;
        if (m->shiny) {
            if (dx > VIEW_X + 2 || dy > VIEW_Y + 2) { H->remove(o); m->object = NONE; continue; }      /* it waits there */
        } else if (dx > VIEW_X + 2 || dy > VIEW_Y + 2 || !H->repel_allows(m->level) || m->under > UNDER) {
            forget(i);
            continue;
        }
        if (m->life < 0xFFFF) m->life++;
        u32 stay = STAY + (m->personality >> 8) % STAY;
        if (m->life > stay + (m->seen ? SHINE : 0) && !m->shiny && !m->beast) m->leaving = 1;
        if (m->leaving || m->under) {                           /* up out of the grass, or back into it */
            m->under += m->leaving ? 1 : -1;
            dress(m, o);
            H->sprites[o->sprite].flags |= SPRITE_ANIM_BEGINNING;       /* whole tiles again, for sink() to cut */
            if (m->leaving) continue;
        }
        if (dx + dy > farthest && !m->shiny) farthest = dx + dy, leaves = i;
        if (m->under) continue;
        if (m->shiny) {                                         /* once it is up: six sparkles in half a second */
            u32 since = (u32)(m->life - UNDER) % SHINE;
            if (m->life >= 0xFF00) m->life = UNDER + since;
            if (dx < VIEW_X && dy < VIEW_Y && since < 36 && since % 6 == 1) {
                sparkle(o);
                if (since == 1) H->sound(SE_SHINY);
            }
        }
        if (touches(o, me)) caught = i;
        if (o->flags[0] & OBJ_HELD) {
            if (!(o->flags[0] & OBJ_FINISHED)) continue;
            H->stop_moving(o);
        }
        H->sprites[o->sprite].anim_delay &= ~SPRITE_ANIM_PAUSED;
        if (m->timer) m->timer--;
        else if (act(m, o)) caught = i;
    }
    if (crowded && leaves != NONE && leaves != caught) forget(leaves);
    if (S->palettes[1] != NONE && special) S->palettes[1] = NONE;
    keep_palettes();
    if (locked || !S->hosting) return;

    /* A pressed in front of one */
    u32 pressed = *(const u16 *)(H->gmain + 0x2E) & 1;
    if (pressed && H->avatar[3] != 1) {
        u32 way = (me->direction & 15) - 1;
        s32 x = me->current.x + DX[way & 3], y = me->current.y + DY[way & 3];
        for (u32 i = 0; i < SLOTS; i++) {
            const struct ObjectEvent *o = S->mon[i].kind && !S->mon[i].under ? object_of(i) : 0;
            if (o && o->current.x == x && o->current.y == y && level_with(x, y, me->current.x, me->current.y)) caught = i;
        }
    }
    /* On a tile, not between two, and not carried by a current or an arrow: where the game would start one. */
    if (caught != NONE && (!S->grace || pressed) && H->avatar[3] != 1 && !(H->avatar[0] & 0x40) && !is_trigger(me->current.x, me->current.y)) {
        start_battle(caught);
        return;
    }
    if (S->wait) S->wait--;
    else {
        S->wait = 24;
        try_spawn();
    }
}

/* Mom's script calls this with her YES or NO in VAR_RESULT: they come out, or stay in the grass as the game has it.
 * The V-blank is hooked again if a soft reset took the hook out. */
__attribute__((used, section(".text.entry"))) void roamers_mom(void) {
    u32 on = H->var_get(0x800D), entry = (u32)RESIDENT + HOOK[1] + 1;
    u32 *vector = *H->vblank_vector == H->mods_hook ? H->mods_original : H->vblank_vector;
    if (*vector != entry) {
        if (!on) return;
        /* A hook of another gift may be running there; ours has the game's handler as its original already. */
        *vector = *(const u32 *)((const u8 *)(HOOK + 3) + HOOK[2]);
        for (u32 i = 0; i < HOOK[0] / 4; i++) RESIDENT[i] = HOOK[3 + i];
        if (S->magic == STATE_MAGIC) set_hosting(0);
        S->magic = 0;
        *vector = entry;
        return;
    }
    if (S->magic == STATE_MAGIC) S->paused = !on;
}
