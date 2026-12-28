/* The game, for a mod written in C [docs/frlg_mods.md]. The same source runs on the 12 cartridges of FireRed and
 * LeafGreen: pokeldn fills in `game` for the one it is sent to.
 *
 *     void mod_frame(void)      every frame, once the game has done its own work
 *     void mod_talk(u32 yes)    optional: the player was asked about the mod and answered
 *     HOOK(name) { ... }        optional: before and after one of the game's own functions, see HOOK below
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
struct MapHeader { const void *layout, *events, *scripts, *connections; u16 music, layout_id;
    u8 section, cave, weather, kind, flags[3], battle; };        /* kind: 1 town, 2 city, 3 route, 4 under ground, 6 sea, 8 inside */
struct ObjectEvent {                                            /* someone on the map; 16 of them, 0 is often the player */
    u8 flags[4];                                                /* flags[0] & 1: in use */
    u8 sprite, graphics, movement_type, trainer_type;
    u8 local_id, map_num, map_group, elevation;
    struct Coords initial, current, previous;                   /* on the map grid: 7 more than on the map */
    u8 direction, range, rest[10];                              /* direction & 15: 1 down, 2 up, 3 left, 4 right */
};
struct Avatar { u8 flags, transition, running, tile_transition, sprite, object, rest[2]; };     /* flags & 6: a bike */

struct SpeciesInfo {
    u8 hp, attack, defense, speed, sp_attack, sp_defense, types[2], catch_rate, exp_yield;
    u16 ev_yield, items[2];
    u8 gender, egg_cycles, friendship, growth, egg_groups[2], abilities[2], flee_rate, color, rest[2];
};
struct Evolution { u16 method, param, species, rest; };
struct Move { u8 effect, power, type, accuracy, pp, chance, target; s8 priority; u8 flags, rest[3]; };
struct WildMon { u8 low, high; u16 species; };
struct WildSet { u32 rate; const struct WildMon *mons; };       /* grass 12, water and rocks 5, rods 10 */
struct WildMap { u8 group, num, rest[2]; const struct WildSet *land, *water, *rocks, *rods; };  /* group 0xFF ends them */
struct BattleMon {
    u16 species, attack, defense, speed, sp_attack, sp_defense, moves[4];
    u32 ivs;
    s8 stages[8];                       /* HP, Attack, Defense, Speed, Sp. Atk, Sp. Def, accuracy, evasion: 6 is none */
    u8 ability, type1, type2, rest1, pp[4];
    u16 hp; u8 level, friendship; u16 max_hp, item;
    u8 nickname[11], pp_bonuses, ot_name[8];
    u32 experience, personality, status1, status2, ot_id;
};
struct Picture { const u32 *data; u16 size, tag; };
struct Rfu {
    void (*init_api)(void);
    u32 (*lman_init)(void (*lman_cb)(u8, u8), void (*msc_cb)(u16));
    void (*lman_end)(void);
    void (*lman_init_rfu)(const void *config);
    void (*lman_establish)(u8 parent_child, u16 connect_period, u16 name_accept_period, u16 *avail_slot);
    u32 (*lman_connect)(u16 pid, u16 conn_period);
    void (*lman_stop)(u8 force);
    void (*lman_sync)(void);
    void (*lman_tick)(void);
    u32 (*set_recv)(u8 conn_type, u8 slot, void *buf, u32 size);
    u32 (*uni_send)(u8 bm_slot, const void *src, u8 size);
    u32 (*uni_ready)(u8 bm_slot);
    void (*uni_clear)(u8 slot);
    void (*req_send)(u8 no_send);
    void (*req_recv)(void);
    void (*wait_req)(void);
    void (*set_username)(void);
    u32 (*svc_51)(void);
    const void *req_config;             /* sRfuReqConfig */
    void *const *link_status;           /* &gRfuLinkStatus */
    void *const *slot_uni;              /* gRfuSlotStatusUNI[4] */
};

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
    void (*rom_write)(const void *to, const void *from, u32 bytes);     /* in a hook or mod_talk only, never in mod_frame */
    void (*set_mon_data)(void *mon, s32 field, const void *value);
    u8 (*mon_level)(void *mon);
    void (*zero_mon)(void *mon);
    void (*calculate_stats)(void *mon);
    u8 (*is_shiny)(void *mon);
    u8 (*count_party)(void);
    void (*compact_party)(void);
    u8 (*storage_full)(void);           /* the party and every box */
    void *(*boxed_mon)(u8 box, u8 place);
    void (*set_box_mon)(u8 box, u8 place, const void *mon);
    u8 *(*box_name)(u8 box);
    void (*open_storage)(void);
    u16 (*dex_number)(u16 species);     /* the National one */
    s8 (*dex_flag)(u16 number, u8 what);        /* 0 seen? 1 caught? 2 set seen, 3 set caught */
    u32 (*national_dex)(void);
    u32 (*can_learn_machine)(void *mon, u8 machine);
    u8 *(*map_name)(u8 *to, u16 section, u16 fill);
    u8 *(*string_copy)(u8 *to, const u8 *from);
    u8 *(*string_append)(u8 *to, const u8 *from);
    u8 *(*number_text)(u8 *to, s32 value, u32 mode, u8 digits);
    void (*item_name)(u16 item, u8 *to);
    void (*species_text)(u8 *to, u16 species);
    u8 (*item_pocket)(u16 item);
    u16 (*item_price)(u16 item);
    u8 (*field_message)(const u8 *text);
    void (*bag_message)(u8 task, u8 font, const u8 *text, void (*then)(u8 task));      /* end it with {PAUSE_UNTIL_PRESS} */
    void (*battle_text)(const u8 *text, u8 window);
    void (*fast_fade)(u8 kind);
    u8 (*save_game)(u8 kind);
    u32 (*is_ghost)(void);
    /* A battle: read these in one only */
    u8 *const *battle_struct, *battle_scripting;
    const u8 **battle_script;           /* what the battle script runs next */
    u8 *battler_fainted, *sent_out;     /* sent_out[side]: a bit for each of the party that faced this opponent */
    s32 *battle_damage;
    u8 *battler;                        /* whose turn it is to be told something: 0 the player, 1 in front, 2 and 3 in doubles */
    u16 *battler_party;                 /* [battler]: its place in its party */
    struct BattleMon *battle_mons;      /* [battler] */
    u32 *battle_kind;                   /* BATTLE_ below */
    u16 *battle_weather;
    u8 *action_cursor, *move_cursor;    /* [battler] */
    u8 *battle_shown_text, *battle_buffer;
    u8 *leveled_up, *battle_message;
    /* Scripts and menus */
    u16 *script_result, *script_var_4, *item_used;
    u8 *party_menu, *const *party_menu_inside;
    u8 *const *storage;                 /* the boxes */
    u8 *text_1, *text_2;                /* what {STR_VAR_1} and {STR_VAR_2} stand for */
    /* Tables, in ROM */
    const struct SpeciesInfo *species_info;
    const u16 *const *learnsets;        /* [species]: move | level << 9, until 0xFFFF */
    const struct Evolution (*evolutions)[5];
    const struct Move *battle_moves;
    const u32 (*exp_tables)[101];       /* [growth][level] */
    const u8 *type_chart;               /* attacking, defending, tenths; 0xFE skips what Foresight does, 0xFF ends it */
    const u8 *trades, *trainers, *species_names;        /* records of 60, 40 (Japanese 32) and 11 (6) bytes */
    u32 *battle_busy;                   /* not 0 while the battle waits for a message or an animation */
    u16 *shared_exp;                    /* what each EXP. SHARE gives */
    void (**battle_controllers)(void);  /* [battler]: what runs every frame for it */
    u8 *battle_outcome;                 /* 1 won, 2 lost, 4 ran, 7 caught */
    void (*bag_again)(u8 task);         /* back to the bag: what bag_message() does then */
    const struct WildMap *wild_headers;
    /* Pictures. "Packed" is what the BIOS unpacks: swi 0x11 to memory, swi 0x12 to video memory */
    const u8 *(*mon_icon)(u16 species, u32 personality, u32 deoxys);    /* 32x32, two of 0x200 bytes */
    const u16 *icon_palettes;           /* 3 of 16 colours */
    const u8 *icon_palette_of;          /* [species] */
    const struct Picture *front_pics;   /* [species]: 64x64, packed */
    const struct Picture *mon_palettes; /* [species]: 16 colours, packed */
    const u32 *const (*item_icons)[2];  /* [item]: 24x24 and its 16 colours, packed */
    const struct Picture *effect_pics;  /* 289, what the moves show in battle, packed; tagged from 10000 */
    const struct Picture *effect_palettes;      /* the same for their 16 colours: the tag is in `size` */
    const struct Rfu *rfu;                      /* wireless RFU driver (LDN/Pia on Switch) */
};
struct Slot { u32 magic; void *frame, *talk; u32 *state; u32 id, state_bytes, blocks; const void *hooks; struct Game game;
    u8 rest[0x220 - sizeof(struct Game)]; u16 options[16]; };
_Static_assert(sizeof(struct Slot) == 0x260, "struct Slot");
extern const struct Slot mod_slot;      /* put in place by the link */
#define game (&mod_slot.game)

/* The mod's own memory: 100 bytes, and 128 more for each further 112 KiB of code. */
#define STATE_SIZE 100
#define STATE(type) ({ _Static_assert(sizeof(type) <= STATE_SIZE, "past the mod's memory"); (type *)(mod_slot.state + 7); })

/* A hook runs on the game's main thread, twice each time the game calls the function: before it, then after it with
 * call->after set. Before, a hook can change r[0] to r[2], the arguments, or set `done` and `result` to skip the function;
 * after, it can change `result`. `original` is the function without its hooks.
 *
 *     HOOK(running_disallowed) { if (call->after) call->result = 0; }
 */
struct Call { u32 r[4]; u32 result, done, after, number; u32 (*original)(); };
#define HOOK(name) \
    static void hook_##name(struct Call *call); \
    __attribute__((section(".hooks"), used, aligned(4))) static const struct { u32 number; void (*run)(struct Call *); } \
        hooked_##name = {HOOK_##name, hook_##name}; \
    static void hook_##name(struct Call *call)
enum {
    HOOK_play_starts,                   /* () the save is loaded and the field comes up, or a game begins */
    HOOK_new_game,                      /* () the save is made from nothing */
    HOOK_field_input,                   /* (struct *input) -> 1 when something came of the player's keys */
    HOOK_repel_step,                    /* () a step was taken -> 1 when the Repel ran out */
    HOOK_running_disallowed,            /* (metatile behaviour) */
    HOOK_render_text,                   /* (printer) one letter -> 0 printed, 1 finished, 2 again, 3 waiting */
    HOOK_remove_bag_item,               /* (item, count) */
    HOOK_check_party_move,              /* a script's checkpartymove: VAR_RESULT is who knows it, 6 for nobody */
    HOOK_party_has_surf,                /* () */
    HOOK_party_actions,                 /* (party, place) fills the menu of a Pokemon in the party */
    HOOK_evolution_target,              /* (mon, kind, item) -> species or 0 */
    HOOK_show_move_type, HOOK_choose_action,    /* () the battle's menus */
    HOOK_use_ball,                      /* (task) from the bag, in battle */
    HOOK_start_wild_battle, HOOK_poison_step,   /* (); () -> 0 nothing, 1 poison hurt, 2 someone fainted */
    HOOK_trainer_party,                 /* (party, trainer) -> how many */
    HOOK_generate_wild,                 /* (species, level, slot) */
    HOOK_script_give_mon,               /* (species, level, item) -> 0 party, 1 a box, 2 no room */
    HOOK_scripted_wild,                 /* (species, level, item) */
    HOOK_script_mon_pic, HOOK_script_species_name, HOOK_script_cry, HOOK_script_call_std,   /* (script context) */
    HOOK_field_message,                 /* (text) */
    HOOK_hidden_item,                   /* (hidden item, what) */
    HOOK_mart,                          /* (items for sale, until 0) */
    HOOK_trade_mon, HOOK_trade_info,    /* (place, trade); () -> the species asked for */
    HOOK_white_out, HOOK_learned_move,  /* (); (task) a machine or a tutor taught its move */
    HOOK_battle_exp, HOOK_battle_caught, HOOK_battle_nickname,  /* () commands of the battle's script: EXP is given, a
                                           Pokemon was caught, its nickname is asked; each runs again until it is over */
};

/* What the player chose for an [[options]] of mod.toml: 0 or 1, the place in its values, or the number. */
#define option(key) (*(const volatile u16 *)&mod_slot.options[OPTION_##key])

/* Text in the game's letters: _("Hello!\nHow are you?"). \n is a new line, \p waits for A and starts a new box.
 * {PLAYER} is the player's name, {STR_VAR_1} and {STR_VAR_2} what game->text_1 and text_2 hold; say() and ask() read them.
 * {PAUSE_UNTIL_PRESS} waits for A. */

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

#define BATTLE_DOUBLE       0x1
#define BATTLE_LINK         0x2
#define BATTLE_TRAINER      0x8
#define BATTLE_FIRST        0x10        /* the one in Oak's lab */
#define BATTLE_SAFARI       0x80
#define BATTLE_TOWER        0x100
#define BATTLE_OLD_MAN      0x200
#define BATTLE_ROAMER       0x400
#define BATTLE_GHOST        0x8000

#define SOUND_SELECT    5
#define SOUND_SUCCESS   25
#define SOUND_FAILURE   26

#define SPECIAL_HEAL_PARTY  0           /* HealPlayerParty */

/* What is held now, whatever the game thinks. */
static inline u32 keys_held(void) { return ~*(volatile u16 *)0x04000130 & 0x3FF; }

/* The game never sees a new press of `keys` while this is called every frame: R and L open the help otherwise. */
static inline void take_keys(u32 keys) { *(volatile u16 *)(game->main + 0x28) |= keys; }

/* The game's own number for what is in a Pokemon: get_mon_data() and set_mon_data(). */
enum { MON_NICKNAME = 2, MON_SPECIES = 11, MON_ITEM = 12, MON_MOVE1 = 13, MON_EXP = 25, MON_FRIENDSHIP = 32, MON_EGG = 45,
       MON_STATUS = 55, MON_LEVEL = 56, MON_HP = 57, MON_MAX_HP = 58 };
enum { PARTY = 6, BADGES = 0x820 };         /* the flag of the first badge; the seven others follow */

/* The one at `place` in the party, 0 to 5, and what `field` says of it. */
static inline u8 *party_mon(u32 place) { return game->party + place * 100; }
static inline u32 of_party(u32 place, s32 field) { return game->get_mon_data(party_mon(place), field, 0); }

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

/* Ask `text`, YES or NO, and call `then` once answered: *game->script_result is 1 for YES. Only while is_free(), or in
 * place of a script that starts, in a hook. `then` can say() or ask() in turn. */
static inline void ask(const u8 *text, void (*then)(void)) {
    u32 *script = mod_slot.state + 2;
    script[0] = 0x000F0069, script[1] = (u32)text, script[2] = 0x23000509, script[3] = (u32)then, script[4] = 0x0000026B;
    game->run_script((const u8 *)script);
}

/* Call one of the game's own screens from the map, and give the controls back when the player leaves it. */
static inline void open_and_wait(void (*screen)(void)) {
    u32 *script = mod_slot.state + 2;
    script[0] = 0x23000069, script[1] = (u32)screen, script[2] = 0x00026B27;
    game->run_script((const u8 *)script);
}

#endif
