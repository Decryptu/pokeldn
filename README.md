<p align="center">
  <img src=".github/assets/banner.png" alt="pokeldn: ESP32-powered local wireless toolkit for Pokémon on Nintendo Switch" width="100%">
</p>

<p align="center">
  <a href="https://pokeldn.app"><img alt="Website" src="https://img.shields.io/badge/website-pokeldn.app-fd474d?style=flat-square"></a>
  <a href="https://decryptu.github.io/pokeldn/"><img alt="Documentation" src="https://img.shields.io/badge/docs-decryptu.github.io%2Fpokeldn-3fa9f5?style=flat-square&logo=readthedocs&logoColor=white"></a>
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-3fa9f5?style=flat-square&logo=python&logoColor=white">
</p>

# pokeldn

pokeldn trades with retail Pokémon games on Switch and Switch 2 through an ESP32 board connected to a
computer by USB. Nothing is installed on the console.

The desktop app runs on macOS (Apple silicon and Intel), Windows and Linux. The same app runs on Android, with
the board on the phone's USB port, and on iPhone and iPad, with the board reached over Bluetooth.
Command-line tools run from source, and the docs describe the games' local wireless protocols. AI tools helped reverse engineer
those protocols and write parts of the code.

## Supported games

| | [FRLG](docs/frlg.md) | [LGPE](docs/lgpe.md) | [SwSh](docs/swsh.md) | [BDSP](docs/bdsp.md) | [PLA](docs/pla.md) | [SV](docs/sv.md) | [PLZA](docs/za.md) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| Trade | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Online trade | ✓ | ○ | ○ | ○ | ○ | ✓ | ○ |
| Mystery Gift | ✓ | ∅ | ✓ | ∅ | ∅ | ∅ | ∅ |
| Event Pokemon | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Link battle | ✓ | ✗ | ✗ | ✗ | ∅ | ✗ | ✗ |
| Console code and save read/write | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |

✓ verified on retail hardware · ○ tested offline only · ✗ not implemented · ∅ unavailable over local wireless

FRLG: FireRed/LeafGreen · LGPE: Let's Go Pikachu/Eevee · SwSh: Sword/Shield ·
BDSP: Brilliant Diamond/Shining Pearl · PLA: Legends Arceus · SV: Scarlet/Violet · PLZA: Legends Z-A

Scarlet/Violet also supports [local Tera Raids](docs/sv_raid.md) and the
[Union Circle](docs/sv_union_circle.md) as a guest, and Sword/Shield
[Max Raid Battles and Dynamax Adventures](docs/swsh_raid.md), hosted with a chosen boss or legendary
or joined as the console's partner. Sword/Shield also trades, raids and runs Dynamax Adventures in
its hidden LAN mode over the computer's own network, joining or hosting, with no board
([LAN mode](docs/swsh_session.md#lan-mode)). Event Pokemon arrive through Mystery
Gift on FRLG and SwSh, and elsewhere as an official gift traded by the host
([Simulated Mystery Gifts](docs/gift_simulated.md)).

## Get started

<img src=".github/assets/desktop-app.webp" alt="The pokeldn desktop app offering a shiny Metagross for a Scarlet and Violet trade" width="100%">

You need a [supported ESP32 board](docs/hardware_esp32.md#supported-boards), a USB data cable,
Switch `prod.keys`, and a Switch or Switch 2 with a supported game.

1. Download the app from [Releases](https://github.com/Decryptu/pokeldn/releases) or [pokeldn.app](https://pokeldn.app).
2. Choose `prod.keys` in Settings.
3. Connect the board and install the Wireless firmware from the Board page.
4. Choose a game and tool, then follow the console instructions in the app.

On a phone:

- **Android**: install `pokeldn-android-arm64.apk` from Releases and plug an ESP32-S3, C3 or C6, or a
  classic ESP32 with a CP210x USB chip, into the phone with a USB data cable
  ([Android setup](docs/gui.md#android-setup-requirements)).
- **iPhone and iPad**: install `pokeldn-ios.ipa` with AltStore or SideStore (the app's
  [AltStore source](https://raw.githubusercontent.com/Decryptu/pokeldn/main/.github/altstore/source.json)).
  Flash the board once with the **Bluetooth wireless** firmware from the desktop app's Board page; it
  then needs USB only for power ([iOS setup](docs/gui.md#ios-setup)).

Platform notes: [first launch](docs/gui.md#first-launch), [Windows USB drivers](docs/gui.md#windows-usb-drivers),
[Linux serial ports](docs/gui.md#linux-serial-ports).

## Documentation

| Topic | Guide |
|---|---|
| Command-line setup and game commands | [Usage](docs/usage.md) |
| Bank, Pokémon imports and conversion | [Bank](docs/gui.md#the-bank) |
| Online trades and GTS | [Online trade](docs/online.md), [GTS](docs/online.md#the-gts) |
| Building and sharing Mystery Gifts | [Gift files](docs/gifts.md) |
| FireRed/LeafGreen mods: using and making them | [Mods](docs/frlg_mods.md) |
| FireRed/LeafGreen save backups and restores | [Save backup and restore](docs/frlg_gift.md#save-backup-and-restore) |
| Controller and macros | [Controller](docs/gui.md#the-controller) |
| Installing or writing plugins | [Plugins](docs/plugins.md) |
| Windows USB Wi-Fi adapters | [ldnd setup](docs/hardware_adapters.md#windows-usb-wi-fi-through-ldnd) |
| Boards, firmware and optional screens | [ESP32 radio](docs/hardware_esp32.md) |
| Running and building the desktop app from source | [Desktop builds](docs/gui.md#run-from-source) |
| Building the Android app | [Android app](examples/android/README.md) |
| Building the iOS app (Bluetooth radio, AltStore) | [iOS app](examples/ios/README.md) |
| Code layout, trade behavior and tests | [Code organization](docs/architecture.md) |
| Wireless protocols and reverse engineering | [Documentation index](docs/index.md) |

The docs are also published at [decryptu.github.io/pokeldn](https://decryptu.github.io/pokeldn/).

## Credits

pokeldn is a fork of [MercuryEnigma/frlg-ldn-trade](https://github.com/MercuryEnigma/frlg-ldn-trade)
by [MercuryEnigma](https://github.com/MercuryEnigma), itself a fork of
[tornadus/frlg-ldn-trade](https://github.com/tornadus/frlg-ldn-trade) by
[tornadus](https://github.com/tornadus), with contributions from
[trowgundam](https://github.com/trowgundam).

Contributors to this repository (GitHub does not list contributors on a fork):

- [Gr3nSkyDragon](https://github.com/Gr3nSkyDragon): ESP32-S3 firmware, the Windows executable, app updates, USB Wi-Fi adapter (ldnd)
- [ismailhasannnnnn](https://github.com/ismailhasannnnnn): Scarlet/Violet Tera Raid hosting and joining, RaidPoint
- [easyworld](https://github.com/easyworld): language packs, ESP32 serial reconnects
- [capito27](https://github.com/capito27): Scarlet/Violet event raids, raid finder, Union Circle, Simulated Mystery Gifts, USB speed
- [DedHapp3n](https://github.com/DedHapp3n): CP210x boards in the Android app
- [elsardine6k7](https://github.com/elsardine6k7): Pokemon builder friendship, Showdown sets, gift queue
- [junkmailkeep](https://github.com/junkmailkeep): sprites and form previews in the editors
- [MarcJa420](https://github.com/MarcJa420): the E32R40T screen build and raid lobbies on the board's screen
- [axechaso](https://github.com/axechaso): the FireRed/LeafGreen Shiny Mewtwo boost and RNG plugin API
- [FrozenGEE](https://github.com/FrozenGEE): the szpi board build, board sounds, backup and restore, phone layout
- [cerealcommas](https://github.com/cerealcommas): the ESP32-S2 radio, the FireRed/LeafGreen joiner's trade evolution, card and trainer ID search in Simulated Mystery Gifts
- [Matcore962](https://github.com/Matcore962): Bank imports
- [gfaraujosousa](https://github.com/gfaraujosousa): ROM-loader flashing, receiver-owned trades, GameCube and Box event gifts
- [SJ1133](https://github.com/SJ1133): the ideaspark 1.9-inch screen build
- [beloso](https://github.com/beloso): the M5Stack StickS3 screen and speaker build
- [A-nony-mous](https://github.com/A-nony-mous): the Windows USB Wi-Fi adapter picker fix

Built on:

- [ldnd](https://gist.github.com/unlimitedcoder2/af2f09694563c6a6cd3d3e9ec45750bd) by unlimitedcoder2: the Windows USB Wi-Fi backend
- [kinnay](https://github.com/kinnay): the [LDN library](https://github.com/kinnay/LDN) and the [NintendoClients wiki](https://github.com/kinnay/NintendoClients/wiki)
- [pokefirered](https://github.com/pret/pokefirered): the FireRed/LeafGreen decompilation
- [GB-Link Team](https://github.com/GB-Link/GB-Link-Switch-LDN): the custom Wonder Cards in `vendor/gblink-cards/` (GPL-3.0)
- [xCyrusBR](https://github.com/xCyrusBR): [TeraLoop-Bridge](https://github.com/xCyrusBR/TeraLoop-Bridge), [SV-Past-Tera-Raid](https://github.com/xCyrusBR/SV-Past-Tera-Raid), [pokeldn-TeraLoop-](https://github.com/xCyrusBR/pokeldn-TeraLoop-)
- [Project Pokemon](https://github.com/projectpokemon): the [EventsGallery](https://github.com/projectpokemon/EventsGallery) raid deliveries

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).
What is signed, the team roles and the privacy policy are on the
[Code signing policy](https://decryptu.github.io/pokeldn/code_signing.html) page.

## License

The code is licensed under AGPLv3. The license covers this repository's code and nothing else.

pokeldn is an unofficial fan project. It is not affiliated with, endorsed by or sponsored by
Nintendo, The Pokemon Company, Game Freak or Creatures. Pokemon, Nintendo Switch and the related
names and characters are trademarks of their owners. Under section 7(e) of the AGPL, no right to
use those trademarks or any other Pokemon intellectual property is granted.

The authors do not endorse using pokeldn for commercial, promotional or branded events, including
Mystery Gift distributions. Anyone who does so is responsible for obtaining the rights it requires.
