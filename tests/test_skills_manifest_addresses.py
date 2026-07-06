"""STORY-023 — skills-manifest `decorates` values are component addresses.

`persona:<role_key>` (role keys from agents/subagents.yaml, never display
names) and optionally `phase:<name>` (the closed lifecycle set), validated
against the points-registry address space. Legacy display-name values are
REJECTED with a message showing the correct address form (AC2 builder decision).
"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import validate_artifacts as va  # noqa: E402


def manifest(decorates):
    """A single-skill manifest carrying the given `decorates` list; every other
    field is present and valid so only the address check can produce problems.
    status stays `proposed` so the approved/installed quality bar is not the
    thing under test."""
    return {
        "version": 1,
        "discovered_at": "2026-07-07T00:00:00Z",
        "skills": [{
            "name": "nextjs",
            "source": "vercel-labs/skills@nextjs",
            "install_count": 12000,
            "status": "proposed",
            "decorates": decorates,
            "phase": ["design"],
            "trust_decision": {"decided_by": None},
        }],
    }


def addr_problems(decorates):
    """Only the decorates[...] problems (drop any unrelated field problems)."""
    return [p for p in va.check_skills_manifest(manifest(decorates))
            if ".decorates" in p]


class TestValidAddresses(unittest.TestCase):
    def test_valid_persona_and_phase(self):
        self.assertEqual(
            addr_problems(["persona:solution_architect", "persona:build_engineer",
                           "phase:review"]),
            [])

    def test_every_registry_persona_is_a_valid_decorates_address(self):
        # AC1: the accepted persona addresses are exactly the registry's, sourced
        # live from agents/subagents.yaml — not a list held in the validator.
        personas = va._registry_persona_addresses()
        self.assertTrue(personas, "registry should expose persona addresses")
        self.assertEqual(addr_problems(sorted(personas)), [])

    def test_every_lifecycle_phase_is_a_valid_decorates_address(self):
        self.assertEqual(
            addr_problems([f"phase:{p}" for p in sorted(va.LIFECYCLE_PHASES)]),
            [])


class TestRejections(unittest.TestCase):
    def test_unknown_role_key_named_failure(self):
        probs = addr_problems(["persona:solution_arch"])
        self.assertEqual(len(probs), 1)
        self.assertIn("persona:solution_arch", probs[0])
        self.assertIn("not a known role", probs[0])
        # message always shows the correct address form (AC2)
        self.assertIn("persona:<role_key>", probs[0])

    def test_unknown_phase_named_failure(self):
        probs = addr_problems(["phase:deploy"])
        self.assertEqual(len(probs), 1)
        self.assertIn("phase:deploy", probs[0])
        self.assertIn("not a known phase", probs[0])

    def test_legacy_display_name_form_rejected_with_correct_form(self):
        # AC2: the chosen path is reject-with-message (not accept-with-normalize).
        probs = addr_problems(["John (Solution Architect)"])
        self.assertEqual(len(probs), 1)
        self.assertIn("John (Solution Architect)", probs[0])
        self.assertIn("not a component address", probs[0])
        self.assertIn("persona:<role_key>", probs[0])
        self.assertIn("not a display name", probs[0])

    def test_unknown_kind_prefix_rejected(self):
        probs = addr_problems(["gate:G2_SCOPE"])
        self.assertEqual(len(probs), 1)
        self.assertIn("not a component address", probs[0])

    def test_bare_word_and_empty_rejected(self):
        self.assertEqual(len(addr_problems(["nextjs"])), 1)
        self.assertEqual(len(addr_problems(["persona:"])), 1)
        self.assertEqual(len(addr_problems([""])), 1)
        self.assertEqual(len(addr_problems([123])), 1)

    def test_non_list_decorates_rejected(self):
        probs = addr_problems("persona:solution_architect")
        self.assertEqual(len(probs), 1)
        self.assertIn("must be a list", probs[0])

    def test_per_index_labelling(self):
        probs = addr_problems(["persona:solution_architect", "phase:nope"])
        self.assertEqual(len(probs), 1)
        self.assertIn("decorates[1]", probs[0])


class TestDegradeWhenRegistryUnavailable(unittest.TestCase):
    def test_persona_shape_only_when_registry_none(self):
        # If the points registry is unreachable, persona-key membership can't be
        # checked — a well-formed persona:<key> is accepted (shape-only degrade),
        # but phase leaves and non-persona kinds still validate locally.
        orig = va._registry_persona_addresses
        va._registry_persona_addresses = staticmethod(lambda: None)
        try:
            m = manifest(["persona:anything_at_all", "phase:review"])
            self.assertEqual([p for p in va.check_skills_manifest(m)
                              if ".decorates" in p], [])
            m2 = manifest(["phase:deploy"])
            self.assertTrue([p for p in va.check_skills_manifest(m2)
                             if ".decorates" in p])
        finally:
            va._registry_persona_addresses = orig


class TestPhaseConstantMatchesConstitution(unittest.TestCase):
    def test_lifecycle_phases_match_skill_md(self):
        # Single source of truth: the constant must equal SKILL.md's phase line
        # so validator and constitution never drift.
        with open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r"Classify the request into the next useful phase:\s*(.+?)\.",
                      text)
        self.assertIsNotNone(m, "SKILL.md phase line not found")
        phases = {p.strip().rstrip(",").split()[0].strip(", ")
                  for p in re.split(r",|\bor\b", m.group(1)) if p.strip()}
        self.assertEqual(phases, va.LIFECYCLE_PHASES)


if __name__ == "__main__":
    unittest.main()
