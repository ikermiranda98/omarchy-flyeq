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
import collections
import errno
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import airoha_peq  # noqa: E402
import race  # noqa: E402
import sdp  # noqa: E402
import stock_tuning  # noqa: E402

VERSION = "0.1"
SPP_UUID = "00000000-0000-0000-0099-aabbccddeeff"
SPP_UUID16 = "00001101-0000-1000-8000-00805f9b34fb"
CACHE_FILE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "flyeq" / "rfcomm.json"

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


# -- BlueZ helpers ------------------------------------------------------------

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
        raise RuntimeError(
            "The Airoha control channel is busy. Close Flycc on the phone "
            "(or turn off its Bluetooth), then try again.")

    for channel in range(1, 31):
        if channel in ordered:
            continue
        link = attempt(channel, 1.5)
        if link:
            return link
    return None


# -- daemon -------------------------------------------------------------------

class Daemon:
    def __init__(self, demo: bool, address: str = "", channel: int = 0):
        self.demo = demo
        self.address = address
        self.channel = channel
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
            "diagnosticsPath": "",
            "error": "",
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

    # -- state -------------------------------------------------------------

    def publish(self, **changes) -> None:
        with self._state_lock:
            next_state = dict(self.state)
            next_state.update(changes)
            self.state = next_state
        emit(event="state", **next_state)

    def set_error(self, message: str) -> None:
        log(message)
        self.publish(error=message)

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
        self._identity_done.set()

    def save_diagnostics(self) -> None:
        """Write the current state, environment and the recent log to a file."""
        payload = {
            "savedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "state": self.state,
            "stockSignature": self._stock_signature,
            "customSlots": self.state.get("customSlots") or [],
            "log": list(_log_lines),
        }
        try:
            out_dir = os.path.join(os.path.expanduser("~"), ".cache", "flyeq")
            os.makedirs(out_dir, exist_ok=True)
            path = os.path.join(out_dir, time.strftime("diagnostics-%Y%m%d-%H%M%S.json"))
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, ensure_ascii=False)
        except OSError as e:
            self.set_error(f"diagnostics: {e}")
            return
        log(f"diagnostics written to {path}")
        self.publish(diagnosticsPath=path)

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
        self.publish(connecting=True, error="")
        found = find_race_device(self.address)
        if not found:
            self.list_devices()
            self.publish(connecting=False,
                         error="No single Airoha device found. Pick one from the list below, or pair the earbuds first.")
            self._want = False
            return
        address, name = found
        try:
            link = open_rfcomm(address, self.channel)
        except RuntimeError as e:
            self.publish(connecting=False, error=str(e))
            self._want = False
            return
        if link is None:
            self.publish(connecting=False,
                         error="Could not open the RACE channel. Close Flycc on the phone and try again.")
            self._want = False
            return
        self.link = link
        self.address = address
        self.publish(connected=True, connecting=False, device=name or address,
                     address=address, transport="rfcomm", error="")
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
            self.link = None
        link.close()
        if self._want and not self._quit:
            self.publish(connected=False, connecting=False,
                         error="Connection lost. Reconnecting…")
        else:
            self.publish(connected=False, connecting=False, error="")

    # -- commands ----------------------------------------------------------

    def connect(self, address: str = "") -> None:
        if address:
            self.address = address
        self._want = True
        self._wake.set()

    def disconnect(self) -> None:
        self._want = False
        if self.link:
            link, self.link = self.link, None
            link.close()
        self.publish(connected=False, connecting=False, error="")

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
        if self.demo:
            self.publish(noise=mode)
            return
        self._send(race.build_set_noise(mode), noise=mode)

    def _apply_eq(self, user: list[airoha_peq.Band], trim: float = 0.0
                  ) -> tuple[list[airoha_peq.Band], float]:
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
            fitted = stock_tuning.tuned(base, user, warm_start=warm)
            target = stock_tuning.target_db(base, user)
            master = stock_tuning.level_matched_master(fitted, target)
        else:
            fitted = list(user[:airoha_peq.MAX_BANDS]) or [
                airoha_peq.Band(hz=b["hz"], gain_db=0.0, q=b["q"]) for b in FLAT_BANDS]
            master = 0.0
        if trim < 0:
            master = max(-12.0, master + trim)
        self._warm_fit[group] = fitted
        return fitted, master

    def set_preset(self, index: int) -> None:
        if index not in race.EQ_VALUES:
            self.set_error(f"unknown preset {index}")
            return
        # A factory preset replaces the live custom curve, so the sliders go
        # back to flat and the buds load the preset's own stored curve.
        flat = [dict(b) for b in FLAT_BANDS]
        self._last_user_bands = flat
        self._custom_dirty = False
        label = self._base_label(index)
        if self.demo:
            self.publish(preset=index, group=index, eq=flat, master=0.0,
                         eqBase=label, eqFitError="", eqRejected=False)
            return
        self._send(race.build_set_eq(index), preset=index, group=index,
                   eq=flat, master=0.0, eqBase=label, eqFitError="",
                   eqRejected=False)

    def select_group(self, index: int) -> None:
        """Select a factory preset or a saved custom slot (0x0900)."""
        if not 0 <= index <= 4 + stock_tuning.SLOT_COUNT:
            self.set_error(f"unknown EQ group {index}")
            return
        flat = [dict(b) for b in FLAT_BANDS]
        self._last_user_bands = flat
        self._custom_dirty = False
        label = self._base_label(index)
        if self.demo:
            self.publish(preset=index if index < 5 else None, group=index,
                         eq=flat, master=0.0, eqBase=label, eqFitError="",
                         eqRejected=False)
            return
        self._send(race.build_select_eq(index),
                   preset=index if index < 5 else None, group=index,
                   eq=flat, master=0.0, eqBase=label, eqFitError="",
                   eqRejected=False)

    def set_eq(self, bands: list[dict], master: float = 0.0) -> None:
        clean = []
        for b in bands[: airoha_peq.MAX_BANDS]:
            clean.append({
                "hz": clamp(float(b.get("hz", 1000)), 20.0, 20000.0),
                "gain": clamp(float(b.get("gain", 0.0)), -12.0, 12.0),
                "q": clamp(float(b.get("q", 2.0)), 0.3, 10.0),
            })
        if not clean:
            clean = [dict(b) for b in FLAT_BANDS]
        self._last_user_bands = clean
        self._custom_dirty = any(abs(b["gain"]) > 0.001 for b in clean)
        if self.demo:
            self.publish(eq=clean, master=master, eqBase=self._base_label(self.state.get("group")),
                         eqFitError="", eqRejected=False)
            return
        try:
            parsed = [airoha_peq.Band(hz=b["hz"], gain_db=b["gain"], q=b["q"]) for b in clean]
            fitted, matched = self._apply_eq(parsed, min(0.0, master))
            airoha_peq.validate(fitted, matched)
            frame = race.build_peq_realtime(airoha_peq, fitted, matched)
        except ValueError as e:
            self.set_error(str(e))
            return
        fit_error = ""
        if self._chip_verified() and self._ensure_stock(self.state.get("group", -1)) is None:
            fit_error = "factory-curve-unreadable"
        self.publish(eq=clean, master=matched,
                     eqBase=self._base_label(self.state.get("group")),
                     eqFitError=fit_error, eqRejected=False)
        self._send(frame)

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

    # -- demo --------------------------------------------------------------

    def _demo_up(self) -> None:
        self.publish(connected=True, connecting=False, device="FlyEQ Demo Buds",
                     transport="demo", battery={"left": 86, "right": 82, "case": 74,
                                                "leftCharging": False, "rightCharging": False,
                                                "caseCharging": False, "lidOpen": False},
                     noise="anc", preset=3, group=3,
                     chip="AB1571AM_Earbuds", firmware="V310.1.705.59",
                     modelName="FlyEQ Demo Buds",
                     options={"wear": 1, "voice": 0, "ancFilter": 1, "gaming": 0,
                              "wind": 1, "pressLeft": 75, "pressRight": 75,
                              "pressTiming": 32, "headTracking": 1,
                              "windSensitivity": 1, "endCall": 0, "conversation": 2},
                     eqBase="hifi", customSlots=[0, 1])

    # -- stdin loop --------------------------------------------------------

    def handle(self, cmd: dict) -> None:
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
        elif name == "eq":
            bands = cmd.get("bands")
            if not isinstance(bands, list):
                self.set_error("eq needs a bands list")
                return
            self.set_eq(bands, clamp(float(cmd.get("master", 0.0)), -12.0, 0.0))
        elif name == "flat":
            self.set_eq(FLAT_BANDS)
        elif name == "quit":
            self.stop()
        else:
            self.set_error(f"unknown command {name!r}")

    def run(self) -> None:
        self.start()
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
            except ValueError:
                self.set_error("bad JSON")
                continue
            if isinstance(cmd, dict):
                self.handle(cmd)
            if self._quit:
                break
        self.stop()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="FlyEQ RACE daemon")
    p.add_argument("--demo", action="store_true", help="fake earbuds, no Bluetooth")
    p.add_argument("--address", default="", help="Bluetooth address of the earbuds")
    p.add_argument("--channel", type=int, default=0, help="RFCOMM channel (auto if omitted)")
    args = p.parse_args(argv)
    Daemon(args.demo, args.address, args.channel).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
