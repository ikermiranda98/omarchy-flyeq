import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "helper"))

import flyeqd  # noqa: E402


class NormalizeTests(unittest.TestCase):
    def test_scalar_gains_are_placed_on_the_ui_grid(self):
        profile = flyeqd.normalize_profile({"gains": [1, 2, 3], "noise": "anc"})
        self.assertEqual(len(profile["gains"]), 10)
        self.assertEqual([b["gain"] for b in profile["gains"][:3]], [1.0, 2.0, 3.0])
        self.assertTrue(all(b["gain"] == 0 for b in profile["gains"][3:]))
        self.assertEqual(profile["noise"], "anc")
        self.assertEqual(profile["base"]["group"], -1)

    def test_unknown_keys_and_values_are_dropped(self):
        profile = flyeqd.normalize_profile({
            "base": {"group": 99},
            "gains": [{"hz": 1000, "gain": 99, "q": 50}],
            "noise": "turbo",
            "options": {"ancFilter": 2, "evil": 1, "wind": "x",
                        "wear": 7, "endCall": 9},
            "master": -99,
        })
        self.assertEqual(profile["base"]["group"], -1)
        self.assertEqual(profile["noise"], "")
        self.assertEqual(profile["options"], {"ancFilter": 2})
        band = next(b for b in profile["gains"] if b["hz"] == 1000)
        self.assertEqual(band["gain"], 12.0)
        self.assertEqual(band["q"], 10.0)
        self.assertEqual(profile["master"], -12.0)

    def test_plain_list_of_bands_is_accepted(self):
        profile = flyeqd.normalize_profile([
            {"hz": 32, "gain": -3, "q": 1.5},
        ])
        self.assertEqual(profile["gains"][0]["gain"], -3.0)
        self.assertEqual(profile["gains"][1]["gain"], 0.0)


class ShareCodeTests(unittest.TestCase):
    def test_roundtrip_keeps_name_and_curve(self):
        snapshot = flyeqd.normalize_profile({
            "base": {"group": 3},
            "gains": [{"hz": 32, "gain": 4.5, "q": 2}],
            "noise": "transparency",
            "options": {"ancFilter": 1},
        })
        code = flyeqd.encode_share(snapshot, "Bass trip")
        self.assertTrue(code.startswith("flyeq1:"))
        name, decoded = flyeqd.decode_share(code)
        self.assertEqual(name, "Bass trip")
        self.assertEqual(decoded, snapshot)

    def test_raw_json_profile_is_accepted(self):
        name, snapshot = flyeqd.decode_share(
            '{"name": "Pasted", "profile": {"gains": [2]}}')
        self.assertEqual(name, "Pasted")
        self.assertEqual(snapshot["gains"][0]["gain"], 2.0)

    def test_bad_share_code_is_rejected(self):
        with self.assertRaises(ValueError):
            flyeqd.decode_share("flyeq1:not-base64!!")
        with self.assertRaises(ValueError):
            flyeqd.decode_share("hello")


class RedactionTests(unittest.TestCase):
    def test_mac_name_and_home_are_removed(self):
        text = "AA:BB:CC:11:22:33 Test Buds " + str(pathlib.Path.home())
        clean = flyeqd.redact_text(text, ["Test Buds"])
        self.assertNotIn("AA:BB:CC:11:22:33", clean)
        self.assertNotIn("Test Buds", clean)
        self.assertNotIn(str(pathlib.Path.home()), clean)
        self.assertIn("AA:BB:CC:DD:EE:FF", clean)


class ProfileStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "profiles.json"
        self.store = flyeqd.ProfileStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_load_delete_and_active_tracking(self):
        snapshot = flyeqd.normalize_profile({"gains": [1, 0, 0, 0, 0, 0, 0, 0, 0, 0]})
        self.assertEqual(self.store.save("aa:bb:cc:dd:ee:ff", "Music", snapshot),
                         "Music")
        state = self.store.state("AA:BB:CC:DD:EE:FF")
        self.assertEqual(state["profileNames"], ["Music"])
        self.assertEqual(state["activeProfile"], "Music")
        self.assertEqual(state["profileAuto"], True)

        loaded = self.store.load("AA:BB:CC:DD:EE:FF", "Music")
        self.assertEqual(loaded, snapshot)
        self.assertEqual(self.store.last("AA:BB:CC:DD:EE:FF"), snapshot)

        self.store.set_auto("AA:BB:CC:DD:EE:FF", False)
        self.assertFalse(self.store.state("AA:BB:CC:DD:EE:FF")["profileAuto"])

        self.assertTrue(self.store.delete("AA:BB:CC:DD:EE:FF", "Music"))
        self.assertFalse(self.store.delete("AA:BB:CC:DD:EE:FF", "Music"))
        self.assertEqual(self.store.state("AA:BB:CC:DD:EE:FF")["profileNames"], [])

    def test_get_reads_a_profile_without_making_it_active(self):
        one = flyeqd.normalize_profile({"gains": [1]})
        two = flyeqd.normalize_profile({"gains": [2]})
        self.store.save("AA:BB:CC:DD:EE:FF", "One", one)
        self.store.save("AA:BB:CC:DD:EE:FF", "Two", two)
        self.store.load("AA:BB:CC:DD:EE:FF", "One")
        before = self.store.state("AA:BB:CC:DD:EE:FF")
        self.assertEqual(self.store.get("AA:BB:CC:DD:EE:FF", "Two"), two)
        after = self.store.state("AA:BB:CC:DD:EE:FF")
        self.assertEqual(after["activeProfile"], "One")
        self.assertEqual(after["lastProfile"], before["lastProfile"])

    def test_remember_tracks_last_without_touching_saved_profiles(self):
        first = flyeqd.normalize_profile({"gains": [1]})
        second = flyeqd.normalize_profile({"gains": [2]})
        self.store.save("AA:BB:CC:DD:EE:FF", "One", first)
        self.store.save("AA:BB:CC:DD:EE:FF", "Two", second)
        self.store.load("AA:BB:CC:DD:EE:FF", "One")
        changed = flyeqd.normalize_profile({"gains": [5]})
        self.store.remember("AA:BB:CC:DD:EE:FF", "", changed)
        # The unsaved edit is remembered for auto-apply...
        self.assertEqual(self.store.last("AA:BB:CC:DD:EE:FF"), changed)
        # ...but the named profiles stay exactly as the user saved them.
        self.assertEqual(self.store.load("AA:BB:CC:DD:EE:FF", "One"), first)
        self.assertEqual(self.store.load("AA:BB:CC:DD:EE:FF", "Two"), second)

    def test_saving_again_replaces_only_that_profile(self):
        first = flyeqd.normalize_profile({"gains": [1]})
        second = flyeqd.normalize_profile({"gains": [2]})
        self.store.save("AA:BB:CC:DD:EE:FF", "One", first)
        self.store.save("AA:BB:CC:DD:EE:FF", "Two", second)
        newer = flyeqd.normalize_profile({"gains": [7]})
        self.store.save("AA:BB:CC:DD:EE:FF", "One", newer)
        self.assertEqual(self.store.load("AA:BB:CC:DD:EE:FF", "One"), newer)
        self.assertEqual(self.store.load("AA:BB:CC:DD:EE:FF", "Two"), second)

    def test_profile_names_are_validated(self):
        snapshot = flyeqd.normalize_profile({"gains": [0]})
        with self.assertRaises(ValueError):
            self.store.save("AA:BB:CC:DD:EE:FF", "   ", snapshot)
        with self.assertRaises(ValueError):
            self.store.save("AA:BB:CC:DD:EE:FF", "bad\x01name", snapshot)


class NotificationTests(unittest.TestCase):
    def test_omarchy_notification_uses_a_numeric_replace_id(self):
        daemon = flyeqd.Daemon(demo=False, notify=True, osd=False)
        with mock.patch.object(flyeqd.subprocess, "Popen") as popen:
            daemon._notify("FlyEQ", "body", "normal",
                           flyeqd.NOTIFY_ID_BATTERY["left"])
            cmd = popen.call_args.args[0]
        self.assertIn("-r", cmd)
        self.assertEqual(cmd[cmd.index("-r") + 1], "7311")
        self.assertIn("--exec", cmd)
        self.assertIn("omarchy-shell", cmd)

    def test_low_battery_triggers_one_notification_per_side(self):
        daemon = flyeqd.Daemon(demo=False, notify=True, osd=False)
        with mock.patch.object(flyeqd.subprocess, "Popen") as popen:
            daemon._check_battery({
                "left": 9, "right": 90,
                "leftCharging": False, "rightCharging": False,
            })
            daemon._check_battery({
                "left": 8, "right": 90,
                "leftCharging": False, "rightCharging": False,
            })
            commands = [call.args[0] for call in popen.call_args_list]
        # Going from 9 % to 8 % is the same warning, so it is replaced rather
        # than announced again.
        self.assertEqual(len(commands), 1)
        cmd = commands[0]
        self.assertEqual(cmd[cmd.index("-r") + 1], "7311")
        self.assertIn("critical", cmd)


class MetricsTests(unittest.TestCase):
    def test_codec_is_read_from_the_pipewire_sink(self):
        daemon = flyeqd.Daemon(demo=False, notify=False, osd=False)
        daemon.state["connected"] = True
        daemon.state["address"] = "AA:BB:CC:DD:EE:FF"
        daemon._metrics_at = 0.0
        sinks = (
            'Name: bluez_output.AA_BB_CC_DD_EE_FF.1\n'
            '\tProperties:\n'
            '\t\tapi.bluez5.codec = "aac"\n\n'
        )

        def fake_run(cmd, **kwargs):
            out = sinks if cmd[0] == "pactl" else ""
            return flyeqd.subprocess.CompletedProcess(cmd, 0, out, "")

        with mock.patch.object(flyeqd.subprocess, "run", side_effect=fake_run), \
                mock.patch.object(flyeqd, "emit"):
            daemon._read_metrics()
        self.assertEqual(daemon.state["codec"], "AAC")


class EqSequenceTests(unittest.TestCase):
    def test_the_echo_carries_the_sequence_number(self):
        daemon = flyeqd.Daemon(demo=True, notify=False, osd=False)
        with mock.patch.object(daemon, "publish") as publish:
            daemon.set_eq([{"hz": 1000, "gain": 3, "q": 2}], 0.0, 7)
        echoed = [call.kwargs.get("eqSeq") for call in publish.call_args_list
                  if "eqSeq" in call.kwargs]
        self.assertEqual(echoed, [7])

    def test_handle_passes_the_sequence_through(self):
        daemon = flyeqd.Daemon(demo=True, notify=False, osd=False)
        with mock.patch.object(daemon, "set_eq") as set_eq:
            daemon.handle({"cmd": "eq", "seq": "5",
                           "bands": [{"hz": 1000, "gain": 3, "q": 2}]})
        set_eq.assert_called_once()
        self.assertEqual(set_eq.call_args.args[2], 5)


if __name__ == "__main__":
    unittest.main()
