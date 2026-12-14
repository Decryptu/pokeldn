/* The StickS3's cues, included by sfx.c in place of the square waves: several voices at once, soft bell
   and pad tones that ring out, filtered noise and a short echo. Every sample is a function of its index
   alone, so rendering in chunks changes nothing. Original sequences, written here. Notes sit above
   500 Hz, where the stick's small speaker can be heard. */
#include <math.h>

enum { BELL, PAD, SWEEP, TICK, HISS };

/* One voice from `at` ms: `ms` long, sliding f0 -> f1 Hz, at `volume` percent of full. */
typedef struct {
    uint16_t at, ms, f0, f1;
    uint8_t wave, volume;
} voice_t;

#define V(at, ms, f, wave, v) {at, ms, f, f, wave, v}

/* C5 523, E5 659, G5 784, A5 880, C6 1047, D6 1175, E6 1319, G6 1568, A6 1760, B6 1976, C7 2093,
   E7 2637, G7 3136. */
static const voice_t LINKED[] = {V(0, 260, 1319, BELL, 38), V(70, 360, 1976, BELL, 42)};
static const voice_t RECALL[] = {{0, 260, 2400, 620, SWEEP, 34}, {0, 180, 3600, 900, SWEEP, 12},
                                 V(190, 60, 900, TICK, 40)};
static const voice_t SEND[] = {{0, 380, 520, 2600, SWEEP, 30}, {60, 320, 780, 3900, SWEEP, 12},
                               {0, 300, 1500, 6000, HISS, 14}, V(300, 260, 3136, BELL, 16)};
static const voice_t DATA[] = {V(0, 90, 2093, BELL, 16), V(45, 90, 2637, BELL, 10)};
static const voice_t ARRIVE[] = {{0, 360, 3000, 760, SWEEP, 30}, {0, 320, 6000, 1400, HISS, 12},
                                 V(300, 120, 784, BELL, 26)};
static const voice_t WOBBLE[] = {V(0, 90, 680, TICK, 55), V(130, 90, 610, TICK, 45), V(260, 90, 560, TICK, 36)};
static const voice_t OPEN[] = {{0, 140, 5200, 2200, HISS, 34}, V(20, 420, 1568, BELL, 30), V(70, 420, 2093, BELL, 28),
                               V(120, 440, 2637, BELL, 28), V(170, 430, 3136, BELL, 22)};
static const voice_t RECEIVED[] = {   /* a rising figure into a held chord */
    V(0, 200, 784, BELL, 34), V(110, 200, 1047, BELL, 34), V(220, 200, 1319, BELL, 34),
    V(370, 160, 1175, BELL, 32), V(480, 800, 1568, BELL, 34),
    V(480, 800, 1047, PAD, 14), V(480, 800, 1319, PAD, 14), V(480, 800, 1976, PAD, 9),
    V(640, 500, 3136, BELL, 8),
};
static const voice_t DELIVERED[] = {
    V(0, 220, 1047, BELL, 34), V(100, 220, 1319, BELL, 34), V(200, 220, 1568, BELL, 34),
    V(300, 700, 2093, BELL, 36), V(300, 700, 1319, PAD, 14), V(300, 700, 1568, PAD, 12),
    V(460, 420, 3136, BELL, 10), V(580, 360, 2637, BELL, 8),
};

static const struct {
    const voice_t *voices;
    uint8_t count;
} SEQUENCES[SOUNDS] = {
#define SEQ(name) {name, sizeof(name) / sizeof(name[0])}
    [SOUND_LINKED] = SEQ(LINKED), [SOUND_RECALL] = SEQ(RECALL), [SOUND_SEND] = SEQ(SEND),
    [SOUND_DATA] = SEQ(DATA), [SOUND_ARRIVE] = SEQ(ARRIVE), [SOUND_WOBBLE] = SEQ(WOBBLE),
    [SOUND_OPEN] = SEQ(OPEN), [SOUND_RECEIVED] = SEQ(RECEIVED), [SOUND_DELIVERED] = SEQ(DELIVERED),
#undef SEQ
};

#define ECHO_MS 95          /* one repeat, quieter */
#define ECHO_LEVEL 0.22f

static size_t samples(uint32_t ms) { return (size_t)ms * SFX_RATE / 1000; }

size_t sfx_length(uint8_t cue)
{
    if (cue >= SOUNDS) return 0;
    uint32_t end = 0;
    for (int i = 0; i < SEQUENCES[cue].count; ++i) {
        const uint32_t e = SEQUENCES[cue].voices[i].at + SEQUENCES[cue].voices[i].ms;
        if (e > end) end = e;
    }
    return end ? samples(end + ECHO_MS) : 0;
}

static float noise(uint32_t i)
{
    uint32_t x = i * 2654435761u;
    x ^= x >> 13;
    x *= 1274126177u;
    return (int32_t)x / 2147483648.0f;
}

/* A sine of `cycles` turns as two parabolas: a fraction of sinf's time, and dozens are needed a sample. */
static float wave_at(float cycles)
{
    const float x = 2 * (cycles - (int32_t)cycles) - 1;
    const float y = 4 * x * (1 - fabsf(x));
    return -(0.225f * (y * fabsf(y) - y) + y);
}

static float fourth(float x) { return x > 0 ? x * x * x * x : 0; }

/* Sample `k` of one voice, -1..1 before its volume. */
static float voice(const voice_t *v, int32_t k)
{
    const int32_t len = (int32_t)samples(v->ms);
    if (k < 0 || k >= len) return 0;
    const float t = (float)k / SFX_RATE, x = (float)k / len;
    const float phase = (v->f0 + (v->f1 - v->f0) * 0.5f * x) * t;   /* in cycles; a linear slide */
    float out, shape;
    switch (v->wave) {
    case BELL:   /* two partials, the upper one dying first */
        shape = fourth(1 - x);
        out = (wave_at(phase) + 0.35f * shape * wave_at(2 * phase) + 0.15f * shape * wave_at(3.01f * phase)) / 1.5f;
        break;
    case PAD:    /* two slightly detuned sines that swell and fade */
        shape = x < 0.2f ? x / 0.2f : (1 - x) / 0.8f;
        out = 0.5f * (wave_at(phase) + wave_at(phase * 1.004f));
        break;
    case SWEEP:  /* a rounded square: brighter than a sine, without the buzz */
        shape = 1 - 0.6f * x;
        out = 2.5f * wave_at(phase);
        out = out > 0.8f ? 0.8f : out < -0.8f ? -0.8f : out;
        break;
    case TICK:   /* a wooden knock */
        shape = fourth(1 - x) * fourth(1 - x);
        out = 0.8f * wave_at(phase) + 0.4f * noise((uint32_t)k) * fourth(1 - 8 * x);
        break;
    default: {   /* HISS: noise, held for longer the lower the pitch, so it sweeps with f0 -> f1 */
        const float f = v->f0 + (v->f1 - v->f0) * x;
        const uint32_t hold = f >= SFX_RATE ? 1 : (uint32_t)(SFX_RATE / f) + 1;
        shape = 1 - x;
        out = 0.5f * (noise((uint32_t)k / hold) + noise((uint32_t)(k + 1) / hold));
        break;
    }
    }
    /* 3 ms in and 8 ms out, so nothing clicks */
    if (k < (int32_t)samples(3)) shape *= (float)k / samples(3);
    if (len - k < (int32_t)samples(8)) shape *= (float)(len - k) / samples(8);
    return out * shape;
}

size_t sfx_render(uint8_t cue, size_t from, int16_t *out, size_t max)
{
    const size_t total = sfx_length(cue);
    size_t written = 0;
    for (; written < max && from + written < total; ++written) {
        const int32_t k = (int32_t)(from + written);
        float sum = 0;
        for (int i = 0; i < SEQUENCES[cue].count; ++i) {
            const voice_t *v = &SEQUENCES[cue].voices[i];
            const int32_t at = k - (int32_t)samples(v->at);
            sum += v->volume * 0.01f * (voice(v, at) + ECHO_LEVEL * voice(v, at - (int32_t)samples(ECHO_MS)));
        }
        /* a soft limit: chords stay loud without ever clipping */
        sum = sum > 1.25f ? 1.25f : sum < -1.25f ? -1.25f : sum;
        out[written] = (int16_t)(18000.0f * (sum - 0.21f * sum * sum * sum));
    }
    return written;
}
