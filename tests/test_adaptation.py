"""Unit tests for scripts/adaptation.py — proposes, never adapts silently."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import adaptation as ad  # noqa: E402


def waiver(gate, story, ts):
    return {"gate": gate, "story": story, "reason": "flaky", "decided_by": "brian", "decided_at": ts}


class TestAdaptation(unittest.TestCase):
    def test_three_consecutive_triggers(self):
        w = [waiver("G5_VALIDATE", f"S{i}", f"2026-07-0{i}T00:00:00Z") for i in (1, 2, 3)]
        props = ad.detect(w)
        self.assertEqual(len(props), 1)
        self.assertEqual(props[0]["gate"], "G5_VALIDATE")
        self.assertEqual(props[0]["count"], 3)

    def test_two_does_not_trigger(self):
        w = [waiver("G5_VALIDATE", "S1", "2026-07-01T00:00:00Z"),
             waiver("G5_VALIDATE", "S2", "2026-07-02T00:00:00Z")]
        self.assertEqual(ad.detect(w), [])

    def test_streak_broken_by_other_gate(self):
        w = [waiver("G5_VALIDATE", "S1", "2026-07-01T00:00:00Z"),
             waiver("G4_REVIEW", "S2", "2026-07-02T00:00:00Z"),
             waiver("G5_VALIDATE", "S3", "2026-07-03T00:00:00Z"),
             waiver("G5_VALIDATE", "S4", "2026-07-04T00:00:00Z")]
        # trailing streak is only 2 x G5_VALIDATE
        self.assertEqual(ad.detect(w), [])

    def test_human_only_gate_never_adapts(self):
        w = [waiver("G7_RELEASE", f"S{i}", f"2026-07-0{i}T00:00:00Z") for i in (1, 2, 3, 4)]
        self.assertEqual(ad.detect(w), [])

    def test_order_independent_of_input_order(self):
        w = [waiver("G5_VALIDATE", "S3", "2026-07-03T00:00:00Z"),
             waiver("G5_VALIDATE", "S1", "2026-07-01T00:00:00Z"),
             waiver("G5_VALIDATE", "S2", "2026-07-02T00:00:00Z")]
        props = ad.detect(w)
        self.assertEqual(len(props), 1)
        self.assertEqual(props[0]["stories"], ["S1", "S2", "S3"])


if __name__ == "__main__":
    unittest.main()
