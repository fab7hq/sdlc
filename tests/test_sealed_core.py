"""STORY-010 — sealed-core sweep: core surfaces name no bundled extension, and
every strengthening/provider capability stays reachable via slot resolution.
STORY-022 — the one-idiom sweep: core prose consults extensions through exactly
one CLI shape (`decorations --target <kind>:<id>`); the v1 incantations were
banned from core prose so a legacy form could never creep back into a task file.
STORY-027 — straight to v2: those v1 CLI forms are REMOVED (no alias survives), so
the ban widens from PROSE-only to EVERY runtime surface (core scripts, ext/,
docs/) — the spellings can never reappear because they no longer exist to alias.

Guards:
  * TestSealedCoreGrepInvariant (STORY-010 AC5) — a bundled extension can be
    renamed, replaced, or dropped without touching a core file. Any regression
    that re-hardcodes a member name (or the old find-skills binding tokens) into
    a core surface fails CI, not review.
  * TestOneIdiomGuard (STORY-022 AC3 / STORY-027 AC3) — the three removed v1
    incantation strings are banned from EVERY runtime surface: core files+dirs
    (SKILL.md, README.md, install.sh, tasks/, references/, checklists/, config/,
    scripts/, agents/, hooks/, evals/) PLUS ext/ and docs/. tests/ is exempt (this
    file DEFINES the ban list) and generated adapter/state trees + CHANGELOG
    (historical) are exempt like the sealed-core invariant. `run-checks --gate` is
    the strengthening RUNNER, not a banned lookup, and survives (the ban strings
    carry their `resolve`/`strengthens` subcommand, so `run-checks --gate` never
    matches).
  * TestCapabilityWiringNoRegression (STORY-010 AC6 / STORY-022 AC5) — the real
    bundled manifests fill the slots core prose now asks for, expressed through
    the `decorations(...)` idiom, so the sweep changed wording, not behavior.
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


# --------------------------------------------------------------------------- #
# STORY-022/027 one-idiom guard. These v1 CLI query forms were REMOVED in
# STORY-027 (no alias survives), so they are banned from EVERY runtime surface —
# not just prose. Each string carries its subcommand, so `run-checks --gate` (the
# strengthening runner, §6) is NOT matched by `strengthens --gate`, and the
# `strengthens:` manifest sugar key / `strengthens_for_gate` internal method
# (no space+flag) never match. Scanned surfaces = the sealed-core set + ext/ +
# docs/. tests/ is exempt (this file defines the ban list); generated adapter/
# state trees + CHANGELOG (historical) are exempt like the sealed-core invariant.
# --------------------------------------------------------------------------- #
LEGACY_INCANTATIONS = ["resolve --slot", "strengthens --gate", "strengthens --input"]
INCANTATION_EXTRA_DIRS = ["ext", "docs"]


def _incantation_surface_paths():
    # The sealed-core runtime surface (core files + dirs) plus ext/ and docs/,
    # since the removed spellings must not survive anywhere a run reads.
    paths = list(_core_surface_paths())
    for d in INCANTATION_EXTRA_DIRS:
        base = os.path.join(ROOT, d)
        for dirpath, _dirs, files in os.walk(base):
            for f in files:
                if f.endswith(CORE_GLOB_EXT):
                    paths.append(os.path.join(dirpath, f))
    return paths


class TestOneIdiomGuard(unittest.TestCase):
    def test_no_legacy_incantation_on_any_runtime_surface(self):
        surfaces = _incantation_surface_paths()
        self.assertTrue(surfaces, "incantation surface discovery found no files")
        offenders = []
        for path in surfaces:
            with open(path, encoding="utf-8") as fh:
                for lineno, line in enumerate(fh, 1):
                    for tok in LEGACY_INCANTATIONS:
                        if tok in line:
                            rel = os.path.relpath(path, ROOT)
                            offenders.append(f"{rel}:{lineno}: uses {tok!r}: {line.strip()}")
        self.assertEqual(
            offenders, [],
            "a removed v1 query form reappeared on a runtime surface "
            "(STORY-027 AC3 — the forms are gone; use `decorations --target "
            "<kind>:<id>`):\n" + "\n".join(offenders),
        )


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
        # discover-skills / decorate-roles now apply the enabled decorations for
        # slot:discovery-provider (exactly one filler == the provider), then read
        # its commands from the add-command decorations (STORY-022 two-call form).
        resolver, slots, contested = self._bundled_resolver()
        self.assertEqual(slots.get("discovery-provider"), "skills-discover")
        self.assertNotIn("discovery-provider", [s for s, _ in contested])
        fillers = resolver.decorations("slot:discovery-provider", mode="fill")
        self.assertEqual([d["ext"] for d in fillers], ["skills-discover"])  # sole provider
        owner = fillers[0]["ext"]
        cmds = resolver.decorations(mode="add-command", ext=owner)
        self.assertTrue(any(c["payload"]["command"] == "find-skills" for c in cmds))

    def test_g2_scope_strengthening_reachable(self):
        # gate-check / slice-stories now apply the enabled decorations for
        # gate:G2_SCOPE (--mode strengthen)
        resolver, _, _ = self._bundled_resolver()
        checks = resolver.decorations("gate:G2_SCOPE", mode="strengthen")
        self.assertTrue(checks, "G2_SCOPE strengthening must stay reachable via the idiom")
        self.assertTrue(all("{ext}" not in c["payload"]["check"] for c in checks))

    def test_blast_radius_evidence_reachable(self):
        # route / risk-profile / sink-scan / review-diff / slice-stories now apply
        # the enabled decorations for evidence:blast-radius. The single-arity
        # chokepoint (resolve_evidence) is what `decorations --target
        # evidence:blast-radius` routes through at the CLI.
        resolver, _, _ = self._bundled_resolver()
        recs, contested = resolver.resolve_evidence("blast-radius")
        self.assertFalse(contested, "sole blast-radius provider must not be contested")
        self.assertTrue(recs, "blast-radius evidence command must stay reachable via the idiom")
        self.assertTrue(all("{ext}" not in r["payload"]["command"] for r in recs))


if __name__ == "__main__":
    unittest.main()
