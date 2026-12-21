@ Bad Apple!! player for Pokémon FireRed / LeafGreen (GBA & Switch Sloop).
@ Loaded at 0x08F40000 (unused 0xFF ROM tail on all twelve revision 0x0A FRLG cartridges).
@ Entry point: 0x08F40005 (THUMB, called via ScrCmd_callnative through Mom's RAM script).
@
@ Default style (0): Pallet Town Cutout — keeps BG1/BG2/BG3/OBJ (Mom's house, Mom, Red)
@ live underneath while Bad Apple!! silhouettes act as a moving transparent portal!
@ Press SELECT during playback to cycle:
@   0 = Pallet Town Cutout  |  1 = Classic B&W  |  2 = FireRed Crimson  |  3 = Game Boy Green
@ Press B or START to exit cleanly back to Pallet Town.
@
@ Uses charblock 3 (0x0600C000) + screenblock 31 (0x0600F800) + BG Palette 15 (0x050001E0)
@ so FRLG's overworld tiles (charblocks 0..1) and palettes (0..12) remain untouched!

    .syntax unified
    .thumb
    .text
    .global _start

    .equ IO_BASE,           0x04000000
    .equ PAL0_ADDR,         0x05000000
    .equ PAL15_BASE,        0x050001E0
    .equ VRAM_TILES,        0x0600C000      @ charblock 3 (unused by overworld BG1..BG3)
    .equ VRAM_MAP,          0x0600F800      @ screenblock 31

    .equ SAVED_TILES,       0x0201C000      @ 512 bytes (16 tiles * 32B)
    .equ SAVED_MAP,         0x0201C200      @ 2048 bytes (screenblock 31)
    .equ SAVED_PAL,         0x0201CA00      @ 32 bytes (BG palette 15)
    .equ SAVED_IO,          0x0201CA20      @ 32 bytes
    .equ STATE,             0x0201CA40      @ 64 bytes
    .equ CUR_FB,            0x0201CB00      @ 280 bytes max (80 B in compact mode)
    .equ CHUNK_BUF,         0x0201CC20      @ 8960 bytes max (5120 B in compact mode)
    .equ AUDIO_BUF,         0x0201EF20      @ 4096 bytes (LZ77-decompressed audio chunk)

    @ Offsets in SAVED_IO
    .equ SIO_IME,           0x00
    .equ SIO_DISPCNT,       0x02
    .equ SIO_BG0CNT,        0x04
    .equ SIO_BLDCNT,        0x06
    .equ SIO_SOUNDCNT_L,    0x08
    .equ SIO_SOUNDCNT_H,    0x0A
    .equ SIO_SOUNDCNT_X,    0x0C
    .equ SIO_PAL0,          0x0E

    @ Offsets in STATE
    .equ ST_BASE,           0x00
    .equ ST_AUDIO_PTR,      0x04
    .equ ST_AUDIO_WAIT,     0x08
    .equ ST_FRAME_IDX,      0x0C
    .equ ST_FRAME_WAIT,     0x10
    .equ ST_CHUNK_IDX,      0x14
    .equ ST_FRAME_IN_CHUNK, 0x18
    .equ ST_VBLANK_COUNT,   0x1C
    .equ ST_NUM_FRAMES,     0x20
    .equ ST_VBLANKS_PER_FR, 0x24
    .equ ST_CHUNK_TABLE,    0x28
    .equ ST_CHUNK_FRAMES,   0x2C
    .equ ST_AUDIO_TABLE,    0x30
    .equ ST_AUDIO_CHUNK,    0x34
    .equ ST_MODE,           0x38
    .equ ST_STYLE,          0x3C            @ 0=Cutout, 1=B&W, 2=FireRed, 3=GB Green
    .equ ST_SEL_PREV,       0x40            @ SELECT debounce

    @ Offsets in ROM Header (at base + 0x0500)
    .equ HDR_OFF,           0x0500
    .equ HDR_NUM_FRAMES,    0x00
    .equ HDR_CHUNK_FRAMES,  0x04
    .equ HDR_VBLANKS_PER_FR,0x08
    .equ HDR_NUM_CHUNKS,    0x0C
    .equ HDR_CHUNK_TBL_OFF, 0x10
    .equ HDR_AUDIO_TBL_OFF, 0x14
    .equ HDR_MODE,          0x18

_start:
    .word   0x41444142                      @ "BADA" magic at +0x0000

    .thumb_func
bad_apple_main:
    push    {r4-r7, lr}

    ldr     r7, =0x08F40000
    ldr     r6, =STATE
    str     r7, [r6, #ST_BASE]

    @ Save REG_IME and disable interrupts
    ldr     r4, =IO_BASE
    ldr     r5, =SAVED_IO
    ldr     r0, =0x04000208
    ldrh    r1, [r0]
    strh    r1, [r5, #SIO_IME]
    movs    r1, #0
    strh    r1, [r0]

    @ Save IO registers + PAL0[0] backdrop
    ldrh    r0, [r4, #0x00]                 @ DISPCNT
    strh    r0, [r5, #SIO_DISPCNT]
    ldrh    r0, [r4, #0x08]                 @ BG0CNT
    strh    r0, [r5, #SIO_BG0CNT]
    movs    r1, #0x50
    ldrh    r0, [r4, r1]                    @ BLDCNT
    strh    r0, [r5, #SIO_BLDCNT]
    ldr     r3, =0x04000080
    ldrh    r0, [r3, #0x00]                 @ SOUNDCNT_L
    strh    r0, [r5, #SIO_SOUNDCNT_L]
    ldrh    r0, [r3, #0x02]                 @ SOUNDCNT_H
    strh    r0, [r5, #SIO_SOUNDCNT_H]
    ldrh    r0, [r3, #0x04]                 @ SOUNDCNT_X
    strh    r0, [r5, #SIO_SOUNDCNT_X]
    ldr     r0, =PAL0_ADDR
    ldrh    r0, [r0]
    strh    r0, [r5, #SIO_PAL0]

    @ Backup charblock 3 tiles (512B), screenblock 31 (2048B), BG Palette 15 (32B)
    ldr     r0, =VRAM_TILES
    ldr     r1, =SAVED_TILES
    movs    r2, #128
    bl      copy_words

    ldr     r0, =VRAM_MAP
    ldr     r1, =SAVED_MAP
    movs    r2, #1
    lsls    r2, #9
    bl      copy_words

    ldr     r0, =PAL15_BASE
    ldr     r1, =SAVED_PAL
    movs    r2, #8
    bl      copy_words

    @ Setup BG0: priority 0 (top), charblock 3, screenblock 31, 4bpp, 32x32
    ldr     r0, =0x1F0C
    strh    r0, [r4, #0x08]
    movs    r0, #0
    strh    r0, [r4, #0x10]                 @ BG0HOFS = 0
    strh    r0, [r4, #0x12]                 @ BG0VOFS = 0
    movs    r1, #0x50
    strh    r0, [r4, r1]                    @ BLDCNT = 0

    @ Generate 16 4bpp 2x2 macro-pixel tiles at charblock 3 (0x0600C000)
    ldr     r0, =VRAM_TILES
    movs    r1, #0
    ldr     r5, =0x00001111
gen_tile_loop:
    movs    r2, #0
    movs    r3, #1
    tst     r1, r3
    beq     1f
    orrs    r2, r5
1:  movs    r3, #2
    tst     r1, r3
    beq     2f
    lsls    r3, r5, #16
    orrs    r2, r3
2:  str     r2, [r0, #0]
    str     r2, [r0, #4]
    str     r2, [r0, #8]
    str     r2, [r0, #12]

    movs    r2, #0
    movs    r3, #4
    tst     r1, r3
    beq     3f
    orrs    r2, r5
3:  movs    r3, #8
    tst     r1, r3
    beq     4f
    lsls    r3, r5, #16
    orrs    r2, r3
4:  str     r2, [r0, #16]
    str     r2, [r0, #20]
    str     r2, [r0, #24]
    str     r2, [r0, #28]

    adds    r0, #32
    adds    r1, #1
    cmp     r1, #16
    blt     gen_tile_loop

    @ Zero CUR_FB and apply default style 0 (Pallet Town Cutout)
    ldr     r0, =CUR_FB
    movs    r1, #70
    movs    r2, #0
1:  str     r2, [r0]
    adds    r0, #4
    subs    r1, #1
    bne     1b

    movs    r0, #0
    str     r0, [r6, #ST_STYLE]
    str     r0, [r6, #ST_SEL_PREV]
    bl      apply_style

    @ Setup GBA PSG Audio (4 channels, DirectSound muted)
    ldr     r3, =0x04000080
    movs    r0, #0x80
    strh    r0, [r3, #0x04]                 @ SOUNDCNT_X = master enable
    ldr     r0, =0xFF77
    strh    r0, [r3, #0x00]                 @ SOUNDCNT_L = all 4 PSG L+R, max vol
    movs    r0, #0x02
    strh    r0, [r3, #0x02]                 @ SOUNDCNT_H = PSG 100%, DMA muted

    ldr     r3, =0x04000060
    movs    r0, #0
    strh    r0, [r3, #0x00]
    strh    r0, [r3, #0x02]
    strh    r0, [r3, #0x08]
    strh    r0, [r3, #0x18]

    @ Program Ch3 Wave RAM (bank 0) with punchy sawtooth bass wave
    movs    r0, #0x40
    strh    r0, [r3, #0x10]
    ldr     r0, =0x04000090
    ldr     r1, =0xCCDDEEFF
    str     r1, [r0, #0]
    ldr     r1, =0x8899AABB
    str     r1, [r0, #4]
    ldr     r1, =0x44556677
    str     r1, [r0, #8]
    ldr     r1, =0x00112233
    str     r1, [r0, #12]
    movs    r0, #0x80
    strh    r0, [r3, #0x10]
    movs    r0, #0
    strh    r0, [r3, #0x12]

    @ Initialize playback state from ROM Header (at base + HDR_OFF)
    movs    r0, #5
    lsls    r0, #8
    adds    r5, r7, r0
    ldr     r0, [r5, #HDR_NUM_FRAMES]
    str     r0, [r6, #ST_NUM_FRAMES]
    ldr     r0, [r5, #HDR_CHUNK_FRAMES]
    str     r0, [r6, #ST_CHUNK_FRAMES]
    ldr     r0, [r5, #HDR_VBLANKS_PER_FR]
    str     r0, [r6, #ST_VBLANKS_PER_FR]
    ldr     r0, [r5, #HDR_CHUNK_TBL_OFF]
    adds    r0, r7, r0
    str     r0, [r6, #ST_CHUNK_TABLE]
    ldr     r0, [r5, #HDR_AUDIO_TBL_OFF]
    adds    r0, r7, r0
    str     r0, [r6, #ST_AUDIO_TABLE]
    ldr     r0, [r5, #HDR_MODE]
    str     r0, [r6, #ST_MODE]

    @ Decompress initial audio chunk 0 into AUDIO_BUF
    movs    r0, #0
    str     r0, [r6, #ST_AUDIO_CHUNK]
    ldr     r4, [r6, #ST_AUDIO_TABLE]
    ldr     r0, [r4]
    adds    r0, r7, r0
    ldr     r1, =AUDIO_BUF
    swi     #0x11
    ldr     r0, =AUDIO_BUF
    str     r0, [r6, #ST_AUDIO_PTR]

    movs    r0, #0
    str     r0, [r6, #ST_AUDIO_WAIT]
    str     r0, [r6, #ST_FRAME_IDX]
    str     r0, [r6, #ST_CHUNK_IDX]
    str     r0, [r6, #ST_FRAME_IN_CHUNK]
    str     r0, [r6, #ST_VBLANK_COUNT]
    movs    r0, #1
    str     r0, [r6, #ST_FRAME_WAIT]

@ ============================================================================
@ Main 60 Hz VBlank Loop
@ ============================================================================
main_loop:
    ldr     r4, =IO_BASE
1:  ldrh    r0, [r4, #6]
    cmp     r0, #160
    bge     1b
2:  ldrh    r0, [r4, #6]
    cmp     r0, #160
    blt     2b

    ldr     r0, [r6, #ST_VBLANK_COUNT]
    adds    r0, #1
    str     r0, [r6, #ST_VBLANK_COUNT]
    cmp     r0, #30
    blt     skip_key_check
    ldr     r1, =0x04000130
    ldrh    r1, [r1]
    mvns    r1, r1                          @ pressed bits = 1
    movs    r2, #0x0A                       @ B (0x02) | START (0x08)
    tst     r1, r2
    beq     check_select
    b       exit_player

check_select:
    movs    r2, #0x04                       @ SELECT (bit 2)
    ands    r1, r2
    ldr     r2, [r6, #ST_SEL_PREV]
    str     r1, [r6, #ST_SEL_PREV]
    cmp     r1, #0
    beq     skip_key_check
    cmp     r2, #0
    bne     skip_key_check
    ldr     r0, [r6, #ST_STYLE]
    adds    r0, #1
    movs    r1, #3
    ands    r0, r1
    str     r0, [r6, #ST_STYLE]
    bl      apply_style
skip_key_check:

    @ ------------------------------------------------------------------------
    @ Audio Tick (4-channel GBA PSG bytecode, LZ77-chunked)
    @ ------------------------------------------------------------------------
    ldr     r0, [r6, #ST_AUDIO_WAIT]
    cmp     r0, #0
    beq     audio_process
    subs    r0, #1
    str     r0, [r6, #ST_AUDIO_WAIT]
    b       audio_done

audio_process:
    ldr     r5, [r6, #ST_AUDIO_PTR]
    ldr     r4, =0x04000060
audio_cmd_loop:
    ldrb    r0, [r5]
    adds    r5, #1
    cmp     r0, #0x80
    blt     audio_wait_cmd
    beq     audio_end_cmd

    cmp     r0, #0x81
    beq     aud_ch1_on
    cmp     r0, #0x82
    beq     aud_ch1_off
    cmp     r0, #0x83
    beq     aud_ch2_on
    cmp     r0, #0x84
    beq     aud_ch2_off
    cmp     r0, #0x85
    beq     aud_ch3_on
    cmp     r0, #0x86
    beq     aud_ch3_off
    cmp     r0, #0x87
    beq     aud_ch4_hit
    cmp     r0, #0x88
    beq     aud_next_chunk
    b       audio_cmd_loop

audio_wait_cmd:
    str     r0, [r6, #ST_AUDIO_WAIT]
    str     r5, [r6, #ST_AUDIO_PTR]
    b       audio_done

aud_next_chunk:
    ldr     r1, [r6, #ST_AUDIO_CHUNK]
    adds    r1, #1
    str     r1, [r6, #ST_AUDIO_CHUNK]
    ldr     r2, [r6, #ST_AUDIO_TABLE]
    lsls    r1, #2
    ldr     r0, [r2, r1]
    adds    r0, r7, r0
    ldr     r1, =AUDIO_BUF
    swi     #0x11
    ldr     r5, =AUDIO_BUF
    ldr     r4, =0x04000060
    b       audio_cmd_loop

audio_end_cmd:
    subs    r5, #1
    str     r5, [r6, #ST_AUDIO_PTR]
    movs    r0, #0
    mvns    r0, r0
    str     r0, [r6, #ST_AUDIO_WAIT]
    movs    r0, #0
    strh    r0, [r4, #0x02]
    strh    r0, [r4, #0x08]
    strh    r0, [r4, #0x12]
    strh    r0, [r4, #0x18]
    b       audio_done

aud_ch1_on:
    bl      read_freq
    ldr     r2, =0xD580                     @ 50% duty, vol 13, slow decay 5
    strh    r2, [r4, #0x02]
    strh    r1, [r4, #0x04]
    b       audio_cmd_loop

aud_ch1_off:
    movs    r1, #0
    strh    r1, [r4, #0x02]
    movs    r1, #0x80
    lsls    r1, #8
    strh    r1, [r4, #0x04]
    b       audio_cmd_loop

aud_ch2_on:
    bl      read_freq
    ldr     r2, =0xA340                     @ 25% duty, vol 10, decay 3
    strh    r2, [r4, #0x08]
    strh    r1, [r4, #0x0C]
    b       audio_cmd_loop

aud_ch2_off:
    movs    r1, #0
    strh    r1, [r4, #0x08]
    movs    r1, #0x80
    lsls    r1, #8
    strh    r1, [r4, #0x0C]
    b       audio_cmd_loop

aud_ch3_on:
    bl      read_freq
    movs    r2, #0x20
    lsls    r2, #8
    strh    r2, [r4, #0x12]
    strh    r1, [r4, #0x14]
    b       audio_cmd_loop

aud_ch3_off:
    movs    r1, #0
    strh    r1, [r4, #0x12]
    b       audio_cmd_loop

aud_ch4_hit:
    ldrb    r1, [r5]
    ldrb    r2, [r5, #1]
    adds    r5, #2
    lsls    r1, #8
    strh    r1, [r4, #0x18]
    movs    r1, #0x80
    lsls    r1, #8
    orrs    r2, r1
    strh    r2, [r4, #0x1C]
    b       audio_cmd_loop

audio_done:

    @ ------------------------------------------------------------------------
    @ Video Tick (XOR + GBA BIOS LZ77)
    @ ------------------------------------------------------------------------
    ldr     r0, [r6, #ST_FRAME_WAIT]
    subs    r0, #1
    str     r0, [r6, #ST_FRAME_WAIT]
    beq     video_step
    b       main_loop

video_step:
    ldr     r0, [r6, #ST_VBLANKS_PER_FR]
    str     r0, [r6, #ST_FRAME_WAIT]

    ldr     r0, [r6, #ST_FRAME_IDX]
    ldr     r1, [r6, #ST_NUM_FRAMES]
    cmp     r0, r1
    blt     1f
    b       exit_player
1:
    ldr     r2, [r6, #ST_FRAME_IN_CHUNK]
    cmp     r2, #0
    bne     chunk_ready

    ldr     r3, [r6, #ST_CHUNK_IDX]
    ldr     r4, [r6, #ST_CHUNK_TABLE]
    lsls    r3, #2
    ldr     r0, [r4, r3]
    adds    r0, r7, r0
    ldr     r1, =CHUNK_BUF
    swi     #0x11

chunk_ready:
    ldr     r0, [r6, #ST_MODE]
    cmp     r0, #0
    bne     render_compact

    @ --- Mode 0: HQ 56x40 (280 bytes = 70 words) ---
    ldr     r2, [r6, #ST_FRAME_IN_CHUNK]
    movs    r3, #140
    lsls    r3, #1
    muls    r2, r3
    ldr     r0, =CHUNK_BUF
    adds    r0, r0, r2
    ldr     r1, =CUR_FB
    movs    r3, #70
xor_hq:
    ldr     r4, [r0]
    ldr     r5, [r1]
    eors    r5, r4
    str     r5, [r1]
    adds    r0, #4
    adds    r1, #4
    subs    r3, #1
    bne     xor_hq

    @ Compute tile XOR mask (0xF in Cutout style 0, 0 in styles 1..3) + PAL15 (0xF000)
    ldr     r0, [r6, #ST_STYLE]
    movs    r7, #0
    cmp     r0, #0
    bne     1f
    movs    r7, #0x0F
1:  ldr     r0, =0xF000
    orrs    r7, r0                          @ r7 = 0xF00F (cutout) or 0xF000 (solid)

    ldr     r0, =CUR_FB
    ldr     r1, =VRAM_MAP + 2
    movs    r2, #20
row_hq:
    movs    r3, #14
col_hq:
    ldrb    r4, [r0]
    adds    r0, #1
    movs    r5, #0x0F
    ands    r5, r4
    eors    r5, r7
    strh    r5, [r1]
    lsrs    r4, #4
    eors    r4, r7
    strh    r4, [r1, #2]
    adds    r1, #4
    subs    r3, #1
    bne     col_hq
    adds    r1, #8
    subs    r2, #1
    bne     row_hq
    ldr     r7, [r6, #ST_BASE]
    b       advance_frame

    @ --- Mode 1: Compact 28x20 (80 bytes = 20 words, 1 word = 28 bits per row) ---
render_compact:
    ldr     r2, [r6, #ST_FRAME_IN_CHUNK]
    movs    r3, #80
    muls    r2, r3
    ldr     r0, =CHUNK_BUF
    adds    r0, r0, r2
    ldr     r1, =CUR_FB
    movs    r3, #20
xor_cmp:
    ldr     r4, [r0]
    ldr     r5, [r1]
    eors    r5, r4
    str     r5, [r1]
    adds    r0, #4
    adds    r1, #4
    subs    r3, #1
    bne     xor_cmp

    ldr     r0, [r6, #ST_STYLE]
    movs    r7, #0
    cmp     r0, #0
    bne     1f
    movs    r7, #0x0F
1:  ldr     r0, =0xF000
    orrs    r7, r0

    ldr     r0, =CUR_FB
    ldr     r1, =VRAM_MAP + 2
    movs    r2, #20
row_cmp:
    ldr     r4, [r0]
    adds    r0, #4
    movs    r3, #28
col_cmp:
    movs    r5, #0
    lsrs    r4, #1
    bcc     1f
    movs    r5, #15
1:  eors    r5, r7
    strh    r5, [r1]
    adds    r1, #2
    subs    r3, #1
    bne     col_cmp
    adds    r1, #8
    subs    r2, #1
    bne     row_cmp
    ldr     r7, [r6, #ST_BASE]

advance_frame:
    ldr     r0, [r6, #ST_FRAME_IDX]
    adds    r0, #1
    str     r0, [r6, #ST_FRAME_IDX]

    ldr     r0, [r6, #ST_FRAME_IN_CHUNK]
    adds    r0, #1
    ldr     r1, [r6, #ST_CHUNK_FRAMES]
    cmp     r0, r1
    blt     1f
    movs    r0, #0
    ldr     r1, [r6, #ST_CHUNK_IDX]
    adds    r1, #1
    str     r1, [r6, #ST_CHUNK_IDX]
1:  str     r0, [r6, #ST_FRAME_IN_CHUNK]
    b       main_loop

    .ltorg

@ ============================================================================
@ Apply Visual Style (r6 = STATE): 0=Pallet Town Cutout, 1=B&W, 2=FireRed, 3=GB
@ ============================================================================
apply_style:
    push    {r4-r5, lr}
    ldr     r0, [r6, #ST_STYLE]
    ldr     r4, =IO_BASE
    ldr     r5, =SAVED_IO
    cmp     r0, #0
    bne     style_solid

    @ Style 0: Pallet Town Cutout — keep BG1..BG3+OBJ live, BG0 on top with PAL15[1]=black
    ldrh    r1, [r5, #SIO_DISPCNT]
    ldr     r2, =0x1FFF                     @ clear window bits 13..15 so nothing clips BG0
    ands    r1, r2
    movs    r2, #1
    lsls    r2, #8                          @ ensure BG0 enabled (0x0100)
    orrs    r1, r2
    strh    r1, [r4, #0x00]
    ldrh    r1, [r5, #SIO_PAL0]
    ldr     r2, =PAL0_ADDR
    strh    r1, [r2]
    ldr     r2, =PAL15_BASE
    movs    r1, #0
    strh    r1, [r2, #2]                    @ PAL15[1] = pure black mask
    ldr     r1, =0xF00FF00F                 @ fill screenblock 31 with solid black tile 15 (PAL15)
    b       fill_map_style

style_solid:
    movs    r1, #1
    lsls    r1, #8                          @ Mode 0, BG0 only (0x0100)
    strh    r1, [r4, #0x00]
    cmp     r0, #1
    beq     st_bw
    cmp     r0, #2
    beq     st_fr
    @ Style 3: Game Boy Pocket Green
    ldr     r1, =0x0CE3
    ldr     r2, =0x0EF3
    b       st_set_pal
st_bw:
    movs    r1, #0x00
    ldr     r2, =0x7FFF
    b       st_set_pal
st_fr:
    ldr     r1, =0x0807
    ldr     r2, =0x2F3F
st_set_pal:
    ldr     r3, =PAL0_ADDR
    strh    r1, [r3]
    ldr     r3, =PAL15_BASE
    strh    r2, [r3, #2]
    ldr     r1, =0xF000F000                 @ fill screenblock 31 with tile 0 (PAL15)

fill_map_style:
    ldr     r0, =VRAM_MAP
    movs    r2, #1
    lsls    r2, #9
1:  str     r1, [r0]
    adds    r0, #4
    subs    r2, #1
    bne     1b
    pop     {r4-r5, pc}

@ ============================================================================
@ Clean Exit & Hardware Restore
@ ============================================================================
exit_player:
    ldr     r4, =0x04000060
    movs    r0, #0
    strh    r0, [r4, #0x02]
    strh    r0, [r4, #0x08]
    strh    r0, [r4, #0x10]
    strh    r0, [r4, #0x12]
    strh    r0, [r4, #0x18]

    ldr     r0, =SAVED_TILES
    ldr     r1, =VRAM_TILES
    movs    r2, #128
    bl      copy_words

    ldr     r0, =SAVED_MAP
    ldr     r1, =VRAM_MAP
    movs    r2, #1
    lsls    r2, #9
    bl      copy_words

    ldr     r0, =SAVED_PAL
    ldr     r1, =PAL15_BASE
    movs    r2, #8
    bl      copy_words

    ldr     r4, =IO_BASE
    ldr     r5, =SAVED_IO
    ldrh    r0, [r5, #SIO_PAL0]
    ldr     r1, =PAL0_ADDR
    strh    r0, [r1]
    ldr     r3, =0x04000080
    ldrh    r0, [r5, #SIO_SOUNDCNT_X]
    strh    r0, [r3, #0x04]
    ldrh    r0, [r5, #SIO_SOUNDCNT_L]
    strh    r0, [r3, #0x00]
    ldrh    r0, [r5, #SIO_SOUNDCNT_H]
    strh    r0, [r3, #0x02]
    ldrh    r0, [r5, #SIO_BLDCNT]
    movs    r1, #0x50
    strh    r0, [r4, r1]
    ldrh    r0, [r5, #SIO_BG0CNT]
    strh    r0, [r4, #0x08]
    ldrh    r0, [r5, #SIO_DISPCNT]
    strh    r0, [r4, #0x00]

    ldr     r1, =0x04000130
1:  ldrh    r0, [r1]
    movs    r2, #0x0A
    ands    r0, r2
    cmp     r0, r2
    bne     1b

    ldr     r0, =0x04000208
    ldrh    r1, [r5, #SIO_IME]
    strh    r1, [r0]

    pop     {r4-r7, pc}

copy_words:
1:  ldr     r3, [r0]
    str     r3, [r1]
    adds    r0, #4
    adds    r1, #4
    subs    r2, #1
    bne     1b
    bx      lr

read_freq:
    ldrb    r1, [r5]
    ldrb    r2, [r5, #1]
    adds    r5, #2
    lsls    r2, #8
    orrs    r1, r2
    movs    r2, #0x80
    lsls    r2, #8
    orrs    r1, r2
    bx      lr

    .pool
