/* What the screen shows: the radio's own state, or a trade or a gift the host describes with
   DISPLAY (0x0E). Host-compilable like screen.c. docs/hardware_esp32.md, The screen. */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum scene_mode { SCENE_IDLE, SCENE_JOINING, SCENE_JOINED, SCENE_HOSTING, SCENE_SNIFFING };

typedef struct {
    uint8_t mode;          /* enum scene_mode */
    uint8_t stations;      /* consoles seated while hosting */
    uint32_t rx, tx;       /* data frames received and sent since boot */
    uint32_t presses;      /* BOOT presses since boot: each wakes the screen */
} scene_radio_t;

/* The panel's brightness, which scene_draw returns: full while anything happens, dimmed after a
   minute of an idle radio, off after ten. */
enum scene_power { SCENE_ON, SCENE_DIM, SCENE_OFF };

/* DISPLAY ops. SHOW: u8 show, u16 hold s (0: until the next show; traded: the wait before theirs
   comes in), title, NUL, line, NUL. ARRIVED cuts a traded show's wait short.
   SPRITE: u8 slot, u8 width <= 64, u8 height <= 64, rows of (width + 7) / 8 bytes, MSB first.
   LOBBY: u8 stars (0: none), u8 joined, u8 seats (1..3), title, NUL, name, NUL, code, NUL; slot 0 is
   its Pokemon. JOINED: u8 joined, at most the lobby's seats. COLOUR: u8 slot, u8 y0, u8 rows, 16 RGB565
   colours (LE), rows of (width + 1) / 2 bytes, a colour number a pixel, high nibble first, 0 clear:
   the slot's sprite in colour, after its SPRITE and from row 0 on; only the full-colour build takes it. */
enum { DISPLAY_OP_SHOW, DISPLAY_OP_SPRITE, DISPLAY_OP_LOBBY, DISPLAY_OP_JOINED, DISPLAY_OP_COLOUR };
/* SHOW selects the shows before SHOWS; LOBBY starts its own. */
enum { SHOW_AUTO, SHOW_TRADE, SHOW_TRADED, SHOW_GIFT, SHOW_GIFTED, SHOW_ARRIVED, SHOWS, SHOW_LOBBY };
enum { SLOT_OURS, SLOT_THEIRS, SLOT_GIFT, SLOTS };
#define SPRITE_W 64
#define SPRITE_H 64

/* What the panel shows of the 128x64 frame: all of it, or the 72x40 window at column 30, row 24 the
   0.42-inch module shows, where the scenes take a compact layout. */
enum scene_panel { PANEL_128X64, PANEL_72X40 };
#define SMALL_X 30
#define SMALL_Y 24
#define SMALL_W 72
#define SMALL_H 40

/* The sound a frame starts, which scene_sound returns after scene_draw: the same cues on every board;
   one with a speaker plays them (speaker.h), the others ignore them. */
enum scene_sound {
    SOUND_NONE,
    SOUND_LINKED,       /* a console seats */
    SOUND_RECALL,       /* ours goes back into its ball */
    SOUND_SEND,         /* a ball or a card leaves through the link */
    SOUND_DATA,         /* a blip a second while the console runs its trade animation */
    SOUND_ARRIVE,       /* theirs drops in from the link */
    SOUND_WOBBLE,       /* it lands and rocks */
    SOUND_OPEN,         /* the ball opens */
    SOUND_RECEIVED,     /* theirs is on screen */
    SOUND_DELIVERED,    /* a Mystery Gift has gone */
    SOUNDS,
};

void scene_panel(uint8_t panel);
/* False for a malformed command. */
bool scene_command(const uint8_t *payload, size_t length, uint32_t now_ms);
/* Back to the radio's own scenes and no sprites: a new host session. */
void scene_reset(void);
uint8_t scene_draw(uint8_t *fb, const scene_radio_t *radio, uint32_t now_ms);
uint8_t scene_sound(void);
/* A short message boxed over the scene for NOTICE_MS from `now`, which also wakes a dimmed screen.
   `text` is kept, not copied: pass a literal. */
#define NOTICE_MS 1500
void scene_notice(const char *text, uint32_t now);

#ifdef POKELDN_HD
/* The 240x135 colour picture of what the last scene_draw showed, `rows` rows from `y0`, into HD_W *
   rows RGB565 pixels (scene_hd.inc). */
#define HD_W 240
#define HD_H 135
void scene_hd_band(uint16_t *px, int y0, int rows);
#endif
