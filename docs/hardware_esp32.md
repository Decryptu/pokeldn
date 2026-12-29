---
title: ESP32 radio
parent: Hardware and setup
nav_order: 1
---

# ESP32 radio

An ESP32 board on USB serial is the radio. It runs `firmware/esp32/` and carries LDN's vendor
action frames and Ethernet frames; advertisement crypto, LDN authentication, IP and Pia stay on the
host, except in the [portable beacon](#portable-beacon). `pokeldn.ldn.esp32_wlan` gives the LDN library a factory backed by the board, so `ldn.scan`,
`ldn.connect` and `ldn.create_network` run unchanged and the host needs no Wi-Fi driver.

## Supported boards

| chip | host connection | merged image |
|---|---|---|
| classic ESP32 (ESP32-D0WD, WROOM-32E) | UART0 through a USB serial bridge | `pokeldn-radio.bin` |
| ESP32-S2 (Flipper Zero Wi-Fi Developer Board) | native USB CDC (TinyUSB) | `pokeldn-radio-s2.bin` |
| ESP32-S3 | native USB Serial/JTAG, or UART0 through a USB serial bridge | `pokeldn-radio-s3.bin` |
| ESP32-C3 | native USB Serial/JTAG, or UART0 through a USB serial bridge | `pokeldn-radio-c3.bin` |
| ESP32-C6 | native USB Serial/JTAG, or UART0 through a USB serial bridge | `pokeldn-radio-c6.bin` |
| classic ESP32, ESP32-C6 | Bluetooth LE (the iOS app), and USB as above | `pokeldn-radio-ble.bin`, `pokeldn-radio-ble-c6.bin` |

All targets use 2.4 GHz; the S2 is [below](#the-esp32-s2-flipper-zero-wi-fi-developer-board). From firmware 1.12.0 an S3, C3 or C6
with separate UART and native USB sockets answers on either: the firmware listens on USB Serial/JTAG
and on UART0 (`U0TXD_GPIO_NUM`/`U0RXD_GPIO_NUM`) and replies on the socket that last carried a valid
frame, so noise from an unpowered bridge chip never moves the replies. An S2 must use its
native socket. When no firmware answers through a USB serial bridge, the desktop app reads the chip
from the ROM bootloader (esptool `detect_chip`) and names an S2 as plugged into the wrong socket. `303a:1001` is shared by several chips; flashing detects the chip with esptool.

| board | antenna | BOOT | user LED | CPU, task core | idle free heap | BENCH over native USB, macOS |
|---|---|---|---|---|---|---|
| XIAO ESP32C3 rev 0.4 | supplied external one, required | GPIO9 | none (charge indicator only) | 160 MHz, core 0 | 152656 | 880.1 KB/s |
| XIAO ESP32C6 rev 0.2 (C6FH4, 4 MB) | ceramic, selected by the firmware | GPIO9 | yellow, GPIO15, lit low | 160 MHz, core 0 | 255196 | 824.6 KB/s |
| XIAO ESP32S3 rev 0.2 (8 MB flash, 8 MB PSRAM) | supplied external one, required | GPIO0 | yellow, GPIO21, lit low | 240 MHz, core 1 | 212416 | 883 KB/s |

BENCH loses nothing; the host baud setting does not change USB speed. Larger S3 boards (N8R2, N16R8)
have an onboard antenna. Board guides: [XIAO ESP32C3](https://wiki.seeedstudio.com/XIAO_ESP32C3_Getting_Started/),
[XIAO ESP32C6](https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/).

The XIAO ESP32C6 powers its RF switch while GPIO3 is low; GPIO14 low selects the ceramic antenna. The
C6 firmware drives both low before Wi-Fi starts; on the ESP32-C6-DevKitC-1 those pins reach only the
headers, so one image serves every C6 board. The C6 station is held to 11b/g/n. Its receive header
has no `sig_mode`, `mcs` or `cwb`: the firmware derives `sig_mode` from `cur_bb_format` and the HT MCS
from `he_siga1`, and its rate byte is the L-SIG rate code for an OFDM frame.

Completed trades per board are in [Trades by board](#trades-by-board).

### The USB link after a reset (C6, S3)

Opening the port resets a C6 or S3. With the ESP-IDF default `CONFIG_ESP_SYSTEM_BBPLL_RECALIB=y`,
startup stops the BBPLL that clocks USB Serial/JTAG (`recalib_bbpll()`,
`esp_system/port/soc/esp32c6/clk.c`), and the link can stay garbled until the board is unplugged
(SOF frame number frozen, `USB_SERIAL_JTAG_INT_RAW` `0000b5b2` against `0000b50a` healthy). The C6 and
S3 builds set it to `n` (allowed with a v5.2+ bootloader; every merged image carries its own). The C3 has no such option and no fault.

The C6 and S3 builds carry a USB watch (`usbwatch.c`): a SOF frame number stalled for 2 s restarts
the chip, and the next HELLO carries the USB and clock registers as LOG lines. It arms on the first
SOF frame or the first host byte read from the cable, and never restarts while a Bluetooth host is
linked: a board on a charger sees no SOF frame, and up to firmware 1.7.0 the Bluetooth host's bytes
armed it, so a C6 on a charger restarted every 2 to 3 s under the iPhone app. Built with `POKELDN_USB_BEACON=1`, either image also broadcasts those registers once a second as a
vendor action frame to `03:55:53:42:57:00` (layout in `usbwatch.c`), which `esp32_sniff.py --mac
03:55:53:42:57:00` keeps while USB is dead.

## Roles

| role | what the board does |
|---|---|
| idle | promiscuous on one channel; every action frame with the Nintendo LDN prefix `7f 00 22 aa` goes to the host |
| station | joins a console's network by BSSID with the host's derived CCMP key |
| access point | a hidden-SSID WPA2 network on the host's BSSID, keyed the same way |

A console's network has no 4-way handshake: both ends derive the CCMP key from the advertisement's
server random. The firmware replaces four entries of ESP-IDF's private `struct wpa_funcs` table
(`esp_wifi_driver.h`). The layout is the v6.1 blob's ABI; the firmware refuses to build against
another release.

| entry | replacement |
|---|---|
| `wpa_sta_connect` | installs the Switch station's RSN element (CCMP, PSK, capabilities `0x000c`) around the stock callback |
| `wpa_sta_rx_eapol` | drops EAPOL; keys go in with `esp_wifi_set_sta_key_internal` once the association response is seen, then `esp_wifi_auth_done_internal` opens the port |
| `wpa_ap_join` | adds the station and sends the association response (`esp_send_assoc_resp`) with no EAPOL-Key message 1 (`AP_START` flag bit 0 keeps the stock join); the main loop installs the pairwise key (`esp_wifi_set_ap_key_internal(CCMP, mac, 0, key)`) and opens the port (`esp_wifi_wpa_ptk_init_done_internal(mac)`), hostapd's `PTKINITDONE` order (`wpa_auth.c:2290-2332`); the group key goes in at `WIFI_EVENT_AP_START` with index 1 |

Trap: never wait for `WIFI_EVENT_AP_STACONNECTED` to install the key. Only
`esp_wifi_wpa_ptk_init_done_internal` posts it, so with no 4-way handshake it never comes and the
console's first encrypted frame is dropped.

## The access point's frames

The softAP's beacon, probe response and association response are built in the closed `libnet80211.a`
(v6.1 `ieee80211_output.o` offsets), compared with what `vendor/LDN`'s access point sends:

| field | Switch form | ESP32 softAP | settable |
|---|---|---|---|
| hidden SSID element | 32 zero bytes | length 0 (`ieee80211_beacon_construct` 0xc4) | no |
| Supported Rates | `82 84 8B 96 0C 12 18 24` | `8B 96 82 84 0C 18 30 60` | no; same twelve rates and basic bits, 9 and 18 in Extended |
| Extended Rates | `30 48 60 6C` | `6C 12 24 48` | no |
| capability, beacon | `0x0511` | `0x0431` (short preamble constant, `ieee80211_getcapinfo` 0x7b) | no |
| HT elements | none | present in 11b/g/n | removed: the firmware sets 11b/g |
| RSN capabilities | `0x000c` | hostapd's own | set: `wpa_ap_get_wpa_ie` returns the Switch's element |
| WMM | none | present in 11g | only 11b-only removes it |

A hidden softAP answers directed probes only. An association request without the configured SSID is
dropped (0x9c6). `esp_wifi_80211_tx` refuses association responses
(`ieee80211_raw_frame_sanity_check` 0xf9), and the blob's own beacons cannot be stopped.

## Serial protocol

The [host codec](https://github.com/Decryptu/pokeldn/blob/main/pokeldn/ldn/esp32.py) and firmware
[framing](https://github.com/Decryptu/pokeldn/blob/main/firmware/esp32/main/wire.c) and [command handler](https://github.com/Decryptu/pokeldn/blob/main/firmware/esp32/main/radio.c)
define the serial interface. CI checks the numeric IDs on both ends.

`rx_state` 98 marks two-stream HT (MCS 8 to 15), which the single-stream ESP32 never decodes; 65 marks
a corrupted frame of any other modulation.

The [link report](#radio-report) interprets the board's counters. Linux can use
`POKELDN_L2=tap` with `CAP_NET_ADMIN`. The built-in userspace stack is the default.

### The host watchdog

When the host was killed during a FireRed trade room, the board watchdog brought the network down.
The console showed 2318-0006, and a later JOIN search listed no host.

### Standby

An idle board can stop its radio after host silence. On a classic ESP32 the first HELLO after
36 s took 8.2 ms against 1.6 ms awake. It then heard 81 to 315 frames per channel in 3 s of census.
Standby current has not been measured.

## Portable beacon

From firmware 1.8.0 the board stores one LDN advertisement cycle in NVS and sends it with no host.
With an image stored and no host command in the 3 s after power-up, it starts the image's access
point, replays up to four screen commands, and sends one advertisement every `interval_ms` (100),
moving to the next fragment every `dwell_ms` (500). HELLO, CHANNEL, SNIFF, STA_JOIN, STOP and
AP_START end it; a host the watchdog judges gone leaves it running. `pokeldn.ldn.portable` builds the image from the
network `ldn.create_network` would create; `bin/swsh_gift_host.py --save-to-board` stores a Sword and
Shield Mystery Gift ([Sword and Shield Mystery Gift](swsh_gift.md)).

The board builds each frame as the host does (`firmware/esp32/main/advert.c`, PSA SHA-256, AES-CTR
and AES-GCM): the stored header, the fragment's payload, and a nonce that starts at a random value
at each start and rises by one per fragment, as `set_application_data` raises it on the host.
`tests/test_esp32_beacon.py` compiles `advert.c` and compares its frames with the LDN library's,
byte for byte, for protocols 1 and 3.

The [image codec](https://github.com/Decryptu/pokeldn/blob/main/pokeldn/ldn/portable.py) and the [firmware reader](https://github.com/Decryptu/pokeldn/blob/main/firmware/esp32/main/advert.c)
define the stored format.

The image contains only the keys derived for its network. A XIAO ESP32S3 on firmware 1.9.1
delivered a Mystery Gift Pokemon to retail Sword after powering up on its own. Firmware 1.9.0
reported “none stored” when queried immediately after opening the port. Version 1.9.1 reads
the stored image before answering. A board plugged into a computer with the app closed
starts the beacon as it does on a charger.

### A host image

From firmware 1.9.0 an image of kind 2 makes the board answer each console's join itself and play
the session `bin/frlg_mg_host.py` plays, so a FireRed or LeafGreen receives a Mystery Gift from the
board alone. `bin/frlg_mg_host.py --save-to-board` (the app's Keep it on the board) stores one;
`pokeldn.frlg.gift.portable` builds it by constructing the host application the launcher would run
and keeping what that host computes before a console joins. A Wonder Card, Wonder News, a Stamp
Rally stamp, a visiting trainer and a Mystery Event script fit in 2 to 4 KB; a buffer script and a
save backup or restore read their answer on the computer and are refused.

Kind 2 has no fragments (byte 124 is 0) and an AES-GCM header only. After the screen commands come
records to the CRC, each u8 tag, u16 length and bytes (`firmware/esp32/main/gift.h`):

| tag | record | written by |
|---|---|---|
| 1 | LDN: the advertisement plaintext up to and with the host's 48-byte station entry, the authentication header's network id (little-endian), the 16-byte key the authentication key is decrypted from, the 32-byte challenge key, u64 challenge, u64 device id, version, platform | `pokeldn.ldn.portable.ldn_record` |
| 2 | Pia: the session key `AES(game key, SSID)`, u32 network id, the host's IPv4 address, player id and name | `portable.pia_record` |
| 16, 17 | the application data before and after the console's LinkPlayer block | `pokeldn.frlg.gift.portable` |
| 18 | the host's 200-byte LinkPlayer block and the RFU parent id | |
| 19 | `MysteryGiftTiming`'s eight fields, flags (1 native nonces, 2 join response first, 4 trust Pia), u32 protocol tick µs | |
| 20 | game family (0 FireRed/LeafGreen, 1 Emerald), the expected console (0 any) | |
| 21 | the server script compiled to bytecode: every `SVR_LOAD_*` becomes a slot | |
| 22 | a payload: u8 ident, u16 size (0 is the 1024-byte buffer), bytes; one per distinct message | |
| 23 | a cartridge served: game code (four zeros serve any), card flag id, icon, stamp fields, a payload per slot | |

The authentication key is `AES-ECB-decrypt(K, SHA-256(client random)[:16])`, where `K` is the third
step of `KeyDerivation._derive_key` for source `f1e7018419a84f711da714c2cf919c9c`, a key derived
for LDN protocol 3. Every screen command but the last plays at start; the last is the delivered
scene, played after a session that delivered, then the start ones again.

The engine is pure C and ports one Python module per layer, line for line:

| file | ports |
|---|---|
| `gift_ldn.c` | `ldn.APNetwork`'s authentication and challenge reply, the advertisement as a station sits down, `userspace_ip`'s ARP and IPv4/UDP, `host_app.py`'s run loop |
| `gift_pia.c` | `crypto.PiaCrypto`, `reliable.parse_messages`, `pia_connect`'s Net, Session and RTT codecs, `host_pia.HostPeerProtocol` |
| `gift_link.c` | `reliable.HostReliableSession`, `ni.py`, `rfu_leader.RFULeader`, `host_session.HostSession` |
| `gift_mg.c` | `host_mystery_gift.HostMysteryGiftEngine`, `block.BlockSender` and `RecvBlock`, `mg_link`, the server script |
| `gift_zstd.c` | zstd 1.6.0's decoder (`vendor/zstd`) |

The beacon task runs it: the driver's frames and associations reach it through a queue, it runs its
timers at the deadline it returns, and it rebuilds the advertisement every `interval_ms` with the
nonce raised once per change. A station's broadcasts (its ARP for the host first) come with no DS
bits under the group key, which the access point drops: the engine takes them whole from the
promiscuous callback and decrypts them itself, AES-CCM with an 8-byte MIC over the LDN library's
nonce and AAD, QoS or not ([A station's broadcasts](ldn.md#a-stations-broadcasts)). A retail
ESP32-S3 hands them on already decrypted under the installed group key, Protected bit, CCMP header
and MIC kept (a FireRed ARP is 76 bytes); a body that starts with the SNAP header after the
CCMP header is taken as plaintext, as the host's `accept_decrypted_ccmp` does. A console whose broadcasts are dropped
leaves with a communication error after authenticating. A console compresses most of its datagrams; the decoder context is 38,464 bytes with a 1 KB literal buffer. Datagrams the
host compresses go out as zstd frames of one raw block. The engine's state is about 41 KB, taken
from the heap with the decoder's at start.

The board seats one console at a time and refuses another's authentication with status 1. A
console whose game code no cartridge record names, or whose game data the script refuses, is
disconnected with nothing sent past the game-data request. A seated console silent for 60 s, or
one still seated 30 s after the RFU close, is disconnected. When the console leaves, after a 2 s
settle once it confirmed the close, the board serves the next one on the same network and keys.

`tests/test_esp32_gift.py` compiles the engine and zstd and runs it on a simulated board against
`bin/frlg_mg_client.py` in the console's place, which resolves the host with an ARP and opens its
Reliable stream at its own Session type 6 as a retail FireRed does; its broadcasts reach the board
encrypted by the LDN library with no DS bits. A Wonder Card, the card already held, a refused replacement, a
stamp and Wonder News each end with the messages `MysteryGiftServer` sends for that console, byte
for byte; a second console is served after the first; a cartridge the image does not serve is
refused. A XIAO ESP32S3 on firmware 1.9.1, powered with no host, delivered a Wonder Card to a retail
French FireRed and served it again to the console that held it.

## The serial ceiling

The classic ESP32 UART at 921600 baud carries 92.16 KB/s board to host; Pia payloads are ciphertext
and do not compress. A hosting board also sends a 48-byte RX_MGMT copy of each station data frame
unless AP flag 4 is set (`POKELDN_ESP32_AP_FLAGS=4`); each nearby LDN network adds about ten
advertisements a second.

The outgoing queue holds 384 messages and refuses one below 64 KB of free heap; under a console at
the line's rate the heap floor refuses RX_ETH before the queue fills.

### Baud rate

`POKELDN_ESP32_BAUD` sets the rate `open_serial` switches to, 921600 by default (0 on a WCH CH340
bridge on macOS, where the macOS driver drops framing after switching to 921600); `0` keeps the rate
the board answers at. The USB bridge sets the limit. On the ELEGOO board's CP2102 on macOS, 1500000
carries 149.1 KB/s with no loss, and 2000000 and 3000000 never answer HELLO.
`tools/ldn/esp32_bench.py --port PORT --bauds LIST` streams BENCH at each rate.

### Host-to-board command loss and CREDIT

Under a console's flood the board can lose host commands before the handler. The firmware's
countermeasures, each measured against its absence:

| cause | the firmware |
|---|---|
| UART interrupt on core 0 with the Wi-Fi task | driver installed from the reader task, core 1 |
| a blocked ETH_TX lets the 16 KB ring and 128-byte FIFO overflow | CREDIT flow control |
| FIFO drained at 120 bytes, 53 µs from full at 1500000 | threshold 32 (`uart_set_rx_full_threshold`), 640 µs |
| `uart_read_bytes` (IDF 6.1 `uart.c:1738`) waits its timeout per ring item | wait for one byte, then take `uart_get_buffered_data_len` |
| `uart_write_bytes` busy-loops on a full TX ring, starving the reader | the writer sleeps until the frame fits (`uart_get_tx_buffer_free_size`) |
| `UART_DATA` events fill the 64-entry queue that carries overflow events | a task above the reader drains it every tick; `uart_events_full` |

Once the board has sent a CREDIT, the host's writer thread keeps under 8 KB written and unreported
(`esp32.FLOW_WINDOW`); a launcher's trio loop only queues, and ETH_TX and RAW_TX past 512 queued
frames are dropped (`Radio.tx_dropped`). A count repeated unchanged for 0.3 s while the window is shut
means bytes were lost, and the host reopens the window (`Radio.flow_resyncs`). Never resync on
silence alone: a busy reader holds up to 0.7 s, and a resync then puts 16 KB in flight against a
16 KB ring. The board credits every 1024 bytes (`wire.c` `CREDIT_STEP`), so the host counts a CREDIT
against bytes written plus the frame on the line. A board without CREDIT is written to unthrottled.
The board logs a command over 50 ms (`slow command`) and a reader turn over 100 ms (`reader held`).

A HELLO restarts both counts, so the host holds it until nothing is in flight and keeps the window
shut until the board's CREDIT 0 (`tests/test_esp32.py::test_a_hello_mid_session_does_not_open_the_window`).
`tools/ldn/esp32_cmd_loss.py TRACE` reconciles a trace: ETH_TX written against `tx_eth +
tx_eth_failed`, bytes written since HELLO against the last CREDIT.

### Transmit timing

ETH_TX spends about 0.1 ms in the driver and waits about 1 ms median for TX-done. Under a flood
TX_DONE reaches the host up to 0.6 s late. Traps: a sniffer board's own line backs up in a burst, so
time delivery by the peer's acknowledgements; an access point flood is broadcast at 1 Mbit/s and
fills the air past about 90 frames a second.

## Holds and receive misses

With the board as access point in a FireRed trade, a frame usually completes in about 1 ms; now and
then one frame the console has not acknowledged holds 100 to 260 ms while the frames behind it
complete in a burst, and the board hears neither the console's data nor its ACKs. The channel decides
the holds: on a channel shared with a busy access point most trades held, on channel 11 none did.
`config/host.local.toml` takes a `[host] channel`; the console joins a host on 1, 6 or 11. The 240 MHz
CPU and a pinned rate (AP flag bits 3..5: 1, 11, 6, 12, 24, 36, 54 Mbit/s for 1 to 7) do not remove
holds. `tools/ldn/esp32_hold.py CAPTURE TRACE` splits each wait into stages,
`tools/ldn/esp32_hold_air.py` lists what a sniffer saw, and `tools/ldn/esp32_rx_copies.py` matches the
console's retries to the board's receive misses.

### Receive misses on two boards

As an access point the board misses 1 to 22% of a station's OFDM first copies; DSSS at 1 Mbit/s is
almost never missed. `tools/ldn/esp32_pair_bench.py AP STA --flood 0 --burst N --send R` counts them.
Misses concentrate on a frame that follows the board's own transmission, such as data 60 µs after its
6 Mbit/s CTS. Lower on a quiet channel (0.8 to 2.3% on 3 to 9), with RTS before every station frame
(STA_JOIN flag 1), and at full station power.

No change from the beacon interval, promiscuous receive, the noise-floor check, receive buffers,
CPU clock, IRAM optimisation, access point power or ESP-IDF v5.5.5 against v6.1. Most misses leave no
trace at the access point, not even an FCS failure.

A station sends every retry behind an RTS (`lmacConfMib` +42, threshold at +22;
`esp_wifi_internal_get_rts`/`_set_rts`). `lmacRetryTxFrame` resends up to `lmacConfMib` limits (short
+21, long +20, 32 by default; `esp_wifi_internal_set_retry_counter`). The ACK and CTS rate table is at `0x3ff73400`..`0x3ff7341c`.

## The userspace stack

`pokeldn.ldn.userspace_ip` carries IPv4, UDP and ARP inside the host process. A stack is registered
under the interface name (`ldnclient` for joiners, `ldn-tap` for an access point);
`userspace_ip.lookup(name)` returns None for a kernel interface, which is how every launcher picks its
path. Addresses and neighbours come from the LDN library's `add_address` and `add_neighbor` and from
received frames; a unicast destination with no neighbour sends an ARP request and drops the datagram;
`.255` goes to broadcast. Datagrams over 1472 bytes are fragmented, fragments reassembled (5 s).
`udp_socket(port)` and `packet_socket()` stand in for a bound UDP socket and an `AF_PACKET` socket,
each backed by a socket pair with one byte per queued datagram, so `select` and
`trio.lowlevel.wait_readable` work on every platform.

Trap: the board's frames reach the stack through trio tasks in the launcher's own trio loop. Never
block in `select` inside that loop; wait with `trio.lowlevel.wait_readable` under
`trio.move_on_after`.

## The board's LED and buttons

The LED is GPIO2 on classic ESP32, GPIO21 inverted on S3, GPIO15 inverted on C6; the S2 and C3 firmware
leave LED pins alone. BOOT is GPIO0 on classic ESP32 and S3, GPIO9 on C3 and C6; each press sends
BUTTON (`0x8E`), flashes the LED and wakes the screen. On the ELEGOO ESP-32 Type-C board (CP2102,
ESP32-D0WD-V3, unbranded PCB-antenna module) the red LED is the power rail and the blue one GPIO2.
GPIO2 and GPIO0 are strapping pins; the firmware drives GPIO2 only after boot.

The LED runs LEDC PWM (13 bits, 5 kHz) every 10 ms with gamma 2.2 and 150 ms crossfades.

| pattern | id | default period | shape |
|---|---|---|---|
| auto | 0 | | the mode's look, below |
| off, on | 1, 2 | | |
| breathe | 3 | 3000 ms | raised cosine |
| blink | 4 | 1000 ms | on for half the period |
| flash3 | 5 | 1000 ms | three flashes in the first 60 % of the period |
| ramp-up, ramp-down, pulse | 6, 7, 8 | 1000, 1000, 1200 ms | once |

The automatic look: one pulse at boot, a dim 4 s breathe idle, a dimmer 8 s breathe in
[standby](#standby), a 250 ms blink while joining, a
brighter 1.5 s breathe hosting with no station, dim on when linked, off while sniffing.

Every frame flickers the LED on top. A failed join, a refused key, a dropped board-to-host message or
a lost host command plays flash3 for 1.5 s. A completed trade or Mystery Gift ramps up to full
(`pokeldn.ldn.show_done`). `tools/ldn/esp32_led.py --port PORT PATTERN` sets a look; `--demo` shows
each.

## The screen

An SSD1306 128x64 OLED on I2C is optional (SSD1315 and SSD1309 modules also work). The firmware
probes 0x3C, then 0x3D, and with a screen draws a frame every 50 ms at 400 kHz.

| target | SDA | SCL | board pins |
|---|---|---|---|
| ESP32 | GPIO21 | GPIO22 | DevKit V1 D21, D22 |
| ESP32-S3 | GPIO8 | GPIO9 | |
| ESP32-C3 | GPIO6 | GPIO7 | XIAO D4, D5 |
| ESP32-C3 | GPIO5 | GPIO6 | the 0.42-inch OLED board's own 72x40 screen, probed second |
| ESP32-C6 | GPIO22 | GPIO23 | XIAO D4, D5 |

The common four-pin module carries its own regulator and pull-ups; its address resistor selects 0x3C
(silkscreen 0x78) or 0x3D (0x7A). The firmware sets segment remap (`A1`), reversed COM scan (`C8`)
and alternative COM pins (`DA 12`). The ESP32-C3 0.42-inch OLED board's 72x40 panel shows columns
30..101 and rows 24..63 of the frame.

Every HELLO resets the scene (`radio.c` `CMD_HELLO`), so the host sends one per board open and reads
the firmware version from that reply (`esp32_wlan.board_info`). A launcher shows its offer before it
opens the board; `esp32_wlan.display` keeps those commands and `use` sends them after the open's
HELLO, since a HELLO would drop them.

Every panel runs the same scenes (`scene.c`), the same timings and the same sound cues; only the
layout numbers differ. One function draws each scene from a `view_t` that holds the panel's size and
where the parts go. The 72x40 view is compact: one 12-character title line and half-size sprites.
Greys are a 4x4 ordered dither (`fb_tone`, 17 levels). A sprite hides what is behind it: SPRITE derives
its body from its lit pixels (every pixel no unlit path reaches from the border, and one more around).
A text too long for its place slides to its end and back. A
colour panel (`panel_spi.c`) draws the 128x64 frame at a whole scale, lit pixels `#47AEFA` on
`#0B0B0D` (`screen.h` `SCREEN_LIT_RGB`, `SCREEN_DARK_RGB`), the same two colours the app's mirror
uses. `tools/ldn/screen_preview.py OUT.gif [--panel 72x40]` renders a scripted session offline;
`tests/test_screen_render.py` holds the app's mirror (`pokeldn.app.screen_render`) frame for frame and
cue for cue to the firmware's code on both views.

A lasting show fades in over 300 ms. A ball rocks three times, left, right, left, in 900 ms, as one being caught: every 3 s while searching,
every 4 s on the idle scene, and once when the received ball lands, before it opens.

Without host commands the screen shows the radio's state: idle, joining or hosting, and linked, with
the frames counted in each direction. It is at full brightness while the radio is active or an
animation plays and for 60 s after the last DISPLAY, HELLO or BOOT press; then it dims to contrast 1
with pre-charge `22` (`81 01 D9 22`), and after 600 s turns off (`AE`). Lower pre-charge flickers.
A colour panel's backlight runs on LEDC PWM at 5 kHz: 95 % on, 12 % dimmed, 0 off.
The idle scene shifts 2 pixels every 60 s against burn-in. `tests/test_esp32_screen.py` holds the
timings.

DISPLAY (`0x0E`) carries one op:

| op | layout |
|---|---|
| `0` SHOW | u8 show, u16 hold s (0: until the next show), title, NUL, line, NUL; each text at most 21 ASCII characters |
| `1` SPRITE | u8 slot (0 ours, 1 theirs, 2 gift), u8 width <= 64, u8 height <= 64, rows of `(width + 7) / 8` bytes, MSB first; width 0 empties the slot |
| `2` LOBBY | u8 stars (0..7, 0: none), u8 joined, u8 seats (1..3, at least joined), title, NUL, name, NUL, Link Code, NUL; starts the lobby show |
| `3` JOINED | u8 joined, at most the lobby's seats; refused without a lobby show |
| `80` to `ff` | a plugin firmware's own ([A board firmware](plugins.md#a-board-firmware-114)); refused by the built-in firmware |

| show | id | drawn |
|---|---|---|
| auto | 0 | the radio's state |
| trade | 1 | slot 0 grows out of a point of light, then "offering" and the line |
| traded | 2 | slot 0 turns to light, goes into its ball and leaves (2.1 s), packets cross on a turning double strand until the hold, a ball drops in and bounces (0.6 s), wobbles (0.4 s) and opens on slot 1's silhouette (0.6 s), then slot 1 "received!" for 10 s |
| gift | 3 | a Wonder Card holding slot 2 |
| gifted | 4 | the card spins into the console (0.9 s), then a gift box opens under "delivered!" |
| arrived | 5 | a traded show still waiting brings its ball in now |
| lobby | LOBBY | slot 0 in a column of light, title, name, stars, a ball per seat taken and a ring per empty one, "joined/seats" and the code |

A show waits for a playing traded or gifted show; shows end when the radio returns to idle.

`pokeldn.app.screen` is the launchers' side: `offer`, `received`, `arrived`, `gift`, `delivered`,
`lobby` and `joined` return at once and run in order on one thread. Hosted raids put up a lobby. Every
launcher calls `received` at the trade's last step with a hold of the time below less 2.5 s, so the
ball opens with the console's:

| title | from | received Pokemon on the console | first message after the animation |
|---|---|---|---|
| FireRed/LeafGreen | START_TRADE | 22.7 s | READY_FINISH_TRADE ([FireRed link](frlg_link.md)) |
| Let's Go | step `0e` | 15.3 s | the type 4 payload ([Let's Go session](lgpe_session.md#the-trade-animation)) |
| Sword/Shield | the last syncCommand 40 | 15.0 s | none ([Sword trade](swsh_trade.md#the-trade-animation)) |
| BD/SP | `tradeState` 5 | 18.6 s | none ([BDSP trade](bdsp_trade.md#the-completed-trade)) |
| Legends Arceus | `01 0e` | 28.5 s | the box message `00 02` ([Legends Arceus](pla.md#the-completed-trade)) |
| Scarlet/Violet | `8001010e` | 19.8 s | none ([Scarlet and Violet](sv.md#the-trade)) |
| Legends Z-A | the fourth step | 26.2 s | the next `01 01` preview ([Legends Z-A](za.md#a-trade-with-a-retail-console)) |

Times were marked by hand (up to 2 s late). The launcher calls `arrived` at the message after the
animation. Sprites are PokeAPI's FireRed/LeafGreen ones up to
species 386 and the default after, cropped, scaled to at most 64 (40 on a card) and thresholded to
one bit with the inner lines kept dark and shaded areas as a checkerboard (under 75 % of the brightest
pixel within 4, unless that is 45 % of the sprite). `tools/ldn/esp32_screen.py --port PORT` plays a trade and a
gift on a board; `tools/ldn/screen_preview.py OUT.gif` renders a scripted session offline.

### Sounds

`scene_sound()` names the cue each frame starts; a board with a speaker plays it, every other board
ignores it. A cue cuts the last one short. `sfx.c` synthesises each one on the board: square waves of
a set duty and noise, original sequences. `tools/ldn/screen_preview.py --sounds DIR` writes each cue
and a whole session as WAV files.

| cue | when, in ms after the show starts | sound |
|---|---|---|
| linked | a console seats (the frame the radio first counts one) | two rising notes |
| recall | traded, 700 | a falling slide |
| send | traded, 1100; gifted, 0 | a rising slide |
| data | traded, every 1000 from 2600 to 300 before theirs comes in | a short blip |
| arrive | theirs comes in | a falling slide |
| wobble | 600 after it comes in | three clicks |
| open | 1000 after it comes in | a click and a rising note |
| received | 1600 after it comes in | a five-note jingle |
| delivered | gifted, 900 | a three-note jingle |

### The E32R40T board

The E32R40T (sold as the 4.0-inch ESP32-32E display) is a classic ESP32 with a 480x320 ST7796S panel
on SPI. Its firmware is a separate build, `POKELDN_DISPLAY=E32R40T` in the environment of `idf.py`;
the release carries it as `pokeldn-radio-e32r40t.bin`.

| signal | GPIO |
|---|---|
| CS, DC, SCK, MOSI | 15, 2, 14, 13 |
| backlight, lit while high | 27 |
| RGB LED, lit while low: red, green, blue | 22, 16, 17 |

The panel shows the 128x64 frame at 3x (384x192) at 40 MHz SPI. GPIO2 is the panel's DC, so the
board's LED is the blue one on GPIO17.

### The ideaspark board

The ideaspark ESP32 board with a 1.9-inch screen (an ESP-WROOM-32 and a 170x320 ST7789 on SPI) is a
classic ESP32. Its firmware is a separate build, `POKELDN_DISPLAY=IDEASPARK19` in the environment of
`idf.py`; the release carries it as `pokeldn-radio-ideaspark19.bin`.

| signal | GPIO |
|---|---|
| CS, DC, SCK, MOSI, RST | 15, 2, 18, 23, 4 |
| backlight, lit while high | 32 |

The panel is turned to landscape (320x170) and shows the 128x64 frame at 2x (256x128) at 40 MHz SPI.
Its 170 rows start 35 rows into the controller's 240, and it stays black unless CS rises after every
command. GPIO2 is the panel's DC, so this build has no LED. The idle scene shows on a retail board.

### The szpi board

The LCKFB szpi ESP32-S3 board (立创·实战派, the xiaozhi `lichuang-dev` board) is an ESP32-S3-WROOM-1
N16R8 with a 2.0-inch 320x240 ST7789 panel, an ES8311 codec driving a speaker, an ES7210 microphone
ADC, a camera and an FT6336 touch controller. Its firmware is `POKELDN_DISPLAY=SZPI` on the esp32s3
target; the release carries it as `pokeldn-radio-szpi.bin`. The microphone, camera and touch are not
used. Pins are from the xiaozhi-esp32 board files.

| part | pins |
|---|---|
| I2C, shared by the expander and the codec | SDA GPIO1, SCL GPIO2 |
| PCA9557 expander at 0x19 | bit 0 LCD CS (low: selected), bit 1 amplifier (high: on), bit 2 camera power-down (high: off) |
| ST7789 on SPI3, mode 2 | MOSI 40, SCLK 41, DC 39; MADCTL `60`, inversion on |
| backlight, lit while low | GPIO42 |
| ES8311 at 0x18, I2S | MCLK 38, BCLK 14, WS 13, DOUT 45 |
| BOOT | GPIO0 |
| WS2812 RGB LED | GPIO48 |

The panel shows the 128x64 frame at 2x (256x128). The board's LED is a WS2812, which the PWM LED
driver cannot run; this build has no LED. The codec runs at 16 kHz, 16 bits, MCLK 256 fs from the
ESP32-S3, as a slave in I2S format at 0 dB; the amplifier is switched on for a cue and off 600 ms
after the last one.

- Never drive the backlight with a constant level: its boost converter needs a switching signal and
  stays dark.
- SPI mode 0 leaves the panel black; it needs mode 2.

### The StickS3

The M5Stack StickS3 is an ESP32-S3-PICO-1 (8 MB flash) with a 1.14-inch 135x240 ST7789P3 panel, an
ES8311 codec driving a speaker and an M5PM1 power chip. Its firmware is `POKELDN_DISPLAY=STICKS3` on the
esp32s3 target; the release carries it as `pokeldn-radio-sticks3.bin`. The host link is the S3's own
USB. Pins are from [M5Stack's page](https://docs.m5stack.com/en/core/StickS3), M5GFX and the
xiaozhi-esp32 board files.

| part | pins |
|---|---|
| ST7789P3 on SPI3, mode 0 | MOSI 39, SCLK 40, DC 45, CS 41, RST 21; MADCTL `60`, inversion on |
| backlight, lit while high | GPIO38, PWM at 256 Hz |
| M5PM1 at 0x6E | SDA 47, SCL 48; its GPIO2 powers the LCD, its GPIO3 the speaker's amplifier |
| ES8311 at 0x18, I2S | MCLK 18, BCLK 17, WS 15, DOUT 14 |
| KEY1, in the BOOT button's role | GPIO11 |
| KEY2, the side button: sounds off or on, kept across restarts | GPIO12 |

The panel is turned to landscape (240x135) and shows the 128x64 frame at 1.875x (240x120): at 2x a
21-character line would lose its ends. It shows nothing, backlight lit, unless CS rises after every
command. GPIO21 is its reset, so this build has no LED. The codec plays the szpi board's cues at -4 dB.
To flash by hand, hold the power button until the green LED blinks, then release. A contributor's
StickS3 shows the scenes, plays the cues and has traded with a Switch.

### The Atom Echo

The M5Stack Atom Echo (ESP32-PICO-D4) has an NS4168 I2S speaker amplifier wired to BCLK GPIO19,
DATA GPIO22 and LRCK GPIO33. Do **not** flash the default `pokeldn-radio.bin` onto it or any classic
ESP32 board with an I2S amplifier on GPIO22: the default OLED build probes I2C on GPIO21/GPIO22 and
drives the speaker. Use `POKELDN_DISPLAY=ATOMECHO` on the `esp32` target (`pokeldn-radio-atomecho.bin`),
which omits the OLED probe, holds GPIO19/22/33 low, reads the front button on GPIO39 and skips the
GPIO2 LED (`POKELDN_DISPLAY=NONE` is also accepted on `esp32` for headless custom boards). Its FT232
USB bridge can be unreliable at 921600 baud; pass `--baud 115200` to `esptool` and set
`POKELDN_ESP32_BAUD=0` (or pick 115200 in Settings) if the baud switch fails.

## Building and flashing

The firmware version (`firmware/esp32/version.txt`, `major.minor.patch`, shared by all targets) is
reported in INFO as `version=...`; an unversioned build shows `version unknown` and works when its
serial protocol matches. The protocol number is separate and changes only with the wire contract.

ESP-IDF v6.1 (tag `v6.1`, commit `fff9895c82d744c7237be8847347bdd1b07c6643`) builds all five targets.
Install its tools with `install.sh esp32,esp32s2,esp32s3,esp32c3,esp32c6`, then activate the IDF environment
(`. scripts/esp_env.sh`).

    cd firmware/esp32
    idf.py set-target esp32   # esp32s2, esp32s3, esp32c3 or esp32c6 for those chips
    idf.py build
    idf.py -p <port> flash

Console output is off; on classic ESP32 the firmware assigns UART0's GPIO1 and GPIO3 itself
(`uart_set_pin`). The desktop app detects the chip with esptool and validates the merged image's
bootloader at the chip's flash offset (ESP32 and S2 `0x1000`, others `0x0`) before writing: esptool 5.4.0's
`write_flash` can skip its chip check when an image starts with padding. Never choose firmware from a
USB bridge ID.
esptool picks its reset from the port's USB ids, which esp-pylib 1.1.5 refuses to look up for a URL
port such as Android's `android://board`; with no ids it gives an ESP32-S3, C3 or C6 the classic
DTR/RTS reset, the chip never enters its ROM loader, and the log reads `Failed to get VID/PID`. The
Android app answers the lookup from the board's own USB ids (`pokeldn/app/android.py`). With the ids
known, a CP210x board on Linux or Android gets the reset that writes DTR and RTS together through
`ioctl` on the port's `fileno()`; the Android port has no file descriptor and sends both lines in one
CDC `SET_CONTROL_LINE_STATE` instead.
[Desktop builds](gui.md) covers packaging the firmware images.

### The ESP32-S2 (Flipper Zero Wi-Fi Developer Board)

The S2 has no USB Serial/JTAG: its firmware runs TinyUSB CDC on the USB OTG peripheral
(`espressif/esp_tinyusb` 2.2.0 and `espressif/tinyusb` 0.21.0~6, pinned in
`firmware/esp32/main/idf_component.yml`). The running firmware enumerates as `303a:4001`, product
`pokeldn ESP32-S2`; Blackmagic, the Developer Board's stock firmware, shares `303a:4001`. The ROM
download mode enumerates as `303a:0002`. The build has no screen (`POKELDN_DISPLAY=NONE`), no
Bluetooth and no LED; BOOT is GPIO0.

| setting | value | reason |
|---|---|---|
| `CONFIG_TINYUSB_MODE_SLAVE` | `y` | Espressif erratum USB-105 on the board's S2 rev 0.0: USB DMA bus arbitration |
| `CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM` | 10 | internal RAM for the USB task and the wire queue |
| `CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ` | 240 | |

With DMA off, three idle-radio USB sweeps lost no frame across 3491 commands and 4287 replies, and
30 s at 10 ms pacing carried 2417 commands and 5000 replies with no drop
(`tools/ldn/esp32_usb_duplex.py`); at 5 ms pacing the host-side queue filled. Retail FireRed trades,
a trade evolution included, completed on macOS.

No firmware-driven reset reaches the ROM loader from `303a:4001`. Enter download mode by hand: unplug
the board from the Flipper, hold BOOT, press and release RESET, release BOOT. The desktop app then
names the `303a:0002` port an ESP32-S2 in download mode and flashes it with `no-reset`. After the
write, press RESET with BOOT released.

Back up the stock 4 MB flash in download mode before the first install; the image holds the board's
settings.

    python -m esptool --chip esp32s2 --port PORT --before no-reset --after no-reset \
        read-flash 0x0 0x400000 flipper-original.bin
    python -m esptool --chip esp32s2 --port PORT --before no-reset --after no-reset \
        write-flash 0x0 flipper-original.bin

The second line restores it. A board with no backup takes Blackmagic back through the
[Flipper firmware update guide](https://developer.flipper.net/flipperzero/doxygen/dev_board_fw_update.html).
`tools/ldn/esp32_first_contact.py --port PORT` checks HELLO on the running firmware.

### A board whose stub flasher never starts

Some classic ESP32 boards answer the ROM loader but never start esptool's stub (`Failed to start stub
flasher`); one such board read eFuse block 0 as zeros (`MAC: 00:00:00:00:00:00`, revision v0.0). Its
ROM also drops the baud change to 460800 and stops some writes partway. On that error `gui.board.flash`
reconnects and writes with `--no-stub --compress` at the connect baud, up to `ROM_ATTEMPTS` (4)
connections, one second apart. A dropped write and a refused port open (Windows: `Access is denied`
right after a drop) both take the next connection. A classic ESP32 (CP210x) wrote the 962,288-byte
Bluetooth image as 615,996 compressed bytes this way; uncompressed, the same board stopped at 33.7%.
Any other failure ends the install.

### Bluetooth

A build with `POKELDN_BLE=1` also carries the host link over Bluetooth LE, for the iOS app, which
cannot open a USB serial device; the board then needs USB only for power.

    POKELDN_BLE=1 idf.py -B BUILD_DIR \
        -D SDKCONFIG=BUILD_DIR/sdkconfig \
        -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.ble" build

The board advertises only its name, `POKELDN-RADIO`; the iOS app scans with no service filter. The
service is `7a1e0101-5d2c-4c3e-9f4b-504f4b454c44`: the host writes the COBS stream to `...0102`
(write without response) and the board notifies on `...0103`. While a central is subscribed to
`...0103` the wire runs there and the cable falls silent. Framing, CRC and CREDIT are unchanged. HELLO
text ends in `link=ble`, which the Board page shows as the Bluetooth wireless firmware.
`POKELDN_RADIO=esp32:ble` (or `esp32:ble:NAME`) opens it from any launcher (`pokeldn/ldn/esp32_ble.py`,
bleak).

The BLE build takes the BLE-only controller, 10 static Wi-Fi RX buffers and a 10 KB receive buffer,
and releases Classic Bluetooth memory: the dual-mode controller leaves free heap under the wire's
64 KB floor. Over BLE the board sends no TX_DONE and gathers queued frames into one notification. It
asks for a 15 ms interval (again once the central subscribes; `ble_itvl_us` in STATUS), the 2M PHY, a
247-byte MTU and data length extension; at 30 ms a FireRed room crawls.

The classic ESP32 (Bluetooth 4.2, no 2M PHY) benches 28.1 KB/s and completes a FireRed host trade
but is too slow for a FireRed joiner (2318-0013). The XIAO ESP32C6 benches 33.6 KB/s and completes a
FireRed joiner trade. Every radio build takes ESP-IDF's single-app-large table (a 1500 KB factory
app at 0x10000; nvs at 0x9000 and phy_init at 0xf000 as before); the C6 BLE image (0xfd000 bytes)
leaves 488 KB of it.

On macOS, bleak aborts (SIGABRT) in a process whose responsible app has no Bluetooth grant; a script
started with `open -n -a Terminal FILE.command` runs under Terminal's.

### The USB host link

The S3, C3 and C6 use the same COBS, CRC and CREDIT protocol over USB Serial/JTAG with 16 KB rings;
the S2 over TinyUSB CDC, writing only what its TX FIFO has room for.
The writer retries a refused `usb_serial_jtag_write_bytes` every 20 ms and counts a dropped message
after 500 ms. The receive interrupt drops a 64-byte packet on a full RX ring and counts nothing
(`usb_serial_jtag.c:144`); CREDIT keeps the ring from filling. UART counters stay zero on this path,
and `POKELDN_ESP32_BAUD` changes only the classic ESP32's rate. On USB targets the reader runs at
priority 21, above the writer (20): below it, the writer starves the reader under a full-rate stream.

The host sets a 1 s write timeout; a failed or short write ends the session as a board loss. After
HELLO, 1 s without a valid frame queues a STATUS probe, and 3 s of silence ends the session with a USB
error asking the user to replug the board.

A two-hour host-to-board soak with no console (one baud value; native USB ignores it):

```sh
./.venv/bin/python tools/ldn/esp32_bench.py --port COM5 --bauds 921600 \
    --soak 7200 --size 1400 --rate 460000
```

It prints frames, bytes, credits and STATUS every 5 s and exits nonzero on a USB failure or a frame
count mismatch. It reproduces neither the console's acknowledgements nor its Wi-Fi load.

## Running

Set `POKELDN_RADIO=esp32:<port>`, or use `esp32:auto` with one USB serial board attached. The
board runs without root and reaches consoles on 2.4 GHz. Use `POKELDN_ESP32_TRACE=FILE` for a
serial trace.

A CP2102 board on macOS resets when its port opens, even with DTR and RTS released. Asserting RTS
alone holds EN low. A board in ROM download mode stays silent, and Windows opens a COM port
exclusively. A CH9102 or CH343 bridge enumerates as CDC ACM (`/dev/ttyACM0`, `/dev/cu.usbmodem*`).

### A board that decodes no OFDM

A console's advertisements are HT MCS 3 ([Discovery](ldn.md#discovery)), so a board that cannot
demodulate OFDM hears no advertisements: `esp32_first_contact.py` counts 0 LDN action frames on every
channel, while association and ping still work at DSSS. `tools/ldn/esp32_census.py` next to a busy
access point tells it apart: a working board lists `OFDM` and `HT` good frames, a deaf one only
`DSSS`, with OFDM frames failing at `rx_state` 65. One generic ESP32-WROOM-32 DevKit (ESP32-D0WD-V3
rev 3.1, CP2102) is deaf; a WROOM-32E board with the same chip works
([issue 1](https://github.com/Decryptu/pokeldn/issues/1)).

## Trades by board

The ELEGOO board (ESP32-D0WD-V3 rev 3.1, CP2102, 921600 baud) trades with retail Switch 2 consoles
in every title, as station and access point, and delivers FireRed and Sword Mystery Gifts. The XIAO
ESP32C3, ESP32C6 (ceramic antenna) and ESP32S3 complete FireRed trades in both roles and Sword host
trades, the C6 also Scarlet host trades; an ESP32-S3 on Windows completes a FireRed joiner trade
([PR 2](https://github.com/Decryptu/pokeldn/pull/2)). The [Android app](https://github.com/Decryptu/pokeldn/blob/main/examples/android/README.md)
hosts FireRed through a XIAO ESP32C6 at 51.1 parent slots a second once its Python threads are pinned
to one performance core.

A FireRed console joining the board's access point accepts its zero-length hidden SSID, rate order,
capability `0x0431` and WMM element, and sends one association request: listen interval 10, the SSID
as 32 hex characters, rates `02 04 0b 16 0c 12 18 24` and `30 48 60 6c`, power capability `00 14`, RSN
capabilities `0x0000`, a WMM information element, vendor element `00 22 aa 10 01 02`. Its first
broadcasts need the firmware's forwarding ([A station's broadcasts](ldn.md#a-stations-broadcasts)).

### Joining

`STA_JOIN` makes one association attempt: a fast scan on the channel and BSSID, then open
authentication and association; `LINK` comes up 0.23 to 0.34 s later. A retail Sword's network can
fail an attempt (`LINK` down, reason `0xc9` or `0x2`) while its advertisements are still heard, and a
new attempt then associates, so the host sends `STA_JOIN` up to three times
(`pokeldn.ldn.esp32_wlan.JOIN_ATTEMPTS`). Why an attempt misses is unknown. After the last refused
attempt the host sends `STOP`: a scan's `CHANNEL` that follows is refused until the board is idle.

### Transmit power

`POKELDN_ESP32_TX_POWER` caps the board's transmit power in dBm (2 to 20); the host sends it in
0.25 dBm units as the power byte of `STA_JOIN` and `AP_START`, and the desktop app's Settings,
Transmit power sets it. From firmware 1.9.3 the station's cap is set before the association; earlier
images set it once `LINK` was up. ESP32-C3 Super Mini boards are reported in hobbyist forums to
associate with access points only at 8.5 dBm, an antenna fault of those boards; on the ESP32-C3
0.42-inch OLED board the effect is unmeasured.

With no power chosen (Settings, Automatic), the host picks it (`pokeldn.ldn.esp32_wlan.board_tx_power`):

| board | power |
|---|---|
| the HELLO reply names `esp32c3` | 8.5 dBm in both roles; a Super Mini and a XIAO ESP32C3 report the same chip and USB ids, so every C3 gets it |
| any other | the driver's maximum; after `JOIN_ATTEMPTS` refused joins, one more `STA_JOIN` at 8.5 dBm, kept for the rest of the run when it associates |

Settings, Full (20 dBm) restores the maximum on a C3.

### Radio report

A launcher closing a board it reached logs one `[esp32] radio report` line from the board's
STATUS counters (`pokeldn.ldn.esp32.link_report`): ETH_TX frames sent and dropped, those that met a
full driver queue, the average and worst send time, and the frames the peer acknowledged over the air
(`tx_acked`, `tx_unacked`). A second line tells the player to move the board when a tenth of the
sends met a full queue, any was dropped, or more than a fifth went unacknowledged. A board whose
every ETH_TX meets a full queue spends 99 ms in each (100 one-tick retries, `radio.c` `CMD_ETH_TX`) and
logs `slow command 0x08: 99 ms`; the console's snapshot then takes tens of seconds and the console
leaves.

### The radio test

The desktop app's Board page, Test the radio (`pokeldn.ldn.esp32_radio_test`), checks a board's two
directions with no console run and no second board:

| phase | what the board does | what the player reads |
|---|---|---|
| hearing, about 20 s | on channels 1, 6 and 11: 3 s idle, where LDN advertisements reach the host as `RX_MGMT`, then 3 s of census (`SNIFF` to `ff:ff:ff:ff:ff:ff`) | each channel's Switch transmitters and Wi-Fi beacons with their best RSSI, frame and damaged counts, the median noise floor |
| being heard, 60 s | a hidden access point (`AP_START`) at the trades' power, and from it an open `POKELDN-TEST` beacon every 100 ms by `RAW_TX` | whether a phone's Wi-Fi list shows `POKELDN-TEST` near the board |

A console waiting in a local play menu that hosts shows up as a Switch on its channel. Wi-Fi heard
with no Switch points at the console; nothing heard at all points at the board's receiver. A phone
that never lists `POKELDN-TEST` beside the board points at its transmitter. A Mac's scan lists the beacon
only with a running timestamp and the TIM element, and misses it in some scans; a beacon of only SSID,
rates and channel was never listed. The results go to the
Board page's log, which Copy board details includes.

## Unresolved

- Whether a XIAO ESP32C3 trades at the automatic 8.5 dBm is unmeasured; it traded at the driver's
  maximum ([Transmit power](#transmit-power)).
- The softAP negotiates WMM, which a Switch host does not; trades complete with and without it
  (`POKELDN_ESP32_AP_FLAGS=2`, `AP_FLAG_NO_QOS`, clears the station's QoS flag).
- What in the access point's receive path misses a station's OFDM first copies is unknown
  ([Receive misses on two boards](#receive-misses-on-two-boards)).
- Whether an ESP32-WROOM-32E module misses fewer frames than the ELEGOO board's unbranded module is
  unmeasured. A user report says the older ESP32-WROOM-32 does not trade reliably; one WROOM-32 DevKit
  decoded no OFDM ([A board that decodes no OFDM](#a-board-that-decodes-no-ofdm)).
- A Scarlet console joined to the board's access point can acknowledge the announcement and send no
  port 2 join ([Scarlet and Violet](sv.md#unresolved)).
- The szpi build is unmeasured on the board: it is built and its scenes and sounds run offline. Whether
  the board's USB-C reaches the ESP32-S3's own USB (the link the S3 build uses) or a bridge chip is
  not stated in its published files.
- The E32R40T build's PWM backlight and its two new colours are unmeasured on that board.
- A trade over the ideaspark board's ESP-WROOM-32 module is unmeasured.
- The StickS3's KEY2 without an on-screen message, and an install from the Board page, are unmeasured on
  that board.
