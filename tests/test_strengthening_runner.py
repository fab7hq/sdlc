"""STORY-016 — the strengthening runner: fail-closed polarity made mechanical (FR-8).

Core, not an agent, executes each enabled strengthening check for a gate with the
DECIDED polarity (docs/architecture.md §6 rule 5, §7 `gate:*`):

  * exit 0                      -> pass
  * clean non-zero exit         -> blocked (a real collision; output = evidence)
  * crash / missing binary /    -> blocked, fail-closed (reason captured; DISTINCT
    unparseable / timeout          from a clean non-zero — silence never a pass)
  * degraded extension (§7)     -> skipped-with-log (never pass, never blocked)

Substituted values ({a}/{b}/{paths}) are shlex-quoted into inert data before
substitution and the check runs without a shell (closes FOLLOWUP-EXT-5). A check
can only turn pass -> blocked, never blocked -> pass.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402


def strong_ext(name="alpha", check="python3 {ext}/g.py disjoint --a {a} --b {b}",
               gate="G2_SCOPE", degraded=False, evidence="blast-radius disjointness"):
    """An enabled-extension dict contributing one strengthening check for `gate`."""
    return {"name": name, "path": f"/abs/{name}", "tier": 1, "root_kind": "bundled",
            "enabled": True, "reason": "x", "degraded": degraded,
            "missing_tools": [{"bin": "codegraph", "install_url": "https://ex"}] if degraded else [],
            "manifest": {"name": name, "trust_tier": 1,
                "requires_tools": [{"bin": "codegraph", "optional": True}] if degraded else [],
                "contributes": {"strengthens": [
                    {"gate": gate, "evidence": evidence, "check": check}]}}}


def runner_pass(argv, timeout):
    return 0, "all good\n", ""


def runner_nonzero(argv, timeout):
    return 3, "some stdout", "collision detail on stderr"


def runner_crash(argv, timeout):
    raise OSError("No such file or directory: 'python3'")


def runner_timeout(argv, timeout):
    raise subprocess.TimeoutExpired(argv, timeout)


class TestVerdicts(unittest.TestCase):
    def _one(self, runner, **kw):
        r = ext.Resolver([strong_ext(**kw)], {})
        return r.run_strengthening("G2_SCOPE", subs={"a": "x", "b": "y"}, runner=runner)[0]

    def test_pass(self):
        v = self._one(runner_pass)
        self.assertEqual(v["status"], "pass")
        self.assertEqual(v["reason"], "ok")
        self.assertIn("all good", v["output"])

    def test_clean_nonzero_is_blocked_collision(self):
        v = self._one(runner_nonzero)
        self.assertEqual(v["status"], "blocked")
        self.assertEqual(v["reason"], "nonzero-exit")
        self.assertIn("exited 3", v["detail"])
        # a clean non-zero captures the check's output as evidence
        self.assertIn("collision detail", v["output"])

    def test_crash_is_failclosed_blocked_distinct_from_nonzero(self):
        v = self._one(runner_crash)
        self.assertEqual(v["status"], "blocked")
        self.assertEqual(v["reason"], "crash")          # DISTINCT from nonzero-exit
        self.assertIn("could not run", v["detail"])

    def test_timeout_is_failclosed_blocked(self):
        v = self._one(runner_timeout)
        self.assertEqual(v["status"], "blocked")
        self.assertEqual(v["reason"], "timeout")
        self.assertIn("fail-closed", v["detail"])

    def test_unparseable_command_is_failclosed(self):
        # an unbalanced quote after substitution cannot shlex.split -> fail-closed
        v = self._one(runner_pass, check='echo "unterminated {a}')
        self.assertEqual(v["status"], "blocked")
        self.assertEqual(v["reason"], "crash")
        self.assertIn("unparseable", v["detail"])

    def test_empty_command_is_failclosed(self):
        r = ext.Resolver([strong_ext(check="   ")], {})
        v = r.run_strengthening("G2_SCOPE", subs={}, runner=runner_pass)[0]
        self.assertEqual(v["status"], "blocked")
        self.assertEqual(v["reason"], "crash")
        self.assertIn("empty check command", v["detail"])


class TestSafeSubstitution(unittest.TestCase):
    def test_metacharacters_are_inert_single_token(self):
        captured = {}

        def capture(argv, timeout):
            captured["argv"] = argv
            return 0, "", ""
        r = ext.Resolver([strong_ext(check="python3 {ext}/g.py --a {a} --b {b}")], {})
        malicious = "x; touch /tmp/pwned && echo $HOME"
        r.run_strengthening("G2_SCOPE", subs={"a": malicious, "b": "ok"}, runner=capture)
        argv = captured["argv"]
        # the whole malicious string survives as exactly ONE argv token — never
        # split into ';', 'touch', ... and the {ext} path is expanded absolute
        self.assertIn(malicious, argv)
        self.assertEqual(argv[0], "python3")
        self.assertTrue(argv[1].startswith("/abs/alpha/"))
        self.assertNotIn("touch", argv[2:])  # only present inside the single quoted value

    def test_paths_placeholder_quoted(self):
        captured = {}

        def capture(argv, timeout):
            captured["argv"] = argv
            return 0, "", ""
        r = ext.Resolver([strong_ext(check="python3 {ext}/g.py br {paths}")], {})
        r.run_strengthening("G2_SCOPE", subs={"paths": "a file.py"}, runner=capture)
        self.assertIn("a file.py", captured["argv"])  # spaces do not split the value


class TestDegradedSkip(unittest.TestCase):
    def test_degraded_check_is_skipped_never_pass_never_blocked(self):
        r = ext.Resolver([strong_ext(degraded=True)], {})
        results = r.run_strengthening("G2_SCOPE", subs={"a": "x", "b": "y"}, runner=runner_pass)
        self.assertEqual(len(results), 1)
        v = results[0]
        self.assertEqual(v["status"], "skipped")
        self.assertEqual(v["reason"], "degraded")
        self.assertIsNone(v["cmd"])              # nothing was executed
        self.assertIn("core floor", v["detail"])

    def test_degraded_does_not_run_the_command(self):
        ran = []
        r = ext.Resolver([strong_ext(degraded=True)], {})
        r.run_strengthening("G2_SCOPE", subs={"a": "x", "b": "y"},
                            runner=lambda argv, t: ran.append(argv) or (0, "", ""))
        self.assertEqual(ran, [])


class TestOrderingAndAggregate(unittest.TestCase):
    def test_extension_name_order(self):
        r = ext.Resolver([strong_ext("zeta"), strong_ext("alpha"), strong_ext("mid")], {})
        results = r.run_strengthening("G2_SCOPE", subs={"a": "x", "b": "y"}, runner=runner_pass)
        self.assertEqual([v["ext"] for v in results], ["alpha", "mid", "zeta"])

    def test_only_matching_gate(self):
        r = ext.Resolver([strong_ext("alpha", gate="G2_SCOPE"),
                          strong_ext("beta", gate="G4_REVIEW")], {})
        results = r.run_strengthening("G2_SCOPE", subs={"a": "x", "b": "y"}, runner=runner_pass)
        self.assertEqual([v["ext"] for v in results], ["alpha"])

    def test_no_checks_is_empty(self):
        r = ext.Resolver([], {})
        self.assertEqual(r.run_strengthening("G2_SCOPE"), [])


class TestTelemetry(unittest.TestCase):
    def test_executed_checks_emit_skips_do_not(self):
        events = []
        r = ext.Resolver([strong_ext("alpha"), strong_ext("beta", degraded=True)], {})
        # alpha runs (blocked), beta is degraded (skipped)
        r.run_strengthening("G2_SCOPE", subs={"a": "x", "b": "y"},
                            runner=runner_nonzero, emit=events.append)
        self.assertEqual(len(events), 1)          # only the executed check emitted
        self.assertEqual(events[0]["ext"], "alpha")
        self.assertEqual(events[0]["status"], "blocked")

    def test_emit_failure_is_not_load_bearing(self):
        def boom(result):
            raise RuntimeError("telemetry sink down")
        r = ext.Resolver([strong_ext("alpha")], {})
        # a raising emit must not change the verdict nor propagate
        v = r.run_strengthening("G2_SCOPE", subs={"a": "x", "b": "y"},
                                runner=runner_pass, emit=boom)[0]
        self.assertEqual(v["status"], "pass")


class TestCLI(unittest.TestCase):
    """Drive the `run-checks` subcommand end-to-end (real subprocess, hermetic:
    the check is a plain `python3 -c`, --root points at an empty dir so telemetry
    no-ops, and load() is stubbed to return our fixture Resolver)."""

    def _run(self, ext_obj, subs):
        orig = ext.load
        ext.load = lambda *a, **k: (ext.Resolver([ext_obj], {}), {"all": [], "enabled": []})
        argv = ["--root", self.tmp, "run-checks", "--gate", "G2_SCOPE"]
        for kv in subs:
            argv += ["--sub", kv]
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = ext.main(argv)
        finally:
            ext.load = orig
        return code, out.getvalue(), err.getvalue()

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def test_pass_exits_zero(self):
        e = strong_ext(check="python3 -c {code}")
        code, out, err = self._run(e, ["code=pass"])
        self.assertEqual(code, 0)
        self.assertIn("0 blocked", out)

    def test_blocked_exits_one(self):
        e = strong_ext(check="python3 -c {code}")
        code, out, err = self._run(e, ["code=import sys; sys.exit(7)"])
        self.assertEqual(code, 1)               # aggregate: any blocked -> non-zero exit
        self.assertIn("1 blocked", out)

    def test_malformed_sub_warns_not_silent(self):
        # a --sub without '=' is a typo; it must warn (REV-018), not vanish and
        # leave the check to block mysteriously on an unfilled token
        e = strong_ext(check="python3 -c {code}")
        code, out, err = self._run(e, ["code=pass", "typo_no_equals"])
        self.assertIn("ignoring --sub", err)
        self.assertIn("typo_no_equals", err)
        self.assertEqual(code, 0)  # the valid sub still ran

    def test_json_output(self):
        e = strong_ext(check="python3 -c {code}")
        orig = ext.load
        ext.load = lambda *a, **k: (ext.Resolver([e], {}), {"all": [], "enabled": []})
        try:
            with redirect_stdout(io.StringIO()) as out:
                code = ext.main(["--root", self.tmp, "run-checks", "--gate", "G2_SCOPE",
                                 "--sub", "code=pass", "--json"])
        finally:
            ext.load = orig
        data = json.loads(out.getvalue())
        self.assertEqual(data[0]["status"], "pass")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
