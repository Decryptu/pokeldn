#!/usr/bin/env python3
"""Build a Bad Apple!! ROM-tail payload (0x08F40000) for FireRed/LeafGreen.

Supports two video modes:
  - compact (default): 28x20 fullscreen (224x160 centered, 8x8 GBA pixels/px,
    80 B/frame, 64 frames/chunk) -> ~48-56 KiB total (~4-5 min over Switch Mystery Gift)
  - hq: 56x40 fullscreen (224x160 centered, 4x4 GBA pixels/px,
    280 B/frame, 32 frames/chunk) -> ~250 KiB total

Audio: full 3m39s 4-channel GBA hardware PSG chiptune (Square 1 vocals, Square 2 synth,
Wave bass, Noise drums) split into 4 KiB GBA BIOS LZ77 (SWI 0x11) chunks (~3 KiB total).
"""

import argparse
import struct
import subprocess
import tempfile
from pathlib import Path

GBA_FPS = 16777216.0 / 280896.0  # 59.72750056960583 Hz
ROM_LOAD_ADDR = 0x08F40000
ROM_LOAD_OFFSET = ROM_LOAD_ADDR - 0x08000000
MAGIC = b"BADA"
HDR_OFF = 0x0500
HDR_SIZE = 32

TILES_W = 28                     # 28 * 8 = 224 px (centered in 240px -> 8px pillarbox each side)
TILES_H = 20                     # 20 * 8 = 160 px (full height)

MODE_HQ = 0                      # 56x40 (2x2 tiles, 280 B/frame, 32 frames/chunk)
MODE_COMPACT = 1                 # 28x20 (1x1 tiles, 80 B/frame, 64 frames/chunk)

HQ_PIX_W, HQ_PIX_H = TILES_W * 2, TILES_H * 2
HQ_FRAME_BYTES = (TILES_W * TILES_H) // 2  # 280
HQ_CHUNK_FRAMES = 32

CMP_PIX_W, CMP_PIX_H = TILES_W, TILES_H
CMP_FRAME_BYTES = TILES_H * 4              # 80 (20 rows x 1 u32 word holding 28 bits)
CMP_CHUNK_FRAMES = 64

AUDIO_CHUNK_MAX = 4000           # safely under 4096 B AUDIO_BUF

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ASM = REPO_ROOT / "asm" / "rom" / "bad-apple.s"


def gba_lz77_compress(data: bytes) -> bytes:
    """Compress data in GBA BIOS SWI 0x11 (LZ77UnCompWram, type 0x10) format."""
    n = len(data)
    out = bytearray([0x10, n & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF])
    i = 0
    head: dict[bytes, list[int]] = {}
    while i < n:
        flag_pos = len(out)
        out.append(0)
        flags = 0
        for bit in range(8):
            if i >= n:
                break
            best_len = 0
            best_disp = 0
            if i + 3 <= n:
                key = data[i:i + 3]
                cands = head.get(key)
                if cands:
                    min_pos = max(0, i - 4096)
                    for pos in reversed(cands):
                        if pos < min_pos:
                            break
                        ml = 3
                        lim = min(18, n - i)
                        while ml < lim and data[pos + ml] == data[i + ml]:
                            ml += 1
                        if ml > best_len:
                            best_len = ml
                            best_disp = i - pos
                            if ml == 18:
                                break
            if best_len >= 3:
                flags |= 1 << (7 - bit)
                d = best_disp - 1
                out.append(((best_len - 3) << 4) | (d >> 8))
                out.append(d & 0xFF)
                for k in range(i, min(i + best_len, n - 2)):
                    head.setdefault(data[k:k + 3], []).append(k)
                i += best_len
            else:
                out.append(data[i])
                if i + 3 <= n:
                    head.setdefault(data[i:i + 3], []).append(i)
                i += 1
        out[flag_pos] = flags
    while len(out) & 3:
        out.append(0)
    return bytes(out)


def pack_frames_hq(raw_gray_frames: list[bytes]) -> list[bytes]:
    """Pack 56x40 grayscale frames into 280-byte 2x2-tile-nibble XOR-delta frames."""
    prev = bytes(HQ_FRAME_BYTES)
    xors: list[bytes] = []
    for frame in raw_gray_frames:
        packed = bytearray(HQ_FRAME_BYTES)
        idx = 0
        for ty in range(TILES_H):
            y0 = (ty * 2) * HQ_PIX_W
            y1 = (ty * 2 + 1) * HQ_PIX_W
            for tx in range(0, TILES_W, 2):
                x0 = tx * 2
                t0 = (
                    (1 if frame[y0 + x0] >= 128 else 0)
                    | (2 if frame[y0 + x0 + 1] >= 128 else 0)
                    | (4 if frame[y1 + x0] >= 128 else 0)
                    | (8 if frame[y1 + x0 + 1] >= 128 else 0)
                )
                x1 = (tx + 1) * 2
                t1 = (
                    (1 if frame[y0 + x1] >= 128 else 0)
                    | (2 if frame[y0 + x1 + 1] >= 128 else 0)
                    | (4 if frame[y1 + x1] >= 128 else 0)
                    | (8 if frame[y1 + x1 + 1] >= 128 else 0)
                )
                packed[idx] = t0 | (t1 << 4)
                idx += 1
        xors.append(bytes(a ^ b for a, b in zip(prev, packed)))
        prev = packed
    return xors


def pack_frames_compact(raw_gray_frames: list[bytes]) -> list[bytes]:
    """Pack 28x20 grayscale frames into 80-byte (20 u32 words, 28 bits/row) XOR-delta frames."""
    prev = bytes(CMP_FRAME_BYTES)
    xors: list[bytes] = []
    for frame in raw_gray_frames:
        packed = bytearray(CMP_FRAME_BYTES)
        for ty in range(TILES_H):
            row_off = ty * CMP_PIX_W
            word = 0
            for tx in range(TILES_W):
                if frame[row_off + tx] >= 128:
                    word |= 1 << tx
            struct.pack_into("<I", packed, ty * 4, word)
        xors.append(bytes(a ^ b for a, b in zip(prev, packed)))
        prev = packed
    return xors


def encode_video(mp4_path: Path, mode: int = MODE_COMPACT,
                 vblanks_per_frame: int = 8) -> tuple[list[bytes], int, int]:
    """Extract frames via ffmpeg, XOR-delta, and GBA-LZ77 compress into chunks."""
    if mode == MODE_COMPACT:
        pw, ph, chunk_fr, pack_fn = CMP_PIX_W, CMP_PIX_H, CMP_CHUNK_FRAMES, pack_frames_compact
    else:
        pw, ph, chunk_fr, pack_fn = HQ_PIX_W, HQ_PIX_H, HQ_CHUNK_FRAMES, pack_frames_hq
    fps = GBA_FPS / vblanks_per_frame
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(mp4_path),
        "-vf", f"fps={fps:.6f},scale={pw}:{ph}:flags=area",
        "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ]
    raw = subprocess.check_output(cmd)
    frame_len = pw * ph
    n_frames = len(raw) // frame_len
    frames = [raw[i * frame_len:(i + 1) * frame_len] for i in range(n_frames)]
    xors = pack_fn(frames)
    chunks = [gba_lz77_compress(b"".join(xors[i:i + chunk_fr]))
              for i in range(0, len(xors), chunk_fr)]
    return chunks, n_frames, chunk_fr


def midi_note_to_gba_sq(note: int) -> int:
    hz = 440.0 * (2.0 ** ((note - 69) / 12.0))
    return max(0, min(2047, round(2048.0 - 131072.0 / hz)))


def midi_note_to_gba_wave(note: int) -> int:
    hz = 440.0 * (2.0 ** ((note - 69) / 12.0))
    return max(0, min(2047, round(2048.0 - 65536.0 / hz)))


def parse_midi_tracks(path: Path) -> tuple[int, list[list[tuple[int, str, int, int]]]]:
    data = path.read_bytes()
    assert data[:4] == b"MThd"
    hdr_len = struct.unpack(">I", data[4:8])[0]
    _fmt, ntracks, ppqn = struct.unpack(">HHH", data[8:14])
    pos = 8 + hdr_len
    tracks = []
    for _ in range(ntracks):
        assert data[pos:pos + 4] == b"MTrk"
        tlen = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        end = pos + 8 + tlen
        p = pos + 8
        tick = 0
        running = 0
        evs = []
        while p < end:
            dt = 0
            while True:
                b = data[p]; p += 1
                dt = (dt << 7) | (b & 0x7F)
                if not (b & 0x80):
                    break
            tick += dt
            st = data[p]
            if st & 0x80:
                p += 1
                if st < 0xF0:
                    running = st
            else:
                st = running
            if st == 0xFF:
                p += 1
                ml = 0
                while True:
                    b = data[p]; p += 1
                    ml = (ml << 7) | (b & 0x7F)
                    if not (b & 0x80):
                        break
                p += ml
            elif st in (0xF0, 0xF7):
                ml = 0
                while True:
                    b = data[p]; p += 1
                    ml = (ml << 7) | (b & 0x7F)
                    if not (b & 0x80):
                        break
                p += ml
            else:
                cmd = st & 0xF0
                if cmd in (0xC0, 0xD0):
                    p += 1
                else:
                    d1, d2 = data[p], data[p + 1]; p += 2
                    if cmd == 0x90 and d2 > 0:
                        evs.append((tick, "on", d1, d2))
                    elif cmd == 0x80 or (cmd == 0x90 and d2 == 0):
                        evs.append((tick, "off", d1, 0))
        tracks.append(evs)
        pos = end
    return ppqn, tracks


def encode_audio_chunks(midi_path: Path, bpm: float = 138.0, offset_sec: float = 1.347) -> list[bytes]:
    """Convert badapple_full.mid into a rich, priority-merged 4-channel GBA PSG bytecode stream
    split into <=4 KiB GBA BIOS LZ77 chunks.
      Ch1 (Square 1, 50% sustained): Vocals (6) > Synth1 (5) > Synth2 (4)
      Ch2 (Square 2, 25% crisp):     Arp (8) > Synth1 (5) > Guitar (7) > Synth2 (4) (avoids Ch1 unison)
      Ch3 (Sawtooth Wave Bass):      Bass (9) > Sub bass (3)
      Ch4 (Noise Drums):             Kick / Snare / Crash / Hi-hat (Track 2)
    """
    ppqn, tracks = parse_midi_tracks(midi_path)

    def tick_to_vblank(tick: int) -> int:
        sec = offset_sec + (tick / ppqn) * (60.0 / bpm)
        return max(0, round(sec * GBA_FPS))

    def track_timeline(track_idx: int, min_note: int, max_note: int) -> dict[int, tuple[int | None, bool]]:
        """Build per-vblank (active_note_or_None, retrigger) state transitions for one MIDI track."""
        active: list[int] = []
        grouped: dict[int, list[tuple[str, int]]] = {}
        for tick, kind, note, _vel in tracks[track_idx]:
            grouped.setdefault(tick_to_vblank(tick), []).append((kind, note))
        out: dict[int, tuple[int | None, bool]] = {}
        last = None
        for vb in sorted(grouped):
            retrig = False
            for kind, note in grouped[vb]:
                n = note
                while n < min_note:
                    n += 12
                while n > max_note:
                    n -= 12
                if kind == "on":
                    if n not in active:
                        active.append(n)
                    retrig = True
                else:
                    if n in active:
                        active.remove(n)
            target = max(active) if active else None
            if target != last or (retrig and target is not None):
                out[vb] = (target, retrig)
                last = target
        return out

    # Build individual track state timelines
    t_voc = track_timeline(6, 52, 96)
    t_s1 = track_timeline(5, 52, 96)
    t_s2 = track_timeline(4, 52, 96)
    t_arp = track_timeline(8, 52, 96)
    t_gtr = track_timeline(7, 48, 88)
    t_bas = track_timeline(9, 36, 72)
    t_sub = track_timeline(3, 36, 68)

    events_by_vb: dict[int, list[bytes]] = {}

    def add_ev(vb: int, payload: bytes):
        events_by_vb.setdefault(vb, []).append(payload)

    # Walk all vblanks where any melodic track changes and pick Ch1, Ch2, Ch3 cleanly
    all_vbs = sorted(set(t_voc) | set(t_s1) | set(t_s2) | set(t_arp) | set(t_gtr) | set(t_bas) | set(t_sub))
    cur = {k: None for k in ("voc", "s1", "s2", "arp", "gtr", "bas", "sub")}
    ch_last = {1: None, 2: None, 3: None}

    for vb in all_vbs:
        retrig = {}
        for name, tl in (("voc", t_voc), ("s1", t_s1), ("s2", t_s2), ("arp", t_arp),
                         ("gtr", t_gtr), ("bas", t_bas), ("sub", t_sub)):
            if vb in tl:
                cur[name], retrig[name] = tl[vb]
            else:
                retrig[name] = False

        # Ch1: Vocals > Synth1 > Synth2
        ch1_src = "voc" if cur["voc"] is not None else ("s1" if cur["s1"] is not None else ("s2" if cur["s2"] is not None else None))
        ch1_note = cur[ch1_src] if ch1_src else None
        if ch1_note is not None and (ch1_note != ch_last[1] or retrig.get(ch1_src, False)):
            reg = midi_note_to_gba_sq(ch1_note)
            add_ev(vb, bytes([0x81, reg & 0xFF, (reg >> 8) & 0x07]))
            ch_last[1] = ch1_note
        elif ch1_note is None and ch_last[1] is not None:
            add_ev(vb, bytes([0x82]))
            ch_last[1] = None

        # Ch2: Arp > Synth1 (if not Ch1) > Guitar > Synth2 (if not Ch1)
        ch2_src = None
        for cand in ("arp", "s1", "gtr", "s2"):
            if cand != ch1_src and cur[cand] is not None and cur[cand] != ch1_note:
                ch2_src = cand
                break
        ch2_note = cur[ch2_src] if ch2_src else None
        if ch2_note is not None and (ch2_note != ch_last[2] or retrig.get(ch2_src, False)):
            reg = midi_note_to_gba_sq(ch2_note)
            add_ev(vb, bytes([0x83, reg & 0xFF, (reg >> 8) & 0x07]))
            ch_last[2] = ch2_note
        elif ch2_note is None and ch_last[2] is not None:
            add_ev(vb, bytes([0x84]))
            ch_last[2] = None

        # Ch3: Bass > Sub bass
        ch3_src = "bas" if cur["bas"] is not None else ("sub" if cur["sub"] is not None else None)
        ch3_note = cur[ch3_src] if ch3_src else None
        if ch3_note is not None and (ch3_note != ch_last[3] or retrig.get(ch3_src, False)):
            reg = midi_note_to_gba_wave(ch3_note)
            add_ev(vb, bytes([0x85, reg & 0xFF, (reg >> 8) & 0x07]))
            ch_last[3] = ch3_note
        elif ch3_note is None and ch_last[3] is not None:
            add_ev(vb, bytes([0x86]))
            ch_last[3] = None

    drums_by_vb: dict[int, set[int]] = {}
    for tick, kind, note, _vel in tracks[2]:
        if kind == "on":
            drums_by_vb.setdefault(tick_to_vblank(tick), set()).add(note)
    for vb in sorted(drums_by_vb):
        notes = drums_by_vb[vb]
        if notes & {35, 36}:
            add_ev(vb, bytes([0x87, 0xE1, 0x57]))
        elif notes & {38, 40, 39}:
            add_ev(vb, bytes([0x87, 0xC2, 0x32]))
        elif notes & {49, 57, 46}:
            add_ev(vb, bytes([0x87, 0x93, 0x20]))
        elif notes & {42, 44}:
            add_ev(vb, bytes([0x87, 0x51, 0x10]))

    # Emit atomic commands and split on command boundaries into <=AUDIO_CHUNK_MAX chunks
    raw_chunks: list[bytearray] = [bytearray()]
    cur_vb = 0
    for vb in sorted(events_by_vb):
        cmds: list[bytes] = []
        delta = vb - cur_vb
        while delta > 0:
            step = min(128, delta)
            cmds.append(bytes([step - 1]))
            delta -= step
        cmds.extend(events_by_vb[vb])
        for cmd in cmds:
            if len(raw_chunks[-1]) + len(cmd) + 1 > AUDIO_CHUNK_MAX:
                raw_chunks[-1].append(0x88)  # NEXT_AUDIO_CHUNK
                raw_chunks.append(bytearray())
            raw_chunks[-1].extend(cmd)
        cur_vb = vb
    raw_chunks[-1].append(0x80)  # END_OF_SONG
    return [gba_lz77_compress(bytes(c)) for c in raw_chunks]


def assemble_player(asm_path: Path = DEFAULT_ASM) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        obj = Path(tmp) / "player.o"
        raw = Path(tmp) / "player.bin"
        subprocess.check_call([
            "arm-none-eabi-as", "-mcpu=arm7tdmi", "-mthumb", str(asm_path), "-o", str(obj)
        ])
        subprocess.check_call([
            "arm-none-eabi-objcopy", "-O", "binary", str(obj), str(raw)
        ])
        code = raw.read_bytes()
    assert code[:4] == MAGIC, f"expected {MAGIC!r}, got {code[:4]!r}"
    assert len(code) <= HDR_OFF, f"player code {len(code)} B > {HDR_OFF} B"
    return code


def pack_payload(code: bytes, video_chunks: list[bytes], n_frames: int,
                 audio_chunks: list[bytes], *, mode: int = MODE_COMPACT,
                 chunk_frames: int = CMP_CHUNK_FRAMES, vblanks_per_frame: int = 8) -> bytes:
    out = bytearray(code)
    out.extend(b"\x00" * (HDR_OFF - len(out)))
    out.extend(b"\x00" * HDR_SIZE)

    chunk_tbl_off = len(out)
    out.extend(b"\x00" * (4 * len(video_chunks)))

    audio_tbl_off = len(out)
    out.extend(b"\x00" * (4 * len(audio_chunks)))

    audio_offsets = []
    for ach in audio_chunks:
        audio_offsets.append(len(out))
        out.extend(ach)
        while len(out) & 3:
            out.append(0)

    chunk_offsets = []
    for ch in video_chunks:
        chunk_offsets.append(len(out))
        out.extend(ch)
        while len(out) & 3:
            out.append(0)

    out[HDR_OFF:HDR_OFF + HDR_SIZE] = struct.pack(
        "<8I", n_frames, chunk_frames, vblanks_per_frame, len(video_chunks),
        chunk_tbl_off, audio_tbl_off, mode, 0,
    )
    for i, off in enumerate(chunk_offsets):
        struct.pack_into("<I", out, chunk_tbl_off + i * 4, off)
    for i, off in enumerate(audio_offsets):
        struct.pack_into("<I", out, audio_tbl_off + i * 4, off)
    while len(out) & 0xFFF:
        out.append(0xFF)
    return bytes(out)


def patch_rom(rom_bytes: bytes, payload: bytes) -> bytes:
    end = ROM_LOAD_OFFSET + len(payload)
    if end > len(rom_bytes):
        raise ValueError(f"payload ({len(payload)} B) exceeds ROM end at 0x{ROM_LOAD_ADDR:08X}")
    if any(b != 0xFF for b in rom_bytes[ROM_LOAD_OFFSET:end]):
        raise ValueError(f"ROM region 0x{ROM_LOAD_ADDR:08X}..0x{0x08000000 + end:08X} is not empty 0xFF")
    out = bytearray(rom_bytes)
    out[ROM_LOAD_OFFSET:end] = payload
    return bytes(out)


def main():
    ap = argparse.ArgumentParser(description="Build Bad Apple!! ROM-tail payload for FRLG")
    ap.add_argument("--video", type=Path, required=True, help="Input Bad Apple MP4/video")
    ap.add_argument("--midi", type=Path, required=True, help="Input Bad Apple MIDI (138 BPM)")
    ap.add_argument("--mode", choices=("compact", "hq"), default="compact",
                    help="compact=28x20 (~48-56 KiB), hq=56x40 (~245 KiB)")
    ap.add_argument("--vblanks-per-frame", type=int, default=None,
                    help="8=7.5fps, 10=6fps (default 8 for compact, 4 for hq)")
    ap.add_argument("--out-payload", type=Path, help="Write standalone payload .bin")
    ap.add_argument("--rom", type=Path, help="Stock FRLG .gba ROM to patch into --out-rom")
    ap.add_argument("--out-rom", type=Path, help="Output patched .gba ROM")
    args = ap.parse_args()

    mode = MODE_COMPACT if args.mode == "compact" else MODE_HQ
    vbf = args.vblanks_per_frame or (8 if mode == MODE_COMPACT else 4)

    code = assemble_player()
    v_chunks, n_frames, chunk_fr = encode_video(args.video, mode, vbf)
    a_chunks = encode_audio_chunks(args.midi)
    payload = pack_payload(code, v_chunks, n_frames, a_chunks,
                           mode=mode, chunk_frames=chunk_fr, vblanks_per_frame=vbf)

    print(f"Payload ({args.mode}, {GBA_FPS/vbf:.2f} fps): {len(payload)} B "
          f"({len(payload)/1024:.1f} KiB, {len(payload)//4096} ROM sectors)")
    print(f"  Code: {len(code)} B | Audio: {sum(len(c) for c in a_chunks)/1024:.1f} KiB ({len(a_chunks)} chunks) "
          f"| Video: {sum(len(c) for c in v_chunks)/1024:.1f} KiB ({n_frames} frames)")

    if args.out_payload:
        args.out_payload.write_bytes(payload)
        print(f"Wrote {args.out_payload}")
    if args.rom and args.out_rom:
        patched = patch_rom(args.rom.read_bytes(), payload)
        args.out_rom.write_bytes(patched)
        print(f"Wrote patched ROM {args.out_rom}")


if __name__ == "__main__":
    main()
