/* Drawing into a 128x64 one-bit frame in the SSD1306's page order: byte x + 128 * (y / 8), bit y % 8.
   Nothing here touches hardware, so the host compiles it for previews (tools/ldn/screen_preview.py). */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define SCREEN_W 128
#define SCREEN_H 64
#define SCREEN_BYTES (SCREEN_W * SCREEN_H / 8)

/* Every colour panel and the app's mirror draw lit pixels and the background in these two colours
   (gui/theme.py BLUE and BG; tests/test_screen_render.py holds them equal). */
#define SCREEN_LIT_RGB 0x47aefa
#define SCREEN_DARK_RGB 0x0b0b0d

void fb_clear(uint8_t *fb);
void fb_pixel(uint8_t *fb, int x, int y, bool on);
bool fb_get(const uint8_t *fb, int x, int y);
void fb_fill(uint8_t *fb, int x, int y, int w, int h, bool on);
void fb_rect(uint8_t *fb, int x, int y, int w, int h);
void fb_line(uint8_t *fb, int x0, int y0, int x1, int y1);
void fb_circle(uint8_t *fb, int cx, int cy, int r, bool filled, bool on);
/* One pixel of a grey `level`, 0 (dark) to 16 (lit), by a 4x4 ordered dither fixed to the screen. */
bool fb_tone(int x, int y, int level);
/* The pixels a grey `level` lights; the others stay as they are. */
void fb_shade(uint8_t *fb, int x, int y, int level);
/* The whole frame seen through a grey `level`: 16 leaves it, 0 clears it. */
void fb_fade(uint8_t *fb, int level);
/* sin of `a` 256ths of a turn, -127..127. */
int fb_sin(int a);
/* 5x7 glyphs on a 6-pixel pitch; returns the x after the text. */
int fb_text(uint8_t *fb, int x, int y, const char *text);
/* The same, lit or dark, and only the columns x0 <= x < x1. */
int fb_text_clip(uint8_t *fb, int x, int y, const char *text, bool on, int x0, int x1);
/* Double-size glyphs with their steps smoothed (Scale2x), on a 12-pixel pitch. */
int fb_text_big(uint8_t *fb, int x, int y, const char *text, bool on);
int fb_text_width(const char *text, int scale);
