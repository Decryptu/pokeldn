#include "pokeldn.h"

/* What the mod remembers: zeroed when the game starts. */
struct Memory {
    u32 held;                   /* the keys of the last frame */
};

/* Every frame. Press L on the map: a sound, a message, and the party is healed. */
void mod_frame(void) {
    struct Memory *memory = STATE(struct Memory);
    u32 held = keys_held(), pressed = held & ~memory->held;
    memory->held = held;

    if (!is_free()) return;
    take_keys(KEY_L);           /* L is ours: it no longer opens the help */
    if (pressed & KEY_L) {
        game->specials[SPECIAL_HEAL_PARTY]();
        game->sound(SOUND_SUCCESS);
        say(_("Your POKéMON are as good as new!"));
    }
}
