"""Unit tests for scripts/risk.py — deterministic risk + gate selection (M4.1)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import risk  # noqa: E402


class TestRisk(unittest.TestCase):
    def test_security_path_is_high_with_full_gates(self):
        r = risk.assess(paths=["src/auth/token.py"])
        self.assertEqual(r["risk"], "high")
        self.assertIn("G7_RELEASE", r["required_gates"])
        self.assertIn("G4_REVIEW", r["required_gates"])

    def test_migration_keyword_is_high(self):
        r = risk.assess(text="add a schema change with backfill")
        self.assertEqual(r["risk"], "high")

    def test_plain_change_minimal_ceremony_is_compressed(self):
        r = risk.assess(paths=["src/util/format.py"], ceremony="minimal")
        self.assertEqual(r["risk"], "normal")
        self.assertNotIn("G7_RELEASE", r["required_gates"])
        self.assertEqual(set(r["required_gates"]), {"G3_DEV_DONE", "G4_REVIEW", "G6_STATUS"})

    def test_high_risk_minimal_ceremony_cannot_reduce(self):
        r = risk.assess(paths=["migrations/003.sql"], ceremony="minimal")
        self.assertEqual(r["risk"], "high")
        self.assertIn("G7_RELEASE", r["required_gates"])  # ceremony cannot drop it

    def test_fan_in_threshold_escalates(self):
        low = risk.assess(paths=["src/util/format.py"], fan_in=3)
        high = risk.assess(paths=["src/util/format.py"], fan_in=40)
        self.assertEqual(low["risk"], "normal")
        self.assertEqual(high["risk"], "high")

    def test_strict_ceremony_adds_gates_at_normal_risk(self):
        r = risk.assess(paths=["src/util/format.py"], ceremony="strict")
        self.assertIn("G7_RELEASE", r["required_gates"])


if __name__ == "__main__":
    unittest.main()
