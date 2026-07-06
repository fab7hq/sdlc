"""STORY-013 (FR-3) — registry-checked manifest validation.

Every normalized decoration is checked against the points registry: target×mode
legality (AC1), per-mode trust tier (AC2), no `<ext>:` cross-decoration (AC3);
hook records are checked for a legal §8 shape (AC4). Both bundled manifests keep
validating (AC5) and the enable path refuses an illegal manifest (AC6).

Two seams are exercised: whole manifests through `validate_one` (the cases the
sugar keys can express — unknown target, tier shortfall, hook schema) AND the
record-level `check_decoration` (the target×mode matrix the sugar keys cannot
emit today but the raw decoration-record authoring path can — wrong mode, an
`<ext>:` cross-decoration).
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
    return va.validate_one(_write(text), "extension")


def _rows():
    return {r["address"]: r["modes"] for r in ext.points_rows()}


# --------------------------------------------------------------------------- #
# AC1 — target × mode legality
# --------------------------------------------------------------------------- #
class TestTargetModeLegality(unittest.TestCase):
    def test_unknown_gate_target_fails_named(self):
        # strengthens a gate id that is not in the registry -> unknown socket.
        problems = check("""
            name: "myext"
            version: "0.1.0"
            description: "d"
            requires_core: ">=0.1"
            trust_tier: 1
            source: "a/myext@sha"
            contributes:
              strengthens:
                - {gate: "G99_FAKE", evidence: "e", check: "true"}
        """)
        hit = [p for p in problems if "gate:G99_FAKE" in p and "not a known socket" in p]
        self.assertTrue(hit, problems)

    def test_unknown_slot_target_fails(self):
        problems = check("""
            name: "myext"
            version: "0.1.0"
            description: "d"
            requires_core: ">=0.1"
            trust_tier: 1
            source: "a/myext@sha"
            provides: ["not-a-real-slot"]
            contributes:
              commands:
                - {persona: "capability_scout", command: "c", task: "t.md"}
        """)
        self.assertTrue(any("slot:not-a-real-slot" in p and "not a known socket" in p
                            for p in problems), problems)

    def test_wrong_mode_on_known_target_fails_named(self):
        # The sugar keys can't emit a known-target/wrong-mode pair (each key hard-
        # binds a mode); the raw record path can. Check it at the record level.
        rows = _rows()
        problems = ext.check_decoration("gate:G2_SCOPE", "fill", 2, rows)
        self.assertEqual(len(problems), 1)
        self.assertIn("does not accept mode 'fill'", problems[0])
        self.assertIn("gate:G2_SCOPE", problems[0])

    def test_legal_decorations_pass(self):
        rows = _rows()
        self.assertEqual(ext.check_decoration("gate:G2_SCOPE", "strengthen", 1, rows), [])
        self.assertEqual(ext.check_decoration("evidence:blast-radius", "provide", 1, rows), [])
        self.assertEqual(ext.check_decoration("slot:discovery-provider", "fill", 1, rows), [])
        self.assertEqual(ext.check_decoration("artifact:myext:seams", "register-type", 1, rows), [])
        self.assertEqual(ext.check_decoration("persona:*", "add-knowledge", 0, rows), [])


# --------------------------------------------------------------------------- #
# AC2 — per-mode trust tier
# --------------------------------------------------------------------------- #
class TestPerModeTrustTier(unittest.TestCase):
    def test_strengthen_needs_tier1_message(self):
        rows = _rows()
        problems = ext.check_decoration("gate:G2_SCOPE", "strengthen", 0, rows)
        self.assertEqual(len(problems), 1)
        self.assertIn("requires trust_tier >= 1", problems[0])

    def test_knowledge_ok_at_tier0(self):
        rows = _rows()
        self.assertEqual(ext.check_decoration("persona:*", "add-knowledge", 0, rows), [])

    def test_manifest_tier0_with_provide_fails_registry_check(self):
        # A tier-0 manifest filling an evidence slot: the per-mode tier rule fires
        # (provide ⇒ T1). check_manifest is the surface FR-3 adds.
        problems = ext.check_manifest({
            "name": "myext", "trust_tier": 0,
            "contributes": {"strengthens": [{"input": "blast-radius", "command": "true"}]},
        })
        self.assertTrue(any("requires trust_tier >= 1" in p and "evidence:blast-radius" in p
                            for p in problems), problems)


# --------------------------------------------------------------------------- #
# AC3 — no cross-extension decoration
# --------------------------------------------------------------------------- #
class TestNoCrossExtDecoration(unittest.TestCase):
    def test_ext_prefixed_target_rejected(self):
        rows = _rows()
        problems = ext.check_decoration("code-graph:seams", "strengthen", 2, rows)
        self.assertEqual(len(problems), 1)
        self.assertIn("<ext>:", problems[0])
        self.assertIn("no extension decorates another", problems[0])

    def test_artifact_prefixed_target_is_not_cross_ext(self):
        # artifact:<ext>:<type> is the artifact:* socket, NOT a cross-decoration.
        rows = _rows()
        self.assertEqual(ext.check_decoration("artifact:code-graph:seams", "register-type", 1, rows), [])


# --------------------------------------------------------------------------- #
# AC4 — hook-record schema (§8)
# --------------------------------------------------------------------------- #
class TestHookRecordSchema(unittest.TestCase):
    def _hook(self, **kw):
        h = {"ext": "myext", "on": "artifact:written", "verb": "enqueue",
             "run": None, "filter": {}, "budget_ms": None}
        h.update(kw)
        return ext.check_hook_record("myext", h)

    def test_unknown_event_kind_fails(self):
        self.assertTrue(any("unknown event kind" in p for p in self._hook(on="artifact:frobbed")))

    def test_verb_not_in_closed_set_fails(self):
        self.assertTrue(any("closed set" in p for p in self._hook(verb="mutate")))

    def test_filter_must_be_mapping(self):
        self.assertTrue(any("`filter` must be a mapping" in p for p in self._hook(filter=["x"])))

    def test_validate_requires_own_namespace_type(self):
        problems = self._hook(verb="validate", run="bash v.sh", budget_ms=1000,
                              filter={"type": "ledger"})  # a core type, not own
        self.assertTrue(any("OWN artifact types" in p for p in problems), problems)

    def test_validate_requires_run_and_budget(self):
        problems = self._hook(verb="validate", filter={"type": "myext:t"})
        self.assertTrue(any("requires a `run`" in p for p in problems), problems)
        self.assertTrue(any("positive-integer `budget_ms`" in p for p in problems), problems)

    def test_non_positive_budget_fails(self):
        self.assertTrue(any("must be a positive integer" in p
                            for p in self._hook(verb="enqueue", budget_ms=0)))

    def test_reserved_verbs_accepted(self):
        self.assertEqual(self._hook(verb="annotate"), [])
        self.assertEqual(self._hook(verb="propose"), [])

    def test_well_formed_validate_hook_passes(self):
        self.assertEqual(self._hook(verb="validate", run="bash {ext}/v.sh {path}",
                                    budget_ms=2000, filter={"type": "myext:seams"}), [])

    def test_on_key_boolean_quirk_is_normalized(self):
        # PyYAML parses `on:` as True; normalize must still see the event so the
        # hook is validated (not silently dropped).
        problems = check("""
            name: "hooky"
            version: "0.1.0"
            description: "d"
            requires_core: ">=0.1"
            trust_tier: 2
            source: "a/hooky@sha"
            contributes:
              hooks:
                - {on: "not-an-event", verb: "enqueue"}
        """)
        self.assertTrue(any("unknown event kind" in p for p in problems), problems)


# --------------------------------------------------------------------------- #
# AC5 — both bundled manifests still validate
# --------------------------------------------------------------------------- #
class TestBundledManifestsValidate(unittest.TestCase):
    def test_bundled_manifests_clean(self):
        for man in ("ext/code-graph/extension.yaml", "ext/skills-discover/extension.yaml"):
            self.assertEqual(va.validate_one(os.path.join(ROOT, man), "extension"), [],
                             f"{man} must still validate")


# --------------------------------------------------------------------------- #
# AC6 — enable path refuses an illegal manifest (no partial enablement)
# --------------------------------------------------------------------------- #
class TestEnablePathSurfacesFailure(unittest.TestCase):
    def _project_ext(self, name, body):
        proj = tempfile.mkdtemp()
        os.makedirs(os.path.join(proj, ".fab7/sdlc"))
        extdir = os.path.join(proj, ".fab7/sdlc", "ext", name)
        os.makedirs(extdir)
        with open(os.path.join(extdir, "extension.yaml"), "w", encoding="utf-8") as fh:
            fh.write(textwrap.dedent(body))
        return proj

    def test_enable_raises_on_illegal_decoration(self):
        # An illegal decoration (unknown gate) makes the manifest invalid; enable
        # must refuse BEFORE any setup runs (AC6, no partial enablement).
        proj = self._project_ext("bad", """
            name: "bad"
            version: "0.1.0"
            description: "d"
            requires_core: ">=0.1"
            trust_tier: 1
            source: "a/bad@sha"
            contributes:
              strengthens:
                - {gate: "G99_FAKE", evidence: "e", check: "true"}
        """)
        with self.assertRaises(ValueError) as cm:
            ext.enable("bad", project_root=proj, decided_by="brian")
        self.assertIn("invalid manifest", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
