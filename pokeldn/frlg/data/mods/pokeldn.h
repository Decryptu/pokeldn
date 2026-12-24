/* The game, for a mod written in C [docs/frlg_mods.md]. The same source runs on the 12 cartridges of FireRed and
 * LeafGreen: pokeldn fills in `game` for the one it is sent to.
 *
 *     void mod_frame(void)      every frame, once the game has done its own work
 *     void mod_talk(u32 yes)    optional: the player was asked about the mod and answered
 *
 * No global variable can change: a mod lives in ROM. What changes goes in STATE(struct ...), zeroed when the game
 * starts. mod_frame runs inside the game's V-blank interrupt: keep it short, a few thousand instructions. */
#ifndef POKELDN_H
#define POKELDN_H

typedef unsigned char u8;
typedef signed char s8;
typedef unsigned short u16;
typedef signed short s16;
typedef unsigned int u32;
typedef signed int s32;

struct Coords { s16 x, y; };
struct MapGrid { s32 width, height; u16 *cells; };              /* a cell: metatile 0-9, collision 10-11, elevation 12-15 */
struct MapHeader { const void *layout, *events, *scripts, *connections; u16 music, layout_id; };
struct ObjectEvent {                                            /* someone on the map; 16 of them, 0 is often the player */
    u8 flags[4];                                                /* flags[0] & 1: in use */
    u8 sprite, graphics, movement_type, trainer_type;
    u8 local_id, map_num, map_group, elevation;
    struct Coords initial, current, previous;                   /* on the map grid: 7 more than on the map */
    u8 direction, range, rest[10];                              /* direction & 15: 1 down, 2 up, 3 left, 4 right */
};
struct Avatar { u8 flags, transition, running, tile_transition, sprite, object, rest[2]; };     /* flags & 6: a bike */

struct Game {
    volatile u8 *main;                  /* gMain */
    const struct MapGrid *map_grid;
    const struct MapHeader *map;
    struct ObjectEvent *objects;
    struct Avatar *avatar;
    u8 *sprites;
    u8 *const *save1, *const *save2;    /* the save in memory: read the pointer again every time */
    const volatile u8 *controls_locked;
    u16 *palette, *palette_shown;       /* 512 colours, 16 a palette, people from the 256th; before and after fades */
    const u8 *palette_fade;
    u8 *party;                          /* 6 Pokemon of 100 bytes */
    const u8 *party_count;
    u8 *enemy_party;
    volatile u32 *rng;
    u32 cb1_overworld, cb2_overworld, cb1_battle, cb2_battle;
    void (*const *specials)(void);      /* gSpecials: see SPECIAL_ below */
    u16 (*var_get)(u16 id);
    u32 (*var_set)(u16 id, u16 value);
    u8 (*flag_get)(u16 id);
    u8 (*flag_set)(u16 id);
    u8 (*flag_clear)(u16 id);
    u16 (*random)(void);
    void (*sound)(u16 effect);
    void (*cry)(u16 species, u8 mode);
    void (*run_script)(const u8 *script);
    void (*create_mon)(void *mon, u16 species, u8 level, u8 iv, u8 fixed, u32 personality, u8 id_kind, u32 id);
    u32 (*get_mon_data)(void *mon, s32 field, u8 *out);
    u8 (*add_item)(u16 item, u16 count);
    u8 (*remove_item)(u16 item, u16 count);
    u8 (*has_item)(u16 item, u16 count);
    u8 (*has_space)(u16 item, u16 count);
    u32 (*get_money)(u32 *money);
    void (*add_money)(u32 *money, u32 amount);
    void (*remove_money)(u32 *money, u32 amount);
    const struct MapHeader *(*map_header_of)(u16 group, u16 num);
    void (*remove_object)(struct ObjectEvent *object);
    u8 (*hold_movement)(struct ObjectEvent *object, u8 movement);
    void (*clear_movement)(struct ObjectEvent *object);
    u32 cartridge;                      /* "BPRE"...: its third letter is R or G, its last the language */
};
struct Slot { u32 magic; void *frame, *talk; u32 *state; u32 id, state_bytes, blocks, zero; struct Game game; };
extern const struct Slot mod_slot;      /* put in place by the link */
#define game (&mod_slot.game)

/* The mod's own memory: 100 bytes, and 128 more for each further 112 KiB of code. */
#define STATE_SIZE 100
#define STATE(type) ({ _Static_assert(sizeof(type) <= STATE_SIZE, "past the mod's memory"); (type *)(mod_slot.state + 7); })

/* Text in the game's letters: _("Hello!\nHow are you?"). \n is a new line, \p waits for A and starts a new box. */

#define KEY_A       0x001
#define KEY_B       0x002
#define KEY_SELECT  0x004
#define KEY_START   0x008
#define KEY_RIGHT   0x010
#define KEY_LEFT    0x020
#define KEY_UP      0x040
#define KEY_DOWN    0x080
#define KEY_R       0x100
#define KEY_L       0x200

#define SOUND_SELECT    5
#define SOUND_SUCCESS   25
#define SOUND_FAILURE   26

#define SPECIAL_HEAL_PARTY  0           /* HealPlayerParty */

/* What is held now, whatever the game thinks. */
static inline u32 keys_held(void) { return ~*(volatile u16 *)0x04000130 & 0x3FF; }

/* The game never sees a new press of `keys` while this is called every frame: R and L open the help otherwise. */
static inline void take_keys(u32 keys) { *(volatile u16 *)(game->main + 0x28) |= keys; }

/* The player is on the map: no menu of its own screen, no battle, no room for playing together. */
static inline u32 on_map(void) {
    return *(volatile u32 *)(game->main + 4) == game->cb2_overworld && *(const u8 *)(*game->save1 + 4);
}
static inline u32 in_battle(void) { return *(volatile u32 *)(game->main + 4) == game->cb2_battle; }

/* Nobody is talking, and the player can walk. */
static inline u32 is_free(void) { return on_map() && !*game->controls_locked; }

static inline struct ObjectEvent *player(void) { return &game->objects[game->avatar->object]; }
static inline u32 *money(void) { return (u32 *)(*game->save1 + 0x290); }

/* Show `text` in the game's message box, until A is pressed. Only while is_free(). */
static inline void say(const u8 *text) {
    u8 *script = (u8 *)(mod_slot.state + 2);
    u32 at = (u32)text;
    const u8 bytes[11] = {0x69, 0x0F, 0, at, at >> 8, at >> 16, at >> 24, 0x09, 0x04, 0x6B, 0x02};
    for (u32 i = 0; i < 11; i++) ((volatile u8 *)script)[i] = bytes[i];
    game->run_script(script);
}

#endif
