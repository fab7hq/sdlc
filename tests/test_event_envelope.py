"""STORY-017 — the v2 event envelope + the full v1 emission set (FR-6).

`scripts/events.py` gains the envelope `{event, subject, instance, actor,
outcome, ts}` (docs/architecture.md §8) alongside the v1 telemetry lines on the
same append-only log. The two shapes are told apart by the `:` in `event`, so
the legacy consumers (`adaptation.py`, the artifact hook's floor) never break.
Core is the only emitter of core events; the closed v1 core set is enforced at
the source (a `<core-kind>:<unknown-transition>` is rejected), while an
`<ext>:*` namespaced event (§4.2) is only shape-checked. `extensions.py` emits
the mechanical `scan:completed` / `extension:enabled` / `extension:disabled`
events; the task procedures instruct the rest. Emission is never load-bearing.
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
import events as ev  # noqa: E402
import extensions as ext  # noqa: E402


# --------------------------------------------------------------------------- #
# AC1 / AC4 — the envelope + the closed core set (validate/emit level)
# --------------------------------------------------------------------------- #
class TestEnvelope(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, ".fab7/sdlc", "events.jsonl")

    def test_emit_produces_the_envelope_keys(self):
        e = ev.emit("gate:evaluated", "gate:G2_SCOPE", "STORY-017", "ada",
                    {"decision": "pass"}, path=self.log)
        for k in ("event", "subject", "instance", "actor", "outcome", "ts"):
            self.assertIn(k, e)
        self.assertEqual(e["event"], "gate:evaluated")
        self.assertEqual(e["subject"], "gate:G2_SCOPE")
        self.assertEqual(e["instance"], "STORY-017")
        self.assertEqual(e["actor"], "ada")
        self.assertEqual(e["outcome"], {"decision": "pass"})
        self.assertEqual(len(ev.read_all(self.log)), 1)

    def test_every_v1_core_event_validates(self):
        for name in ev.V2_CORE_EVENTS:
            e = {"event": name, "subject": "x:1", "instance": "STORY-1", "actor": "ada"}
            self.assertEqual(ev.validate(e), [], f"{name} should validate")

    def test_outcome_is_optional(self):
        # phase:entered with no outcome is valid (ts auto-stamped).
        e = ev.emit("phase:entered", "phase:build", "STORY-017", "ada", path=self.log)
        self.assertNotIn("outcome", e)

    def test_unknown_core_transition_is_rejected(self):
        for bad in ("gate:teleported", "phase:warped", "story:vanished", "scan:aborted"):
            with self.assertRaises(ValueError, msg=bad):
                ev.emit(bad, "x:1", "STORY-1", "ada", path=self.log)

    def test_growing_core_set_needs_a_code_change(self):
        # The rejection message names the mechanism, so the closed set can only
        # grow by editing V2_CORE_EVENTS — never by config or a stray emit.
        problems = ev.validate({"event": "gate:teleported", "subject": "s",
                                "instance": "i", "actor": "a"})
        self.assertTrue(any("core change" in p for p in problems))

    def test_ext_namespaced_event_is_allowed(self):
        # An <ext>:* event (§4.2) is not a core kind — accepted, envelope-checked.
        e = ev.emit("code-graph:reindexed", "artifact:code-graph:seams",
                    "STORY-017", "code-graph", "ok", path=self.log)
        self.assertEqual(e["event"], "code-graph:reindexed")

    def test_ext_namespaced_still_needs_the_envelope(self):
        with self.assertRaises(ValueError):
            ev.emit("plan-sync:pushed", "", "STORY-1", "plan-sync", path=self.log)

    def test_missing_envelope_key_is_rejected(self):
        for missing in ("subject", "instance", "actor"):
            e = {"event": "scan:completed", "subject": "scan:all",
                 "instance": "run-1", "actor": "core"}
            del e[missing]
            with self.assertRaises(ValueError, msg=missing):
                ev.append(e, path=self.log)

    def test_outcome_must_be_mapping_or_string(self):
        with self.assertRaises(ValueError):
            ev.emit("gate:evaluated", "gate:G", "S1", "ada", ["not", "ok"], path=self.log)
        # a plain string outcome is fine
        self.assertTrue(ev.emit("gate:evaluated", "gate:G", "S1", "ada",
                                "waived", path=self.log))


# --------------------------------------------------------------------------- #
# AC1 — coexistence: legacy telemetry lines still validate/append/query,
# and both shapes share one log without stepping on each other.
# --------------------------------------------------------------------------- #
class TestCoexistence(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, ".fab7/sdlc", "events.jsonl")

    def test_legacy_bare_types_still_work(self):
        ev.append({"event": "route", "phase": "design"}, path=self.log)
        ev.append({"event": "gate", "story": "S1", "gate": "G4_REVIEW", "result": "pass"},
                  path=self.log)
        ev.append({"event": "adaptation_proposed", "gate": "G4_REVIEW",
                   "context": "x"}, path=self.log)
        self.assertEqual(len(ev.read_all(self.log)), 3)

    def test_legacy_unknown_bare_type_still_rejected(self):
        # A bare (colon-free) type not in REQUIRED is still an error — the v2
        # branch must not have loosened the legacy path.
        with self.assertRaises(ValueError):
            ev.append({"event": "totally-made-up"}, path=self.log)

    def test_both_shapes_on_one_log_and_queryable(self):
        ev.append({"event": "gate", "story": "S1", "gate": "G4_REVIEW", "result": "blocked"},
                  path=self.log)
        ev.emit("gate:evaluated", "gate:G4_REVIEW", "S1", "ada",
                {"decision": "blocked"}, path=self.log)
        # query by the bare legacy filter finds only the legacy line
        legacy = ev.query(path=self.log, event="gate")
        self.assertEqual(len(legacy), 1)
        # query by the envelope event name finds only the envelope line
        env = ev.query(path=self.log, event="gate:evaluated")
        self.assertEqual(len(env), 1)
        self.assertEqual(env[0]["subject"], "gate:G4_REVIEW")

    def test_adaptation_consumer_unaffected(self):
        # adaptation.py reads waivers, not events, but it emits a legacy
        # adaptation_proposed line — prove that path still validates.
        self.assertEqual(ev.validate({"event": "adaptation_proposed",
                                      "gate": "G4_REVIEW", "context": "c"}), [])


# --------------------------------------------------------------------------- #
# AC2 — mechanical emitters in extensions.py (scan/enable/disable)
# --------------------------------------------------------------------------- #
def write_provider(root, name="code-graph"):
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
contributes:
  commands:
    - {{persona: capability_scout, command: explore, task: tasks/explore.md, alias: flat}}
""")
    return d


def _roots(bundled):
    return [("bundled", bundled), ("user", "/nope-u"), ("project", "/nope-p")]


class TestMechanicalEmitters(unittest.TestCase):
    def setUp(self):
        self.proj = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.proj, ".fab7/sdlc"))
        self.bundled = tempfile.mkdtemp()
        write_provider(self.bundled)
        self.log = os.path.join(self.proj, ".fab7/sdlc", "events.jsonl")

    def _envelopes(self, event=None):
        rows = [r for r in ev.read_all(self.log) if ":" in r.get("event", "")]
        return [r for r in rows if event is None or r.get("event") == event]

    def test_persisted_scan_emits_scan_completed(self):
        ext.load(project_root=self.proj, roots=_roots(self.bundled), persist=True)
        rows = self._envelopes("scan:completed")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["actor"], "core")
        self.assertIn("code-graph", rows[0]["outcome"]["enabled"])

    def test_read_only_load_does_not_emit(self):
        ext.load(project_root=self.proj, roots=_roots(self.bundled), persist=False)
        self.assertEqual(self._envelopes(), [])

    def test_enable_emits_extension_enabled(self):
        ext.enable("code-graph", project_root=self.proj, roots=_roots(self.bundled))
        rows = self._envelopes("extension:enabled")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["subject"], "extension:code-graph")
        self.assertEqual(rows[0]["instance"], "code-graph")

    def test_disable_emits_extension_disabled(self):
        ext.disable("code-graph", project_root=self.proj, roots=_roots(self.bundled))
        rows = self._envelopes("extension:disabled")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["subject"], "extension:code-graph")

    def test_emission_is_best_effort_without_fab7_dir(self):
        # A project root with no .fab7/sdlc/ (pre-init) must not raise — the
        # transition stands even when the log can't be written.
        bare = tempfile.mkdtemp()
        try:
            ext.load(project_root=bare, roots=_roots(self.bundled), persist=True)
        except Exception as exc:  # noqa: BLE001
            self.fail(f"emission must be best-effort, raised {exc!r}")

    def test_scan_completed_coexists_with_degraded_line(self):
        # AC2: scan:completed builds ON STORY-015's degraded telemetry, not over
        # it — a persisted scan writes both kinds of line without conflict.
        ext.load(project_root=self.proj, roots=_roots(self.bundled), persist=True)
        rows = ev.read_all(self.log)
        self.assertTrue(any(r.get("event") == "scan:completed" for r in rows))
        # no degraded line here (tool-less provider), but the legacy validator
        # for extension_degraded is untouched:
        self.assertIn("extension_degraded", ev.REQUIRED)


# --------------------------------------------------------------------------- #
# AC1 — the CLI `emit` subcommand
# --------------------------------------------------------------------------- #
class TestEmitCLI(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, ".fab7/sdlc", "events.jsonl")

    def _run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = ev.main(["--path", self.log, "emit", *argv])
        return rc, out.getvalue(), err.getvalue()

    def test_cli_emit_valid(self):
        rc, out, _ = self._run("--event", "gate:evaluated", "--subject", "gate:G2_SCOPE",
                               "--instance", "STORY-017", "--actor", "ada",
                               "--outcome", '{"decision":"pass"}')
        self.assertEqual(rc, 0)
        rec = json.loads(out)
        self.assertEqual(rec["outcome"], {"decision": "pass"})

    def test_cli_emit_string_outcome_kept(self):
        rc, out, _ = self._run("--event", "phase:exited", "--subject", "phase:build",
                               "--instance", "STORY-017", "--actor", "ada",
                               "--outcome", "not json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["outcome"], "not json")

    def test_cli_emit_outcome_set_builds_mapping(self):
        rc, out, _ = self._run("--event", "packet:built", "--subject", "packet:DEV-1",
                               "--instance", "STORY-017", "--actor", "ada",
                               "--outcome-set", "role=devin", "--outcome-set", "phase=build")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["outcome"], {"role": "devin", "phase": "build"})

    def test_cli_emit_rejects_unknown_core_event(self):
        rc, _out, err = self._run("--event", "gate:teleported", "--subject", "gate:X",
                                  "--instance", "S1", "--actor", "ada")
        self.assertEqual(rc, 2)
        self.assertIn("core change", err)


if __name__ == "__main__":
    unittest.main()
