"""STORY-001 — extension manifest contract (docs/extensions.md §3/§7/§8/§4.1)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import validate_artifacts as va  # noqa: E402


def write(text):
    fd, p = tempfile.mkstemp(suffix=".yaml")
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    return p


# A minimal valid tier-1 manifest; tests mutate copies of it.
VALID_T1 = """
name: "my-ext"
version: "0.1.0"
description: "does a thing"
requires_core: ">=0.1"
trust_tier: 1
source: "acme/my-ext@abc123"
contributes:
  commands:
    - {persona: "capability_scout", command: "do-thing", task: "tasks/do-thing.md"}
"""


def check(text):
    return va.validate_one(write(text), "extension")


class TestValidManifests(unittest.TestCase):
    def test_tier1_commands_ok(self):
        self.assertEqual(check(VALID_T1), [])

    def test_tier0_knowledge_ok(self):
        self.assertEqual(check("""
name: "notes"
version: "1.0.0"
description: "knowledge only"
requires_core: ">=0.1"
trust_tier: 0
contributes:
  skill: "skill/"
"""), [])

    def test_tier0_checklist_only_ok(self):
        # §7 row 0: a tier-0 extension MAY contribute checklist items — must not
        # be forced to tier >= 1 (regression for review finding F1).
        self.assertEqual(check("""
name: "extra-dod"
version: "1.0.0"
description: "adds a DoD item"
requires_core: ">=0.1"
trust_tier: 0
contributes:
  checklists:
    - {checklist: "story-dod-checklist", item: "e2e smoke recorded"}
"""), [])

    def test_tier2_setup_ok(self):
        # v2 hook record: on ∈ §8 events, verb ∈ closed set, own-namespace validate
        # with a positive budget_ms (STORY-013 AC4).
        self.assertEqual(check("""
name: "code-graph"
version: "0.1.0"
description: "graph"
requires_core: ">=0.1"
trust_tier: 2
source: "fab7hq/code-graph@0.1.0"
setup:
  run: ["python3 {ext}/scripts/setup.py"]
  teardown: ["python3 {ext}/scripts/setup.py --remove"]
contributes:
  hooks:
    - {on: "artifact:written", filter: {type: "code-graph:seams"}, verb: "validate", run: "python3 {ext}/v.py {path}", budget_ms: 2000}
"""), [])


class TestRequiredFields(unittest.TestCase):
    def test_missing_top_fields_reported(self):
        problems = check('name: "x"\ntrust_tier: 0\n')
        for f in ("version", "description", "requires_core", "contributes"):
            self.assertIn(f, problems)


class TestNameRules(unittest.TestCase):
    def test_bad_name_pattern(self):
        problems = check(VALID_T1.replace('name: "my-ext"', 'name: "My_Ext"'))
        self.assertTrue(any("[a-z]" in p for p in problems), problems)

    def test_reserved_keyword(self):
        problems = check(VALID_T1.replace('name: "my-ext"', 'name: "fab7-sdlc"'))
        self.assertTrue(any("reserved" in p for p in problems), problems)

    def test_reserved_persona_id_from_registry(self):
        # a real role_key, sourced LIVE from agents/subagents.yaml, must be reserved
        role_key = next(iter(va._ext_reserved_names() - va.EXT_RESERVED_BASE))
        problems = check(VALID_T1.replace('name: "my-ext"', f'name: "{role_key}"'))
        self.assertTrue(any("reserved" in p for p in problems), problems)


class TestTrustTierCoupling(unittest.TestCase):
    def test_bad_tier_value(self):
        problems = check(VALID_T1.replace("trust_tier: 1", "trust_tier: 5"))
        self.assertTrue(any("trust_tier must be one of" in p for p in problems), problems)

    def test_hooks_require_tier2(self):
        # A well-formed v2 hook at tier 1 must still fail tier coupling (hooks ⇒
        # tier 2), isolating the coupling rule from the AC4 shape checks.
        problems = check("""
name: "x"
version: "0.1.0"
description: "d"
requires_core: ">=0.1"
trust_tier: 1
source: "a/x@1"
contributes:
  hooks: [{on: "gate:evaluated", verb: "enqueue"}]
""")
        self.assertTrue(any("must be 2" in p for p in problems), problems)

    def test_commands_require_tier1(self):
        problems = check("""
name: "x"
version: "0.1.0"
description: "d"
requires_core: ">=0.1"
trust_tier: 0
contributes:
  commands: [{persona: "capability_scout", command: "c", task: "t.md"}]
""")
        self.assertTrue(any(">= 1" in p for p in problems), problems)


class TestUnknownKeys(unittest.TestCase):
    def test_unknown_contribution_key_is_error(self):
        problems = check(VALID_T1 + "  bogus_key: [1]\n")
        self.assertTrue(any("unknown contribution key" in p for p in problems), problems)


class TestVersioningAndSource(unittest.TestCase):
    def test_bad_semver_range(self):
        problems = check(VALID_T1.replace('requires_core: ">=0.1"', 'requires_core: "latest"'))
        self.assertTrue(any("semver" in p for p in problems), problems)

    def test_tier1_source_must_be_pinned(self):
        problems = check(VALID_T1.replace('source: "acme/my-ext@abc123"', 'source: "acme/my-ext"'))
        self.assertTrue(any("pinned" in p for p in problems), problems)


class TestContributionFields(unittest.TestCase):
    def test_command_requires_persona_command_task(self):
        problems = check("""
name: "x"
version: "0.1.0"
description: "d"
requires_core: ">=0.1"
trust_tier: 1
source: "a/x@1"
contributes:
  commands: [{persona: "capability_scout"}]
""")
        self.assertTrue(any("commands[0].command" in p for p in problems), problems)
        self.assertTrue(any("commands[0].task" in p for p in problems), problems)

    def test_artifact_path_and_type_namespaced(self):
        problems = check("""
name: "myext"
version: "0.1.0"
description: "d"
requires_core: ">=0.1"
trust_tier: 1
source: "a/myext@1"
contributes:
  artifacts:
    - {path: ".fab7/sdlc/graph/x.yaml", type: "seams", validator: "{ext}/v.py"}
""")
        self.assertTrue(any(".fab7/sdlc/x/myext/" in p for p in problems), problems)
        self.assertTrue(any("'myext:<type>'" in p for p in problems), problems)


class TestDesignDocExample(unittest.TestCase):
    """AC8: the §3 code-graph example must validate VERBATIM — loaded straight
    from docs/extensions.md so the test fails if the doc and validator diverge."""

    def _doc_manifest(self):
        doc = open(os.path.join(ROOT, "docs", "extensions.md"), encoding="utf-8").read()
        after = doc.split("## 3. Manifest", 1)[1]
        return after.split("```yaml", 1)[1].split("```", 1)[0]

    def test_design_doc_code_graph_example_validates(self):
        self.assertEqual(va.validate_one(write(self._doc_manifest()), "extension"), [])


if __name__ == "__main__":
    unittest.main()
