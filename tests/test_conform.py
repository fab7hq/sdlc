#!/usr/bin/env python3
"""Conformance suite tests (STORY-024 / FR-14, docs/extensions.md §12).

Covers the L0-L4 entry point (`extensions.py conform`): a fully-conforming
third-party fixture that passes every level, and a targeted mutation per level
that fails exactly it. Static levels (L0-L2) never execute extension code; L3/L4
are trust-gated and sandboxed — the round-trip runs against a temp scan root
under a temp FAB7_SDLC_HOME, never the live project.
"""
import json
import os
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import extensions as ext  # noqa: E402


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(textwrap.dedent(content))


def _slurp(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def make_conforming_ext(root, name="acme-widget"):
    """Write a complete, conforming third-party extension tree under `root`.
    Passes L0-L4 with --force (a `path`-root ext is untrusted, so L3/L4 need it)."""
    _write(os.path.join(root, "extension.yaml"), f"""\
        name: {name}
        version: 0.1.0
        description: "A conforming third-party fixture extension"
        requires_core: ">=0.1"
        trust_tier: 1
        source: "acme/widget@a1b2c3d4e5f6"
        contributes:
          commands:
            - {{persona: capability_scout, command: widget, task: tasks/widget.md, alias: flat}}
          skill: skill/
    """)
    _write(os.path.join(root, "tasks", "widget.md"),
           "# Task: widget\n\nRun `python3 {ext}/scripts/widget.py` to do the thing.\n")
    _write(os.path.join(root, "skill", "SKILL.md"), """\
        ---
        name: acme-widget
        description: fixture
        ---

        # acme-widget

        ## Commands

        Does a thing.

        ## Degraded path

        When the widget binary is missing, commands report the gap and the run
        continues at the core floor.
    """)
    _write(os.path.join(root, "scripts", "widget.py"),
           "#!/usr/bin/env python3\nimport os\nprint('widget', os.getcwd())\n")
    _write(os.path.join(root, "tests", "test_widget.py"), """\
        import unittest


        class T(unittest.TestCase):
            def test_ok(self):
                self.assertTrue(True)


        if __name__ == "__main__":
            unittest.main()
    """)
    _write(os.path.join(root, "evals", "evals.json"), json.dumps({
        "evals": [{"id": 1, "name": "widget-marker",
                   "checks": [{"type": "artifact_exists", "path": "marker.txt"}]}]
    }))
    _write(os.path.join(root, "evals", "golden", "1", "marker.txt"), "ok\n")
    _write(os.path.join(root, "README.md"), "# acme-widget\n")
    return root


def _level(report, lid):
    return next(lv for lv in report["levels"] if lv["level"] == lid)


class TestConformingExtensionPasses(unittest.TestCase):
    def test_all_levels_pass_with_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            rep = ext.conform(path=root, force=True)
            self.assertEqual(rep["exit_code"], 0, rep)
            for lid in ("L0", "L1", "L2", "L3", "L4"):
                self.assertEqual(_level(rep, lid)["status"], "pass",
                                 f"{lid}: {_level(rep, lid)}")


class TestTrustGate(unittest.TestCase):
    def test_untrusted_runs_static_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            rep = ext.conform(path=root)  # no --force -> path root is untrusted
            self.assertFalse(rep["trusted"])
            self.assertEqual(_level(rep, "L3")["status"], "skip")
            self.assertEqual(_level(rep, "L4")["status"], "skip")
            self.assertFalse(_level(rep, "L3")["mandatory"])
            # exit is 0: all mandatory levels (L0-L2) pass; L3/L4 did not run
            self.assertEqual(rep["exit_code"], 0, rep)

    def test_force_marks_forced_and_runs_exec_levels(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            rep = ext.conform(path=root, force=True)
            self.assertTrue(rep["forced"])
            self.assertNotEqual(_level(rep, "L3")["status"], "skip")


class TestL0Manifest(unittest.TestCase):
    def test_unsatisfiable_requires_core_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            man = os.path.join(root, "extension.yaml")
            _write(man, _slurp(man).replace('requires_core: ">=0.1"',
                                                  'requires_core: ">=99.0"'))
            rep = ext.conform(path=root)
            self.assertEqual(_level(rep, "L0")["status"], "fail")

    def test_non_bundled_unpinned_source_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            man = os.path.join(root, "extension.yaml")
            _write(man, _slurp(man).replace('source: "acme/widget@a1b2c3d4e5f6"',
                                                  'source: "acme/widget@main"'))
            rep = ext.conform(path=root)
            l0 = _level(rep, "L0")
            self.assertEqual(l0["status"], "fail")
            self.assertTrue(any("sha-pinned" in c["name"] and c["status"] == "fail"
                                for c in l0["checks"]))


class TestL1Hygiene(unittest.TestCase):
    def test_bare_scripts_ref_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            _write(os.path.join(root, "tasks", "widget.md"),
                   "# widget\n\nRun `python3 scripts/widget.py`.\n")  # bare, no {ext}/
            rep = ext.conform(path=root)
            self.assertEqual(_level(rep, "L1")["status"], "fail")

    def test_ext_prefixed_ref_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            rep = ext.conform(path=root)
            self.assertEqual(_level(rep, "L1")["status"], "pass", _level(rep, "L1"))

    def test_core_import_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            _write(os.path.join(root, "scripts", "widget.py"),
                   "import validate_artifacts\nprint('x')\n")
            rep = ext.conform(path=root)
            self.assertEqual(_level(rep, "L1")["status"], "fail")

    def test_stray_state_entry_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            _write(os.path.join(root, "state.json"), "{}\n")
            rep = ext.conform(path=root)
            self.assertEqual(_level(rep, "L1")["status"], "fail")

    def test_self_write_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            _write(os.path.join(root, "scripts", "widget.py"),
                   "import os\n"
                   "open(os.path.join(os.path.dirname(__file__), 'x.txt'), 'w').write('x')\n")
            rep = ext.conform(path=root)
            l1 = _level(rep, "L1")
            self.assertEqual(l1["status"], "fail")
            self.assertTrue(any("writes into" in c["name"] and c["status"] == "fail"
                                for c in l1["checks"]))


class TestL2Algebra(unittest.TestCase):
    def test_unknown_slot_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            man = os.path.join(root, "extension.yaml")
            _write(man, _slurp(man) + "provides: [not-a-real-slot]\n")
            rep = ext.conform(path=root)
            self.assertEqual(_level(rep, "L2")["status"], "fail")

    def test_conforming_decorations_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            rep = ext.conform(path=root)
            self.assertEqual(_level(rep, "L2")["status"], "pass", _level(rep, "L2"))


class TestL3Behavior(unittest.TestCase):
    def test_missing_degraded_section_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            _write(os.path.join(root, "skill", "SKILL.md"),
                   "---\nname: x\ndescription: y\n---\n\n# x\n\n## Commands\n\nno degraded heading\n")
            rep = ext.conform(path=root, force=True)
            l3 = _level(rep, "L3")
            self.assertEqual(l3["status"], "fail")
            self.assertTrue(any("Degraded" in c["name"] and c["status"] == "fail"
                                for c in l3["checks"]))

    def test_round_trip_and_own_tests_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            l3 = _level(ext.conform(path=root, force=True), "L3")
            self.assertTrue(any("round-trip" in c["name"] and c["status"] == "pass"
                                for c in l3["checks"]))
            self.assertTrue(any("own tests" in c["name"] and c["status"] == "pass"
                                for c in l3["checks"]))

    def test_failing_own_tests_fail_l3(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            _write(os.path.join(root, "tests", "test_widget.py"),
                   "import unittest\n\n\nclass T(unittest.TestCase):\n"
                   "    def test_bad(self):\n        self.assertTrue(False)\n")
            rep = ext.conform(path=root, force=True)
            self.assertEqual(_level(rep, "L3")["status"], "fail")


class TestL4Evals(unittest.TestCase):
    def test_missing_evals_informational_for_path_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            os.remove(os.path.join(root, "evals", "evals.json"))
            rep = ext.conform(path=root, force=True)
            l4 = _level(rep, "L4")
            self.assertEqual(l4["status"], "fail")
            self.assertFalse(l4["mandatory"])       # path root -> informational
            self.assertEqual(rep["exit_code"], 0)   # informational failure never fails exit

    def test_present_and_passing_evals_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            self.assertEqual(_level(ext.conform(path=root, force=True), "L4")["status"], "pass")

    def test_output_only_eval_does_not_crash(self):
        # An output_matches check has no agent output in static mode -> it is
        # SKIPPED (not a crash); with no passing static check, L4 fails cleanly.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            _write(os.path.join(root, "evals", "evals.json"), json.dumps({
                "evals": [{"id": 1, "name": "x",
                           "checks": [{"type": "output_matches", "pattern": "ok"}]}]
            }))
            rep = ext.conform(path=root, force=True)  # must not raise
            self.assertEqual(_level(rep, "L4")["status"], "fail")

    def test_mandatory_when_bundled(self):
        # The mandatory-for-bundled flag is a property of the level builder.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_conforming_ext(os.path.join(tmp, "acme-widget"))
            os.remove(os.path.join(root, "evals", "evals.json"))
            e = ext._conform_target(path=root)
            self.assertTrue(ext._conform_l4(e, mandatory=True)["mandatory"])
            self.assertEqual(ext._conform_l4(e, mandatory=True)["status"], "fail")


class TestBundledExtensionsStaticPass(unittest.TestCase):
    """The bundled reference extensions pass every STATIC level today (L0-L2);
    L3 degraded-heading + L4 evals are the STORY-026 retrofit, so a full bundled
    conform is expected RED until then (CI runs conform non-blocking meanwhile)."""

    def test_bundled_pass_l0_l2(self):
        for name in ("code-graph", "skills-discover"):
            rep = ext.conform(name=name)
            for lid in ("L0", "L1", "L2"):
                self.assertEqual(_level(rep, lid)["status"], "pass",
                                 f"{name} {lid}: {_level(rep, lid)}")


class TestNotFound(unittest.TestCase):
    def test_unknown_name(self):
        rep = ext.conform(name="no-such-ext-xyz")
        self.assertEqual(rep["exit_code"], 2)
        self.assertIn("error", rep)


if __name__ == "__main__":
    unittest.main()
