#!/usr/bin/env python3
"""flyeqd — RACE control daemon for the FlyEQ Omarchy bar widget.

Speaks newline-delimited JSON on stdin/stdout and RACE over RFCOMM/SPP to
Airoha AB157x earbuds, the same transport Flycc uses on Android.

Commands (one JSON object per line):

  {"cmd":"connect"}                 connect to the earbuds
  {"cmd":"connect","address":"..."} connect to a specific address
  {"cmd":"disconnect"}              close the RACE channel
  {"cmd":"status"}                  re-read settings (battery, noise, EQ)
  {"cmd":"devices"}                 list paired Bluetooth devices
  {"cmd":"noise","mode":"anc"}      off | anc | transparency | adaptive
  {"cmd":"preset","index":2}        factory EQ preset 0..4
  {"cmd":"group","index":5}         select a factory preset or saved custom slot
  {"cmd":"option","setting":1,"value":1}  approved settings (wear, wind, ...)
  {"cmd":"eq","bands":[...]}        live custom EQ, [{hz,gain,q}, ...] (max 10)
  {"cmd":"flat"}                    neutralise the live EQ
  {"cmd":"identity"}                re-read chip, firmware and device name
  {"cmd":"diagnostics"}             write state + recent log to ~/.cache/flyeq
  {"cmd":"reconnect"}               retry the RACE channel
  {"cmd":"profile-list"}            list saved profiles for this device
  {"cmd":"profile-save","name":"…"} save the current base/curve/noise as a profile
  {"cmd":"profile-load","name":"…"} apply a saved profile
  {"cmd":"profile-delete","name":"…"} delete a saved profile
  {"cmd":"profile-auto","enabled":true} re-apply the last state on connect
  {"cmd":"profile-export","name":"…"} write + copy a share code for a profile
  {"cmd":"profile-import","text":"…"} import a share code or raw profile JSON
  {"cmd":"profile-copy"}            copy the current state as a share code
  {"cmd":"profile-paste"}           import a share code from the clipboard
  {"cmd":"backup"}                  read-only backup of NVKEYs to ~/.config/flyeq
  {"cmd":"quit"}                    exit

Events:

  {"event":"hello","demo":false,"version":"0.1"}
  {"event":"state", ...}            full snapshot, sent on every change
  {"event":"devices","items":[...]}
  {"event":"error","message":"..."}

Demo mode (--demo) fakes the earbuds so the UI can be built and shown
without hardware. It never opens a Bluetooth socket.

Protocol code is a port of FlyEQ (GPL-3.0):
https://github.com/janhurn9400/FlyEQ
"""

from __future__ import annotations

import argparse
import base64
import collections
import copy
import json
import math
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import airoha_peq  # noqa: E402
import race  # noqa: E402
import sdp  # noqa: E402
import stock_tuning  # noqa: E402

VERSION = "2.0.0"
SPP_UUID = "00000000-0000-0000-0099-aabbccddeeff"
# Shown when another app (normally FlyCC on an Android phone or an iPhone)
# still holds the Airoha control channel. It is the one thing that blocks
# FlyEQ while the buds are also connected to a phone for audio.
BUSY_CHANNEL = (
    "The Airoha control channel is busy. Close FlyCC on the phone (iPhone or "
    "Android), then press Reconnect. Audio from the phone can keep playing.")
SPP_UUID16 = "00001101-0000-1000-8000-00805f9b34fb"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "flyeq"
CACHE_FILE = CACHE_DIR / "rfcomm.json"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "flyeq"
PROFILES_FILE = CONFIG_DIR / "profiles.json"
EXPORT_DIR = CONFIG_DIR / "exports"
BACKUP_DIR = CONFIG_DIR / "backups"

# Display grid for the curve graph: 48 log-spaced points, 20 Hz … 20 kHz.
CURVE_HZ = [20.0 * (1000.0 ** (i / 47.0)) for i in range(48)]

# Profiles only carry settings this project is allowed to write.
PROFILE_OPTION_KEYS = (
    "ancFilter", "wind", "windSensitivity", "gaming", "wear",
    "headTracking", "endCall", "conversation",
)
PROFILE_SETTING_BY_KEY = {
    "ancFilter": race.SETTING_ANC_FILTER,
    "wind": race.SETTING_WIND,
    "windSensitivity": race.SETTING_WIND_SENSITIVITY,
    "gaming": race.SETTING_GAMING,
    "wear": race.SETTING_WEAR,
    "headTracking": race.SETTING_HEAD_TRACKING,
    "endCall": race.SETTING_END_CALL,
    "conversation": race.SETTING_CONVERSATION,
}
NOISE_LABELS = {
    "off": "Noise control off",
    "anc": "ANC",
    "transparency": "Transparency",
    "adaptive": "Adaptive",
}
# Stable numeric IDs let a later low/critical warning replace the earlier one.
# `omarchy notification send -r` requires a number, not a string tag.
NOTIFY_ID_BATTERY = {"left": 7311, "right": 7312}

NVKEY_CHIP = 0x1002
NVKEY_FIRMWARE = 0xFC06
NVKEY_NAME_DEFAULT = 0xF202
NVKEY_NAME_USER = 0xF203

FLAT_BANDS = [
    {"hz": 32, "gain": 0.0, "q": 2.0},
    {"hz": 64, "gain": 0.0, "q": 2.0},
    {"hz": 125, "gain": 0.0, "q": 2.0},
    {"hz": 250, "gain": 0.0, "q": 2.0},
    {"hz": 500, "gain": 0.0, "q": 2.0},
    {"hz": 1000, "gain": 0.0, "q": 2.0},
    {"hz": 2000, "gain": 0.0, "q": 2.0},
    {"hz": 4000, "gain": 0.0, "q": 2.0},
    {"hz": 8000, "gain": 0.0, "q": 2.0},
    {"hz": 16000, "gain": 0.0, "q": 2.0},
]

OPTION_NAMES = {
    race.SETTING_WEAR: "wear",
    race.SETTING_ANC_FILTER: "ancFilter",
    race.SETTING_GAMING: "gaming",
    race.SETTING_WIND: "wind",
    race.SETTING_PRESS_LEFT: "pressLeft",
    race.SETTING_PRESS_RIGHT: "pressRight",
    race.SETTING_PRESS_TIMING: "pressTiming",
    race.SETTING_HEAD_TRACKING: "headTracking",
    race.SETTING_WIND_SENSITIVITY: "windSensitivity",
    race.SETTING_END_CALL: "endCall",
    race.SETTING_CONVERSATION: "conversation",
}

_out_lock = threading.Lock()
_log_lines: collections.deque[str] = collections.deque(maxlen=600)


def emit(**kw) -> None:
    line = json.dumps(kw, separators=(",", ":"), ensure_ascii=False)
    with _out_lock:
        try:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()
        except (BrokenPipeError, ValueError):
            os._exit(0)


def log(message: str) -> None:
    line = f"[flyeqd] {message}"
    _log_lines.append(line)
    try:
        sys.stderr.write(line + "\n")
        sys.stderr.flush()
    except (BrokenPipeError, ValueError):
        pass


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


# -- profiles / sharing -------------------------------------------------------

def _slug(value: str, fallback: str = "profile") -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", (value or "").strip()).strip("-._")
    return text[:60] or fallback


def profile_name(value: str) -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise ValueError("Profile name is empty")
    if len(name) > 40:
        name = name[:40].rstrip()
    if any(ord(ch) < 32 for ch in name):
        raise ValueError("Profile name contains control characters")
    return name


def write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)


def _bands_on_grid(bands: list) -> list[dict]:
    """Map any incoming bands to the ten UI frequencies, missing ones at 0 dB."""
    parsed = []
    for b in bands:
        if not isinstance(b, dict):
            continue
        try:
            parsed.append({
                "hz": float(b.get("hz", 1000.0)),
                "gain": clamp(float(b.get("gain", 0.0)), -12.0, 12.0),
                "q": clamp(float(b.get("q", 2.0)), 0.3, 10.0),
            })
        except (TypeError, ValueError):
            continue
    out = []
    for flat in FLAT_BANDS:
        match = next((b for b in parsed if abs(b["hz"] - flat["hz"]) < 1.0), None)
        out.append({
            "hz": flat["hz"],
            "gain": round(match["gain"], 2) if match else 0.0,
            "q": round(match["q"], 3) if match else 2.0,
        })
    return out


def _snapshot_bands(bands: list) -> list[dict]:
    return _bands_on_grid(bands[:airoha_peq.MAX_BANDS])


def normalize_profile(raw: dict) -> dict:
    """Validate an imported profile and return a safe, flat snapshot."""
    if isinstance(raw, list):
        raw = {"gains": raw}
    if not isinstance(raw, dict):
        raise ValueError("Profile must be a JSON object")
    if "profile" in raw and isinstance(raw["profile"], dict):
        raw = raw["profile"]
    if "last" in raw and isinstance(raw["last"], dict) and "gains" in raw["last"]:
        raw = raw["last"]
    base = raw.get("base")
    group = None
    if isinstance(base, dict):
        try:
            group = int(base.get("group"))
        except (TypeError, ValueError):
            group = None
    elif isinstance(base, int):
        group = base
    if group is not None and not 0 <= group <= 4 + stock_tuning.SLOT_COUNT:
        group = None
    gains = raw.get("gains")
    if not isinstance(gains, list):
        bands = raw.get("bands")
        if isinstance(bands, list):
            gains = bands
        else:
            gains = []
    bands = []
    for item in gains:
        if isinstance(item, dict):
            bands.append(item)
        elif isinstance(item, (int, float)):
            bands.append({"hz": FLAT_BANDS[min(len(bands), 9)]["hz"],
                          "gain": float(item), "q": 2.0})
    if not bands:
        bands = [dict(b) for b in FLAT_BANDS]
    options = raw.get("options") if isinstance(raw.get("options"), dict) else {}
    clean_options = {}
    for key in PROFILE_OPTION_KEYS:
        if key not in options:
            continue
        setting = PROFILE_SETTING_BY_KEY.get(key)
        try:
            value = int(options[key])
        except (TypeError, ValueError):
            continue
        # An imported profile must never smuggle an undocumented value into
        # an approved setting write.
        if setting is None or value not in race.APPROVED_SETTINGS.get(setting, {}):
            continue
        clean_options[key] = value
    noise = str(raw.get("noise") or "")
    if noise not in race.NOISE_BY_NAME:
        noise = ""
    return {
        "base": {"group": group if group is not None else -1,
                 "preset": group if group is not None and group < 5 else -1,
                 "label": "" if group is None else ("factory" if group < 5 else f"custom-{group - 4}")},
        "gains": _snapshot_bands(bands),
        "noise": noise,
        "options": clean_options,
        "master": round(clamp(float(raw.get("master", 0.0) or 0.0), -12.0, 0.0), 2),
    }


def encode_share(snapshot: dict, name: str) -> str:
    payload = {"format": "flyeq-profile", "version": 1, "name": name,
               "profile": normalize_profile(snapshot)}
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    code = base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode("ascii").rstrip("=")
    return "flyeq1:" + code


def decode_share(text: str) -> tuple[str, dict]:
    value = (text or "").strip()
    if not value:
        raise ValueError("Nothing to import")
    if value.startswith("flyeq1:"):
        code = value[7:]
        pad = "=" * (-len(code) % 4)
        try:
            raw = zlib.decompress(base64.urlsafe_b64decode(code + pad))
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, zlib.error, UnicodeDecodeError) as exc:
            raise ValueError(f"Invalid FlyEQ share code: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError("Invalid share payload")
        name = str(payload.get("name") or "Imported")
        return name, normalize_profile(payload.get("profile") or payload)
    try:
        payload = json.loads(value)
    except ValueError as exc:
        raise ValueError("Paste a FlyEQ share code or profile JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("Profile JSON must be an object")
    name = str(payload.get("name") or "Imported")
    return name, normalize_profile(payload.get("profile") or payload)


MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")


def redact_text(value: str, names: list[str] | None = None) -> str:
    out = MAC_RE.sub("AA:BB:CC:DD:EE:FF", str(value))
    for name in sorted((n for n in (names or []) if n and len(n) >= 3),
                       key=len, reverse=True):
        out = out.replace(name, "Earbuds")
    home = str(Path.home())
    if home and home != "/":
        out = out.replace(home, "~")
    return out


def redact_obj(value, names: list[str] | None = None):
    if isinstance(value, dict):
        return {k: ("<redacted>" if k == "address" else redact_obj(v, names))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact_obj(v, names) for v in value]
    if isinstance(value, str):
        return redact_text(value, names)
    return value


class ProfileStore:
    """Per-device profiles, persisted in ~/.config/flyeq/profiles.json."""

    def __init__(self, path: Path = PROFILES_FILE):
        self.path = path
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"version": 1, "devices": {}}
        if not isinstance(data, dict) or not isinstance(data.get("devices"), dict):
            return {"version": 1, "devices": {}}
        data.setdefault("version", 1)
        return data

    def _save(self) -> None:
        write_json_atomic(self.path, self.data)

    def _device(self, address: str, create: bool = False) -> dict | None:
        key = (address or "").upper()
        if not key:
            return None
        devices = self.data.setdefault("devices", {})
        device = devices.get(key)
        if device is None and create:
            device = {"name": "", "autoApply": True, "active": "",
                      "last": None, "profiles": {}}
            devices[key] = device
        return device

    def names(self, address: str) -> list[str]:
        with self.lock:
            device = self._device(address)
            return sorted((device or {}).get("profiles", {}).keys(),
                          key=str.casefold)

    def state(self, address: str) -> dict:
        with self.lock:
            device = self._device(address) or {}
            return {
                "profileNames": sorted((device.get("profiles") or {}).keys(),
                                       key=str.casefold),
                "activeProfile": str(device.get("active") or ""),
                "profileAuto": bool(device.get("autoApply", True)),
                "lastProfile": copy.deepcopy(device.get("last")),
            }

    def device_name(self, address: str) -> str:
        with self.lock:
            return str((self._device(address) or {}).get("name") or "")

    def remember(self, address: str, name: str, snapshot: dict) -> None:
        """Track the last sound state for auto-apply, without editing a profile.

        Named profiles only change when the user saves one; an unsaved edit
        must not silently overwrite the profile that happens to be active,
        otherwise two profiles could never differ.
        """
        if not address:
            return
        with self.lock:
            device = self._device(address, create=True)
            device["name"] = name or device.get("name", "")
            device["last"] = normalize_profile(snapshot)
            self._save()

    def save(self, address: str, name: str, snapshot: dict) -> str:
        name = profile_name(name)
        with self.lock:
            device = self._device(address, create=True)
            device.setdefault("profiles", {})[name] = normalize_profile(snapshot)
            device["active"] = name
            device["last"] = normalize_profile(snapshot)
            self._save()
        return name

    def load(self, address: str, name: str) -> dict | None:
        with self.lock:
            device = self._device(address)
            if not device:
                return None
            snapshot = (device.get("profiles") or {}).get(name)
            if snapshot is None:
                return None
            device["active"] = name
            device["last"] = normalize_profile(snapshot)
            self._save()
            return normalize_profile(snapshot)

    def get(self, address: str, name: str) -> dict | None:
        """Read a saved profile without making it active."""
        with self.lock:
            device = self._device(address)
            if not device:
                return None
            snapshot = (device.get("profiles") or {}).get(name)
            return normalize_profile(snapshot) if snapshot is not None else None

    def delete(self, address: str, name: str) -> bool:
        with self.lock:
            device = self._device(address)
            if not device:
                return False
            deleted = (device.get("profiles") or {}).pop(name, None) is not None
            if device.get("active") == name:
                device["active"] = ""
            if deleted:
                self._save()
            return deleted

    def set_auto(self, address: str, enabled: bool) -> None:
        with self.lock:
            device = self._device(address, create=True)
            device["autoApply"] = bool(enabled)
            self._save()

    def set_active(self, address: str, name: str) -> None:
        with self.lock:
            device = self._device(address, create=True)
            device["active"] = name if name in (device.get("profiles") or {}) else ""
            self._save()

    def last(self, address: str) -> dict | None:
        with self.lock:
            snapshot = (self._device(address) or {}).get("last")
            return normalize_profile(snapshot) if snapshot else None

def run_bt(*args: str, timeout: float = 8.0) -> str:
    try:
        p = subprocess.run(["bluetoothctl", *args], capture_output=True, text=True,
                           timeout=timeout, check=False)
        return (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"bluetoothctl {' '.join(args)}: {e}")
        return ""


def paired_devices() -> list[dict]:
    out = run_bt("devices", "Paired")
    items = []
    for line in out.splitlines():
        m = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+(.*)", line.strip())
        if m:
            items.append({"address": m.group(1).upper(), "name": m.group(2).strip()})
    return items


def device_info(address: str) -> str:
    return run_bt("info", address)


def is_connected(address: str) -> bool:
    return "Connected: yes" in device_info(address)


def has_race_spp(address: str) -> bool:
    info = device_info(address).lower()
    return SPP_UUID in info or "serial port" in info


def load_cache() -> dict:
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(cache: dict) -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps(cache), encoding="utf-8")
    except OSError:
        pass


def find_race_device(preferred: str = "") -> tuple[str, str] | None:
    """Return (address, name) of the paired Airoha buds, or None when ambiguous.

    Several devices can carry the SPP UUID (replicas included), so a single
    SPP match is only picked automatically when it is connected or alone.
    Otherwise the caller lists the candidates and the user chooses.
    """
    if preferred:
        return preferred, preferred
    cache = load_cache()
    paired = paired_devices()
    candidates: list[tuple[dict, bool]] = []
    for dev in paired:
        info = device_info(dev["address"])
        if SPP_UUID in info.lower() or "serial port" in info.lower():
            candidates.append((dev, "Connected: yes" in info))
    if len(candidates) == 1:
        return candidates[0][0]["address"], candidates[0][0]["name"]
    for dev, connected in candidates:
        if connected:
            return dev["address"], dev["name"]
    last = cache.get("last")
    for dev, _ in candidates:
        if dev["address"] == last:
            return dev["address"], dev["name"]
    return None


# -- RFCOMM link --------------------------------------------------------------

class Link:
    def __init__(self, address: str, sock: socket.socket, channel: int, initial: bytes = b""):
        self.address = address
        self.sock = sock
        self.channel = channel
        self.stream = race.RaceStream()
        self.initial = initial
        self.write_lock = threading.Lock()
        self.alive = True

    def send(self, frame: bytes) -> None:
        ok, why = race.check_outgoing(airoha_peq, frame)
        if not ok:
            raise ValueError(f"blocked: {why}")
        with self.write_lock:
            self.sock.sendall(frame)
        log(f"TX {frame.hex()}")

    def close(self) -> None:
        self.alive = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def _probe(sock: socket.socket, initial: bytes) -> bytes | None:
    """Send a read and wait for a RACE frame. Returns the bytes read (or None)."""
    stream = race.RaceStream()
    try:
        sock.sendall(race.request_info())
    except OSError:
        return None
    deadline = time.monotonic() + 2.5
    buf = initial
    while time.monotonic() < deadline:
        packets = stream.feed(buf)
        buf = b""
        if any(p.cmd_id in (race.ID_VENDOR, race.ID_TARGETS, race.ID_NVKEY_READ) for p in packets):
            return b"".join(p.raw for p in packets)
        try:
            chunk = sock.recv(1024)
        except socket.timeout:
            continue
        except OSError:
            return None
        if not chunk:
            return None
        buf = chunk
    return None


def discover_rfcomm(address: str) -> list[int]:
    """Channels SDP advertises for the Airoha app, SPP as a fallback."""
    found = sdp.find_race_channels(address)
    if not found:
        found = sdp.find_rfcomm_channels(address, SPP_UUID16)
    if found:
        log(f"SDP channels: {found}")
    return found


def open_rfcomm(address: str, hint: int = 0, use_cache: bool = True) -> Link | None:
    cache = load_cache()
    if not is_connected(address):
        log(f"connecting {address} for audio first")
        run_bt("connect", address, timeout=15)
        time.sleep(0.8)

    advertised = discover_rfcomm(address)
    ordered: list[int] = []
    for channel in [hint, cache.get(address), *advertised]:
        if channel and int(channel) not in ordered:
            ordered.append(int(channel))

    def attempt(channel: int, timeout: float) -> Link | None:
        sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        sock.settimeout(timeout)
        try:
            sock.connect((address, channel))
            sock.settimeout(1.0)
            log(f"RFCOMM channel {channel} accepted, probing")
            got = _probe(sock, b"")
            if got is not None:
                cache[address] = channel
                cache["last"] = address
                save_cache(cache)
                log(f"RACE over RFCOMM channel {channel}")
                return Link(address, sock, channel, got)
        except OSError as e:
            log(f"channel {channel}: {e}")
        try:
            sock.close()
        except OSError:
            pass
        return None

    # SDP knows the real channel. If it refuses, it is busy: another client
    # (Flycc) holds it, and falling back to a blind scan only pages the buds.
    for i, channel in enumerate(ordered):
        link = attempt(channel, 8.0 if i == 0 else 1.5)
        if link:
            return link
    if advertised:
        raise RuntimeError(BUSY_CHANNEL)

    for channel in range(1, 31):
        if channel in ordered:
            continue
        link = attempt(channel, 1.5)
        if link:
            return link
    return None


# -- daemon -------------------------------------------------------------------

class Daemon:
    def __init__(self, demo: bool, address: str = "", channel: int = 0,
                 notify: bool = True, osd: bool = True):
        self.demo = demo
        self.address = address
        self.channel = channel
        self.notify = notify
        self.osd_enabled = osd
        self.profiles = ProfileStore(
            CONFIG_DIR / ("demo-profiles.json" if demo else "profiles.json"))
        self.state = {
            "connected": False,
            "connecting": False,
            "device": "",
            "address": address,
            "transport": "demo" if demo else "rfcomm",
            "demo": demo,
            "battery": None,
            "noise": None,
            "preset": None,
            "group": None,
            "options": {},
            "chip": "",
            "firmware": "",
            "modelName": "",
            "customSlots": [],
            "eq": [dict(b) for b in FLAT_BANDS],
            "master": 0.0,
            "eqBase": "",
            "eqFitError": "",
            "eqRejected": False,
            "audioPlaying": False,
            "codec": "",
            "rssi": None,
            "curveHz": [],
            "curveDb": [],
            "curveBaseDb": [],
            "profileNames": [],
            "activeProfile": "",
            "profileAuto": True,
            "profileStatus": "",
            "exportJson": "",
            "exportPath": "",
            "backupPath": "",
            "backupBusy": False,
            "diagnosticsPath": "",
            "error": "",
            "errorKind": "",
        }
        self.devices: list[dict] = []
        self.link: Link | None = None
        self._want = False
        self._quit = False
        self._wake = threading.Event()
        self._state_lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self._monitor: threading.Thread | None = None
        self._audio_thread: threading.Thread | None = None
        # NVKEY reads are serial: the answer does not name its key, so only
        # one request may be in flight. The reader fills `_nvkey_pending`.
        self._nvkey_lock = threading.Lock()
        self._nvkey_cond = threading.Condition()
        self._nvkey_pending: dict | None = None
        # Factory/slot curves and the previous fit, cached per chip+firmware.
        self._stock_signature = ""
        self._identity_done = threading.Event()
        self._stock_cache: dict[int, stock_tuning.StockCurve | None] = {}
        self._warm_fit: dict[int, list[airoha_peq.Band]] = {}
        self._last_user_bands = [dict(b) for b in FLAT_BANDS]
        self._custom_dirty = False
        self._audio_playing = False
        self._resend_timer: threading.Timer | None = None
        # Profile persistence is debounced: dragging a slider sends dozens of
        # state frames and each one must not rewrite profiles.json.
        self._remember_timer: threading.Timer | None = None
        self._applying_profile = False
        self._pending_snapshot: dict | None = None
        self._low_marks: dict[str, int] = {}
        self._metrics_lock = threading.Lock()
        self._metrics_at = 0.0
        self._backup_busy = False
        # Slider curves are coalesced while one is fitting: the newest one is
        # kept and the stale fit is aborted, so a released knob is not stuck
        # behind an intermediate frame.
        self._commands: queue.Queue = queue.Queue()
        self._eq_lock = threading.Lock()
        self._eq_newest: dict | None = None
        self._eq_read_order = 0
        self._cmd_order = 0
        self._handled_order = 0

    # -- state -------------------------------------------------------------

    def publish(self, **changes) -> None:
        with self._state_lock:
            next_state = dict(self.state)
            next_state.update(changes)
            self.state = next_state
        emit(event="state", **next_state)

    def set_error(self, message: str) -> None:
        log(message)
        self.publish(error=message, errorKind="")

    # -- profiles ----------------------------------------------------------

    def _snapshot(self) -> dict:
        group = self.state.get("group")
        options = self.state.get("options") or {}
        return normalize_profile({
            "base": {
                "group": group if isinstance(group, int) else -1,
                "label": self._base_label(group),
            },
            "gains": self._last_user_bands,
            "noise": self.state.get("noise") or "",
            "options": {k: options.get(k) for k in PROFILE_OPTION_KEYS
                        if options.get(k) is not None},
            "master": self.state.get("master") or 0.0,
        })

    def _refresh_profile_state(self, **extra) -> None:
        address = str(self.state.get("address") or self.address or "")
        if not address:
            self.publish(**extra)
            return
        info = self.profiles.state(address)
        self.publish(**info, **extra)

    def _remember(self, immediate: bool = False) -> None:
        """Persist the current state for this device, debounced."""
        if self.demo or self._applying_profile or not self.state.get("connected"):
            return
        if immediate:
            self._remember_now()
            return
        if self._remember_timer:
            self._remember_timer.cancel()
        timer = threading.Timer(0.8, self._remember_now)
        timer.daemon = True
        self._remember_timer = timer
        timer.start()

    def _remember_now(self) -> None:
        if self._remember_timer:
            self._remember_timer.cancel()
            self._remember_timer = None
        if self.demo or self._applying_profile or not self.state.get("connected"):
            return
        address = str(self.state.get("address") or self.address or "")
        if not address:
            return
        try:
            self.profiles.remember(address, self.state.get("device") or "",
                                   self._snapshot())
            self._refresh_profile_state()
        except (OSError, ValueError) as exc:
            log(f"profile save: {exc}")

    def _apply_snapshot(self, snapshot: dict) -> None:
        snapshot = normalize_profile(snapshot)
        if not self.state.get("connected"):
            self._pending_snapshot = snapshot
            return
        self._applying_profile = True
        try:
            base = snapshot.get("base") or {}
            group = base.get("group", -1)
            current = self.state.get("group")
            if isinstance(group, int) and group >= 0 and group != current:
                label = self._base_label(group)
                if self.demo:
                    self.publish(preset=group if group < 5 else None,
                                 group=group, eqBase=label)
                else:
                    frame = (race.build_set_eq(group) if group < 5
                             else race.build_select_eq(group))
                    self._send(frame, preset=group if group < 5 else None,
                               group=group, eqBase=label)
                    # Let the buds load the base's stored curve before layering
                    # the live curve on top.
                    time.sleep(0.45)
            bands = snapshot.get("gains") or []
            has_gains = any(abs(float(b.get("gain", 0.0))) > 0.001 for b in bands)
            readable = (isinstance(group, int) and group >= 0
                        and self._ensure_stock(group) is not None)
            # Noise and the other settings first, the fragile realtime curve
            # last: some setting writes make the buds reload their own EQ.
            noise = snapshot.get("noise") or ""
            if noise and noise != self.state.get("noise"):
                self.set_noise(noise)
            options = snapshot.get("options") or {}
            for key, value in options.items():
                setting = PROFILE_SETTING_BY_KEY.get(key)
                if setting is not None and setting not in (race.SETTING_NOISE,
                                                           race.SETTING_EQ):
                    self.set_option(setting, int(value))
            if has_gains or readable or self.demo:
                # With a readable base, zero user bands still layer the base
                # curve, so this is also how a flat profile restores the buds.
                self.set_eq(bands, 0.0)
            else:
                # Never send a flat realtime curve when the factory tuning is
                # unknown: that would erase the buds' own preset.
                self._last_user_bands = [dict(b) for b in FLAT_BANDS]
                self._custom_dirty = False
                self._publish_curve(None, [])
            log("profile applied")
        except (OSError, ValueError, TypeError) as exc:
            self.set_error(f"profile: {exc}")
        finally:
            self._applying_profile = False

    def _maybe_apply_profile(self) -> None:
        if self.demo or not self.state.get("connected"):
            return
        self._identity_done.wait(4.5)
        address = str(self.state.get("address") or self.address or "")
        if not address:
            return
        info = self.profiles.state(address)
        pending = self._pending_snapshot
        self._pending_snapshot = None
        auto = info.get("profileAuto", True)
        snapshot = pending
        if snapshot is None and auto:
            snapshot = self.profiles.last(address)
        self._refresh_profile_state()
        # An explicit load always wins, even when auto-apply is off.
        if snapshot is not None and (pending is not None or auto):
            log(f"auto-applying profile for {address}"
                if pending is None else f"applying pending profile for {address}")
            self._apply_snapshot(snapshot)

    def _publish_curve(self, base, user: list[airoha_peq.Band] | None = None) -> None:
        user = list(user or [])
        try:
            combined = stock_tuning.response_db(user, CURVE_HZ)
            base_db = base.response_db(CURVE_HZ) if base is not None else []
            if base_db:
                combined = [a + b for a, b in zip(base_db, combined)]
            ref = [v for f, v in zip(CURVE_HZ, combined) if 100.0 <= f <= 10000.0]
            offset = sum(ref) / len(ref) if ref else 0.0
            self.publish(
                curveHz=[round(f, 1) for f in CURVE_HZ],
                curveDb=[round(v - offset, 2) for v in combined],
                curveBaseDb=([round(v - offset, 2) for v in base_db]
                             if base_db else []),
            )
        except (ValueError, TypeError) as exc:
            log(f"curve: {exc}")

    # -- notifications / OSD ----------------------------------------------

    def _notify(self, headline: str, body: str, urgency: str = "normal",
                replace_id: int | None = None) -> None:
        if not self.notify:
            return
        cmd = ["omarchy", "notification", "send", "--app-name", "FlyEQ",
               "-u", urgency]
        if replace_id is not None:
            cmd += ["-r", str(replace_id)]
        cmd += [headline, body]
        # Clicking the notification opens the same card the bar widget shows;
        # notifications are a nudge, not a second control path.
        cmd += ["--exec", "omarchy-shell", "iker.flyeq", "toggle"]
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            try:
                subprocess.Popen(["notify-send", "-a", "FlyEQ", headline, body],
                                 stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError:
                pass

    def _osd(self, message: str) -> None:
        if not self.osd_enabled or self.demo:
            return
        try:
            subprocess.Popen(
                ["omarchy", "osd", "-i", "󱡏", "-m", message, "-d", "1400"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
        except OSError:
            pass

    def _check_battery(self, battery: dict) -> None:
        if self.demo or not battery:
            return
        for side in ("left", "right"):
            try:
                level = int(battery.get(side))
            except (TypeError, ValueError):
                continue
            charging = bool(battery.get(f"{side}Charging"))
            if charging:
                self._low_marks.pop(side, None)
                continue
            mark = self._low_marks.get(side, 100)
            if level <= 10 and mark > 10:
                self._low_marks[side] = 10
                label = "Left" if side == "left" else "Right"
                self._notify("FlyEQ · low battery",
                             f"{label} earbud at {level}%", "critical",
                             NOTIFY_ID_BATTERY[side])
            elif level <= 20 and mark > 20:
                self._low_marks[side] = 20
                label = "Left" if side == "left" else "Right"
                self._notify("FlyEQ · battery",
                             f"{label} earbud at {level}%", "normal",
                             NOTIFY_ID_BATTERY[side])
            elif level > 28 and mark <= 20:
                self._low_marks.pop(side, None)

    def _read_metrics(self) -> None:
        if self.demo or not self.state.get("connected"):
            return
        now = time.monotonic()
        with self._metrics_lock:
            if now - self._metrics_at < 4.0:
                return
            self._metrics_at = now
        address = str(self.state.get("address") or self.address or "")
        codec = ""
        try:
            # The codec lives on the PipeWire sink, not on the card.
            p = subprocess.run(["pactl", "list", "sinks"], capture_output=True,
                               text=True, timeout=2.0, check=False)
            wanted = "bluez_output." + address.replace(":", "_").lower()
            if address:
                for part in (p.stdout or "").split("\n\n"):
                    if wanted not in part.lower():
                        continue
                    m = re.search(r'api\.bluez5\.codec\s*=\s*"([^"]+)"', part)
                    if m:
                        codec = m.group(1).upper()
                        break
        except (OSError, subprocess.TimeoutExpired):
            pass
        rssi = None
        info = run_bt("info", address, timeout=2.0) if address else ""
        m = re.search(r"RSSI:\s*(-?\d+)", info)
        if m:
            rssi = int(m.group(1))
        if codec != self.state.get("codec") or rssi != self.state.get("rssi"):
            self.publish(codec=codec, rssi=rssi)

    # -- read-only device identity / factory curves -----------------------

    def read_nvkey(self, key: int, timeout: float = 2.5) -> bytes | None:
        """One NVKEY read, serialised because the answer does not carry the key."""
        if not self.link:
            return None
        request = {"key": key, "data": None}
        with self._nvkey_lock:
            with self._nvkey_cond:
                self._nvkey_pending = request
            try:
                self.link.send(race.request_nvkey(key))
            except (OSError, ValueError) as e:
                with self._nvkey_cond:
                    if self._nvkey_pending is request:
                        self._nvkey_pending = None
                log(f"NVKEY 0x{key:04X}: {e}")
                return None
            deadline = time.monotonic() + timeout
            with self._nvkey_cond:
                while request["data"] is None:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    self._nvkey_cond.wait(left)
                if self._nvkey_pending is request:
                    self._nvkey_pending = None
                return request["data"]

    @staticmethod
    def _text(data: bytes | None) -> str:
        if not data:
            return ""
        raw = data.split(b"\x00", 1)[0].strip(b"\xff")
        try:
            return raw.decode("utf-8", "replace").strip()
        except Exception:
            return ""

    def _load_identity(self) -> None:
        """Chip, firmware and the buds' own name; read once per connection."""
        if self.demo:
            self._identity_done.set()
            return
        self._identity_done.clear()
        try:
            chip = self._text(self.read_nvkey(NVKEY_CHIP))
            firmware = self._text(self.read_nvkey(NVKEY_FIRMWARE))
            model = self._text(self.read_nvkey(NVKEY_NAME_USER)) \
                or self._text(self.read_nvkey(NVKEY_NAME_DEFAULT))
        except Exception as e:  # a dead link must not kill the connect path
            log(f"identity: {e}")
            self._identity_done.set()
            return
        signature = f"{chip}|{firmware}"
        if signature != self._stock_signature:
            self._stock_signature = signature
            self._stock_cache.clear()
            self._warm_fit.clear()
        if chip or firmware or model:
            self.publish(chip=chip, firmware=firmware, modelName=model)
        log(f"identity: {chip or '?'} {firmware or '?'} {model or ''}".rstrip())
        try:
            slots = stock_tuning.custom_slots(
                self.read_nvkey(stock_tuning.GROUP_LIST_NVKEY))
        except Exception as e:
            log(f"custom slots: {e}")
            slots = []
        self.publish(customSlots=slots)
        if slots:
            log(f"custom slots present: {', '.join(str(s + 1) for s in slots)}")
        self._refresh_profile_state()
        base = self._ensure_stock(self.state.get("group", -1))
        self._publish_curve(base, [])
        self._identity_done.set()

    def save_diagnostics(self) -> None:
        """Write the current state, environment and the recent log to a file."""
        names = [self.state.get("device") or "", self.state.get("modelName") or ""]
        payload = {
            "savedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "redacted": True,
            "state": redact_obj(self.state, names),
            "stockSignature": redact_text(self._stock_signature, names),
            "customSlots": self.state.get("customSlots") or [],
            "log": redact_obj(list(_log_lines), names),
        }
        try:
            out_dir = CACHE_DIR
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / time.strftime("diagnostics-%Y%m%d-%H%M%S.json")
            write_json_atomic(path, payload)
        except OSError as e:
            self.set_error(f"diagnostics: {e}")
            return
        log(f"diagnostics written to {path}")
        self.publish(diagnosticsPath=str(path))

    def _chip_verified(self) -> bool:
        return self.state.get("chip", "").startswith("AB157")

    def _ensure_stock(self, group: int) -> stock_tuning.StockCurve | None:
        """Read the factory curve (0-4) or custom slot curve (5+) once."""
        if not self._chip_verified() or group is None or group < 0:
            return None
        if group in self._stock_cache:
            return self._stock_cache[group]
        key = (stock_tuning.STOCK_NVKEY_BASE + group if group < 5
               else stock_tuning.SLOT_COEF_BASE + (group - 5))
        data = self.read_nvkey(key)
        curve = stock_tuning.StockCurve.from_nvkey(data) if data else None
        if curve is None:
            log(f"factory curve 0x{key:04X} not readable, using the user curve only")
        self._stock_cache[group] = curve
        return curve

    def _base_label(self, group: int | None) -> str:
        if group is None:
            return ""
        if 0 <= group < 5:
            return race.EQ_VALUES.get(group, "")
        if 5 <= group < 5 + stock_tuning.SLOT_COUNT:
            return f"custom-{group - 4}"
        return ""

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        emit(event="hello", demo=self.demo, version=VERSION)
        if self.demo:
            self._demo_up()
        elif self.address:
            self._want = True
        self.publish()
        self._monitor = threading.Thread(target=self._supervise, name="monitor", daemon=True)
        self._monitor.start()
        if not self.demo:
            self._audio_thread = threading.Thread(target=self._audio_loop, name="audio", daemon=True)
            self._audio_thread.start()

    def stop(self) -> None:
        self._remember_now()
        self._quit = True
        self._want = False
        self._wake.set()
        if self.link:
            self.link.close()

    def _supervise(self) -> None:
        while not self._quit:
            if self._want and self.link is None and not self.demo:
                self._attempt()
            self._wake.wait(4.0)
            self._wake.clear()

    def _attempt(self) -> None:
        self.publish(connecting=True, error="", errorKind="")
        found = find_race_device(self.address)
        if not found:
            self.list_devices()
            self.publish(connecting=False,
                         error="No single Airoha device found. Pick one from the list below, or pair the earbuds first.",
                         errorKind="no-device")
            self._want = False
            return
        address, name = found
        try:
            link = open_rfcomm(address, self.channel)
        except RuntimeError as e:
            self.publish(connecting=False, error=str(e),
                         errorKind="busy-control")
            self._want = False
            return
        if link is None:
            self.publish(connecting=False, error=BUSY_CHANNEL,
                         errorKind="busy-control")
            self._want = False
            return
        self.link = link
        self.address = address
        self.publish(connected=True, connecting=False, device=name or address,
                     address=address, transport="rfcomm", error="", errorKind="",
                     **self.profiles.state(address))
        self._reader = threading.Thread(target=self._read_loop, args=(link,), name="reader", daemon=True)
        self._reader.start()
        # A fresh channel starts with device info + settings.
        try:
            link.send(race.request_info())
            time.sleep(0.15)
            link.send(race.request_settings())
        except (OSError, ValueError) as e:
            self.set_error(str(e))
        # Identity/factory curves are read in the background so connecting
        # stays fast; both are read-only commands.
        threading.Thread(target=self._load_identity, name="identity", daemon=True).start()
        threading.Thread(target=self._maybe_apply_profile, name="profile", daemon=True).start()

    def _read_loop(self, link: Link) -> None:
        sock = link.sock
        sock.settimeout(1.0)
        got: set[int] = set()
        while link.alive and not self._quit:
            try:
                data = sock.recv(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            log(f"RX {data.hex()}")
            for pkt in link.stream.feed(data):
                log(f"    {pkt.type_name} 0x{pkt.cmd_id:04X} {pkt.payload[:40].hex()}")
                battery = race.parse_battery(pkt)
                if battery:
                    self.publish(battery=battery)
                    self._check_battery(battery)
                settings = race.parse_settings(pkt)
                if settings:
                    got.add(pkt.cmd_id)
                    settings["eqBase"] = self._base_label(settings.get("group"))
                    self.publish(**settings)
                push = race.parse_status_push(pkt)
                if push:
                    self.publish(**push)
                if pkt.cmd_id == race.ID_NVKEY_READ:
                    data = race.parse_nvkey(pkt)
                    with self._nvkey_cond:
                        request = self._nvkey_pending
                        if request is not None:
                            request["data"] = data if data is not None else b""
                            self._nvkey_pending = None
                            self._nvkey_cond.notify_all()
                if pkt.cmd_id == race.ID_PEQ_REALTIME:
                    # Status 00 = applied. 01 = the DSP refused it, which is
                    # what the buds answer when no audio is playing.
                    ok = bool(pkt.payload) and pkt.payload[0] == 0
                    if not ok:
                        log("PEQ rejected by the earbuds (no audio playing?)")
                    self.publish(eqRejected=not ok)
        if self.link is link:
            self._remember_now()
            self.link = None
        link.close()
        if self._want and not self._quit:
            self.publish(connected=False, connecting=False,
                         error="Connection lost. Reconnecting…", errorKind="")
        else:
            self.publish(connected=False, connecting=False, error="", errorKind="")

    # -- commands ----------------------------------------------------------

    def connect(self, address: str = "") -> None:
        if self.demo:
            self.publish(profileStatus="Demo mode does not use Bluetooth")
            return
        if address and address.upper() != (self.address or "").upper():
            # Switching device means dropping the exclusive RACE channel
            # before the supervisor opens the new one.
            self.address = address
            if self.link:
                link, self.link = self.link, None
                link.close()
                self.publish(connected=False, connecting=True, error="",
                             errorKind="")
        self._want = True
        self._wake.set()

    def reconnect(self) -> None:
        if self.demo:
            self.publish(profileStatus="Demo mode does not reconnect")
            return
        if self.link:
            link, self.link = self.link, None
            link.close()
        self._want = True
        self.publish(connected=False, connecting=True, error="", errorKind="")
        self._wake.set()

    def disconnect(self) -> None:
        self._remember_now()
        self._want = False
        if self.link:
            link, self.link = self.link, None
            link.close()
        self.publish(connected=False, connecting=False, error="", errorKind="")

    def status(self) -> None:
        if self.demo:
            self.publish()
            return
        if not self.link:
            self.connect()
            return
        try:
            # 09 answers with the battery bytes; 0A with noise/preset/group.
            self.link.send(race.request_info())
            time.sleep(0.15)
            self.link.send(race.request_settings())
        except (OSError, ValueError) as e:
            self.set_error(str(e))

    def set_noise(self, mode: str) -> None:
        if mode not in race.NOISE_BY_NAME:
            self.set_error(f"unknown noise mode {mode!r}")
            return
        if not self._applying_profile:
            self._osd(NOISE_LABELS.get(mode, mode))
        if self.demo:
            self.publish(noise=mode)
            return
        self._send(race.build_set_noise(mode), noise=mode)
        self._remember()

    def _apply_eq(self, user: list[airoha_peq.Band], trim: float = 0.0,
                  cancel=None
                  ) -> tuple[list[airoha_peq.Band], float, object]:
        """Fit factory base + user bands; without a base, send the user bands."""
        group = self.state.get("group")
        if not self.demo and self.link:
            # The settings answer names the active factory preset / slot and
            # the identity thread verifies the chip and reads its curve. A
            # curve sent before either is known would erase the factory
            # tuning, so wait for the normal connect handshake (usually
            # <150 ms, hard cap here).
            if group is None:
                try:
                    self.link.send(race.request_settings())
                except (OSError, ValueError):
                    pass
                deadline = time.monotonic() + 1.0
                while group is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                    group = self.state.get("group")
            if not self._identity_done.is_set():
                self._identity_done.wait(4.0)
            if group is None:
                group = self.state.get("group")
        base = self._ensure_stock(group) if group is not None else None
        warm = self._warm_fit.get(group)
        if base is not None:
            fitted = stock_tuning.tuned(base, user, warm_start=warm,
                                        cancel=cancel)
            target = stock_tuning.target_db(base, user)
            master = stock_tuning.level_matched_master(fitted, target)
        else:
            fitted = list(user[:airoha_peq.MAX_BANDS]) or [
                airoha_peq.Band(hz=b["hz"], gain_db=0.0, q=b["q"]) for b in FLAT_BANDS]
            master = 0.0
        if trim < 0:
            master = max(-12.0, master + trim)
        self._warm_fit[group] = fitted
        return fitted, master, base

    def set_preset(self, index: int) -> None:
        if index not in race.EQ_VALUES:
            self.set_error(f"unknown preset {index}")
            return
        # Keep the user's curve. The buds load the preset's own stored curve
        # when the base changes, so re-layer the live EQ on top after it.
        label = self._base_label(index)
        if self.demo:
            self.publish(preset=index, group=index, eq=self._last_user_bands,
                         eqBase=label, eqFitError="", eqRejected=False)
            self._publish_curve(None, [airoha_peq.Band(hz=b["hz"], gain_db=b["gain"],
                                                       q=b["q"])
                                       for b in self._last_user_bands])
            return
        self._send(race.build_set_eq(index), preset=index, group=index,
                   eq=self._last_user_bands, eqBase=label, eqFitError="",
                   eqRejected=False)
        self._reapply_curve_later()
        self._remember()

    def select_group(self, index: int) -> None:
        """Select a factory preset or a saved custom slot (0x0900)."""
        if not 0 <= index <= 4 + stock_tuning.SLOT_COUNT:
            self.set_error(f"unknown EQ group {index}")
            return
        label = self._base_label(index)
        if self.demo:
            self.publish(preset=index if index < 5 else None, group=index,
                         eq=self._last_user_bands, eqBase=label, eqFitError="",
                         eqRejected=False)
            self._publish_curve(None, [airoha_peq.Band(hz=b["hz"], gain_db=b["gain"],
                                                       q=b["q"])
                                       for b in self._last_user_bands])
            return
        self._send(race.build_select_eq(index),
                   preset=index if index < 5 else None, group=index,
                   eq=self._last_user_bands, eqBase=label, eqFitError="",
                   eqRejected=False)
        self._reapply_curve_later()
        self._remember()

    def _reapply_curve_later(self) -> None:
        if not any(abs(float(b.get("gain", 0.0))) > 0.001
                   for b in self._last_user_bands):
            base = self._ensure_stock(self.state.get("group", -1))
            self._publish_curve(base, [])
            return
        timer = threading.Timer(0.5, self._reapply_curve)
        timer.daemon = True
        timer.start()

    def _reapply_curve(self) -> None:
        if self._quit or not self.link or not self.state.get("connected"):
            return
        self.set_eq(self._last_user_bands, 0.0)

    def set_eq(self, bands: list[dict], master: float = 0.0,
               seq: int = 0, rev: int | None = None) -> None:
        clean = _bands_on_grid(bands[: airoha_peq.MAX_BANDS])
        self._last_user_bands = clean
        self._custom_dirty = any(abs(b["gain"]) > 0.001 for b in clean)
        if self.demo:
            self.publish(eq=clean, master=master, eqSeq=seq,
                         eqBase=self._base_label(self.state.get("group")),
                         eqFitError="", eqRejected=False)
            self._publish_curve(None, [airoha_peq.Band(
                hz=b["hz"], gain_db=b["gain"], q=b["q"]) for b in clean])
            return
        # Only a newer curve cancels this fit; a status or settings read that
        # happens to arrive meanwhile must not drop the user's frame.
        cancel = (lambda: self._eq_read_order > rev) if rev is not None else None
        try:
            parsed = [airoha_peq.Band(hz=b["hz"], gain_db=b["gain"], q=b["q"]) for b in clean]
            fitted, matched, base = self._apply_eq(parsed, min(0.0, master),
                                                   cancel=cancel)
            if cancel is not None and cancel():
                # A newer curve is already waiting. Do not spend the rest of
                # the work (or a frame) on this stale one, but echo its
                # sequence so the card releases the gate and sends the newest
                # curve now instead of after the timeout.
                self.publish(eqSeq=seq)
                return
            airoha_peq.validate(fitted, matched)
            frame = race.build_peq_realtime(airoha_peq, fitted, matched)
        except ValueError as e:
            self.set_error(str(e))
            return
        fit_error = ""
        if self._chip_verified() and self._ensure_stock(self.state.get("group", -1)) is None:
            fit_error = "factory-curve-unreadable"
        self._publish_curve(base, parsed)
        self._send(frame)
        # Echo the sequence only once the fit is done and the frame is on the
        # wire. Publishing it before the fit made the card believe every move
        # was acknowledged at once, so a drag queued every intermediate curve
        # and the helper replayed them after the mouse was released.
        self.publish(eq=clean, master=matched, eqSeq=seq,
                     eqBase=self._base_label(self.state.get("group")),
                     eqFitError=fit_error, eqRejected=False)
        self._remember()

    def set_option(self, setting: int, value: int) -> None:
        if setting not in race.APPROVED_SETTINGS:
            self.set_error(f"setting 0x{setting:02X} is not approved")
            return
        if value not in race.APPROVED_SETTINGS[setting]:
            self.set_error(f"value {value} not allowed for setting 0x{setting:02X}")
            return
        key = OPTION_NAMES.get(setting)
        changes = {}
        if key:
            options = dict(self.state.get("options") or {})
            options[key] = value
            changes["options"] = options
        if self.demo:
            self.publish(**changes)
            return
        self._send(race.build_set(setting, value), **changes)
        self._remember()

    def _send(self, frame: bytes, **optimistic) -> None:
        if not self.link:
            self.set_error("Not connected.")
            return
        if optimistic:
            self.publish(**optimistic)
        try:
            self.link.send(frame)
            if optimistic:
                # Flycc answers every set; refresh settings so the UI shows
                # what the buds actually accepted.
                timer = threading.Timer(0.25, self.status)
                timer.daemon = True
                timer.start()
        except (OSError, ValueError) as e:
            self.set_error(str(e))

    # -- audio stream watch ------------------------------------------------

    def _audio_playing_now(self) -> bool:
        """True when PipeWire is actually streaming to these earbuds."""
        try:
            p = subprocess.run(["pactl", "list", "sinks"], capture_output=True,
                               text=True, timeout=2.0, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return False
        address = str(self.state.get("address") or self.address or "").replace(":", "_").lower()
        for block in (p.stdout or "").split("\n\n"):
            if "bluez_output" not in block:
                continue
            if address and address not in block.replace(":", "_").lower():
                continue
            if "State: RUNNING" in block:
                return True
        return False

    def _audio_loop(self) -> None:
        while not self._quit:
            playing = self._audio_playing_now()
            if playing != self._audio_playing:
                self._audio_playing = playing
                self.publish(audioPlaying=playing)
                if playing:
                    self._schedule_resend()
            self._read_metrics()
            time.sleep(2.0)

    def _schedule_resend(self) -> None:
        """The buds load their stored EQ when a stream starts; re-send ours."""
        if not (self._custom_dirty or self.state.get("eqRejected")):
            return
        if self._resend_timer:
            self._resend_timer.cancel()
        timer = threading.Timer(1.5, self._resend_live)
        timer.daemon = True
        self._resend_timer = timer
        timer.start()

    def _resend_live(self, attempt: int = 0) -> None:
        if self._quit or not self.link or not self.state.get("connected"):
            return
        log("audio stream started, re-sending the live EQ")
        self.set_eq(self._last_user_bands, 0.0)
        if attempt < 3:
            timer = threading.Timer(1.5, self._resend_check, args=(attempt + 1,))
            timer.daemon = True
            timer.start()

    def _resend_check(self, attempt: int) -> None:
        """Retry while the buds still answer 01 (DSP not ready yet)."""
        if not self._audio_playing or not self.state.get("eqRejected"):
            return
        if self._quit or not self.link or not self.state.get("connected"):
            return
        log(f"live EQ not accepted yet, retry {attempt}")
        self._resend_live(attempt)

    def list_devices(self) -> None:
        items = []
        for dev in paired_devices():
            info = device_info(dev["address"])
            items.append({
                "address": dev["address"],
                "name": dev["name"],
                "spp": SPP_UUID in info.lower() or "serial port" in info.lower(),
                "connected": "Connected: yes" in info,
            })
        self.devices = items
        emit(event="devices", items=items)

    # -- profiles / sharing / backup --------------------------------------

    def _profile_address(self) -> str:
        return str(self.state.get("address") or self.address or "")

    def save_profile(self, name: str) -> None:
        address = self._profile_address()
        if not address:
            self.set_error("Connect to the earbuds first.")
            return
        try:
            saved = self.profiles.save(address, name, self._snapshot())
        except (OSError, ValueError) as exc:
            self.set_error(f"profile: {exc}")
            return
        self._refresh_profile_state(profileStatus=f"Saved “{saved}”")
        log(f"profile saved: {saved}")

    def load_profile(self, name: str) -> None:
        address = self._profile_address()
        if not address:
            self.set_error("Connect to the earbuds first.")
            return
        snapshot = self.profiles.load(address, name)
        if snapshot is None:
            self.set_error(f"Profile “{name}” was not found.")
            return
        self._apply_snapshot(snapshot)
        self._remember_now()
        self._refresh_profile_state(profileStatus=f"Loaded “{name}”")

    def delete_profile(self, name: str) -> None:
        address = self._profile_address()
        if not address:
            self.set_error("Connect to the earbuds first.")
            return
        if not self.profiles.delete(address, name):
            self.set_error(f"Profile “{name}” was not found.")
            return
        self._refresh_profile_state(profileStatus=f"Deleted “{name}”")

    def set_profile_auto(self, enabled: bool) -> None:
        address = self._profile_address()
        if not address:
            self.set_error("Connect to the earbuds first.")
            return
        self.profiles.set_auto(address, enabled)
        self._refresh_profile_state(
            profileStatus="Will re-apply on connect" if enabled else "Auto-apply off")

    def export_profile(self, name: str = "") -> None:
        address = self._profile_address()
        if not address:
            self.set_error("Connect to the earbuds first.")
            return
        snapshot = self._snapshot()
        label = name
        if name:
            stored = self.profiles.get(address, name)
            if stored is None:
                self.set_error(f"Profile “{name}” was not found.")
                return
            snapshot = stored
        else:
            label = self.state.get("activeProfile") or "current"
        code = encode_share(snapshot, label)
        try:
            EXPORT_DIR.mkdir(parents=True, exist_ok=True)
            path = EXPORT_DIR / f"{_slug(label)}-{time.strftime('%Y%m%d-%H%M%S')}.txt"
            path.write_text(code + "\n", encoding="utf-8")
        except OSError as exc:
            self.set_error(f"export: {exc}")
            return
        copied = self._copy_clipboard(code)
        self.publish(exportJson=code, exportPath=str(path),
                     profileStatus="Share code copied" if copied else "Share code exported")
        log(f"profile exported: {path}")

    def import_profile(self, text: str = "", name: str = "") -> None:
        address = self._profile_address()
        if not address:
            self.set_error("Connect to the earbuds first.")
            return
        if not text:
            text = self._paste_clipboard()
            if not text:
                self.set_error("The clipboard is empty.")
                return
        try:
            imported, snapshot = decode_share(text)
        except ValueError as exc:
            self.set_error(str(exc))
            return
        label = name or imported
        try:
            saved = self.profiles.save(address, label, snapshot)
        except (OSError, ValueError) as exc:
            self.set_error(f"import: {exc}")
            return
        self._apply_snapshot(snapshot)
        self._remember_now()
        self._refresh_profile_state(
            profileStatus=f"Imported “{saved}”", exportJson="")
        log(f"profile imported: {saved}")

    def copy_profile(self) -> None:
        address = self._profile_address()
        if not address:
            self.set_error("Connect to the earbuds first.")
            return
        label = self.state.get("activeProfile") or "current"
        code = encode_share(self._snapshot(), label)
        copied = self._copy_clipboard(code)
        self.publish(exportJson=code, exportPath="",
                     profileStatus="Share code copied" if copied
                     else "Could not copy; export a file instead")

    def paste_profile(self) -> None:
        self.import_profile()

    @staticmethod
    def _copy_clipboard(text: str) -> bool:
        try:
            p = subprocess.run(["wl-copy"], input=text, text=True, timeout=4.0,
                               check=False)
            return p.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    @staticmethod
    def _paste_clipboard() -> str:
        try:
            p = subprocess.run(["wl-paste", "--no-newline"], capture_output=True,
                               text=True, timeout=4.0, check=False)
            return (p.stdout or "").strip() if p.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            return ""

    def backup_device(self) -> None:
        if self.demo:
            self.publish(profileStatus="Device backups need real earbuds")
            return
        if not self.state.get("connected"):
            self.set_error("Connect to the earbuds first.")
            return
        if self._backup_busy:
            self.set_error("A backup is already running.")
            return
        self._backup_busy = True
        try:
            self.publish(profileStatus="Reading device data…", backupPath="",
                         backupBusy=True)
            address = self._profile_address()
            keys = [NVKEY_CHIP, NVKEY_FIRMWARE, NVKEY_NAME_DEFAULT, NVKEY_NAME_USER,
                    stock_tuning.GROUP_LIST_NVKEY]
            keys += [stock_tuning.STOCK_NVKEY_BASE + i for i in range(5)]
            keys += [stock_tuning.SLOT_COEF_BASE + i
                     for i in range(stock_tuning.SLOT_COUNT)]
            values = {}
            for key in keys:
                data = self.read_nvkey(key)
                values[f"0x{key:04X}"] = data.hex() if data is not None else None
            payload = {
                "format": "flyeq-backup",
                "version": 1,
                "savedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "address": address,
                "device": self.state.get("device") or "",
                "chip": self.state.get("chip") or "",
                "firmware": self.state.get("firmware") or "",
                "settings": self._snapshot(),
                "options": self.state.get("options") or {},
                "nvkeys": values,
                "readOnly": True,
            }
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            path = BACKUP_DIR / (
                f"{_slug(self.state.get('modelName') or 'earbuds')}-"
                f"{time.strftime('%Y%m%d-%H%M%S')}.json")
            write_json_atomic(path, payload)
        except OSError as exc:
            self.set_error(f"backup: {exc}")
            return
        finally:
            self._backup_busy = False
            self.publish(backupBusy=False)
        self.publish(backupPath=str(path), profileStatus="Read-only backup saved")
        log(f"backup written: {path}")

    # -- demo --------------------------------------------------------------

    def _demo_up(self) -> None:
        if not self.profiles.names("DEMO"):
            for label, gains in (
                ("Music", [3.0, 2.0, 0.0, -1.0, 0.0, 0.0, 1.0, 1.5, 0.0, -1.0]),
                ("Podcast", [-2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 2.0, 1.0, 0.0, -2.0]),
                ("Commute", [4.0, 2.0, -1.0, -2.0, 0.0, 1.0, 0.0, -1.0, -2.0, -2.0]),
            ):
                bands = [{"hz": FLAT_BANDS[i]["hz"], "gain": gains[i], "q": 2.0}
                         for i in range(10)]
                self.profiles.save("DEMO", label, {
                    "base": {"group": 3}, "gains": bands, "noise": "anc",
                    "options": {"ancFilter": 2, "wind": 1, "windSensitivity": 1},
                })
            self.profiles.set_active("DEMO", "Music")
        self.publish(connected=True, connecting=False, device="FlyEQ Demo Buds",
                     address="DEMO", transport="demo",
                     battery={"left": 86, "right": 82, "case": 74,
                              "leftCharging": False, "rightCharging": False,
                              "caseCharging": False, "lidOpen": False},
                     noise="anc", preset=3, group=3,
                     chip="AB1571AM_Earbuds", firmware="V310.1.705.59",
                     modelName="FlyEQ Demo Buds",
                     options={"wear": 1, "voice": 0, "ancFilter": 1, "gaming": 0,
                              "wind": 1, "pressLeft": 75, "pressRight": 75,
                              "pressTiming": 32, "headTracking": 1,
                              "windSensitivity": 1, "endCall": 0, "conversation": 2},
                     eqBase="hifi", customSlots=[0, 1],
                     **self.profiles.state("DEMO"),
                     profileStatus="Demo profiles")
        snapshot = self.profiles.last("DEMO")
        active = self.profiles.state("DEMO").get("activeProfile") or ""
        if active:
            snapshot = self.profiles.load("DEMO", active) or snapshot
        if snapshot is not None:
            group = (snapshot.get("base") or {}).get("group")
            if isinstance(group, int) and group >= 0:
                self.publish(preset=group if group < 5 else None, group=group,
                             eqBase=self._base_label(group))
            options = dict(self.state.get("options") or {})
            options.update(snapshot.get("options") or {})
            self.publish(options=options)
            if snapshot.get("noise"):
                self.publish(noise=snapshot["noise"])
            self.set_eq(snapshot.get("gains") or [], 0.0)
        else:
            self._publish_curve(None, [])

    # -- stdin loop --------------------------------------------------------

    def handle(self, cmd: dict) -> None:
        # A new command clears the previous failure; if this one fails too,
        # set_error publishes a fresh message.
        if self.state.get("error"):
            self.publish(error="")
        name = cmd.get("cmd")
        if name == "connect":
            self.connect(str(cmd.get("address") or ""))
        elif name == "disconnect":
            self.disconnect()
        elif name == "status":
            self.status()
        elif name == "devices":
            self.list_devices()
        elif name == "noise":
            self.set_noise(str(cmd.get("mode") or ""))
        elif name == "preset":
            try:
                self.set_preset(int(cmd.get("index")))
            except (TypeError, ValueError):
                self.set_error("preset needs an integer index")
        elif name == "group":
            try:
                self.select_group(int(cmd.get("index")))
            except (TypeError, ValueError):
                self.set_error("group needs an integer index")
        elif name == "option":
            try:
                self.set_option(int(cmd.get("setting")), int(cmd.get("value")))
            except (TypeError, ValueError):
                self.set_error("option needs integer setting and value")
        elif name == "identity":
            threading.Thread(target=self._load_identity, name="identity", daemon=True).start()
        elif name == "diagnostics":
            self.save_diagnostics()
        elif name == "reconnect":
            self.reconnect()
        elif name == "profile-list":
            self._refresh_profile_state()
        elif name == "profile-save":
            self.save_profile(str(cmd.get("name") or ""))
        elif name == "profile-load":
            self.load_profile(str(cmd.get("name") or ""))
        elif name == "profile-delete":
            self.delete_profile(str(cmd.get("name") or ""))
        elif name == "profile-auto":
            self.set_profile_auto(bool(cmd.get("enabled")))
        elif name == "profile-export":
            self.export_profile(str(cmd.get("name") or ""))
        elif name == "profile-import":
            self.import_profile(str(cmd.get("text") or ""),
                                str(cmd.get("name") or ""))
        elif name == "profile-copy":
            self.copy_profile()
        elif name == "profile-paste":
            self.paste_profile()
        elif name == "backup":
            threading.Thread(target=self.backup_device, name="backup",
                             daemon=True).start()
        elif name == "eq":
            bands = cmd.get("bands")
            if not isinstance(bands, list):
                self.set_error("eq needs a bands list")
                return
            try:
                master = clamp(float(cmd.get("master", 0.0) or 0.0), -12.0, 0.0)
            except (TypeError, ValueError):
                master = 0.0
            try:
                seq = int(cmd.get("seq") or 0)
            except (TypeError, ValueError):
                seq = 0
            self.set_eq(bands, master, seq, rev=cmd.get("__order"))
        elif name == "flat":
            self.set_eq(FLAT_BANDS)
        elif name == "quit":
            self.stop()
        else:
            self.set_error(f"unknown command {name!r}")

    def _read_commands(self) -> None:
        """Read stdin off the control thread so a newer curve can cancel a fit.

        Slider curves are held in a one-slot mailbox: while one is being
        fitted, every later one replaces the previous, which is what keeps a
        drag from replaying intermediate curves after the mouse is released.
        """
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
            except ValueError:
                with self._eq_lock:
                    self._cmd_order += 1
                    order = self._cmd_order
                self._commands.put({"cmd": "__bad-json", "__order": order})
                continue
            if not isinstance(cmd, dict):
                continue
            with self._eq_lock:
                self._cmd_order += 1
                cmd["__order"] = self._cmd_order
                if cmd.get("cmd") == "eq":
                    self._eq_newest = cmd
                    self._eq_read_order = cmd["__order"]
            if cmd.get("cmd") == "eq":
                # Wake the control loop even when it is idle.
                self._commands.put({"cmd": "__wake"})
            else:
                self._commands.put(cmd)

    def _take_curve(self) -> dict | None:
        with self._eq_lock:
            cmd = self._eq_newest
            self._eq_newest = None
        if cmd is None or int(cmd.get("__order") or 0) <= self._handled_order:
            return None
        return cmd

    def run(self) -> None:
        self.start()
        threading.Thread(target=self._read_commands, name="stdin",
                         daemon=True).start()
        while not self._quit:
            try:
                cmd = self._commands.get(timeout=0.2)
            except queue.Empty:
                cmd = None
            if cmd is not None and cmd.get("cmd") != "__wake":
                if cmd.get("cmd") == "__bad-json":
                    self.set_error("bad JSON")
                else:
                    self.handle(cmd)
                self._handled_order = max(self._handled_order,
                                          int(cmd.get("__order") or 0))
            if self._quit:
                break
            curve = self._take_curve()
            if curve is not None:
                self.handle(curve)
                self._handled_order = max(self._handled_order,
                                          int(curve.get("__order") or 0))
        self.stop()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="FlyEQ RACE daemon")
    p.add_argument("--demo", action="store_true", help="fake earbuds, no Bluetooth")
    p.add_argument("--address", default="", help="Bluetooth address of the earbuds")
    p.add_argument("--channel", type=int, default=0, help="RFCOMM channel (auto if omitted)")
    p.add_argument("--no-notify", action="store_true",
                   help="do not send low-battery notifications")
    p.add_argument("--no-osd", action="store_true",
                   help="do not show OSD messages for noise changes")
    args = p.parse_args(argv)
    Daemon(args.demo, args.address, args.channel,
           notify=not args.no_notify, osd=not args.no_osd).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
