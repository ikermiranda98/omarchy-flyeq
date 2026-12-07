"""Airoha PEQ coefficient generation (libnative-peq.so) and the DSP_REALTIME_PEQ (0x0E03) payload.

Python port of PairFree's AirohaPeq.kt
(https://github.com/Omega-Destroyer/PairFree, android/protocol/.../protocol/airoha/AirohaPeq.kt, commit abfea19cf699),
Copyright (c) the PairFree authors, licensed GPL-3.0. PairFree's port was read from the library's arm64 code and
checked against the library's own output; this port is checked against the same vectors (shared/fixtures/airoha-peq-vectors.json).

FlyEQ is licensed under the GNU General Public License v3.0 (see LICENSE).

Payload layout from the Airoha SDK (AirReps156X 1.5.0: PeqStageRealTimeUpdate, CoefParamStruct, see docs/protocol.md):
    00 | block count u16 LE | 00 00 | blocks
    block = rate id u16 LE | short count u16 LE | shorts (each LE)
Only the realtime command is built here. Nothing in this module writes NVKEYs or flash.
"""

from __future__ import annotations

import math
import struct
import threading
from array import array
from collections import OrderedDict
from dataclasses import dataclass

TWO_PI = 6.283185307179586
Q23 = 8388608.0
Q22 = 4194304.0
CLAMP_LOW = -8388608.0
CLAMP_HIGH = 8388607.0
HEADROOM = 1.19
ROOM_DB = 18.0618

# Sample rates the library has tables for.
RATES = (32000.0, 44100.0, 48000.0, 88200.0, 96000.0)
# Airoha SDK rate ids (com.airoha.libpeq.constant.Rate).
RATE_IDS = {32000.0: 0, 44100.0: 1, 48000.0: 2, 16000.0: 3, 8000.0: 4, 88200.0: 5, 96000.0: 6}
# The SDK's default realtime rates (AirohaPeqMgr.initRateValueMap).
DEFAULT_RATES = (44100.0, 48000.0)

# Limits from the SDK's PEQ screen (PeqFragment): up to 10 bands, gain -12 .. +12 dB.
MAX_BANDS = 10
GAIN_MIN, GAIN_MAX = -12.0, 12.0
FREQ_MIN, FREQ_MAX = 20.0, 20000.0
Q_MIN, Q_MAX = 0.1, 10.0

ID_DSP_REALTIME_PEQ = 0x0E03


@dataclass(frozen=True)
class Band:
    """One peaking band: frequency in Hz, gain in dB, Q."""
    hz: float
    gain_db: float
    q: float

    @property
    def bandwidth(self) -> float:
        """What the library takes: bandwidth in Hz (AirohaPEQControl: freq / Q)."""
        return self.hz / self.q


def validate(bands: list[Band], master_db: float = 0.0) -> None:
    """Reject anything outside what the SDK's own screen allows."""
    if not 1 <= len(bands) <= MAX_BANDS:
        raise ValueError(f"1 to {MAX_BANDS} bands allowed, not {len(bands)}")
    for b in bands:
        if not FREQ_MIN <= b.hz <= FREQ_MAX:
            raise ValueError(f"Frequency {b.hz} Hz outside {FREQ_MIN:.0f}–{FREQ_MAX:.0f} Hz")
        if not GAIN_MIN <= b.gain_db <= GAIN_MAX:
            raise ValueError(f"Gain {b.gain_db} dB outside {GAIN_MIN}–{GAIN_MAX} dB")
        if not Q_MIN <= b.q <= Q_MAX:
            raise ValueError(f"Q {b.q} outside {Q_MIN}–{Q_MAX}")
    if not GAIN_MIN <= master_db <= 0.0:
        raise ValueError(f"Master gain {master_db} dB outside {GAIN_MIN}–0 dB")


# --- library port ---------------------------------------------------------------------------------------------------

def _clamp(v: float) -> float:
    if not v > CLAMP_LOW:
        return CLAMP_LOW
    if not v < CLAMP_HIGH:
        return CLAMP_HIGH
    return v


def _trunc_to_int32(v: float) -> int:
    """Kotlin's Double.toLong().toInt(): truncate toward zero, keep the low 32 bits (signed)."""
    x = int(v) & 0xFFFFFFFF
    return x - (1 << 32) if x & 0x80000000 else x


def _s16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def _put(out: list[int], at: int, v: int) -> None:
    out[at] = _s16((v & 0xFFFFFFFF) >> 16)
    out[at + 1] = _s16(v)


def _largest_pole(a1: float, a2: float) -> float:
    disc = a1 * a1 + a2 * -4.0
    if disc < 0:
        im = math.sqrt(-disc)
        re = a1 * -0.5
        return max(abs(math.sqrt(re * re + im * -0.5 * (im * -0.5))), abs(math.sqrt(re * re + im * 0.5 * (im * 0.5))))
    sd = abs(math.sqrt(disc))
    r1 = (-1.0 * a1 + -sd) * 0.5
    r2 = (-1.0 * a1 + sd) * 0.5
    return max(abs(math.sqrt(r1 * r1 + 0.0)), abs(math.sqrt(r2 * r2 + 0.0)))


def _numerator_max(c) -> float:
    m = abs(c[0]) if abs(c[0]) > abs(c[1] * 0.5) else abs(c[1] * 0.5)
    return m if m > abs(c[2]) else abs(c[2])


def _quantize(c, d: float):
    return (
        math.floor(_clamp(c[0] / d * Q23 + 0.5)) / Q23,
        math.floor(_clamp(c[1] / d * Q22 + 0.5)) / Q22,
        math.floor(_clamp(c[2] / d * Q23 + 0.5)) / Q23,
        math.floor(_clamp(c[3] * Q22 + 0.5)) / Q22,
        math.floor(_clamp(c[4] * Q23 + 0.5)) / Q23,
    )


_tables_cache: dict[float, tuple] = {}


def _tables(fs: float):
    """calc_z: z^-1 and z^-2 at each whole hertz below fs/2, as libc++'s exp(k log z)."""
    if fs in _tables_cache:
        return _tables_cache[fs]
    n = int(fs) // 2
    t1 = ([0.0] * n, [0.0] * n)
    t2 = ([0.0] * n, [0.0] * n)
    for f in range(n):
        w = f * TWO_PI / fs
        zr = 1.0 if w == 0.0 else math.cos(w)
        zi = 0.0 if w == 0.0 else math.sin(w)
        lg = math.log(math.hypot(zr, zi))
        th = math.atan2(zi, zr)
        for k, t in ((-1.0, t1), (-2.0, t2)):
            re = k * lg - 0.0 * th
            im = 0.0 * lg + k * th
            e = math.exp(re)
            t[0][f] = e if im == 0.0 else e * math.cos(im)
            t[1][f] = im if im == 0.0 else e * math.sin(im)
    _tables_cache[fs] = (t1, t2)
    return t1, t2


def _response(c, fs: float):
    t1, t2 = _tables(fs)
    b0, b1, b2, a1, a2 = c
    n = len(t1[0])
    re = [0.0] * n
    im = [0.0] * n
    r1s, i1s, r2s, i2s = t1[0], t1[1], t2[0], t2[1]
    for f in range(n):
        r1, i1, r2, i2 = r1s[f], i1s[f], r2s[f], i2s[f]
        nr = b2 * r2 + (b1 * r1 + b0)
        ni = b1 * i1 + b2 * i2
        dr = a2 * r2 + (a1 * r1 + 1.0)
        di = a1 * i1 + a2 * i2
        den = dr * dr + di * di
        re[f] = (nr * dr + ni * di) / den
        im[f] = (dr * ni - nr * di) / den
    return re, im


def _multiply(p, b):
    pr, pi = p
    br, bi = b
    n = len(pr)
    return ([br[f] * pr[f] + -(bi[f] * pi[f]) for f in range(n)],
            [bi[f] * pr[f] + br[f] * pi[f] for f in range(n)])


def _multiply_peak(p, b, fs: float):
    """``_multiply`` and the peak of the result in one pass.

    The arithmetic is kept in the same order as ``_multiply`` and ``_peak``
    so the returned coefficients are bit-identical to the scanned version.
    """
    pr, pi = p
    br, bi = b
    n = min(len(pr), int(fs * 0.5))
    re = [0.0] * n
    im = [0.0] * n
    best = 0.0
    for f in range(n):
        rr = br[f] * pr[f] + -(bi[f] * pi[f])
        ii = bi[f] * pr[f] + br[f] * pi[f]
        re[f] = rr
        im[f] = ii
        sq = rr * rr + ii * ii
        if sq > best:
            best = sq
    return (re, im), math.sqrt(best)


def _peak(r, fs: float) -> float:
    best = 0.0
    re, im = r
    for f in range(min(len(re), int(fs * 0.5))):
        sq = re[f] * re[f] + im[f] * im[f]
        if sq > best:
            best = sq
    return math.sqrt(best)


_response_cache: "OrderedDict[tuple, tuple]" = OrderedDict()
_response_lock = threading.Lock()
# During a drag nine of ten bands keep their coefficients, so caching their
# responses avoids the expensive per-hertz scan for every unchanged band.
# 24 entries is enough for both rates of the ten live bands.
_RESPONSE_CACHE_MAX = 24


def _cached_response(coef, fs: float):
    """``(re, im, peak)`` for one filter at ``fs``, memoised on its coefficients."""
    key = (fs, coef)
    with _response_lock:
        hit = _response_cache.get(key)
        if hit is not None:
            _response_cache.move_to_end(key)
            return hit
    re, im = _response(coef, fs)
    value = (array("d", re), array("d", im), _peak((re, im), fs))
    with _response_lock:
        _response_cache[key] = value
        _response_cache.move_to_end(key)
        while len(_response_cache) > _RESPONSE_CACHE_MAX:
            _response_cache.popitem(last=False)
    return value


class _BionicSort:
    """Android's qsort for short arrays; the order matters because the library's comparator is not strict."""

    @staticmethod
    def sort(a: list, cmp) -> None:
        n = len(a)
        if n < 2:
            return
        if n >= 64:
            raise ValueError("only short arrays")
        _BionicSort._quicksort(a, 0, n, None, 2 * ((n | 1).bit_length() - 1), cmp)

    @staticmethod
    def _swap(a, i, j):
        a[i], a[j] = a[j], a[i]

    @staticmethod
    def _quicksort(a, start, length, first_ancestor, depth, cmp):
        lo, n, ancestor, limit = start, length, first_ancestor, depth
        swap = _BionicSort._swap
        while n > 1:
            if limit == 0:
                _BionicSort._heapsort(a, lo, n, cmp)
                return
            if n < 8:
                piv = 0
            else:
                e = n // 8
                x = cmp(a[lo], a[lo + 4 * e]) < 0
                y = cmp(a[lo], a[lo + 7 * e]) < 0
                if x != y:
                    piv = 0
                elif (cmp(a[lo + 4 * e], a[lo + 7 * e]) < 0) != x:
                    piv = 7 * e
                else:
                    piv = 4 * e
            limit -= 1
            if ancestor is not None and cmp(ancestor, a[lo + piv]) >= 0:
                swap(a, lo, lo + piv)
                count = 0
                for j in range(1, n):
                    le = cmp(a[lo], a[lo + j]) >= 0
                    swap(a, lo + 1 + count, lo + j)
                    if le:
                        count += 1
                swap(a, lo, lo + count)
                lo += count + 1
                n -= count + 1
                ancestor = None
                continue
            swap(a, lo, lo + piv)
            count = 0
            for j in range(1, n):
                lt = cmp(a[lo + j], a[lo]) < 0
                swap(a, lo + 1 + count, lo + j)
                if lt:
                    count += 1
            swap(a, lo, lo + count)
            if n == 2:
                return
            _BionicSort._quicksort(a, lo, count, ancestor, limit, cmp)
            ancestor = a[lo + count]
            lo += count + 1
            n -= count + 1

    @staticmethod
    def _heapsort(a, lo, length, cmp):
        swap = _BionicSort._swap
        n = length
        node = n // 2
        while True:
            if node > 0:
                node -= 1
            else:
                n -= 1
                swap(a, lo, lo + n)
            cur = node
            while True:
                child = 2 * cur + 1
                if child >= n:
                    break
                if child + 1 < n and cmp(a[lo + child], a[lo + child + 1]) < 0:
                    child += 1
                if cmp(a[lo + cur], a[lo + child]) >= 0:
                    break
                swap(a, lo + cur, lo + child)
                cur = child
            if n <= 1:
                return


def _kotlin_to_int(v: float) -> int:
    """Kotlin Double.toInt(): truncate toward zero (values here are small)."""
    return int(v)


def _sorted_order(recs: list[tuple[int, float]]) -> list[int]:
    a = list(recs)
    _BionicSort.sort(a, lambda x, y: _kotlin_to_int(y[1] - x[1]))
    n = len(a)
    groups = [0] * 16
    g = 0
    for j in range(n):
        groups[g] += 1
        if j + 1 >= n or a[j][1] != a[j + 1][1]:
            g += 1
        if g >= len(groups):
            break
    pos = 0
    for c in groups:
        if c >= 2:
            part = a[pos:pos + c]
            _BionicSort.sort(part, lambda x, y: x[0] - y[0])
            a[pos:pos + c] = part
            pos += c
        elif c == 1:
            pos += 1
    return [i for i, _ in a]


def coefficients_raw(fs: float, bands: list[tuple[float, float, float]], master_db: float) -> tuple[int, list[int] | None]:
    """Library call sequence at fs for (hz, gain dB, bandwidth Hz) bands.

    Returns (code, shorts): code 0, -1 for an unknown rate/no bands, -10 - i for an unstable band i.
    shorts = [band count, per stage b0 b1 b2 a1 a2 as int32 high short first, master gain Q26 the same way].
    """
    if fs not in RATES or not bands:
        return -1, None
    n = len(bands)
    coef, resp, recs = [], [], []
    for i, (hz, gain_db, width) in enumerate(bands):
        q = hz / width
        w0 = hz * TWO_PI / fs
        a = math.sqrt(10.0 ** (gain_db / 20.0))
        s = math.sin(w0)
        c = math.cos(w0)
        alpha = s / (q + q)
        d1 = alpha / a
        den = d1 + 1.0
        b0 = (alpha * a + 1.0) / den
        b2 = (1.0 - alpha * a) / den
        a1 = c * -2.0 / den
        a2 = (1.0 - d1) / den
        if _largest_pole(a1, a2) > 1.0:
            return -10 - i, None
        section = (b0, a1, b2, a1, a2)
        coef.append(section)
        recs.append((i, gain_db))
        resp.append(_cached_response(section, fs))
    # Combined response and its peak in one pass; the per-band peaks come
    # free with each cached response.
    prod = (resp[0][0], resp[0][1])
    peak = resp[0][2]
    for k in range(1, n):
        prod, peak = _multiply_peak(prod, (resp[k][0], resp[k][1]), fs)
    peak_db = math.log10(peak) * 20.0
    scale = 1.0 if peak < 4.0 else peak * 0.25
    order = _sorted_order(recs)
    sresp = [resp[i] for i in order]
    scoef = [coef[i] for i in order]

    out = []
    m = _numerator_max(scoef[0])
    d = scale * m * HEADROOM
    inv = 1.0 / d
    if inv * sresp[0][2] > 4.0:
        m = 1.0 if m < 1.0 else m
        d = m * scale * HEADROOM
        inv = 1.0 / d
    out.append(_quantize(scoef[0], d))
    cum = 1.0 * m
    prod = (sresp[0][0], sresp[0][1])
    prefix_peak = sresp[0][2]
    for k in range(1, n):
        m = _numerator_max(scoef[k])
        prod, prefix_peak = _multiply_peak(
            prod, (sresp[k][0], sresp[k][1]), fs)
        prev = inv
        inv = prev * (1.0 / m)
        if inv * prefix_peak > 4.0:
            m = 1.0 if m < 1.0 else m
            inv = prev * (1.0 / m)
        out.append(_quantize(scoef[k], m))
        cum *= m

    # change_rescale_cofe, mode 1.
    lin = 10.0 ** (master_db / 20.0)
    if peak <= 8.0:
        room = ROOM_DB - peak_db
        if room < master_db:
            lin = 10.0 ** (room / 20.0)
        top = peak
    else:
        if master_db > 0:
            lin = 1.0
        top = 8.0
    gain = math.floor(_clamp(lin * (cum * scale / peak * top * HEADROOM) * 262144.0 + 0.5)) * 2.0 ** -18

    shorts = [0] * (3 + 10 * n)
    shorts[0] = n
    scales = (2147483648.0, 1073741824.0, 2147483648.0, 1073741824.0, 2147483648.0)
    for i, st in enumerate(out):
        for k in range(5):
            _put(shorts, 1 + 10 * i + 2 * k, _trunc_to_int32(st[k] * scales[k]))
    _put(shorts, 1 + 10 * n, _trunc_to_int32(gain * 67108864.0))
    return 0, shorts


# --- RACE payload ---------------------------------------------------------------------------------------------------

def coef_block(fs: float, bands: list[Band], master_db: float = 0.0) -> bytes:
    """CoefParamStruct: rate id | short count | shorts, all little endian."""
    code, shorts = coefficients_raw(fs, [(b.hz, b.gain_db, b.bandwidth) for b in bands], master_db)
    if code != 0 or shorts is None:
        raise ValueError(f"PEQ library rejects the curve (code {code})")
    return struct.pack("<HH", RATE_IDS[fs], len(shorts)) + struct.pack(f"<{len(shorts)}h", *shorts)


def realtime_payload(bands: list[Band], master_db: float = 0.0, rates=DEFAULT_RATES) -> bytes:
    """Payload of DSP_REALTIME_PEQ (0x0E03), as PeqStageRealTimeUpdate.genCmd builds it."""
    validate(bands, master_db)
    blocks = [coef_block(fs, bands, master_db) for fs in rates]
    return bytes([0]) + struct.pack("<H", len(blocks)) + b"\x00\x00" + b"".join(blocks)


def parse_realtime_payload(payload: bytes) -> list[tuple[int, list[int]]]:
    """Inverse of realtime_payload (for the outgoing guard and tests): [(rate id, shorts)]. Raises on anything malformed."""
    if len(payload) < 5 or payload[0] != 0 or payload[3:5] != b"\x00\x00":
        raise ValueError("Invalid header")
    (count,) = struct.unpack_from("<H", payload, 1)
    off = 5
    blocks = []
    for _ in range(count):
        if off + 4 > len(payload):
            raise ValueError("Block abgeschnitten")
        rate_id, n = struct.unpack_from("<HH", payload, off)
        off += 4
        if off + 2 * n > len(payload):
            raise ValueError("Shorts abgeschnitten")
        shorts = list(struct.unpack_from(f"<{n}h", payload, off))
        off += 2 * n
        blocks.append((rate_id, shorts))
    if off != len(payload):
        raise ValueError("Trailing bytes")
    return blocks
