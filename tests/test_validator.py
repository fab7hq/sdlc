"""Unit tests for scripts/validate_artifacts.py — M1.4 semantics + new types."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import validate_artifacts as va  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


LEDGER_DONE_NO_EVIDENCE = """
version: 1
updated_at: "2026-07-02T00:00:00Z"
owner: "orchestrator"
stories:
  STORY-001:
    title: "t"
    status: "done"
    write_scope: ["src/"]
    gates:
      G4_REVIEW:
        decision: "pass"
        evidence: "reviews/x.md"
        decided_by: "reva"
    audit:
      validation_artifact: null
"""

LEDGER_BAD_TS = """
version: 1
updated_at: "not-a-date"
owner: "o"
stories: {}
"""


class TestLedgerSemantics(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_done_without_artifact_fails(self):
        p = write(os.path.join(self.d, "proj/.fab7/sdlc/status.yaml"), LEDGER_DONE_NO_EVIDENCE)
        problems = va.validate_one(p, "ledger")
        self.assertTrue(any("validation_artifact" in x for x in problems), problems)

    def test_done_with_existing_artifact_passes(self):
        base = os.path.join(self.d, "proj")
        write(os.path.join(base, ".fab7/sdlc/validation/STORY-001.md"), "ok")
        p = write(os.path.join(base, ".fab7/sdlc/status.yaml"), """
version: 1
updated_at: "2026-07-02T00:00:00Z"
owner: "o"
stories:
  STORY-001:
    title: "t"
    status: "done"
    write_scope: ["src/"]
    gates:
      G4_REVIEW:
        decision: "pass"
        evidence: "reviews/x.md"
        decided_by: "reva"
    audit:
      validation_artifact: ".fab7/sdlc/validation/STORY-001.md"
""")
        self.assertEqual(va.validate_one(p, "ledger"), [])

    def test_pass_gate_empty_evidence_fails(self):
        base = os.path.join(self.d, "proj")
        write(os.path.join(base, ".fab7/sdlc/validation/S.md"), "ok")
        p = write(os.path.join(base, ".fab7/sdlc/status.yaml"), """
version: 1
updated_at: "2026-07-02T00:00:00Z"
owner: "o"
stories:
  STORY-001:
    title: "t"
    status: "review"
    write_scope: ["src/"]
    gates:
      G4_REVIEW:
        decision: "pass"
        evidence: ""
        decided_by: "reva"
""")
        problems = va.validate_one(p, "ledger")
        self.assertTrue(any("empty evidence" in x for x in problems), problems)

    def test_bad_timestamp_fails(self):
        p = write(os.path.join(self.d, "proj/.fab7/sdlc/status.yaml"), LEDGER_BAD_TS)
        problems = va.validate_one(p, "ledger")
        self.assertTrue(any("ISO-8601" in x for x in problems), problems)

    def test_no_semantic_skips_meaning_checks(self):
        p = write(os.path.join(self.d, "proj/.fab7/sdlc/status.yaml"), LEDGER_DONE_NO_EVIDENCE)
        # Field-only: all required per-story fields present -> no problems.
        self.assertEqual(va.validate_one(p, "ledger", semantic=False), [])


class TestTransitions(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def _ledger(self, name, status):
        return write(os.path.join(self.d, name), f"""
version: 1
updated_at: "2026-07-02T00:00:00Z"
owner: "o"
stories:
  STORY-001:
    title: "t"
    status: "{status}"
    write_scope: ["src/"]
    gates: {{}}
    audit:
      validation_artifact: "x"
""")

    def test_ready_to_done_illegal(self):
        prev = self._ledger("prev.yaml", "ready")
        cur = self._ledger("cur.yaml", "done")
        problems = va.validate_one(cur, "ledger", semantic=False, prev=prev)
        self.assertTrue(any("illegal transition" in x for x in problems), problems)

    def test_review_to_done_legal(self):
        prev = self._ledger("prev.yaml", "review")
        cur = self._ledger("cur.yaml", "done")
        problems = va.validate_one(cur, "ledger", semantic=False, prev=prev)
        self.assertEqual(problems, [])

    def test_same_status_noop_legal(self):
        prev = self._ledger("prev.yaml", "in-progress")
        cur = self._ledger("cur.yaml", "in-progress")
        self.assertEqual(va.validate_one(cur, "ledger", semantic=False, prev=prev), [])


class TestProposalAndSeams(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_applied_proposal_needs_trust(self):
        p = write(os.path.join(self.d, "p.yaml"), """
id: PROP-001
created_at: "2026-07-02T00:00:00Z"
trigger: "t"
change_kind: "checklist-item"
target_file: "checklists/x.md"
proposed_diff: "d"
rationale: "r"
eval_case: "c"
status: "applied"
trust_decision:
  decided_by: null
""")
        problems = va.validate_one(p, "proposal")
        self.assertTrue(any("G_SKILL_EVOLUTION" in x for x in problems), problems)

    def test_confirmed_seam_needs_trust(self):
        p = write(os.path.join(self.d, "seams.yaml"), """
version: 1
discovered_at: "2026-07-02T00:00:00Z"
seams:
  - id: verdict-enum
    kind: shared-db
    endpoints: ["a/Verdict", "b/VerdictEnum"]
    evidence: ["file:1"]
    status: confirmed
    trust_decision:
      decided_by: null
""")
        problems = va.validate_one(p, "seams")
        self.assertTrue(any("confirmed" in x for x in problems), problems)


class TestRetro(unittest.TestCase):
    """Learn stage enforces lesson extraction."""

    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_lessonless_retro_fails(self):
        p = write(os.path.join(self.d, "empty.retro.yaml"),
                  'scope: "sprint-2"\ntype: "sprint"\nlessons: []\n')
        problems = va.validate_one(p, "retro")
        self.assertTrue(any("at least one lesson" in x for x in problems), problems)

    def test_lesson_missing_followup_fails(self):
        p = write(os.path.join(self.d, "partial.retro.yaml"), """
scope: "sprint-2"
type: "sprint"
lessons:
  - mistake: "G4 missed null-deref"
    lesson: "check nullable inputs"
""")
        problems = va.validate_one(p, "retro")
        self.assertTrue(any("followup" in x for x in problems), problems)

    def test_complete_retro_passes(self):
        p = write(os.path.join(self.d, "good.retro.yaml"), """
scope: "sprint-2"
type: "sprint"
completed: ["STORY-001"]
lessons:
  - mistake: "G4 missed null-deref"
    lesson: "review must check nullable inputs"
    followup: "add DoD checklist item"
    followup_phase: "review"
""")
        self.assertEqual(va.validate_one(p, "retro"), [])

    def test_bad_type_fails(self):
        p = write(os.path.join(self.d, "t.retro.yaml"), """
scope: "x"
type: "party"
lessons:
  - mistake: "m"
    lesson: "l"
    followup: "f"
""")
        problems = va.validate_one(p, "retro")
        self.assertTrue(any("type must be one of" in x for x in problems), problems)


class TestPolicyOverride(unittest.TestCase):
    def test_project_policy_shadows_default(self):
        d = tempfile.mkdtemp()
        cwd = os.getcwd()
        os.makedirs(os.path.join(d, ".fab7/sdlc"))
        write(os.path.join(d, ".fab7/sdlc/policy.yaml"), """
skills_trust:
  install_count_min: 5
  owner_allowlist:
    - myco
""")
        try:
            os.chdir(d)
            policy = va._load_policy()
            self.assertEqual(policy["install_count_min"], 5)
            self.assertIn("myco", policy["owner_allowlist"])
        finally:
            os.chdir(cwd)


if __name__ == "__main__":
    unittest.main()
