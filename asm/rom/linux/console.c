/* The terminal, 48 columns by 20 lines, and the keyboard on the screen. THUMB, from ROM.
 *
 * Text: background 0, every cell drawn into tiles of its own; 32 lines go round, 20 on the screen, 12 above it.
 * Keyboard: background 1, over the last six lines. The view goes up so that the cursor stays in sight. */
#include "gba.h"
#include "font.h"

#define COLUMNS 48
#define ROWS 20
#define RING 32
#define TEXT_TILES 0x06000000u
#define KEY_TILES 0x06008000u
#define TEXT_MAP ((volatile u16 *)0x0600F800)
#define KEY_MAP ((volatile u16 *)0x0600F000)
#define PALETTE ((volatile u16 *)0x05000000)
#define KEY_ROWS 6

enum { UPPER = 128, LOWER, FULL, SHADE, LEFT, DOWN, UP, RIGHT };

static EWRAM u16 cells[RING][COLUMNS];                  /* character, foreground << 8, background << 12 */
static EWRAM struct {
    int x, y, wrap, top, hidden, saved_x, saved_y;
    int fg, bg, bold, reverse;
    int state, n, arg[8], question;                     /* of an escape sequence */
    int utf, utf_left, drawn;
    int first, last;                                    /* the lines that scroll */
} t;
static EWRAM struct {
    int shown, row, column, control, back;
    u32 held, frames;
} k;
static EWRAM volatile u8 fifo[128];
static EWRAM volatile u32 fifo_in, fifo_out;

/* --- drawing --- */

static const u32 spread[32] = {
#define S(n) ((n & 16 ? 0xFu : 0) | (n & 8 ? 0xF0u : 0) | (n & 4 ? 0xF00u : 0) | (n & 2 ? 0xF000u : 0) | (n & 1 ? 0xF0000u : 0))
    S(0), S(1), S(2), S(3), S(4), S(5), S(6), S(7), S(8), S(9), S(10), S(11), S(12), S(13), S(14), S(15), S(16), S(17), S(18),
    S(19), S(20), S(21), S(22), S(23), S(24), S(25), S(26), S(27), S(28), S(29), S(30), S(31)};
static const u8 special[][8] = {
    {31, 31, 31, 31, 0, 0, 0, 0}, {0, 0, 0, 0, 31, 31, 31, 31}, {31, 31, 31, 31, 31, 31, 31, 31}, {21, 10, 21, 10, 21, 10, 21, 10},
    {0, 4, 8, 31, 8, 4, 0, 0}, {4, 4, 4, 21, 14, 4, 0, 0}, {4, 14, 21, 4, 4, 4, 0, 0}, {0, 4, 2, 31, 2, 4, 0, 0}};

static void draw(u32 tiles, int row, int column, u32 cell) {
    u32 c = cell & 255, x = (u32)column * 5, s = (x & 7) * 4, fg = (cell >> 8 & 15) * 0x11111, bg = (cell >> 12) * 0x11111;
    volatile u32 *to = (volatile u32 *)(tiles + (u32)row * 30 * 32 + (x >> 3) * 32);
    const u8 *g = c >= 128 ? special[c - 128] : font[(c < 32 || c > 126 ? '?' : c) - 32];
    for (int i = 0; i < 8; i++, to++) {
        u32 m = spread[g[i]], v = (fg & m) | (bg & ~m);
        *to = (*to & ~(0xFFFFFu << s)) | v << s;
        if (s > 12) to[8] = (to[8] & ~(0xFFFFFu >> (32 - s))) | v >> (32 - s);
    }
}

static int ring(int y) { return (t.top + y) & (RING - 1); }

static void set(int y, int x, u32 cell) {
    int r = ring(y);
    if (cells[r][x] == cell) return;
    cells[r][x] = (u16)cell;
    draw(TEXT_TILES, r, x, cell);
}

static u32 blank(void) { return ' ' | 7 << 8 | (u32)t.bg << 12; }

static void clear(int y, int from, int to) { for (int x = from; x < to; x++) set(y, x, blank()); }

static void cursor(int on) {
    if (on == t.drawn || (on && t.hidden)) return;
    int r = ring(t.y);
    u32 c = cells[r][t.x];
    if (on) c = (c & 255) | (c >> 4 & 0xF00) | (c << 4 & 0xF000);
    if (on && !(c & 0xFF00)) c |= 0x7000;
    draw(TEXT_TILES, r, t.x, c);
    t.drawn = on;
}

/* --- the terminal --- */

static void move_line(int to, int from) { for (int x = 0; x < COLUMNS; x++) set(to, x, cells[ring(from)][x]); }

static void scroll_up(int first, int last, int n) {
    if (first == 0 && last == ROWS - 1) {
        while (n--) t.top = (t.top + 1) & (RING - 1), clear(ROWS - 1, 0, COLUMNS);
        return;
    }
    for (int y = first; y <= last; y++) if (y + n <= last) move_line(y, y + n); else clear(y, 0, COLUMNS);
}

static void scroll_down(int first, int last, int n) {
    for (int y = last; y >= first; y--) if (y - n >= first) move_line(y, y - n); else clear(y, 0, COLUMNS);
}

static void line_feed(void) {
    if (t.y == t.last) scroll_up(t.first, t.last, 1);
    else if (t.y < ROWS - 1) t.y++;
}

static void show(u32 c) {
    if (t.wrap) t.x = 0, t.wrap = 0, line_feed();
    u32 fg = (u32)t.fg | (t.bold ? 8 : 0), bg = (u32)t.bg;
    set(t.y, t.x, c | (t.reverse ? bg << 8 | (fg & 7) << 12 : fg << 8 | bg << 12));
    if (t.x == COLUMNS - 1) t.wrap = 1;
    else t.x++;
}

static int clamp(int v, int most) { return v < 0 ? 0 : v > most ? most : v; }

static void colours(void) {
    for (int i = 0; i <= t.n; i++) {
        int a = t.arg[i];
        if (!a) t.fg = 7, t.bg = t.bold = t.reverse = 0;
        else if (a == 1) t.bold = 1;
        else if (a == 22) t.bold = 0;
        else if (a == 7) t.reverse = 1;
        else if (a == 27) t.reverse = 0;
        else if (a >= 30 && a < 38) t.fg = a - 30;
        else if (a == 39) t.fg = 7;
        else if (a >= 40 && a < 48) t.bg = a - 40;
        else if (a == 49) t.bg = 0;
        else if (a >= 90 && a < 98) t.fg = a - 82;
        else if (a >= 100 && a < 108) t.bg = a - 92;
    }
}

static void sequence(u8 c) {
    int a = t.arg[0], n = a ? a : 1, x;
    t.state = 0;
    if (c != 'm') t.wrap = 0;
    if (t.question) {
        if (c == 'h' || c == 'l') if (a == 25) t.hidden = c == 'l';
        return;
    }
    switch (c) {
    case 'A': t.y = clamp(t.y - n, ROWS - 1); break;
    case 'B': case 'e': t.y = clamp(t.y + n, ROWS - 1); break;
    case 'C': case 'a': t.x = clamp(t.x + n, COLUMNS - 1); break;
    case 'D': t.x = clamp(t.x - n, COLUMNS - 1); break;
    case 'E': t.x = 0, t.y = clamp(t.y + n, ROWS - 1); break;
    case 'F': t.x = 0, t.y = clamp(t.y - n, ROWS - 1); break;
    case 'G': case '`': t.x = clamp(n - 1, COLUMNS - 1); break;
    case 'd': t.y = clamp(n - 1, ROWS - 1); break;
    case 'H': case 'f': t.y = clamp(n - 1, ROWS - 1), t.x = clamp((t.n ? t.arg[1] : 1) - 1, COLUMNS - 1); break;
    case 'J':
        if (a == 0) clear(t.y, t.x, COLUMNS);
        if (a == 1) clear(t.y, 0, t.x + 1);
        for (x = 0; x < ROWS; x++) if (a >= 2 || (a == 0 && x > t.y) || (a == 1 && x < t.y)) clear(x, 0, COLUMNS);
        break;
    case 'K': clear(t.y, a ? 0 : t.x, a == 1 ? t.x + 1 : COLUMNS); break;
    case 'L': if (t.y >= t.first && t.y <= t.last) scroll_down(t.y, t.last, n); break;
    case 'M': if (t.y >= t.first && t.y <= t.last) scroll_up(t.y, t.last, n); break;
    case 'S': scroll_up(t.first, t.last, n); break;
    case 'T': scroll_down(t.first, t.last, n); break;
    case 'P': for (x = t.x; x < COLUMNS; x++) set(t.y, x, x + n < COLUMNS ? cells[ring(t.y)][x + n] : blank()); break;
    case '@': for (x = COLUMNS - 1; x >= t.x; x--) set(t.y, x, x - n >= t.x ? cells[ring(t.y)][x - n] : blank()); break;
    case 'X': clear(t.y, t.x, clamp(t.x + n, COLUMNS)); break;
    case 'm': colours(); break;
    case 'r':
        t.first = clamp(n - 1, ROWS - 2), t.last = clamp((t.n && t.arg[1] ? t.arg[1] : ROWS) - 1, ROWS - 1);
        if (t.last <= t.first) t.first = 0, t.last = ROWS - 1;
        t.x = t.y = 0;
        break;
    case 's': t.saved_x = t.x, t.saved_y = t.y; break;
    case 'u': t.x = t.saved_x, t.y = t.saved_y; break;
    }
}

/* The few characters past ASCII there is a picture for. */
static u32 unicode(int c) {
    static const u8 arrows[] = {LEFT, UP, RIGHT, DOWN};
    if (c == 0x2580) return UPPER;
    if (c == 0x2584) return LOWER;
    if (c == 0x2588) return FULL;
    if (c >= 0x2591 && c <= 0x2593) return SHADE;
    if (c >= 0x2190 && c <= 0x2193) return arrows[c - 0x2190];
    if (c == 0x2500) return '-';
    if (c == 0x2502) return '|';
    if (c > 0x2500 && c < 0x2580) return '+';
    if (c == 0x2018 || c == 0x2019) return '\'';
    return '?';
}

static void take(u8 c) {
    if (t.utf_left) {
        if ((c & 0xC0) == 0x80) {
            t.utf = t.utf << 6 | (c & 63);
            if (!--t.utf_left) show(unicode(t.utf));
            return;
        }
        t.utf_left = 0;
    }
    if (c == 27) { t.state = 1; return; }
    if (t.state == 1) {
        t.state = 0;
        if (c == '[') t.state = 2, t.n = 0, t.arg[0] = 0, t.question = 0;
        else if (c == ']') t.state = 3;
        else if (c == '(' || c == ')') t.state = 4;
        else if (c == '7') t.saved_x = t.x, t.saved_y = t.y;
        else if (c == '8') t.x = t.saved_x, t.y = t.saved_y, t.wrap = 0;
        else if (c == 'M') { if (t.y == t.first) scroll_down(t.first, t.last, 1); else if (t.y) t.y--; }
        else if (c == 'c') t.arg[0] = t.n = 0, colours(), t.arg[0] = 2, sequence('J'), t.x = t.y = 0;
        return;
    }
    if (t.state == 2 && c >= 32) {
        if (c >= '0' && c <= '9') { if (t.arg[t.n] < 1000) t.arg[t.n] = t.arg[t.n] * 10 + c - '0'; }
        else if (c == ';') { if (t.n < 7) t.arg[++t.n] = 0; }
        else if (c == '?') t.question = 1;
        else if (c >= '@') sequence(c);
        return;
    }
    if (t.state == 3) { if (c == 7) t.state = 0; return; }  /* a title */
    if (t.state == 4) { t.state = 0; return; }
    switch (c) {
    case 7: return;
    case 8: t.wrap = 0; if (t.x) t.x--; return;
    case 9: t.x = clamp((t.x | 7) + 1, COLUMNS - 1); return;
    case 10: case 11: case 12: line_feed(); t.wrap = 0; return;
    case 13: t.x = 0, t.wrap = 0; return;
    }
    if (c < 32 || c == 127) return;
    if (c < 128) show(c);
    else if (c >= 0xF0) t.utf = c & 7, t.utf_left = 3;
    else if (c >= 0xE0) t.utf = c & 15, t.utf_left = 2;
    else if (c >= 0xC0) t.utf = c & 31, t.utf_left = 1;
}

void console_put(const u8 *text, u32 size) {
    cursor(0);
    while (size--) take(*text++);
    cursor(1);
    k.back = 0;
}

void console_message(const char *text) {
    u32 n = 0;
    while (text[n]) n++;
    console_put((const u8 *)text, n);
}

/* --- the keyboard --- */

static const char plain[4][13] = {"1234567890-=", "qwertyuiop[]", "asdfghjkl;'\\", "zxcvbnm,./`~"};
static const char shifted[4][13] = {"!@#$%^&*()_+", "QWERTYUIOP{}", "ASDFGHJKL:\"|", "ZXCVBNM<>?~`"};
static const struct { char name[6]; u8 at, wide; char sends[7]; } words[2][8] = {
    {{"esc", 0, 6, "\033"}, {"tab", 6, 6, "\t"}, {"ctrl", 12, 6, ""}, {"space", 18, 10, " "}, {"\204", 28, 5, "\033[D"},
     {"\205", 33, 5, "\033[B"}, {"\206", 38, 5, "\033[A"}, {"\207", 43, 5, "\033[C"}},
    {{"ls", 0, 6, "ls "}, {"cat", 6, 6, "cat "}, {"cd", 12, 6, "cd "}, {"vi", 18, 6, "vi "}, {"ps", 24, 6, "ps\r"},
     {"free", 30, 6, "free\r"}, {"fetch", 36, 7, "fetch\r"}, {"^C", 43, 5, "\003"}}};

static int columns(int row) { return row < 4 ? 12 : 8; }

static void draw_key(int row, int column, u32 shift) {
    int on = row == k.row && column == k.column;
    u32 colour = on ? 0x0B00 : row & 1 ? 0xF800 : 0xF700;
    if (on) colour = 0x9F00;
    if (row < 4) {
        u32 c = (u8)(shift ? shifted : plain)[row][column];
        int x = column * 4;
        draw(KEY_TILES, row, x, ' ' | colour), draw(KEY_TILES, row, x + 1, c | colour);
        draw(KEY_TILES, row, x + 2, ' ' | colour), draw(KEY_TILES, row, x + 3, ' ' | colour);
        return;
    }
    const char *name = words[row - 4][column].name;
    int x = words[row - 4][column].at, wide = words[row - 4][column].wide;
    if (row == 4 && column == 2 && k.control && !on) colour = 0xE000;
    for (int i = 0; i < wide; i++) {
        u32 c = i && i < wide - 1 && *name ? (u8)*name++ : ' ';
        draw(KEY_TILES, row, x + i, c | colour);
    }
}

static void draw_keys(u32 shift) {
    for (int row = 0; row < KEY_ROWS; row++) for (int c = 0; c < columns(row); c++) draw_key(row, c, shift);
}

static int send(const char *text) {
    int any = 0;
    for (; *text; text++) {
        if (fifo_in - fifo_out >= sizeof fifo) break;
        fifo[fifo_in % sizeof fifo] = (u8)*text;
        fifo_in++;
        any = 1;
    }
    return any;
}

int key_get(void) {
    if (fifo_in == fifo_out) return -1;
    int c = fifo[fifo_out % sizeof fifo];
    fifo_out++;
    return c;
}

static int press(u32 shift) {
    char one[2] = {0, 0};
    if (k.row > 3) {
        if (k.row == 4 && k.column == 2) { k.control ^= 1; draw_key(4, 2, 0); return 0; }
        return send(words[k.row - 4][k.column].sends);
    }
    one[0] = (shift ? shifted : plain)[k.row][k.column];
    if (k.control) {
        one[0] &= 31;
        k.control = 0;
        draw_key(4, 2, 0);
    }
    return send(one);
}

static int around(int v, int n) { return v < 0 ? v + n : v >= n ? v - n : v; }

static void go(int rows, int by, u32 shift) {
    int row = k.row, column = k.column;
    if (rows) {
        k.row = around(row + rows, KEY_ROWS);
        if (columns(row) != columns(k.row)) k.column = columns(k.row) == 8 ? column * 43 >> 6 : column * 3 >> 1;
    } else k.column = around(column + by, columns(row));
    draw_key(row, column, shift);
    draw_key(k.row, k.column, shift);
}

/* Once a frame, in the interrupt: a key Linux is to be told of? */
int console_frame(void) {
    enum { A = 1, B = 2, SELECT = 4, START = 8, E = 16, W = 32, N = 64, S_ = 128, R = 256, L = 512 };
    u32 held = ~REG16(0x130) & 0x3FF, hit = held & ~k.held, shift = held & L, any = 0;
    if ((held ^ k.held) & L && k.shown) draw_keys(shift);
    if (held != k.held) k.frames = 0;
    else if (held && ++k.frames >= 20 && !(k.frames & 3)) hit |= held & (E | W | N | S_ | B | (k.row < 4 ? A : 0) | R);
    k.held = held;
    if (hit & SELECT) {
        k.shown ^= 1;
        REG16(0) = k.shown ? 0x300 : 0x100;
        if (k.shown) draw_keys(shift);
    }
    if (k.shown) {
        if (hit & N) go(-1, 0, shift);
        if (hit & S_) go(1, 0, shift);
        if (hit & W) go(0, -1, shift);
        if (hit & E) go(0, 1, shift);
        if (hit & A) any |= press(shift);
        if (hit & B) any |= send("\177");
    } else if (shift) {
        if (hit & N && k.back < RING - ROWS) k.back++;
        if (hit & S_ && k.back) k.back--;
    } else {
        if (hit & N) any |= send("\033[A");
        if (hit & S_) any |= send("\033[B");
        if (hit & W) any |= send("\033[D");
        if (hit & E) any |= send("\033[C");
        if (hit & A) any |= send("\r");
        if (hit & B) any |= send("\003");
    }
    if (hit & R) any |= send(" ");
    if (hit & START) any |= send("\r");
    int down = k.shown && t.y >= ROWS - KEY_ROWS ? t.y - (ROWS - KEY_ROWS - 1) : 0;
    REG16(0x12) = (u16)((t.top + down - k.back) * 8);
    return (int)any;
}

void console_init(void) {
    static const u16 colour[16] = {                     /* the Linux console's */
#define C(r, g, b) (r >> 3 | g >> 3 << 5 | b >> 3 << 10)
        C(0, 0, 0), C(170, 0, 0), C(0, 170, 0), C(170, 85, 0), C(0, 0, 170), C(170, 0, 170), C(0, 170, 170), C(170, 170, 170),
        C(85, 85, 85), C(255, 85, 85), C(85, 255, 85), C(255, 255, 85), C(85, 85, 255), C(255, 85, 255), C(85, 255, 255), C(255, 255, 255)};
    REG16(0) = 0x80;
    for (int i = 0; i < 16; i++) PALETTE[i] = PALETTE[16 + i] = colour[i];
    /* the keyboard's own: 0 is seen through, so black is 14; keys dark, the chosen one red */
    PALETTE[16 + 15] = C(48, 48, 64), PALETTE[16 + 14] = C(255, 208, 64), PALETTE[16 + 9] = C(208, 40, 40), PALETTE[16 + 8] = C(160, 160, 184);
    PALETTE[16 + 7] = C(255, 255, 255);
    for (u32 *p = (u32 *)0x06000000; p < (u32 *)0x06010000; p++) *p = 0;
    for (int y = 0; y < 32; y++) for (int x = 0; x < 30; x++) TEXT_MAP[y * 32 + x] = (u16)(y * 30 + x);
    for (int i = 0; i < 1024; i++) KEY_MAP[i] = 511;    /* an empty tile */
    for (int y = 0; y < KEY_ROWS; y++) for (int x = 0; x < 30; x++) KEY_MAP[(20 - KEY_ROWS + y) * 32 + x] = (u16)(1 << 12 | (y * 30 + x));
    u8 *p = (u8 *)&t;
    for (u32 i = 0; i < sizeof t; i++) p[i] = 0;
    for (int y = 0; y < RING; y++) for (int x = 0; x < COLUMNS; x++) cells[y][x] = ' ' | 7 << 8;
    t.fg = 7, t.last = ROWS - 1;
    k.shown = 1, k.row = 5, k.column = 0, k.control = 0, k.back = 0;
    k.held = ~REG16(0x130) & 0x3FF;                     /* the A that answered Mom is not for Linux */
    draw_keys(0);
    REG16(8) = 31 << 8 | 1;                             /* text, tiles from 0 */
    REG16(0xA) = 30 << 8 | 2 << 2;                      /* keyboard, in front */
    REG16(0x10) = REG16(0x12) = REG16(0x14) = REG16(0x16) = 0;
    REG16(0x50) = 0;
    REG16(0) = 0x300;
}
