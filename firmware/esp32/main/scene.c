#include <stdio.h>
#include <string.h>

#include "scene.h"
#include "screen.h"

#define STRIDE (SPRITE_W / 8)
#define TEXT_MAX 22
#define DOTS 24
#define DOT_MS 900          /* a packet's time from one end of a cable to the other */
#define DOT_GAP_MS 70       /* at most one packet drawn per direction per gap */
#define LEAVE_MS 2100       /* ours flashes, returns to its ball and leaves */
#define LAND_MS 600         /* theirs drops in and lands; it wobbles until the ball opens */
#define REVEAL_MS 1600      /* theirs comes in and its ball opens */
#define RECEIVED_MS 10000   /* then it stays */
#define DATA_MS 1000        /* one data blip a second while the console runs its animation */
#define WOBBLE_MS 900       /* three rocks of a ball, as one being caught */
#define DIM_MS 60000        /* an idle radio's screen dims after a minute with nothing happening */
#define OFF_MS 600000       /* and goes dark after ten */
#define ORBIT_MS 60000      /* the idle scene moves one step of ORBIT a minute: no pixel lit for hours */
#ifndef POKELDN_FIRMWARE_VERSION
#define POKELDN_FIRMWARE_VERSION "unknown"
#endif

typedef struct {
    uint8_t w, h;
    uint8_t bits[STRIDE * SPRITE_H];
    uint8_t mask[STRIDE * SPRITE_H];   /* its body: what it hides of the picture behind it */
} sprite_t;

typedef struct {
    uint8_t show;
    uint16_t hold_s;
    char title[TEXT_MAX], line[TEXT_MAX];
} show_t;

/* Where each scene puts its parts on a panel. Every scene is drawn by one function for both panels;
   only these numbers differ. docs/hardware_esp32.md, The screen. */
typedef struct {
    int w, h;
    bool compact;           /* one title line and half-size sprites */
    int cx, cy;             /* the middle of the scene, below its title */
    int ball, ball_y;       /* the trade's ball, and its centre when it lies on the ground */
    int sprite_x;           /* the column a Pokemon stands on beside its text */
    int link_x, link_y;     /* the link: its console icon's left, and the row it runs along */
    int ball_x, link_r;     /* our ball at its other end */
    int cable_x0, cable_x1, bow, helix;     /* its strands, how far they part, and as a helix */
    int reach;              /* how far a search's rings go */
    int splash_x, splash_r, hill;           /* the idle scene's ball and ground */
} view_t;

static const view_t VIEWS[] = {
    [PANEL_128X64] = {
        .w = SCREEN_W, .h = SCREEN_H, .compact = false, .cx = 64, .cy = 34, .ball = 10, .ball_y = 48,
        .sprite_x = 96, .link_x = 0, .link_y = 33, .ball_x = 118, .link_r = 9, .cable_x0 = 29, .cable_x1 = 105,
        .bow = 9, .helix = 16, .reach = 56, .splash_x = 20, .splash_r = 11, .hill = 46,
    },
    [PANEL_72X40] = {
        .w = SMALL_W, .h = SMALL_H, .compact = true, .cx = 36, .cy = 24, .ball = 7, .ball_y = 30,
        .sprite_x = 36, .link_x = 0, .link_y = 20, .ball_x = 65, .link_r = 6, .cable_x0 = 28, .cable_x1 = 56,
        .bow = 6, .helix = 9, .reach = 32, .splash_x = 12, .splash_r = 8, .hill = 29,
    },
};

static struct {
    show_t now, next;       /* next: a lasting show that waits for a timed one to end */
    bool has_next;
    uint8_t radio_mode;     /* the last frame's, to see a session end */
    bool linked;            /* the last frame's, to hear a console seat */
    uint32_t linked_ms;     /* when it did */
    uint32_t joined_ms;     /* when a lobby's count last changed */
    uint32_t started;
    uint32_t reveal;        /* a traded show: ms after its start when theirs starts coming in */
    int32_t heard;          /* the show's ms at the last frame, for its sounds; -1 before the first */
    uint8_t sound;          /* enum scene_sound the last frame started */
    sprite_t sprite[SLOTS];
    struct {
        uint8_t stars, joined, seats;
        char code[TEXT_MAX];
    } lobby;                /* a lobby show's: its title and name are the show's title and line */
} s;

/* Packets on the link: progress 0..1000 from the console's end (dir 1) or from ours (dir -1). */
static struct {
    int16_t at[DOTS];
    int8_t dir[DOTS];
    uint32_t rx, tx, last_ms, rx_ms, tx_ms;
} d;

static uint8_t s_drawn[SCREEN_BYTES];   /* a picture on its way into the frame, moved or scaled */
static uint8_t s_panel;   /* enum scene_panel: the hardware's, kept across scene_reset */

/* Kept across scene_reset: a new host session is activity, not a new boot. */
static struct {
    bool seen, pending;
    uint32_t presses, last_ms;
} wake;

static uint32_t elapsed(uint32_t now) { return now - s.started; }

/* How far `t` is through the `length` ms that begin at `from`, 0..256. */
static int part(uint32_t t, uint32_t from, uint32_t length)
{
    if (t <= from) return 0;
    return t - from >= length ? 256 : (int)((t - from) * 256 / length);
}

static int ease(int k) { return k * k * (768 - 2 * k) >> 16; }        /* slow, fast, slow */
static int lerp(int a, int b, int k) { return a + ((b - a) * k >> 8); }

/* A ball's angle in 256ths of a turn, `t` ms into a wobble: three rocks, left, right, left, each one
   smaller. */
static int wobble(uint32_t t)
{
    static const int8_t SWING[] = {-30, 26, -18};
    if (t >= WOBBLE_MS) return 0;
    const int rock = (int)(t * 3 / WOBBLE_MS), within = (int)(t * 3 % WOBBLE_MS);
    return SWING[rock] * fb_sin(within * 128 / WOBBLE_MS) >> 7;
}

/* A fixed random number for `i`. */
static uint32_t hash(uint32_t i)
{
    i = (i ^ 0x9e3779b9u) * 2654435761u;
    i = (i ^ i >> 15) * 2246822519u;
    return i ^ i >> 13;
}

/* ---- shapes ---------------------------------------------------------------------------------- */

/* A Poke Ball turned by `angle` 256ths of a turn: a shaded top with a fixed highlight, a dark band, a
   lit bottom. `lift` > 0 opens it, the top that many pixels up. */
static void poke_ball(uint8_t *fb, int cx, int cy, int r, int angle, int lift)
{
    const int c = fb_sin(angle + 64), sn = fb_sin(angle);
    const int band = r > 6 ? 128 + r * 4 : 70, knob = r > 6 ? r * 40 : 150;   /* 128ths of a pixel */
    const int rim = knob + (r > 6 ? 170 : 110);
    const int shine = r / 2 + (r > 6), shine_r = r > 6 ? r / 4 : 0;
    fb_circle(fb, cx, cy, r + 1, true, false);
    for (int y = -r; y <= r; ++y)
        for (int x = -r; x <= r; ++x) {
            const int dd = x * x + y * y;
            if (dd > r * r + r) continue;
            const int u = x * c + y * sn, v = y * c - x * sn;
            const int py = cy + y - (v < 0 ? lift : 0);
            const int64_t knob_d = (int64_t)u * u + (int64_t)v * v;
            bool on;
            if (!lift && knob_d <= (int64_t)rim * rim) on = knob_d <= (int64_t)knob * knob;
            else if (v > -band && v < band) on = false;
            else if (dd >= r * r - r) on = true;
            else if (v < 0) {
                const int hx = x + shine, hy = y + shine;
                on = hx * hx + hy * hy <= shine_r * shine_r + shine_r || (x + y) % 2 == 0;
            } else on = x + y < r || (x + y) % 2 == 0;
            fb_pixel(fb, cx + x, py, on);
        }
}

/* A handheld with its controllers, 26x14; `t` moves the signal on its screen, 0 leaves it dark. */
static void console_icon(uint8_t *fb, int x, int y, uint32_t t)
{
    static const char ROWS[14][27] = {
        ".###.################.###.", "####.#..............#.####", "#..#.#..............#.##.#",
        "#..#.#..............#.#.##", "####.#..............#.##.#", "####.#..............#.####",
        "##.#.#..............#.####", "#.##.#..............#.####", "##.#.#..............#.#..#",
        "####.#..............#.#..#", "####.#..............#.####", "####.#..............#.####",
        "####.#..............#.####", ".###.################.###.",
    };
    for (int j = 0; j < 14; ++j)
        for (int i = 0; i < 26; ++i) fb_pixel(fb, x + i, y + j, ROWS[j][i] == '#');
    for (int k = 0; t && k < 4; ++k) {
        const int h = 5 + (fb_sin((int)(t / 5 % 256) + k * 60) * 4 >> 7);
        fb_fill(fb, x + 7 + 3 * k, y + 12 - h, 2, h, true);
    }
}

/* A ribboned box 26 wide and 17 tall below its bow, its lid `lift` pixels up. */
static void gift_box(uint8_t *fb, int cx, int bottom, int lift)
{
    fb_fill(fb, cx - 12, bottom - 12, 25, 12, false);
    for (int y = bottom - 11; y < bottom; ++y)
        for (int x = cx - 10; x <= cx + 10; ++x) fb_shade(fb, x, y, x < cx ? 8 : 5);
    fb_rect(fb, cx - 11, bottom - 12, 23, 12);
    fb_fill(fb, cx - 3, bottom - 12, 7, 12, false);
    fb_fill(fb, cx - 2, bottom - 12, 5, 12, true);
    const int top = bottom - 17 - lift;
    fb_fill(fb, cx - 14, top - 1, 29, 8, false);
    fb_fill(fb, cx - 13, top, 27, 6, true);
    fb_fill(fb, cx - 3, top, 1, 6, false);
    fb_fill(fb, cx + 3, top, 1, 6, false);
    for (int side = -1; side <= 1; side += 2) {        /* the bow's loops */
        fb_circle(fb, cx + 5 * side, top - 4, 3, true, true);
        fb_circle(fb, cx + 5 * side, top - 4, 1, true, false);
    }
    fb_fill(fb, cx - 1, top - 3, 3, 3, true);
}

/* A star with a dark rim, so it shows over a lit sprite. */
static void sparkle(uint8_t *fb, int x, int y, int size)
{
    for (int pass = 0; pass < 2; ++pass)
        for (int j = -size - 1; j <= size + 1; ++j)
            for (int i = -size - 1; i <= size + 1; ++i) {
                const int a = i < 0 ? -i : i, b = j < 0 ? -j : j;
                const bool star = a + b <= size && (!a || !b || (a == 1 && b == 1 && size > 2));
                if (star && pass) fb_pixel(fb, x + i, y + j, true);
                else if (star)
                    fb_fill(fb, x + i - 1, y + j - 1, 3, 3, false);
            }
}

/* Twinkling stars around a box: each one grows and fades on its own phase. */
static void sparkles(uint8_t *fb, int x, int y, int w, int h, uint32_t t)
{
    static const int8_t SPOTS[6][2] = {{4, 40}, {98, 14}, {2, 72}, {100, 80}, {56, 2}, {40, 96}};
    for (int i = 0; i < 6; ++i) {
        const int phase = (int)((t + i * 377) % 1200);
        if (phase < 640)
            sparkle(fb, x + SPOTS[i][0] * w / 100, y + SPOTS[i][1] * h / 100, fb_sin(phase / 5) * 4 >> 7);
    }
}

/* Light turning around (cx, cy), seen in a box: a grey `level` that fades out over `reach` pixels. */
static void sunburst(uint8_t *fb, int x0, int y0, int w, int h, int cx, int cy, uint32_t t, int level, int reach)
{
    for (int y = y0; y < y0 + h; ++y)
        for (int x = x0; x < x0 + w; ++x) {
            const int dx = x - cx, dy = y - cy, a = dx < 0 ? -dx : dx, b = dy < 0 ? -dy : dy;
            if (!(a + b)) continue;
            int turn = dy * 64 / (a + b);          /* a quarter of a turn each side of the x axis */
            if (dx < 0) turn = 128 - turn;
            if (((turn + (int)(t / 45 % 256)) & 31) >= 15) continue;
            fb_shade(fb, x, y, level - (a > b ? a + b / 2 : b + a / 2) * level / reach);
        }
}

/* Paper bits thrown up from (x, y) `t` ms ago, then falling. */
static void confetti(uint8_t *fb, int x, int y, int spread, int up, uint32_t t)
{
    if (t > 3000) return;
    for (int i = 0; i < 26; ++i) {
        const uint32_t r = hash((uint32_t)i);
        const int vx = (int)(r % 201) - 100, vy = 60 + (int)(r >> 8) % 41, ms = (int)t;
        const int px = x + vx * spread / 100 * (ms < 900 ? ms : 900) / 900 + (fb_sin(ms / 6 + i * 40) * 2 >> 7);
        const int py = y - vy * up / 100 * ms / 260 + ms * ms / 15000 * up / 24;
        if ((ms / 120 + i) % 3) fb_fill(fb, px, py, 2, 1 + i % 2, true);
        else fb_pixel(fb, px, py, true);
    }
}

/* A soft oval on the ground. */
static void ground(uint8_t *fb, int cx, int cy, int rx, int ry, int level)
{
    for (int y = -ry; y <= ry; ++y)
        for (int x = -rx; x <= rx; ++x) {
            const int d = x * x * 64 / (rx * rx) + y * y * 64 / (ry * ry);
            if (d <= 64) fb_shade(fb, cx + x, cy + y, d > 44 ? level / 2 : level);
        }
}

static void ring(uint8_t *fb, int cx, int cy, int r, int thick, int level)
{
    if (level <= 0) return;
    const int in = r - thick;
    for (int y = -r; y <= r; ++y)
        for (int x = -r; x <= r; ++x) {
            const int dd = x * x + y * y;
            if (dd <= r * r + r && (in < 0 || dd > in * in + in)) fb_shade(fb, cx + x, cy + y, level);
        }
}

/* Eight strokes around a point, `from` to `to` pixels away. */
static void strokes(uint8_t *fb, int cx, int cy, int from, int to)
{
    for (int k = 0; k < 8; ++k) {
        const int c = fb_sin(k * 32 + 64), sn = fb_sin(k * 32);
        fb_line(fb, cx + c * from / 127, cy + sn * from / 127, cx + c * to / 127, cy + sn * to / 127);
    }
}

/* Stars over a w by h sky, each one blinking on its own. */
static void stars(uint8_t *fb, int w, int h, int count, uint32_t t)
{
    for (int i = 0; i < count; ++i) {
        const uint32_t r = hash((uint32_t)i + 100);
        const int x = (int)(r % (uint32_t)w), y = (int)((r >> 10) % (uint32_t)h);
        const int phase = (int)((t / 20 + (r >> 20)) % 150);
        if (phase < 8 && i % 3 == 0) {
            fb_fill(fb, x - 1, y, 3, 1, true);
            fb_fill(fb, x, y - 1, 1, 3, true);
        } else if (phase < 120) fb_pixel(fb, x, y, true);
    }
}

/* ---- sprites --------------------------------------------------------------------------------- */

static bool bit(const uint8_t *bits, int stride, int x, int y) { return bits[y * stride + x / 8] >> (7 - x % 8) & 1; }

/* The sprite's body: all the pixels no path from its border reaches without crossing a lit one, and
   one more around them for its outline. */
static void sprite_mask(sprite_t *p)
{
    static uint8_t out[STRIDE * SPRITE_H];
    const int w = p->w, h = p->h, stride = (w + 7) / 8;
    memset(out, 0, sizeof(out));
    memset(p->mask, 0, sizeof(p->mask));
    for (bool changed = true, back = false; changed || back; back = !back) {
        if (!back) changed = false;
        for (int n = 0; n < w * h; ++n) {
            const int at = back ? w * h - 1 - n : n, x = at % w, y = at / w;
            if (bit(p->bits, stride, x, y) || bit(out, stride, x, y)) continue;
            if (x == 0 || y == 0 || x == w - 1 || y == h - 1 || bit(out, stride, x - 1, y) ||
                bit(out, stride, x + 1, y) || bit(out, stride, x, y - 1) || bit(out, stride, x, y + 1)) {
                out[y * stride + x / 8] |= 0x80 >> x % 8;
                changed = true;
            }
        }
    }
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            if (bit(out, stride, x, y)) continue;
            for (int j = y ? y - 1 : 0; j <= y + 1 && j < h; ++j)
                for (int i = x ? x - 1 : 0; i <= x + 1 && i < w; ++i)
                    p->mask[j * stride + i / 8] |= 0x80 >> i % 8;
        }
}

static int sprite_height(const view_t *v, int slot)
{
    return v->compact ? (s.sprite[slot].h + 1) / 2 : s.sprite[slot].h;
}

/* A sprite with its bottom centre at (cx, bottom), over what is behind it; a compact view draws it at
   half size, a pixel lit when two of its 2x2 block are. */
static bool sprite_draw(uint8_t *fb, const view_t *v, int slot, int cx, int bottom)
{
    const sprite_t *p = &s.sprite[slot];
    if (!p->w) return false;
    const int stride = (p->w + 7) / 8, f = v->compact ? 2 : 1;
    const int w = (p->w + f - 1) / f, h = (p->h + f - 1) / f;
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            int count = 0;
            bool body = false;
            for (int k = 0; k < f * f; ++k) {
                const int sx = f * x + (k & 1), sy = f * y + (k >> 1);
                if (sx >= p->w || sy >= p->h) continue;
                count += bit(p->bits, stride, sx, sy);
                body = body || bit(p->mask, stride, sx, sy);
            }
            if (body) fb_pixel(fb, cx - w / 2 + x, bottom - h + y, count >= f);
        }
    return true;
}

/* The sprite's plain shape in a grey `level`, centred at (cx, cy), at `size` 256ths of its size; a
   ball stands in for an empty slot. */
static void silhouette(uint8_t *fb, const view_t *v, int slot, int cx, int cy, int size, int level)
{
    const sprite_t *p = &s.sprite[slot];
    if (v->compact) size /= 2;
    if (size < 4) return;
    if (!p->w) {
        ring(fb, cx, cy, 24 * size / 256, 24, level);
        return;
    }
    const int stride = (p->w + 7) / 8, w = p->w * size / 256, h = p->h * size / 256;
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x)
            if (bit(p->mask, stride, x * 256 / size, y * 256 / size))
                fb_pixel(fb, cx - w / 2 + x, cy - h / 2 + y, fb_tone(cx - w / 2 + x, cy - h / 2 + y, level));
}

/* A dark rim two pixels wide where the shape will be drawn, so it stands out from the light. */
static void rim(uint8_t *fb, const view_t *v, int slot, int cx, int cy, int size)
{
    static const int8_t AROUND[4][2] = {{-2, 0}, {2, 0}, {0, -2}, {0, 2}};
    for (int k = 0; k < 4; ++k) silhouette(fb, v, slot, cx + AROUND[k][0], cy + AROUND[k][1], size, 0);
}

/* A Pokemon, or a ball in an empty slot. */
static void pokemon(uint8_t *fb, const view_t *v, int slot, int cx, int bottom)
{
    if (!sprite_draw(fb, v, slot, cx, bottom))
        poke_ball(fb, cx, bottom - (v->compact ? 13 : 24), v->compact ? 9 : 14, 0, 0);
}

/* ---- text ------------------------------------------------------------------------------------ */

/* One line from x0 to x1: text too long for it slides to its end and back. */
static void marquee(uint8_t *fb, int x0, int x1, int y, const char *text, bool centred, uint32_t t)
{
    const int over = fb_text_width(text, 1) - (x1 - x0);
    int x = x0;
    if (over > 0) {
        const uint32_t slide = (uint32_t)over * 40, at = t % (2 * slide + 3000);
        x -= at < 1500 ? 0 : at < 1500 + slide ? (int)((at - 1500) / 40) : at < 3000 + slide ? over
             : over - (int)((at - 3000 - slide) / 40);
    } else if (centred) x -= over / 2;
    fb_text_clip(fb, x, y, text, true, x0, x1);
}

/* Dark text on a lit tab with clipped corners, its left edge at x, 9 rows; returns its width. */
static int tab(uint8_t *fb, int x, int y, const char *text)
{
    const int w = fb_text_width(text, 1) + 6;
    fb_fill(fb, x, y, w, 9, true);
    for (int k = 0; k < 4; ++k) fb_pixel(fb, x + (k & 1) * (w - 1), y + (k >> 1) * 8, false);
    fb_text_clip(fb, x + 3, y + 1, text, false, 0, SCREEN_W);
    return w;
}

/* The full panel's header: a name, and the state in a tab. The compact one shows the tab's word. */
static void header(uint8_t *fb, const view_t *v, const char *left, const char *right)
{
    if (v->compact) {
        marquee(fb, 0, v->w, 0, right, true, 0);
        return;
    }
    const int x = v->w - fb_text_width(right, 1) - 6;
    fb_text_clip(fb, 0, 1, left, true, 0, x - 2);
    tab(fb, x, 0, right);
    for (int i = 0; i < x - 2; i += 2) fb_pixel(fb, i, 10, true);
}

/* A Pokemon's name in the left column: large when it fits, else on up to two lines. */
static void name_block(uint8_t *fb, int y, const char *text)
{
    char line[TEXT_MAX + 1];
    const int n = (int)strlen(text), cols = 10;
    if (n <= 5) { fb_text_big(fb, 0, y, text, true); return; }
    if (n <= cols) { fb_text(fb, 0, y + 3, text); return; }
    int cut = cols;
    while (cut > 0 && text[cut] != ' ') --cut;
    if (cut == 0) cut = cols;
    snprintf(line, sizeof(line), "%.*s", cut, text);
    fb_text(fb, 0, y, line);
    while (text[cut] == ' ') ++cut;
    snprintf(line, sizeof(line), "%.*s", cols, text + cut);
    fb_text(fb, 0, y + 9, line);
}

/* ---- packets --------------------------------------------------------------------------------- */

static void dot_spawn(int dir)
{
    for (int i = 0; i < DOTS; ++i)
        if (!d.dir[i]) {
            d.dir[i] = (int8_t)dir;
            d.at[i] = 0;
            return;
        }
}

/* One packet per frame the radio counted, thinned to one per DOT_GAP_MS per direction. */
static void dots_step(uint32_t rx, uint32_t tx, uint32_t now)
{
    const uint32_t dt = d.last_ms ? now - d.last_ms : 0;
    d.last_ms = now;
    for (int i = 0; i < DOTS; ++i)
        if (d.dir[i] && (d.at[i] += (int16_t)(dt * 1000 / DOT_MS)) >= 1000) d.dir[i] = 0;
    if (rx != d.rx && now - d.rx_ms >= DOT_GAP_MS) { dot_spawn(1); d.rx_ms = now; d.rx = rx; }
    if (tx != d.tx && now - d.tx_ms >= DOT_GAP_MS) { dot_spawn(-1); d.tx_ms = now; d.tx = tx; }
}

/* The link's two strands from x0 to x1: one bows up and carries what comes in, one bows down with what
   goes out; `turn` twists them into a turning helix. */
typedef struct {
    int x0, x1, y, bow;
    bool helix;
    uint32_t t;
} strands_t;

static int strand_y(const strands_t *l, int x, int dir)
{
    const int along = x - l->x0, left = l->x1 - x, w = l->x1 - l->x0;
    if (!l->helix) return l->y - dir * (fb_sin(along * 128 / w) * l->bow >> 7);
    const int end = along < left ? along : left, bow = end < 12 ? l->bow * end / 12 : l->bow;
    return l->y - dir * (fb_sin(along * 5 + (int)(l->t / 6 % 256)) * bow >> 7);
}

static void strands(uint8_t *fb, const strands_t *l)
{
    for (int x = l->x0; l->helix && x <= l->x1; x += 6) {      /* the rungs, a gap where the strands cross */
        const int a = strand_y(l, x, 1), b = strand_y(l, x, -1);
        for (int y = (a < b ? a : b) + 2; y < (a > b ? a : b) - 1; ++y)
            if (y & 1) fb_pixel(fb, x, y, true);
    }
    for (int x = l->x0; x <= l->x1; ++x)
        for (int dir = -1; dir <= 1; dir += 2) {
            const int y = strand_y(l, x, dir);
            if (!l->helix) {                                  /* dashes that flow with the packets */
                if ((x - dir * (int)(l->t / 70 % 4)) & 2) fb_pixel(fb, x, y, true);
                continue;
            }
            const bool front = fb_sin((x - l->x0) * 5 + (int)(l->t / 6 % 256) + 64) * dir > 0;
            if (front) fb_fill(fb, x, y, 1, 2, true);
            else if (x & 1) fb_pixel(fb, x, y, true);
        }
    for (int i = 0; i < DOTS; ++i) {                          /* a packet is a comet on its strand */
        const int dir = d.dir[i];
        if (!dir) continue;
        const int head = l->x0 + (l->x1 - l->x0) * (dir > 0 ? d.at[i] : 1000 - d.at[i]) / 1000;
        for (int k = 7; k >= 0; --k) {
            const int x = head - dir * k;
            if (x < l->x0 || x > l->x1) continue;
            const int y = strand_y(l, x, dir);
            if (k < 2) fb_fill(fb, x - 1, y - 1, 3, 3, true);
            else if (k < 5) fb_fill(fb, x, y - 1, 1, 2, true);
            else fb_pixel(fb, x, y, true);
        }
    }
}

/* The console, the link, and our ball, which jumps when a console has just taken its seat. */
static void link_strip(uint8_t *fb, const view_t *v, bool helix, uint32_t since, uint32_t now)
{
    const strands_t l = {.x0 = v->cable_x0, .x1 = v->cable_x1, .y = v->link_y, .bow = helix ? v->helix : v->bow,
                         .helix = helix, .t = now};
    const int k = part(since, 0, 700), hop = k < 256 ? fb_sin(k) * 7 >> 7 : 0;
    strands(fb, &l);
    console_icon(fb, v->link_x, v->link_y - 7, now % 60000 + 1);
    if (since < 700) ring(fb, v->ball_x, v->link_y, v->link_r + 2 + k / 10, 2, 12 - k / 22);
    poke_ball(fb, v->ball_x, v->link_y - (hop > 0 ? hop : 0), v->link_r, k * 2, 0);
}

/* ---- scenes ---------------------------------------------------------------------------------- */

/* A ball at rest on a hill at night, under the app's name: the whole picture repeats every minute and
   moves one step of ORBIT, so no pixel stays lit for hours. */
static void idle_scene(uint8_t *fb, const view_t *v, const scene_radio_t *r, uint32_t now)
{
    static const int8_t ORBIT[][2] = {{-1, -1}, {1, -1}, {1, 1}, {-1, 1}};
    const int8_t *o = ORBIT[now / ORBIT_MS % 4];
    const uint32_t t = now % ORBIT_MS;
    const int hill = v->hill;
    char text[24];
    stars(fb, v->w, hill - 2, v->compact ? 9 : 22, t);
    const int fall = (int)(t % 10000) - 7000;                 /* a shooting star every ten seconds */
    for (int k = 0; fall >= 0 && fall < 700 && k < 12; ++k)
        fb_shade(fb, v->w - fall * v->w / 900 + k, 2 + fall / 45 - k / 2, 16 - k);
    for (int x = 0; x < v->w; ++x) {
        const int top = hill + (fb_sin(x * 2 + 30) * 3 >> 7) + (fb_sin(x * 5) >> 6);
        for (int y = top; y < v->h; ++y) fb_pixel(fb, x, y, y == top || fb_tone(x, y, 9 - (y - top)));
        if (x * 29 % 19 < 2) {                                /* grass, leaning with the wind */
            const int lean = fb_sin((int)(t * 256 / 3000) + x * 3) > 40;
            fb_fill(fb, x, top - 1 - x % 2, 1, 1 + x % 2, true);
            fb_pixel(fb, x + lean, top - 2 - x % 2, true);
        }
    }
    const int angle = wobble(t % 4000), ball_x = v->splash_x + (angle * v->splash_r >> 6);
    poke_ball(fb, ball_x, hill - v->splash_r + 3, v->splash_r, angle, 0);
    if (t % 4000 < WOBBLE_MS + 400 && t % 4000 >= WOBBLE_MS)  /* it settles with a spark */
        sparkle(fb, v->splash_x + v->splash_r + 2, hill - 2 * v->splash_r, 1 + (int)(t % 4000 - WOBBLE_MS) / 150);
    if (!v->compact) {
        const int shine = (int)(t % 5000) / 8 - 40;
        for (int j = -1; j <= 1; ++j)
            for (int i = -1; i <= 1; ++i) fb_text_big(fb, 40 + i, 5 + j, "pokeldn", false);
        fb_text_big(fb, 40, 5, "pokeldn", true);
        for (int y = 5; y < 20; ++y) fb_fill(fb, 40 + shine - y, y, 3, 1, false);
    }
    if (r->mode == SCENE_SNIFFING)
        snprintf(text, sizeof(text), v->compact ? "%lu fr" : "%lu frames", (unsigned long)r->rx);
    else snprintf(text, sizeof(text), v->compact ? "ready" : "radio ready");
    fb_fill(fb, v->compact ? 26 : 39, v->compact ? 1 : 23, fb_text_width(text, 1) + 2, v->compact ? 19 : 9, false);
    if (v->compact) fb_text(fb, 27, 2, "pokeldn");
    fb_text(fb, v->compact ? 27 : 40, v->compact ? 12 : 24, text);
    const char *version = "v" POKELDN_FIRMWARE_VERSION;
    const int w = fb_text_width(version, 1), x = v->w - w - 2;
    fb_fill(fb, x - 2, v->h - 10, w + 4, 10, false);
    fb_text(fb, x, v->h - 8, version);
    memcpy(s_drawn, fb, SCREEN_BYTES);
    fb_clear(fb);
    for (int y = 0; y < SCREEN_H; ++y)
        for (int px = 0; px < SCREEN_W; ++px)
            if (fb_get(s_drawn, px, y)) fb_pixel(fb, px + o[0], y + o[1], true);
}

static void radio_scene(uint8_t *fb, const view_t *v, const scene_radio_t *r, uint32_t now)
{
    char text[32];
    if (r->mode == SCENE_JOINED || (r->mode == SCENE_HOSTING && r->stations)) {
        header(fb, v, r->mode == SCENE_JOINED ? "joined" : "hosting", "linked");
        link_strip(fb, v, false, now - s.linked_ms, now);
        if (v->compact) snprintf(text, sizeof(text), "%lu/%lu", (unsigned long)r->rx, (unsigned long)r->tx);
        else snprintf(text, sizeof(text), "in %lu  out %lu", (unsigned long)r->rx, (unsigned long)r->tx);
        marquee(fb, 0, v->w, v->h - 8, text, true, 0);
        return;
    }
    if (r->mode == SCENE_JOINING || r->mode == SCENE_HOSTING) {
        const int angle = wobble(now % 3000), r_ball = v->compact ? 7 : 10;
        stars(fb, v->w, v->h, v->compact ? 8 : 24, now);
        for (int k = 0; k < 3; ++k) {                         /* the call goes out and fades */
            const int wave = (int)((now + (uint32_t)k * 800) % 2400);
            ring(fb, v->cx, v->cy, r_ball + wave * v->reach / 2400, wave < 900 ? 3 : 2, 15 - wave / 170);
        }
        fb_circle(fb, v->cx, v->cy, r_ball + 2, true, false);
        poke_ball(fb, v->cx + (angle * r_ball >> 6), v->cy, r_ball, angle, 0);
        fb_fill(fb, 0, 0, v->w, v->compact ? 9 : 12, false);
        header(fb, v, "pokeldn", r->mode == SCENE_JOINING ? "joining" : "hosting");
        if (!v->compact) {
            fb_fill(fb, 0, 55, SCREEN_W, 9, false);
            marquee(fb, 0, v->w, 57, r->mode == SCENE_JOINING ? "looking for a console" : "waiting for a console",
                    true, 0);
        }
        return;
    }
    idle_scene(fb, v, r, now);
}

static void trade_scene(uint8_t *fb, const view_t *v, uint32_t now)
{
    const uint32_t t = elapsed(now);
    const int grow = ease(part(t, 100, 350)), bob = (int)(t / 500 % 2);
    const int cx = v->sprite_x, h = sprite_height(v, SLOT_OURS), mid = lerp(v->cy, v->h - h / 2, grow);
    ground(fb, cx, v->h - 4, 30 >> v->compact, 4, 9);
    if (t < 450) silhouette(fb, v, SLOT_OURS, cx, mid, grow, 16);
    else pokemon(fb, v, SLOT_OURS, cx, v->h - bob);
    if (t < 600) ring(fb, cx, v->cy, part(t, 0, 600) * (v->compact ? 18 : 34) / 256, 3, 14 - (int)t / 45);
    if (v->compact) {
        fb_fill(fb, 0, 0, v->w, 8, false);
        marquee(fb, 0, v->w, 0, s.now.line[0] ? s.now.line : "offering", true, t);
        return;
    }
    fb_text_clip(fb, 0, 1, s.now.title[0] ? s.now.title : "trade", true, 0, 60);
    for (int i = 0; i < 60; i += 2) fb_pixel(fb, i, 10, true);
    tab(fb, 0, 14, "offering");
    name_block(fb, 27, s.now.line);
    const strands_t l = {.x0 = 28, .x1 = 60, .y = 55, .bow = 4, .t = now};
    console_icon(fb, 0, 48, t + 1);
    strands(fb, &l);
}

static void five_star(uint8_t *fb, int x, int y)
{
    static const uint8_t ROWS[7] = {0x08, 0x08, 0x7f, 0x3e, 0x1c, 0x36, 0x22};
    for (int j = 0; j < 7; ++j)
        for (int i = 0; i < 7; ++i) fb_pixel(fb, x + i, y + j, ROWS[j] >> i & 1);
}

/* A raid's den: its Pokemon in the light, its name, its stars, a ball per seat and the Link Code. */
static void lobby_scene(uint8_t *fb, const view_t *v, uint32_t now)
{
    const uint32_t t = elapsed(now);
    char text[12];
    const int width = v->compact ? v->w : 61;
    if (!v->compact) {
        for (int x = 64; x < SCREEN_W; ++x) {                 /* a column of light rising from the den */
            const int off = x < 96 ? 96 - x : x - 96;
            const int streak = (int)((hash((uint32_t)x / 2) + t / 40) % 64);
            for (int y = 0; y < SCREEN_H; ++y)
                fb_shade(fb, x, y, 5 - off / 7 + ((y + streak) % 64 < 14 ? 5 : 0));
        }
        const int bottom = 64 - (int)(t / 500 % 2), h = sprite_height(v, SLOT_OURS);
        rim(fb, v, SLOT_OURS, 96, bottom - h + h / 2, 256);
        pokemon(fb, v, SLOT_OURS, 96, bottom);
        marquee(fb, 0, width, 1, s.now.title, false, t);
        for (int i = 0; i < 60; i += 2) fb_pixel(fb, i, 10, true);
    }
    int y = v->compact ? 0 : 14;
    const int step = v->compact ? 10 : 12;
    if (s.now.line[0]) { marquee(fb, 0, width, y, s.now.line, v->compact, t); y += step; }
    const int left = v->compact ? (v->w - 9 * s.lobby.stars + 2) / 2 : 0;
    for (int i = 0; i < s.lobby.stars; ++i)                   /* they drop in one by one, then twinkle in turn */
        if (t > 200u + 120u * (uint32_t)i)
            five_star(fb, left + 9 * i > 55 && !v->compact ? 54 : left + 9 * i, y - ((int)(t / 120 % 20) == i));
    if (s.lobby.stars) y += step;
    const int seats = v->compact ? 14 : 0;
    for (int i = 0; i < s.lobby.seats; ++i) {
        const int cx = seats + 4 + 11 * i, cy = y + 4;
        const uint32_t since = now - s.joined_ms;
        const bool fresh = i == s.lobby.joined - 1 && since < 600;
        if (i < s.lobby.joined) poke_ball(fb, cx, cy - (fresh ? fb_sin((int)since * 128 / 600) * 5 >> 7 : 0), 4,
                                          fresh ? (int)since * 256 / 600 : 0, 0);
        else {                                                /* an empty seat, the next one blinking */
            fb_circle(fb, cx, cy, 4, false, true);
            if (i == s.lobby.joined && t / 400 % 2) fb_fill(fb, cx - 1, cy - 1, 3, 3, true);
        }
    }
    snprintf(text, sizeof(text), "%u/%u", (unsigned)s.lobby.joined, (unsigned)s.lobby.seats);
    fb_text(fb, seats + 11 * s.lobby.seats + 3, y + 1, text);
    y += step + (v->compact ? 0 : 1);
    if (!s.lobby.code[0]) return;
    if (v->compact) marquee(fb, 0, width, y + 1, s.lobby.code, true, t);
    else if (strlen(s.lobby.code) <= 9) tab(fb, 0, y, s.lobby.code);
    else marquee(fb, 0, width, y, s.lobby.code, false, t);
}

/* Where theirs is `k` ms after it left the link: it drops, bounces once and lies on the ground. */
static void landing(const view_t *v, int k, int *x, int *y)
{
    const int high = v->compact ? 6 : 14, fall = k * 256 / 380, up = (k - 380) * 256 / (LAND_MS - 380);
    *x = k < 380 ? lerp(-12, v->cx - 6, fall) : k < LAND_MS ? lerp(v->cx - 6, v->cx, up) : v->cx;
    *y = k < 380 ? lerp(2, v->ball_y, fall * fall >> 8)
       : k < LAND_MS ? v->ball_y - (fb_sin(up / 2) * high >> 7) : v->ball_y;
}

static void traded_scene(uint8_t *fb, const view_t *v, uint32_t now)
{
    const uint32_t t = elapsed(now);
    const int cx = v->cx, r = v->ball, floor_y = v->ball_y + r;
    if (t < 1100) {   /* ours steps up, turns to light, and goes back into its ball */
        const int h = sprite_height(v, SLOT_OURS), x = lerp(v->sprite_x, cx, ease(part(t, 0, 300)));
        const int in = ease(part(t, 700, 280));
        ground(fb, x, v->h - 4, 30 >> v->compact, 4, 9);
        if (t < 400 || (t < 700 && t / 75 % 2 == 0)) pokemon(fb, v, SLOT_OURS, x, v->h);
        else if (t < 700) silhouette(fb, v, SLOT_OURS, x, v->h - h / 2, 256, 16);
        else {
            if (t < 980) sunburst(fb, 0, 0, v->w, v->h, cx, v->ball_y, t * 3, 11, 80);
            poke_ball(fb, cx, v->ball_y, r, 0, t < 980 ? 3 : 0);
            if (t < 980) silhouette(fb, v, SLOT_OURS, cx, lerp(v->h - h / 2, v->ball_y, in), 256 - in, 16);
            else strokes(fb, cx, v->ball_y, r + 3 + (int)(t - 980) / 25, r + 7 + (int)(t - 980) / 14);
        }
        fb_fill(fb, 0, 0, v->w, 9, false);
        marquee(fb, 0, v->w, 1, "see you!", true, 0);
    } else if (t < LEAVE_MS) {   /* a crouch, then up and away through the link */
        ground(fb, cx, floor_y + 1, r + 2, 2, 9);
        for (int i = 0; i < 9; ++i) {                         /* the air rushes past */
            const uint32_t n = hash((uint32_t)i + 40);
            const int x = v->w + 20 - (int)((n + (t - 1100) / 3) % (uint32_t)(v->w + 40));
            if (t > 1350) fb_line(fb, x, (int)(n >> 9) % v->h, x + 9, (int)(n >> 9) % v->h - 3);
        }
        for (int k = 4; k >= 0; --k) {                        /* the ball, after its fading trail */
            const uint32_t at = t - 1100 > 45u * (uint32_t)k ? t - 1100 - 45u * (uint32_t)k : 0;
            const int up = part(at, 200, 760), dip = at < 200 ? fb_sin((int)at * 128 / 200) * 4 >> 7 : 0;
            const int x = lerp(cx, v->w + 24, up * up >> 8), y = lerp(v->ball_y + dip, -10, up);
            if (k && up) ring(fb, x, y, r - k, r, 11 - 2 * k);
            else if (!k) poke_ball(fb, x, y, r, up * 2, 0);
        }
    } else if (t < s.reveal) {   /* the exchange, for as long as the console's animation runs */
        static const char *const TITLE[] = {"trading", "trading.", "trading..", "trading..."};
        if (v->compact) header(fb, v, "", TITLE[t / 400 % 4]);
        else {
            fb_text(fb, 0, 1, TITLE[t / 400 % 4]);
            for (int i = 0; i < v->w; i += 2) fb_pixel(fb, i, 10, true);
        }
        if (t / 60 % 3 == 0) dot_spawn(t / 180 % 2 ? 1 : -1);
        link_strip(fb, v, true, 60000, now);
    } else if (t < s.reveal + 1000) {   /* theirs drops in from the link, bounces, and rocks */
        const int k = (int)(t - s.reveal), land = k - LAND_MS;
        int x, y;
        landing(v, k, &x, &y);
        ground(fb, cx, floor_y + 1, r + 4 + (v->ball_y - y) / 8, 3, k > 200 ? 9 : 5);
        for (int n = 4; n > 0 && k < 380; --n) {
            int px, py;
            landing(v, k > 40 * n ? k - 40 * n : 0, &px, &py);
            ring(fb, px, py, r - n, r, 11 - 2 * n);
        }
        if (k >= 380 && k < 620)                              /* dust where it hits */
            for (int side = -1; side <= 1; side += 2)
                ring(fb, cx - 6 + side * (r + (k - 380) / 16), floor_y - (k - 380) / 60, 3, 3, 12 - (k - 380) / 22);
        const int angle = land > 0 ? wobble((uint32_t)land * WOBBLE_MS / (1000 - LAND_MS)) : k * 256 / LAND_MS;
        poke_ball(fb, x + (land > 0 ? angle * r >> 6 : 0), y, r, angle, 0);
    } else if (t < s.reveal + REVEAL_MS) {   /* the ball opens and theirs grows out of the light */
        const int k = (int)(t - s.reveal - 1000), h = sprite_height(v, SLOT_THEIRS);
        const int grow = ease(part((uint32_t)k, 200, 350));
        sunburst(fb, 0, 0, v->w, v->h, cx, v->ball_y, (uint32_t)k * 4, k < 300 ? 8 + k / 40 : 15 - (k - 300) / 50, 90);
        if (k < 420) poke_ball(fb, cx, v->ball_y, r, 0, 1 + k / 25);
        if (k < 260) ring(fb, cx, v->ball_y, k * (v->compact ? 26 : 46) / 260, 6, 16);
        const int mid = lerp(v->ball_y, v->h - h / 2, grow);
        rim(fb, v, SLOT_THEIRS, cx, mid, grow);
        silhouette(fb, v, SLOT_THEIRS, cx, mid, grow, 16);
    } else {   /* it takes its colours, steps aside, and its name comes in */
        const uint32_t k = t - s.reveal - REVEAL_MS;
        const int h = sprite_height(v, SLOT_THEIRS), aside = ease(part(k, 350, 350));
        const int x = lerp(cx, v->sprite_x, aside), text = lerp(-64, 0, ease(part(k, 450, 350)));
        const int bottom = v->h - (k > 900 && k / 500 % 2);
        sunburst(fb, 0, 0, v->w, v->h, x, v->h / 2, t, 9, lerp(80, v->compact ? 34 : 58, aside));
        if (!v->compact) fb_fill(fb, 0, 0, lerp(0, 62, aside), v->h, false);
        rim(fb, v, SLOT_THEIRS, x, bottom - h + h / 2, 256);
        pokemon(fb, v, SLOT_THEIRS, x, bottom);
        if (k < 300 && k / 60 % 2 == 0) silhouette(fb, v, SLOT_THEIRS, x, v->h - h / 2, 256, 16);
        if (v->compact) {
            sparkles(fb, 14, 10, 44, 30, t);
            fb_fill(fb, 0, 0, v->w, 9, false);
            marquee(fb, 0, v->w, 0, s.now.line[0] ? s.now.line : "received", true, k);
            return;
        }
        if (k > 700) sparkles(fb, 68, 4, 56, 56, t);
        else confetti(fb, cx, 40, 60, 30, k + 100);
        if (k < 450) return;
        fb_text_clip(fb, text, 1, s.now.title[0] ? s.now.title : "trade", true, 0, 60);
        for (int i = 0; i < 60 + text; i += 2) fb_pixel(fb, i, 10, true);
        tab(fb, text, 16, "received!");
        if (k > 800) name_block(fb, 32, s.now.line);
    }
}

/* A Wonder Card, 58x48, or 38x31 on the compact panel: a frame, a soft floor, and a light that crosses
   it. */
static void card(uint8_t *fb, const view_t *v, int x, int y, uint32_t t)
{
    const int w = v->compact ? 38 : 58, h = v->compact ? 31 : 48, shine = (int)(t % 2600) / 8 - 60;
    fb_fill(fb, x, y, w, h, false);
    for (int j = 2; j < h - 2; ++j)
        for (int i = 2; i < w - 2; ++i) {
            const int across = i + j / 2 - shine;
            fb_shade(fb, x + i, y + j, across >= 0 && across < 6 ? 7 : (j - h * 5 / 8) / 3);
        }
    fb_rect(fb, x, y, w, h);
    if (!v->compact) {
        fb_rect(fb, x + 2, y + 2, w - 4, h - 4);
        for (int k = 0; k < 4; ++k)                           /* studs in the corners */
            fb_fill(fb, x + 1 + (k & 1) * (w - 6), y + 1 + (k >> 1) * (h - 6), 4, 4, true);
    }
    for (int k = 0; k < 4; ++k) fb_pixel(fb, x + (k & 1) * (w - 1), y + (k >> 1) * (h - 1), false);
    if (!sprite_draw(fb, v, SLOT_GIFT, x + w / 2, y + h - (v->compact ? 2 : 4)))
        gift_box(fb, x + w / 2, y + h - (v->compact ? 4 : 11), 0);
}

static void gift_scene(uint8_t *fb, const view_t *v, uint32_t now)
{
    const uint32_t t = elapsed(now);
    const int bob = fb_sin((int)(t / 10 % 256)) * 3 >> 8, up = lerp(v->h, 0, ease(part(t, 0, 450)));
    if (v->compact) {
        card(fb, v, 17, 9 + (bob > 0 ? 0 : bob) + up, t);
        fb_fill(fb, 0, 0, v->w, 8, false);
        marquee(fb, 0, v->w, 0, s.now.line[0] ? s.now.line : s.now.title[0] ? s.now.title : "Mystery Gift", true, t);
        return;
    }
    card(fb, v, 0, 14 + bob + up, t);
    sparkles(fb, 2, 16 + up, 54, 44, t);
    header(fb, v, s.now.title[0] ? s.now.title : "Mystery Gift", "gift");
    if (t > 350) {
        char line[TEXT_MAX + 1];                              /* up to three lines of ten beside the card */
        const char *p = s.now.line;
        for (int row = 0; row < 3 && *p; ++row) {
            int n = (int)strlen(p) <= 10 ? (int)strlen(p) : 10;
            if (p[n]) for (int k = n; k > 0; --k) if (p[k] == ' ') { n = k; break; }
            snprintf(line, sizeof(line), "%.*s", n, p);
            fb_text(fb, 64, 16 + 10 * row, line);
            p += n;
            while (*p == ' ') ++p;
        }
    }
    const strands_t l = {.x0 = 64, .x1 = 98, .y = 55, .bow = 4, .t = now};
    strands(fb, &l);
    console_icon(fb, 102, 48, t + 1);
}

static void gifted_scene(uint8_t *fb, const view_t *v, uint32_t now)
{
    const uint32_t t = elapsed(now);
    if (t < 900) {   /* the card spins, shrinks, and flies into the console */
        const int w = v->compact ? 38 : 58, h = v->compact ? 31 : 48;
        const int k = part(t, 0, 760), go = ease(k), size = 256 - go * 220 / 256, turn = fb_sin(k * 2 + 64);
        const int cx = lerp(v->compact ? 36 : 29, v->w - 14, go), away = v->compact ? 24 : 38;
        const int cy = lerp(v->compact ? 24 : 38, away, go) - (fb_sin(go / 2) * 10 >> 7);
        const int wide = w * size / 256 * (turn < 0 ? -turn : turn) / 127, tall = h * size / 256;
        fb_clear(s_drawn);
        card(s_drawn, v, 0, 0, t);
        console_icon(fb, v->w - 27, away - 7, t + 1);
        for (int n = 1; n < 6; ++n) {                         /* the light it leaves behind */
            const int back = go - 14 * n;
            if (back > 0) sparkle(fb, lerp(v->compact ? 36 : 29, v->w - 14, back),
                                  away - (fb_sin(back / 2) * 10 >> 7) + (int)(hash((uint32_t)n) % 13) - 6, 3 - n / 2);
        }
        if (t >= 760) {
            strokes(fb, v->w - 14, away, 12 + (int)(t - 760) / 20, 15 + (int)(t - 760) / 10);
            return;
        }
        for (int y = 0; y < tall; ++y)
            for (int x = 0; x < wide; ++x)
                fb_pixel(fb, cx - wide / 2 + x, cy - tall / 2 + y,
                         turn < 0 ? ((x + y) & 3) == 0 || !x || !y || x == wide - 1 || y == tall - 1
                                  : fb_get(s_drawn, x * w / wide, y * h / tall));
        return;
    }
    const uint32_t k = t - 900;   /* a box drops in and bursts open */
    const int bottom = v->compact ? 39 : 53, drop = part(k, 0, 220);
    const int land = k >= 220 && k < 400 ? fb_sin((int)(k - 220) * 128 / 180) * 4 >> 7 : 0;
    const int open = part(k, 450, 350), lift = (open * (v->compact ? 4 : 9) >> 8) + (open == 256 ? fb_sin((int)(k / 8 % 256)) * 2 >> 7 : 0);
    sunburst(fb, 0, v->compact ? 9 : 22, v->w, v->compact ? 31 : 33, v->cx, bottom - 10, t, open * 10 >> 8, 60);
    ground(fb, v->cx, bottom, 18, 2, 9);
    gift_box(fb, v->cx, lerp(-4, bottom, drop * drop >> 8) - land, lift);
    if (k > 450) confetti(fb, v->cx, bottom - 14, v->compact ? 34 : 60, v->compact ? 16 : 26, (k - 450) % 3200);
    if (v->compact) {
        fb_fill(fb, 0, 0, v->w, 9, false);
        marquee(fb, 0, v->w, 0, "delivered!", true, 0);
        return;
    }
    fb_fill(fb, 0, 0, SCREEN_W, 18, false);
    static const char WORD[] = "delivered!";
    for (int i = 0; i < 10; ++i) {                            /* the letters hop in one after another */
        const uint32_t from = 40u * (uint32_t)i, wave = (k + 3000 - from) % 3000;
        const char letter[2] = {WORD[i], 0};
        const int hop = wave < 300 ? fb_sin((int)wave * 128 / 300) * 3 >> 7 : 0;
        if (k >= from) fb_text_big(fb, 5 + 12 * i, 4 - hop, letter, true);
    }
    fb_fill(fb, 0, 55, SCREEN_W, 9, false);
    marquee(fb, 0, SCREEN_W, 57, s.now.line, true, k);
}

/* The compact view drawn at the origin, moved into the panel's window; what fell outside it is dropped. */
static void to_window(uint8_t *fb)
{
    memcpy(s_drawn, fb, SCREEN_BYTES);
    fb_clear(fb);
    for (int y = 0; y < SMALL_H; ++y)
        for (int x = 0; x < SMALL_W; ++x)
            if (fb_get(s_drawn, x, y)) fb_pixel(fb, SMALL_X + x, SMALL_Y + y, true);
}

/* ---- sounds ---------------------------------------------------------------------------------- */

/* True when `at` ms into the show falls in this frame: after the last frame's ms, up to `t`. */
static bool due(int64_t at, uint32_t t) { return at > s.heard && at <= (int64_t)t; }

/* The cue a show's frame at `t` ms starts, the latest when two fall in one frame. */
static uint8_t show_sound(uint32_t t)
{
    uint8_t cue = SOUND_NONE;
    if (s.now.show == SHOW_TRADED) {
        if (due(700, t)) cue = SOUND_RECALL;
        if (due(1100, t)) cue = SOUND_SEND;
        /* The data blips run from half a second into the exchange to 300 ms before theirs comes in. */
        const int64_t first = LEAVE_MS + 500, last = (int64_t)s.reveal - 300;
        if (t >= first && s.heard < last) {
            const int64_t from = s.heard < first ? 0 : (s.heard - first) / DATA_MS + 1;
            const int64_t at = first + from * DATA_MS;
            if (at <= t && at <= last) cue = SOUND_DATA;
        }
        if (due(s.reveal, t)) cue = SOUND_ARRIVE;
        if (due(s.reveal + LAND_MS, t)) cue = SOUND_WOBBLE;
        if (due(s.reveal + 1000, t)) cue = SOUND_OPEN;
        if (due(s.reveal + REVEAL_MS, t)) cue = SOUND_RECEIVED;
    } else if (s.now.show == SHOW_GIFTED) {
        if (due(0, t)) cue = SOUND_SEND;
        if (due(900, t)) cue = SOUND_DELIVERED;
    }
    return cue;
}

/* ---- commands -------------------------------------------------------------------------------- */

static void copy_text(char *dst, const char **p, const char *end)
{
    size_t n = 0;
    while (*p < end && **p) {
        if (n < TEXT_MAX - 1) dst[n++] = **p;
        ++*p;
    }
    dst[n] = 0;
    if (*p < end) ++*p;
}

/* When the current show ends, in ms after its start; 0 while it lasts until the next show. */
static uint32_t ends(void)
{
    if (s.now.show == SHOW_TRADED) return s.reveal + REVEAL_MS + RECEIVED_MS;
    return s.now.hold_s * 1000u;
}

static void start(const show_t *show, uint32_t now)
{
    s.now = *show;
    s.started = now;
    s.heard = -1;
    /* A traded show's hold is the wait before theirs comes in: the console's animation. */
    const uint32_t wait = show->hold_s * 1000u;
    s.reveal = wait > LEAVE_MS + 1000 ? wait : LEAVE_MS + 1000;
}

bool scene_command(const uint8_t *p, size_t n, uint32_t now)
{
    wake.pending = true;
    if (n < 1) return false;
    if (p[0] == DISPLAY_OP_SPRITE) {
        if (n < 4 || p[1] >= SLOTS || p[2] > SPRITE_W || p[3] > SPRITE_H) return false;
        const size_t size = (size_t)(p[2] + 7) / 8 * p[3];
        if (n != 4 + size) return false;
        sprite_t *sprite = &s.sprite[p[1]];
        sprite->w = p[2];
        sprite->h = p[3];
        memcpy(sprite->bits, p + 4, size);
        sprite_mask(sprite);
        return true;
    }
    if (p[0] == DISPLAY_OP_LOBBY) {
        if (n < 7 || p[1] > 7 || p[3] < 1 || p[3] > 3 || p[2] > p[3]) return false;
        show_t show = {.show = SHOW_LOBBY};
        const char *text = (const char *)p + 4, *end = (const char *)p + n;
        copy_text(show.title, &text, end);
        copy_text(show.line, &text, end);
        copy_text(s.lobby.code, &text, end);
        s.lobby.stars = p[1];
        s.lobby.joined = p[2];
        s.lobby.seats = p[3];
        s.has_next = false;
        start(&show, now);
        return true;
    }
    if (p[0] == DISPLAY_OP_JOINED) {
        if (n != 2 || s.now.show != SHOW_LOBBY || p[1] > s.lobby.seats) return false;
        if (p[1] > s.lobby.joined) s.joined_ms = now;
        s.lobby.joined = p[1];
        return true;
    }
    if (p[0] != DISPLAY_OP_SHOW || n < 4 || p[1] >= SHOWS) return false;
    if (p[1] == SHOW_ARRIVED) {   /* the console's animation is over: theirs comes in now */
        if (s.now.show == SHOW_TRADED && elapsed(now) < s.reveal)
            s.reveal = elapsed(now) > LEAVE_MS ? elapsed(now) : LEAVE_MS;
        return true;
    }
    show_t show = {.show = p[1], .hold_s = (uint16_t)(p[2] | p[3] << 8)};
    const char *text = (const char *)p + 4, *end = (const char *)p + n;
    copy_text(show.title, &text, end);
    copy_text(show.line, &text, end);
    /* A lasting show waits for a timed one to finish rather than cutting its animation short. */
    const bool timed = show.show == SHOW_TRADED || show.show == SHOW_GIFTED;
    if (ends() && !timed && elapsed(now) < ends()) {
        s.next = show;
        s.has_next = true;
    } else {
        s.has_next = false;
        start(&show, now);
    }
    return true;
}

void scene_panel(uint8_t panel) { s_panel = panel; }

void scene_reset(void)
{
    memset(&s, 0, sizeof(s));
    s.heard = -1;
    wake.pending = true;
}

/* Anything happening restarts the clock: a running radio, a trade or gift animation, a host
   command or session, a BOOT press. */
static uint8_t power(const scene_radio_t *radio, uint32_t now)
{
    if (!wake.seen || wake.pending || radio->presses != wake.presses || radio->mode != SCENE_IDLE ||
        s.now.show == SHOW_TRADED || s.now.show == SHOW_GIFTED)
        wake.last_ms = now;
    wake.seen = true;
    wake.pending = false;
    wake.presses = radio->presses;
    const uint32_t quiet = now - wake.last_ms;
    return quiet < DIM_MS ? SCENE_ON : quiet < OFF_MS ? SCENE_DIM : SCENE_OFF;
}

uint8_t scene_draw(uint8_t *fb, const scene_radio_t *radio, uint32_t now)
{
    if (ends() && elapsed(now) >= ends()) {
        const show_t none = {.show = SHOW_AUTO};
        start(s.has_next ? &s.next : &none, now);
        s.has_next = false;
    }
    /* A lasting show belongs to a session: a radio going back to idle has ended it. A show sent
       before the radio started stays. */
    if ((s.now.show == SHOW_TRADE || s.now.show == SHOW_GIFT || s.now.show == SHOW_LOBBY) &&
        radio->mode == SCENE_IDLE && s.radio_mode != SCENE_IDLE)
        s.now.show = SHOW_AUTO;
    s.radio_mode = radio->mode;
    const bool linked = radio->mode == SCENE_JOINED || (radio->mode == SCENE_HOSTING && radio->stations);
    s.sound = show_sound(elapsed(now));
    if (linked && !s.linked && s.sound == SOUND_NONE) s.sound = SOUND_LINKED;
    if (linked && !s.linked) s.linked_ms = now;
    s.linked = linked;
    s.heard = s.now.show == SHOW_TRADED || s.now.show == SHOW_GIFTED ? (int32_t)elapsed(now) : -1;
    dots_step(radio->rx, radio->tx, now);
    fb_clear(fb);
    const view_t *v = &VIEWS[s_panel == PANEL_72X40 ? PANEL_72X40 : PANEL_128X64];
    switch (s.now.show) {
    case SHOW_TRADE: trade_scene(fb, v, now); break;
    case SHOW_TRADED: traded_scene(fb, v, now); break;
    case SHOW_GIFT: gift_scene(fb, v, now); break;
    case SHOW_GIFTED: gifted_scene(fb, v, now); break;
    case SHOW_LOBBY: lobby_scene(fb, v, now); break;
    default: radio_scene(fb, v, radio, now); break;
    }
    /* A lasting show comes in out of the dark. */
    if (s.now.show == SHOW_TRADE || s.now.show == SHOW_GIFT || s.now.show == SHOW_LOBBY)
        fb_fade(fb, elapsed(now) < 300 ? (int)elapsed(now) * 16 / 300 : 16);
    if (v->compact) to_window(fb);
    return power(radio, now);
}

uint8_t scene_sound(void) { return s.sound; }
