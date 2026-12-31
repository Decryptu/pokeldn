#!/usr/bin/env bash
# Builds the board images scripts/pack_app.py bundles into gui/firmware; needs ESP-IDF v6.1 active.
#
#   scripts/build_firmware.sh [IMAGE ...]     every image without a name: radio-s3, pad, ...
set -euo pipefail

# image       project  chip     build variable
IMAGES="
radio             esp32  esp32
radio-s2          esp32  esp32s2
radio-s3          esp32  esp32s3
radio-c3          esp32  esp32c3
radio-c6          esp32  esp32c6
radio-ble         esp32  esp32    POKELDN_BLE=1
radio-ble-c6      esp32  esp32c6  POKELDN_BLE=1
radio-e32r40t     esp32  esp32    POKELDN_DISPLAY=E32R40T
radio-ideaspark19 esp32  esp32    POKELDN_DISPLAY=IDEASPARK19
radio-atomecho    esp32  esp32    POKELDN_DISPLAY=ATOMECHO
radio-szpi        esp32  esp32s3  POKELDN_DISPLAY=SZPI
radio-sticks3     esp32  esp32s3  POKELDN_DISPLAY=STICKS3
pad               pad    esp32
pad-s3            pad    esp32s3
"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/gui/firmware"
# The images share most of their objects; each builds in its own folder, which ccache must not key on.
export IDF_CCACHE_ENABLE=1 CCACHE_NOHASHDIR=1 CCACHE_BASEDIR="$ROOT"

for name in "$@"; do
  grep -q "^$name " <<< "$IMAGES" || { echo "error: no image is named $name" >&2; exit 1; }
done

while read -r name project chip variable; do
  [[ -n "$name" ]] || continue
  [[ $# -eq 0 || " $* " == *" $name "* ]] || continue
  build="$ROOT/firmware/$project/build/$name"
  options=(-C "$ROOT/firmware/$project" -B "$build" -D "SDKCONFIG=$build/sdkconfig")
  [[ "$variable" != POKELDN_BLE=* ]] || options+=(-D "SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.defaults.ble")
  for step in "set-target $chip" build "merge-bin -o $ROOT/gui/firmware/pokeldn-$name.bin"; do
    env ${variable:+"$variable"} idf.py "${options[@]}" $step < /dev/null
  done
done <<< "$IMAGES"
