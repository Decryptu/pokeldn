"""The board's screen: the host's DISPLAY payloads run through the firmware's own scene code
(firmware/esp32/main/scene.c, built for this machine), and the sprite conversion run on PNG bytes."""
import shutil
import struct
import zlib

import pytest

from pokeldn.app import screen
from pokeldn.ldn import esp32

needs_cc = pytest.mark.skipif(shutil.which("cc") is None, reason="no C compiler")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from screen_preview import Scene
    return Scene(str(tmp_path_factory.mktemp("scene"))).lib


@pytest.fixture
def scene(built):
    from screen_preview import Radio, Scene
    s = Scene.__new__(Scene)
    s.lib, s.radio, s.now = built, Radio(), 1000
    built.scene_reset()
    return s


def lit(fb, x, y):
    from screen_preview import pixel
    return pixel(fb, x, y)


@needs_cc
@pytest.mark.parametrize("panel, y_range", [("full", range(56, 63)), ("small", range(54, 61))])
def test_idle_screen_version_moves_with_the_splash(scene, built, panel, y_range):
    if panel == "small":
        built.scene_panel(1)
    first = scene.frame()
    scene.advance(60_000)  # ORBIT moves the splash two pixels horizontally; the version follows it.
    moved = scene.frame()
    x0 = 30 if panel == "small" else 0
    width = 72 if panel == "small" else 128
    assert any(lit(first, x, y) for y in y_range for x in range(x0, x0 + width))
    assert all(lit(moved, x + 2, y) == lit(first, x, y)
               for y in y_range for x in range(x0, x0 + width - 2))
    if panel == "small":
        built.scene_panel(0)


@needs_cc
def test_a_sprite_lands_bit_for_bit_where_the_trade_scene_draws_it(scene):
    # Odd width and a pattern in each row: a wrong bit order, stride or row order moves pixels.
    rows = [[(x * 3 + y * 5) % 7 < 3 for x in range(13)] for y in range(9)]
    assert scene.command(esp32.display_sprite_payload("ours", rows))
    assert scene.command(esp32.display_show_payload("trade", 0, "Sw/Sh", "Pikachu"))
    fb = scene.frame()            # now 1000: the bob is at rest
    x0, y0 = 96 - 13 // 2, 64 - 9
    assert [[lit(fb, x0 + x, y0 + y) for x in range(13)] for y in range(9)] == rows
    assert not any(lit(fb, x, y) for x in range(x0 - 3, x0 + 16) for y in range(y0 - 3, y0))


@pytest.fixture
def small(scene, built):
    built.scene_panel(1)          # PANEL_72X40
    yield scene
    built.scene_panel(0)


@needs_cc
def test_the_72x40_panel_draws_a_sprite_at_half_size_inside_its_window(small):
    # Uniform 2x2 blocks halve exactly; a wrong bit order, block or window offset moves pixels.
    half = [[(x * 3 + y * 5) % 7 < 3 for x in range(7)] for y in range(5)]
    rows = [[half[y // 2][x // 2] for x in range(14)] for y in range(10)]
    assert small.command(esp32.display_sprite_payload("ours", rows))
    assert small.command(esp32.display_show_payload("trade", 0, "Sw/Sh", "Pikachu"))
    fb = small.frame()            # now 1000: the bob is at rest
    x0, y0 = 30 + 36 - 7 // 2, 24 + 40 - 5
    assert [[lit(fb, x0 + x, y0 + y) for x in range(7)] for y in range(5)] == half


@needs_cc
def test_the_72x40_panel_draws_inside_its_window_whenever_the_full_one_draws(small, built):
    from screen_preview import Radio, session
    frames = session(small, 25, 150, 151)
    built.scene_panel(0)
    built.scene_reset()
    small.radio, small.now = Radio(), 1000
    full = session(small, 25, 150, 151)
    inside = {(x, y) for x in range(30, 102) for y in range(24, 64)}
    for fb, whole in zip(frames, full, strict=True):
        assert not any(lit(fb, x, y) for x in range(128) for y in range(64) if (x, y) not in inside)
        assert any(lit(fb, x, y) for x, y in inside) == any(whole)


@needs_cc
def test_malformed_commands_are_refused(scene):
    good = esp32.display_sprite_payload("theirs", [[True] * 8] * 2)
    assert scene.command(good)
    assert not scene.command(good[:-1])                               # rows cut short
    assert not scene.command(bytes([1, 1, 65, 1]) + bytes(9))         # wider than 64
    assert not scene.command(bytes([1, 3, 8, 1, 0]))                  # no such slot
    assert not scene.command(bytes([0, 6, 0, 0]))                     # no such show
    assert not scene.command(bytes([3, 0]))                           # JOINED with no lobby
    assert not scene.command(bytes([2, 8, 0, 3, 0, 0, 0]))            # eight stars
    assert not scene.command(bytes([2, 0, 2, 1, 0, 0, 0]))            # more joined than seats
    assert not scene.command(bytes([2, 0, 0, 4, 0, 0, 0]))            # four seats
    assert not scene.command(bytes([2, 0, 0, 3, 0, 0]))               # a text short
    assert scene.command(esp32.display_lobby_payload("Max Raid", "Snorlax", 0, 2))
    assert not scene.command(esp32.display_joined_payload(3))         # more than its seats
    assert not scene.command(b"")
    with pytest.raises(ValueError):
        esp32.display_sprite_payload("ours", [[True] * 65])


def frame_of(built, show_payloads, now):
    from screen_preview import Radio, Scene
    s = Scene.__new__(Scene)
    s.lib, s.radio, s.now = built, Radio(), now
    built.scene_reset()
    for p in show_payloads:
        s.command(p)
    return s.frame()


@needs_cc
def test_a_next_offer_waits_for_the_received_animation(scene, built):
    traded = esp32.display_show_payload("traded", 10, "Sw/Sh", "Mewtwo")    # reveal at 10 s
    trade = esp32.display_show_payload("trade", 0, "Sw/Sh", "Eevee")
    scene.command(traded)
    scene.advance(2000)
    scene.command(trade)              # the launcher's next queued offer, sent at once
    scene.advance(17000)              # the received Pokemon is on screen
    assert scene.frame() != frame_of(built, [trade], scene.now)
    scene.advance(3000)               # past the reveal, 1.6 s of ball and 10 s of the Pokemon
    assert scene.frame() == frame_of(built, [trade], scene.now)


def played(built, payloads_at, until):
    """The frame at `until` ms of a scene given each payload at its own ms."""
    from screen_preview import Radio, Scene
    s = Scene.__new__(Scene)
    s.lib, s.radio, s.now = built, Radio(), 1000
    built.scene_reset()
    for at, payload in payloads_at:
        s.now = 1000 + at
        s.command(payload)
    s.now = 1000 + until
    return s.frame()


@needs_cc
def test_the_console_finishing_early_brings_the_pokemon_in_at_once(built):
    def traded(wait):
        return esp32.display_show_payload("traded", wait, "BD/SP", "Zubat")
    arrived = esp32.display_show_payload("arrived")
    # A 20 s wait cut at 5 s shows at 7 s what a 5 s wait shows; uncut, it is still trading.
    assert played(built, [(0, traded(20)), (5000, arrived)], 7000) == played(built, [(0, traded(5))], 7000)
    assert played(built, [(0, traded(20))], 7000) != played(built, [(0, traded(5))], 7000)
    # After the reveal it changes nothing.
    assert played(built, [(0, traded(5)), (9000, arrived)], 9500) == played(built, [(0, traded(5))], 9500)


@needs_cc
def test_a_trade_scene_ends_when_the_session_does_and_not_before_it_starts(scene, built):
    trade = esp32.display_show_payload("trade", 0, "Sc/Vi", "Sprigatito")
    scene.command(trade)              # a launcher shows its offer before starting the radio
    assert scene.frame() == frame_of(built, [trade], scene.now)
    scene.radio.mode = 3              # hosting
    scene.advance(1000)
    scene.frame()
    scene.radio.mode = 0              # the launcher stopped the radio
    scene.advance(1000)
    assert scene.frame() == frame_of(built, [], scene.now)


ON, DIM, OFF = 0, 1, 2


def power_after(scene, ms):
    scene.advance(ms)
    scene.frame()
    return scene.power


@needs_cc
def test_an_idle_screen_dims_after_a_minute_and_goes_dark_after_ten(scene):
    assert power_after(scene, 0) == ON
    assert power_after(scene, 59_000) == ON
    assert power_after(scene, 2_000) == DIM
    assert power_after(scene, 538_000) == DIM
    assert power_after(scene, 2_000) == OFF


@needs_cc
def test_a_running_radio_keeps_the_screen_lit_for_a_minute_past_its_session(scene):
    scene.radio.mode = 3              # a host waiting twenty minutes for a console
    for _ in range(20):
        assert power_after(scene, 60_000) == ON
    scene.radio.mode = 0
    assert power_after(scene, 59_000) == ON
    assert power_after(scene, 2_000) == DIM


@pytest.mark.parametrize("wake", ["command", "session", "button", "radio"])
@needs_cc
def test_anything_happening_wakes_a_dark_screen_on_its_next_frame(scene, wake):
    scene.frame()
    assert power_after(scene, 700_000) == OFF
    if wake == "command":
        scene.command(esp32.display_show_payload("trade", 0, "FR/LG", "Pikachu"))
    elif wake == "session":
        scene.lib.scene_reset()       # HELLO
    elif wake == "button":
        scene.radio.presses += 1
    else:
        scene.radio.mode = 1
    assert power_after(scene, 50) == ON
    scene.radio.mode = 0
    assert power_after(scene, 59_000) == ON


@needs_cc
def test_the_idle_scene_moves_two_pixels_a_minute_and_a_trade_does_not(scene, built):
    first = scene.frame()
    scene.advance(60_000)             # the Poke Ball's bob is in the same phase
    moved = scene.frame()
    assert moved != first
    assert all(lit(moved, x + 2, y) == lit(first, x, y) for x in range(126) for y in range(64))
    trade = esp32.display_show_payload("trade", 0, "FR/LG", "Pikachu")
    assert frame_of(built, [trade], 1000) == frame_of(built, [trade], 61_000)


def png(rows, palette):
    """An 8-bit palette PNG with entry 0 clear."""
    raw = b"".join(b"\0" + bytes(r) for r in rows)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 3, 0, 0, 0))
            + chunk(b"PLTE", b"".join(bytes(c) for c in palette)) + chunk(b"tRNS", b"\0")
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def body(width, height, fill, outline=1, line_row=None, line=3, pad=6):
    """A filled box with a one-pixel outline, a dark inner line, on a clear margin."""
    rows = [[0] * (width + 2 * pad) for _ in range(height + 2 * pad)]
    for y in range(height):
        for x in range(width):
            edge = x in (0, width - 1) or y in (0, height - 1)
            rows[pad + y][pad + x] = outline if edge else line if y == line_row else fill
    return rows


@pytest.mark.parametrize("colour", [(250, 210, 60), (60, 60, 80)], ids=["bright", "dark"])
def test_a_sprite_is_lit_inside_its_outline_and_dark_on_its_inner_lines(colour):
    palette = [(0, 0, 0), (16, 16, 16), colour, (24, 20, 20)]
    bits = screen.to_bits(png(body(20, 12, 2, line_row=5), palette))
    assert (len(bits[0]), len(bits)) == (20, 12)                       # cropped to the box
    assert not any(bits[0]) and not any(r[0] for r in bits)            # the outline is dark
    assert all(bits[3][1:-1]) and all(bits[8][1:-1])                   # the body is lit, dark or not
    assert not any(bits[5])                                            # the inner line is dark


def test_a_large_sprite_is_scaled_to_fit_and_keeps_its_outline():
    palette = [(0, 0, 0), (16, 16, 16), (200, 200, 220)]
    bits = screen.to_bits(png(body(90, 70, 2), palette))
    assert len(bits[0]) <= 64 and len(bits) <= 64 and len(bits[0]) >= 60
    assert not any(bits[0]) and all(bits[len(bits) // 2][2:-2])


def test_text_is_reduced_to_the_screens_ascii():
    assert screen.ascii_text("Salamèche") == "Salameche"
    payload = esp32.display_show_payload("trade", 0, "A" * 40, screen.ascii_text("Évoli"))
    assert payload == struct.pack("<BBH", 0, 1, 0) + b"A" * 21 + b"\0Evoli\0"


@needs_cc
def test_an_offer_reaches_the_screen_through_the_launchers_radio(monkeypatch, scene):
    from pokeldn.ldn import esp32_sim, esp32_wlan
    rows = [[x == y for x in range(10)] for y in range(10)]
    monkeypatch.setattr(screen, "sprite_bits", lambda species, size=64, **form: rows if species == 25 else None)
    monkeypatch.setenv("POKELDN_RADIO", "esp32:sim")
    board = esp32_sim.SimulatedBoard(esp32_sim.Air())
    monkeypatch.setattr(esp32_wlan, "_radio", esp32.Radio(board.host_stream()))
    try:
        assert screen.offer("swsh", species=25, name="Pikachû")
        assert screen.drain(5)
        esp32_wlan._radio.drain()
    finally:
        esp32_wlan._radio.close()
    assert board.displays == [esp32.display_sprite_payload("ours", rows),
                              esp32.display_show_payload("trade", 0, "Sw/Sh", "Pikachu")]
    for payload in board.displays:
        assert scene.command(payload)
    fb = scene.frame()
    assert all(lit(fb, 91 + i, 54 + i) for i in range(10)) and not lit(fb, 92, 54)


@needs_cc
@pytest.mark.parametrize("panel", [0, 1], ids=["128x64", "72x40"])
def test_a_hosted_lobby_reaches_the_screen_and_ends_with_the_session(monkeypatch, scene, built, panel):
    """screen.lobby and screen.joined through the launchers' radio into scene.c: the boss where a trade
    draws its Pokemon, the count redrawn only when it changes, the panel's window kept, and the radio
    going idle ending the show."""
    from pokeldn.ldn import esp32_sim, esp32_wlan
    rows = [[x == y for x in range(10)] for y in range(10)]
    asked = []
    monkeypatch.setattr(screen, "sprite_bits", lambda species, size=64, **form: asked.append(form) or rows)
    monkeypatch.setenv("POKELDN_RADIO", "esp32:sim")
    board = esp32_sim.SimulatedBoard(esp32_sim.Air())
    monkeypatch.setattr(esp32_wlan, "_radio", esp32.Radio(board.host_stream()))
    try:
        assert screen.lobby("Max Raid", 849, "Toxtricity", 3, stars=5, code="12345678", form=1,
                            gigantamax=True)
        assert screen.joined(0) is False                 # the lobby opened at 0
        assert screen.joined(2) and screen.joined(2) is False
        assert screen.drain(5)
        esp32_wlan._radio.drain()
    finally:
        esp32_wlan._radio.close()
    assert asked == [{"form": 1, "gigantamax": True}]
    assert board.displays == [esp32.display_sprite_payload("ours", rows),
                              esp32.display_lobby_payload("Max Raid", "Toxtricity", 0, 3, 5, "1234 5678"),
                              esp32.display_joined_payload(2)]
    built.scene_panel(panel)
    try:
        scene.radio.mode = 3                                 # hosting
        assert all(scene.command(p) for p in board.displays[:2])
        before = scene.frame()
        assert scene.command(board.displays[2])
        during = scene.frame()
        x0, y0, w, h = (0, 0, 128, 64) if panel == 0 else (30, 24, 72, 40)
        assert any(lit(during, x, y) != lit(before, x, y) for x in range(128) for y in range(64))
        assert not any(lit(during, x, y) for x in range(128) for y in range(64)
                       if not (x0 <= x < x0 + w and y0 <= y < y0 + h))
        if panel == 0:
            assert all(lit(during, 91 + i, 54 + i) for i in range(10)) and not lit(during, 92, 54)
        scene.radio.mode = 0                                 # the launcher stopped the radio
        scene.advance(1000)
        assert scene.frame() == frame_of(built, [], scene.now)
    finally:
        built.scene_panel(0)


@needs_cc
def test_an_offer_shown_before_the_board_opens_reaches_it_once_it_does(monkeypatch, scene):
    """Issue #87: a launcher shows its offer, then opens the board when it creates the network. A
    warm restart drew the offer before the open and the board showed only its hosting screen."""
    from ldn import wlan
    from pokeldn.ldn import esp32_sim, esp32_wlan
    monkeypatch.setattr(screen, "sprite_bits", lambda species, size=64, **form: None)
    monkeypatch.setenv("POKELDN_RADIO", "esp32:sim")
    monkeypatch.setattr(esp32_wlan, "_radio", None)
    monkeypatch.setattr(esp32_wlan, "_pending_display", [])
    assert screen.offer("lgpe", species=25, name="Pikachu")
    assert screen.drain(5)
    board = esp32_sim.SimulatedBoard(esp32_sim.Air())
    radio = esp32.Radio(board.host_stream())
    try:
        esp32_wlan.use(radio=radio)
        radio.drain()
        assert esp32_wlan._pending_display == []
    finally:
        esp32_wlan.forget()
        radio.close()
        wlan.set_factory(None)
    assert board.displays == [esp32.display_sprite_payload("ours", []),
                              esp32.display_show_payload("trade", 0, "Let's Go", "Pikachu")]


def test_forgetting_the_board_drops_the_screen_commands_still_waiting(monkeypatch):
    from pokeldn.ldn import esp32_wlan
    monkeypatch.setattr(esp32_wlan, "_radio", None)
    monkeypatch.setattr(esp32_wlan, "_pending_display", [])
    assert not esp32_wlan.display(esp32.display_show_payload("arrived"))
    assert esp32_wlan.forget() is None and esp32_wlan._pending_display == []


def test_the_board_info_is_the_opens_hello_and_sends_no_other(monkeypatch):
    """A HELLO resets the board's screen (radio.c CMD_HELLO): asking the firmware version again wiped it."""
    from pokeldn.ldn import esp32_wlan

    class Opened:
        info = object()

        def hello(self):
            raise AssertionError("a second HELLO")
    assert esp32_wlan.board_info(Opened()) is Opened.info


@needs_cc
def test_a_notice_is_boxed_over_the_scene_and_then_goes(tmp_path):
    import ctypes

    from screen_preview import Scene
    s = Scene(str(tmp_path))
    s.lib.scene_notice.argtypes = [ctypes.c_char_p, ctypes.c_uint32]
    plain = s.frame()
    text = ctypes.c_char_p(b"Sound off")            # the scene keeps the pointer
    s.lib.scene_notice(text, s.now)
    assert s.frame() != plain
    s.lib.scene_notice(text, s.now - 1500)          # one that has had its time
    assert s.frame() == plain


def hd_picture(scene):
    """The full-colour build's 240x135 picture, band by band as panel_spi.c takes it."""
    import ctypes

    scene.frame()
    out = []
    for y in range(0, 135, 27):
        band = (ctypes.c_uint16 * (240 * 27))()
        scene.lib.scene_hd_band(band, y, 27)
        out += list(band)
    return out


@needs_cc
def test_the_full_colour_build_draws_the_sprite_at_twice_its_size_in_its_colours(tmp_path):
    from screen_preview import Scene
    s = Scene(str(tmp_path), flags=["-DPOKELDN_HD=1", "-lm"])
    rows = [[1 + (x + y) % 2 for x in range(13)] for y in range(40)]
    assert s.command(esp32.display_sprite_payload("ours", [[True] * 13] * 40))
    payloads = esp32.display_colour_payloads("ours", [0xF800, 0x07E0], rows)
    assert len(payloads) == 2 and all(len(p) <= 1024 for p in payloads)
    assert not s.command(payloads[1])                 # rows out of order
    assert all(s.command(p) for p in payloads)
    assert s.command(esp32.display_show_payload("trade", 0, "Sw/Sh", "Pikachu"))
    picture = hd_picture(s)
    x0, y0 = 174 - 13, 126 - 80
    assert [[picture[x0 + x + 240 * (y0 + y)] for x in range(26)] for y in range(80)] == \
        [[(0xF800, 0x07E0)[(x // 2 + y // 2) % 2] for x in range(26)] for y in range(80)]


def test_only_a_colour_board_is_sent_colour_sprites():
    from types import SimpleNamespace

    from pokeldn.ldn import esp32_wlan
    sent = []
    colour = esp32.display_colour_payloads("ours", [0xFFFF], [[1]])[0]
    for text, expected in (("pokeldn-radio esp32s3", 0), ("pokeldn-radio esp32s3 display=sticks3", 1)):
        sent.clear()
        board = SimpleNamespace(info=SimpleNamespace(text=text), send=lambda kind, data: sent.append(data))
        esp32_wlan._send_display(board, colour)
        assert len(sent) == expected


def test_colour_numbers_match_the_one_bit_sprites_size_and_keep_its_colours(monkeypatch):
    image = [[(255, 0, 0, 255) if x < 50 else (0, 0, 255, 255) for x in range(100)] for _ in range(80)]
    monkeypatch.setattr(screen, "pixels", lambda data: (100, 80, image))
    palette, rows = screen.to_colours(b"")
    bits = screen.to_bits(b"")
    assert (len(rows[0]), len(rows)) == (len(bits[0]), len(bits))
    assert sorted(palette) == [0x001F, 0xF800] and palette[rows[0][0] - 1] == 0xF800


@needs_cc
def test_the_full_colour_build_boxes_a_notice_too(tmp_path):
    import ctypes

    from screen_preview import Scene
    s = Scene(str(tmp_path), flags=["-DPOKELDN_HD=1", "-lm"])
    s.lib.scene_notice.argtypes = [ctypes.c_char_p, ctypes.c_uint32]
    plain = hd_picture(s)
    text = ctypes.c_char_p(b"Sound off")            # the scene keeps the pointer
    s.lib.scene_notice(text, s.now)
    assert hd_picture(s) != plain


@needs_cc
def test_the_full_colour_builds_cues_sound_end_and_never_clip(tmp_path):
    from screen_preview import SOUNDS, Scene
    s = Scene(str(tmp_path), flags=["-DPOKELDN_HD=1", "-lm"])
    for cue, name in enumerate(SOUNDS, 1):
        samples = s.sound(cue)
        assert len(samples) == s.lib.sfx_length(cue) > 0, name
        assert 0 < max(map(abs, samples)) < 32767, name
