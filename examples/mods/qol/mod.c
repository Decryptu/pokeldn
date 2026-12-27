#include "pokeldn.h"

/* What later games made easier. Each part is one option of mod.toml and stands on its own. */
struct Memory {
    u32 held;                                   /* the keys of the last frame */
    void (*menu_opens)(void), (*menu)(void);    /* what runs the battle menu: while it opens, then while it waits */
    u8 battler, page, teaching, caught, sent;
    u16 repel, exp;
    u16 chain, chain_species, met;              /* met: the wild Pokemon whose battle is on */
    u8 script[8];                               /* the battle's script, for the EXP of a catch */
};

enum { POISONED = 0x88, REPEL_STEPS = 0x4020, RUNNING_SHOES = 0x82F };

/* On the map ------------------------------------------------------------------------------------------------------- */

HOOK(play_starts) {
    if (call->after && option(run)) game->flag_set(RUNNING_SHOES);
}

HOOK(running_disallowed) {
    if (call->after && option(run) && (u8)call->r[0] != 0x0A) call->result = 0;     /* 0x0A: a tile nobody runs on */
}

/* The moves of HM01 to HM07, and each one's place in the party menu's own list, which is also its badge's. */
static const u8 hm_moves[] = {15, 19, 57, 70, 148, 249, 127};
static const u8 hm_places[] = {1, 2, 4, 3, 0, 5, 6};

static u32 knows(u32 place, u32 move) {
    for (u32 i = 0; i < 4; i++) if (of_party(place, MON_MOVE1 + i) == move) return 1;
    return 0;
}

/* Who does the job of HM `hm`: who knows it, else who could learn it, else the first that is no egg. 6: nobody. */
static u32 who(u32 hm) {
    u32 best = PARTY, rank = 0;
    if (!game->has_item(339 + hm, 1)) return PARTY;
    for (u32 i = 0; i < PARTY; i++) {
        if (!of_party(i, MON_SPECIES) || of_party(i, MON_EGG)) continue;
        u32 this = knows(i, hm_moves[hm]) ? 3 : game->can_learn_machine(party_mon(i), 50 + hm) ? 2 : 1;
        if (this > rank) best = i, rank = this;
    }
    return best;
}

HOOK(check_party_move) {
    if (!call->after || !option(hms) || *game->script_result != PARTY) return;
    const u8 *asked = *(const u8 **)(call->r[0] + 8) - 2;       /* the script, past the move it asks for */
    for (u32 hm = 0; hm < 7; hm++) {
        if (hm_moves[hm] != (asked[0] | asked[1] << 8)) continue;
        u32 place = who(hm);
        if (place == PARTY) return;
        *game->script_result = place;
        *game->script_var_4 = of_party(place, MON_SPECIES);
    }
}

HOOK(party_has_surf) {
    if (call->after && option(hms) && !(game->avatar->flags & 8)) call->result |= who(2) != PARTY;
}

/* FLY and FLASH are used from the party: put them in the menu of whoever would do it, where they can be used. */
HOOK(party_actions) {
    if (!call->after || !option(hms)) return;
    u8 *menu = *game->party_menu_inside, *actions = menu + 0x0F, *count = menu + 0x17;
    u32 place = (u8)call->r[1], kind = game->map->kind;
    for (u32 hm = 1; hm < 5; hm += 3) {
        u32 usable = hm == 1 ? kind == 1 || kind == 2 || kind == 3 || kind == 6 : *(const u8 *)(*game->save1 + 0x30);
        if (!usable || *count >= 8 || !game->flag_get(BADGES + hm_places[hm]) || who(hm) != place || knows(place, hm_moves[hm])) continue;
        for (u32 i = (*count)++; i > 1; i--) actions[i] = actions[i - 1];
        actions[1] = 0x12 + hm_places[hm];
    }
}

static u32 repel_left(void) {
    static const u16 kinds[] = {86, 83, 84};
    u32 last = STATE(struct Memory)->repel;
    if (last && game->has_item(last, 1)) return last;
    for (u32 i = 0; i < 3; i++) if (game->has_item(kinds[i], 1)) return kinds[i];
    return 0;
}

static void repel_again(void) {
    u32 item = repel_left();
    if (*game->script_result != 1 || !item) return;
    game->remove_item(item, 1);
    game->var_set(REPEL_STEPS, item == 86 ? 100 : item == 83 ? 200 : 250);
    game->sound(41);
}

HOOK(repel_step) {
    if (!call->after || !call->result || !option(repel)) return;
    u32 item = repel_left();
    if (!item) return;
    game->item_name(item, game->text_1);
    ask(_("REPEL's effect wore off…\pUse another {STR_VAR_1}?"), repel_again);
}

/* A Pokemon at its last HP keeps it, and the poison is over. */
HOOK(poison_step) {
    u32 healthy = 0;
    if (call->after || !option(poison)) return;
    for (u32 i = 0; i < PARTY; i++) {
        if (of_party(i, MON_SPECIES) && of_party(i, MON_STATUS) & POISONED && of_party(i, MON_HP) <= 1)
            game->set_mon_data(party_mon(i), MON_STATUS, &healthy);
    }
}

/* The game prints one letter a frame at best: print on until it waits for something. */
HOOK(render_text) {
    u8 *printer = (u8 *)call->r[0];
    const u8 **next = (const u8 **)printer;
    u32 result, printed = 0;
    if (call->after || call->done || !option(text)) return;
    do {
        const u8 *here = *next;
        printer[0x1E] = 0;
        result = call->original(printer);
        if (result == 1 && printed) *next = here;       /* the end comes next time: these letters are shown first */
        if (!result) printed++;
    } while ((!result || result == 2) && printed < 200);
    call->result = printed ? 0 : result;
    call->done = 1;
}

/* A catch adds 2 to the chain and a win 1; another species starts again, and one that flees ends it. */
static void count_battle(void) {
    struct Memory *memory = STATE(struct Memory);
    u32 outcome = *game->battle_outcome, more = outcome == 7 ? 2 : outcome == 1;
    if (!memory->met || !outcome) return;
    if (outcome == 6) memory->chain = 0;
    if (more) {
        if (memory->met != memory->chain_species) memory->chain = 0;
        memory->chain_species = memory->met;
        if (memory->chain < 999) memory->chain += more;
    }
    memory->met = 0;
}

HOOK(start_wild_battle) {
    if (call->after || !option(chain)) return;
    STATE(struct Memory)->met = game->get_mon_data(game->enemy_party, MON_SPECIES, 0);
    *game->battle_outcome = 0;
}

static u32 next(u32 seed) { return seed * 0x41C64E6D + 0x6073; }

/* From 1 in 1024 to 1 in 64 at a chain of 30. The Pokemon is made again from a number of the game's own generator that
 * gives a shiny one, so its IVs belong to its personality. An UNOWN's letter is in its personality: left alone. */
HOOK(generate_wild) {
    struct Memory *memory = STATE(struct Memory);
    const u16 *id = (const u16 *)(*game->save2 + 10), *mon = (const u16 *)game->enemy_party;
    if (!call->after || !option(chain)) return;
    u32 species = game->get_mon_data(game->enemy_party, MON_SPECIES, 0), ids = id[0] ^ id[1], value = ids ^ mon[0] ^ mon[1];
    u32 chain = species == memory->chain_species ? memory->chain : 0;
    if (species == 201 || value < 8 || value >= 32 * ((chain < 30 ? chain : 30) + 2)) return;
    for (u32 tries = 0; tries < 4 && !game->is_shiny(game->enemy_party); tries++) {     /* a V-blank may take a number between */
        u32 seed = *game->rng, low = next(seed), high = next(low);
        while (((low ^ high) >> 16 ^ ids) >= 8) seed = low, low = high, high = next(high);
        *game->rng = seed;
        game->create_mon(game->enemy_party, species, call->r[1], 32, 0, 0, 0, 0);
    }
}

/* In battle -------------------------------------------------------------------------------------------------------- */

/* -> 40 times what the move does to `foe`: 40 is normal. */
static u32 matchup(u32 type, const struct BattleMon *foe) {
    u32 out = 40;
    if (type == 4 && foe->ability == 26) return 0;      /* GROUND on LEVITATE */
    for (const u8 *row = game->type_chart; row[0] != 0xFF; row += 3) {
        if (row[0] == 0xFE || row[0] != type) continue;
        if (row[1] == foe->type1) out = out * row[2] / 10;
        if (row[1] == foe->type2 && foe->type2 != foe->type1) out = out * row[2] / 10;
    }
    return out;
}

/* "TYPE/FIRE" becomes "×2/FIRE". */
HOOK(show_move_type) {
    u8 text[40], *to = text;
    if (!call->after || !option(matchup)) return;
    u32 me = *game->battler;
    const u16 *moves = (const u16 *)(game->battle_buffer + me * 0x200 + 4);
    const struct Move *move = &game->battle_moves[moves[game->move_cursor[me]]];
    const struct BattleMon *foe = &game->battle_mons[game->battle_mons[1].hp || !(*game->battle_kind & BATTLE_DOUBLE) ? 1 : 3];
    if (!move->power || move->effect == 135) return;    /* HIDDEN POWER has a type of its own */
    u32 out = matchup(move->type, foe);
    if (out == 40 || (move->power == 1 && out)) return;
    const u8 *mark = !out ? _("×0/") : out == 10 ? _("×0.25/") : out == 20 ? _("×0.5/") : out == 80 ? _("×2/") : _("×4/");
    while (*mark != 0xFF) *to++ = *mark++;
    const u8 *type = game->battle_shown_text;
    while (*type != 0xFC && *type != 0xFF) type++;
    while (*type != 0xFF && to < text + 39) *to++ = *type++;
    *to = 0xFF;
    game->battle_text(text, 8);
}

static u8 *put(u8 *to, const u8 *text) { return game->string_copy(to, text); }

/* One page a press: the stat changes of everyone out, three at a time, then the weather, then the menu's own words. */
static void show_page(void) {
    struct Memory *memory = STATE(struct Memory);
    static const u8 names[7][4] = {{0xBB, 0xCE, 0xC5}, {0xBE, 0xBF, 0xC0}, {0xCD, 0xCA, 0xBE}, {0xCD, 0xBB, 0xCE},
                                   {0xCD, 0xBE, 0xC0}, {0xBB, 0xBD, 0xBD}, {0xBF, 0xD0, 0xBB}};     /* ATK DEF SPD SAT SDF ACC EVA */
    u8 text[64], *to;
    u32 page = memory->page++, everyone = *game->battle_kind & BATTLE_DOUBLE ? 4 : 2;
    game->battle_controllers[memory->battler] = memory->menu;
    game->sound(SOUND_SELECT);
    for (u32 i = 0; i < everyone; i++) {
        const struct BattleMon *out = &game->battle_mons[i];
        u32 changed = 0, first = page * 3, shown = 0;
        if (!out->hp) continue;
        for (u32 s = 1; s < 8; s++) changed += out->stages[s] != 6;
        u32 pages = changed ? (changed + 2) / 3 : 1;
        if (page >= pages) { page -= pages; continue; }
        to = i & 1 ? put(text, _("Foe ")) : text;
        for (u32 c = 0; c < 10 && out->nickname[c] != 0xFF; c++) *to++ = out->nickname[c];
        *to++ = 0xFE;
        if (!changed) put(to, _("No stat change"));
        for (u32 s = 1, n = 0; s < 8; s++) {
            s32 by = out->stages[s] - 6;
            if (!by || n++ < first || shown == 3) continue;
            if (shown++) *to++ = 0;
            for (u32 c = 0; c < 3; c++) *to++ = names[s - 1][c];
            *to++ = by < 0 ? 0xAE : 0x2E;
            *to++ = 0xA1 + (by < 0 ? -by : by);
            *to = 0xFF;
        }
        game->battle_text(text, 1);
        return;
    }
    u32 weather = *game->battle_weather, turns = ((const u8 *)game->battle_weather)[0x2C];
    if (!page && weather & 0xFF) {
        to = put(text, weather & 7 ? _("Rain") : weather & 0x18 ? _("Sandstorm") : weather & 0x60 ? _("Strong sun") : _("Hail"));
        if (!(weather & 0x54) && turns) {               /* what an ability or the map brought never ends */
            *to++ = 0xFE;
            to = game->number_text(to, turns, 0, 1);
            put(to, turns > 1 ? _(" turns left") : _(" turn left"));
        }
        game->battle_text(text, 1);
        return;
    }
    memory->page = 0;
    game->battle_text(game->battle_shown_text, 1);
}

HOOK(choose_action) {
    struct Memory *memory = STATE(struct Memory);
    if (!call->after) return;
    memory->battler = *game->battler;
    memory->menu_opens = game->battle_controllers[memory->battler];
    memory->menu = 0;
    memory->page = 0;
}

static void battle_menu(u32 pressed) {
    struct Memory *memory = STATE(struct Memory);
    if (!memory->menu_opens || !option(stats)) return;
    void (**controller)(void) = &game->battle_controllers[memory->battler];
    if (!memory->menu && *controller != memory->menu_opens) memory->menu = *controller;
    /* Text is drawn by the game's main thread: it finds show_page where the menu was, which puts the menu back. */
    if (memory->menu && *controller == memory->menu && pressed & KEY_SELECT) *controller = show_page;
}

/* EXP is worked out in state 1 of the command, then given to one of the party after the other from state 2. */
HOOK(battle_exp) {
    static const u8 rates[] = {2, 4, 6, 8, 16};
    struct Memory *memory = STATE(struct Memory);
    u32 rate = rates[option(rate)], everyone = option(party), state = game->battle_scripting[0x1C];
    u8 *battle = *game->battle_struct;
    u16 *exp = (u16 *)(battle + 0x50);
    if (call->after || call->done || (rate == 4 && !everyone)) return;
    if (state == 1) {
        u32 busy = *game->battle_busy, able = 0;
        *game->battle_busy = 1;                         /* state 1 runs into 2, which now waits for us */
        call->original(call->r[0], call->r[1], call->r[2]);
        *game->battle_busy = busy;
        call->done = 1;
        *exp = *exp * rate / 4;
        *game->shared_exp = *game->shared_exp * rate / 4;
        if (!*exp) *exp = 1;
        memory->exp = *exp;
        memory->sent = battle[0x53];
        for (u32 i = 0; i < PARTY; i++)
            if (of_party(i, MON_SPECIES) && !of_party(i, MON_EGG) && of_party(i, MON_HP)) able |= 1 << i;
        if (everyone) battle[0x53] |= able;
    } else if (state == 2 && everyone && !*game->battle_busy) {
        u32 share = memory->sent >> battle[0x10] & 1 || everyone == 2 ? memory->exp : memory->exp / 2;
        *exp = share ? share : 1;
    }
}

/* Before the Pokedex: a battle script of ours gives the EXP, and comes back to this same command. */
HOOK(battle_caught) {
    struct Memory *memory = STATE(struct Memory);
    if (call->after || call->done || !option(catch)) return;
    if (memory->caught) { memory->caught = 0; return; }
    u32 back = (u32)*game->battle_script;
    const u8 script[8] = {0x23, 0, 0x28, back, back >> 8, back >> 16, back >> 24, 0};
    for (u32 i = 0; i < 8; i++) memory->script[i] = script[i];
    memory->caught = 1;
    game->battle_scripting[0x1C] = 0;
    (*game->battle_struct)[0x12] = 1;                   /* the tune of a won battle would cover the one of a catch */
    *game->battle_script = memory->script;
    call->done = 1;
}

/* Pokemon ---------------------------------------------------------------------------------------------------------- */

HOOK(learned_move) { STATE(struct Memory)->teaching = !call->after; }

HOOK(remove_bag_item) {
    struct Memory *memory = STATE(struct Memory);
    u32 item = (u16)call->r[0];
    if (call->after || call->done) return;
    if (item == 83 || item == 84 || item == 86) memory->repel = item;
    if (memory->teaching && item >= 289 && item < 339 && option(tms)) call->done = call->result = 1;
}

/* A trade's evolutions on a level up, from level 36 when no item is asked; EEVEE's two that need a clock with a stone. */
HOOK(evolution_target) {
    u8 *who = (u8 *)call->r[0];
    if (!call->after || call->result || (u8)call->r[1] || !option(evolve)) return;
    u32 species = game->get_mon_data(who, MON_SPECIES, 0), item = game->get_mon_data(who, MON_ITEM, 0);
    if (item == 195) return;                            /* EVERSTONE */
    for (u32 i = 0; i < 5; i++) {
        const struct Evolution *to = &game->evolutions[species][i];
        u32 friends = game->get_mon_data(who, MON_FRIENDSHIP, 0) >= 220;
        if ((to->method == 5 && game->get_mon_data(who, MON_LEVEL, 0) >= 36) || (to->method == 6 && to->param == item)
            || (to->method == 2 && friends && item == 93) || (to->method == 3 && friends && item == 94)) {
            if (to->species <= 151 || game->national_dex()) call->result = to->species;
        }
    }
}

/* Every frame ------------------------------------------------------------------------------------------------------ */

void mod_frame(void) {
    struct Memory *memory = STATE(struct Memory);
    u32 held = keys_held(), pressed = held & ~memory->held, pc = option(pc) == 1 ? KEY_R : option(pc) ? KEY_L : 0;
    memory->held = held;
    count_battle();
    if (in_battle()) battle_menu(pressed);
    else memory->menu_opens = 0;
    if (!is_free()) return;
    if (option(chain)) {
        u32 key = pc == KEY_L ? KEY_R : KEY_L;
        take_keys(key);
        if (pressed & key) {
            game->species_text(game->text_1, memory->chain_species);
            game->number_text(game->text_2, memory->chain, 0, 3);
            say(memory->chain ? _("{STR_VAR_1} chain: {STR_VAR_2}!") : _("No chain yet."));
            return;
        }
    }
    if (!pc) return;
    take_keys(pc);
    if (pressed & pc && *game->party_count) {
        game->sound(2);
        open_and_wait(game->open_storage);
    }
}
