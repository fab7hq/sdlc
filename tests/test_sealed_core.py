"""STORY-010 — sealed-core sweep: core surfaces name no bundled extension, and
every strengthening/provider capability stays reachable via slot resolution.

Two guards:
  * TestSealedCoreGrepInvariant (AC5) — a bundled extension can be renamed,
    replaced, or dropped without touching a core file. Any regression that
    re-hardcodes a member name (or the old find-skills binding tokens) into a
    core surface fails CI, not review.
  * TestCapabilityWiringNoRegression (AC6) — the real bundled manifests fill the
    slots core prose now asks for, so the sweep changed wording, not behavior.
"""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --------------------------------------------------------------------------- #
# What "core surface" means for the invariant: the files an agent loads to run
# the lifecycle, plus the installer and the persona registry. Extension names
# are allowed to appear ONLY in generated adapter/state output and in design
# history — so these are deliberately EXEMPT:
#   docs/                       design doc; §9 roadmap may name reference exts
#   ext/                        the extensions themselves
#   tests/                      a test must be free to name what it exercises
#   .github/                    CI integration test asserts ext/ ships
#   .claude/ .codex/ .cursor/   generated per-install adapters
#   .fab7/                      run state (incl. the generated extensions index)
#   CHANGELOG.md                dated release history — names members as
#                               historical fact, like docs §9, not runtime prose
# --------------------------------------------------------------------------- #
CORE_FILES = ["SKILL.md", "README.md", "install.sh"]
CORE_DIRS = ["tasks", "references", "checklists", "config", "scripts",
             "agents", "hooks", "evals"]
CORE_GLOB_EXT = (".md", ".yaml", ".yml", ".py", ".sh", ".json")

# Tokens no core surface may contain: every bundled extension id (discovered from
# ext/, so a new bundled extension is covered automatically), plus the find-skills
# binding tokens the sweep removed (FOLLOWUP-EXT-3). Core names a *slot*, never
# these.
def _bundled_names():
    ext_root = os.path.join(ROOT, "ext")
    return sorted(
        d for d in os.listdir(ext_root)
        if os.path.isfile(os.path.join(ext_root, d, "extension.yaml"))
    )


BINDING_TOKENS = ["find-skills", "npx skills", "skills.sh"]


def _core_surface_paths():
    paths = []
    for rel in CORE_FILES:
        p = os.path.join(ROOT, rel)
        if os.path.isfile(p):
            paths.append(p)
    for d in CORE_DIRS:
        base = os.path.join(ROOT, d)
        for dirpath, _dirs, files in os.walk(base):
            for f in files:
                if f.endswith(CORE_GLOB_EXT):
                    paths.append(os.path.join(dirpath, f))
    return paths


class TestSealedCoreGrepInvariant(unittest.TestCase):
    def test_no_bundled_extension_name_in_core(self):
        tokens = _bundled_names() + BINDING_TOKENS
        self.assertIn("code-graph", tokens)          # the discovery actually found the exts
        self.assertIn("skills-discover", tokens)
        offenders = []
        for path in _core_surface_paths():
            with open(path, encoding="utf-8") as fh:
                for lineno, line in enumerate(fh, 1):
                    for tok in tokens:
                        if tok in line:
                            rel = os.path.relpath(path, ROOT)
                            offenders.append(f"{rel}:{lineno}: names {tok!r}: {line.strip()}")
        self.assertEqual(
            offenders, [],
            "core surface names a bundled extension or its binding "
            "(sealed core §1 corollary 3 — use a capability slot):\n" + "\n".join(offenders),
        )


class TestCapabilityWiringNoRegression(unittest.TestCase):
    """The real bundled manifests fill the slots core prose asks for."""

    def _bundled_resolver(self):
        import sys
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import extensions as ext  # noqa: PLC0415
        roots = [("bundled", os.path.join(ROOT, "ext"))]
        enabled = [e for e in ext.apply_enablement(ext.scan(roots), {}, {}) if e["enabled"]]
        slots, contested = ext.resolve_slots(enabled)
        aliases, *_ = ext.resolve_aliases(enabled, {}, ext.core_command_names())
        return ext.Resolver(enabled, aliases, slots), slots, contested

    def test_discovery_provider_slot_is_filled(self):
        # discover-skills / decorate-roles ask for `resolve --slot discovery-provider`
        resolver, slots, contested = self._bundled_resolver()
        self.assertEqual(slots.get("discovery-provider"), "skills-discover")
        self.assertNotIn("discovery-provider", [s for s, _ in contested])
        r = resolver.resolve_slot("discovery-provider")
        self.assertIsNotNone(r)
        self.assertEqual(r["ext"], "skills-discover")
        self.assertTrue(any(c["command"] == "find-skills" for c in r["commands"]))

    def test_g2_scope_strengthening_reachable(self):
        # gate-check / slice-stories ask for `strengthens --gate G2_SCOPE`
        resolver, _, _ = self._bundled_resolver()
        checks = resolver.strengthens_for_gate("G2_SCOPE")
        self.assertTrue(checks, "G2_SCOPE strengthening must stay reachable via slot resolution")
        self.assertTrue(all("{ext}" not in c["check"] for c in checks))

    def test_blast_radius_evidence_reachable(self):
        # route / risk-profile / sink-scan / review-diff / slice-stories ask for
        # `strengthens --input blast-radius` (the blast-radius evidence command)
        resolver, _, _ = self._bundled_resolver()
        inps = resolver.strengthens_inputs("blast-radius")
        self.assertTrue(inps, "blast-radius evidence command must stay reachable via slot resolution")
        self.assertTrue(all("{ext}" not in i["command"] for i in inps))


if __name__ == "__main__":
    unittest.main()
