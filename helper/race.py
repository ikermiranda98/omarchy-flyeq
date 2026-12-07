"""RACE framing, settings and the outgoing allowlist for the FlyEQ bar widget.

This is a trimmed port of the read/set/EQ parts of FlyEQ's
`tools/parse_pklg.py` and `tools/race_cli.py`:
https://github.com/janhurn9400/FlyEQ  (GPL-3.0, see ../../LICENSE)

Only frames the upstream project approved and verified on real AB1571AM
earbuds are built here:

  * read device info / read settings
  * set noise control (0x09): off, anc, transparency, adaptive
  * set EQ preset (0x0A): the five factory presets
  * custom EQ live (0x0E03): realtime only, no NVKEY / flash writes

Every outgoing frame still passes check_outgoing(), mirroring
RaceKit/Sources/RaceKit/OutgoingGuard.swift. Nothing here writes flash.
"""

from __future__ import annotations

import struct

RACE_START = 0x05
CMD, RSP, CMD_NR, IND = 0x5A, 0x5B, 0x5C, 0x5D
RACE_TYPES = {CMD: "CMD", RSP: "RSP", CMD_NR: "CMD_NR", IND: "IND"}

ID_VENDOR = 0x2100
ID_NVKEY_READ = 0x0A00
ID_TARGETS = 0x0D00
ID_PEQ_REALTIME = 0x0E03
ID_EQ_SELECT = 0x0900

SUB_INFO, SUB_SETTINGS, SUB_STATUS, SUB_CHALLENGE, SUB_SET = 0x09, 0x0A, 0x0D, 0x0E, 0x0F

SETTING_NOISE = 0x09
SETTING_EQ = 0x0A
SETTING_WEAR = 0x01
SETTING_ANC_FILTER = 0x08
SETTING_GAMING = 0x0B
SETTING_WIND = 0x10
SETTING_PRESS_LEFT = 0x11
SETTING_PRESS_RIGHT = 0x12
SETTING_PRESS_TIMING = 0x13
SETTING_HEAD_TRACKING = 0x14
SETTING_WIND_SENSITIVITY = 0x16
SETTING_END_CALL = 0x1A
SETTING_CONVERSATION = 0x21
SETTINGS_IDX_NOISE = 9
SETTINGS_IDX_EQ = 10

NOISE_VALUES = {1: "off", 2: "anc", 3: "transparency", 4: "adaptive"}
NOISE_BY_NAME = {v: k for k, v in NOISE_VALUES.items()}
EQ_VALUES = {0: "sl", 1: "pure-voice", 2: "electric", 3: "hifi", 4: "ultra-bass"}
EQ_BY_NAME = {v: k for k, v in EQ_VALUES.items()}

ON_OFF = {0: "off", 1: "on"}
PRESS_SENSITIVITY = {v: f"{v} %" for v in range(50, 101, 5)}
PRESS_TIMING = {(good << 4) | weak: f"long {good}, speed {weak}"
                for good in range(3) for weak in range(3)}
APPROVED_SETTINGS = {
    SETTING_NOISE: NOISE_VALUES,
    SETTING_EQ: EQ_VALUES,
    0x01: ON_OFF, 0x08: {1: "Traffic", 2: "Indoor", 3: "Meditation"},
    0x0B: ON_OFF, 0x10: ON_OFF,
    0x14: {1: "off", 2: "tracked", 3: "fixed"}, 0x21: {1: "on", 2: "off (unconfirmed)"},
    0x11: PRESS_SENSITIVITY, 0x12: PRESS_SENSITIVITY, 0x13: PRESS_TIMING,
    0x16: {0: "low", 1: "medium", 2: "high"}, 0x1A: {0: "click", 1: "double click"},
}

# Realtime PEQ is approved (docs/protocol.md "Approved write commands"),
# custom slots / NVKEY writes are deliberately not implemented.
PEQ_REALTIME_APPROVED = True


class RacePacket:
    __slots__ = ("raw", "rtype", "length", "cmd_id", "payload")

    def __init__(self, raw: bytes, rtype: int, length: int, cmd_id: int, payload: bytes):
        self.raw, self.rtype, self.length = raw, rtype, length
        self.cmd_id, self.payload = cmd_id, payload

    @property
    def type_name(self) -> str:
        return RACE_TYPES.get(self.rtype, f"0x{self.rtype:02X}")

    def to_dict(self) -> dict:
        return {
            "type": self.type_name,
            "id": f"0x{self.cmd_id:04X}",
            "payload": self.payload.hex(),
        }


def encode(rtype: int, cmd_id: int, payload: bytes = b"") -> bytes:
    return bytes([RACE_START, rtype]) + struct.pack("<HH", 2 + len(payload), cmd_id) + bytes(payload)


def looks_like_race(b: bytes) -> bool:
    return (len(b) >= 6 and b[0] == RACE_START and b[1] in RACE_TYPES
            and struct.unpack_from("<H", b, 2)[0] >= 2)


def decode_race(raw: bytes) -> RacePacket:
    length = struct.unpack_from("<H", raw, 2)[0]
    return RacePacket(raw, raw[1], length, struct.unpack_from("<H", raw, 4)[0], raw[6:])


class RaceStream:
    """Reassembles RACE packets that span several reads, dropping junk."""

    def __init__(self) -> None:
        self.buf = bytearray()

    def reset(self) -> None:
        self.buf.clear()

    def feed(self, data: bytes) -> list[RacePacket]:
        out: list[RacePacket] = []
        if self.buf and looks_like_race(data):
            self.buf.clear()
        self.buf += data
        while self.buf:
            if self.buf[0] != RACE_START:
                nxt = self.buf.find(bytes([RACE_START]), 1)
                del self.buf[:nxt if nxt > 0 else len(self.buf)]
                continue
            if len(self.buf) < 6:
                break
            length = struct.unpack_from("<H", self.buf, 2)[0]
            if self.buf[1] not in RACE_TYPES or length < 2:
                del self.buf[:1]
                continue
            total = 4 + length
            if len(self.buf) < total:
                break
            out.append(decode_race(bytes(self.buf[:total])))
            del self.buf[:total]
        return out


# -- requests -----------------------------------------------------------------

def request_info(prj: int = 0x45) -> bytes:
    return encode(CMD, ID_VENDOR, bytes([SUB_INFO, 0x44, prj, 0x56, 0x49, 0x43, prj]))


def request_settings() -> bytes:
    return encode(CMD, ID_VENDOR, bytes([SUB_SETTINGS]))


def request_nvkey(key: int, max_len: int = 1000) -> bytes:
    return encode(CMD, ID_NVKEY_READ, struct.pack("<HH", key, max_len))


def build_select_eq(group: int) -> bytes:
    """0x0900 / 00 00 <index>: select a factory preset (0-4) or custom slot (5+).

    ``group`` is the 0-based value from the settings array (0-4 factory,
    5+ custom); ``0x0900`` counts from 1.
    """
    if not 0 <= group <= 15:
        raise ValueError(f"EQ group {group} out of range")
    return encode(CMD, ID_EQ_SELECT, bytes([0x00, 0x00, group + 1]))


# -- writes (allowlisted) -----------------------------------------------------

def build_set(setting: int, value: int) -> bytes:
    """0x2100 / 0F <setting> 00 00 <value>, exactly as Flycc sends it."""
    if setting not in APPROVED_SETTINGS or value not in APPROVED_SETTINGS[setting]:
        raise ValueError(f"not approved: setting 0x{setting:02X} = {value}")
    return encode(CMD, ID_VENDOR, bytes([SUB_SET, setting, 0x00, 0x00, value]))


def build_set_noise(name: str) -> bytes:
    if name not in NOISE_BY_NAME:
        raise ValueError(f"unknown noise mode {name!r}")
    return build_set(SETTING_NOISE, NOISE_BY_NAME[name])


def build_set_eq(index: int) -> bytes:
    if index not in EQ_VALUES:
        raise ValueError(f"unknown EQ preset {index}")
    return build_set(SETTING_EQ, index)


def build_peq_realtime(airoha_peq, bands, master_db: float = 0.0) -> bytes:
    return encode(CMD, ID_PEQ_REALTIME, airoha_peq.realtime_payload(bands, master_db))


def check_peq_realtime(airoha_peq, payload: bytes) -> str | None:
    try:
        blocks = airoha_peq.parse_realtime_payload(payload)
    except ValueError as e:
        return str(e)
    if not 1 <= len(blocks) <= len(airoha_peq.DEFAULT_RATES):
        return f"{len(blocks)} blocks"
    rates = [r for r, _ in blocks]
    if len(set(rates)) != len(rates):
        return f"rates {rates}"
    for _, shorts in blocks:
        n = shorts[0] if shorts else 0
        if not 1 <= n <= airoha_peq.MAX_BANDS or len(shorts) != 3 + 10 * n:
            return f"band count {n}/{len(shorts)}"
    return None


def check_outgoing(airoha_peq, frame: bytes) -> tuple[bool, str]:
    if not looks_like_race(frame):
        return False, "not a RACE frame"
    length = struct.unpack_from("<H", frame, 2)[0]
    if len(frame) != 4 + length:
        return False, "length field does not match"
    p = decode_race(frame)
    if p.rtype != CMD:
        return False, "only CMD allowed"
    if p.cmd_id == ID_TARGETS and not p.payload:
        return True, "read targets"
    if p.cmd_id == ID_NVKEY_READ and len(p.payload) == 4:
        return True, "read NVKEY"
    if p.cmd_id == ID_PEQ_REALTIME:
        if not PEQ_REALTIME_APPROVED:
            return False, "custom EQ not approved"
        why = check_peq_realtime(airoha_peq, bytes(p.payload))
        return (True, "custom EQ live") if why is None else (False, f"custom EQ invalid: {why}")
    if p.cmd_id == ID_EQ_SELECT and len(p.payload) == 3 and p.payload[:2] == b"\x00\x00" \
            and 1 <= p.payload[2] <= 16:
        return True, "select EQ group"
    if p.cmd_id == ID_VENDOR and p.payload:
        d = p.payload
        if d[0] == SUB_SETTINGS and len(d) == 1:
            return True, "read settings"
        if d[0] == SUB_INFO and len(d) == 7:
            return True, "read device info"
        if len(d) == 5 and d[0] == SUB_SET and d[2:4] == b"\x00\x00" \
                and d[1] in APPROVED_SETTINGS and d[4] in APPROVED_SETTINGS[d[1]]:
            return True, "set approved setting"
    return False, f"not approved: {frame.hex()}"


# -- responses ----------------------------------------------------------------

def _battery(right: int, left: int, case: int, flags: int) -> dict:
    return {
        "right": right & 0x7F, "rightCharging": bool(right & 0x80),
        "left": left & 0x7F, "leftCharging": bool(left & 0x80),
        "case": case & 0x7F, "caseCharging": bool(case & 0x80),
        "lidOpen": bool(flags & 0x80),
    }


def parse_battery(pkt: RacePacket) -> dict | None:
    d = pkt.payload
    if pkt.cmd_id != ID_VENDOR or not d:
        return None
    # The device-info answer ends with the same right/left/case/flags bytes as
    # a 0D battery push, so the very first read already shows the battery.
    if d[0] == SUB_INFO and len(d) >= 13:
        return _battery(d[-4], d[-3], d[-2], d[-1])
    if d[0] != SUB_STATUS or len(d) < 6:
        return None
    ev = d[1]
    if ev not in (0x00, 0x05):
        return None
    return _battery(d[2], d[3], d[4], d[5])


def parse_nvkey(pkt: RacePacket) -> bytes | None:
    """Data of an NVKEY read answer (the 2-byte length prefix removed)."""
    if pkt.cmd_id != ID_NVKEY_READ or len(pkt.payload) < 2:
        return None
    n = struct.unpack_from("<H", pkt.payload, 0)[0]
    if n == 0:
        return b""
    return bytes(pkt.payload[2:2 + n])


def parse_status_push(pkt: RacePacket) -> dict | None:
    """Unsolicited 0x0D status events (noise mode, gaming mode)."""
    d = pkt.payload
    if pkt.cmd_id != ID_VENDOR or not d or d[0] != SUB_STATUS or len(d) < 3:
        return None
    if d[1] == 0x08:
        return {"noise": NOISE_VALUES.get(d[2])}
    if d[1] == 0x07:
        return {"gaming": d[2]}
    return None


def _opt(d: bytes, idx: int) -> int | None:
    return d[idx] if idx < len(d) else None


def parse_settings(pkt: RacePacket) -> dict | None:
    d = pkt.payload
    if pkt.cmd_id != ID_VENDOR or not d or d[0] != SUB_SETTINGS or len(d) <= 10:
        return None
    noise = NOISE_VALUES.get(d[SETTINGS_IDX_NOISE])
    group = d[SETTINGS_IDX_EQ] & 0x0F
    return {
        "noise": noise,
        "preset": group if group < 5 else None,
        "group": group,
        "options": {
            "wear": _opt(d, SETTING_WEAR),
            "voice": _opt(d, 0x02),
            "ancFilter": _opt(d, SETTING_ANC_FILTER),
            "gaming": _opt(d, SETTING_GAMING),
            "wind": _opt(d, SETTING_WIND),
            "pressLeft": _opt(d, SETTING_PRESS_LEFT),
            "pressRight": _opt(d, SETTING_PRESS_RIGHT),
            "pressTiming": _opt(d, SETTING_PRESS_TIMING),
            "headTracking": _opt(d, SETTING_HEAD_TRACKING),
            "windSensitivity": _opt(d, SETTING_WIND_SENSITIVITY),
            "endCall": _opt(d, SETTING_END_CALL),
            "conversation": _opt(d, SETTING_CONVERSATION),
        },
    }
