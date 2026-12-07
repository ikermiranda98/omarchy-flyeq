# FlyEQ for Omarchy

An Omarchy bar widget for Airoha AB157x earbuds (the chips behind many
"Pro 3 V7 TB" / replica AirPods): battery, noise control, the five factory
sound bases, a real 10-band live equalizer and per-device profiles.

It is a bar widget, not a standalone window: it loads inside `omarchy-shell`
at login. The installer also adds a **FlyEQ** entry to the app launcher, which
is only a shortcut that opens the same popup, plus a **FlyEQ (demo)** entry
that previews the interface with fake data and no Bluetooth.

This is not the macOS app compiled for Linux — SwiftUI, AppKit and
CoreBluetooth only exist on Apple platforms. It is a native Omarchy
(Quickshell/QML) front end over the same RACE protocol, talking to the
earbuds over RFCOMM/SPP, the transport Flycc uses on Android. Protocol and
EQ coefficients come from [FlyEQ](https://github.com/janhurn9400/FlyEQ)
(GPL-3.0); see `LICENSE`.

## What works

- Bar entry with the lower earbud's battery, click for the full card. The
  label can show the percentage, left/right percentages, only a low-battery
  number, or just the icon.
- Battery for left, right and case, with charging state.
- Noise control: off, ANC, transparency, adaptive, plus the ANC filter
  (Traffic / Indoor / Meditation) and wind reduction with sensitivity.
- Factory sound base: SL, Pure Voice, Electric, HiFi, Ultra Bass.
- 10-band equalizer (32 Hz – 16 kHz, ±12 dB) applied live over `0x0E03`.
  Nothing is written to the earbuds' flash.
- **The curve survives a preset change.** Changing the base re-layers your
  sliders over the new factory tuning instead of flattening them.
- **Graph, undo and A/B.** The card draws the resulting response, the factory
  base and your curve; undo steps back through edits; A/B compares your curve
  with flat. A band can also be typed numerically.
- **Per-device profiles.** Save, load, delete and auto-apply the base, curve,
  noise mode and approved settings for each earbud MAC. `~/.config/flyeq/`
  keeps them across sessions; nothing is stored on the buds. A named profile
  only changes when you press **Save**: tweaks are remembered as the last
  state for auto-apply, so loading a profile gives back exactly what you
  saved.
- **Sharing.** Copy a compact `flyeq1:` code to the clipboard, paste one back,
  or export/import the profile as a file. Raw profile JSON is accepted too.
- **Connection clarity.** The card shows model, chip, firmware, address,
  codec, signal (when BlueZ reports it) and whether audio is actually
  streaming, with a reconnect button and a device picker when detection is
  ambiguous.
- **Omarchy integration.** Low-battery notifications use
  `omarchy notification send`; noise-mode changes show a short
  `omarchy osd` message. Both can be turned off.
- **Read-only device backup.** `Device → Back up device data` reads the
  identity and factory-curve NVKEYs and writes them to
  `~/.config/flyeq/backups/`. It never writes to the earbuds.
- **Demo mode.** The `FlyEQ (demo)` launcher entry and
  `omarchy-shell iker.flyeq demo` run the full interface against fake data,
  with three seeded profiles (Music, Podcast, Commute) and no Bluetooth.
- "Save diagnostics" writes state + recent helper log to
  `~/.cache/flyeq/diagnostics-*.json`, with MAC addresses, device names and
  `$HOME` redacted by default.

## Using it with an iPhone (multipoint)

The earbuds can stay connected to the iPhone and to the computer at the same
time. FlyEQ talks to the buds over the RACE control channel, which is separate
from audio, so iPhone playback keeps going while you move the sliders and the
buds apply the curve to whatever they are playing.

Only one app can hold the RACE channel. FlyCC keeps it open in the background
on the phone, so close FlyCC on the iPhone before pressing **Connect** (or
**Reconnect** if the card says the channel is busy). Closing FlyCC does not
stop iPhone audio. If the channel is busy, FlyEQ says so and leaves the buds
untouched; it never writes to the phone or drops the phone connection.

## Not implemented (deliberately)

- Saving a curve into the four NVKEY slots (the macOS app's "Save"). The slots
  are **read** so an active one is shown correctly, and the read-only backup
  copies their coefficients, but this widget never writes NVKEYs or flash.
- Restoring a backup, flashing firmware, or any engineering command. A bad
  flash can brick the earbuds; there is no signed image or documented OTA
  protocol for this chip/firmware.
- Per-side ANC or microphone control. The documented RACE settings expose the
  noise mode, ANC filter and wind reduction for both buds together. FlyCC's
  protected engineering page has left/right calibration, but it is not
  documented and is not written by this plugin.
- FlyCC prompt/notification volume. No safe documented command was found.
- Find-my-buds, MMI reads and touch remapping, for the same reason.
- Personal Tuning / Find my sound / QR presets. Profile sharing uses the
  `flyeq1:` code instead.

The equalizer still needs audio playing: with the DSP idle the buds answer
`0x0E03 01` (refused) instead of `00` (applied). That includes audio streamed
from the iPhone, so the phone can be the source while FlyEQ sets the curve.
The card says so and retries automatically when the stream starts.

## Requirements

- The earbuds paired and connected as audio. They show up in
  `bluetoothctl devices Paired`.
- Flycc (or any other app holding the RACE channel) **closed on the phone**:
  the control channel is exclusive. The phone can stay connected for audio;
  see [Using it with an iPhone](#using-it-with-an-iphone-multipoint).
- `python3` on PATH. Only the standard library is used, no pip packages.

## Install

Requires Omarchy, `python3`, `git` and `jq` (all part of a normal Omarchy
install). One command installs the plugin, enables the bar widget and adds
the app-launcher shortcuts:

```bash
curl -fsSL https://raw.githubusercontent.com/ikermiranda98/omarchy-flyeq/main/install.sh | bash
```

Or do the two steps yourself:

```bash
omarchy plugin add https://github.com/ikermiranda98/omarchy-flyeq --enable --yes
~/.config/omarchy/plugins/iker.flyeq/install.sh
```

There is no separate daemon or autostart entry: the widget is part of the
shell, so it starts with the desktop session. The **FlyEQ** entry in the app
launcher is just a shortcut to the popup. Click the earbud icon, or the
launcher entry. If more than one paired device exposes the Airoha service,
pick yours from the list in the card; the choice is cached in
`~/.cache/flyeq/rfcomm.json` after the first successful connection.

### Update and remove

```bash
~/.config/omarchy/plugins/iker.flyeq/install.sh              # update
~/.config/omarchy/plugins/iker.flyeq/install.sh --uninstall  # remove
```

`--uninstall` removes the plugin, both launcher entries and the icon but
keeps your profiles in `~/.config/flyeq/`. It asks first; add `--yes` for a
script. The equivalent manual commands are:

```bash
omarchy plugin update iker.flyeq --yes
omarchy plugin remove iker.flyeq --yes
rm -f ~/.local/share/applications/iker.flyeq.desktop \
      ~/.local/share/applications/iker.flyeq.demo.desktop \
      ~/.local/share/icons/hicolor/scalable/apps/iker.flyeq.svg
```

### Options in `~/.config/omarchy/shell.json`

Add an inline entry for the widget:

```json
{
  "id": "iker.flyeq",
  "address": "AA:BB:CC:DD:EE:FF",
  "autoConnect": true,
  "barLabel": "percent",
  "notifyLowBattery": true,
  "osd": true
}
```

- `address` skips detection; useful with several Bluetooth earbuds.
- `autoConnect` connects when the shell starts. Off by default, so the shell
  does not page the earbuds unprompted.
- `barLabel`: `percent` (default), `lr` (left/right), `low` (number only at
  ≤ 20 %) or `icon`.
- `notifyLowBattery` (default `true`) and `osd` (default `true`) control the
  Omarchy notification and on-screen display.
- `channel` pins the RFCOMM channel instead of using SDP discovery.
- `demo: true` starts against fake data with no Bluetooth at all.

### From a script or a hotkey

```bash
omarchy-shell iker.flyeq toggle
omarchy-shell iker.flyeq open
omarchy-shell iker.flyeq close
omarchy-shell iker.flyeq connect
omarchy-shell iker.flyeq disconnect
omarchy-shell iker.flyeq reconnect
omarchy-shell iker.flyeq refresh
omarchy-shell iker.flyeq demo
omarchy-shell iker.flyeq exitDemo
```

`qs ipc call iker.flyeq ...` works too when the shell's IPC socket is known;
`omarchy-shell` is the stable wrapper.

## Your data

| Path | Contents |
| --- | --- |
| `~/.config/flyeq/profiles.json` | Per-device profiles, active profile, auto-apply flag and the last applied snapshot. |
| `~/.config/flyeq/demo-profiles.json` | Fake profiles seeded by demo mode; never used with real earbuds. |
| `~/.config/flyeq/exports/` | Profile files written by `Export file`. |
| `~/.config/flyeq/backups/` | Read-only device backups (identity + factory curves, no writes). |
| `~/.cache/flyeq/rfcomm.json` | Cached RFCOMM channel and detected device. |
| `~/.cache/flyeq/diagnostics-*.json` | Redacted diagnostics written on request. |

Profiles are keyed by Bluetooth address and are never uploaded. Deleting a
profile does not change the sound; it only removes the saved snapshot.

## Test the backend alone

```bash
cd ~/.config/omarchy/plugins/iker.flyeq/helper
printf '%s\n' '{"cmd":"devices"}' '{"cmd":"connect"}' '{"cmd":"status"}' \
  '{"cmd":"identity"}' '{"cmd":"diagnostics"}' '{"cmd":"quit"}' \
  | python3 flyeqd.py
```

Every line is a JSON command; the daemon answers with `state` snapshots.
`--demo` fakes the earbuds, `--no-notify` and `--no-osd` silence the desktop
integrations. Add `2>` to watch the RFCOMM/protocol log.

Profiles can be exercised without hardware:

```bash
printf '%s\n' \
  '{"cmd":"eq","bands":[{"hz":32,"gain":4},{"hz":1000,"gain":-2}]}' \
  '{"cmd":"profile-save","name":"Bass"}' \
  '{"cmd":"profile-list"}' \
  '{"cmd":"profile-export","name":"Bass"}' \
  '{"cmd":"quit"}' | python3 flyeqd.py --demo
```

## Development

```bash
python3 -m unittest discover -s tests -v   # helper, profiles, i18n
qmllint -I <Omarchy shell import path>     # QML, when available
omarchy plugin validate .
bash -n install.sh
desktop-file-validate packaging/*.desktop
```

GitHub Actions runs the Python tests, JSON checks, shell syntax check and
desktop-entry validation on every push to `main` and on pull requests.

## How it connects

1. `bluetoothctl devices Paired`, then `bluetoothctl info` on each: the buds
   advertise the vendor SPP UUID `00000000-0000-0000-0099-aabbccddeeff`.
2. If they are not connected for audio yet, `bluetoothctl connect`.
3. SDP tells which RFCOMM channel carries `Airoha_APP` (channel 21 on the
   AB1571AM). It is used directly; the old 1–30 blind scan is only a
   fallback. If the channel refuses, another client (Flycc) still holds it.
4. Settings reads (`0x2100 0A`) give battery pushes, noise state and the
   selected EQ group.

Every outgoing frame passes the same allowlist as the upstream
`OutgoingGuard.swift`: reads, the approved settings, `0x0900` EQ-group
selection and `0x0E03` realtime PEQ. No NVKEY or flash writes.

## Troubleshooting

- **"Could not open the RACE channel"**: the phone still holds it (close
  Flycc), or the earbuds are connected to another device. Try
  `Reconnect` in the card.
- **Battery shows, sliders do nothing**: the buds likely answered but the
  live EQ write was rejected; start audio and move a slider again. Check
  `journalctl --user -u omarchy-shell` or the `[flyeqd]` lines in the shell
  log.
- **ANC does not change although the button updates**: the buds acknowledge
  the write but a unit that is not being worn may keep its own mode. Put both
  buds in and try again; the read-back in the card is the buds' answer, not
  the button state.
- **Wrong device connected**: set `address` in `shell.json`.
- **No FlyEQ entry in the app launcher**: run
  `~/.config/omarchy/plugins/iker.flyeq/install.sh`. The entry is only a
  shortcut; the widget itself loads with the shell at login.
- **Notifications or OSD are noisy**: set `notifyLowBattery` or `osd` to
  `false` in `shell.json`.
- **Profile did not come back after reconnecting**: open the card and check
  that **Re-apply on connect** is on. A profile saved while disconnected is
  applied on the next connection even if auto-apply is off.
- **Wind-like noise in one earbud in ANC or Transparency**: try the other ANC
  filters first. On the test unit the left bud was clean with *Indoor* and
  noisy with *Traffic*; *Adaptive* was also clean. If the noise is present in
  every mode except Off, including with no music, suspect the microphone mesh,
  condensation or a failing mic: clean it dry, try another tip, otherwise
  claim warranty. It is not fixed by the EQ or by a preset.
- **Disabling one microphone**: the documented RACE settings only expose the
  noise mode, ANC filter and wind reduction for both buds together. There is
  no approved per-ear mic mute. FlyCC's engineering/ANC page has left/right
  NVR and gain calibration, but its command is not documented and is not
  written by this plugin.

## License

GPL-3.0. `helper/race.py` and `helper/airoha_peq.py` are ports of FlyEQ
(`tools/parse_pklg.py`, `tools/race_cli.py`, `tools/airoha_peq.py`), which
in turn credits PairFree (GPL-3.0). See `LICENSE`.
