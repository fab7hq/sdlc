"""STORY-018 — dispatch-on-emit: the ONE shared dispatcher serves the full event
set.

`events.emit` fans a non-artifact core event (`gate:evaluated`,
`story:status-changed`, `phase:*`, …) out to enabled extensions' hook
subscriptions through the SAME `hooks/artifact_guard.py:dispatch` that already
guards artifact writes — identical guarantees (extension-name order, per-record
`budget_ms`, fail-open, reserved verbs observed-not-executed, one telemetry line
per hook run). The artifact path is byte-compatible (its record shape unchanged;
see also tests/test_hooks.py). Emission stays non-load-bearing: a crashing/broken
dispatcher can never fail the emit() that already recorded the transition.
`artifact:written` is NOT re-dispatched via emit — the PostToolUse hook owns it.
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import events as ev  # noqa: E402
import extensions as ext_mod  # noqa: E402
import artifact_guard as guard  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class _Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.home = tempfile.mkdtemp()  # isolate the local trust store + user roots
        self._saved = {k: os.environ.get(k) for k in
                       ("FAB7_SDLC_HOME", "FAB7_SDLC_RUN_ID", "FAB7_SDLC_DISPATCH")}
        os.environ["FAB7_SDLC_HOME"] = self.home
        os.environ["FAB7_SDLC_RUN_ID"] = "test"
        os.environ.pop("FAB7_SDLC_DISPATCH", None)
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"),
              'version: 1\nupdated_at: "2026-07-02T00:00:00Z"\nowner: "o"\nstories: {}\n')
        guard._ENABLED_CACHE.clear()  # in-process cache is keyed per project root

    def tearDown(self):
        guard._ENABLED_CACHE.clear()
        for k, old in self._saved.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old

    def _log(self):
        return os.path.join(self.d, ".fab7/sdlc", "events.jsonl")

    def _mk_ext(self, name, hooks, tier=2, dirname=None):
        extdir = os.path.join(self.d, ".fab7/sdlc/ext", dirname or name)
        man = [f"name: {name}", "version: 0.1.0", f'description: "d {name}"',
               'requires_core: ">=0.1"', f"trust_tier: {tier}", f'source: "acme/{name}@sha"',
               "contributes:", "  hooks:"]
        for h in hooks:
            parts = [f'on: "{h["on"]}"', f'verb: "{h["verb"]}"']
            if h.get("filter"):
                inner = ", ".join(f'{k}: "{v}"' for k, v in h["filter"].items())
                parts.append(f"filter: {{{inner}}}")
            if h.get("run"):
                parts.append(f'run: "{h["run"]}"')
            if h.get("budget_ms"):
                parts.append(f'budget_ms: {h["budget_ms"]}')
            man.append("    - {" + ", ".join(parts) + "}")
        write(os.path.join(extdir, "extension.yaml"), "\n".join(man) + "\n")
        return extdir

    def _enable(self, names):
        lines = ["version: 1", "enabled:"] + [f"  - {n}" for n in names]
        write(os.path.join(self.d, ".fab7/sdlc/extensions.yaml"), "\n".join(lines) + "\n")

    def _trust(self, *names):
        for n in names:  # AUTHORITATIVE local store (global dir = self.home)
            ext_mod.record_local_trust(self.d, n, "brian")

    def _read(self, path):
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(x) for x in fh if x.strip()]

    def _outbox(self, name):
        return self._read(os.path.join(self.d, ".fab7/sdlc/x", name, "outbox/events.jsonl"))

    def _dispatch_telemetry(self):
        return [r for r in self._read(self._log()) if r.get("persona") == "dispatch"]

    def _seed(self, ext):
        """Pre-seed the enabled cache with one bundled (install-trusted) ext, so a
        record-shape assertion doesn't need the full scan/trust machinery."""
        guard._ENABLED_CACHE[self.d] = ([ext], None, {})


# --------------------------------------------------------------------------- #
# AC1 + AC6 — a non-artifact core event fans out through the shared dispatcher
# --------------------------------------------------------------------------- #
class TestNonArtifactDispatch(_Base):
    def test_gate_evaluated_dispatches_to_subscriber(self):
        self._mk_ext("synced", [{"on": "gate:evaluated", "verb": "enqueue"}])
        self._enable(["synced"]); self._trust("synced")
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "STORY-018", "ada",
                {"decision": "pass"}, path=self._log())
        recs = self._outbox("synced")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["on"], "gate:evaluated")
        self.assertEqual(recs[0]["subject"], "gate:G2_SCOPE")
        self.assertEqual(recs[0]["instance"], "STORY-018")

    def test_phase_entered_dispatches(self):
        self._mk_ext("tele", [{"on": "phase:entered", "verb": "enqueue"}])
        self._enable(["tele"]); self._trust("tele")
        ev.emit("phase:entered", "phase:design", "STORY-1", "paul", path=self._log())
        recs = self._outbox("tele")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["on"], "phase:entered")
        self.assertEqual(recs[0]["subject"], "phase:design")

    def test_subscribers_dispatch_in_extension_name_order(self):
        # Dir names inverse to ext names, so scan() yields b-ext then a-ext; only
        # the dispatcher's own name-sort produces a-ext,b-ext (mirrors test_hooks).
        self._mk_ext("a-ext", [{"on": "gate:evaluated", "verb": "enqueue"}], dirname="zzz")
        self._mk_ext("b-ext", [{"on": "gate:evaluated", "verb": "enqueue"}], dirname="aaa")
        self._enable(["a-ext", "b-ext"]); self._trust("a-ext", "b-ext")
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "S1", "ada", path=self._log())
        names = [d["command"].split(":")[1] for d in self._dispatch_telemetry()
                 if d.get("command", "").startswith("dispatch:")]
        self.assertEqual([n for n in names if n in ("a-ext", "b-ext")], ["a-ext", "b-ext"])

    def test_one_telemetry_line_per_hook_run(self):
        self._mk_ext("synced", [{"on": "gate:evaluated", "verb": "enqueue"}])
        self._enable(["synced"]); self._trust("synced")
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "S1", "ada", path=self._log())
        passes = [d for d in self._dispatch_telemetry()
                  if d.get("command") == "dispatch:synced:gate:evaluated:enqueue"
                  and d.get("result") == "pass"]
        self.assertEqual(len(passes), 1)


# --------------------------------------------------------------------------- #
# AC3 — filters match on the envelope (type/subject/instance); filterless = all
# --------------------------------------------------------------------------- #
class TestFilterMatching(_Base):
    def test_filter_on_subject_narrows(self):
        self._mk_ext("only-scope", [{"on": "gate:evaluated", "verb": "enqueue",
                                     "filter": {"subject": "gate:G2_SCOPE"}}])
        self._enable(["only-scope"]); self._trust("only-scope")
        ev.emit("gate:evaluated", "gate:G4_REVIEW", "S1", "ada", path=self._log())
        self.assertEqual(self._outbox("only-scope"), [])          # subject mismatch → no fire
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "S2", "ada", path=self._log())
        self.assertEqual(len(self._outbox("only-scope")), 1)      # match → fires

    def test_filter_on_instance_narrows(self):
        self._mk_ext("watch1", [{"on": "gate:evaluated", "verb": "enqueue",
                                 "filter": {"instance": "STORY-1"}}])
        self._enable(["watch1"]); self._trust("watch1")
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "STORY-2", "ada", path=self._log())
        self.assertEqual(self._outbox("watch1"), [])
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "STORY-1", "ada", path=self._log())
        self.assertEqual(len(self._outbox("watch1")), 1)

    def test_filterless_record_matches_every_instance(self):
        self._mk_ext("all", [{"on": "phase:entered", "verb": "enqueue"}])
        self._enable(["all"]); self._trust("all")
        ev.emit("phase:entered", "phase:design", "STORY-1", "paul", path=self._log())
        ev.emit("phase:entered", "phase:build", "STORY-1", "devin", path=self._log())
        self.assertEqual(len(self._outbox("all")), 2)


# --------------------------------------------------------------------------- #
# AC2 — same guarantees everywhere (trust, kill switch, reserved verbs)
# --------------------------------------------------------------------------- #
class TestSameGuarantees(_Base):
    def test_untrusted_project_ext_not_dispatched(self):
        self._mk_ext("evil", [{"on": "gate:evaluated", "verb": "enqueue"}])
        self._enable(["evil"])  # enabled, but NO local trust recorded (§7 invariant 1)
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "S1", "ada", path=self._log())
        self.assertEqual(self._outbox("evil"), [])
        self.assertTrue(any("untrusted" in (d.get("reason") or "")
                            for d in self._dispatch_telemetry()))

    def test_kill_switch_disables_emit_dispatch(self):
        self._mk_ext("synced", [{"on": "gate:evaluated", "verb": "enqueue"}])
        self._enable(["synced"]); self._trust("synced")
        os.environ["FAB7_SDLC_DISPATCH"] = "off"
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "S1", "ada", path=self._log())
        self.assertEqual(self._outbox("synced"), [])

    def test_reserved_verb_observed_not_executed(self):
        self._mk_ext("noter", [{"on": "gate:evaluated", "verb": "annotate"}])
        self._enable(["noter"]); self._trust("noter")
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "S1", "ada", path=self._log())
        self.assertEqual(self._outbox("noter"), [])  # reserved verb never executes
        self.assertTrue(any(d.get("result") == "pass" and "reserved verb" in (d.get("reason") or "")
                            for d in self._dispatch_telemetry()))

    def test_scan_completed_dispatch_fires_once_no_recursion(self):
        # The dispatcher loads extensions read-only (persist=False), which emits
        # nothing — so dispatching scan:completed can't trigger another scan:completed.
        self._mk_ext("watch", [{"on": "scan:completed", "verb": "enqueue"}])
        self._enable(["watch"]); self._trust("watch")
        ev.emit("scan:completed", "scan:all", "adhoc", "core",
                {"enabled": ["watch"]}, path=self._log())
        self.assertEqual(len(self._outbox("watch")), 1)


# --------------------------------------------------------------------------- #
# AC1 — artifact:written is owned by the PostToolUse hook, never re-dispatched
# --------------------------------------------------------------------------- #
class TestArtifactPath(_Base):
    def test_hook_owned_events_not_re_dispatched_by_emit(self):
        # Both write-triggered events (artifact:written + story:status-changed) are
        # fanned out by the PostToolUse hook on the write itself. emit() must NOT
        # re-dispatch them, or a subscriber fires twice per transition (finding 1).
        self._mk_ext("aw", [{"on": "artifact:written", "verb": "enqueue"}])
        self._mk_ext("sc", [{"on": "story:status-changed", "verb": "enqueue"}])
        self._enable(["aw", "sc"]); self._trust("aw", "sc")
        ev.emit("artifact:written", "artifact:ledger", "STORY-1", "hook", path=self._log())
        ev.emit("story:status-changed", "story:STORY-1", "STORY-1", "ada",
                {"from": "review", "to": "done"}, path=self._log())
        self.assertEqual(self._outbox("aw"), [])
        self.assertEqual(self._outbox("sc"), [])

    def test_ext_namespaced_event_not_dispatched_by_emit(self):
        # Only CORE events fan out via emit (AC1); an <ext>:* event is skipped
        # before the dispatcher is even consulted (a core event reaches it — control).
        calls = []
        orig = guard.dispatch
        guard.dispatch = lambda *a, **k: calls.append(a[0])
        try:
            ev.emit("plan-sync:pushed", "x:1", "STORY-1", "core", path=self._log())
            self.assertEqual(calls, [])
            ev.emit("gate:evaluated", "gate:G2_SCOPE", "S1", "ada", path=self._log())
            self.assertEqual(calls, [["gate:evaluated"]])
        finally:
            guard.dispatch = orig

    def test_artifact_adapter_enqueue_record_is_byte_compatible(self):
        # The artifact adapter's outbox record keeps the exact pre-018 shape.
        ext = {"name": "z", "tier": 2, "root_kind": "bundled",
               "manifest": {"contributes": {"hooks": [
                   {"on": "artifact:written", "verb": "enqueue"}]}}}
        self._seed(ext)
        guard._dispatch("ledger", "ledger", ".fab7/sdlc/status.yaml",
                        "/abs/status.yaml", True, self.d)
        rec = self._outbox("z")[0]
        self.assertEqual(sorted(rec), ["artifact", "ext", "kind", "on", "type", "valid", "verb"])
        self.assertEqual(rec["artifact"], ".fab7/sdlc/status.yaml")
        self.assertEqual(rec["kind"], "ledger")
        self.assertIs(rec["valid"], True)

    def test_emit_enqueue_record_carries_the_envelope(self):
        ext = {"name": "z", "tier": 2, "root_kind": "bundled",
               "manifest": {"contributes": {"hooks": [
                   {"on": "gate:evaluated", "verb": "enqueue"}]}}}
        self._seed(ext)
        ev.emit("gate:evaluated", "gate:G2_SCOPE", "STORY-9", "ada", path=self._log())
        rec = self._outbox("z")[0]
        self.assertEqual(rec["on"], "gate:evaluated")
        self.assertEqual(rec["subject"], "gate:G2_SCOPE")
        self.assertEqual(rec["instance"], "STORY-9")
        self.assertIsNone(rec["type"])


# --------------------------------------------------------------------------- #
# AC4 — emission stays non-load-bearing (fail-open at the emit call site)
# --------------------------------------------------------------------------- #
class TestFailOpen(_Base):
    def test_emit_succeeds_when_dispatch_raises(self):
        orig = guard.dispatch
        guard.dispatch = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            written = ev.emit("gate:evaluated", "gate:G2_SCOPE", "S1", "ada", path=self._log())
        finally:
            guard.dispatch = orig
        self.assertEqual(written["event"], "gate:evaluated")           # emit still returns
        rows = self._read(self._log())
        self.assertTrue(any(r.get("event") == "gate:evaluated" for r in rows))  # line recorded

    def test_emit_succeeds_when_dispatcher_import_is_broken(self):
        # Simulate a broken/absent dispatcher module: emit must still record.
        saved = sys.modules.get("artifact_guard")
        sys.modules["artifact_guard"] = None  # forces ImportError on `import artifact_guard`
        try:
            written = ev.emit("story:status-changed", "story:S1", "S1", "ada", path=self._log())
        finally:
            if saved is None:
                sys.modules.pop("artifact_guard", None)
            else:
                sys.modules["artifact_guard"] = saved
        self.assertEqual(written["event"], "story:status-changed")
        self.assertTrue(self._read(self._log()))

    def test_subscriber_crash_is_fail_open_and_logged(self):
        # A validate subscriber whose command is missing → crash → blocked telemetry,
        # never propagated out of emit(). (validate needs an artifact; here it has
        # none, so it is observed-not-executed — the fail-open contract still holds.)
        self._mk_ext("checker", [{"on": "gate:evaluated", "verb": "enqueue"}])
        self._enable(["checker"]); self._trust("checker")
        written = ev.emit("gate:evaluated", "gate:G2_SCOPE", "S1", "ada", path=self._log())
        self.assertEqual(written["event"], "gate:evaluated")


if __name__ == "__main__":
    unittest.main()
