---
title: Adapters
parent: Hardware and setup
nav_order: 3
---

# Wi-Fi adapters

A Linux host can drive an AP-capable Wi-Fi card directly, as root, in place of the
[ESP32 radio](hardware_esp32.md). This path is legacy.

| symptom | cause |
|---|---|
| a hypervisor-style USB disconnect at AP start | the USB mode switch (below) |
| a silent host | `accept_decrypted_ccmp` unset |
| `failed to get tx report from firmware` in `dmesg` | the host's own teardown |

## Windows USB Wi-Fi through ldnd

Windows can join and host through an external USB Wi-Fi adapter with
[ldnd 0.0.5](https://gist.github.com/unlimitedcoder2/af2f09694563c6a6cd3d3e9ec45750bd) by unlimitedcoder2.
ldnd runs the adapter's Linux driver inside the Linux kernel library and lends pokeldn that kernel's
sockets over the named pipe `\\.\pipe\ldnd`, so the bundled LDN library scans, joins and hosts
through it as it does on a Linux card. Switch keys still come from pokeldn's Settings.

In the app, open **Plugins** and pick **USB Wi-Fi adapter (Windows)** under **Radio**. Its card
walks through the setup:

1. Download ldnd.exe, [Zadig](https://zadig.akeo.ie/) and a
   [linux-firmware](https://gitlab.com/kernel-firmware/linux-firmware/-/tags) release. Put ldnd.exe in
   the `ldnd` folder of pokeldn's data folder (`%APPDATA%\pokeldn\ldnd`; **Open the ldnd folder**
   opens it) and unzip linux-firmware there. Updates never touch that folder. Any other place works:
   choose ldnd.exe and the firmware folder on the card instead.
2. In Zadig, choose **Options, List All Devices**, pick the adapter and **Replace Driver** with WinUSB,
   then replug the adapter. Windows then has no Wi-Fi from that adapter until its original driver is
   restored in Device Manager.
3. Pick the adapter on the card. pokeldn lists the USB devices on WinUSB, and network adapters
   still on their Windows driver (marked as such); its USB ID (`VID:PID`, as Zadig shows it) can also
   be typed.

With **Start ldnd.exe for me when a session needs it** on, pressing Start on a session starts
`ldnd.exe --usb VID:PID --firmware DIR` when its pipe is not open, and the session waits up to 30
seconds for ldnd to open the adapter. **Start ldnd.exe** on the card does the same by hand, and
**Show its output** shows what ldnd printed; the output is also kept in `logs\ldnd.log` and goes
into a running session's log. ldnd.exe keeps running between sessions and ends with pokeldn. An
ldnd started outside pokeldn is used as it is.

From PowerShell, start ldnd yourself and select it before running any game's usual launcher:

```powershell
ldnd.exe --usb 0BDA:B812 --firmware linux-firmware-20260810
$env:POKELDN_RADIO = 'ldnd:'
python bin/swsh_gift_host.py --keys C:\Switch\prod.keys --species 25 --level 25
```

An empty argument selects `\\.\pipe\ldnd`; another pipe name can follow the colon (ldnd's
`--socket`). `POKELDN_LDND_WAIT` is how many seconds a run waits for the pipe to appear.

ldnd serves one connection at a time and keeps the interfaces a run made: the next run reuses or
replaces them, and removes any others an earlier run left on the adapter. A joining station's IP
traffic goes through pokeldn's userspace IPv4 stack, bridged to the station interface's packet
socket; pokeldn turns the station's 802.11 power save off through nl80211, as `iw` does on a Linux
card. Hosting uses the same AP, monitor and `ldn-tap` arrangement as a Linux card, so the
[host modes](#host-modes) below apply to the same drivers under ldnd. Association allows at least 90
seconds in the launchers, as a USB driver can take about 30 seconds to set up first.

The offline tests drive a scripted ldnd over its wire format. A Windows adapter with a retail
console is untested on this backend.

## Tested cards

| model | type | driver | result on a tested host |
|---|---|---|---|
| TP-Link Archer T3U (`2357:012d`) | external USB | `rtw88_8822bu` | reliable; the reference adapter |
| ALFA AWUS036ACHM | external USB | `mt76x0u` | reliable |
| Realtek RTL8821CE | internal PCIe | `rtw88_8821ce` | reliable |
| AMD RZ616 | internal M.2 | `mt7921e` | about half the speed, sometimes deadlocks before exiting |
| MT7601U | external USB | `mt7601u` | the stock driver has no AP mode; needs the pinned `mt7601u-ap` DKMS module ([Raspberry Pi host](hardware_raspberry_pi.md)) |
| Intel AX200 | internal M.2 | `iwlwifi` | fails: cannot be assigned an IP |
| Atheros AR9271 | external USB | `ath9k_htc` | fails: usually cannot be assigned an IP |

## Host modes

`--skip-encryption` skips LDN's Python CCMP step so mac80211 or the hardware applies CCMP once;
traffic stays encrypted over the air. The Archer T3U (`skip_encryption = true` in `config/host.toml`)
and the ALFA AWUS036ACHM need it.

`--accept-decrypted-ccmp` is for monitor drivers that keep the CCMP header and MIC around
hardware-decrypted plaintext, as the Archer T3U's `rtw88_8822bu` does; it strips the MIC before
forwarding the plaintext to `ldn-tap`. Keep it off for the ALFA, which delivers standard frames.

| adapter | host configuration |
|---|---|
| TP-Link Archer T3U | the tracked `config/host.toml` profile; no Wi-Fi flags |
| ALFA AWUS036ACHM | `--phy phyN --skip-encryption --no-accept-decrypted-ccmp` |

`phy = "auto"` resolves only a single `rtw88_8822bu` USB `2357:012d` device and fails on none or
several. An explicit `--phy phyN` always wins; keep it for one-off debugging, since the number
changes on every re-enumeration. Startup prints the detected profile, the transmit and receive
modes, and a warning if the flags differ from the proven profile.

## The TP-Link Archer T3U

`rtw88_8822bu` is mainline since kernel 6.11 and lists this USB id. Confirm the kernel binds it:

```bash
modinfo rtw88_8822bu | grep -i 2357
lsusb | grep -i 2357
iw dev
```

### Keep NetworkManager off the adapter itself

NetworkManager claims the adapter's hotplugged interface (`wlx...`) and starts a background scan;
the channel change takes the radio down shortly after the interface appears (11 s measured):

```text
rtw88_8822bu 3-1:1.0: write register 0x81c failed with -71
usb 3-1: USB disconnect, device number 2
```

Exclude the adapter and the LDN interfaces:

```text
# /etc/NetworkManager/conf.d/zz-ldn-unmanaged.conf
[keyfile]
unmanaged-devices=interface-name:ldnclient;interface-name:ldn;interface-name:ldn-mon;interface-name:ldn-tap;interface-name:wlx*;interface-name:wlan*
```

The file must sort last (`zz-`): some distributions ship a later file setting
`unmanaged-devices=none`. Reload NetworkManager; `nmcli device status` must show the adapter
`unmanaged`, and `NetworkManager --print-config | grep unmanaged` the list. Without `ldnclient` in
it, NetworkManager grabs the interface a join creates, points wpa_supplicant at it, and the join
fails with `[Errno 114] Match already configured`.

### Disable the driver's USB 3 mode switch

`rtw88_usb` defaults to `switch_usb_mode=Y`, which re-enumerates the adapter into USB 3 mode after
the driver loads. A hypervisor passing the device through sees a disconnect, the LDN interfaces
vanish, and the host dies early in hosting (about 1 s measured) with no preceding driver error:

```text
RuntimeError: 802.11 beacon injector stopped: [Errno 100] Network is down
```

The parameter's own description notes that USB 3 mode can interfere with 2.4 GHz, LDN's band.

```text
# /etc/modprobe.d/rtw88-ldn.conf
options rtw88_usb switch_usb_mode=N
options rtw88_core disable_lps_deep=Y
```

Replug the adapter afterwards: it stays in USB 3 mode until it loses power. It then attaches once,
at high speed (with the switch on, it enumerates twice, high speed then SuperSpeed):

```bash
cat /sys/bus/usb/devices/*/speed     # 480, not 5000
cat /sys/bus/usb/devices/*/version   # 2.10, not 3.00
```

### Bring the adapter interface down before a run

An up managed interface holds the radio's channel. `transport.free_radio()` lowers it; a bare
`tools/ldn/ldn_scan.py` does not:

```text
OSError: [Errno 16] Device or resource busy
```

```bash
sudo ip link set wlxXXXXXXXXXXXX down
```

A kill script that brings the base interface back up makes the next launch fail with that error.
Anything that raises it for a kernel `iw scan` must lower it again before handing over.

### Verify

`./scripts/preflight_pi.sh` runs on any Linux host.
