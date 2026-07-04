"""Unit tests for scripts/ledger_cas.py — compare-and-swap check (M4.2)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import ledger_cas as cas  # noqa: E402

LEDGER = """
version: 1
updated_at: "{ts}"
owner: "o"
stories: {{}}
"""


def write(ts):
    fd, path = tempfile.mkstemp(suffix=".yaml")
    with os.fdopen(fd, "w") as fh:
        fh.write(LEDGER.format(ts=ts))
    return path


class TestLedgerCAS(unittest.TestCase):
    def test_match_is_safe(self):
        p = write("2026-07-02T10:00:00Z")
        self.assertEqual(cas.main(["check", "--ledger", p, "--expected", "2026-07-02T10:00:00Z"]), 0)

    def test_mismatch_conflicts(self):
        p = write("2026-07-02T11:00:00Z")  # someone else wrote a newer ts
        self.assertEqual(cas.main(["check", "--ledger", p, "--expected", "2026-07-02T10:00:00Z"]), 1)

    def test_missing_ledger_errors(self):
        self.assertEqual(cas.main(["check", "--ledger", "/nope/x.yaml", "--expected", "x"]), 2)

    def test_current_updated_at_helper(self):
        p = write("2026-07-02T12:00:00Z")
        self.assertEqual(cas.current_updated_at(p), "2026-07-02T12:00:00Z")


if __name__ == "__main__":
    unittest.main()
