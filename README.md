# FlyEQ for Omarchy

An Omarchy bar widget for Airoha AB157x earbuds (the chips behind many
"Pro 3 V7 TB" / replica AirPods): battery, noise control, the five factory
sound bases and a real 10-band live equalizer.

It is a bar widget, not a standalone window: it loads inside `omarchy-shell`
at login. The installer also adds a **FlyEQ** entry to the app launcher, which
is only a shortcut that opens the same popup.

This is not the macOS app compiled for Linux — SwiftUI, AppKit and
CoreBluetooth only exist on Apple platforms. It is a native Omarchy
(Quickshell/QML) front end over the same RACE protocol, talking to the
earbuds over RFCOMM/SPP, the transport Flycc uses on Android. Protocol and
EQ coefficients come from [FlyEQ](https://github.com/janhurn9400/FlyEQ)
(GPL-3.0); see `LICENSE`.

## What works

- Bar entry with the lower earbud's battery, click for the full card.
- Battery for left, right and case, with charging state.
- Noise control: off, ANC, transparency, adaptive.
- Factory sound base: SL, Pure Voice, Electric, HiFi, Ultra Bass.
- 10-band equalizer (32 Hz – 16 kHz, ±12 dB) applied live over `0x0E03`.
  Nothing is written to the earbuds' flash. The buds only accept the write
  while audio is playing (their DSP is active); when they refuse it, the card
  says so instead of pretending it applied.
- The custom curve is **factory tuning + your curve**: the helper reads the
  active preset (or saved slot) curve, adds the sliders, fits the result into
  the chip's ten peaking bands and level-matches the master gain. Sending the
  bare sliders would erase the preset's tuning and sound thin.
- The live curve is re-sent when a new audio stream starts, because the buds
  reload their stored EQ stage at stream start.
- Saved custom slots 1–4 are detected and shown as extra sound bases, so an
  active custom slot is no longer mistaken for "no preset".
- Device tab: model/name, chip, firmware version, address, and the approved
  earbud options (wear detection, wind reduction + sensitivity, low latency,
  conversation awareness, spatial audio, end-call press).
- "Save diagnostics" writes state + recent helper log to
  `~/.cache/flyeq/diagnostics-*.json`.

## Not implemented (yet)

- Saving a curve into the four NVKEY slots (the macOS app's "Save"). The
  slots are read (so an active one is shown correctly) but this widget never
  writes NVKEYs.
- Personal Tuning / Find my sound / QR preset sharing.
- Firmware updates. FlyEQ itself has no OTA protocol, and we have neither a
  signed image for this chip/firmware nor a capture of Flycc performing an
  update. Do not flash from unofficial tools; a bad image can brick the
  earbuds. The Device tab explains this instead of offering a fake button.
  The FlyCC 2.0.29 APK (`com.airoha.twshelper`) was checked as well: its FOTA
  screens accept local FOTA/ROFS `.bin` files and can flash agent and partner
  separately, but the Java code is packed with 360 Jiagu, so the command bytes
  cannot be read statically. A Bluetooth HCI snoop log of FlyCC updating, or
  the firmware image itself, is still needed.
- The `0x0E03` custom layer is reset by a preset change, so the card
  flattens its sliders when you pick a new sound base.
- The equalizer needs audio playing: with the DSP idle the buds answer
  `0x0E03 01` (refused) instead of `00` (applied). The card shows a hint
  when that happens; move a slider again once music is playing.

## Requirements

- The earbuds paired and connected as audio. They show up in
  `bluetoothctl devices Paired`.
- Flycc (or any other app holding the RACE channel) **closed on the phone**:
  the control channel is exclusive.
- `python3` on PATH. Only the standard library is used, no pip packages.

## Install

Requires Omarchy, `python3`, `git` and `jq` (all part of a normal Omarchy
install). One command installs the plugin, enables the bar widget and adds
the app-launcher shortcut:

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
omarchy plugin update iker.flyeq --yes
omarchy plugin remove iker.flyeq --yes
rm -f ~/.local/share/applications/iker.flyeq.desktop
rm -f ~/.local/share/icons/hicolor/scalable/apps/iker.flyeq.svg
```

### Options in `~/.config/omarchy/shell.json`

```json
{
  "id": "iker.flyeq",
  "address": "AA:BB:CC:DD:EE:FF",
  "autoConnect": true
}
```

`address` skips detection. `autoConnect` connects when the shell starts
(off by default, so the shell does not page the earbuds unprompted).
`demo: true` starts against fake data with no Bluetooth at all.

### From a script or a hotkey

```bash
omarchy-shell iker.flyeq toggle
omarchy-shell iker.flyeq open
omarchy-shell iker.flyeq close
omarchy-shell iker.flyeq connect
omarchy-shell iker.flyeq disconnect
omarchy-shell iker.flyeq refresh
```

`qs ipc call iker.flyeq ...` works too when the shell's IPC socket is known;
`omarchy-shell` is the stable wrapper.

## Test the backend alone

```bash
cd ~/.config/omarchy/plugins/iker.flyeq/helper
printf '%s\n' '{"cmd":"devices"}' '{"cmd":"connect"}' '{"cmd":"status"}' \
  '{"cmd":"identity"}' '{"cmd":"diagnostics"}' '{"cmd":"quit"}' \
  | python3 flyeqd.py
```

Every line is a JSON command; the daemon answers with `state` snapshots.
`--demo` fakes the earbuds. Add `2>` to watch the RFCOMM/protocol log.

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
  Flycc), or the earbuds are connected to another device.
- **Battery shows, sliders do nothing**: the buds likely answered but the
  live EQ write was rejected; check `journalctl --user -u omarchy-shell` or
  the `[flyeqd]` lines in the shell log.
- **Wrong device connected**: set `address` in `shell.json`.
- **No FlyEQ entry in the app launcher**: run
  `~/.config/omarchy/plugins/iker.flyeq/install.sh`. The entry is only a
  shortcut; the widget itself loads with the shell at login.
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
