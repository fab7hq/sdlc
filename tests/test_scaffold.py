"""STORY-025 — `extensions.py scaffold`: provider + citizen templates, pre-wired
for conformance, and the two backbone fixtures that prove the shapes sufficient
for STORY-006 (plan-sync) and STORY-007 (ui-mock).

Proves FR-15: a new extension starts as a working, CONFORMING tree in one command
(AC1/2/3/6), the naming rules gate ids up front (AC5), and the plan-sync- and
ui-mock-shaped fixtures conform out of the box (AC4) — so a shape gap for 006/007
is a failing test HERE, not a scaffold rewrite THERE (brian's backbone directive).
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import extensions as ext  # noqa: E402

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUNDLED_EXT = os.path.join(SKILL_ROOT, "ext")


def _level(report, lid):
    return next(lv for lv in report["levels"] if lv["level"] == lid)


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


# --------------------------------------------------------------------------- #
# AC1/AC2/AC3/AC6 — a freshly scaffolded extension (both shapes) passes conform
# --------------------------------------------------------------------------- #
class TestSelfAcceptance(unittest.TestCase):
    def _scaffold_and_conform(self, shape):
        with tempfile.TemporaryDirectory() as tmp:
            rep = ext.scaffold(f"demo-{shape}", shape, root=tmp)
            self.assertFalse(rep["warnings"], rep)  # noun-verb name -> no warning
            cr = ext.conform(path=rep["path"], force=True)
            self.assertEqual(cr["exit_code"], 0, cr)
            for lid in ("L0", "L1", "L2", "L3", "L4"):
                self.assertEqual(_level(cr, lid)["status"], "pass",
                                 f"{shape} {lid}: {_level(cr, lid)}")
            return cr

    def test_provider_conforms_immediately(self):
        self._scaffold_and_conform("provider")

    def test_citizen_conforms_immediately(self):
        cr = self._scaffold_and_conform("citizen")
        # AC3: the citizen works one example of every OTHER socket class — every
        # L2 decoration is legal AND the full socket span is present.
        l2 = " ".join(c["name"] for c in _level(cr, "L2")["checks"])
        for socket in ("add-command", "strengthen", "provide", "register-type",
                       "append-items", "register", "contribute-rule",
                       "add-knowledge", "enqueue", "validate"):
            self.assertIn(socket, l2, f"citizen missing socket class {socket!r}: {l2}")


# --------------------------------------------------------------------------- #
# AC1 — the §12 package layout is emitted, with a Degraded path section
# --------------------------------------------------------------------------- #
class TestLayout(unittest.TestCase):
    def test_provider_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = ext.scaffold("demo-provider", "provider", root=tmp)
            got = set(rep["files"])
            for f in ("extension.yaml", "skill/SKILL.md", "README.md",
                      "evals/evals.json", "tests/test_demo_provider.py",
                      "scripts/provider.py", "config/demo-provider.yaml",
                      "tasks/demo-provider.md"):
                self.assertIn(f, got, f"missing scaffolded file {f}")
            skill = os.path.join(rep["path"], "skill", "SKILL.md")
            with open(skill, encoding="utf-8") as fh:
                self.assertIn("Degraded path", fh.read())

    def test_citizen_carries_every_socket_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = ext.scaffold("demo-citizen", "citizen", root=tmp)
            got = set(rep["files"])
            for f in ("scripts/setup.py", "scripts/engine.py",
                      "scripts/validate_report.py", "skill/report-template.md",
                      "tasks/flush.md", "config/demo-citizen.yaml"):
                self.assertIn(f, got, f"missing scaffolded file {f}")


# --------------------------------------------------------------------------- #
# AC5 — naming rules: reserved ids rejected; bundled-root gets the noun-verb
# check (warn for third-party); ext/ is never an implicit target
# --------------------------------------------------------------------------- #
class TestNaming(unittest.TestCase):
    def test_reserved_id_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad in ("core", "fab7-sdlc", "solution_architect"):
                with self.assertRaises(ValueError):
                    ext.scaffold(bad, "provider", root=tmp)

    def test_third_party_no_hyphen_warns_but_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = ext.scaffold("widget", "provider", root=tmp)
            self.assertTrue(any("noun-verb" in w for w in rep["warnings"]))
            self.assertTrue(os.path.isfile(os.path.join(rep["path"], "extension.yaml")))

    def test_bundled_no_hyphen_rejected(self):
        # Explicit bundled root + a non-noun-verb name is a hard error — raised
        # BEFORE any write, so ext/ is untouched.
        with self.assertRaises(ValueError):
            ext.scaffold("widget", "provider", root=BUNDLED_EXT)
        self.assertFalse(os.path.isdir(os.path.join(BUNDLED_EXT, "widget")))

    def test_bundled_target_never_implicit(self):
        # Scaffolding into ext/ requires an EXPLICIT --root; a cwd that happens to
        # be ext/ does not implicitly bundle (§12 invariant).
        cwd = os.getcwd()
        try:
            os.chdir(BUNDLED_EXT)
            with self.assertRaises(ValueError):
                ext.scaffold("foo-bar", "provider")  # root=None -> cwd == ext/
        finally:
            os.chdir(cwd)
        self.assertFalse(os.path.isdir(os.path.join(BUNDLED_EXT, "foo-bar")))

    def test_bad_shape_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                ext.scaffold("demo-x", "citizens", root=tmp)

    def test_refuses_to_overwrite_nonempty(self):
        with tempfile.TemporaryDirectory() as tmp:
            ext.scaffold("demo-x", "provider", root=tmp)
            with self.assertRaises(ValueError):
                ext.scaffold("demo-x", "provider", root=tmp)  # dest now non-empty


# --------------------------------------------------------------------------- #
# AC4 — backbone fixtures: the shapes STORY-006/007 start from, kept as tests.
# A shape gap found later is a FAILING TEST here, not a scaffold rewrite there.
# --------------------------------------------------------------------------- #
class TestPlanSyncBackbone(unittest.TestCase):
    """plan-sync (STORY-006): the generic citizen scaffold already carries the
    bridge shape out of the box — enqueue subscriptions on artifact:written +
    story:status-changed, a flush command, a checklist item — and it conforms."""

    def test_plan_sync_shape_present_and_conforms(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = ext.scaffold("plan-sync", "citizen", root=tmp)
            man = ext.va.load_data(os.path.join(rep["path"], "extension.yaml"))
            contributes = man["contributes"]
            # Read hooks through normalize so the PyYAML `on:`->True quirk is
            # resolved the same way core does (_hook_on).
            norm = ext.normalize_manifest({"name": "plan-sync", "manifest": man,
                                           "path": rep["path"]})
            events = {(h["on"], h.get("verb")) for h in norm["hooks"]}
            self.assertIn(("artifact:written", "enqueue"), events)
            self.assertIn(("story:status-changed", "enqueue"), events)
            commands = [c["command"] for c in contributes["commands"]]
            self.assertTrue(any(c.endswith("-flush") for c in commands), commands)
            self.assertTrue(contributes.get("checklists"), "no checklist contribution")
            cr = ext.conform(path=rep["path"], force=True)
            for lid in ("L0", "L1", "L2", "L3"):
                self.assertEqual(_level(cr, lid)["status"], "pass",
                                 f"plan-sync {lid}: {_level(cr, lid)}")


class TestUiMockBackbone(unittest.TestCase):
    """ui-mock (STORY-007): a provider-shaped fixture built from the scaffold —
    commands on persona:ux_designer, a namespaced template, artifacts under
    x/ui-mock/. Proves the provider pole's public sockets compose into ui-mock."""

    UI_MOCK_MANIFEST = """\
name: ui-mock
version: 0.1.0
description: "ui-mock: bind a mockup tool so Uma proposes UI mockups as evidence"
requires_core: ">=0.1"
trust_tier: 1
source: "your-org/ui-mock@0000000"

requires_tools:
  - {bin: stitch, install_url: "https://example.com/stitch", optional: true}

contributes:
  commands:
    - {persona: ux_designer, command: ui-mock,        task: tasks/ui-mock.md,        alias: flat}
    - {persona: ux_designer, command: ui-mock-status, task: tasks/ui-mock-status.md, alias: flat}
  skill: skill/
  templates:
    - {name: "ui-mock:mockup", file: "skill/mockup-template.md"}
  artifacts:
    - {path: ".fab7/sdlc/x/ui-mock/mockup.yaml", type: "ui-mock:mockup",
       validator: "{ext}/scripts/validate_mockup.py"}
"""

    def test_ui_mock_shape_builds_and_conforms(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = ext.scaffold("ui-mock", "provider", root=tmp)
            # Specialize the scaffold to the ui-mock shape (ux_designer commands,
            # a namespaced template, artifacts under x/ui-mock/).
            _write(os.path.join(rep["path"], "extension.yaml"), self.UI_MOCK_MANIFEST)
            _write(os.path.join(rep["path"], "skill", "mockup-template.md"),
                   "# ui-mock:mockup\n\nscreen: <name>\nstate: <default | error | empty>\n")
            _write(os.path.join(rep["path"], "scripts", "validate_mockup.py"),
                   "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n")
            man = ext.va.load_data(os.path.join(rep["path"], "extension.yaml"))
            personas = {c["persona"] for c in man["contributes"]["commands"]}
            self.assertEqual(personas, {"ux_designer"})
            self.assertTrue(man["contributes"]["templates"])
            self.assertTrue(any(".fab7/sdlc/x/ui-mock/" in a["path"]
                                for a in man["contributes"]["artifacts"]))
            cr = ext.conform(path=rep["path"], force=True)
            for lid in ("L0", "L1", "L2", "L3"):
                self.assertEqual(_level(cr, lid)["status"], "pass",
                                 f"ui-mock {lid}: {_level(cr, lid)}")


if __name__ == "__main__":
    unittest.main()
