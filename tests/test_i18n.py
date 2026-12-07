import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CATALOGS = {
    "en": json.loads((ROOT / "i18n" / "en.json").read_text(encoding="utf-8")),
    "es": json.loads((ROOT / "i18n" / "es.json").read_text(encoding="utf-8")),
}


class CatalogTests(unittest.TestCase):
    def test_catalogs_parse_and_have_the_same_keys(self):
        self.assertEqual(sorted(CATALOGS["en"]), sorted(CATALOGS["es"]))
        for key, value in CATALOGS["en"].items():
            self.assertIsInstance(value, str, key)
            self.assertTrue(value.strip(), key)

    def test_every_literal_key_used_by_qml_exists(self):
        pattern = re.compile(r'\.t\("([^"]+)"')
        used = set()
        for path in [*ROOT.glob("*.qml"), *(ROOT / "ui").glob("*.qml")]:
            for match in pattern.finditer(path.read_text(encoding="utf-8")):
                key = match.group(1)
                # Concatenated prefixes ("rssi." + quality, "slot." + n) are
                # resolved at runtime; skip them here.
                if not key.endswith("."):
                    used.add(key)
        for lang, catalog in CATALOGS.items():
            missing = sorted(used - set(catalog))
            self.assertEqual(missing, [], f"{lang}.json is missing {missing}")

    def test_dynamic_families_are_complete(self):
        for family, members in (
            ("rssi.", ("excellent", "good", "fair", "weak")),
            ("slot.", ("1", "2", "3", "4")),
            ("wind.", ("low", "medium", "high")),
            ("noise.filter.", ("traffic", "indoor", "meditation")),
            ("head.", ("off", "tracked", "fixed")),
            ("endCall.", ("once", "twice")),
        ):
            for member in members:
                key = family + member
                self.assertIn(key, CATALOGS["en"], key)
                self.assertIn(key, CATALOGS["es"], key)


if __name__ == "__main__":
    unittest.main()
