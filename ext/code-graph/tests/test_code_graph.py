"""STORY-006 — ext/code-graph: the bundled reference extension.

Proves the extraction against the M1 mechanism: valid manifest + default
enablement, a self-contained engine (no core imports) with state confined to
x/code-graph/, {ext}-addressed lint-clean tasks, a reversible setup/teardown,
and a self-contained seams validator.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

EXT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # ext/code-graph
EXT_SCRIPTS = os.path.join(EXT_ROOT, "scripts")
REPO_ROOT = os.path.dirname(os.path.dirname(EXT_ROOT))                    # repo root
CORE_SCRIPTS = os.path.join(REPO_ROOT, "scripts")

# Core and the extension both define a module named `graph`; the extension's
# must win here. In real runtime there is no collision — the runner invokes
# `python3 {ext}/scripts/graph.py`, so only the ext scripts dir is on sys.path.
sys.path.insert(0, CORE_SCRIPTS)   # for validate_artifacts / extensions / gen
sys.path.insert(0, EXT_SCRIPTS)    # index 0 -> ext's graph.py shadows core's
import graph  # noqa: E402  (the extension engine under test)

GRAPH_PY = os.path.join(EXT_SCRIPTS, "graph.py")
SETUP_PY = os.path.join(EXT_SCRIPTS, "setup.py")
SEAMS_PY = os.path.join(EXT_SCRIPTS, "validate_seams.py")
MANIFEST = os.path.join(EXT_ROOT, "extension.yaml")


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _sample_project(root):
    _write(os.path.join(root, "pkg", "a.py"), "def helper(x):\n    return x + 1\n")
    _write(os.path.join(root, "pkg", "b.py"),
           "from pkg.a import helper\ndef caller():\n    return helper(41)\n")
    _write(os.path.join(root, "pkg", "iso.py"), "def lonely():\n    return 7\n")


# --------------------------------------------------------------------------- #
# AC1 — valid bundled manifest, discovered + default-enabled by the scanner
# --------------------------------------------------------------------------- #
class TestManifest(unittest.TestCase):
    def test_manifest_passes_core_validator(self):
        import validate_artifacts as va
        problems = va.validate_one(MANIFEST, "extension")
        self.assertEqual(problems, [], f"manifest invalid: {problems}")

    def test_scanner_default_enables_from_bundled_root(self):
        import extensions as ext
        roots = [("bundled", os.path.join(REPO_ROOT, "ext")),
                 ("user", "/nope-u"), ("project", "/nope-p")]
        found = ext.apply_enablement(ext.scan(roots), config={}, env={})
        cg = next((e for e in found if e["name"] == "code-graph"), None)
        self.assertIsNotNone(cg, "code-graph not discovered in bundled root")
        self.assertTrue(cg["enabled"], f"code-graph not enabled: {cg['reason']}")
        self.assertEqual(cg["root_kind"], "bundled")
        self.assertEqual(cg["tier"], 2)

    def test_flat_alias_granted_after_core_extraction(self):
        # STORY-007 flip: core no longer owns explore/map-code/discover-seams, so
        # the extension's uncontested flat-alias requests are now GRANTED (§4.3
        # rule 2). Before extraction (STORY-006) these were denied as core-owned.
        import extensions as ext
        roots = [("bundled", os.path.join(REPO_ROOT, "ext")),
                 ("user", "/nope-u"), ("project", "/nope-p")]
        enabled = [e for e in ext.apply_enablement(ext.scan(roots), config={}, env={})
                   if e["enabled"]]
        core = ext.core_command_names()
        self.assertNotIn("explore", core, "core still owns 'explore' — extraction incomplete")
        aliases, contested, denies, _ = ext.resolve_aliases(enabled, {}, core)
        for cmd in ("explore", "map-code", "discover-seams"):
            self.assertEqual(aliases.get(cmd), "code-graph",
                             f"flat alias {cmd!r} not granted after extraction")


# --------------------------------------------------------------------------- #
# AC2 — self-contained engine: no core imports, registry read as data
# --------------------------------------------------------------------------- #
class TestSelfContained(unittest.TestCase):
    def test_no_core_module_imported(self):
        # Fresh interpreter so nothing another test imported leaks in.
        code = (
            "import sys; sys.path.insert(0, %r); import graph;"
            "bad=[m for m in ('validate_artifacts','registry','extensions','gen')"
            " if m in sys.modules]; print(','.join(bad))" % EXT_SCRIPTS
        )
        out = subprocess.run([sys.executable, "-c", code],
                             capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "",
                         f"engine imported core modules: {out.stdout!r}")

    def test_reads_registry_as_data(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as repo:
            _sample_project(repo)
            _write(os.path.join(home, "registry.yaml"),
                   'version: 1\nprojects:\n  - name: "sample"\n'
                   f'    path: "{repo}"\n    targets: "claude"\n'
                   '    registered_at: "2026-01-01T00:00:00Z"\n')
            env = dict(os.environ, FAB7_SDLC_HOME=home)
            out = subprocess.run([sys.executable, GRAPH_PY, "workspace"],
                                 capture_output=True, text=True, env=env, check=True)
            self.assertIn("sample", out.stdout)
            # Superset state lands under the namespaced global dir, not ~/.fab7/sdlc/graph.
            self.assertTrue(os.path.isdir(os.path.join(home, "x", "code-graph", "workspace")))
            self.assertFalse(os.path.exists(os.path.join(home, "graph")))


# --------------------------------------------------------------------------- #
# AC3 — state only under x/ dirs; AC2 — queries work
# --------------------------------------------------------------------------- #
class TestEngineQueries(unittest.TestCase):
    def test_build_writes_only_x_dir(self):
        with tempfile.TemporaryDirectory() as repo:
            _sample_project(repo)
            info = graph.build(repo)
            self.assertEqual(info["status"], "fresh")
            self.assertEqual(info["db_path"], ".fab7/sdlc/x/code-graph/index.json")
            self.assertTrue(os.path.exists(os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "index.json")))
            # additive: never touches core's .fab7/sdlc/graph/
            self.assertFalse(os.path.exists(os.path.join(repo, ".fab7/sdlc", "graph")))

    def test_blast_radius_reaches_caller(self):
        with tempfile.TemporaryDirectory() as repo:
            _sample_project(repo)
            graph.build(repo)
            impacted = graph.blast_radius(["pkg/a.py"], repo)
            self.assertIn("pkg/b.py", impacted)
            self.assertNotIn("pkg/iso.py", impacted)

    def test_disjoint_detects_symbol_collision(self):
        with tempfile.TemporaryDirectory() as repo:
            _sample_project(repo)
            graph.build(repo)
            ok, reason = graph.disjoint(["pkg/a.py"], ["pkg/b.py"], repo)
            self.assertFalse(ok, reason)
            ok2, _ = graph.disjoint(["pkg/a.py"], ["pkg/iso.py"], repo)
            self.assertTrue(ok2)

    def test_symbols_and_explore(self):
        with tempfile.TemporaryDirectory() as repo:
            _sample_project(repo)
            idx = graph.build_scan_index(repo)
            results = graph.explore("helper", idx)
            self.assertTrue(any(r["symbol"] == "helper" for r in results))

    def test_engine_preference_resolution(self):
        with tempfile.TemporaryDirectory() as repo:
            # env wins
            os.environ["FAB7_SDLC_EXT_CODE_GRAPH_ENGINE"] = "none"
            try:
                self.assertEqual(graph.preferred_provider(repo), "none")
                info = graph.build(repo)
                self.assertEqual(info["status"], "disabled")
            finally:
                del os.environ["FAB7_SDLC_EXT_CODE_GRAPH_ENGINE"]
            # project engine file
            _write(os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "engine"), "scan\n")
            self.assertEqual(graph.preferred_provider(repo), "scan")


# --------------------------------------------------------------------------- #
# AC5 — tasks are {ext}-addressed and lint-clean
# --------------------------------------------------------------------------- #
class TestTasksLint(unittest.TestCase):
    def test_task_files_have_no_relative_self_refs(self):
        import gen
        for name in ("explore.md", "map-code.md", "discover-seams.md"):
            with open(os.path.join(EXT_ROOT, "tasks", name), encoding="utf-8") as fh:
                bad = gen.lint_task_file(fh.read())
            self.assertEqual(bad, [], f"{name} has relative self-references: {bad}")


# --------------------------------------------------------------------------- #
# AC4 — setup / teardown round-trip is reversible and non-destructive
# --------------------------------------------------------------------------- #
class TestSetupTeardown(unittest.TestCase):
    def _run(self, args, cwd):
        return subprocess.run([sys.executable, SETUP_PY, *args],
                              capture_output=True, text=True, cwd=cwd, check=True)

    def test_setup_records_then_teardown_reverses(self):
        with tempfile.TemporaryDirectory() as repo:
            engine_file = os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "engine")
            self._run(["--engine", "scan"], repo)
            self.assertTrue(os.path.isfile(engine_file))
            with open(engine_file, encoding="utf-8") as fh:
                self.assertEqual(fh.read().strip(), "scan")
            self._run(["--remove"], repo)
            self.assertFalse(os.path.exists(engine_file))
            # empty state dir is pruned
            self.assertFalse(os.path.exists(os.path.join(repo, ".fab7/sdlc", "x", "code-graph")))

    def test_teardown_preserves_built_index(self):
        with tempfile.TemporaryDirectory() as repo:
            self._run(["--engine", "scan"], repo)
            idx = os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "index.json")
            _write(idx, "{}")   # simulate a built index alongside the engine pref
            self._run(["--remove"], repo)
            self.assertTrue(os.path.exists(idx), "teardown destroyed the built index")

    def test_enable_via_runner_no_decider_for_bundled(self):
        # Bundled trust: enabling code-graph needs no named decider, and setup runs.
        import extensions as ext
        with tempfile.TemporaryDirectory() as proj:
            os.makedirs(os.path.join(proj, ".fab7/sdlc"))
            roots = ext.default_roots(proj)  # bundled = repo ext/, real
            ext_obj, results = ext.enable("code-graph", project_root=proj, roots=roots)
            self.assertEqual(ext_obj["root_kind"], "bundled")
            self.assertTrue(all(r.get("returncode") in (0, None) for r in results))
            self.assertTrue(os.path.isfile(
                os.path.join(proj, ".fab7/sdlc", "x", "code-graph", "engine")))


# --------------------------------------------------------------------------- #
# STORY-007 AC4 — setup adopts legacy core state (extraction invisible, §10.5)
# --------------------------------------------------------------------------- #
class TestLegacyAdoption(unittest.TestCase):
    def _run(self, args, cwd, home):
        env = dict(os.environ, FAB7_SDLC_HOME=home)
        return subprocess.run([sys.executable, SETUP_PY, *args],
                              capture_output=True, text=True, cwd=cwd, env=env, check=True)

    def test_adopts_legacy_provider_and_state(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as home:
            # Simulate a pre-extraction core install: provider pref + built index.
            _write(os.path.join(repo, ".fab7/sdlc", "graph.provider"), "codegraph\n")
            _write(os.path.join(repo, ".fab7/sdlc", "graph", "index.json"), '{"legacy": true}')
            _write(os.path.join(repo, ".fab7/sdlc", "graph", "manifest.yaml"), "provider: codegraph\n")
            _write(os.path.join(home, "graph", "workspace", ".keep"), "")
            _write(os.path.join(home, "graph", "index.json"), '{"superset": true}')

            # Enable with the manifest default engine (scan); adoption overrides it.
            out = self._run(["--engine", "scan"], repo, home)
            self.assertIn("adopted legacy provider 'codegraph'", out.stdout)

            # Provider preference carried into the engine (invisible: user's choice kept).
            eng = os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "engine")
            with open(eng, encoding="utf-8") as fh:
                self.assertEqual(fh.read().strip(), "codegraph")

            # Built project + global index moved into the namespaced dirs.
            self.assertTrue(os.path.exists(
                os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "index.json")))
            self.assertTrue(os.path.exists(
                os.path.join(home, "x", "code-graph", "workspace", ".keep")))
            self.assertTrue(os.path.exists(
                os.path.join(home, "x", "code-graph", "index.json")))

            # Legacy dirs + provider file retired.
            self.assertFalse(os.path.exists(os.path.join(repo, ".fab7/sdlc", "graph")))
            self.assertFalse(os.path.exists(os.path.join(repo, ".fab7/sdlc", "graph.provider")))
            self.assertFalse(os.path.exists(os.path.join(home, "graph")))

    def test_adoption_is_nondestructive_and_idempotent(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as home:
            # Extension already has its own newer index; legacy also present.
            _write(os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "index.json"), '{"new": true}')
            _write(os.path.join(repo, ".fab7/sdlc", "graph", "index.json"), '{"legacy": true}')
            _write(os.path.join(repo, ".fab7/sdlc", "graph", "seams.yaml"), "version: 1\n")
            self._run(["--engine", "scan"], repo, home)
            # The extension's own index is never clobbered.
            with open(os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "index.json"), encoding="utf-8") as fh:
                self.assertIn("new", fh.read())
            # A legacy-only file (seams.yaml) still fills the gap in the ext dir.
            self.assertTrue(os.path.exists(
                os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "seams.yaml")))
            # Non-destructive: the conflicting legacy index.json is NOT deleted —
            # it stays under .fab7/sdlc/graph/ rather than clobbering the ext's own.
            with open(os.path.join(repo, ".fab7/sdlc", "graph", "index.json"), encoding="utf-8") as fh:
                self.assertIn("legacy", fh.read())
            # Re-running is idempotent — no crash, ext index still intact.
            self._run(["--engine", "scan"], repo, home)
            with open(os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "index.json"), encoding="utf-8") as fh:
                self.assertIn("new", fh.read())

    def test_teardown_after_adoption_keeps_adopted_index(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as home:
            _write(os.path.join(repo, ".fab7/sdlc", "graph.provider"), "scan\n")
            _write(os.path.join(repo, ".fab7/sdlc", "graph", "index.json"), '{"legacy": true}')
            self._run(["--engine", "scan"], repo, home)
            adopted = os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "index.json")
            self.assertTrue(os.path.exists(adopted))
            # Teardown reverses only setup's engine write, never adopted user data.
            self._run(["--remove"], repo, home)
            self.assertFalse(os.path.exists(os.path.join(repo, ".fab7/sdlc", "x", "code-graph", "engine")))
            self.assertTrue(os.path.exists(adopted), "teardown destroyed the adopted index")


# --------------------------------------------------------------------------- #
# AC6 — self-contained seams validator
# --------------------------------------------------------------------------- #
class TestSeamsValidator(unittest.TestCase):
    def _run(self, path):
        return subprocess.run([sys.executable, SEAMS_PY, path],
                              capture_output=True, text=True)

    def test_valid_proposed_seam_passes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "seams.yaml")
            _write(p,
                   'version: 1\n'
                   'discovered_at: "2026-01-01T00:00:00Z"\n'
                   'seams:\n'
                   '  - id: "orders-db"\n'
                   '    kind: "shared-db"\n'
                   '    endpoints: ["svc-a", "svc-b"]\n'
                   '    evidence: ["svc-a defines table orders; svc-b queries it"]\n'
                   '    status: "proposed"\n'
                   '    trust_decision: "pending"\n')
            self.assertEqual(self._run(p).returncode, 0)

    def test_confirmed_seam_without_decider_fails(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "seams.yaml")
            _write(p,
                   'version: 1\n'
                   'discovered_at: "2026-01-01T00:00:00Z"\n'
                   'seams:\n'
                   '  - id: "orders-db"\n'
                   '    kind: "shared-db"\n'
                   '    endpoints: ["svc-a", "svc-b"]\n'
                   '    evidence: ["table orders"]\n'
                   '    status: "confirmed"\n'
                   '    trust_decision:\n'
                   '      decided_by: ""\n')
            r = self._run(p)
            self.assertEqual(r.returncode, 1)
            self.assertIn("trust_decision.decided_by", r.stderr)

    def test_bad_kind_fails(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "seams.yaml")
            _write(p,
                   'version: 1\n'
                   'discovered_at: "2026-01-01T00:00:00Z"\n'
                   'seams:\n'
                   '  - id: "x"\n'
                   '    kind: "carrier-pigeon"\n'
                   '    endpoints: ["a", "b"]\n'
                   '    evidence: ["e"]\n'
                   '    status: "proposed"\n'
                   '    trust_decision: "pending"\n')
            self.assertEqual(self._run(p).returncode, 1)


if __name__ == "__main__":
    unittest.main()
