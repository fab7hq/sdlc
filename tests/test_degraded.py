"""STORY-015 — `degraded` as a first-class extension state (FR-5).

An enabled extension whose declared `requires_tools` binary is absent from PATH is
`degraded`: the run continues at the core floor, visibly, instead of crashing or
silently claiming provider-quality coverage (docs/architecture.md §7 `extension:*`).

Detection is an offline PATH lookup (no exec). Under degradation the capability-
CLAIMING decoration modes go dormant — `strengthen` is skipped-with-log (never a
silent gate pass), `fill`/`provide` read empty (consumers take their documented
degraded path) — while commands stay invocable and report the gap themselves.
Entering/leaving the state across scans appends an `extension_degraded`
telemetry line. A healthy roster is byte-identical to the pre-degradation
behavior (single-provider parity).

Per-contribution degradation (FOLLOWUP-EXT-10, closed in STORY-027): a
`requires_tools` entry MAY carry `contributions: [<target>...]` to scope a missing
binary to only those decoration targets, leaving the rest of the extension
healthy. An UNSCOPED entry (no `contributions` key) still degrades the whole
extension — the simple default. `optional` is surfaced but never changes the
outcome.
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402
import events as ev  # noqa: E402


def cg_ext(name="code-graph", bin_name="codegraph", optional=True, url="https://ex/cg"):
    """An enabled-extension dict that declares a required tool, a flat command, a
    G2_SCOPE strengthening check, a blast-radius evidence provision, and fills the
    discovery-provider slot — one of each so we can watch the dormancy rule."""
    return {"name": name, "path": f"/abs/{name}", "tier": 1,
            "root_kind": "bundled", "enabled": True, "reason": "x",
            "manifest": {"name": name, "trust_tier": 1,
                "requires_tools": [{"bin": bin_name, "install_url": url, "optional": optional}],
                "provides": ["discovery-provider"],
                "contributes": {
                    "commands": [{"persona": "capability_scout", "command": "explore",
                                  "task": "tasks/explore.md", "alias": "flat"}],
                    "strengthens": [
                        {"gate": "G2_SCOPE", "evidence": "blast-radius disjointness",
                         "check": "python3 {ext}/g.py disjoint"},
                        {"input": "blast-radius", "command": "python3 {ext}/g.py br {paths}"}],
                }}}


def write_provider(root, name="code-graph", bin_name="codegraph", url="https://ex/cg"):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "extension.yaml"), "w", encoding="utf-8") as fh:
        fh.write(f"""
name: "{name}"
version: "0.1.0"
description: "graph"
requires_core: ">=0.1"
trust_tier: 1
source: "acme/{name}@sha"
requires_tools:
  - {{bin: "{bin_name}", install_url: "{url}", optional: true}}
contributes:
  commands:
    - {{persona: capability_scout, command: explore, task: tasks/explore.md, alias: flat}}
  strengthens:
    - {{gate: G2_SCOPE, evidence: "d", check: "python3 {{ext}}/g.py disjoint"}}
    - {{input: blast-radius, command: "python3 {{ext}}/g.py br {{paths}}"}}
""")
    return d


NO_PATH = {"PATH": os.path.join(tempfile.gettempdir(), "fab7-no-such-bindir")}


def bindir_with(bin_name):
    """A throwaway PATH dir that actually contains an executable `bin_name`."""
    d = tempfile.mkdtemp()
    p = os.path.join(d, bin_name)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\n")
    os.chmod(p, 0o755)
    return {"PATH": d}


def _roots(bundled):
    return [("bundled", bundled), ("user", "/nope-u"), ("project", "/nope-p")]


# --------------------------------------------------------------------------- #
# AC1 — detection at scan/status
# --------------------------------------------------------------------------- #
class TestDetection(unittest.TestCase):
    def test_missing_tool_is_detected_with_url(self):
        miss = ext.missing_tools(cg_ext(), env=NO_PATH)
        self.assertEqual(miss, [{"bin": "codegraph", "install_url": "https://ex/cg",
                                 "optional": True}])

    def test_present_tool_is_not_degraded(self):
        env = bindir_with("codegraph")
        self.assertEqual(ext.missing_tools(cg_ext(), env=env), [])
        degraded = ext.detect_degraded([cg_ext()], env=env)
        self.assertEqual(degraded, set())

    def test_detect_annotates_and_returns_set(self):
        e = cg_ext()
        degraded = ext.detect_degraded([e], env=NO_PATH)
        self.assertEqual(degraded, {"code-graph"})
        self.assertTrue(e["degraded"])
        self.assertEqual([m["bin"] for m in e["missing_tools"]], ["codegraph"])

    def test_malformed_requires_tools_never_crashes(self):
        # A non-list, a non-dict entry, or an entry with no `bin` contributes
        # nothing — detection must never crash on a fat-fingered manifest.
        for bad in ("not-a-list", {"bin": "x"}, [{"no_bin": 1}], ["scalar"], None):
            e = cg_ext()
            e["manifest"]["requires_tools"] = bad
            self.assertEqual(ext.missing_tools(e, env=NO_PATH), [])

    def test_pathless_env_does_not_leak_real_path(self):
        # REV-017 F2: an explicit env WITHOUT a PATH key must NOT fall back to the
        # real process PATH (which would mask a genuine degradation as healthy).
        # A ubiquitous binary like `sh` is on the real PATH but must read missing.
        e = {"name": "x", "path": "/x",
             "manifest": {"requires_tools": [{"bin": "sh"}]}}
        self.assertEqual([m["bin"] for m in ext.missing_tools(e, env={})], ["sh"])

    def test_report_and_status_cli_show_degraded(self):
        proj = tempfile.mkdtemp(); os.makedirs(os.path.join(proj, ".fab7/sdlc"))
        bundled = tempfile.mkdtemp(); write_provider(bundled)
        _, rep = ext.load(project_root=proj, roots=_roots(bundled), persist=False, env=NO_PATH)
        self.assertEqual(rep["degraded"], ["code-graph"])
        self.assertIn("code-graph", rep["degraded_detail"])


# --------------------------------------------------------------------------- #
# AC2 — resolver behavior under degradation (dormant + skip-with-log)
# --------------------------------------------------------------------------- #
class TestResolverDormancy(unittest.TestCase):
    def _resolver(self, degraded):
        e = cg_ext()
        e["degraded"] = "code-graph" in degraded
        return ext.Resolver([e], {}, {"discovery-provider": "code-graph"},
                            {"blast-radius": "code-graph"}, [], degraded)

    def test_strengthening_excluded_when_degraded(self):
        self.assertEqual(self._resolver({"code-graph"}).strengthens_for_gate("G2_SCOPE"), [])
        self.assertEqual(self._resolver(set()).strengthens_for_gate("G2_SCOPE")[0]["ext"],
                         "code-graph")  # live when healthy

    def test_skipped_decorations_surface_the_gap(self):
        r = self._resolver({"code-graph"})
        skipped = {(s["target"], s["mode"]) for s in r.skipped_decorations()}
        self.assertIn(("gate:G2_SCOPE", "strengthen"), skipped)
        self.assertIn(("evidence:blast-radius", "provide"), skipped)
        self.assertIn(("slot:discovery-provider", "fill"), skipped)

    def test_evidence_reads_empty_not_contested(self):
        recs, contested = self._resolver({"code-graph"}).resolve_evidence("blast-radius")
        self.assertEqual(recs, [])
        self.assertFalse(contested)  # fail-open dormant, NOT a contest

    def test_slot_reads_empty(self):
        self.assertIsNone(self._resolver({"code-graph"}).resolve_slot("discovery-provider"))
        self.assertIsNotNone(self._resolver(set()).resolve_slot("discovery-provider"))

    def test_commands_stay_invocable_when_degraded(self):
        # AC6: a degraded extension's commands still resolve — the gap is the
        # command's own responsibility to report at run time.
        r = self._resolver({"code-graph"})
        self.assertIsNotNone(r.resolve_command("code-graph:explore"))
        self.assertEqual(len(r.commands()), 1)


# --------------------------------------------------------------------------- #
# AC3 — the generated index marks it
# --------------------------------------------------------------------------- #
class TestIndexMarker(unittest.TestCase):
    def test_degraded_row_carries_marker(self):
        e = cg_ext(); e["degraded"] = True
        e["missing_tools"] = [{"bin": "codegraph", "install_url": "u", "optional": True}]
        body = ext.extensions_index_body([e], {"explore": "code-graph"})
        self.assertIn("degraded", body)
        self.assertIn("codegraph", body)

    def test_healthy_row_is_unmarked(self):
        e = cg_ext(); e["degraded"] = False; e["missing_tools"] = []
        self.assertNotIn("degraded", ext.extensions_index_body([e], {}))


# --------------------------------------------------------------------------- #
# AC4 — UNSCOPED tool: whole extension degrades (the simple default), documented
# --------------------------------------------------------------------------- #
class TestOptionalWholeExtension(unittest.TestCase):
    def test_optional_missing_still_degrades_whole_extension(self):
        # An UNSCOPED requires_tools entry (no `contributions`) degrades the whole
        # extension whether or not it is `optional`; `optional` is surfaced but does
        # not change the outcome.
        e = cg_ext(optional=True)
        self.assertEqual(ext.detect_degraded([e], env=NO_PATH), {"code-graph"})
        self.assertTrue(e["missing_tools"][0]["optional"])
        self.assertEqual(e["degraded_targets"], [])   # unscoped -> whole, no per-target set


# --------------------------------------------------------------------------- #
# FOLLOWUP-EXT-10 (STORY-027) — per-contribution `requires_tools` scoping. A
# missing binary scoped via `contributions: [<target>...]` dormants ONLY those
# targets; the rest of the extension stays healthy and its commands stay invocable.
# --------------------------------------------------------------------------- #
class TestPerContributionScoping(unittest.TestCase):
    def _scoped_ext(self, contributions):
        """cg_ext with the tool scoped to `contributions` (gate strengthening only,
        by default). code-graph declares gate:G2_SCOPE / evidence:blast-radius /
        slot:discovery-provider / persona:capability_scout add-command."""
        e = cg_ext()
        e["manifest"]["requires_tools"][0]["contributions"] = contributions
        return e

    def test_scoped_missing_tool_degrades_only_named_targets(self):
        e = self._scoped_ext(["gate:G2_SCOPE"])
        degraded = ext.detect_degraded([e], env=NO_PATH)
        self.assertEqual(degraded, set())             # NOT wholly degraded
        self.assertFalse(e["degraded"])
        self.assertEqual(e["degraded_targets"], ["gate:G2_SCOPE"])

    def test_scoped_resolver_dormants_only_that_target(self):
        e = self._scoped_ext(["gate:G2_SCOPE"])
        ext.detect_degraded([e], env=NO_PATH)
        r = ext.Resolver([e], {}, {"discovery-provider": "code-graph"},
                         {"blast-radius": "code-graph"}, [], set())  # NOT in whole-degraded set
        # the scoped target is dormant (skipped-with-log)...
        self.assertEqual(r.decorations("gate:G2_SCOPE", mode="strengthen"), [])
        self.assertIn(("gate:G2_SCOPE", "strengthen"),
                      {(s["target"], s["mode"]) for s in r.skipped_decorations()})
        # ...but the unscoped contributions stay LIVE
        self.assertTrue(r.decorations("evidence:blast-radius", mode="provide"))
        self.assertIsNotNone(r.resolve_slot("discovery-provider"))
        self.assertIsNotNone(r.resolve_command("code-graph:explore"))  # commands invocable

    def test_scoped_slot_fill_dormants_the_slot_only(self):
        e = self._scoped_ext(["slot:discovery-provider"])
        ext.detect_degraded([e], env=NO_PATH)
        r = ext.Resolver([e], {}, {"discovery-provider": "code-graph"},
                         {"blast-radius": "code-graph"}, [], set())
        self.assertIsNone(r.resolve_slot("discovery-provider"))       # slot dormant
        checks = r.decorations("gate:G2_SCOPE", mode="strengthen")    # gate unaffected
        self.assertEqual([c["ext"] for c in checks], ["code-graph"])

    def test_malformed_or_empty_scope_falls_back_to_whole(self):
        # A non-list or empty `contributions` is conservative: degrade the whole
        # extension (never silently guard nothing).
        for bad in ([], "gate:G2_SCOPE", {}, [123], [""]):
            e = self._scoped_ext(bad)
            self.assertEqual(ext.detect_degraded([e], env=NO_PATH), {"code-graph"},
                             f"contributions={bad!r} must fall back to whole-ext")

    def test_scope_degraded_surfaced_in_load_report(self):
        # An ext degraded only in scope appears under report['scope_degraded'],
        # NOT report['degraded'] (which stays whole-ext).
        proj = tempfile.mkdtemp(); os.makedirs(os.path.join(proj, ".fab7/sdlc"))
        bundled = tempfile.mkdtemp()
        d = write_provider(bundled)
        # rewrite the manifest to scope the tool to the gate only
        man = os.path.join(d, "extension.yaml")
        with open(man, encoding="utf-8") as fh:
            text = fh.read()
        text = text.replace(
            'requires_tools:\n  - {bin: "codegraph", install_url: "https://ex/cg", optional: true}',
            'requires_tools:\n  - {bin: "codegraph", install_url: "https://ex/cg", '
            'optional: true, contributions: ["gate:G2_SCOPE"]}')
        with open(man, "w", encoding="utf-8") as fh:
            fh.write(text)
        _, rep = ext.load(project_root=proj, roots=_roots(bundled), persist=False, env=NO_PATH)
        self.assertEqual(rep["degraded"], [])                     # not whole
        self.assertIn("code-graph", rep["scope_degraded"])
        self.assertEqual(rep["scope_degraded"]["code-graph"]["targets"], ["gate:G2_SCOPE"])


# --------------------------------------------------------------------------- #
# AC5 — telemetry: entering/leaving degraded across scans appends a line
# --------------------------------------------------------------------------- #
class TestTelemetry(unittest.TestCase):
    def setUp(self):
        self.proj = tempfile.mkdtemp(); os.makedirs(os.path.join(self.proj, ".fab7/sdlc"))
        self.bundled = tempfile.mkdtemp(); write_provider(self.bundled)
        self.evpath = os.path.join(self.proj, ".fab7/sdlc", "events.jsonl")

    def _degraded_events(self):
        return [r for r in ev.read_all(self.evpath) if r.get("event") == "extension_degraded"]

    def test_enter_leave_transitions_are_logged_once(self):
        rs = _roots(self.bundled)
        # 1st scan, tool missing -> ENTERED degraded
        ext.load(project_root=self.proj, roots=rs, persist=True, env=NO_PATH)
        evs = self._degraded_events()
        self.assertEqual(len(evs), 1)
        self.assertEqual((evs[0]["ext"], evs[0]["to"], evs[0]["tool"]),
                         ("code-graph", "degraded", "codegraph"))
        # 2nd scan, same state -> NO new line (idempotent across scans)
        ext.load(project_root=self.proj, roots=rs, persist=True, env=NO_PATH)
        self.assertEqual(len(self._degraded_events()), 1)
        # 3rd scan, tool now present -> LEFT degraded
        ext.load(project_root=self.proj, roots=rs, persist=True, env=bindir_with("codegraph"))
        evs = self._degraded_events()
        self.assertEqual(len(evs), 2)
        self.assertEqual((evs[1]["ext"], evs[1]["to"]), ("code-graph", "ok"))

    def test_read_only_load_does_not_emit(self):
        # persist=False is diagnostic — never a telemetry side effect (like grants).
        ext.load(project_root=self.proj, roots=_roots(self.bundled), persist=False, env=NO_PATH)
        self.assertFalse(os.path.exists(self.evpath))

    def test_event_schema_is_registered_and_validated(self):
        self.assertIn("extension_degraded", ev.REQUIRED)
        self.assertTrue(ev.validate({"event": "extension_degraded", "ext": "x", "to": "nope"}))
        self.assertFalse(ev.validate({"event": "extension_degraded", "ext": "x", "to": "ok"}))


# --------------------------------------------------------------------------- #
# AC6 + parity — full CLI drive and byte-identical healthy behavior
# --------------------------------------------------------------------------- #
class TestCLIAndParity(unittest.TestCase):
    def _run(self, argv, resolver, report):
        orig = ext.load
        ext.load = lambda *a, **k: (resolver, report)
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                rc = ext.main(argv)
        finally:
            ext.load = orig
        return rc, out.getvalue(), err.getvalue()

    def _degraded_env(self):
        e = cg_ext(); e["degraded"] = True
        e["missing_tools"] = [{"bin": "codegraph", "install_url": "https://ex/cg", "optional": True}]
        r = ext.Resolver([e], {}, {"discovery-provider": "code-graph"},
                         {"blast-radius": "code-graph"}, [], {"code-graph"})
        report = {"all": [e], "enabled": [e], "aliases": {}, "contested": [],
                  "denies": [], "slots": {"discovery-provider": "code-graph"},
                  "contested_slots": [], "evidence_grants": {"blast-radius": "code-graph"},
                  "contested_evidence": [], "evidence_denies": [], "unknown_inputs": [],
                  "degraded": ["code-graph"],
                  "degraded_detail": {"code-graph": e["missing_tools"]}}
        return r, report

    def test_scan_prints_degraded_line(self):
        r, report = self._degraded_env()
        rc, out, err = self._run(["scan"], r, report)
        self.assertEqual(rc, 0)
        self.assertIn("code-graph", err)
        self.assertIn("DEGRADED", err)
        self.assertIn("codegraph", err)

    def test_status_labels_degraded(self):
        r, report = self._degraded_env()
        rc, out, err = self._run(["status", "code-graph"], r, report)
        self.assertIn("degraded", out)
        self.assertIn("codegraph", out)

    def test_decorations_logs_skip(self):
        r, report = self._degraded_env()
        rc, out, err = self._run(
            ["decorations", "--target", "gate:G2_SCOPE", "--json"], r, report)
        self.assertEqual(json.loads(out), [])
        self.assertIn("SKIPPED", err)

    def test_healthy_resolver_is_byte_identical(self):
        # No degradation -> the resolver output equals a resolver built the old way
        # (no degraded arg). Single-provider parity (NFR-4-style).
        e = cg_ext(); e.pop("degraded", None)
        healthy = ext.Resolver([e], {}, {"discovery-provider": "code-graph"},
                               {"blast-radius": "code-graph"}, [])
        with_arg = ext.Resolver([e], {}, {"discovery-provider": "code-graph"},
                                {"blast-radius": "code-graph"}, [], set())
        self.assertEqual(json.dumps(healthy.strengthens_for_gate("G2_SCOPE")),
                         json.dumps(with_arg.strengthens_for_gate("G2_SCOPE")))
        self.assertEqual([s["ext"] for s in healthy.strengthens_for_gate("G2_SCOPE")],
                         ["code-graph"])
        self.assertEqual(healthy.skipped_decorations(), [])


if __name__ == "__main__":
    unittest.main()
