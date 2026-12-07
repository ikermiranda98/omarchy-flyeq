import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "helper"))

import airoha_peq  # noqa: E402
import race  # noqa: E402


class FramingTests(unittest.TestCase):
    def test_encode_decode_roundtrip(self):
        frame = race.encode(race.CMD, race.ID_VENDOR, b"\x0a")
        self.assertTrue(race.looks_like_race(frame))
        packet = race.decode_race(frame)
        self.assertEqual(packet.cmd_id, race.ID_VENDOR)
        self.assertEqual(packet.payload, b"\x0a")
        self.assertEqual(packet.type_name, "CMD")

    def test_stream_reassembles_split_packets_and_drops_junk(self):
        one = race.encode(race.CMD, race.ID_VENDOR, b"abc")
        two = race.encode(race.RSP, race.ID_TARGETS, b"def")
        stream = race.RaceStream()
        self.assertEqual(stream.feed(b"\xff\x00" + one[:3]), [])
        packets = stream.feed(one[3:] + two)
        self.assertEqual([p.cmd_id for p in packets], [race.ID_VENDOR, race.ID_TARGETS])


class AllowlistTests(unittest.TestCase):
    def test_reads_and_approved_settings_are_allowed(self):
        for frame in (
            race.request_info(),
            race.request_settings(),
            race.request_nvkey(0x1002),
            race.build_set_noise("anc"),
            race.build_set_eq(3),
            race.build_select_eq(6),
        ):
            ok, why = race.check_outgoing(airoha_peq, frame)
            self.assertTrue(ok, why)

    def test_arbitrary_setting_is_rejected(self):
        frame = race.encode(race.CMD, race.ID_VENDOR,
                            bytes([race.SUB_SET, 0x7F, 0x00, 0x00, 0x01]))
        ok, why = race.check_outgoing(airoha_peq, frame)
        self.assertFalse(ok)
        self.assertIn("not approved", why)

    def test_nvkey_write_is_not_an_allowed_frame(self):
        frame = race.encode(race.CMD, race.ID_NVKEY_READ, b"\x02\x10\x01\x00\x01")
        ok, _ = race.check_outgoing(airoha_peq, frame)
        self.assertFalse(ok, "NVKEY writes must never pass the guard")

    def test_out_of_range_values_are_rejected_by_builders(self):
        with self.assertRaises(ValueError):
            race.build_set_noise("turbo")
        with self.assertRaises(ValueError):
            race.build_set_eq(9)
        with self.assertRaises(ValueError):
            race.build_select_eq(99)


class ParsingTests(unittest.TestCase):
    @staticmethod
    def packet(payload: bytes, cmd_id: int = race.ID_VENDOR):
        return race.decode_race(race.encode(race.RSP, cmd_id, payload))

    def test_battery_from_device_info(self):
        payload = bytes([race.SUB_INFO]) + b"\x00" * 8 + bytes([0x50, 0x60, 0x40, 0x80])
        battery = race.parse_battery(self.packet(payload))
        self.assertEqual(battery["right"], 80)
        self.assertEqual(battery["left"], 96)
        self.assertEqual(battery["case"], 64)
        self.assertTrue(battery["lidOpen"])

    def test_battery_from_status_push(self):
        battery = race.parse_battery(self.packet(bytes([0x0D, 0x00, 0x11, 0x22, 0x33, 0x80])))
        self.assertEqual(battery["right"], 0x11)
        self.assertEqual(battery["left"], 0x22)
        self.assertEqual(battery["case"], 0x33)
        self.assertTrue(battery["lidOpen"])

    def test_settings(self):
        payload = bytearray(40)
        payload[0] = race.SUB_SETTINGS
        payload[race.SETTING_WEAR] = 1
        payload[race.SETTING_ANC_FILTER] = 2
        payload[race.SETTING_GAMING] = 1
        payload[race.SETTING_WIND] = 1
        payload[race.SETTING_WIND_SENSITIVITY] = 1
        payload[race.SETTINGS_IDX_NOISE] = 2
        payload[race.SETTINGS_IDX_EQ] = 3
        settings = race.parse_settings(self.packet(bytes(payload)))
        self.assertEqual(settings["noise"], "anc")
        self.assertEqual(settings["group"], 3)
        self.assertEqual(settings["preset"], 3)
        self.assertEqual(settings["options"]["ancFilter"], 2)
        self.assertEqual(settings["options"]["gaming"], 1)

    def test_status_push(self):
        self.assertEqual(
            race.parse_status_push(self.packet(bytes([0x0D, 0x08, 2]))),
            {"noise": "anc"})
        self.assertEqual(
            race.parse_status_push(self.packet(bytes([0x0D, 0x07, 1]))),
            {"gaming": 1})


if __name__ == "__main__":
    unittest.main()
