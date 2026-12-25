#include "pokeldn.h"

/* Every choice comes from the seed, what is chosen and where: nothing is remembered, and nothing is left to chance.
 * What the game reads everywhere (stats, types, moves, evolutions) is changed in ROM, with the original beside this mod's
 * code; the rest is swapped as the game asks for it. */
struct Memory {
    u32 stamp;                  /* the choices the ROM was last seen to hold */
    u16 shop[24];
};

enum { STATS = 1, TYPES, MOVESET, EVOLVE, POWER, ACCURACY, MOVE_TYPE, WILD, STARTER, GIFT, TRADE, WANTED, TRAINER, ITEM, HIDDEN, SHOP };
enum { UNOWN = 201, SPECIES_COUNT = 412, MOVE_COUNT = 355, STRUGGLE = 165 };

/* Drawing ----------------------------------------------------------------------------------------------------------- */

static u32 mix(u32 h) {
    h ^= h >> 16; h *= 0x7FEB352D;
    h ^= h >> 15; h *= 0x846CA68B;
    return h ^ h >> 16;
}
static u32 draw(u32 kind, u32 what, u32 again) {
    return mix(mix(option(seed) * 0x9E3779B1 + kind) + what * 0x85EBCA6B + again * 0xC2B2AE35);
}
static u32 below(u32 count, u32 kind, u32 what, u32 again) { return (draw(kind, what, again) >> 16) * count >> 16; }

static u32 total(u32 species) {
    const struct SpeciesInfo *s = &game->species_info[species];
    return s->hp + s->attack + s->defense + s->speed + s->sp_attack + s->sp_defense;
}
static u32 is_legendary(u32 s) {
    return (s >= 144 && s <= 146) || s == 150 || s == 151 || (s >= 243 && s <= 245) || (s >= 249 && s <= 251) || (s >= 401 && s <= 410);
}
static u32 any_species(u32 count, u32 kind, u32 what, u32 again) {
    u32 s = 1 + below(count, kind, what, again);
    return s > 251 ? s + 25 : s;                /* the game has 25 empty places after CELEBI */
}

/* Someone about as strong as `species`: the longer it takes, the less it matters. A legendary stands for a legendary. */
static u32 in_place_of(u32 species, u32 kind, u32 what) {
    u32 count = option(pool) ? 386 : 151, legendary = is_legendary(species), strength = total(species);
    for (u32 n = 0; n < 400; n++) {
        u32 s = any_species(count, kind, what, n);
        s32 apart = total(s) - strength;
        if (s == UNOWN || s == species || is_legendary(s) != legendary) continue;
        if (legendary || (apart < 0 ? -apart : apart) <= 24 + n * 4) return s;
    }
    return species;
}

/* The three of Oak's table: 0 for BULBASAUR's place, 1 CHARMANDER's, 2 SQUIRTLE's. They can evolve, and all differ. */
static u32 starter(u32 which) {
    u32 chosen[3];
    for (u32 i = 0; i <= which; i++)
        for (u32 n = 0;; n++) {
            u32 s = any_species(option(pool) ? 386 : 151, STARTER, i, n);
            if (!game->evolutions[s][0].method || total(s) > 340 || total(s) < 240) continue;
            if ((i && s == chosen[0]) || (i > 1 && s == chosen[1])) continue;
            chosen[i] = s;
            break;
        }
    return chosen[which];
}
static u32 is_starter(u32 species) { return species == 1 || species == 4 || species == 7; }

/* The tables in ROM ------------------------------------------------------------------------------------------------- */

struct Kept { u32 magic, stamp; };              /* then the four tables as the cartridge has them */
enum { KEPT = 0x8000, KEPT_TABLES = 0x8100, KEPT_MAGIC = 0x52444E52 };

static u8 *beside(u32 offset) {
    u32 at = (u32)&mod_slot;
    __asm__("" : "+r"(at));                     /* past the code: not an address the kit may move */
    return (u8 *)(at + offset);
}

struct Table { const void *at; u32 size; };
static void tables(struct Table *t) {
    t[0].at = game->species_info, t[0].size = SPECIES_COUNT * sizeof(struct SpeciesInfo);
    t[1].at = game->battle_moves, t[1].size = MOVE_COUNT * sizeof(struct Move);
    t[2].at = game->evolutions, t[2].size = SPECIES_COUNT * 5 * sizeof(struct Evolution);
    t[3].at = game->learnsets[1], t[3].size = (u32)game->evolutions - (u32)game->learnsets[1];
}

static void put_back(void) {
    struct Kept *kept = (struct Kept *)beside(KEPT), none = {0, 0};
    const u8 *from = beside(KEPT_TABLES);
    struct Table t[4];
    if (kept->magic != KEPT_MAGIC) return;
    tables(t);
    for (u32 i = 0; i < 4; i++) {
        game->rom_write(t[i].at, from, t[i].size);
        from += t[i].size;
    }
    game->rom_write(kept, &none, sizeof(none));
}

static void keep(u32 stamp) {
    struct Kept kept = {KEPT_MAGIC, stamp};
    u8 *to = beside(KEPT_TABLES);
    struct Table t[4];
    tables(t);
    for (u32 i = 0; i < 4; i++) {
        game->rom_write(to, t[i].at, t[i].size);
        to += t[i].size;
    }
    game->rom_write(beside(KEPT), &kept, sizeof(kept));
}

static u32 any_type(u32 kind, u32 what, u32 again) {
    u32 type = below(17, kind, what, again);
    return type >= 9 ? type + 1 : type;         /* 9 is "???" */
}

/* A whole family changes the same way: evolving is no surprise. */
static void change_species(void) {
    u16 parent[SPECIES_COUNT];
    struct SpeciesInfo some[8];
    for (u32 s = 0; s < SPECIES_COUNT; s++) parent[s] = 0;
    for (u32 s = 1; s < SPECIES_COUNT; s++)
        for (u32 i = 0; i < 5; i++) if (game->evolutions[s][i].method) parent[game->evolutions[s][i].species] = s;
    for (u32 s = 0; s < SPECIES_COUNT; s++) {
        struct SpeciesInfo *new = &some[s & 7];
        u32 first = s;
        while (parent[first]) first = parent[first];
        *new = game->species_info[s];
        if (option(stats)) {
            u8 *stats = &new->hp;
            for (u32 i = 5; i; i--) {
                u32 j = below(i + 1, STATS, first, i), kept = stats[i];
                stats[i] = stats[j];
                stats[j] = kept;
            }
        }
        if (option(types) && s) {
            new->types[0] = new->types[1] = any_type(TYPES, first, 0);
            if (draw(TYPES, first, 1) >> 31) new->types[1] = any_type(TYPES, first, 2);
        }
        if ((s & 7) == 7) game->rom_write(&game->species_info[s - 7], some, sizeof(some));
        else if (s == SPECIES_COUNT - 1) game->rom_write(&game->species_info[s & ~7], some, ((s & 7) + 1) * sizeof(some[0]));
    }
}

/* Some other move that hits as moves do: those of a fixed damage stay as they are. */
static const struct Move *other_move(u32 kind, u32 move) {
    const struct Move *original = (const struct Move *)(beside(KEPT_TABLES) + SPECIES_COUNT * sizeof(struct SpeciesInfo));
    for (u32 n = 0;; n++) {
        const struct Move *other = &original[1 + below(MOVE_COUNT - 1, kind, move, n)];
        if (other->power > 1 && other != &original[STRUGGLE]) return other;
    }
}

static void change_moves(void) {
    struct Move some[16];
    for (u32 m = 0; m < MOVE_COUNT; m++) {
        struct Move *new = &some[m & 15];
        *new = game->battle_moves[m];
        if (new->power > 1 && m != STRUGGLE) {
            new->power = other_move(POWER, m)->power;
            new->accuracy = other_move(ACCURACY, m)->accuracy;
            new->type = any_type(MOVE_TYPE, m, 0);
        }
        if ((m & 15) == 15 || m == MOVE_COUNT - 1) game->rom_write(&game->battle_moves[m & ~15], some, ((m & 15) + 1) * sizeof(some[0]));
    }
}

/* The lists follow each other, each ended by 0xFFFF: what is learned first is a move that hurts, and is not too strong. */
static void change_movesets(void) {
    const u16 *from = game->learnsets[1], *end = (const u16 *)game->evolutions;
    u16 some[128], used[32];
    u32 list = 0, place = 0, held = 0;
    for (; from < end; from++) {
        u32 entry = *from, move = entry & 0x1FF;
        if (entry == 0xFFFF) list++, place = 0;
        else if (move) {
            u32 early = !place || entry >> 9 <= 5;
            for (u32 n = 0;; n++) {
                const struct Move *new = &game->battle_moves[move = 1 + below(MOVE_COUNT - 1, MOVESET, list << 5 | place, n)];
                u32 i = 0;
                while (i < place && used[i] != move) i++;
                if (i < place || move == STRUGGLE) continue;
                if (!early || (new->power > 1 && new->power <= 60 && (new->accuracy >= 80 || !new->accuracy))) break;
            }
            if (place < 31) used[place++] = move;
            entry = (entry & 0xFE00) | move;
        }
        some[held++] = entry;
        if (held == 128 || from + 1 == end) game->rom_write(from + 1 - held, some, held * 2), held = 0;
    }
}

/* Into anything stronger from Kanto: the game refuses the others before the National Pokedex. */
static void change_evolutions(void) {
    struct Evolution some[5];
    for (u32 s = 1; s < SPECIES_COUNT; s++) {
        u32 strength = total(s), changed = 0;
        for (u32 i = 0; i < 5; i++) {
            struct Evolution *new = &some[i];
            *new = game->evolutions[s][i];
            if (!new->method || new->method == 14) continue;            /* 14: SHEDINJA comes beside another */
            for (u32 n = 0; n < 200; n++) {
                u32 to = 1 + below(151, EVOLVE, s * 8 + i, n);
                if (is_legendary(to) || total(to) <= strength || total(to) > strength + 160 + n * 4) continue;
                new->species = to;
                break;
            }
            if (new->method == 2 || new->method == 3) new->method = 1;  /* no clock in this game: friendship alone */
            if (new->method == 5 || new->method == 6 || new->method == 15) new->method = 4, new->param = 36;
            changed = 1;
        }
        if (changed) game->rom_write(&game->evolutions[s], some, sizeof(some));
    }
}

static void prepare(void) {
    struct Memory *memory = STATE(struct Memory);
    const struct Kept *kept = (const struct Kept *)beside(KEPT);
    u32 which = option(stats) | option(types) << 1 | option(moves) << 2 | option(movesets) << 3 | option(evolutions) << 4;
    u32 stamp = 0x80000000 | option(seed) << 8 | which;
    if (memory->stamp == stamp) return;
    memory->stamp = stamp;
    if (kept->magic == KEPT_MAGIC && kept->stamp == stamp) return;
    put_back();
    if (!which) return;
    keep(stamp);
    if (which & 3) change_species();            /* first: it goes by the families as they were */
    if (option(moves)) change_moves();
    if (option(movesets)) change_movesets();
    if (option(evolutions)) change_evolutions();
}

/* MOM was told to turn the mod off, or on. */
void mod_talk(u32 yes) {
    if (!yes) put_back();
    STATE(struct Memory)->stamp = 0;
}

HOOK(field_input) { if (!call->after) prepare(); }

/* Who is met -------------------------------------------------------------------------------------------------------- */

static u32 here(void) { const u8 *save = *game->save1; return save[4] << 8 | save[5]; }       /* the map */

static u32 wild_one(u32 species, u32 section) { return species == UNOWN ? species : in_place_of(species, WILD, section << 9 | species); }

HOOK(generate_wild) {
    if (!call->after && option(wild)) call->r[0] = wild_one((u16)call->r[0], game->map->section);
}

/* The ones a script gives or sets against the player; MAROWAK's ghost stays, its story is about it. */
static u32 given(u32 species) {
    static const u8 some[] = {35, 63, 97, 101, 106, 107, 123, 127, 129, 131, 133, 137, 138, 140, 142, 143, 144,
                              145, 146, 147, 150, 249, 250};
    if (is_starter(species)) return option(starters) ? starter(species / 3) : species;
    for (u32 i = 0; option(gifts) && i < sizeof(some); i++) if (some[i] == species) return in_place_of(species, GIFT, species);
    if (option(gifts) && species == 410) return in_place_of(species, GIFT, species);    /* DEOXYS */
    return species;
}

HOOK(script_give_mon) { if (!call->after) call->r[0] = given((u16)call->r[0]); }
HOOK(scripted_wild) { if (!call->after) call->r[0] = given((u16)call->r[0]); }

/* A command that names a species, written there or in a temporary variable: run it on a copy that names the other. */
static void rename(struct Call *call, u32 at, u32 size) {
    const u8 **script = (const u8 **)(call->r[0] + 8), *here = *script;
    u8 copy[4];
    u32 species = here[at] | here[at + 1] << 8, now;
    if (call->after || call->done || species >= 0x4010) return;
    if (species >= 0x4000) species = game->var_get(species);
    now = given(species);
    if (now == species) return;
    for (u32 i = 0; i < size; i++) copy[i] = here[i];
    copy[at] = now, copy[at + 1] = now >> 8;
    *script = copy;
    call->result = call->original(call->r[0]);
    *script = here + size;
    call->done = 1;
}
HOOK(script_mon_pic) { rename(call, 0, 4); }
HOOK(script_species_name) { rename(call, 1, 3); }
HOOK(script_cry) { rename(call, 0, 4); }

/* OAK names the starter in his own words: ask without them. */
HOOK(field_message) {
    u32 species = game->var_get(0x4002);
    if (call->after || !option(starters) || *game->party_count || !is_starter(species)) return;
    const u8 *text = (const u8 *)call->r[0], *name = game->species_names + species * (game->cartridge >> 24 == 'J' ? 6 : 11);
    for (; *text != 0xFF; text++) {
        u32 i = 0;
        while (name[i] != 0xFF && text[i] == name[i]) i++;
        if (name[i] != 0xFF) continue;
        game->species_text(game->text_1, starter(species / 3));
        call->r[0] = (u32)_("So, {PLAYER}, you want to go\nwith {STR_VAR_1}?");
        return;
    }
}

/* Teams keep their levels, and the rival the starter he took, as far as it has evolved. */
HOOK(trainer_party) {
    enum { NOT_ITS_OWN = BATTLE_LINK | BATTLE_TOWER | 0x80800 };
    if (!call->after || !option(trainers) || !(*game->battle_kind & BATTLE_TRAINER) || *game->battle_kind & NOT_ITS_OWN) return;
    u32 trainer = (u16)call->r[1], class = game->trainers[trainer * (game->cartridge >> 24 == 'J' ? 32 : 40) + 1];
    for (u32 i = 0; i < PARTY; i++) {
        u8 *mon = (u8 *)call->r[0] + i * 100;
        u32 species = game->get_mon_data(mon, MON_SPECIES, 0), item = game->get_mon_data(mon, MON_ITEM, 0), new;
        if (!species) continue;
        if (species < 10 && (class == 81 || class == 89 || class == 90)) {
            if (!option(starters)) continue;
            new = starter((species - 1) / 3);
            for (u32 stage = (species - 1) % 3; stage && game->evolutions[new][0].method; stage--) new = game->evolutions[new][0].species;
        } else new = in_place_of(species, TRAINER, trainer * 8 + i);
        game->create_mon(mon, new, game->mon_level(mon), game->get_mon_data(mon, 39, 0), 1, *(u32 *)mon, 2, 0);
        if (item) game->set_mon_data(mon, MON_ITEM, &item);
    }
}

/* Trades keep the name and the trainer of the one that comes. What is asked for lives on some route. */
static u32 offered(u32 trade) {
    return *(const u16 *)(game->trades + trade * 60 + 12);
}

HOOK(trade_mon) {
    u8 fresh[100], *mon = game->enemy_party;
    u32 trade = (u8)call->r[1], value;
    if (!call->after || !option(trades)) return;
    game->create_mon(fresh, in_place_of(offered(trade), TRADE, trade), game->mon_level(mon), 0, 1, *(u32 *)mon, 1, *(u32 *)(mon + 4));
    static const u8 fields[] = {MON_SPECIES, MON_EXP, 13, 14, 15, 16, 17, 18, 19, 20};         /* the moves, and their PP */
    for (u32 i = 0; i < sizeof(fields); i++) {
        value = game->get_mon_data(fresh, fields[i], 0);
        game->set_mon_data(mon, fields[i], &value);
    }
    game->calculate_stats(mon);
}

HOOK(trade_info) {
    u32 trade = (u8)*game->script_var_4, maps = 0;
    if (!call->after || !option(trades)) return;
    while (game->wild_headers[maps].group != 0xFF) maps++;
    for (u32 n = 0;; n++) {
        const struct WildMap *map = &game->wild_headers[below(maps, WANTED, trade, n)];
        if (map->group != 3 || !map->land) continue;                    /* 3: towns and routes */
        u32 species = map->land->mons[draw(WANTED, trade, n) % 12].species;
        if (option(wild)) species = wild_one(species, game->map_header_of(map->group, map->num)->section);
        game->species_text(game->text_1, call->result = species);
        game->species_text(game->text_2, in_place_of(offered(trade), TRADE, trade));
        return;
    }
}

/* What is found ----------------------------------------------------------------------------------------------------- */

enum { ANYTHING, GOODS, MACHINES };             /* the last two have a price */

static u32 any_item(u32 kind, u32 what, u32 among) {
    static const u16 ranges[][2] = {{2, 4}, {6, 38}, {63, 71}, {73, 81}, {83, 86}, {93, 98}, {103, 104}, {106, 111}, {133, 174},
                                    {179, 225}, {289, 338}};
    u32 count = 0;
    for (u32 i = 0; i < 11; i++) count += ranges[i][1] - ranges[i][0] + 1;
    for (u32 n = 0;; n++) {
        u32 at = below(count, kind, what, n), i = 0;
        while (at > (u32)(ranges[i][1] - ranges[i][0])) at -= ranges[i][1] - ranges[i][0] + 1, i++;
        at += ranges[i][0];
        /* a berry is one time in four what it would be: there are many */
        if (at >= 133 && at <= 174 && draw(kind, what, n) & 3) continue;
        if (among == ANYTHING || (game->item_price(at) && (at >= 289) == (among == MACHINES))) return at;
    }
}

/* Nothing the game needs is moved: key items, HMs, and the MASTER BALL. */
static u32 can_change(u32 item) { return item > 1 && item < 339 && game->item_pocket(item) != 2; }

HOOK(script_call_std) {
    if (call->after || !option(items) || **(const u8 **)(call->r[0] + 8) > 1) return;           /* an item given, or found */
    u32 item = game->var_get(0x8000);
    if (can_change(item)) game->var_set(0x8000, any_item(ITEM, here() << 14 ^ game->var_get(0x800F) << 9 ^ item, ANYTHING));
}

HOOK(hidden_item) {
    if (call->after && option(items) && !(u8)call->r[1] && can_change((u16)call->result))
        call->result = any_item(HIDDEN, call->r[0], ANYTHING);
}

/* One TM on sale and the whole shop is drawn as a TM shop: those sell nothing else, and the others none. */
HOOK(mart) {
    struct Memory *memory = STATE(struct Memory);
    const u16 *sold = (const u16 *)call->r[0];
    u32 count = 0;
    if (call->after || !option(shops)) return;
    for (; sold[count] && count < 23; count++) {
        u32 item = sold[count], seen;
        if (item > 13 && !(item >= 19 && item <= 22) && can_change(item))
            for (u32 n = 0;; n++) {
                item = any_item(SHOP, here() << 12 ^ sold[0] << 6 ^ count ^ n << 26, sold[count] >= 289 ? MACHINES : GOODS);
                seen = 0;
                for (u32 i = 0; i < count; i++) seen |= memory->shop[i] == item;
                if (!seen) break;
            }
        memory->shop[count] = item;
    }
    memory->shop[count] = 0;
    call->r[0] = (u32)memory->shop;
}

void mod_frame(void) {}
