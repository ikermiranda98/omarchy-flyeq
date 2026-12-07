import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "helper"))

import flyeqd  # noqa: E402

FREQS = (32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)


def bands(gain: float = 0.0) -> list[dict]:
    return [{"hz": hz, "gain": gain if hz == 1000 else 0.0, "q": 2.0}
            for hz in FREQS]


class AckOrderingTests(unittest.TestCase):
    """The UI keeps one curve in flight, so the echo is the acknowledgement.

    It must only be published after the frame has been fitted and written;
    publishing it first made the card send a queue of moves that the daemon
    then replayed after the mouse was released.
    """

    def make_daemon(self):
        daemon = flyeqd.Daemon(demo=False)
        daemon.state.update(connected=True, group=4)
        order: list[str] = []

        class Link:
            def send(self, frame: bytes) -> None:
                order.append("send")

        daemon.link = Link()
        daemon._apply_eq = lambda user, trim=0.0, cancel=None: (
            list(user), 0.0, None)
        daemon._chip_verified = lambda: False
        daemon._remember = lambda: order.append("remember")
        daemon._publish_curve = lambda base, user=None: order.append("curve")

        def publish(**changes):
            keys = ",".join(sorted(changes))
            order.append("publish:" + keys)

        daemon.publish = publish
        return daemon, order

    def test_sequence_is_echoed_after_the_frame(self):
        daemon, order = self.make_daemon()
        daemon.set_eq(bands(-2.5), 0.0, 7)
        eq_echo = next(i for i, event in enumerate(order)
                       if event.startswith("publish:") and "eq," in event)
        self.assertLess(order.index("send"), eq_echo)
        self.assertLess(eq_echo, order.index("remember"))

    def test_a_newer_curve_skips_the_stale_frame_but_releases_the_gate(self):
        daemon, order = self.make_daemon()

        def apply(user, trim=0.0, cancel=None):
            # A release arrives while this intermediate curve is fitting.
            daemon._eq_read_order += 1
            return list(user), 0.0, None

        daemon._apply_eq = apply
        daemon.set_eq(bands(-1.0), 0.0, 5, rev=0)
        self.assertNotIn("send", order)
        self.assertIn("publish:eqSeq", order)
        self.assertNotIn("remember", order)

    def test_the_echo_names_the_curve_and_sequence(self):
        daemon, _ = self.make_daemon()
        seen = {}

        def publish(**changes):
            seen.update(changes)

        daemon.publish = publish
        daemon.set_eq(bands(3.0), 0.0, 11)
        self.assertEqual(seen["eqSeq"], 11)
        mid = next(b for b in seen["eq"] if b["hz"] == 1000)
        self.assertEqual(mid["gain"], 3.0)
        self.assertFalse(seen["eqRejected"])


if __name__ == "__main__":
    unittest.main()
