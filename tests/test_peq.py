import math
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "helper"))

import airoha_peq  # noqa: E402
import stock_tuning  # noqa: E402


FREQS = (32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)


def curve(mid_gain: float = 0.0) -> list[airoha_peq.Band]:
    return [airoha_peq.Band(hz=hz, gain_db=(mid_gain if hz == 1000 else 0.0),
                            q=2.0) for hz in FREQS]


class ResponseCacheTests(unittest.TestCase):
    def test_cached_response_matches_a_fresh_scan(self):
        # A plausible second-order section; both rates must agree exactly.
        section = (0.91, -1.42, 0.76, -1.39, 0.72)
        for fs in (44100.0, 48000.0):
            airoha_peq._response_cache.clear()
            cached = airoha_peq._cached_response(section, fs)
            re, im = airoha_peq._response(section, fs)
            self.assertEqual(list(cached[0]), re)
            self.assertEqual(list(cached[1]), im)
            self.assertEqual(cached[2], airoha_peq._peak((re, im), fs))

    def test_payload_is_the_same_cold_and_warm(self):
        airoha_peq._response_cache.clear()
        cold = airoha_peq.realtime_payload(curve(-2.5), 0.0)
        warm = airoha_peq.realtime_payload(curve(-2.5), 0.0)
        self.assertEqual(cold, warm)
        self.assertNotEqual(cold, airoha_peq.realtime_payload(curve(0.0), 0.0))

    def test_dragging_one_band_does_not_leak_into_its_neighbours(self):
        airoha_peq._response_cache.clear()
        for step in range(12):
            airoha_peq.realtime_payload(curve(-6.0 + step * 0.5), 0.0)
        # A warm cache must not change the bytes compared with the first time
        # this exact curve was encoded.
        warm = airoha_peq.realtime_payload(curve(-2.0), 0.0)
        airoha_peq._response_cache.clear()
        cold = airoha_peq.realtime_payload(curve(-2.0), 0.0)
        self.assertEqual(warm, cold)


class CancellationTests(unittest.TestCase):
    def test_a_cancelled_fit_still_returns_a_usable_curve(self):
        # A release arrived while the previous curve was fitting; the helper
        # discards this result, but it must not raise or return partial data.
        target = [0.0] * len(stock_tuning.GRID)
        bands = stock_tuning.fit(target, 10, cancel=lambda: True)
        self.assertEqual(len(bands), 10)
        self.assertTrue(all(math.isfinite(b.gain_db) for b in bands))

    def test_tuned_forwards_the_cancel_hook(self):
        bands = stock_tuning.tuned(None, curve(-1.0), cancel=lambda: True)
        self.assertEqual(len(bands), 10)


if __name__ == "__main__":
    unittest.main()
