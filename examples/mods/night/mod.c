#include "pokeldn.h"

/* The game keeps its 512 colours twice: `palette` as drawn by the artists, `palette_shown` as the screen gets them.
   At night, what is shown is worked out again from the originals every frame, so it never adds up. */

struct Memory {
    u32 held;
    u32 night;
};

static u16 moonlight(u32 c) {
    u32 r = c & 31, g = c >> 5 & 31, b = c >> 10 & 31;
    return r * 14 >> 5 | (g * 17 >> 5) << 5 | (b * 26 >> 5) << 10;
}

static void draw(u32 night) {
    for (u32 i = 0; i < 512; i++) {
        if (i >= 208 && i < 256) continue;              /* the text windows stay easy to read */
        game->palette_shown[i] = night ? moonlight(game->palette[i]) : game->palette[i];
    }
}

void mod_frame(void) {
    struct Memory *memory = STATE(struct Memory);
    u32 held = keys_held(), pressed = held & ~memory->held;
    memory->held = held;

    if (!on_map() || game->palette_fade[7] & 0x80) return;      /* a door or a battle is fading the screen */
    if (is_free()) {
        take_keys(KEY_R);
        if (pressed & KEY_R) {
            memory->night ^= 1;
            game->sound(SOUND_SELECT);
            if (!memory->night) draw(0);
        }
    }
    if (memory->night) draw(1);
}

/* Someone was asked to turn the mod off or on again. */
void mod_talk(u32 yes) {
    if (!yes && STATE(struct Memory)->night) {
        STATE(struct Memory)->night = 0;
        draw(0);
    }
}
