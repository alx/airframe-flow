"""Boeing is the second manufacturer: types and the BOE test callsign."""
import importlib.util
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_PROCESSING = _ROOT / "scripts" / "processing"
if str(_PROCESSING) not in sys.path:
    sys.path.insert(0, str(_PROCESSING))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, _PROCESSING / (name + ".py"))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ca = _load("classify_aircraft")


class BoeingClassificationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = ca.load_rules(_ROOT / "config" / "classification_rules.yaml")

    def _classify(self, **kw):
        reg = dict(icao="a1b2c3", registration=None, actype="B39M",
                   callsigns=[], min_dist_km=None, points=0)
        reg.update(kw)
        return ca.classify(reg, self.rules)

    def test_boeing_type_is_a_manufacturer_type(self):
        result = self._classify()
        self.assertTrue(result["is_boeing_type"])
        self.assertEqual(result["category"], "boeing_type")
        self.assertEqual(result["identity"], "boeing_manufactured")

    def test_boe_callsign_with_boeing_type_is_a_test_airframe(self):
        result = self._classify(callsigns=["BOE123"], min_dist_km=1.0, points=200)
        self.assertEqual(result["category"], "test_candidate")
        self.assertEqual(result["identity"], "boeing_test_experimental")

    def test_boe_callsign_without_boeing_type_is_not_confirmed(self):
        result = self._classify(actype="B738", callsigns=["BOE123"])
        self.assertEqual(result["category"], "test_registration_non_airbus")
        self.assertNotEqual(result["identity"], "boeing_test_experimental")

    def test_all_rule_families_are_strings(self):
        """YAML turns an unquoted 787 into an int; family keys must be str."""
        for key, types in self.rules.items():
            if key.endswith("_types") and isinstance(types, list):
                for entry in types:
                    if isinstance(entry, dict) and "family" in entry:
                        self.assertIsInstance(entry["family"], str, (key, entry))

    def test_airbus_classification_is_unchanged(self):
        result = self._classify(actype="A20N", registration="F-WWAB",
                                callsigns=["AIB01AB"])
        self.assertEqual(result["category"], "test_candidate")
        self.assertEqual(result["identity"], "airbus_test_experimental")
        self.assertFalse(result["is_boeing_type"])


if __name__ == "__main__":
    unittest.main()
