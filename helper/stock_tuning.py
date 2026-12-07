"""Factory tuning + custom EQ fitting.

The buds store the five factory presets as cascades of biquads in NVKEY
``0xE410 + preset`` (read-only, layout documented in FlyEQ's docs/protocol.md).
``0x0E03`` replaces the active preset curve, so a custom EQ has to be the
factory curve plus the user's bands, fitted into the chip's ten peaking
bands.  Without the base the custom curve would throw the preset tuning away
and sound thin/muffled.

This is a Python port of ``StockTuning.swift`` from FlyEQ (GPL-3.0):
https://github.com/janhurn9400/FlyEQ

Nothing here talks to the earbuds; the daemon reads the NVKEYs and sends the
resulting ``0x0E03`` frame through the existing guard.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import airoha_peq

TWO_PI = 6.283185307179586
RATE_BY_ID = {0: 32000.0, 1: 44100.0, 2: 48000.0, 3: 16000.0,
              4: 8000.0, 5: 88200.0, 6: 96000.0}

STOCK_NVKEY_BASE = 0xE410
SLOT_COEF_BASE = 0xE42C
SLOT_UI_BASE = 0xEF00
GROUP_LIST_NVKEY = 0xE402
FIRST_CUSTOM_GROUP = 5          # settings array: 0-4 factory, 5+ custom
SLOT_COUNT = 4

# 20 Hz … 20 kHz, log spaced (same grid as FlyEQ).
GRID = [20.0 * (1000.0 ** (i / 95.0)) for i in range(96)]
_GRID_WEIGHTS = [0.3 if f > 16000 else 1.0 for f in GRID]
_GRID_TRIG = []
for _f in GRID:
    _w = TWO_PI * _f / 48000.0
    _GRID_TRIG.append((math.cos(_w), math.sin(_w), math.cos(2 * _w), math.sin(2 * _w)))


@dataclass(frozen=True)
class StockCurve:
    """A preset's factory tuning: biquad stages plus master gain at a sample rate."""

    stages: tuple[tuple[float, float, float, float, float], ...]
    gain: float
    sample_rate: float

    @classmethod
    def from_nvkey(cls, value: bytes) -> "StockCurve | None":
        """Parse an NVKEY value (without the 2 length bytes).

        Layout: block count u16 | 00 00 | per block: rate u16, short count u16,
        shorts (int16 LE).  Prefer the 48 kHz block, else the first one.
        """
        def u16(at: int) -> int | None:
            if at + 1 >= len(value):
                return None
            return value[at] | (value[at + 1] << 8)

        count = u16(0)
        if count is None or not 1 <= count <= 8 or len(value) < 4 \
                or value[2] != 0 or value[3] != 0:
            return None
        off = 4
        blocks: list[tuple[int, list[int]]] = []
        for _ in range(count):
            rate = u16(off)
            n = u16(off + 2)
            if rate is None or n is None or off + 4 + 2 * n > len(value):
                return None
            off += 4
            shorts = [int.from_bytes(value[off + 2 * i: off + 2 * i + 2],
                                     "little", signed=True) for i in range(n)]
            off += 2 * n
            blocks.append((rate, shorts))
        if off != len(value):
            return None
        block = next((b for b in blocks if b[0] == 2), blocks[0] if blocks else None)
        if block is None or block[0] not in RATE_BY_ID:
            return None
        fs = RATE_BY_ID[block[0]]
        s = block[1]
        if not s:
            return None
        n = s[0]
        if not 1 <= n <= 20 or len(s) != 3 + 10 * n:
            return None

        def i32(at: int) -> int:
            # Two signed int16 words, high word first, read as int32.
            hi = s[at] & 0xFFFF
            lo = s[at + 1] & 0xFFFF
            u = (hi << 16) | lo
            return u - 0x100000000 if u & 0x80000000 else u

        stages = []
        for i in range(n):
            b = 1 + 10 * i
            stages.append((
                i32(b) / 2147483648.0,
                i32(b + 2) / 1073741824.0,
                i32(b + 4) / 2147483648.0,
                i32(b + 6) / 1073741824.0,
                i32(b + 8) / 2147483648.0,
            ))
        gain = i32(1 + 10 * n) / 67108864.0
        if not math.isfinite(gain) or gain <= 0:
            return None
        return cls(tuple(stages), gain, fs)

    @property
    def peaking_estimate(self) -> list[airoha_peq.Band]:
        """The stages read back as peaking bands (starting point for the fit)."""
        out: list[airoha_peq.Band] = []
        for b0, b1, b2, a1, a2 in self.stages:
            if abs(a1) <= 1e-9 or abs(1 + a2) <= 1e-9:
                continue
            m = b1 / a1
            b0m, b2m = b0 * m, b2 * m
            d = 2.0 / (1 + a2)
            alpha_over_a = d - 1
            w0 = math.acos(max(-1.0, min(1.0, -a1 * d / 2)))
            alpha_times_a = (b0m - b2m) * d / 2
            if alpha_over_a <= 0 or alpha_times_a <= 0:
                continue
            a = math.sqrt(alpha_times_a / alpha_over_a)
            alpha = math.sqrt(alpha_times_a * alpha_over_a)
            if alpha <= 0:
                continue
            band = airoha_peq.Band(
                hz=w0 * self.sample_rate / TWO_PI,
                gain_db=40 * math.log10(a),
                q=math.sin(w0) / (2 * alpha),
            )
            if not all(math.isfinite(v) for v in (band.hz, band.gain_db, band.q)):
                continue
            out.append(_clamp_band(band))
        return out

    def response_db(self, frequencies: list[float]) -> list[float]:
        out = []
        for f in frequencies:
            w = TWO_PI * f / self.sample_rate
            c1, s1, c2, s2 = math.cos(w), math.sin(w), math.cos(2 * w), math.sin(2 * w)
            db = 20 * math.log10(self.gain)
            for b0, b1, b2, a1, a2 in self.stages:
                nr = b0 + b1 * c1 + b2 * c2
                ni = -(b1 * s1 + b2 * s2)
                dr = 1 + a1 * c1 + a2 * c2
                di = -(a1 * s1 + a2 * s2)
                db += 10 * math.log10((nr * nr + ni * ni) / (dr * dr + di * di))
            out.append(db)
        return out


@dataclass(frozen=True)
class FitResult:
    bands: list[airoha_peq.Band]
    master_db: float
    rms: float


def response_db(bands: list[airoha_peq.Band], frequencies: list[float],
                sample_rate: float = 48000.0) -> list[float]:
    """Ideal magnitude response of peaking bands (RBJ), in dB."""
    out = []
    for f in frequencies:
        total = 0.0
        for b in bands:
            a = 10 ** (b.gain_db / 40.0)
            w0 = TWO_PI * b.hz / sample_rate
            alpha = math.sin(w0) / (2 * b.q)
            c = math.cos(w0)
            w = TWO_PI * f / sample_rate
            cw, sw, c2w, s2w = math.cos(w), math.sin(w), math.cos(2 * w), math.sin(2 * w)
            nr = (1 + alpha * a) - 2 * c * cw + (1 - alpha * a) * c2w
            ni = 2 * c * sw - (1 - alpha * a) * s2w
            dr = (1 + alpha / a) - 2 * c * cw + (1 - alpha / a) * c2w
            di = 2 * c * sw - (1 - alpha / a) * s2w
            total += 10 * math.log10((nr * nr + ni * ni) / (dr * dr + di * di))
        out.append(total)
    return out


def target_db(base: StockCurve | None, user: list[airoha_peq.Band]) -> list[float]:
    user_db = response_db(user, GRID)
    if base is None:
        return user_db
    return [a + b for a, b in zip(base.response_db(GRID), user_db)]


def tuned(base: StockCurve | None, user: list[airoha_peq.Band],
          warm_start: list[airoha_peq.Band] | None = None,
          max_bands: int = airoha_peq.MAX_BANDS,
          cancel=None) -> list[airoha_peq.Band]:
    """Fit factory tuning + the user's bands into at most ``max_bands`` bands."""
    target = target_db(base, user)
    # A warm start converges in ~25 ms in CPython; a cold fit takes ~200 ms.
    # Only fall back to the factory stages / an even spread when there is no
    # usable previous result (first slider move, changed preset or slot).
    starts: list[list[airoha_peq.Band] | None] = []
    if warm_start and len(warm_start) == max_bands:
        starts.append(warm_start)
    elif base is not None:
        stock = base.peaking_estimate[:max_bands]
        if stock:
            k = 0
            while len(stock) < max_bands:
                stock.append(airoha_peq.Band(
                    hz=30.0 * (600.0 ** (k % max_bands / (max_bands - 1))),
                    gain_db=0.0, q=1.0))
                k += 1
            starts.append(stock)
    if not starts:
        starts.append(None)
    best: list[airoha_peq.Band] | None = None
    best_err = float("inf")
    for start in starts:
        # With a start the first few LM steps carry almost all of the gain:
        # on the factory curves 16 iterations land within ~0.01 dB RMS of 120
        # while costing a quarter of the time, which is what keeps a slider
        # drag responsive.  The cold path still gets the full budget.
        bands = fit(target, max_bands, start=start,
                    iterations=60 if start is None else 16, cancel=cancel)
        err = rms_error(bands, target)
        if err < best_err:
            best, best_err = bands, err
    assert best is not None
    return best


def curve_to_send(base: StockCurve | None, user: list[airoha_peq.Band]
                  ) -> tuple[list[airoha_peq.Band], float]:
    """What goes into ``0x0E03``: fitted bands and a level-matched master gain."""
    if base is None and len(user) <= airoha_peq.MAX_BANDS:
        bands = list(user)
    else:
        bands = tuned(base, user)
    master = level_matched_master(bands, target_db(base, user))
    return bands, master


def level_matched_master(bands: list[airoha_peq.Band], target: list[float]) -> float:
    """Master gain (≤ 0 dB) that keeps the fit at the target's loudness.

    Uses the ideal peaking response of the fitted bands; the chip's
    coefficient rounding shifts this by well under 0.1 dB and encoding a
    full multi-rate frame just to measure it would cost ~0.2 s per slider
    move.
    """
    if not bands:
        return 0.0
    got = response_db(bands, GRID)
    diffs = []
    for f, g, want in zip(GRID, got, target):
        if 100.0 <= f <= 10000.0:
            diffs.append(g - want)
    if not diffs:
        return 0.0
    excess = sum(diffs) / len(diffs)
    master = round(-excess * 100) / 100.0
    return max(-12.0, min(0.0, master))


def fit(target: list[float], bands: int, start: list[airoha_peq.Band] | None = None,
        iterations: int = 60, cancel=None) -> list[airoha_peq.Band]:
    """Levenberg–Marquardt fit of ``target`` with ``bands`` peaking filters.

    ``cancel`` is polled between iterations: when a newer slider curve is
    already waiting, spending the rest of the budget on this one only delays
    the curve the user actually released on.
    """
    if len(target) != len(GRID):
        raise ValueError("target must be on the fit grid")
    if start is not None and len(start) == bands:
        p: list[float] = []
        for b in start:
            p += [math.log10(b.hz), b.gain_db, math.log10(b.q)]
    else:
        p = []
        for k in range(bands):
            p += [math.log10(30.0 * (600.0 ** (k / max(bands - 1, 1)))), 0.0, 0.0]
    p.append(sum(target) / len(target))
    p = _clamp_params(p)

    k = len(GRID)
    per_band = [_band_db(p, i) for i in range(bands)]
    weights = _GRID_WEIGHTS

    def residual(per: list[list[float]], offset: float) -> list[float]:
        return [(sum(per[b][f] for b in range(bands)) + offset - target[f]) * weights[f]
                for f in range(k)]

    r = residual(per_band, p[-1])
    err = sum(v * v for v in r)
    lam = 1e-2
    m = len(p)
    cancelled = False
    for _ in range(iterations):
        if cancel is not None and cancel():
            break
        jac: list[list[float]] = [[] for _ in range(m)]
        for j in range(m - 1):
            if cancel is not None and cancel():
                cancelled = True
                break
            q = list(p)
            q[j] += 1e-4
            band = j // 3
            changed = _band_db(q, band)
            jac[j] = [(changed[f] - per_band[band][f]) / 1e-4 * weights[f]
                      for f in range(k)]
        if cancelled:
            break
        jac[m - 1] = list(weights)
        jtj = [[0.0] * m for _ in range(m)]
        jtr = [0.0] * m
        for a in range(m):
            for b in range(a, m):
                s = sum(jac[a][f] * jac[b][f] for f in range(k))
                jtj[a][b] = s
                jtj[b][a] = s
            jtr[a] = sum(jac[a][f] * r[f] for f in range(k))
        improved = False
        while lam < 1e8:
            if cancel is not None and cancel():
                cancelled = True
                break
            a = [row[:] for row in jtj]
            for i in range(m):
                a[i][i] *= 1 + lam
            step = _solve(a, [-v for v in jtr])
            q = _clamp_params([pv + sv for pv, sv in zip(p, step)])
            q_bands = [_band_db(q, i) for i in range(bands)]
            rq = residual(q_bands, q[-1])
            eq = sum(v * v for v in rq)
            if eq < err:
                gain = (err - eq) / max(err, 1e-12)
                p, per_band, r, err, lam = q, q_bands, rq, eq, lam / 3
                improved = gain > 1e-5
                break
            lam *= 4
        if cancelled or not improved or err < 1e-6:
            break
    return [_clamp_band(airoha_peq.Band(
        hz=round(10 ** p[3 * i] * 10) / 10,
        gain_db=round(p[3 * i + 1] * 100) / 100,
        q=round(10 ** p[3 * i + 2] * 1000) / 1000,
    )) for i in range(bands)]


def rms_error(bands: list[airoha_peq.Band], target: list[float]) -> float:
    model = response_db(bands, GRID)
    diff = [m - t for m, t in zip(model, target)]
    mean = sum(diff) / len(diff)
    return math.sqrt(sum((d - mean) ** 2 for d in diff) / len(diff))


def _band_db(p: list[float], i: int) -> list[float]:
    f0 = 10 ** p[3 * i]
    g = p[3 * i + 1]
    q = 10 ** p[3 * i + 2]
    a = 10 ** (g / 40.0)
    w0 = TWO_PI * f0 / 48000.0
    alpha = math.sin(w0) / (2 * q)
    c = math.cos(w0)
    b0 = 1 + alpha * a
    b2 = 1 - alpha * a
    a0 = 1 + alpha / a
    a2 = 1 - alpha / a
    out = []
    for cw, sw, c2w, s2w in _GRID_TRIG:
        nr = b0 - 2 * c * cw + b2 * c2w
        ni = 2 * c * sw - b2 * s2w
        dr = a0 - 2 * c * cw + a2 * c2w
        di = 2 * c * sw - a2 * s2w
        out.append(10 * math.log10((nr * nr + ni * ni) / (dr * dr + di * di)))
    return out


def parse_group_list(data: bytes | None) -> list[list[tuple[int, int]]] | None:
    """Parse NVKEY 0xE402: count u16, then per group: entry count u16, entries path u16 + key u16."""
    if not data or len(data) < 2:
        return None
    count = int.from_bytes(data[0:2], "little")
    if not 1 <= count <= 32:
        return None
    off = 2
    groups: list[list[tuple[int, int]]] = []
    for _ in range(count):
        if off + 2 > len(data):
            return None
        n = int.from_bytes(data[off:off + 2], "little")
        off += 2
        if n > 64 or off + 4 * n > len(data):
            return None
        groups.append([(int.from_bytes(data[off + 4 * i:off + 4 * i + 2], "little"),
                        int.from_bytes(data[off + 4 * i + 2:off + 4 * i + 4], "little"))
                       for i in range(n)])
        off += 4 * n
    return groups if off == len(data) else None


def custom_slots(group_list: bytes | None) -> list[int]:
    """Slot numbers (0-3) whose coefficient key is present in the PEQ group list."""
    groups = parse_group_list(group_list)
    if groups is None:
        return []
    keys = {key for group in groups for _, key in group}
    return [slot for slot in range(SLOT_COUNT) if SLOT_COEF_BASE + slot in keys]


def _clamp_band(b: airoha_peq.Band) -> airoha_peq.Band:
    return airoha_peq.Band(
        hz=max(airoha_peq.FREQ_MIN, min(airoha_peq.FREQ_MAX, b.hz)),
        gain_db=max(airoha_peq.GAIN_MIN, min(airoha_peq.GAIN_MAX, b.gain_db)),
        q=max(airoha_peq.Q_MIN, min(airoha_peq.Q_MAX, b.q)),
    )


def _clamp_params(p: list[float]) -> list[float]:
    p = list(p)
    n = (len(p) - 1) // 3
    f_lo, f_hi = math.log10(airoha_peq.FREQ_MIN), math.log10(airoha_peq.FREQ_MAX)
    q_lo, q_hi = math.log10(airoha_peq.Q_MIN), math.log10(airoha_peq.Q_MAX)
    for i in range(n):
        p[3 * i] = min(max(p[3 * i], f_lo), f_hi)
        p[3 * i + 1] = min(max(p[3 * i + 1], airoha_peq.GAIN_MIN), airoha_peq.GAIN_MAX)
        p[3 * i + 2] = min(max(p[3 * i + 2], q_lo), q_hi)
    return p


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] for row in a]
    v = list(b)
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[piv] = m[piv], m[c]
        v[c], v[piv] = v[piv], v[c]
        if abs(m[c][c]) <= 1e-12:
            continue
        for r in range(c + 1, n):
            if m[r][c] == 0:
                continue
            f = m[r][c] / m[c][c]
            for k in range(c, n):
                m[r][k] -= f * m[c][k]
            v[r] -= f * v[c]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        if abs(m[i][i]) <= 1e-12:
            continue
        s = v[i]
        for k in range(i + 1, n):
            s -= m[i][k] * x[k]
        x[i] = s / m[i][i]
    return x
