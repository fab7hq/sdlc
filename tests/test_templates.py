"""STORY-020 (V2-M3 / FR-10) — namespaced template registration + registry gaps.

An extension registers its OWN namespaced templates (`<ext>:<name>`), resolvable
through the same lazy-load convention as core templates, and never injects a
fragment into a core template. This proves:

  * AC1 — `contributes.templates` normalizes to `template:<ext>:<name> / register`.
  * AC2 — the registered file resolves through the generic decorations query with
    `{ext}` expansion (an absolute path the lazy-load convention can open).
  * AC3 — no shadowing: a template named after a core block, or a bare/foreign
    unprefixed name, fails validation with a named reason; core template blocks
    always resolve from `references/templates.md`.
  * AC4 — the points registry closed its socket gaps (FOLLOWUP-EXT-8):
    `template:*` / `phase:*` / `command:*` are rows with the §7 facets, and adding
    them bumped the schema version.
  * AC5 — accept + reject fixtures drive `--type extension` end to end; both
    bundled manifests (which register no templates) still validate.
"""
import os
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402
import validate_artifacts as va  # noqa: E402


def _write(text):
    fd, p = tempfile.mkstemp(suffix=".yaml")
    with os.fdopen(fd, "w") as fh:
        fh.write(textwrap.dedent(text))
    return p


def check(text):
    """Validate a whole extension manifest through the real `--type extension`
    seam (the PostToolUse / enable path), returning the list of problems."""
    return va.validate_one(_write(text), "extension")


def _manifest(name, templates, tier=1, skill="skill/"):
    """An enabled-extension dict carrying a `contributes.templates` block."""
    contrib = {"templates": templates}
    if skill is not None:
        contrib["skill"] = skill
    return {"name": name, "path": f"/abs/{name}", "tier": tier,
            "root_kind": "bundled", "enabled": True, "reason": "x",
            "manifest": {"name": name, "trust_tier": tier, "contributes": contrib}}


# A well-formed third-party manifest as YAML text (T1 pins its source).
def _yaml(templates_block, name="myext", tier=1, skill="skill/"):
    return f"""
    name: {name}
    version: 0.1.0
    description: "d"
    requires_core: ">=0.1"
    trust_tier: {tier}
    source: "o/{name}@sha"
    contributes:
      skill: {skill}
      templates:
    {textwrap.indent(templates_block, '      ')}
    """


# --------------------------------------------------------------------------- #
# AC1 — the sugar key normalizes to a template:<ext>:<name> / register record
# --------------------------------------------------------------------------- #
class TestNormalization(unittest.TestCase):
    def test_templates_normalize_to_register_records(self):
        norm = ext.normalize_manifest(_manifest(
            "myext", [{"name": "myext:notes", "file": "skill/notes.md"}]))
        decos = [d for d in norm["decorations"] if d["mode"] == "register"]
        self.assertEqual(len(decos), 1)
        d = decos[0]
        self.assertEqual(d["target"], "template:myext:notes")
        self.assertEqual(d["payload"]["name"], "myext:notes")
        # file is stored {ext}-prefixed so query-time expansion resolves it (AC2).
        self.assertEqual(d["payload"]["file"], "{ext}/skill/notes.md")

    def test_template_without_name_is_skipped(self):
        norm = ext.normalize_manifest(_manifest("myext", [{"file": "skill/x.md"}]))
        self.assertEqual([d for d in norm["decorations"] if d["mode"] == "register"], [])


# --------------------------------------------------------------------------- #
# AC2 — resolution through the generic query, {ext}-expanded
# --------------------------------------------------------------------------- #
class TestResolution(unittest.TestCase):
    def test_decorations_query_expands_the_file_path(self):
        e = _manifest("myext", [{"name": "myext:notes", "file": "skill/notes.md"}])
        e["path"] = "/abs/myext"
        r = ext.Resolver([e], {})
        recs = r.decorations("template:myext:notes")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["payload"]["file"], "/abs/myext/skill/notes.md")
        self.assertEqual(recs[0]["mode"], "register")

    def test_filter_by_mode_register(self):
        e = _manifest("myext", [{"name": "myext:a", "file": "skill/a.md"}])
        r = ext.Resolver([e], {})
        self.assertEqual(len(r.decorations(mode="register")), 1)


# --------------------------------------------------------------------------- #
# AC3 — no shadowing (accept then the three reject shapes)
# --------------------------------------------------------------------------- #
class TestNoShadowing(unittest.TestCase):
    def test_wellformed_template_accepts(self):
        self.assertEqual(
            check(_yaml("- {name: myext:blast-notes, file: skill/blast-notes.md}")),
            [])

    def test_bare_unprefixed_name_rejected(self):
        probs = check(_yaml("- {name: blast-notes, file: skill/blast-notes.md}"))
        self.assertTrue(any("must be namespaced" in p for p in probs), probs)

    def test_foreign_prefixed_name_rejected(self):
        probs = check(_yaml("- {name: other:thing, file: skill/thing.md}"))
        self.assertTrue(any("must be namespaced" in p for p in probs), probs)

    def test_core_block_shadow_rejected(self):
        # 'story-contract' is a named block in references/templates.md.
        probs = check(_yaml("- {name: myext:story-contract, file: skill/x.md}"))
        self.assertTrue(any("shadows the core template block" in p for p in probs), probs)

    def test_status_ledger_shadow_rejected(self):
        probs = check(_yaml("- {name: myext:status-ledger, file: skill/x.md}"))
        self.assertTrue(any("shadows" in p for p in probs), probs)

    def test_core_blocks_include_real_headings(self):
        blocks = ext.core_template_blocks()
        self.assertIn("story-contract", blocks)
        self.assertIn("status-ledger", blocks)
        self.assertIn("review-report", blocks)


# --------------------------------------------------------------------------- #
# AC3/AC5 — the file must ship in the skill dir (no runtime write, §4.5)
# --------------------------------------------------------------------------- #
class TestFileMustShipInSkillDir(unittest.TestCase):
    def test_file_outside_skill_dir_rejected(self):
        probs = check(_yaml("- {name: myext:ok, file: other/x.md}"))
        self.assertTrue(any("must be a file under the skill dir" in p for p in probs), probs)

    def test_traversal_rejected(self):
        probs = check(_yaml("- {name: myext:ok, file: skill/../secret.md}"))
        self.assertTrue(any("traversal" in p for p in probs), probs)

    def test_missing_file_rejected(self):
        probs = check(_yaml("- {name: myext:ok}"))
        self.assertTrue(any("requires a `file`" in p for p in probs), probs)

    def test_bare_skill_dir_as_file_rejected(self):
        # `file: skill/` is a directory, not a template file (REV-022 nit).
        probs = check(_yaml("- {name: myext:ok, file: skill/}"))
        self.assertTrue(any("must be a file under the skill dir" in p for p in probs), probs)

    def test_no_skill_dir_rejected(self):
        # Register a template with no `contributes.skill` -> nowhere legal to ship.
        probs = check("""
        name: myext
        version: 0.1.0
        description: "d"
        requires_core: ">=0.1"
        trust_tier: 1
        source: "o/myext@sha"
        contributes:
          templates:
            - {name: myext:ok, file: skill/x.md}
        """)
        self.assertTrue(any("needs a skill dir" in p for p in probs), probs)


# --------------------------------------------------------------------------- #
# AC4 — the register socket carries the §7 tier; a tier-0 register is rejected
# --------------------------------------------------------------------------- #
class TestRegisterTier(unittest.TestCase):
    def test_register_requires_tier_1(self):
        probs = check(_yaml("- {name: myext:ok, file: skill/x.md}", tier=0))
        self.assertTrue(any("register" in p and "trust_tier >= 1" in p for p in probs), probs)


# --------------------------------------------------------------------------- #
# AC4 — the points registry closed its socket gaps (FOLLOWUP-EXT-8)
# --------------------------------------------------------------------------- #
class TestRegistryGapsClosed(unittest.TestCase):
    def setUp(self):
        self.rows = {r["address"]: r for r in ext.points_registry()["sockets"]}

    def test_template_socket(self):
        r = self.rows["template:*"]
        self.assertEqual(r["modes"], ["register"])
        self.assertEqual(r["exclusivity"], "additive")
        self.assertEqual(r["min_tier"], "1")

    def test_phase_socket(self):
        r = self.rows["phase:*"]
        self.assertEqual(r["modes"], ["add-knowledge"])
        self.assertEqual(r["exclusivity"], "additive")
        self.assertEqual(r["min_tier"], "0")

    def test_command_socket_is_exclusive(self):
        r = self.rows["command:*"]
        self.assertEqual(r["modes"], ["add-command"])
        self.assertEqual(r["exclusivity"], "exclusive")
        self.assertEqual(r["arity"], "one")

    def test_schema_version_bumped(self):
        # Adding sockets is a schema-version bump so a v1 consumer knows it grew.
        self.assertGreaterEqual(ext.POINTS_SCHEMA_VERSION, 2)


# --------------------------------------------------------------------------- #
# AC5 regression — both bundled manifests keep validating (register no templates)
# --------------------------------------------------------------------------- #
class TestBundledManifestsStillValid(unittest.TestCase):
    def test_bundled_extensions_validate(self):
        for name in ("code-graph", "skills-discover"):
            path = os.path.join(ROOT, "ext", name, "extension.yaml")
            self.assertEqual(va.validate_one(path, "extension"), [], name)


if __name__ == "__main__":
    unittest.main()
