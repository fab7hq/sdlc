"""STORY-005 — ext/skills-discover: the bundled discovery-provider extension.

Proves the extraction against the M1 mechanism and the §9 bootstrap rule:
valid tier-1 manifest + default enablement, a self-contained engine (no core
imports) whose provider quality screen/rank are pure, {ext}-addressed lint-clean
tasks, that GOVERNANCE stays core (gate + manifest + attachment), and that the
disabled path degrades to inspection-only without touching core.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

EXT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # ext/skills-discover
EXT_SCRIPTS = os.path.join(EXT_ROOT, "scripts")
REPO_ROOT = os.path.dirname(os.path.dirname(EXT_ROOT))                    # repo root
CORE_SCRIPTS = os.path.join(REPO_ROOT, "scripts")

sys.path.insert(0, CORE_SCRIPTS)   # for validate_artifacts / extensions / gen
sys.path.insert(0, EXT_SCRIPTS)    # for the engine under test
import find_skills  # noqa: E402  (the extension engine under test)

FIND_SKILLS_PY = os.path.join(EXT_SCRIPTS, "find_skills.py")
MANIFEST = os.path.join(EXT_ROOT, "extension.yaml")
BUNDLED_ROOTS = [("bundled", os.path.join(REPO_ROOT, "ext")),
                 ("user", "/nope-u"), ("project", "/nope-p")]


# --------------------------------------------------------------------------- #
# AC1 — valid tier-1 bundled manifest, discovered + default-enabled
# --------------------------------------------------------------------------- #
class TestManifest(unittest.TestCase):
    def test_manifest_passes_core_validator(self):
        import validate_artifacts as va
        problems = va.validate_one(MANIFEST, "extension")
        self.assertEqual(problems, [], f"manifest invalid: {problems}")

    def test_scanner_default_enables_from_bundled_root(self):
        import extensions as ext
        found = ext.apply_enablement(ext.scan(BUNDLED_ROOTS), config={}, env={})
        sd = next((e for e in found if e["name"] == "skills-discover"), None)
        self.assertIsNotNone(sd, "skills-discover not discovered in bundled root")
        self.assertTrue(sd["enabled"], f"skills-discover not enabled: {sd['reason']}")
        self.assertEqual(sd["root_kind"], "bundled")
        self.assertEqual(sd["tier"], 1, "should be tier 1 (commands + knowledge, no code)")

    def test_flat_aliases_granted_uncontested(self):
        import extensions as ext
        enabled = [e for e in ext.apply_enablement(ext.scan(BUNDLED_ROOTS), config={}, env={})
                   if e["enabled"]]
        core = ext.core_command_names()
        for cmd in ("find-skills", "install-skill"):
            self.assertNotIn(cmd, core, f"{cmd!r} must NOT be a core command name")
        aliases, contested, denies, _ = ext.resolve_aliases(enabled, {}, core)
        for cmd in ("find-skills", "install-skill"):
            self.assertEqual(aliases.get(cmd), "skills-discover",
                             f"flat alias {cmd!r} not granted to skills-discover")
        self.assertEqual(contested, [], f"unexpected alias contention: {contested}")


# --------------------------------------------------------------------------- #
# AC2 — self-contained engine (no core imports) + provider binding lives here
# --------------------------------------------------------------------------- #
class TestSelfContained(unittest.TestCase):
    def test_no_core_module_imported(self):
        code = (
            "import sys; sys.path.insert(0, %r); import find_skills;"
            "bad=[m for m in ('validate_artifacts','registry','extensions','gen')"
            " if m in sys.modules]; print(','.join(bad))" % EXT_SCRIPTS
        )
        out = subprocess.run([sys.executable, "-c", code],
                             capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "",
                         f"engine imported core modules: {out.stdout!r}")

    def test_defaults_come_from_config(self):
        d = find_skills.defaults()
        self.assertEqual(d["quality_bar"]["install_count_min"], 1000)
        self.assertEqual(d["quality_bar"]["stars_min"], 100)
        self.assertIn("vercel-labs", d["owner_allowlist"])
        self.assertTrue(d["search_cmd"].startswith("npx skills"))
        self.assertTrue(d["install_cmd"].startswith("npx skills"))

    def test_env_overrides_quality_bar(self):
        os.environ["FAB7_SDLC_EXT_SKILLS_DISCOVER_INSTALL_MIN"] = "5000"
        try:
            self.assertEqual(find_skills.defaults()["quality_bar"]["install_count_min"], 5000)
        finally:
            del os.environ["FAB7_SDLC_EXT_SKILLS_DISCOVER_INSTALL_MIN"]

    def test_defaults_cli(self):
        out = subprocess.run([sys.executable, FIND_SKILLS_PY, "defaults"],
                             capture_output=True, text=True, check=True)
        self.assertIn("find-skills", out.stdout)


# --------------------------------------------------------------------------- #
# AC2 — the provider quality pre-screen + rank are pure and deterministic
# --------------------------------------------------------------------------- #
class TestQualityScreen(unittest.TestCase):
    def _cands(self):
        return [
            {"source": "vercel-labs/skills@nextjs", "install_count": 5000, "stars": 800},
            {"source": "randomguy/thing@x", "install_count": 9999, "stars": 900},   # bad owner
            {"source": "anthropics/skills@sec", "install_count": 40, "stars": 500}, # low installs
            {"source": "microsoft/skills@test", "install_count": 3000, "stars": 10},# low stars
        ]

    def test_quality_filter_keeps_good_rejects_bad(self):
        kept, rejected = find_skills.quality_filter(self._cands())
        kept_sources = {c["source"] for c in kept}
        self.assertEqual(kept_sources, {"vercel-labs/skills@nextjs"})
        reasons = {r["source"]: r["rejected_reason"] for r in rejected}
        self.assertIn("not on allowlist", reasons["randomguy/thing@x"])
        self.assertIn("install_count", reasons["anthropics/skills@sec"])
        self.assertIn("stars", reasons["microsoft/skills@test"])

    def test_rank_orders_allowlisted_then_installs(self):
        cands = [
            {"source": "vercel-labs/a@1", "install_count": 1000, "stars": 100},
            {"source": "vercel-labs/b@1", "install_count": 8000, "stars": 100},
            {"source": "outsider/c@1", "install_count": 99999, "stars": 999},
        ]
        ranked = find_skills.rank(cands)
        self.assertEqual(ranked[0]["source"], "vercel-labs/b@1")  # allowlisted + most installs
        self.assertEqual(ranked[-1]["source"], "outsider/c@1")    # non-allowlisted sinks


# --------------------------------------------------------------------------- #
# AC2/AC5 — ext tasks are {ext}-addressed and lint-clean
# --------------------------------------------------------------------------- #
class TestTasksLint(unittest.TestCase):
    def test_task_files_have_no_relative_self_refs(self):
        import gen
        for name in ("find-skills.md", "install-skill.md"):
            with open(os.path.join(EXT_ROOT, "tasks", name), encoding="utf-8") as fh:
                bad = gen.lint_task_file(fh.read())
            self.assertEqual(bad, [], f"{name} has relative self-references: {bad}")


# --------------------------------------------------------------------------- #
# AC3 — governance stays core (the §9 bootstrap rule)
# --------------------------------------------------------------------------- #
class TestGovernanceStaysCore(unittest.TestCase):
    def test_extension_contributes_no_artifact_type(self):
        # The skills manifest is core-owned; the extension must NOT register a
        # skills-manifest (or any) artifact type/validator.
        import extensions as ext
        enabled = [e for e in ext.apply_enablement(ext.scan(BUNDLED_ROOTS), config={}, env={})
                   if e["enabled"]]
        resolver = ext.Resolver(enabled, {})
        self.assertIsNone(resolver.resolve_artifact_type("skills-manifest"))
        sd = next(e for e in enabled if e["name"] == "skills-discover")
        self.assertFalse((sd["manifest"].get("contributes") or {}).get("artifacts"),
                         "skills-discover must contribute no artifact types (governance stays core)")

    def test_core_still_owns_governance_commands(self):
        import extensions as ext
        core = ext.core_command_names()
        for cmd in ("discover-skills", "rank-skills", "decorate-roles"):
            self.assertIn(cmd, core, f"core must keep the governance command {cmd!r}")

    def test_core_validator_still_owns_skills_manifest(self):
        import validate_artifacts as va
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "manifest.yaml")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(
                    'version: 1\n'
                    'discovered_at: "2026-01-01T00:00:00Z"\n'
                    'skills:\n'
                    '  - name: "nextjs"\n'
                    '    source: "vercel-labs/skills@nextjs"\n'
                    '    install_count: 5000\n'
                    '    stars: 800\n'
                    '    status: "approved"\n'
                    '    decorates: ["persona:solution_architect"]\n'  # component address (STORY-023)
                    '    phase: "design"\n'
                    '    trust_decision:\n'
                    '      decided_by: "brian"\n'
                    '      decided_at: "2026-01-02T00:00:00Z"\n'
                )
            self.assertEqual(va.validate_one(p, "skills-manifest"), [])


# --------------------------------------------------------------------------- #
# AC4 — default install resolves the provider; disabled degrades to inspection
# --------------------------------------------------------------------------- #
class TestEnablementPaths(unittest.TestCase):
    def test_enabled_resolves_provider_commands(self):
        import extensions as ext
        report = ext.apply_enablement(ext.scan(BUNDLED_ROOTS), config={}, env={})
        enabled = [e for e in report if e["enabled"]]
        aliases, _, _, _ = ext.resolve_aliases(enabled, {}, ext.core_command_names())
        resolver = ext.Resolver(enabled, aliases)
        r = resolver.resolve_command("skills-discover:find-skills")
        self.assertIsNotNone(r, "enabled extension must resolve its canonical command")
        self.assertTrue(r["task"].endswith("ext/skills-discover/tasks/find-skills.md"))
        self.assertTrue(os.path.isabs(r["task"]), "{ext} must expand to an absolute path")
        # flat alias resolves too
        self.assertIsNotNone(resolver.resolve_command("find-skills"))

    def test_disabled_degrades_to_core_only(self):
        import extensions as ext
        report = ext.apply_enablement(ext.scan(BUNDLED_ROOTS),
                                      config={"disabled": ["skills-discover"]}, env={})
        sd = next(e for e in report if e["name"] == "skills-discover")
        self.assertFalse(sd["enabled"])
        enabled = [e for e in report if e["enabled"]]
        aliases, _, _, _ = ext.resolve_aliases(enabled, {}, ext.core_command_names())
        resolver = ext.Resolver(enabled, aliases)
        self.assertIsNone(resolver.resolve_command("skills-discover:find-skills"))
        self.assertIsNone(resolver.resolve_command("find-skills"))

    def test_core_discovery_tasks_stay_provider_neutral_on_disk(self):
        # Core keeps discover/rank/decorate as tasks; they must not name the
        # third-party binding any more (that moved to the extension).
        for name in ("discover-skills.md", "rank-skills.md", "decorate-roles.md"):
            with open(os.path.join(REPO_ROOT, "tasks", name), encoding="utf-8") as fh:
                text = fh.read().lower()
            self.assertNotIn("npx skills", text, f"{name} still names npx skills")
            self.assertNotIn("skills.sh", text, f"{name} still names skills.sh")
            self.assertNotIn("find-skills", text, f"{name} still names find-skills")


# --------------------------------------------------------------------------- #
# AC5 — committed index lists skills-discover; deterministic, no {ext}/abs leak
# --------------------------------------------------------------------------- #
class TestExtensionsIndex(unittest.TestCase):
    def test_index_body_lists_skills_discover(self):
        import gen
        bundled, aliases = gen.bundled_enabled()
        body = gen.extensions_index_body(bundled, aliases)
        self.assertIn("skills-discover", body)
        self.assertIn("/fab7-sdlc:find-skills", body)      # flat alias granted
        self.assertIn("/fab7-sdlc:install-skill", body)
        self.assertNotIn("{ext}", body, "no literal {ext} token may leak into the index")
        self.assertNotIn(REPO_ROOT, body, "no absolute path may leak into the committed index")


if __name__ == "__main__":
    unittest.main()
