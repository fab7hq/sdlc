"""Tests for the M2.1 skill-evolution proposal contract (via the validator)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import validate_artifacts as va  # noqa: E402


def write(text):
    fd, path = tempfile.mkstemp(suffix=".yaml")
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    return path


VALID_PROPOSED = """
id: "PROP-001"
created_at: "2026-07-02T00:00:00Z"
trigger: "gate escape"
change_kind: "checklist-item"
target_file: "checklists/story-dod-checklist.md"
proposed_diff: "diff here"
rationale: "recurred 3x"
eval_case: "case"
status: "proposed"
trust_decision:
  decided_by: null
"""


class TestProposalContract(unittest.TestCase):
    def test_valid_proposed_passes(self):
        # A proposed change needs no trust decision yet.
        self.assertEqual(va.validate_one(write(VALID_PROPOSED), "proposal"), [])

    def test_applied_without_trust_fails(self):
        p = write(VALID_PROPOSED.replace('status: "proposed"', 'status: "applied"'))
        problems = va.validate_one(p, "proposal")
        self.assertTrue(any("G_SKILL_EVOLUTION" in x for x in problems), problems)

    def test_missing_eval_case_fails(self):
        p = write(VALID_PROPOSED.replace('eval_case: "case"\n', ''))
        problems = va.validate_one(p, "proposal")
        self.assertIn("eval_case", problems)

    def test_bad_change_kind_fails(self):
        p = write(VALID_PROPOSED.replace('"checklist-item"', '"rewrite-everything"'))
        problems = va.validate_one(p, "proposal")
        self.assertTrue(any("change_kind" in x for x in problems), problems)

    def test_golden_proposal_is_valid(self):
        golden = os.path.join(ROOT, "evals", "golden", "13", ".fab7/sdlc",
                              "improvements", "PROP-001.yaml")
        self.assertEqual(va.validate_one(golden, "proposal"), [])


if __name__ == "__main__":
    unittest.main()
