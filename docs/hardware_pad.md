---
title: Controller board
parent: Hardware and setup
nav_order: 5
---

# Controller board

The controller board is an ESP32-S3 that a Switch takes as a wired controller on its USB-C port,
or a classic ESP32 that pairs with it as a Pro Controller over Bluetooth Classic. The host presses
the console's buttons and loads macros the board plays on its own clock. Firmware `firmware/pad`, host side `pokeldn.pad`, app page [The controller](gui.md#the-controller),
command line `tools/switch/pad.py`.

## Which boards

| chip | controller | why |
|---|---|---|
| ESP32-S3 | wired, over USB | its USB-OTG block can be any USB device |
| classic ESP32 | wireless Pro Controller, Bluetooth Classic; the host on its USB-to-serial port | no USB device of its own; it has Bluetooth Classic, the Pro Controller's transport |
| ESP32-C3, ESP32-C6 | none | USB Serial/JTAG is fixed-function, and their Bluetooth is LE only |

## The USB side

The board enumerates as a HORI Pokken controller, `0f0d:0092`, one HID interface with an
interrupt IN and an interrupt OUT endpoint. A Switch accepts this ID as a plain HID gamepad with
no Pro Controller handshake; a retail Switch Lite on firmware 23.0.1 takes it from the HOME menu with
no setting changed.

## Cabling

A USB-C to USB-C cable from the board to the console. The console is the power source and the USB
host; the board draws its power from it. The XIAO ESP32S3's LED (GPIO21) lights while the host has
configured the device.

A Switch Lite on a Mac's USB-A port, with "Copy to a Computer via USB Connection" open, enumerates as
`057e:201d`: one MTP interface, a read-only "Album" storage, ten read-only operations
(`0x1001`-`0x100a`).

## The Bluetooth side

The [BLE transport](https://github.com/Decryptu/pokeldn/blob/main/pokeldn/pad/link.py)
defines the host messages.

Trap: through bleak on macOS a write without response is lost when CoreBluetooth's queue is full, and
bleak never reads `canSendWriteWithoutResponse` (67 of 300 back-to-back reports arrive).
`pokeldn.pad.link` waits for that flag before each report write (2.4 ms a report, none lost) and
writes with a response, 60 ms each, where the flag does not exist or stays false for a second.

A disconnect returns the report to neutral, so a host that vanishes leaves no button held; a playing
macro keeps going.

## The serial side

The classic ESP32 stays on the computer's USB: UART0 at 921600 baud carries frames both ways
(`firmware/pad/main/uart_link.c`, `pokeldn/pad/serial_link.py`), and console output is off. With the
console off nothing routes UART0 to GPIO1 and GPIO3, so the firmware sets the pins itself; without it
the board answers nothing.

The host opens the port with DTR and RTS low. A DevKit's CP2102 still restarts the board when the
port opens on macOS, and a request sent during the boot is lost; the host repeats the status request
for up to 3 s. The service tries each USB serial port that is not an S3's native USB before it scans
for Bluetooth LE. Hold the port with one process: every new open restarts the board and drops its
Bluetooth link.

## The Bluetooth Classic side

`firmware/pad/main/bt_esp32.c` registers a Bluedroid HID device: the 170-byte Pro Controller report
descriptor, service "Wireless Gamepad", provider "Nintendo", subclass 0x08, class of device
0x002508, name "Pro Controller", SSP with no input and no output, modem sleep off. It answers the
0x01 subcommands by ID: 0x02 device info (firmware 4.00, type 0x03, its Bluetooth address), 0x10 SPI
reads, 0x03 report mode, 0x04 trigger times, 0x21 MCU configuration, a plain ACK for the rest; 0x30
(player lights) marks the controller as taken. A reply goes out ahead of any 0x30.

The 0x30 report goes out at once when the buttons or sticks change and otherwise every 100 ms, from
the moment the link opens; the Switch starts no handshake while the board sends none. The board waits
1 s after the link opens, 250 ms after a change to sniff mode and 45 ms after a send refused as
congested (reason 8): friendmaker's Switch Lite values (`classic_bt_controller_transport.cpp`,
`SWITCH_LITE`). Trap: a 0x30 every 15 ms congests the link and the Switch disconnects (HCI 0x13)
within 20 s of the player lights.

The Switch's handshake, in order: 0x02, 0x08, 0x10 at 0x6000 and 0x6050, 0x03 (0x30), 0x04, 0x10 at
0x6080, 0x6098, 0x8010, 0x603D, 0x6020, 0x40, 0x30 (0), 0x48, 0x21, 0x30 (player 1).

A bonded board reconnects to its Switch at boot. Flashing the merged image overwrites the NVS
partition and with it the bond: pair again from Change Grip/Order.

`pro_report.c` maps the shared report onto the Pro Controller's bytes (dekuNukem
`bluetooth_hid_notes.md`): sticks 0x800 at rest, 0x700 either way, matching the factory calibration
it returns at 0x603D; blank flash (0xFF) for the serial number and user calibration.

## Macros

A macro is a JSON file with the extension `.pokemacro` (`pokeldn.pad.macro`):

```json
{
  "format": "pokeldn-macro", "version": 1,
  "name": "Soft reset", "description": "", "author": "", "game": "",
  "press_ms": 100, "gap_ms": 150,
  "setup": [{"press": "HOME"}, {"wait": 1000}],
  "loop": [
    {"press": ["A", "B"], "ms": 500, "after": 2000, "note": "skip the intro"},
    {"repeat": 3, "steps": [{"press": "A"}]},
    {"press": [], "left": [0, 1], "ms": 300},
    {"wait": 5000}
  ],
  "loops": 0
}
```

| field | meaning |
|---|---|
| `press_ms`, `gap_ms` | how long a step holds its input, and the pause after it, when the step does not say |
| `setup` | steps run once |
| `loop` | steps repeated `loops` times; 0 repeats until stopped |
| a press step | `press`: a button name or a list held together (`A B X Y L R ZL ZR PLUS MINUS LSTICK RSTICK HOME CAPTURE UP DOWN LEFT RIGHT UPLEFT UPRIGHT DOWNLEFT DOWNRIGHT`); `left` and `right`: stick `[x, y]` from -1 to 1, up positive; `ms` hold; `after` pause; `note` |
| a wait step | `wait`: ms with every button released |
| a repeat step | `repeat`: 1 to 10000 times over `steps`, nested up to 8 deep |

The compiler expands repeats, joins neighbouring entries that hold the same report and splits holds
over 65535 ms. A macro that expands past 8192 entries is refused. `after: 0` between two equal presses
holds them as one. A file whose `version` is newer than the reader's is refused.

## Pokemon Automation

[Pokémon Automation](https://github.com/PokemonAutomation)'s Computer Control watches a capture card and
presses buttons. The controller board serves it in two ways.

**Its programs on the board.** `pokeldn.pad.sysbot` answers as a sys-botbase 3 controller on
`127.0.0.1:6000`. The Control page's "Let Pokémon Automation use the board" or `pad.py --automation` starts
it; in Computer Control, choose the controller `TCP: sys-botbase` and enter that address. It listens on
this computer only and takes one connection at a time.

| line, ended by CR LF | what the board does |
|---|---|
| `getVersion` | answers a version starting `3.`, which Computer Control requires |
| `ping N` | answers `ping N` |
| `cqControllerState HEX` | queues a state: sequence number, milliseconds and libnx button bits (u64 each), then left x, y, right x, y (s16, up positive), little-endian |
| `cqCancel`, `detachController` | empties the queue and releases every button |
| `cqReplaceOnNext` | the next state replaces the queue with no release in between |
| any other | ignored; no console memory is read, so a program that needs it does not work |

A state is held for its time and answered with `cqCommandFinished N` once the next one is sent. The host
keeps the schedule, not the board: a press starts when its report arrives, up to one Bluetooth interval
(15 to 30 ms) off. Computer Control assumes 0 ms for this controller; its "Wired Controller Timing
Variation" setting widens the presses. The first command stops a macro the board plays, and a macro is
refused while commands are queued. When the board is lost the connection closes, so the program stops.

**Its files as macros.** `pokeldn.pad.computer_control` imports a recording ("Record Keyboard
Controller"), a saved controller table and a saved turbo macro table, all `.json`, for the controller
`NS1: Pro Controller`. Neighbouring rows stay joined, so the timing is the file's. Joy-Con files, and the
buttons `GL`, `GR`, `C`, `SL` and `SR`, are refused.

## The host side

On macOS, when the board loses power with a link open (unplugged from the Switch), CoreBluetooth
can leave a read or a write pending with no error. The service answers every request within a limit
(`status` 5 s, `play` 120 s, `scan` 20 s, the rest 40 s, a connect included). Past it, the service
closes the link so the board advertises again, and replies with an error. The app's client stops
waiting after 150 s.

    ./.venv/bin/python tools/switch/pad.py A
    ./.venv/bin/python tools/switch/pad.py HOME wait:1 'RIGHT*3' A
    ./.venv/bin/python tools/switch/pad.py hold:B:2 stick:L:-1:0:0.5
    ./.venv/bin/python tools/switch/pad.py --play soft_reset.pokemacro
    ./.venv/bin/python tools/switch/pad.py --automation
    ./.venv/bin/python tools/switch/pad.py --stop --status

macOS aborts a process that opens Bluetooth when its responsible app declares no
`NSBluetoothAlwaysUsageDescription`, which happens under a terminal embedded in another app.
`pad.py --make-app PATH` writes a small app that runs the service; `open` it once and allow
Bluetooth, and later `pad.py` calls and a source checkout's app use it.

## Flashing again

The pad owns the USB port, so esptool cannot reset it into the loader. The download command, the
Board page's installs and `pad.py --download` do it over Bluetooth; holding BOOT while
plugging the board in does it without firmware.

| trap | the firmware or host |
|---|---|
| `RTC_CNTL_USB_CONF` survives a reset; left on USB-OTG the loader is `303a:0009`, which esptool reaches half the time | stops NimBLE and TinyUSB, gives the PHY back to USB Serial/JTAG and sets `RTC_CNTL_FORCE_DOWNLOAD_BOOT`; the loader is then `303a:1001` |
| `esp_restart()` with Bluetooth and USB up can hang | not called that way |
| on macOS the first open of a fresh loader port reads nothing, and esptool keeps the port locked | `gui/board.py` waits 8 s, then connects without a reset |
| after a flash from a forced loader, a USB reset stays in the loader | `--after watchdog-reset` |

`python -m gui.board --kind pad|radio` flashes either firmware over the other; `--from-loader` flashes
a board the download command already put in the loader.

Trap: the USB loop's delay is zero ticks at FreeRTOS's default 100 Hz and starves NimBLE; the
firmware builds at 1000 Hz.

## Build

    . scripts/esp_env.sh
    cd firmware/pad && idf.py -B BUILD_DIR -D SDKCONFIG=SDKCONFIG_PATH build

TinyUSB comes from the component manager (`espressif/esp_tinyusb` 2.4.0). The release builds
`pokeldn-pad-s3.bin` beside the radio images.

## Unresolved

- Whether a Switch 2 pairs with the classic ESP32 firmware or takes the HORI ID is unmeasured; only a
  Switch Lite was measured.
