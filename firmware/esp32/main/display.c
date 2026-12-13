#include <stdlib.h>
#include <string.h>

#if defined(POKELDN_DISPLAY_STICKS3)
#include "driver/gpio.h"
#endif
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"

#include "display.h"
#include "panel.h"
#include "screen.h"
#if POKELDN_SPEAKER
#include "speaker.h"
#endif

#define FRAME_MS 50

typedef struct {
    uint16_t length;       /* 0: reset */
    uint8_t *payload;
} display_msg_t;

static QueueHandle_t s_commands;
static display_state_t s_state;
static uint8_t s_frame[SCREEN_BYTES];
static uint8_t s_power = SCENE_ON;   /* each panel_init's */

#if defined(POKELDN_DISPLAY_STICKS3)
#define KEY2_GPIO 12            /* the side button: low while pressed */

/* A press turns the sounds off or on. Read once a frame, which also debounces it. */
static void mute_button(uint32_t now)
{
    static bool was_down;
    const bool down = !gpio_get_level(KEY2_GPIO);
    if (down && !was_down) {
        const bool muted = speaker_toggle_mute();
        scene_notice(muted ? "Sound off" : "Sound on", now);
        if (!muted) speaker_play(SOUND_LINKED);
    }
    was_down = down;
}
#endif

static void display_task(void *arg)
{
    TickType_t wake = xTaskGetTickCount();
    for (;;) {
        const uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
        display_msg_t msg;
        while (xQueueReceive(s_commands, &msg, 0) == pdTRUE) {
            if (msg.length) scene_command(msg.payload, msg.length, now);
            else scene_reset();
            free(msg.payload);
        }
#if defined(POKELDN_DISPLAY_STICKS3)
        mute_button(now);
#endif
        scene_radio_t state = {0};
        if (s_state) s_state(&state);
        const uint8_t power = scene_draw(s_frame, &state, now);
#if POKELDN_SPEAKER
        speaker_play(scene_sound());
#endif
        /* The frame goes before the panel lights, so waking never shows the last one. */
        if (power != SCENE_OFF) panel_present(s_frame);
        if (power != s_power && panel_power(power))
            s_power = power;
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(FRAME_MS));
    }
}

bool display_start(display_state_t state)
{
    if (!panel_init()) return false;
#if POKELDN_SPEAKER
    speaker_start();   /* a speaker that does not answer leaves the screen as it is */
#if defined(POKELDN_DISPLAY_STICKS3)
    gpio_set_direction(KEY2_GPIO, GPIO_MODE_INPUT);
    gpio_set_pull_mode(KEY2_GPIO, GPIO_PULLUP_ONLY);
#endif
#endif
    s_state = state;
    s_commands = xQueueCreate(8, sizeof(display_msg_t));
    xTaskCreatePinnedToCore(display_task, "display", 3072, NULL, 1, NULL, configNUMBER_OF_CORES - 1);
    return true;
}

/* Copied and queued: the wire's reader never waits on a frame being drawn. */
bool display_command(const uint8_t *payload, size_t length)
{
    if (!s_commands || !length || length > 1024) return false;
    display_msg_t msg = {.length = (uint16_t)length, .payload = malloc(length)};
    if (!msg.payload) return false;
    memcpy(msg.payload, payload, length);
    if (xQueueSend(s_commands, &msg, 0) == pdTRUE) return true;
    free(msg.payload);
    return false;
}

void display_reset(void)
{
    const display_msg_t msg = {0};
    if (s_commands) xQueueSend(s_commands, &msg, 0);
}
