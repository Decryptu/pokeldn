/* The 240x135 full-colour scenes (the StickS3), included by scene.c: the same state, timings and cues as
   the one-bit scenes, drawn a horizontal band at a time so no whole frame is held in RAM. Colours are
   RGB565 in the CPU's byte order. Host-compilable like the rest. */
#include <math.h>

#include "hd_fonts.h"

#define RGB(r, g, b) ((uint16_t)(((r) & 0xf8) << 8 | ((g) & 0xfc) << 3 | (b) >> 3))
#define WHITE RGB(255, 255, 255)
#define INK RGB(22, 24, 36)
#define SOFT RGB(176, 188, 214)
#define GOLD RGB(255, 204, 64)
#define RED RGB(232, 56, 60)
#define MINT RGB(96, 232, 176)
#define SKY RGB(96, 190, 255)
#define PINK RGB(236, 132, 255)

typedef struct {
    uint8_t r, g, b;
} rgb_t;

typedef struct {
    rgb_t top, bottom;
    uint16_t accent;
} mood_t;

static const mood_t IDLE = {{26, 38, 78}, {8, 10, 24}, SKY};
static const mood_t LINK = {{10, 74, 76}, {4, 18, 30}, MINT};
static const mood_t TRADE = {{66, 34, 110}, {14, 8, 34}, PINK};
static const mood_t GIFT = {{126, 30, 54}, {32, 6, 22}, GOLD};
static const mood_t RAID = {{118, 46, 20}, {26, 8, 8}, GOLD};

static struct {
    uint16_t *px;
    int y0, rows;
} band;

static uint32_t s_hd_now;
static scene_radio_t s_hd_radio;

/* ---- shapes ---------------------------------------------------------------------------------- */

static void put(int x, int y, uint16_t c)
{
    if (x < 0 || x >= HD_W || y < band.y0 || y >= band.y0 + band.rows) return;
    band.px[(y - band.y0) * HD_W + x] = c;
}

/* `a` of 255 of `c` over what is there. */
static void blend(int x, int y, uint16_t c, int a)
{
    if (a <= 0 || x < 0 || x >= HD_W || y < band.y0 || y >= band.y0 + band.rows) return;
    uint16_t *p = &band.px[(y - band.y0) * HD_W + x];
    if (a >= 255) { *p = c; return; }
    const int r = (*p >> 11) + (((c >> 11) - (*p >> 11)) * a >> 8);
    const int g = (*p >> 5 & 63) + (((c >> 5 & 63) - (*p >> 5 & 63)) * a >> 8);
    const int b = (*p & 31) + (((c & 31) - (*p & 31)) * a >> 8);
    *p = (uint16_t)(r << 11 | g << 5 | b);
}

/* A vertical gradient, dithered 2x2 so 16-bit colour shows no steps. */
static void background(const mood_t *m)
{
    static const uint8_t DITHER[2][2] = {{0, 4}, {6, 2}};
    for (int y = band.y0; y < band.y0 + band.rows; ++y)
        for (int x = 0; x < HD_W; ++x) {
            const int n = DITHER[y & 1][x & 1];
            const int r = m->top.r + (m->bottom.r - m->top.r) * y / HD_H + n;
            const int g = m->top.g + (m->bottom.g - m->top.g) * y / HD_H + n / 2;
            const int b = m->top.b + (m->bottom.b - m->top.b) * y / HD_H + n;
            put(x, y, RGB(r > 255 ? 255 : r, g > 255 ? 255 : g, b > 255 ? 255 : b));
        }
}

static int clip_top(int y) { return y > band.y0 ? y : band.y0; }
static int clip_bottom(int y) { return y < band.y0 + band.rows ? y : band.y0 + band.rows; }

/* A rectangle with rounded corners, antialiased. */
static void round_rect(int x, int y, int w, int h, int r, uint16_t c, int a)
{
    for (int j = clip_top(y); j < clip_bottom(y + h); ++j)
        for (int i = x; i < x + w; ++i) {
            const float dx = i < x + r ? x + r - i - 0.5f : i >= x + w - r ? i - (x + w - r) + 0.5f : 0;
            const float dy = j < y + r ? y + r - j - 0.5f : j >= y + h - r ? j - (y + h - r) + 0.5f : 0;
            float cover = 1;
            if (dx > 0 && dy > 0) cover = r - sqrtf(dx * dx + dy * dy) + 0.5f;
            blend(i, j, c, (int)(a * (cover > 1 ? 1 : cover)));
        }
}

/* An ellipse of radii rx, ry; `ring` > 0 draws only an outline that wide. */
static void ellipse(float cx, float cy, float rx, float ry, float ring, uint16_t c, int a)
{
    if (rx < 0.5f || ry < 0.5f) return;
    for (int y = clip_top((int)(cy - ry - 1)); y < clip_bottom((int)(cy + ry + 2)); ++y)
        for (int x = (int)(cx - rx - 1); x <= (int)(cx + rx + 1); ++x) {
            const float dx = (x + 0.5f - cx) / rx, dy = (y + 0.5f - cy) / ry;
            const float d = (sqrtf(dx * dx + dy * dy) - 1) * (rx < ry ? rx : ry);
            float cover = 0.5f - d;
            if (ring > 0 && cover > 0) cover = fminf(cover, d + ring + 0.5f);
            if (cover > 0) blend(x, y, c, (int)(a * (cover > 1 ? 1 : cover)));
        }
}

static void disc(float cx, float cy, float r, uint16_t c, int a) { ellipse(cx, cy, r, r, 0, c, a); }

/* A Poke Ball of radius r, turned `angle` radians; `part` 0 whole, -1 only its top half, 1 only its
   bottom one (for the open ball). */
static void ball(float cx, float cy, float r, float angle, int part)
{
    const float sn = sinf(angle), cs = cosf(angle), seam = r * 0.11f, button = r * 0.27f;
    const float line = r < 14 ? 1.2f : r * 0.09f;
    for (int y = clip_top((int)(cy - r - 1)); y < clip_bottom((int)(cy + r + 2)); ++y)
        for (int x = (int)(cx - r - 1); x <= (int)(cx + r + 1); ++x) {
            const float ox = x + 0.5f - cx, oy = y + 0.5f - cy;
            const float d = sqrtf(ox * ox + oy * oy);
            const float cover = r - d + 0.5f;
            if (cover <= 0) continue;
            const float u = ox * cs + oy * sn, v = oy * cs - ox * sn;   /* in the ball's own frame */
            if ((part < 0 && v > seam) || (part > 0 && v < -seam)) continue;
            /* light from the upper left */
            float shade = 1.08f - 0.42f * ((ox + r * 0.4f) * (ox + r * 0.4f) + (oy + r * 0.45f) * (oy + r * 0.45f)) /
                                      (2.4f * r * r);
            shade = shade > 1 ? 1 : shade;
            int cr = v < 0 ? 236 : 246, cg = v < 0 ? 58 : 246, cb = v < 0 ? 62 : 252;
            const float bd = sqrtf(u * u + v * v);
            if (fabsf(v) < seam || d > r - line) cr = 34, cg = 30, cb = 44;
            if (bd < button) cr = 34, cg = 30, cb = 44;
            if (bd < button * 0.62f) cr = cg = cb = 248;
            blend(x, y, RGB((int)(cr * shade), (int)(cg * shade), (int)(cb * shade)),
                  cover >= 1 ? 255 : (int)(cover * 255));
        }
    if (r > 14) disc(cx - r * 0.42f, cy - r * 0.5f, r * 0.14f, WHITE, part > 0 ? 0 : 170);
}

/* ---- text ------------------------------------------------------------------------------------ */

/* Half-size DejaVu: each pixel is the coverage of a 2x2 block of the glyph. */
static int text_width(const hd_font_t *f, const char *text)
{
    int w = 0;
    for (; *text; ++text) {
        const unsigned char c = (unsigned char)*text;
        w += f->glyphs[c >= 0x20 && c <= 0x7e ? c - 0x20 : '?' - 0x20].advance;
    }
    return (w + 1) / 2;
}

/* `y` is the baseline. A dark offset copy under the text keeps it readable over any background. */
static void text_at(const hd_font_t *f, int x, int y, const char *text, uint16_t c, bool shadow)
{
    if (shadow) text_at(f, x + 1, y + 1, text, INK, false);
    if (y + 12 < band.y0 || y - 30 >= band.y0 + band.rows) return;
    for (int pen = 0; *text; ++text) {
        const unsigned char ch = (unsigned char)*text;
        const hd_glyph_t *g = &f->glyphs[ch >= 0x20 && ch <= 0x7e ? ch - 0x20 : '?' - 0x20];
        const int gx = pen + g->x, gy = g->y;
        for (int oy = gy >> 1; oy <= (gy + g->h) >> 1; ++oy)
            for (int ox = gx >> 1; ox <= (gx + g->w) >> 1; ++ox) {
                int lit = 0;
                for (int k = 0; k < 4; ++k) {
                    const int sx = 2 * ox + (k & 1) - gx, sy = 2 * oy + (k >> 1) - gy;
                    if (sx < 0 || sy < 0 || sx >= g->w || sy >= g->h) continue;
                    const unsigned bit = (unsigned)sy * g->w + sx;
                    lit += f->bits[g->offset + bit / 8] >> (7 - bit % 8) & 1;
                }
                static const int ALPHA[] = {0, 90, 165, 225, 255};
                blend(x + ox, y + oy, c, ALPHA[lit]);
            }
        pen += g->advance;
    }
}

static void text_mid(const hd_font_t *f, int cx, int y, const char *text, uint16_t c)
{
    text_at(f, cx - text_width(f, text) / 2, y, text, c, true);
}

/* The big font if the line fits `room` pixels, else the small one. */
static const hd_font_t *fitting(const char *text, int room)
{
    return text_width(&HD_FONT_40, text) <= room ? &HD_FONT_40 : &HD_FONT_24;
}

/* At most `lines` lines in `room` pixels, broken at spaces. */
static void text_block(int x, int y, int room, int lines, const char *text, uint16_t c)
{
    while (*text && lines-- > 0) {
        char line[TEXT_MAX];
        int n = 0, cut = 0;
        while (text[n] && n < TEXT_MAX - 1) {
            line[n] = text[n];
            line[n + 1] = 0;
            if (text_width(&HD_FONT_24, line) > room) break;
            if (text[++n] == ' ' || !text[n]) cut = n;
        }
        if (!cut) cut = n ? n : 1;
        snprintf(line, sizeof(line), "%.*s", cut, text);
        text_at(&HD_FONT_24, x, y, line, c, true);
        text += cut;
        while (*text == ' ') ++text;
        y += 15;
    }
}

/* ---- parts ----------------------------------------------------------------------------------- */

static void header(const mood_t *m, const char *left, const char *tag)
{
    round_rect(-8, -8, HD_W + 16, 34, 8, INK, 130);
    round_rect(8, 6, 4, 14, 2, m->accent, 255);
    text_at(&HD_FONT_24, 18, 18, left, WHITE, false);
    if (tag) {
        const int w = text_width(&HD_FONT_24, tag) + 14;
        round_rect(HD_W - w - 6, 4, w, 18, 9, m->accent, 255);
        text_at(&HD_FONT_24, HD_W - w + 1, 17, tag, INK, false);
    }
}

/* A handheld with its two controllers, 46x26. */
static void console(int x, int y)
{
    round_rect(x, y, 12, 26, 5, RGB(48, 196, 240), 255);
    round_rect(x + 34, y, 12, 26, 5, RGB(244, 84, 92), 255);
    round_rect(x + 10, y, 26, 26, 2, INK, 255);
    round_rect(x + 13, y + 3, 20, 20, 2, RGB(70, 110, 160), 255);
    disc(x + 6, y + 8, 2.5f, INK, 255);
    disc(x + 40, y + 17, 2.5f, INK, 255);
}

/* The cable from the console's end to ours, the radio's packets on it: theirs mint, ours pink. */
static void cable_hd(int x0, int x1, int y)
{
    for (int x = x0; x <= x1; x += 7) disc(x, y, 1.6f, SOFT, 150);
    for (int i = 0; i < DOTS; ++i) {
        if (!d.dir[i]) continue;
        const int along = d.dir[i] > 0 ? d.at[i] : 1000 - d.at[i];
        const int x = x0 + (x1 - x0) * along / 1000, py = y + (d.dir[i] > 0 ? -6 : 6);
        const uint16_t c = d.dir[i] > 0 ? MINT : PINK;
        disc(x, py, 5, c, 70);
        disc(x, py, 2.5f, c, 255);
    }
}

static void star(float cx, float cy, float r, uint16_t c, int a)
{
    for (int y = clip_top((int)(cy - r)); y < clip_bottom((int)(cy + r) + 1); ++y)
        for (int x = (int)(cx - r); x <= (int)(cx + r); ++x) {
            const float dx = fabsf(x + 0.5f - cx) / r, dy = fabsf(y + 0.5f - cy) / r;
            const float v = sqrtf(dx) + sqrtf(dy);   /* a four-pointed twinkle */
            if (v < 1.15f) blend(x, y, c, v < 0.95f ? a : (int)(a * (1.15f - v) * 5));
        }
}

static void twinkles(int x, int y, int w, int h, uint32_t t)
{
    static const int8_t SPOTS[7][2] = {{6, 38}, {92, 12}, {3, 74}, {95, 76}, {52, 4}, {38, 94}, {80, 45}};
    for (int i = 0; i < 7; ++i) {
        const int phase = (int)((t + i * 377) % 1400);
        if (phase < 700) {
            const float r = 9.0f * (phase < 350 ? phase : 700 - phase) / 350;
            star(x + SPOTS[i][0] * w / 100.0f, y + SPOTS[i][1] * h / 100.0f, r, i % 2 ? GOLD : WHITE, 255);
        }
    }
}

/* The slot's sprite at twice its size, bottom centre at (cx, bottom): in its colours once they are all
   in, else white. False for an empty slot. */
static bool sprite_hd(int slot, int cx, int bottom)
{
    const sprite_t *p = &s.sprite[slot];
    if (!p->w) return false;
    const int stride = (p->w + 7) / 8, x0 = cx - p->w, y0 = bottom - 2 * p->h;
    for (int y = clip_top(y0); y < clip_bottom(bottom); ++y) {
        const int sy = (y - y0) / 2;
        for (int sx = 0; sx < p->w; ++sx) {
            uint16_t c;
            if (p->coloured == p->h) {
                const int n = p->pixels[sy * ((p->w + 1) / 2) + sx / 2] >> (sx % 2 ? 0 : 4) & 15;
                if (!n) continue;
                c = p->palette[n];
            } else {
                if (!(p->bits[sy * stride + sx / 8] >> (7 - sx % 8) & 1)) continue;
                c = WHITE;
            }
            put(x0 + 2 * sx, y, c);
            put(x0 + 2 * sx + 1, y, c);
        }
    }
    return true;
}

/* The stage a Pokemon stands on, and it on top, or a ball when there is no sprite. */
static void stage(const mood_t *m, int slot, int bob)
{
    disc(174, 68, 60, WHITE, 16);
    disc(174, 68, 44, WHITE, 16);
    ellipse(174, 122, 56, 11, 0, INK, 120);
    ellipse(174, 122, 56, 11, 2, m->accent, 210);
    if (!sprite_hd(slot, 174, 126 - bob)) ball(174, 84 - bob, 34, 0, 0);
}

/* The left column beside the stage: the game, a label and the name. */
static void column(const mood_t *m, const char *game, const char *label, const char *name)
{
    text_at(fitting(game, 104), 8, 22, game, WHITE, true);
    round_rect(8, 30, 40, 3, 1, m->accent, 255);
    text_at(&HD_FONT_24, 8, 52, label, m->accent, true);
    const hd_font_t *f = fitting(name, 108);
    text_at(f, 8, f == &HD_FONT_40 ? 76 : 70, name, WHITE, true);
}

static void burst(float cx, float cy, float t)   /* t 0..1: the light as a ball opens */
{
    disc(cx, cy, 12 + 120 * t, WHITE, (int)(230 * (1 - t)));
    disc(cx, cy, 8 + 50 * t, GOLD, (int)(255 * (1 - t)));
    for (int k = 0; k < 10; ++k) {
        const float a = k * 0.628f, r = 24 + 90 * t;
        star(cx + cosf(a) * r, cy + sinf(a) * r, 10 * (1 - t) + 2, k % 2 ? GOLD : WHITE, 255);
    }
}

/* ---- scenes ---------------------------------------------------------------------------------- */

static float wobble_angle(uint32_t t) { return wobble(t) * 0.2f; }

static void radio_hd(uint32_t now)
{
    const scene_radio_t *r = &s_hd_radio;
    char text[48];
    if (r->mode == SCENE_JOINED || (r->mode == SCENE_HOSTING && r->stations)) {
        background(&LINK);
        header(&LINK, r->mode == SCENE_JOINED ? "Joined" : "Hosting", "LINKED");
        console(14, 56);
        cable_hd(70, 174, 69);
        ball(204, 69, 21, 0, 0);
        snprintf(text, sizeof(text), "in %lu", (unsigned long)r->rx);
        round_rect(10, 102, 106, 24, 8, INK, 140);
        text_mid(&HD_FONT_24, 63, 119, text, MINT);
        snprintf(text, sizeof(text), "out %lu", (unsigned long)r->tx);
        round_rect(124, 102, 106, 24, 8, INK, 140);
        text_mid(&HD_FONT_24, 177, 119, text, PINK);
        return;
    }
    if (r->mode == SCENE_JOINING || r->mode == SCENE_HOSTING) {
        background(&IDLE);
        const uint32_t t = now % 1800;
        for (int k = 0; k < 3; ++k) {
            const float g = ((t + k * 600) % 1800) / 1800.0f;
            ellipse(120, 70, 28 + 88 * g, 28 + 88 * g, 3, SKY, (int)(200 * (1 - g)));
        }
        ball(120, 70, 26, wobble_angle(now % 3000), 0);
        header(&IDLE, r->mode == SCENE_JOINING ? "Joining" : "Hosting", "pokeldn");
        text_mid(&HD_FONT_24, 120, 126, r->mode == SCENE_JOINING ? "Looking for a console" : "Waiting for a console",
                 WHITE);
        return;
    }
    static const int8_t ORBIT[][2] = {{-2, -2}, {2, -2}, {2, 2}, {-2, 2}};   /* against burn-in */
    const int ox = ORBIT[now / ORBIT_MS % 4][0], oy = ORBIT[now / ORBIT_MS % 4][1];
    background(&IDLE);
    static const uint8_t SKY_SPOTS[8][2] = {{20, 14}, {104, 20}, {222, 16}, {232, 70}, {14, 118}, {118, 122},
                                            {196, 116}, {150, 12}};
    for (int i = 0; i < 8; ++i) {
        const int phase = (int)((now + i * 613) % 3200);
        disc(SKY_SPOTS[i][0], SKY_SPOTS[i][1], 1.3f, WHITE, 50 + (phase < 1600 ? phase : 3200 - phase) / 10);
    }
    ellipse(56 + ox, 111 + oy, 36, 7, 0, INK, 130);
    ball(56 + ox, 68 + oy, 39, wobble_angle(now % 4000), 0);
    text_at(&HD_FONT_56, 106 + ox, 54 + oy, "pokeldn", WHITE, true);
    round_rect(108 + ox, 64 + oy, 118, 3, 1, RED, 255);
    if (r->mode == SCENE_SNIFFING) {
        text_at(&HD_FONT_40, 108 + ox, 90 + oy, "Sniffing", SKY, true);
        snprintf(text, sizeof(text), "%lu frames", (unsigned long)r->rx);
        text_at(&HD_FONT_24, 108 + ox, 108 + oy, text, SOFT, true);
        return;
    }
    disc(113 + ox, 84 + oy, 4, MINT, 255);
    text_at(&HD_FONT_24, 122 + ox, 88 + oy, "Radio ready", MINT, true);
    text_at(&HD_FONT_24, 108 + ox, 106 + oy, "Start a trade", SOFT, true);
    text_at(&HD_FONT_24, 108 + ox, 126 + oy, "v" POKELDN_FIRMWARE_VERSION, RGB(110, 124, 160), false);
}

static void trade_hd(uint32_t now)
{
    background(&TRADE);
    stage(&TRADE, SLOT_OURS, (int)(now / 500 % 2) * 2);
    column(&TRADE, s.now.title[0] ? s.now.title : "Trade", "OFFERING", s.now.line);
    console(8, 101);
    cable_hd(62, 106, 114);
}

static void lobby_hd(uint32_t now)
{
    background(&RAID);
    stage(&RAID, SLOT_OURS, (int)(now / 500 % 2) * 2);
    text_at(fitting(s.now.title, 106), 8, 22, s.now.title, WHITE, true);
    text_at(&HD_FONT_24, 8, 42, s.now.line, SOFT, true);
    for (int i = 0; i < s.lobby.stars; ++i) star(14 + 14 * i, 57, 8, GOLD, 255);
    for (int i = 0; i < s.lobby.seats; ++i) {
        disc(16 + 24 * i, 79, 9, INK, 180);
        if (i < s.lobby.joined) ball(16 + 24 * i, 79, 9, 0, 0);
        else ellipse(16 + 24 * i, 79, 9, 9, 1.5f, SOFT, 200);
    }
    char text[32];
    snprintf(text, sizeof(text), "%u/%u joined", (unsigned)s.lobby.joined, (unsigned)s.lobby.seats);
    text_at(&HD_FONT_24, 8, 104, text, WHITE, true);
    if (s.lobby.code[0]) {
        round_rect(5, 109, 106, 23, 7, INK, 170);
        text_mid(fitting(s.lobby.code, 100), 58, 127, s.lobby.code, GOLD);
    }
}

static void traded_hd(uint32_t now)
{
    const uint32_t t = elapsed(now);
    background(&TRADE);
    if (t < 1100) {   /* ours flashes, then goes back into its ball */
        if (t < 400 || (t < 700 && t / 80 % 2 == 0)) {
            stage(&TRADE, SLOT_OURS, 0);
        } else if (t >= 700) {
            const float g = (t - 700) / 400.0f;
            ellipse(120, 68, 26 + 80 * g, 26 + 80 * g, 4, RED, (int)(255 * (1 - g)));
            ball(120, 68, 26, 0, 0);
        }
        text_mid(&HD_FONT_40, 56, 30, "Go!", WHITE);
    } else if (t < LEAVE_MS) {   /* up and away through the link */
        const float x = (t - 1100) / 1000.0f;
        for (int k = 1; k < 7; ++k)
            if (x > k * 0.06f)
                disc(lerp(120, 270, x - k * 0.06f), lerp(68, 14, x - k * 0.06f), 13 - k * 1.6f, PINK, 200 - 25 * k);
        ball(lerp(120, 270, x), lerp(68, 14, x), 22, x * 12, 0);
    } else if (t < s.reveal) {   /* the exchange, for as long as the console's animation runs */
        header(&TRADE, "Trading...", NULL);
        if (t / 60 % 2) dot_spawn(t / 120 % 2 ? 1 : -1);
        console(14, 62);
        cable_hd(70, 174, 75);
        ball(204, 75, 22, wobble_angle(t % 1800), 0);
    } else if (t < s.reveal + LAND_MS) {   /* theirs drops in from the link */
        const float x = (t - s.reveal) / (float)LAND_MS;
        ball(lerp(-30, 120, x), lerp(10, 74, x), 24, (1 - x) * -9, 0);
    } else if (t < s.reveal + 1000) {   /* lands, and wobbles */
        const uint32_t k = t - s.reveal - LAND_MS;
        ellipse(120, 101, 26, 6, 0, INK, 140);
        ball(120, 74, 26, wobble_angle(k * WOBBLE_MS / (1000 - LAND_MS)), 0);
    } else if (t < s.reveal + REVEAL_MS) {   /* and opens */
        const float g = (t - s.reveal - 1000) / (float)(REVEAL_MS - 1000);
        ball(120, 78, 30, 0, 1);
        ball(120, 78 - 44 * ease(g), 30, -0.5f * ease(g), -1);
        burst(120, 74, g);
    } else {
        stage(&TRADE, SLOT_THEIRS, 0);
        column(&TRADE, s.now.title[0] ? s.now.title : "Trade", "RECEIVED", s.now.line);
        twinkles(112, 6, 124, 112, t);
    }
}

/* The Wonder Card with its Pokemon, or a present. 104x104. */
static void present(int x, int y)
{
    round_rect(x + 8, y + 36, 58, 48, 4, RED, 255);
    round_rect(x + 4, y + 24, 66, 16, 4, RGB(250, 90, 90), 255);
    round_rect(x + 31, y + 24, 12, 60, 2, GOLD, 255);
    ellipse(x + 26, y + 16, 12, 8, 4, GOLD, 255);
    ellipse(x + 48, y + 16, 12, 8, 4, GOLD, 255);
}

static void wonder_card(int x, int y)
{
    round_rect(x + 3, y + 4, 104, 104, 10, INK, 110);
    round_rect(x, y, 104, 104, 10, GOLD, 255);
    round_rect(x + 4, y + 4, 96, 96, 7, RGB(255, 246, 220), 255);
    round_rect(x + 4, y + 82, 96, 18, 6, RGB(246, 190, 70), 255);
    text_mid(&HD_FONT_24, x + 52, y + 96, "GIFT", WHITE);
    disc(x + 52, y + 43, 36, RGB(255, 222, 140), 140);
    if (!sprite_hd(SLOT_GIFT, x + 52, y + 82)) present(x + 15, y - 6);
}

static void gift_hd(uint32_t now)
{
    background(&GIFT);
    const uint32_t phase = now % 2400;
    wonder_card(10, 16 - (int)(now / 600 % 2) * 2);
    text_at(&HD_FONT_24, 126, 24, "MYSTERY GIFT", GOLD, true);
    text_block(126, 46, 108, 2, s.now.title, SOFT);
    text_block(126, 82, 108, 3, s.now.line, WHITE);
    if (phase < 700) star(108, 24, 12.0f * (phase < 350 ? phase : 700 - phase) / 350, WHITE, 255);
}

static void gifted_hd(uint32_t now)
{
    const uint32_t t = elapsed(now);
    background(&GIFT);
    if (t < 900) {   /* the card flies off through the link */
        const int x = lerp(10, 260, t / 900.0f);
        for (int k = 1; k < 8; ++k) disc(x - 14 * k, 66 + (k % 2 ? 14 : -14), 5 - k * 0.5f, GOLD, 220 - 26 * k);
        wonder_card(x, 16);
        return;
    }
    text_mid(&HD_FONT_56, 120, 34, "Delivered!", WHITE);
    ellipse(120, 112, 44, 8, 0, INK, 130);
    present(83, 30);
    twinkles(20, 30, 200, 86, t);
    text_mid(&HD_FONT_24, 120, 129, s.now.line, SOFT);
}

void scene_hd_band(uint16_t *px, int y0, int rows)
{
    band.px = px;
    band.y0 = y0;
    band.rows = rows;
    const uint32_t now = s_hd_now;
    switch (s.now.show) {
    case SHOW_TRADE: trade_hd(now); break;
    case SHOW_TRADED: traded_hd(now); break;
    case SHOW_GIFT: gift_hd(now); break;
    case SHOW_GIFTED: gifted_hd(now); break;
    case SHOW_LOBBY: lobby_hd(now); break;
    default: radio_hd(now); break;
    }
    if (notice.text) {   /* scene_notice: the last scene_draw dropped one that has had its time */
        const int w = text_width(&HD_FONT_40, notice.text) + 28;
        round_rect((HD_W - w) / 2 - 2, 50, w + 4, 36, 12, SOFT, 255);
        round_rect((HD_W - w) / 2, 52, w, 32, 10, INK, 255);
        text_mid(&HD_FONT_40, HD_W / 2, 75, notice.text, WHITE);
    }
}
