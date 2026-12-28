#include "pokeldn.h"

/* FRLG Archipelago 2.1 Resident Mod
 *
 * Bridges FireRed/LeafGreen directly to pokeldn's RFU/LDN host ("PKAP") while playing on the
 * overworld. Persistent state lives in SaveBlock2 + 0xE00 (unused filler_B20 on all 12 cartridges).
 * RFU buffers live in unclaimed top-of-EWRAM (0x0203FC80..0x0203FD7F).
 */

enum {
    AP_SAVE_OFF = 0xE00,
    AP_MAGIC = 0x31504150,          /* "PAP1" */

    CHILD_MAGIC = 0xA901,
    HOST_MAGIC = 0xA902,

    C_HELLO = 0x01,
    C_CHECK_PAGE = 0x02,
    C_ACK_ITEM = 0x03,
    C_DEATH = 0x04,
    C_GOAL = 0x05,
    C_TELEMETRY = 0x06,

    H_STATUS = 0x00,
    H_GIVE_ITEM = 0x01,
    H_ITEM_TEXT = 0x02,
    H_DEATH_LINK = 0x03,
    H_TOAST = 0x04,

    KIND_BAG_ITEM = 1,
    KIND_BADGE = 2,
    KIND_MONEY = 3,
    KIND_POKEMON = 4,
    KIND_TRAP = 5,
    KIND_KEY_FLAG = 6,
    KIND_HEAL = 7,

    TRAP_POISON = 1,
    TRAP_PARALYZE = 2,
    TRAP_TAX = 3,
    TRAP_BURN = 4,
    TRAP_SLEEP = 5,
    TRAP_FREEZE = 6,

    RFU_OFF = 0,
    RFU_INIT = 1,
    RFU_SCAN = 2,
    RFU_CONNECT = 3,
    RFU_LINKED = 4,

    TYPE_UNI = 0x10,
    MODE_CHILD = 0,
    /* Verified from LinkManagerCB_Child (0x080FEEF8 on BPRF) & rfu_LMAN_CHILD_checkSendChildName2 */
    LMAN_MSG_INITIALIZE_COMPLETED = 0x00,
    LMAN_MSG_PARENT_FOUND = 0x20,
    LMAN_MSG_SEARCH_PARENT_FAIL = 0x22,
    LMAN_MSG_CONNECT_PARENT_FAIL = 0x23,
    LMAN_MSG_CHILD_NAME_SENT = 0x24,
    LMAN_MSG_CHILD_NAME_FAIL = 0x25,
    LMAN_MSG_LINK_LOSS = 0x30,
    LMAN_MSG_RECOVERY_FAIL = 0x33,

    /* H_STATUS byte 3 bitfield:
     *   bit 0:    AP server connected
     *   bits 1-2: goal mode (0=champion, 1=eight_badges, 2=pokedex_50, 3=mewtwo)
     *   bit 3:    goal completed on host
     */
    HSTATUS_CONNECTED = 0x01,
    HSTATUS_GOAL_SHIFT = 1,
    HSTATUS_GOAL_MASK = 0x03,
    HSTATUS_GOAL_DONE = 0x08,
};

struct ApSave {
    u32 magic;
    u32 seed_hash;
    u16 recv_idx;
    u8 death_seq;
    u8 my_death_seq;
    u8 item_checks;
    u8 hidden_checks;
    u8 goal_sent;
    u8 flags;
    u8 checked[32];                 /* 256 location check bits */
};

/* Unclaimed EWRAM above all game symbols (docs/frlg_rom.md: 0x0203FC00..0x02040000) */
struct ApBuffers {
    u8 rx[72];                      /* 70-byte parent UNI receive buffer */
    u8 tx[16];                      /* 14-byte child UNI transmit buffer */
    u8 label[32];                   /* 30-byte FRLG-charmap item notification label */
    u8 label_mask;                  /* bitmask of received text chunks (0..2) */
    u8 pad[3];
};
#define BUF ((volatile struct ApBuffers *)0x0203FC80)

struct Memory {
    u32 held;
    u8 rfu_state;
    u8 ap_connected;
    u8 lman_event;
    u8 tx_seq;
    u8 tx_phase;
    u8 want_ack;
    u8 want_death;
    u8 want_goal;
    u16 host_recv;
    u16 host_checked;
    u16 cooldown;
    u16 poll_timer;
    u16 scan_timer;
    u16 connect_pid;
    u16 pending_idx;
    u8 pending_kind;
    u8 pending_ready;
    u16 pending_id;
    u16 pending_param;
    u8 pending_death_seq;
    u8 notified_connect;
    u8 notified_goal;
    u8 goal_mode;
    u8 teaching;
    u8 check_chime;
    u8 dex_caught;
    u8 badges_mask;
    u8 toast_seq;
    u8 pending_toast_seq;
};

/* Save helpers -------------------------------------------------------------------------------- */

static struct ApSave *ap_save(void) {
    struct ApSave *s = (struct ApSave *)(*game->save2 + AP_SAVE_OFF);
    if (s->magic != AP_MAGIC) {
        u8 *p = (u8 *)s;
        for (u32 i = 0; i < sizeof(*s); i++) p[i] = 0;
        s->magic = AP_MAGIC;
    }
    return s;
}

static u32 mark_check(struct ApSave *s, u32 bit) {
    if (bit >= 256) return 0;
    u8 mask = (u8)(1u << (bit & 7));
    if (s->checked[bit >> 3] & mask) return 0;
    s->checked[bit >> 3] |= mask;
    return 1;
}

static u32 count_checks(const struct ApSave *s) {
    u32 n = 0;
    for (u32 i = 0; i < 32; i++) {
        u8 b = s->checked[i];
        while (b) { n += b & 1; b >>= 1; }
    }
    return n;
}

/* RFU Link Manager callbacks ------------------------------------------------------------------ */

static const u16 AP_SERIALS[3] = { 0x0002, 0x7F7D, 0xFFFF };  /* FRLG + Wonder Distributor */

static void ap_lman_cb(u8 msg, u8 param) {
    struct Memory *m = STATE(struct Memory);
    (void)param;
    m->lman_event = msg;
    if (msg == LMAN_MSG_INITIALIZE_COMPLETED && m->rfu_state == RFU_INIT) {
        m->rfu_state = RFU_SCAN;
        game->rfu->lman_establish(MODE_CHILD, 240, 0, (u16 *)AP_SERIALS);
    } else if (msg == LMAN_MSG_SEARCH_PARENT_FAIL && m->rfu_state == RFU_SCAN) {
        game->rfu->lman_establish(MODE_CHILD, 240, 0, (u16 *)AP_SERIALS);
    } else if (msg == LMAN_MSG_CHILD_NAME_SENT && m->rfu_state == RFU_CONNECT) {
        game->rfu->set_recv(TYPE_UNI, 0, (void *)BUF->rx, 70);
        m->rfu_state = RFU_LINKED;
    } else if (msg == LMAN_MSG_CONNECT_PARENT_FAIL || msg == LMAN_MSG_CHILD_NAME_FAIL
               || msg == LMAN_MSG_LINK_LOSS || msg == LMAN_MSG_RECOVERY_FAIL) {
        m->rfu_state = RFU_OFF;
        m->ap_connected = 0;
        m->cooldown = 180;
    }
}

static void ap_msc_cb(u16 req_cmd) {
    struct Memory *m = STATE(struct Memory);
    (void)req_cmd;
    if (m->rfu_state < RFU_CONNECT) return;
    game->rfu->req_recv();
    game->rfu->wait_req();
    game->rfu->req_send(0);
}

static void rfu_stop(struct Memory *m) {
    if (m->rfu_state != RFU_OFF) {
        game->rfu->lman_stop(1);
        game->rfu->lman_end();
    }
    m->rfu_state = RFU_OFF;
    m->ap_connected = 0;
    m->cooldown = 180;
}

static void rfu_start(struct Memory *m) {
    if (m->rfu_state != RFU_OFF) return;
    for (u32 i = 0; i < sizeof(struct ApBuffers); i++) ((volatile u8 *)BUF)[i] = 0;
    /* Power on Switch Sloop virtual wireless adapter and enable SIO + Timer3 IRQs */
    __asm__ volatile("swi 0x40");
    *(volatile u16 *)0x04000200 |= 0x00C0;  /* REG_IE |= INTR_FLAG_TIMER3 | INTR_FLAG_SERIAL */
    game->rfu->init_api();
    game->rfu->set_username();
    /* Populate gHostRfuGameData so Sloop's swi 0x47 / scan filter sees a valid Union Room client */
    u8 *gname = *(u8 *const *)((const u8 *)game->rfu->req_config + 8);
    if (gname) {
        for (u32 i = 0; i < 16; i++) gname[i] = 0;
        u16 tid = *(const u16 *)(*game->save2 + 0xA);
        gname[0] = 0x82;            /* language=2 (EN) | canLinkNationally */
        gname[1] = 0x13;            /* hasNationalDex | gameClear | version=4 (FR) */
        gname[2] = (u8)tid;
        gname[3] = (u8)(tid >> 8);
        gname[10] = 0x40;           /* activity = IN_UNION_ROOM */
    }
    game->rfu->lman_init(ap_lman_cb, ap_msc_cb);
    game->rfu->lman_init_rfu(game->rfu->req_config);
    m->rfu_state = RFU_INIT;
    m->ap_connected = 0;
    m->cooldown = 0;
}

/* Item & trap delivery ------------------------------------------------------------------------ */

static void deliver_item(struct Memory *m, struct ApSave *s) {
    u32 kind = m->pending_kind, id = m->pending_id, param = m->pending_param;
    if (kind == KIND_BAG_ITEM) {
        game->add_item((u16)id, (u16)(param ? param : 1));
    } else if (kind == KIND_BADGE) {
        if (id < 8) game->flag_set((u16)(0x820 + id));
    } else if (kind == KIND_MONEY) {
        game->add_money((u32 *)(*game->save1 + 0x290), id * 100);
    } else if (kind == KIND_POKEMON) {
        u8 mon[100];
        u32 tid = *(const u32 *)(*game->save2 + 0xA);
        game->create_mon(mon, (u16)id, (u8)(param ? param : 15), 20, 0, 0, 1, tid);
        u32 count = *game->party_count;
        if (count < 6) {
            u8 *dst = game->party + count * 100;
            for (u32 i = 0; i < 100; i++) dst[i] = mon[i];
            game->count_party();
        } else {
            for (u32 b = 0; b < 14; b++)
                for (u32 p = 0; p < 30; p++)
                    if (!game->get_mon_data(game->boxed_mon((u8)b, (u8)p), 11, 0)) {
                        game->set_box_mon((u8)b, (u8)p, mon);
                        b = 14;
                        break;
                    }
        }
        game->dex_flag(game->dex_number((u16)id), 2);
        game->dex_flag(game->dex_number((u16)id), 3);
    } else if (kind == KIND_KEY_FLAG) {
        if (id) game->add_item((u16)id, 1);
        if (param) game->flag_set((u16)param);
    } else if (kind == KIND_HEAL) {
        u32 count = *game->party_count, zero = 0;
        for (u32 i = 0; i < count; i++) {
            u8 *mon = game->party + i * 100;
            u32 max_hp = game->get_mon_data(mon, MON_MAX_HP, 0);
            game->set_mon_data(mon, MON_HP, &max_hp);
            game->set_mon_data(mon, MON_STATUS, &zero);
        }
    } else if (kind == KIND_TRAP) {
        u32 count = *game->party_count;
        if (id == TRAP_POISON && count) {
            u32 status = 0x08;      /* STATUS1_POISON */
            game->set_mon_data(game->party, MON_STATUS, &status);
        } else if (id == TRAP_PARALYZE && count) {
            u32 status = 0x40;      /* STATUS1_PARALYSIS */
            game->set_mon_data(game->party, MON_STATUS, &status);
        } else if (id == TRAP_BURN && count) {
            u32 status = 0x10;      /* STATUS1_BURN */
            game->set_mon_data(game->party, MON_STATUS, &status);
        } else if (id == TRAP_SLEEP && count) {
            u32 status = 0x03;      /* STATUS1_SLEEP (3 turns) */
            game->set_mon_data(game->party, MON_STATUS, &status);
        } else if (id == TRAP_FREEZE && count) {
            u32 status = 0x20;      /* STATUS1_FREEZE */
            game->set_mon_data(game->party, MON_STATUS, &status);
        } else if (id == TRAP_TAX) {
            u32 *money = (u32 *)(*game->save1 + 0x290);
            u32 have = game->get_money(money);
            game->remove_money(money, have / 10);
        }
    }

    s->recv_idx = (u16)(m->pending_idx + 1);
    m->pending_ready = 0;
    m->want_ack = 1;
    m->notified_connect = 1;
    game->sound(kind == KIND_TRAP ? SOUND_FAILURE : SOUND_SUCCESS);

    if (BUF->label[0] && BUF->label[0] != 0xFF) {
        for (u32 i = 0; i < 30; i++) game->text_1[i] = BUF->label[i];
        game->text_1[30] = 0xFF;
        say(_("Archipelago:\n{STR_VAR_1}!"));
    } else {
        say(_("Archipelago:\nReceived an item!"));
    }
    BUF->label[0] = 0xFF;
    BUF->label_mask = 0;
}

static void apply_deathlink(struct Memory *m, struct ApSave *s) {
    u32 count = *game->party_count;
    u32 zero = 0;
    for (u32 i = 0; i < count; i++) game->set_mon_data(game->party + i * 100, MON_HP, &zero);
    s->death_seq = m->pending_death_seq;
    m->pending_death_seq = 0;
    game->sound(SOUND_FAILURE);
    say(_("DeathLink!\nYour party fainted!"));
}

/* Wire protocol (14-byte child UNI / 14-byte host Row 0) -------------------------------------- */

static u16 rd16(const volatile u8 *p) { return (u16)(p[0] | (p[1] << 8)); }
static void wr16(volatile u8 *p, u16 v) { p[0] = (u8)v; p[1] = (u8)(v >> 8); }
static void wr32(volatile u8 *p, u32 v) { wr16(p, (u16)v); wr16(p + 2, (u16)(v >> 16)); }

static void handle_host_packet(struct Memory *m, struct ApSave *s) {
    const volatile u8 *rx = BUF->rx;
    if (rd16(rx) != HOST_MAGIC) return;
    u8 cmd = rx[2];
    if (cmd == H_STATUS) {
        u8 flags = rx[3];
        m->ap_connected = flags & HSTATUS_CONNECTED;
        m->goal_mode = (u8)((flags >> HSTATUS_GOAL_SHIFT) & HSTATUS_GOAL_MASK);
        if ((flags & HSTATUS_GOAL_DONE) && !m->notified_goal) s->goal_sent = 1;
        m->host_recv = rd16(rx + 4);
        m->host_checked = rd16(rx + 6);
        u16 seed_lo = rd16(rx + 9);
        if (seed_lo && !s->seed_hash) s->seed_hash = seed_lo;
    } else if (cmd == H_ITEM_TEXT) {
        u8 chunk = rx[3];
        if (chunk < 3) {
            for (u32 i = 0; i < 10; i++) BUF->label[chunk * 10 + i] = rx[4 + i];
            BUF->label_mask |= (u8)(1u << chunk);
        }
    } else if (cmd == H_GIVE_ITEM) {
        u8 kind = rx[3];
        u16 idx = rd16(rx + 4);
        u16 id = rd16(rx + 7);
        u16 param = rd16(rx + 9);
        if (idx == s->recv_idx && !m->pending_ready && BUF->label_mask == 0x07) {
            m->pending_idx = idx;
            m->pending_kind = kind;
            m->pending_id = id;
            m->pending_param = param;
            m->pending_ready = 1;
        } else if (idx < s->recv_idx) {
            m->want_ack = 1;
        }
    } else if (cmd == H_DEATH_LINK) {
        u8 dseq = rx[3];
        if (option(deathlink) && dseq && dseq != s->death_seq) m->pending_death_seq = dseq;
    } else if (cmd == H_TOAST) {
        u8 tseq = rx[3];
        if (tseq && tseq != m->toast_seq && !m->pending_toast_seq && !m->pending_ready && BUF->label_mask == 0x07) {
            m->pending_toast_seq = tseq;
        }
    }
}

static void build_child_packet(struct Memory *m, struct ApSave *s) {
    volatile u8 *tx = BUF->tx;
    for (u32 i = 0; i < 14; i++) tx[i] = 0;
    wr16(tx, CHILD_MAGIC);
    tx[3] = ++m->tx_seq;

    if (m->want_ack) {
        tx[2] = C_ACK_ITEM;
        wr16(tx + 4, s->recv_idx);
        m->want_ack = 0;
    } else if (m->want_death) {
        tx[2] = C_DEATH;
        tx[4] = s->my_death_seq;
        m->want_death = 0;
    } else if (m->want_goal) {
        tx[2] = C_GOAL;
        m->want_goal = 0;
    } else {
        u8 phase = m->tx_phase++ % 6;
        if (phase == 0) {
            tx[2] = C_HELLO;
            wr32(tx + 4, s->seed_hash);
            wr16(tx + 8, s->recv_idx);
            tx[10] = (u8)(option(deathlink) ? 1 : 0);
            tx[11] = s->death_seq;
        } else if (phase == 5) {
            tx[2] = C_TELEMETRY;
            tx[4] = game->map ? game->map->section : 0;
            tx[5] = *game->party_count;
            tx[6] = m->badges_mask;
            tx[7] = m->dex_caught;
            wr32(tx + 8, game->get_money((u32 *)(*game->save1 + 0x290)));
            tx[12] = m->toast_seq;
        } else {
            u8 page = (u8)(phase - 1);
            tx[2] = C_CHECK_PAGE;
            tx[4] = page;
            for (u32 i = 0; i < 8; i++) tx[6 + i] = s->checked[page * 8 + i];
        }
    }
    game->rfu->uni_send(1, (const void *)tx, 14);
    game->rfu->uni_ready(0);
}

/* Location check polling (verified from pokefirered/include/constants/flags.h) ---------------- */

struct FlagCheck { u8 bit; u16 flag; };

static const struct FlagCheck FLAG_CHECKS[] = {
    /* Story milestones (bits 8..15) */
    { 8,   0x828 },  /* FLAG_SYS_POKEMON_GET */
    { 9,   0x829 },  /* FLAG_SYS_POKEDEX_GET */
    { 10,  0x82F },  /* FLAG_SYS_B_DASH (Running Shoes) */
    { 11,  0x82C },  /* FLAG_SYS_GAME_CLEAR (Hall of Fame) */
    { 12,  0x232 },  /* FLAG_GOT_FOSSIL_FROM_MT_MOON */
    { 13,  0x233 },  /* FLAG_HELPED_BILL_IN_SEA_COTTAGE */
    { 14,  0x23C },  /* FLAG_RESCUED_MR_FUJI */
    { 15,  0x250 },  /* FLAG_GOT_MASTER_BALL_FROM_SILPH */
    /* Boss / Legendary checks (bits 21..26) */
    { 21,  0x253 },  /* FLAG_WOKE_UP_ROUTE_12_SNORLAX */
    { 22,  0x080 },  /* FLAG_HIDE_ROUTE_16_SNORLAX */
    { 23,  0x2BE },  /* FLAG_FOUGHT_ARTICUNO */
    { 24,  0x2BF },  /* FLAG_FOUGHT_ZAPDOS */
    { 25,  0x2BD },  /* FLAG_FOUGHT_MOLTRES */
    { 26,  0x2BC },  /* FLAG_FOUGHT_MEWTWO */
    /* HM NPC checks (bits 27..31) */
    { 27,  0x237 },  /* FLAG_GOT_HM01 */
    { 28,  0x238 },  /* FLAG_GOT_HM02 */
    { 29,  0x239 },  /* FLAG_GOT_HM03 */
    { 30,  0x23A },  /* FLAG_GOT_HM04 */
    { 31,  0x23B },  /* FLAG_GOT_HM05 */
    /* Key NPC gifts (bits 64..73) */
    { 64,  0x271 },  /* FLAG_GOT_BICYCLE */
    { 65,  0x241 },  /* FLAG_GOT_BIKE_VOUCHER */
    { 66,  0x2A6 },  /* FLAG_GOT_TEA */
    { 67,  0x263 },  /* FLAG_GOT_EEVEE */
    { 68,  0x278 },  /* FLAG_GOT_HITMON_FROM_DOJO */
    { 69,  0x246 },  /* FLAG_GOT_LAPRAS_FROM_SILPH */
    { 70,  0x25E },  /* FLAG_GOT_OLD_AMBER */
    { 71,  0x252 },  /* FLAG_GOT_ITEMFINDER */
    { 72,  0x256 },  /* FLAG_GOT_EXP_SHARE_FROM_OAKS_AIDE */
    { 73,  0x255 },  /* FLAG_GOT_SUPER_ROD */
    /* Gym Leader TM checks (bits 74..81) */
    { 74,  0x254 },  /* FLAG_GOT_TM39_FROM_BROCK */
    { 75,  0x297 },  /* FLAG_GOT_TM03_FROM_MISTY */
    { 76,  0x231 },  /* FLAG_GOT_TM34_FROM_SURGE */
    { 77,  0x293 },  /* FLAG_GOT_TM19_FROM_ERIKA */
    { 78,  0x259 },  /* FLAG_GOT_TM06_FROM_KOGA */
    { 79,  0x29A },  /* FLAG_GOT_TM04_FROM_SABRINA */
    { 80,  0x24E },  /* FLAG_GOT_TM38_FROM_BLAINE */
    { 81,  0x298 },  /* FLAG_GOT_TM26_FROM_GIOVANNI */
    /* Extra Kanto NPCs & static encounters (bits 82..95) */
    { 82,  0x230 },  /* FLAG_GOT_POTION_ON_ROUTE_1 */
    { 83,  0x234 },  /* FLAG_GOT_SS_TICKET */
    { 84,  0x23D },  /* FLAG_GOT_POKE_FLUTE */
    { 85,  0x240 },  /* FLAG_GOT_OLD_ROD */
    { 86,  0x243 },  /* FLAG_GOT_COIN_CASE */
    { 87,  0x244 },  /* FLAG_GOT_GOOD_ROD */
    { 88,  0x245 },  /* FLAG_GOT_TM29_FROM_MR_PSYCHIC */
    { 89,  0x292 },  /* FLAG_GOT_VS_SEEKER */
    { 90,  0x29B },  /* FLAG_GOT_FAME_CHECKER */
    { 91,  0x23F },  /* FLAG_GOT_TM28_FROM_ROCKET */
    { 92,  0x2D0 },  /* FLAG_FOUGHT_POWER_PLANT_ELECTRODE_1 */
    { 93,  0x2D1 },  /* FLAG_FOUGHT_POWER_PLANT_ELECTRODE_2 */
    { 94,  0x2EF },  /* FLAG_GOT_HM06 */
    { 95,  0x2A3 },  /* FLAG_RESCUED_LOSTELLE */
    /* Sevii / Postgame checks (bits 115..119) */
    { 115, 0x2DD },  /* FLAG_GOT_RUBY */
    { 116, 0x2DC },  /* FLAG_RECOVERED_SAPPHIRE */
    { 117, 0x2D5 },  /* FLAG_DEFEATED_ROCKETS_IN_WAREHOUSE */
    { 118, 0x2F2 },  /* FLAG_FOUGHT_LUGIA */
    { 119, 0x2F3 },  /* FLAG_FOUGHT_HO_OH */
};

static void poll_game_checks(struct Memory *m, struct ApSave *s) {
    u32 added = 0;
    u32 badges = 0;
    u8 bmask = 0;
    /* Badges (bits 0..7) */
    for (u32 i = 0; i < 8; i++) {
        if (game->flag_get((u16)(0x820 + i))) {
            badges++;
            bmask |= (u8)(1u << i);
            added += mark_check(s, i);
        }
    }
    m->badges_mask = bmask;
    /* Story, boss, HM, gym TM, key NPC, and Sevii flags */
    for (u32 i = 0; i < sizeof(FLAG_CHECKS) / sizeof(FLAG_CHECKS[0]); i++) {
        if (game->flag_get(FLAG_CHECKS[i].flag))
            added += mark_check(s, FLAG_CHECKS[i].bit);
    }
    /* Pokedex caught milestones (bits 16..20 and 112..114) */
    u32 caught = 0;
    for (u32 d = 1; d <= 151; d++) if (game->dex_flag((u16)d, 1)) caught++;
    m->dex_caught = (u8)caught;
    static const u8 tiers[5] = {10, 20, 30, 40, 50};
    for (u32 i = 0; i < 5; i++) if (caught >= tiers[i]) added += mark_check(s, 16 + i);
    static const u8 hi_tiers[3] = {60, 80, 100};
    for (u32 i = 0; i < 3; i++) if (caught >= hi_tiers[i]) added += mark_check(s, 112 + i);

    /* Goal completion: 0=Champion, 1=8 Badges, 2=Pokedex 50, 3=Mewtwo */
    u32 goal_met = 0;
    if (m->goal_mode == 0) goal_met = game->flag_get(0x82C) != 0;
    else if (m->goal_mode == 1) goal_met = badges >= 8;
    else if (m->goal_mode == 2) goal_met = caught >= 50;
    else if (m->goal_mode == 3) goal_met = game->flag_get(0x2BC) != 0;

    if (goal_met && !s->goal_sent) {
        s->goal_sent = 1;
        m->want_goal = 1;
    }
    if (added && m->notified_connect) m->check_chime = 1;
}

/* Main RFU driver step (called on main thread from HOOK_field_input) -------------------------- */

static void rfu_step(struct Memory *m, struct ApSave *s) {
    if (m->rfu_state == RFU_OFF) {
        if (option(autoconnect)) {
            if (m->cooldown) m->cooldown--;
            else rfu_start(m);
        }
        return;
    }

    /* Sloop link-error guard: never let 2318-0006 crash the game */
    if (game->rfu->svc_51()) {
        rfu_stop(m);
        return;
    }

    game->rfu->lman_tick();

    const u8 *status = (const u8 *)(*game->rfu->link_status);
    if (!status) return;

    if (m->rfu_state == RFU_SCAN) {
        u8 count = status[8];       /* findParentCount: lman_connect requires > 0 */
        if (count > 4) count = 4;
        for (u32 i = 0; i < count; i++) {
            const u8 *partner = status + 0x14 + i * 0x20;
            u16 pid = (u16)(partner[0] | (partner[1] << 8));
            if (!pid) continue;
            const u8 *uname = partner + 0x15;
            u32 ascii_ok = (uname[0] == 'P' && uname[1] == 'K' && uname[2] == 'A' && uname[3] == 'P');
            u32 gba_ok = (uname[0] == 0xCA && uname[1] == 0xC5 && uname[2] == 0xBB && uname[3] == 0xCA);
            u32 tid_ok = (partner[8] == 0x01 && partner[9] == 0xA9);
            if (!(ascii_ok || gba_ok || tid_ok)) continue;
            if (game->rfu->lman_connect(pid, 360) == 0) {
                m->connect_pid = pid;
                m->rfu_state = RFU_CONNECT;
                m->scan_timer = 0;
                return;
            }
        }
        if (++m->scan_timer >= 260) {
            m->scan_timer = 0;
            game->rfu->lman_establish(MODE_CHILD, 240, 0, (u16 *)AP_SERIALS);
        }
    } else if (m->rfu_state == RFU_CONNECT) {
        /* Pre-arm UNI recv buffer before CHILD_NI ends so the first parent UNI frame never hits ERR_RECV_BUFF_OVER (0x701) */
        game->rfu->set_recv(TYPE_UNI, 0, (void *)BUF->rx, 70);
        if (++m->scan_timer >= 420) {
            m->scan_timer = 0;
            rfu_stop(m);
        }
    } else if (m->rfu_state == RFU_LINKED) {
        if (!(status[2] & 1)) {
            rfu_stop(m);
            return;
        }
        const u8 *uni = (const u8 *)game->rfu->slot_uni[0];
        if (uni && uni[18]) {       /* recv.newDataFlag */
            m->scan_timer = 0;
            handle_host_packet(m, s);
            game->rfu->uni_clear(0);
        } else if (++m->scan_timer >= 300) {
            m->scan_timer = 0;
            rfu_stop(m);
            return;
        }
        build_child_packet(m, s);
    }
}

/* Seeded wild, trainer & starter randomizers (uses ApSave.seed_hash) -------------------------- */

static u32 ap_mix(u32 h) {
    h ^= h >> 16; h *= 0x7FEB352Du;
    h ^= h >> 15; h *= 0x846CA68Bu;
    return h ^ (h >> 16);
}

static u32 bst(u32 sp) {
    const struct SpeciesInfo *s = &game->species_info[sp];
    return s->hp + s->attack + s->defense + s->speed + s->sp_attack + s->sp_defense;
}

static u32 is_leg(u32 sp) { return (sp >= 144 && sp <= 146) || sp == 150 || sp == 151; }

static u32 ap_seed(void) {
    struct ApSave *s = ap_save();
    return s->seed_hash ? s->seed_hash : 0x46524C47u;
}

static u32 rand_kanto_species(u32 seed, u32 species, u32 key) {
    u32 leg = is_leg(species), target = bst(species);
    for (u32 n = 0; n < 200; n++) {
        u32 h = ap_mix(ap_mix(seed * 0x9E3779B1u + key) + n * 0xC2B2AE35u);
        u32 s = 1 + (((h >> 16) * 151) >> 16);
        if (s == species || is_leg(s) != leg) continue;
        s32 diff = (s32)bst(s) - (s32)target;
        if (leg || (diff < 0 ? -diff : diff) <= (s32)(30 + n * 4)) return s;
    }
    return species;
}

static u32 rand_starter(u32 which) {
    u32 seed = ap_seed(), chosen[3];
    for (u32 i = 0; i <= which; i++) {
        for (u32 n = 0; n < 300; n++) {
            u32 h = ap_mix(ap_mix(seed * 0x9E3779B1u + 0x53540000u + i) + n * 0xC2B2AE35u);
            u32 s = 1 + (((h >> 16) * 151) >> 16);
            if (!game->evolutions[s][0].method || bst(s) < 240 || bst(s) > 340) continue;
            if ((i && s == chosen[0]) || (i > 1 && s == chosen[1])) continue;
            chosen[i] = s;
            break;
        }
    }
    return chosen[which];
}

HOOK(generate_wild) {
    if (!call->after && option(rand_wild)) {
        u32 sp = (u16)call->r[0];
        if (sp && sp <= 151)
            call->r[0] = rand_kanto_species(ap_seed(), sp, ((u32)game->map->section << 9) | sp);
    }
}

HOOK(trainer_party) {
    enum { NOT_ITS_OWN = BATTLE_LINK | BATTLE_TOWER | 0x80800 };
    if (!call->after || !option(rand_trainers) || !(*game->battle_kind & BATTLE_TRAINER)
        || (*game->battle_kind & NOT_ITS_OWN)) return;
    u32 trainer = (u16)call->r[1], seed = ap_seed();
    for (u32 i = 0; i < PARTY; i++) {
        u8 *mon = (u8 *)call->r[0] + i * 100;
        u32 sp = game->get_mon_data(mon, MON_SPECIES, 0);
        if (!sp || sp > 151) continue;
        u32 item = game->get_mon_data(mon, MON_ITEM, 0);
        u32 rep = rand_kanto_species(seed, sp, 0x54520000u | (trainer << 4) | i);
        game->create_mon(mon, (u16)rep, game->mon_level(mon), (u8)game->get_mon_data(mon, 39, 0), 1, *(u32 *)mon, 2, 0);
        if (item) game->set_mon_data(mon, MON_ITEM, &item);
    }
}

HOOK(script_give_mon) {
    if (!call->after && option(rand_starters)) {
        u32 sp = (u16)call->r[0];
        if (sp == 1 || sp == 4 || sp == 7) call->r[0] = rand_starter(sp / 3);
    }
}

HOOK(field_message) {
    u32 sp = game->var_get(0x4002);
    if (call->after || !option(rand_starters) || *game->party_count || (sp != 1 && sp != 4 && sp != 7)) return;
    const u8 *text = (const u8 *)call->r[0], *name = game->species_names + sp * (game->cartridge >> 24 == 'J' ? 6 : 11);
    for (; *text != 0xFF; text++) {
        u32 i = 0;
        while (name[i] != 0xFF && text[i] == name[i]) i++;
        if (name[i] != 0xFF) continue;
        game->species_text(game->text_1, (u16)rand_starter(sp / 3));
        call->r[0] = (u32)_("So, {PLAYER}, you want to go\nwith {STR_VAR_1}?");
        return;
    }
}

/* Archipelago QoL hooks (optional via mod.toml) ----------------------------------------------- */

static const u8 hm_moves[] = {15, 19, 57, 70, 148, 249, 127};
static const u8 hm_places[] = {1, 2, 4, 3, 0, 5, 6};

static u32 knows(u32 place, u32 move) {
    for (u32 i = 0; i < 4; i++) if (of_party(place, MON_MOVE1 + i) == move) return 1;
    return 0;
}

static u32 who_hm(u32 hm) {
    u32 best = PARTY, rank = 0;
    if (!game->has_item((u16)(339 + hm), 1)) return PARTY;
    for (u32 i = 0; i < PARTY; i++) {
        if (!of_party(i, MON_SPECIES) || of_party(i, MON_EGG)) continue;
        u32 r = knows(i, hm_moves[hm]) ? 3 : game->can_learn_machine(party_mon(i), 50 + hm) ? 2 : 1;
        if (r > rank) best = i, rank = r;
    }
    return best;
}

HOOK(check_party_move) {
    if (!call->after || !option(hms) || *game->script_result != PARTY) return;
    const u8 *asked = *(const u8 **)(call->r[0] + 8) - 2;
    for (u32 hm = 0; hm < 7; hm++) {
        if (hm_moves[hm] != (asked[0] | (asked[1] << 8))) continue;
        u32 place = who_hm(hm);
        if (place == PARTY) return;
        *game->script_result = (u16)place;
        *game->script_var_4 = (u16)of_party(place, MON_SPECIES);
    }
}

HOOK(party_has_surf) {
    if (call->after && option(hms) && !(game->avatar->flags & 8)) call->result |= who_hm(2) != PARTY;
}

HOOK(party_actions) {
    if (!call->after || !option(hms)) return;
    u8 *menu = *game->party_menu_inside, *actions = menu + 0x0F, *count = menu + 0x17;
    u32 place = (u8)call->r[1], kind = game->map->kind;
    for (u32 hm = 1; hm < 5; hm += 3) {
        u32 usable = hm == 1 ? (kind == 1 || kind == 2 || kind == 3 || kind == 6) : *(const u8 *)(*game->save1 + 0x30);
        if (!usable || *count >= 8 || !game->flag_get((u16)(BADGES + hm_places[hm]))
            || who_hm(hm) != place || knows(place, hm_moves[hm])) continue;
        for (u32 i = (*count)++; i > 1; i--) actions[i] = actions[i - 1];
        actions[1] = (u8)(0x12 + hm_places[hm]);
    }
}

HOOK(running_disallowed) {
    if (call->after && option(run) && (u8)call->r[0] != 0x0A) call->result = 0;
}

HOOK(render_text) {
    u8 *printer = (u8 *)call->r[0];
    const u8 **next = (const u8 **)printer;
    u32 result, printed = 0;
    if (call->after || call->done || !option(fast_text)) return;
    do {
        const u8 *here = *next;
        printer[0x1E] = 0;
        result = call->original(printer);
        if (result == 1 && printed) *next = here;
        if (!result) printed++;
    } while ((!result || result == 2) && printed < 200);
    call->result = printed ? 0 : result;
    call->done = 1;
}

HOOK(poison_step) {
    u32 healthy = 0;
    if (call->after || !option(poison)) return;
    for (u32 i = 0; i < PARTY; i++) {
        if (of_party(i, MON_SPECIES) && (of_party(i, MON_STATUS) & 0x88) && of_party(i, MON_HP) <= 1)
            game->set_mon_data(party_mon(i), MON_STATUS, &healthy);
    }
}

HOOK(evolution_target) {
    u8 *who = (u8 *)call->r[0];
    if (!call->after || call->result || (u8)call->r[1] || !option(trade_evo)) return;
    u32 species = game->get_mon_data(who, MON_SPECIES, 0), item = game->get_mon_data(who, MON_ITEM, 0);
    if (item == 195) return;        /* EVERSTONE */
    for (u32 i = 0; i < 5; i++) {
        const struct Evolution *to = &game->evolutions[species][i];
        if ((to->method == 5 && game->get_mon_data(who, MON_LEVEL, 0) >= 36)
            || (to->method == 6 && to->param == item)) {
            call->result = to->species;
            return;
        }
    }
}

HOOK(learned_move) { STATE(struct Memory)->teaching = !call->after; }

HOOK(remove_bag_item) {
    struct Memory *m = STATE(struct Memory);
    u32 item = (u16)call->r[0];
    if (call->after || call->done) return;
    if (m->teaching && item >= 289 && item < 339 && option(tms)) call->done = call->result = 1;
}

HOOK(battle_exp) {
    static const u8 rates[] = {2, 3, 4, 6};     /* x1, x1.5, x2, x3 (divided by 2) */
    u32 rate = rates[option(exp)];
    if (call->after || call->done || rate == 2 || game->battle_scripting[0x1C] != 1) return;
    u32 busy = *game->battle_busy;
    *game->battle_busy = 1;
    call->original(call->r[0], call->r[1], call->r[2]);
    *game->battle_busy = busy;
    call->done = 1;
    u16 *exp = (u16 *)(*game->battle_struct + 0x50);
    *exp = (u16)(*exp * rate / 2);
    *game->shared_exp = (u16)(*game->shared_exp * rate / 2);
    if (!*exp) *exp = 1;
}

/* Core Archipelago hooks ---------------------------------------------------------------------- */

HOOK(field_input) {
    if (call->after) return;
    struct Memory *m = STATE(struct Memory);
    struct ApSave *s = ap_save();

    if (++m->poll_timer >= 60) {
        m->poll_timer = 0;
        poll_game_checks(m, s);
    }

    rfu_step(m, s);

    if (is_free()) {
        if (m->pending_death_seq) {
            apply_deathlink(m, s);
        } else if (m->pending_ready) {
            deliver_item(m, s);
        } else if (m->pending_toast_seq) {
            m->toast_seq = m->pending_toast_seq;
            m->pending_toast_seq = 0;
            for (u32 i = 0; i < 30; i++) game->text_1[i] = BUF->label[i];
            game->text_1[30] = 0xFF;
            BUF->label[0] = 0xFF;
            BUF->label_mask = 0;
            game->sound(SOUND_SELECT);
            say(_("Archipelago:\n{STR_VAR_1}"));
        } else if (s->goal_sent && !m->notified_goal && m->ap_connected) {
            m->notified_goal = 1;
            game->sound(SOUND_SUCCESS);
            say(_("Archipelago:\nGoal complete!"));
        } else if (m->ap_connected && !m->notified_connect && m->host_recv <= s->recv_idx) {
            m->notified_connect = 1;
            game->sound(SOUND_SELECT);
            say(_("Archipelago:\nConnected!"));
        } else if (m->check_chime) {
            m->check_chime = 0;
            game->sound(SOUND_SELECT);
        }
    }
}

HOOK(script_call_std) {
    if (call->after) return;
    u8 std = **(const u8 **)(call->r[0] + 8);
    if (std != 1) return;           /* STD_FIND_ITEM (overworld item ball) */
    struct ApSave *s = ap_save();
    if (s->item_checks < 32) {
        if (mark_check(s, 32 + s->item_checks)) STATE(struct Memory)->check_chime = 1;
        s->item_checks++;
        if (option(replace_items)) {
            u16 item = game->var_get(0x8000);
            if (item > 1 && item < 339 && game->item_pocket(item) != 2)
                game->var_set(0x8000, 4);   /* Poke Ball placeholder */
        }
    }
}

HOOK(hidden_item) {
    if (!call->after || (u8)call->r[1] || !call->result) return;
    struct ApSave *s = ap_save();
    if (s->hidden_checks < 16) {
        if (mark_check(s, 96 + s->hidden_checks)) STATE(struct Memory)->check_chime = 1;
        s->hidden_checks++;
    }
}

HOOK(white_out) {
    if (call->after || !option(deathlink)) return;
    struct Memory *m = STATE(struct Memory);
    struct ApSave *s = ap_save();
    s->my_death_seq++;
    if (!s->my_death_seq) s->my_death_seq = 1;
    m->want_death = 1;
}

void mod_talk(u32 yes) {
    struct Memory *m = STATE(struct Memory);
    if (!yes) rfu_stop(m);
    else m->cooldown = 0;
}

static void on_reconnect_answer(void) {
    if (*game->script_result == 1) {
        struct Memory *m = STATE(struct Memory);
        rfu_stop(m);
        m->cooldown = 0;
    }
}

void mod_frame(void) {
    struct Memory *m = STATE(struct Memory);
    if (m->rfu_state != RFU_OFF) game->rfu->lman_sync();

    u32 held = keys_held(), pressed = held & ~m->held;
    m->held = held;
    if (!is_free()) return;
    if ((held & KEY_L) && (pressed & KEY_SELECT)) {
        struct ApSave *s = ap_save();
        game->number_text(game->text_1, (s32)count_checks(s), 0, 3);
        game->number_text(game->text_2, (s32)s->recv_idx, 0, 3);
        if (m->rfu_state == RFU_OFF) {
            rfu_start(m);
            say(_("Archipelago: Starting...\nChecks: {STR_VAR_1}/120  Items: {STR_VAR_2}"));
        } else if (m->rfu_state == RFU_INIT) {
            say(_("Archipelago: Init RFU...\nChecks: {STR_VAR_1}/120  Items: {STR_VAR_2}"));
        } else if (m->rfu_state == RFU_SCAN) {
            ask(_("Archipelago: Scanning PKAP\nChecks: {STR_VAR_1}/120  Reconnect?"), on_reconnect_answer);
        } else if (m->rfu_state == RFU_CONNECT) {
            say(_("Archipelago: Joining PKAP\nChecks: {STR_VAR_1}/120  Items: {STR_VAR_2}"));
        } else if (m->ap_connected) {
            say(_("Archipelago: Online!\nChecks: {STR_VAR_1}/120  Items: {STR_VAR_2}"));
        } else {
            say(_("Archipelago: Bridge linked\nChecks: {STR_VAR_1}/120  Items: {STR_VAR_2}"));
        }
    }
}
