#include "pokeldn.h"

/* The Nuzlocke's rules, kept by the game. A run lives in the save, in bytes the game never uses. */
struct Run {
    u32 magic;
    u8 areas[16];               /* a bit for each place of the map that gave its one encounter */
    u16 lost;
    u8 over, told;              /* the run ended; and the player was told */
};
enum { RUN = 0x3A94, CAUGHT = 0x35E0, MAGIC = 0x315A554E, FIRST_SECTION = 0x58, SECTIONS = 128 };        /* "NUZ1" */

struct Memory {
    u32 held;
    u8 playing;                 /* the recap a save opens with is over */
    u8 asked, look;             /* the player was asked to start a run; the button was pressed */
    u8 refuse;                  /* why no ball can be thrown in this battle */
};
enum { OPEN, SPENT, FAMILY };

/* A Pokemon that fainted carries this where the game keeps nothing, so that no REVIVE brings it back; then BURIED, which
 * sends it back to the last box when someone takes it out. */
enum { DEAD = 0xDEAD, BURIED = 0xDEAF };
static u16 *grave_mark(u8 *mon) { return (u16 *)(mon + 0x1E); }

static struct Run *run(void) { return (struct Run *)(*game->save1 + RUN); }
static u32 running(void) { return run()->magic == MAGIC && !run()->over; }

static u32 owns_a_ball(void) {
    const u16 *slot = (const u16 *)(*game->save1 + 0x430);
    for (u32 i = 0; i < 13; i++) if (slot[i * 2]) return 1;
    return 0;
}

/* One catch an area --------------------------------------------------------------------------------------------------*/

static u32 section(void) { return (u32)game->map->section - FIRST_SECTION; }
static u32 spent(u32 place) { return place < SECTIONS && run()->areas[place / 8] >> (place & 7) & 1; }

/* A bit for each species caught or received since the run began, by National number: the Pokedex may know more. */
static u8 *caught_byte(u32 species, u32 *bit) {
    u32 number = game->dex_number(species);
    *bit = 1 << (number & 7);
    return *game->save1 + CAUGHT + (number < 408 ? number / 8 : 0);
}
static u32 caught(u32 species) { u32 bit; return *caught_byte(species, &bit) & bit; }
static void note(u32 species) { u32 bit; u8 *byte = caught_byte(species, &bit); *byte |= bit; }

HOOK(battle_caught) {
    if (!call->after && running()) note(game->get_mon_data(game->enemy_party, MON_SPECIES, 0));
}

/* Has the run seen `species` caught, or anything it becomes? */
static u32 caught_from(u32 species, u32 depth) {
    if (caught(species)) return 1;
    for (u32 i = 0; i < 5 && depth; i++) {
        const struct Evolution *to = &game->evolutions[species][i];
        if (to->method && caught_from(to->species, depth - 1)) return 1;
    }
    return 0;
}

static u32 family_is_caught(u32 species) {
    for (u32 again = 0; again < 2; again++)             /* down to the first of the family */
        for (u32 from = 1; from < 412; from++) {
            u32 i = 0;
            while (i < 5 && !(game->evolutions[from][i].method && game->evolutions[from][i].species == species)) i++;
            if (i < 5) { species = from; break; }
        }
    return caught_from(species, 2);
}

/* A battle in the wild: this is the area's encounter, whatever becomes of it. */
HOOK(start_wild_battle) {
    struct Memory *memory = STATE(struct Memory);
    u32 place = section();
    if (call->after || !running() || place >= SECTIONS || !owns_a_ball() || game->is_ghost()) return;
    if (option(shiny) && game->is_shiny(game->enemy_party)) return;
    if (spent(place)) memory->refuse = SPENT;
    else if (option(dupes) && family_is_caught(game->get_mon_data(game->enemy_party, MON_SPECIES, 0))) memory->refuse = FAMILY;
    else run()->areas[place / 8] |= 1 << (place & 7);
}

HOOK(use_ball) {
    u32 why = STATE(struct Memory)->refuse;
    if (call->after || call->done || !running() || !why) return;
    game->map_name(game->text_1, game->map->section, 0);
    game->bag_message(call->r[0], 2, why == SPENT ? _("{STR_VAR_1} has already\ngiven its POKéMON!{PAUSE_UNTIL_PRESS}")
                                                  : _("You had one of this family!\nThe next one may be new.{PAUSE_UNTIL_PRESS}"), game->bag_again);
    call->done = 1;
}

/* The keyboard comes at once, without the question. */
HOOK(battle_nickname) {
    if (call->after || call->done || !running() || !option(names) || game->battle_message[0]) return;
    game->battle_message[0] = 2;
    game->fast_fade(3);
    call->done = 1;
}

/* A faint is a death ------------------------------------------------------------------------------------------------ */

#define NOT_COUNTED (BATTLE_LINK | BATTLE_FIRST | BATTLE_TOWER | BATTLE_OLD_MAN | 0x90800)     /* and the Trainer Tower's */

static u32 is_someone(u32 place) { return of_party(place, MON_SPECIES) && !of_party(place, MON_EGG); }
static u32 is_dead(u32 place) { return *grave_mark(party_mon(place)) >= DEAD && *grave_mark(party_mon(place)) <= BURIED && is_someone(place); }

/* Every frame: someone at 0 HP is dead, before anything heals them. The HP of the party is in the clear. */
static void mark_the_dead(void) {
    if (in_battle() ? *game->battle_kind & NOT_COUNTED : !on_map()) return;
    for (u32 i = 0; i < *game->party_count && i < PARTY; i++) {
        u8 *mon = party_mon(i);
        if (!*(u16 *)(mon + 0x56) && *(u16 *)(mon + 0x58) && (mon[0x13] & 7) == 2 && *grave_mark(mon) != BURIED) *grave_mark(mon) = DEAD;
    }
}

/* Out of the party, into the last box with room. What it held goes back to the bag. */
static u32 bury(u32 place) {
    u8 *mon = party_mon(place);
    u32 item = of_party(place, MON_ITEM), none = 0;
    for (u32 box = 14; box--;)
        for (u32 at = 0; at < 30; at++) {
            if (game->get_mon_data(game->boxed_mon(box, at), MON_SPECIES, 0)) continue;
            if (item && (item < 121 || item > 132) && game->add_item(item, 1)) game->set_mon_data(mon, MON_ITEM, &none);
            game->get_mon_data(mon, MON_NICKNAME, game->text_1);
            if (*grave_mark(mon) != BURIED) run()->lost++;
            *grave_mark(mon) = BURIED;
            game->set_box_mon(box, at, mon);
            game->zero_mon(mon);
            game->compact_party();
            game->count_party();
            return 1;
        }
    return 0;
}

/* The whole party is gone: the run is over, and the game goes on without its rules. */
HOOK(white_out) {
    u32 dead = 0, alive = 0;
    if (call->after || !running()) return;
    for (u32 i = 0; i < PARTY; i++) if (is_someone(i)) is_dead(i) ? dead++ : alive++;
    if (alive || !dead) return;
    for (u32 i = 0; i < PARTY; i++) if (is_dead(i)) *grave_mark(party_mon(i)) = 0;
    run()->lost += dead;
    run()->over = 1;
    run()->told = 0;
}

/* Levels ------------------------------------------------------------------------------------------------------------ */

static u32 level_limit(void) {
    static const u8 limits[] = {14, 21, 24, 29, 43, 43, 47, 50, 63};        /* BROCK to GIOVANNI, then the CHAMPION */
    for (u32 i = 0; i < 8; i++) if (!game->flag_get(BADGES + i)) return limits[i];
    return game->flag_get(0x82C) ? 100 : limits[8];
}

/* In state 2 the command gives one of the party its EXP: pass over whoever is at the limit, as it does at level 100. */
HOOK(battle_exp) {
    u8 *battle = *game->battle_struct, *state = game->battle_scripting + 0x1C;
    if (call->after || call->done || !running() || !option(cap) || *state != 2 || *game->battle_busy) return;
    if (battle[0x10] >= PARTY || of_party(battle[0x10], MON_LEVEL) < level_limit()) return;
    battle[0x53] >>= 1;
    *state = 5;
    *game->battle_damage = 0;
    call->done = 1;
}

/* On the map -------------------------------------------------------------------------------------------------------- */

static void begin(void) {
    struct Run *new = run();
    if (*game->script_result != 1) return;
    for (u32 i = 0; i < sizeof(*new); i++) ((u8 *)new)[i] = 0;
    for (u32 i = 0; i < 51; i++) (*game->save1 + CAUGHT)[i] = 0;
    new->magic = MAGIC;
    for (u32 i = 0; i < PARTY; i++) if (is_someone(i)) *grave_mark(party_mon(i)) = 0;
    game->specials[SPECIAL_HEAL_PARTY]();
    game->string_copy(game->box_name(13), _("GRAVES"));
    game->sound(SOUND_SUCCESS);
}

static void status(void) {
    struct Run *now = run();
    if (!running()) {
        ask(_("Start a new NUZLOCKE?\nWhoever faints is gone for good."), begin);
        return;
    }
    game->map_name(game->text_1, game->map->section, 0);
    u8 *to = game->number_text(game->text_2, now->lost, 0, 3);
    if (option(cap)) game->number_text(game->string_copy(to, _("\nLevel limit: ")), level_limit(), 0, 3);
    say(section() < SECTIONS && spent(section()) ? _("{STR_VAR_1} has already\ngiven its POKéMON.\pLost so far: {STR_VAR_2}")
                                                 : _("{STR_VAR_1} still has\na POKéMON for you.\pLost so far: {STR_VAR_2}"));
}

HOOK(play_starts) { STATE(struct Memory)->playing = 1; }

/* The field takes the player's keys: the game's main thread, with nothing else going on. */
HOOK(field_input) {
    struct Memory *memory = STATE(struct Memory);
    if (call->after || call->done || !memory->playing || !is_free()) return;
    memory->refuse = OPEN;
    if (run()->magic != MAGIC && !memory->asked && *game->party_count) {
        memory->asked = 1;
        ask(_("Start a NUZLOCKE?\pOne catch in each area, and\nwhoever faints is gone for good."), begin);
    } else if (run()->magic == MAGIC && run()->over && !run()->told) {
        run()->told = 1;
        game->number_text(game->text_2, run()->lost, 0, 3);
        say(_("{PLAYER} is out of usable\nPOKéMON!\p{PLAYER}'s NUZLOCKE is over.\nLost along the way: {STR_VAR_2}"));
    } else if (memory->look) {
        memory->look = 0;
        status();
    } else {
        u32 dead = PARTY, alive = 0;
        if (!running()) return;
        if (option(set)) *(u16 *)(*game->save2 + 0x14) |= 0x200;
        for (u32 i = 0; i < PARTY; i++) {
            if (!is_someone(i)) continue;
            note(of_party(i, MON_SPECIES));
            if (!is_dead(i)) alive++;
            else if (dead == PARTY) dead = i;
        }
        if (dead == PARTY || !alive || !bury(dead)) return;
        say(_("{STR_VAR_1} is gone\nfor good…"));
    }
    call->done = call->result = 1;
}

void mod_frame(void) {
    struct Memory *memory = STATE(struct Memory);
    u32 held = keys_held(), pressed = held & ~memory->held, key = option(status) == 1 ? KEY_L : option(status) ? KEY_R : 0;
    memory->held = held;
    if ((in_battle() || on_map()) && running()) mark_the_dead();
    if (!key || !is_free()) return;
    take_keys(key);
    if (pressed & key) memory->look = 1;
}
