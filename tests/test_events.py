"""Unit tests for scripts/events.py."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import events  # noqa: E402


class TestEvents(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, ".fab7/sdlc", "events.jsonl")

    def test_append_and_query(self):
        events.append({"event": "route", "phase": "design"}, path=self.log)
        events.append({"event": "gate", "story": "S1", "gate": "G4_REVIEW", "result": "pass"}, path=self.log)
        events.append({"event": "gate", "story": "S2", "gate": "G5_VALIDATE", "result": "blocked"}, path=self.log)
        self.assertEqual(len(events.read_all(self.log)), 3)
        blocked = events.query(path=self.log, event="gate", result="blocked")
        self.assertEqual(len(blocked), 1)
        self.assertEqual(blocked[0]["story"], "S2")

    def test_auto_fields(self):
        e = events.append({"event": "route", "phase": "plan"}, path=self.log)
        self.assertIn("ts", e)
        self.assertIn("run_id", e)

    def test_malformed_raises(self):
        with self.assertRaises(ValueError):
            events.append({"event": "gate", "result": "bogus"}, path=self.log)
        with self.assertRaises(ValueError):
            events.append({"event": "unknown-type"}, path=self.log)
        with self.assertRaises(ValueError):
            events.append({"event": "halt"}, path=self.log)  # missing reason

    def test_since_filter(self):
        events.append({"event": "route", "phase": "a", "ts": "2026-01-01T00:00:00Z"}, path=self.log)
        events.append({"event": "route", "phase": "b", "ts": "2026-12-01T00:00:00Z"}, path=self.log)
        recent = events.query(path=self.log, since="2026-06-01")
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0]["phase"], "b")


if __name__ == "__main__":
    unittest.main()
