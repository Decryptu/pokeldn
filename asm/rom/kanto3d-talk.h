/* Talking without leaving 3D. A script that only talks (tests, texts, nothing that changes the game) is
 * read through first, and its texts are then shown over the still picture. Any other one is refused before
 * anything has happened, and the player is taken to it in 2D as ever. */

#define FONT        (*(const volatile u32 *)0x08F40050)     /* sFontNormalLatinGlyphs [text.c]; 0: no talking here */
#define BOX         0x06017000      /* OBJ tiles 896 and up: the last floor textures, put back afterwards */
#define BOX_BYTES   4096            /* four 64x32 sprites */
#define BOX_Y       126
#define MAX_TEXTS   8
#define MAX_STEPS   200
#define VAR_RESULT  0x800D
#define TRAINER_FLAGS 0x500

#define SETUP_SCRIPT (*(const volatile u32 *)0x08F40058)   /* ScriptContext_SetupScript [script.c] */
#define SPECIALS    (*(const u32 *const volatile *)0x08F4005C)     /* gSpecials [data/specials.inc] */
#define MAX_NOTES   10

struct Note { u16 what, id, to; };  /* what a script writes down: its command, and for which flag or variable */
struct Talk {
    struct Note note[MAX_NOTES];
    u32 notes;
    const u8 *text[MAX_TEXTS];
    u32 n;
    s32 x, line;                    /* the pen */
    u32 fast;
    u32 fight;                      /* it stopped at a trainer who has not lost yet */
};

static u32 read16(const u8 *p) { return p[0] | (u32)p[1] << 8; }
static const u8 *read_ptr(const u8 *p) { return (const u8 *)(read16(p) | read16(p + 2) << 16); }
static int in_rom(const u8 *p) { return (u32)p >> 25 == 4; }
static const u8 *save1(void) { return *(const u8 **)HDR->sb1ptr; }

/* GetVarPointer [event_data.c]: 0 for a number that is no variable. */
static u16 *var_at(u32 id) { return ((u16 *(*)(u32))(HDR->flag_get - 0x27C))(id); }
static u32 var_get(u32 id) { const u16 *const v = var_at(id); return v ? *v : id; }

/* The name a placeholder stands for, 0 for those only the game can fill in. */
static const u8 *name_of(u32 id) {
    return id == 1 ? ((const u8 **)HDR->sb1ptr)[1] : id == 6 ? save1() + 0x3A4C : 0;
}

/* Only letters, names and the ends of lines? */
static int plain_text(const u8 *t) {
    if (!in_rom(t)) return 0;
    for (u32 i = 0; i < 1000; i++) {
        const u32 c = *t++;
        if (c == 0xFF) return 1;
        if (c == 0xFD) { if (!name_of(*t++)) return 0; }
        else if (c >= 0xF7 && c < 0xFA) return 0;
        else if (c == 0xFC) return 0;
    }
    return 0;
}

static int note(struct Talk *t, u32 what, u32 id, u32 to) {
    if (t->notes == MAX_NOTES) return 0;
    struct Note *const n = &t->note[t->notes++];
    n->what = (u16)what;
    n->id = (u16)id;
    n->to = (u16)to;
    return 1;
}
/* What it wrote down, once everything is said. */
static void keep_notes(const struct Talk *t) {
    for (u32 i = 0; i < t->notes; i++) {
        const struct Note *const n = &t->note[i];
        if (n->what == 0x16) *var_at(n->id) = n->to;
        else if (n->what == 0x25) ((void (*)(void))SPECIALS[n->id])();
        else ((void (*)(u16))(HDR->flag_get - (n->what == 0x29 ? 0x50 : 0x28)))(n->id);     /* FlagSet, FlagClear */
    }
}
/* Nothing but looking somewhere, and waiting? */
static int only_turns(const u8 *m) {
    if (!in_rom(m)) return 0;
    for (u32 i = 0; i < 16; i++, m++) {
        if (*m == 0xFE) return 1;
        if (*m > 3 && *m != 0x4A && !(*m >= 0x1C && *m <= 0x20)) return 0;
    }
    return 0;
}

/* Collect what the script at `p`, of person `id`, says as things stand. 0 if it does more than talk and take notes. [scrcmd.c, trainer_battle] */
__attribute__((minsize)) static int read_script(const u8 *p, u32 id, struct Talk *t) {
    static const u8 WHEN[6] = {1, 2, 4, 3, 6, 5};               /* less, equal, more: the conditions */
    int (*const flag_get)(u16) = (int (*)(u16))HDR->flag_get;
    const u8 *back[4], *word = 0;
    u32 depth = 0, cmp = 0, result = 0x10000;                   /* VAR_RESULT, once something set it */
    t->n = t->notes = t->fight = 0;
    for (u32 step = 0; step < MAX_STEPS; step++) {
        if (!in_rom(p)) return 0;
        const u32 c = *p++;
        const u8 *say = 0;
        switch (c) {
        case 0x02: return t->n != 0;                            /* end */
        case 0x03: if (!depth) return 0; p = back[--depth]; break;
        case 0x00: case 0x01: case 0x5A: case 0x66: case 0x68: case 0x69: case 0x6A: case 0x6B: case 0x6C:
        case 0x6D: case 0xCA: case 0xCB: break;                 /* faceplayer, lock, release, waits, box styles */
        case 0xC7: p++; break;                                  /* textcolor */
        case 0x30: break;                                       /* waitse */
        case 0x2F: case 0x28: p += 2; break;                    /* playse, delay */
        case 0x51: p += 2; break;                               /* waitmovement */
        case 0x4F:                                              /* applymovement: they face us as it is */
            if ((read16(p) != id && read16(p) != 0x800F) || !only_turns(read_ptr(p + 2))) return 0;
            p += 6;
            break;
        case 0x29: case 0x2A:                                   /* setflag, clearflag */
            if (!note(t, c, read16(p), 0)) return 0;
            p += 2;
            break;
        case 0x16: {                                            /* setvar */
            const u32 var = read16(p);
            if ((var - 0x4000 >= 0x100 && var - 0x8004 > 2) || !note(t, c, var, read16(p + 2))) return 0;
            p += 4;
            break;
        }
        case 0x25: {                                            /* special */
            const u32 what = read16(p);
            p += 2;
            if (what == 0x187) result = 0;                      /* no quest log plays: we have the keys */
            else if ((what != 0x173 && what != 0x174) || !note(t, c, what, 0)) return 0;    /* the Fame Checker's */
            break;
        }
        case 0x04: case 0x07: case 0x05: case 0x06: {           /* call, call_if, goto, goto_if */
            int go = 1;
            if (c >= 0x06) { if (*p > 5) return 0; go = WHEN[*p++] >> cmp & 1; }
            const u8 *const to = read_ptr(p);
            p += 4;
            if (!go) break;
            if (c == 0x04 || c == 0x07) { if (depth == 4) return 0; back[depth++] = p; }
            p = to;
            break;
        }
        case 0x2B: {
            const u32 flag = read16(p);
            cmp = flag_get((u16)flag) != 0;
            for (u32 i = 0; i < t->notes; i++) if (t->note[i].id == flag && t->note[i].what >= 0x29) cmp = t->note[i].what == 0x29;
            p += 2;
            break;
        }
        case 0x60: cmp = flag_get((u16)(TRAINER_FLAGS + read16(p))) != 0; p += 2; break;
        case 0xA0: result = ((const u8 **)HDR->sb1ptr)[1][8]; break;                           /* checkplayergender */
        case 0x21: {                                            /* compare_var_to_value */
            const u32 var = read16(p), with = read16(p + 2);
            u32 is = 0x10000;
            if (var == VAR_RESULT) is = result;
            else if (var - 0x4000 < 0x100) is = var_get(var);
            for (u32 i = 0; i < t->notes; i++) if (t->note[i].id == var && t->note[i].what == 0x16) is = t->note[i].to;
            if (is == 0x10000) return 0;
            cmp = is < with ? 0 : is == with ? 1 : 2;
            p += 4;
            break;
        }
        case 0x0F: if (*p) return 0; word = read_ptr(p + 1); p += 5; break;     /* loadword */
        case 0x67: say = read_ptr(p); p += 4; if (!say) say = word; break;      /* message */
        case 0x08: case 0x09:                                   /* gotostd, callstd: the message boxes */
            if (*p < 2 || *p > 6 || *p == 5) return 0;
            say = word;
            p++;
            break;
        case 0x5C:                                              /* trainerbattle, once won, goes on */
            if (!flag_get((u16)(TRAINER_FLAGS + read16(p + 1)))) { t->fight = 1; return 0; }
            if (*p > 2) return 0;
            p += *p ? 17 : 13;
            break;
        default: return 0;
        }
        if (say) {
            if (t->n == MAX_TEXTS || !plain_text(say)) return 0;
            t->text[t->n++] = say;
            if (c == 0x08) return 1;
        }
    }
    return 0;
}

/* The script of whoever or whatever is at (tx,ty), and who. */
__attribute__((minsize)) static const u8 *script_at(s32 tx, s32 ty, u32 way, struct Person **who) {
    const struct Events *ev = W->map->events;
    *who = 0;
    if (!ev) return 0;
    if (behaviour(meta_at(tx, ty)) == MB_COUNTER) { tx += DX[way]; ty += DY[way]; }
    for (s32 i = 0; i < W->npeople; i++) {
        struct Person *p = &W->people[i];
        if (p->x >> 16 != tx || p->y >> 16 != ty) continue;
        const u8 *ram = save1() + 0x3620;                       /* a RAM script takes this person's place */
        if (!p->id || (ram[0] == 51 && ram[1] == save1()[4] && ram[2] == save1()[5] && ram[3] == p->id)) return 0;
        const u8 *t = ev->objectEvents;
        for (u32 k = 0; k < ev->objects; k++, t += 0x18)
            if (t[0] == p->id && !t[2]) { *who = p; return *(const u8 **)(t + 0x10); }
        return 0;
    }
    for (u32 i = 0; i < ev->bgs; i++) {
        const u8 *b = ev->bgEvents + i * 12;
        if (*(const s16 *)b + 7 != tx || *(const s16 *)(b + 2) + 7 != ty) continue;
        static const u8 SIDE[5] = {0, 2, 1, 4, 3};              /* read facing north, south, east, west */
        return b[5] < 5 && (!b[5] || SIDE[b[5]] == way) ? *(const u8 **)(b + 8) : 0;
    }
    return 0;
}

/* ---- what the game starts by itself --------------------------------------------------------- */

/* The script that waits for a step on (x,y), 0 for none. [field_control_avatar.c, GetCoordEventScriptAtPosition] */
__attribute__((minsize)) static const u8 *step_script(s32 x, s32 y, u32 elevation) {
    const struct Events *const ev = ((const struct MapHeader *)HDR->map_header)->events;
    if (!ev) return 0;
    const u8 *c = ev->coordEvents;
    for (u32 i = 0; i < ev->coords; i++, c += 16) {
        if (*(const s16 *)c + 7 != x || *(const s16 *)(c + 2) + 7 != y || (c[4] && c[4] != elevation)) continue;
        const u32 var = *(const u16 *)(c + 6);
        const u8 *const script = *(const u8 **)(c + 12);
        if (script && var && var_get(var) == *(const u16 *)(c + 8)) return script;
    }
    return 0;
}

/* Is one of the map's own due? The game looks every frame. [script.c, TryRunOnFrameMapScript] */
__attribute__((minsize)) static int frame_script(void) {
    const u8 *s = ((const struct MapHeader *)HDR->map_header)->scripts;
    if (!s) return 0;
    for (; *s; s += 5) {
        if (*s != 2) continue;
        for (const u8 *e = read_ptr(s + 1); read16(e); e += 8) if (var_get(read16(e)) == var_get(read16(e + 2))) return 1;
    }
    return 0;
}

/* ---- the box ------------------------------------------------------------------------------- */

#define INK_PAPER   8
#define INK_TEXT    3
#define INK_SHADE   9
#define INK_FRAME   2
#define LINE_ROWS   14

static volatile u32 *box_row(s32 x, s32 y) {                    /* the eight pixels (x,y) is one of */
    return (volatile u32 *)(BOX + ((x >> 6) << 10) + ((y >> 3) << 8) + ((x >> 3 & 7) << 5) + ((y & 7) << 2));
}
static void box_dot(s32 x, s32 y, u32 c) {
    if ((u32)x >= 240 || (u32)y >= 32) return;
    volatile u32 *const at = box_row(x, y);
    const u32 s = (x & 7) << 2;
    *at = (*at & ~(15u << s)) | c << s;
}

/* Paper and its frame, on the rows asked for. */
static void box_paper(s32 from, s32 to) {
    for (s32 y = from; y < to; y++) {
        const s32 edge = y == 0 || y == 31;
        for (s32 x = 0; x < 240; x += 8) *box_row(x, y) = (edge ? INK_FRAME : INK_PAPER) * 0x11111111u;
        if (edge) { box_dot(0, y, 0); box_dot(239, y, 0); }
        else { box_dot(0, y, INK_FRAME); box_dot(1, y, INK_FRAME); box_dot(238, y, INK_FRAME); box_dot(239, y, INK_FRAME); }
    }
}

__attribute__((minsize)) static void box_letter(struct Talk *t, u32 c) {
    const u8 *const glyph = (const u8 *)FONT + c * 64;          /* four tiles of two bits a pixel */
    const u32 wide = ((const u8 *)FONT)[0x8000 + c];
    if (c) for (u32 y = 0; y < LINE_ROWS; y++)
        for (u32 x = 0; x < wide; x++) {
            const u16 row = ((const u16 *)glyph)[((y >> 3) * 2 + (x >> 3)) * 8 + (y & 7)];
            const u32 v = row >> (14 - (x & 7) * 2) & 3;
            if (v == 1 || v == 2) box_dot(t->x + (s32)x, 2 + t->line * LINE_ROWS + (s32)y, v == 1 ? INK_TEXT : INK_SHADE);
        }
    t->x += (s32)wide;
    SHARED->fresh = 0;
    wait_ticks(SHARED->held & (KEY_A | KEY_B) ? 1 : 2);
}

/* A small arrow beats until A or B. */
__attribute__((minsize)) static void box_wait(void) {
    SHARED->fresh = 0;
    for (u32 beat = 0; !(SHARED->fresh & (KEY_A | KEY_B)); beat++) {
        for (s32 y = 0; y < 4; y++) for (s32 x = y; x < 7 - y; x++) box_dot(226 + x, 24 + y, beat & 16 ? INK_PAPER : 7);
        wait_ticks(1);
    }
    SHARED->fresh = 0;
    for (s32 y = 0; y < 4; y++) for (s32 x = 0; x < 7; x++) box_dot(226 + x, 24 + y, INK_PAPER);
}

/* One text to its end. */
__attribute__((minsize)) static void box_say(struct Talk *t, const u8 *text) {
    const u8 *name = 0;
    box_paper(0, 32);
    t->x = 12;
    t->line = 0;
    for (;;) {
        u32 c = name ? *name++ : *text++;
        if (c == 0xFF) {
            if (!name) break;
            name = 0;
        } else if (c == 0xFD) name = name_of(*text++);
        else if (c == 0xFA || c == 0xFB || c == 0xFE) {
            if (c != 0xFE) box_wait();
            t->x = 12;
            if (c == 0xFB) { box_paper(1, 31); t->line = 0; continue; }
            if (!t->line++) continue;
            t->line = 1;                                        /* the second line becomes the first */
            for (s32 y = 2; y < 2 + LINE_ROWS; y++) for (s32 x = 0; x < 240; x += 8) *box_row(x, y) = *box_row(x, y + LINE_ROWS);
            box_paper(2 + LINE_ROWS, 31);
        } else box_letter(t, c);
    }
    box_wait();
}

/* Everything `t` holds, over the picture on screen. `spare` is memory to keep the box's in. */
__attribute__((minsize)) static void talk(struct Talk *t, void *spare) {
    copy32(spare, (void *)BOX, BOX_BYTES);
    fill32((void *)BOX, 0, BOX_BYTES);
    box_paper(0, 32);
    for (u32 i = 0; i < 4; i++) {
        volatile u16 *const o = OAM + 8 + i * 4;
        o[1] = (u16)(i * 64 | 0xC000);
        o[2] = (u16)((896 + i * 32) | 0xF000);
        o[0] = BOX_Y | 0x4000;
    }
    for (u32 i = 0; i < t->n; i++) box_say(t, t->text[i]);
    for (u32 i = 0; i < 4; i++) OAM[8 + i * 4] = 0x0200;
    wait_ticks(1);
    copy32((void *)BOX, spare, BOX_BYTES);
}
