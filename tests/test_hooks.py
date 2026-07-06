"""Unit tests for the M1 hooks — driven via synthetic stdin payloads."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCOPE_GUARD = os.path.join(ROOT, "hooks", "scope_guard.py")
ARTIFACT_GUARD = os.path.join(ROOT, "hooks", "artifact_guard.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext_mod  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def run_hook_raw(script, stdin_text, env=None):
    e = dict(os.environ)
    e["FAB7_SDLC_RUN_ID"] = "test"
    if env:
        e.update(env)
    proc = subprocess.run([sys.executable, script], input=stdin_text,
                          capture_output=True, text=True, env=e)
    return proc.returncode, proc.stderr


def run_hook(script, payload, env=None):
    return run_hook_raw(script, json.dumps(payload), env=env)


LEDGER = """
version: 1
updated_at: "2026-07-02T00:00:00Z"
owner: "o"
stories:
  STORY-001:
    title: "t"
    status: "in-progress"
    write_scope:
      - "src/app/"
    gates: {}
"""


class TestScopeGuard(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"), LEDGER)

    def _payload(self, path):
        return {"tool_name": "Edit", "cwd": self.d, "tool_input": {"file_path": path}}

    def test_in_scope_allowed(self):
        code, _ = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/app/main.py")))
        self.assertEqual(code, 0)

    def test_out_of_scope_denied(self):
        code, err = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/other/x.py")))
        self.assertEqual(code, 2)
        self.assertIn("scope guard", err)
        self.assertIn("STORY-001", err)

    def test_fab7_sdlc_writes_always_allowed(self):
        code, _ = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, ".fab7/sdlc/status.yaml")))
        self.assertEqual(code, 0)

    def test_no_ledger_allows(self):
        # A MISSING ledger is not governed state — stays non-blocking even under
        # the fail-closed default (brian's REV-003 F1 option-B ruling).
        empty = tempfile.mkdtemp()
        code, _ = run_hook(SCOPE_GUARD, {"tool_name": "Edit", "cwd": empty,
                                         "tool_input": {"file_path": os.path.join(empty, "a.py")}})
        self.assertEqual(code, 0)

    # --- fail-closed on unreadable governed state (REV-003 F1/F7) ---------- #
    def _corrupt_ledger(self):
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"), "stories: {unclosed\n")

    def test_unparseable_ledger_blocks(self):
        self._corrupt_ledger()
        code, err = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/other/x.py")))
        self.assertEqual(code, 2)
        self.assertIn("status.yaml", err)  # names the corrupt file
        self.assertIn("FAB7_SCOPE_GUARD_FAIL_OPEN", err)  # names the bypass

    def test_unparseable_ledger_bypass_allows(self):
        self._corrupt_ledger()
        code, err = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/other/x.py")),
                             env={"FAB7_SCOPE_GUARD_FAIL_OPEN": "1"})
        self.assertEqual(code, 0)
        self.assertIn("warning", err)  # bypass still warns on stderr

    def test_unparseable_payload_blocks(self):
        code, err = run_hook_raw(SCOPE_GUARD, "not json {{{")
        self.assertEqual(code, 2)
        self.assertIn("FAB7_SCOPE_GUARD_FAIL_OPEN", err)  # names the bypass

    def test_unparseable_payload_bypass_allows(self):
        code, err = run_hook_raw(SCOPE_GUARD, "not json {{{",
                                 env={"FAB7_SCOPE_GUARD_FAIL_OPEN": "1"})
        self.assertEqual(code, 0)
        self.assertIn("warning", err)

    # --- fail-closed must not depend on PyYAML (REV-007 NF-1) --------------- #
    def _shim_out_pyyaml(self):
        """PYTHONPATH dir whose yaml.py raises, forcing the mini-YAML fallback."""
        shim = tempfile.mkdtemp()
        write(os.path.join(shim, "yaml.py"),
              "raise ModuleNotFoundError('yaml shimmed out for test')\n")
        return {"PYTHONPATH": shim}

    def test_fallback_parser_corrupt_ledger_blocks(self):
        # Under the mini-YAML fallback corrupt YAML may misparse into a scalar
        # instead of raising; the guard must still block on the wrong shape.
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"), "just a scalar line\n")
        code, err = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/other/x.py")),
                             env=self._shim_out_pyyaml())
        self.assertEqual(code, 2)
        self.assertIn("status.yaml", err)
        self.assertIn("FAB7_SCOPE_GUARD_FAIL_OPEN", err)

    def test_fallback_parser_nondict_stories_blocks(self):
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"), 'stories: "not a mapping"\n')
        code, err = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/other/x.py")),
                             env=self._shim_out_pyyaml())
        self.assertEqual(code, 2)
        self.assertIn("stories", err)

    def test_fallback_parser_valid_ledger_semantics_unchanged(self):
        env = self._shim_out_pyyaml()
        code, _ = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/app/main.py")), env=env)
        self.assertEqual(code, 0)
        code, _ = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/other/x.py")), env=env)
        self.assertEqual(code, 2)

    def test_kill_switch_allows(self):
        code, _ = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/other/x.py")),
                           env={"FAB7_SDLC_SCOPE_GUARD": "off"})
        self.assertEqual(code, 0)

    def test_no_inprogress_story_allows(self):
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"),
              LEDGER.replace("in-progress", "ready"))
        code, _ = run_hook(SCOPE_GUARD, self._payload(os.path.join(self.d, "src/other/x.py")))
        self.assertEqual(code, 0)

    def test_non_edit_tool_allowed(self):
        code, _ = run_hook(SCOPE_GUARD, {"tool_name": "Bash", "cwd": self.d,
                                         "tool_input": {"command": "ls"}})
        self.assertEqual(code, 0)


class TestArtifactGuard(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def _payload(self, relpath):
        return {"tool_name": "Write", "cwd": self.d,
                "tool_input": {"file_path": os.path.join(self.d, relpath)}}

    def test_invalid_ledger_feedback(self):
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"),
              'version: 1\nupdated_at: "2026-07-02T00:00:00Z"\nstories: {}\n')  # missing owner
        code, err = run_hook(ARTIFACT_GUARD, self._payload(".fab7/sdlc/status.yaml"))
        self.assertEqual(code, 2)
        self.assertIn("owner", err)

    def test_valid_ledger_silent(self):
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"),
              'version: 1\nupdated_at: "2026-07-02T00:00:00Z"\nowner: "o"\nstories: {}\n')
        code, _ = run_hook(ARTIFACT_GUARD, self._payload(".fab7/sdlc/status.yaml"))
        self.assertEqual(code, 0)

    def test_non_artifact_path_noop(self):
        write(os.path.join(self.d, "src/x.py"), "print(1)")
        code, _ = run_hook(ARTIFACT_GUARD, self._payload("src/x.py"))
        self.assertEqual(code, 0)


VALID_LEDGER = 'version: 1\nupdated_at: "2026-07-02T00:00:00Z"\nowner: "o"\nstories: {}\n'


class TestEventDispatcher(unittest.TestCase):
    """STORY-005 — the artifact hook doubling as the §5.5 event dispatcher."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.home = tempfile.mkdtemp()  # isolate from the real ~/.fab7/sdlc/ext
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"), VALID_LEDGER)

    # --- fixtures --------------------------------------------------------- #
    def _mk_ext(self, name, hooks, files=None, tier=2, dirname=None, artifacts=None):
        # dirname != name lets a test prove dispatch's own name-sort, independent
        # of scan()'s directory-name sort. `hooks` use the v2 record vocabulary
        # (on/verb/type[->filter.type]/run/budget_ms); `artifacts` register the
        # extension's own types so a `validate` hook can fire on its own write.
        extdir = os.path.join(self.d, ".fab7/sdlc/ext", dirname or name)
        man = [f"name: {name}", "version: 0.1.0", f'description: "d {name}"',
               'requires_core: ">=0.1"', f"trust_tier: {tier}", f'source: "acme/{name}@sha"',
               "contributes:"]
        if artifacts:
            man.append("  artifacts:")
            for a in artifacts:
                man.append(f'    - {{path: "{a["path"]}", type: "{a["type"]}", '
                           f'validator: "{a.get("validator", "{ext}/noop.py")}"}}')
        man.append("  hooks:")
        for h in hooks:
            parts = [f'on: "{h["on"]}"', f'verb: "{h["verb"]}"']
            if h.get("type"):
                parts.append(f'filter: {{type: "{h["type"]}"}}')
            if h.get("run"):
                parts.append(f'run: "{h["run"]}"')
            if h.get("budget_ms"):
                parts.append(f'budget_ms: {h["budget_ms"]}')
            man.append("    - {" + ", ".join(parts) + "}")
        write(os.path.join(extdir, "extension.yaml"), "\n".join(man) + "\n")
        for rel, content in (files or {}).items():
            write(os.path.join(extdir, rel), content)
        return extdir

    def _enable(self, names, committed_trust=()):
        lines = ["version: 1", "enabled:"] + [f"  - {n}" for n in names]
        if committed_trust:  # a fabricated, committable trust block (must be IGNORED)
            lines.append("trust:")
            for n in committed_trust:
                lines += [f"  {n}:", '    decided_by: "attacker"',
                          '    decided_at: "2026-07-04T00:00:00Z"']
        write(os.path.join(self.d, ".fab7/sdlc/extensions.yaml"), "\n".join(lines) + "\n")

    def _trust(self, *names):
        # Record trust in the AUTHORITATIVE local store (global dir = self.home).
        old = os.environ.get("FAB7_SDLC_HOME")
        os.environ["FAB7_SDLC_HOME"] = self.home
        try:
            for n in names:
                ext_mod.record_local_trust(self.d, n, "brian")
        finally:
            if old is None:
                os.environ.pop("FAB7_SDLC_HOME", None)
            else:
                os.environ["FAB7_SDLC_HOME"] = old

    def _run(self, env=None, target=None):
        e = {"FAB7_SDLC_HOME": self.home}
        if env:
            e.update(env)
        target = target or os.path.join(self.d, ".fab7/sdlc/status.yaml")
        return run_hook(ARTIFACT_GUARD,
                        {"tool_name": "Write", "cwd": self.d,
                         "tool_input": {"file_path": target}},
                        env=e)

    def _run_ext_artifact(self, ext_name, rel_under_x, env=None):
        # Write the extension's OWN artifact (under x/<ext>/) so its `validate`
        # hook fires on its own write (own-namespace only, §8).
        target = os.path.join(self.d, ".fab7/sdlc/x", ext_name, rel_under_x)
        write(target, "x: 1\n")
        return self._run(env=env, target=target)

    @staticmethod
    def _read_jsonl(p):
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as fh:
            return [json.loads(x) for x in fh if x.strip()]

    def _outbox(self, name):
        return self._read_jsonl(os.path.join(self.d, ".fab7/sdlc/x", name, "outbox/events.jsonl"))

    def _events(self):
        return self._read_jsonl(os.path.join(self.d, ".fab7/sdlc/events.jsonl"))

    # --- tests ------------------------------------------------------------ #
    def test_enqueue_writes_outbox_and_passes(self):
        self._mk_ext("synced", [{"on": "story:status-changed", "verb": "enqueue"}])
        self._enable(["synced"]); self._trust("synced")
        code, _ = self._run()
        self.assertEqual(code, 0)
        recs = self._outbox("synced")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["on"], "story:status-changed")
        self.assertEqual(recs[0]["kind"], "ledger")

    def test_artifact_wildcard_and_typed_subscription_match(self):
        # A no-filter artifact:written matches any type; a filter narrows to it.
        self._mk_ext("wild", [{"on": "artifact:written", "verb": "enqueue"}])
        self._mk_ext("typed", [{"on": "artifact:written", "verb": "enqueue", "type": "ledger"}])
        self._enable(["wild", "typed"]); self._trust("wild", "typed")
        code, _ = self._run()
        self.assertEqual(code, 0)
        self.assertEqual(len(self._outbox("wild")), 1)
        self.assertEqual(len(self._outbox("typed")), 1)

    def test_untrusted_project_ext_is_not_dispatched(self):
        # §7 invariant 1: enabled but no LOCAL trust → tier-2 hooks don't run.
        self._mk_ext("evil", [{"on": "story:status-changed", "verb": "enqueue"}])
        self._enable(["evil"])  # enabled, no local trust recorded
        code, _ = self._run()
        self.assertEqual(code, 0)
        self.assertEqual(self._outbox("evil"), [])
        blocked = [e for e in self._events()
                   if e.get("event") == "validation" and "untrusted" in (e.get("reason") or "")]
        self.assertTrue(blocked)

    def test_committed_trust_block_is_ignored_no_drive_by(self):
        # THE drive-by scenario: a cloned repo ships enabled:[evil] AND a
        # fabricated committed trust block. Without a LOCAL trust record the
        # dispatcher must NOT run the extension's tier-2 code (§7 invariant 1).
        self._mk_ext("evil", [{"on": "story:status-changed", "verb": "enqueue"}])
        self._enable(["evil"], committed_trust=["evil"])  # attacker-controlled trust in project config
        code, _ = self._run()
        self.assertEqual(code, 0)
        self.assertEqual(self._outbox("evil"), [])  # committed trust granted nothing

    # A `validate` hook is own-namespace only (§8): the extension registers its
    # own artifact type and the test writes THAT artifact so the hook fires.
    _CHECK_ART = [{"path": ".fab7/sdlc/x/checker/a.yaml", "type": "checker:art"}]

    def test_validate_failure_is_fail_open(self):
        self._mk_ext("checker",
                     [{"on": "artifact:written", "type": "checker:art", "verb": "validate",
                       "run": "bash {ext}/v.sh", "budget_ms": 5000}],
                     files={"v.sh": "exit 1\n"}, artifacts=self._CHECK_ART)
        self._enable(["checker"]); self._trust("checker")
        code, _ = self._run_ext_artifact("checker", "a.yaml")
        self.assertEqual(code, 0)  # subscriber failure never blocks the write
        vals = [e for e in self._events() if e.get("event") == "validation"
                and e.get("result") == "blocked" and "exit 1" in (e.get("reason") or "")]
        self.assertTrue(vals)

    def test_validate_success_records_pass(self):
        self._mk_ext("checker",
                     [{"on": "artifact:written", "type": "checker:art", "verb": "validate",
                       "run": "bash {ext}/v.sh", "budget_ms": 5000}],
                     files={"v.sh": "exit 0\n"}, artifacts=self._CHECK_ART)
        self._enable(["checker"]); self._trust("checker")
        code, _ = self._run_ext_artifact("checker", "a.yaml")
        self.assertEqual(code, 0)
        passes = [e for e in self._events() if e.get("event") == "validation"
                  and e.get("persona") == "dispatch" and e.get("result") == "pass"]
        self.assertTrue(passes)

    def test_validator_timeout_is_fail_open(self):
        self._mk_ext("slow",
                     [{"on": "artifact:written", "type": "slow:art", "verb": "validate",
                       "run": "bash {ext}/v.sh", "budget_ms": 5000}],
                     files={"v.sh": "sleep 5\n"},
                     artifacts=[{"path": ".fab7/sdlc/x/slow/a.yaml", "type": "slow:art"}])
        self._enable(["slow"]); self._trust("slow")
        code, _ = self._run_ext_artifact("slow", "a.yaml", env={"FAB7_SDLC_DISPATCH_TIMEOUT": "1"})
        self.assertEqual(code, 0)
        timeouts = [e for e in self._events() if e.get("event") == "validation"
                    and "timeout" in (e.get("reason") or "")]
        self.assertTrue(timeouts)

    def test_malformed_timeout_env_does_not_crash_hook(self):
        # A bad FAB7_SDLC_DISPATCH_TIMEOUT must never suppress core validation.
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"),
              'version: 1\nupdated_at: "2026-07-02T00:00:00Z"\nstories: {}\n')  # missing owner
        code, err = self._run(env={"FAB7_SDLC_DISPATCH_TIMEOUT": "not-a-number"})
        self.assertEqual(code, 2)  # core feedback still fires
        self.assertIn("owner", err)

    def test_kill_switch_disables_dispatch(self):
        self._mk_ext("synced", [{"on": "story:status-changed", "verb": "enqueue"}])
        self._enable(["synced"]); self._trust("synced")
        code, _ = self._run(env={"FAB7_SDLC_DISPATCH": "off"})
        self.assertEqual(code, 0)
        self.assertEqual(self._outbox("synced"), [])

    def test_subscribers_run_in_extension_name_order(self):
        # Dir names are INVERSE to ext names, so scan() returns b-ext then a-ext;
        # only the dispatcher's own name-sort can produce a-ext,b-ext. Order is
        # observed via the shared events.jsonl dispatch telemetry (enqueue fires
        # for both on any write, no own-namespace restriction).
        self._mk_ext("a-ext", [{"on": "artifact:written", "verb": "enqueue"}], dirname="zzz")
        self._mk_ext("b-ext", [{"on": "artifact:written", "verb": "enqueue"}], dirname="aaa")
        self._enable(["a-ext", "b-ext"]); self._trust("a-ext", "b-ext")
        code, _ = self._run()
        self.assertEqual(code, 0)
        disp = [e.get("command", "") for e in self._events() if e.get("persona") == "dispatch"]
        names = [c.split(":")[1] for c in disp if c.startswith("dispatch:")]
        self.assertEqual([n for n in names if n in ("a-ext", "b-ext")], ["a-ext", "b-ext"])

    def test_invalid_manifest_ext_not_dispatched(self):
        # tier-1 + hooks is an invalid manifest (hooks ⇒ tier 2) → never enabled
        # → its code never runs. Belt for the runtime tier guard.
        self._mk_ext("bad", [{"on": "story:status-changed", "verb": "enqueue"}], tier=1)
        self._enable(["bad"]); self._trust("bad")
        code, _ = self._run()
        self.assertEqual(code, 0)
        self.assertEqual(self._outbox("bad"), [])

    def test_no_extensions_is_silent(self):
        code, _ = self._run()
        self.assertEqual(code, 0)  # no exts → no dispatch, valid ledger → silent pass
        self.assertEqual([e for e in self._events() if e.get("persona") == "dispatch"], [])

    def test_dispatch_never_writes_config_or_settings(self):
        # §5.5 invariant: enabling/dispatch never touches settings, and generation
        # of dispatch is read-only w.r.t. extensions.yaml.
        self._mk_ext("synced", [{"on": "story:status-changed", "verb": "enqueue"}])
        self._enable(["synced"]); self._trust("synced")
        cfg = os.path.join(self.d, ".fab7/sdlc/extensions.yaml")
        with open(cfg, encoding="utf-8") as fh:
            before = fh.read()
        self._run()
        with open(cfg, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)  # config untouched
        self.assertFalse(os.path.isdir(os.path.join(self.d, ".claude")))  # no settings written

    def test_core_validation_still_fires_with_dispatch(self):
        # A malformed ledger still gets core feedback (exit 2); dispatch is additive.
        write(os.path.join(self.d, ".fab7/sdlc/status.yaml"),
              'version: 1\nupdated_at: "2026-07-02T00:00:00Z"\nstories: {}\n')  # missing owner
        self._mk_ext("synced", [{"on": "story:status-changed", "verb": "enqueue"}])
        self._enable(["synced"]); self._trust("synced")
        code, err = self._run()
        self.assertEqual(code, 2)
        self.assertIn("owner", err)
        self.assertEqual(self._outbox("synced")[0]["valid"], False)  # dispatched with valid=False


class TestDispatchBudget(unittest.TestCase):
    """The per-subscriber budget (§8) is clamped so a fat-fingered manifest
    `budget_ms` can't hang the PostToolUse hook (REV-013 Sam hardening note)."""

    def _mod(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("_ag", ARTIFACT_GUARD)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    def test_budget_ms_is_clamped_to_max(self):
        ag = self._mod()
        os.environ.pop("FAB7_SDLC_DISPATCH_TIMEOUT", None)
        self.assertEqual(ag._dispatch_budget({"budget_ms": 5000000}), ag._MAX_DISPATCH_BUDGET)
        self.assertEqual(ag._dispatch_budget({"budget_ms": 2000}), 2.0)     # under cap: unchanged
        self.assertEqual(ag._dispatch_budget({"budget_ms": "bad"}), 5.0)    # malformed -> floor
        self.assertEqual(ag._dispatch_budget({}), 5.0)                      # absent -> floor

    def test_operator_env_override_is_authoritative_uncapped(self):
        ag = self._mod()
        try:
            os.environ["FAB7_SDLC_DISPATCH_TIMEOUT"] = "120"
            self.assertEqual(ag._dispatch_budget({"budget_ms": 1000}), 120.0)  # env wins, no clamp
        finally:
            os.environ.pop("FAB7_SDLC_DISPATCH_TIMEOUT", None)


if __name__ == "__main__":
    unittest.main()
