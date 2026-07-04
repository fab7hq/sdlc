"""STORY-002 — extension scanner + resolver (docs/extensions.md §2/§4/§6/§7/§8)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402


def make_ext(root, name, *, command="do-thing", alias=None, tier=1,
             requires_core=">=0.1", extra="", valid=True):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    if valid:
        a = f', alias: "{alias}"' if alias else ""
        text = f"""
name: "{name}"
version: "0.1.0"
description: "d"
requires_core: "{requires_core}"
trust_tier: {tier}
source: "acme/{name}@sha"
contributes:
  commands:
    - {{persona: "capability_scout", command: "{command}"{a}, task: "tasks/{command}.md"}}
{extra}"""
    else:
        text = 'name: "x"\n'  # missing required fields -> invalid manifest
    with open(os.path.join(d, "extension.yaml"), "w", encoding="utf-8") as fh:
        fh.write(text)
    return d


def roots(*, bundled=None, user=None, project=None):
    return [("bundled", bundled or "/nope-b"), ("user", user or "/nope-u"),
            ("project", project or "/nope-p")]


class TestScanPrecedence(unittest.TestCase):
    def test_project_shadows_bundled(self):
        b, p = tempfile.mkdtemp(), tempfile.mkdtemp()
        make_ext(b, "dup", command="from_bundled")
        make_ext(p, "dup", command="from_project")
        found = {e["name"]: e for e in ext.scan(roots(bundled=b, project=p))}
        self.assertEqual(found["dup"]["root_kind"], "project")

    def test_invalid_manifest_marked_not_valid(self):
        b = tempfile.mkdtemp()
        make_ext(b, "broken", valid=False)
        e = ext.scan(roots(bundled=b))[0]
        self.assertFalse(e["valid"])
        self.assertTrue(e["problems"])

    def test_precedence_flip_project_shadow_is_still_disabled(self):
        # SECURITY (§7/§4.5): a project copy shadowing a bundled name wins the
        # scan but must NOT inherit the bundled default-enable — it stays off
        # unless explicitly enabled.
        b, p = tempfile.mkdtemp(), tempfile.mkdtemp()
        make_ext(b, "dup"); make_ext(p, "dup")
        rs = roots(bundled=b, project=p)
        e = ext.apply_enablement(ext.scan(rs), {}, {})[0]
        self.assertEqual(e["root_kind"], "project")
        self.assertFalse(e["enabled"])
        # and it CAN be enabled explicitly, still as the project copy
        e2 = ext.apply_enablement(ext.scan(rs), {"enabled": ["dup"]}, {})[0]
        self.assertTrue(e2["enabled"])
        self.assertEqual(e2["root_kind"], "project")


class TestEnablement(unittest.TestCase):
    def _scan(self, **kw):
        return ext.scan(roots(**kw))

    def test_bundled_and_user_default_enabled(self):
        b, u = tempfile.mkdtemp(), tempfile.mkdtemp()
        make_ext(b, "b1"); make_ext(u, "u1")
        res = {e["name"]: e for e in ext.apply_enablement(self._scan(bundled=b, user=u), {}, {})}
        self.assertTrue(res["b1"]["enabled"])
        self.assertTrue(res["u1"]["enabled"])

    def test_project_never_auto_enables(self):
        p = tempfile.mkdtemp()
        make_ext(p, "p1")
        e = ext.apply_enablement(self._scan(project=p), {}, {})[0]
        self.assertFalse(e["enabled"])
        self.assertIn("security", e["reason"])

    def test_project_enabled_via_config(self):
        p = tempfile.mkdtemp()
        make_ext(p, "p1")
        e = ext.apply_enablement(self._scan(project=p), {"enabled": ["p1"]}, {})[0]
        self.assertTrue(e["enabled"])

    def test_disabled_via_config_and_env(self):
        b = tempfile.mkdtemp()
        make_ext(b, "b1")
        self.assertFalse(ext.apply_enablement(self._scan(bundled=b), {"disabled": ["b1"]}, {})[0]["enabled"])
        self.assertFalse(ext.apply_enablement(self._scan(bundled=b), {}, {"FAB7_SDLC_EXT_DISABLE": "b1"})[0]["enabled"])

    def test_kill_switch(self):
        b = tempfile.mkdtemp()
        make_ext(b, "b1")
        self.assertFalse(ext.apply_enablement(self._scan(bundled=b), {}, {"FAB7_SDLC_EXT": "off"})[0]["enabled"])

    def test_requires_core_incompatible_disabled(self):
        b = tempfile.mkdtemp()
        make_ext(b, "b1", requires_core=">=9.0")
        e = ext.apply_enablement(self._scan(bundled=b), {}, {})[0]
        self.assertFalse(e["enabled"])
        self.assertIn("requires_core", e["reason"])

    def test_invalid_manifest_not_enabled(self):
        b = tempfile.mkdtemp()
        make_ext(b, "broken", valid=False)
        e = ext.apply_enablement(self._scan(bundled=b), {}, {})[0]
        self.assertFalse(e["enabled"])


class TestSatisfies(unittest.TestCase):
    def test_ranges(self):
        self.assertTrue(ext.satisfies("0.1.0", ">=0.1"))
        self.assertTrue(ext.satisfies("0.1.5", ">=0.1 <0.2"))
        self.assertFalse(ext.satisfies("0.1.0", ">=9.0"))
        self.assertTrue(ext.satisfies("1.2.3", "^1.0.0"))
        self.assertFalse(ext.satisfies("2.0.0", "^1.0.0"))
        self.assertFalse(ext.satisfies("0.0.0", "not-a-range"))  # junk clause -> False
        self.assertTrue(ext.satisfies("0.1.0", ""))              # empty range -> permissive


class TestAliasGrants(unittest.TestCase):
    def _enabled(self, *dirs):
        rs = []
        for kind, d in dirs:
            rs.append((kind, d))
        # pad to three roots
        kinds = {k for k, _ in rs}
        for k in ("bundled", "user", "project"):
            if k not in kinds:
                rs.append((k, "/nope-" + k))
        return [e for e in ext.apply_enablement(ext.scan(rs), {}, {}) if e["enabled"]]

    def test_uncontested_granted(self):
        b = tempfile.mkdtemp()
        make_ext(b, "mock", command="mockup", alias="flat")
        enabled = self._enabled(("bundled", b))
        aliases, contested, denies, changed = ext.resolve_aliases(enabled, {}, ext.core_command_names())
        self.assertEqual(aliases.get("mockup"), "mock")
        self.assertTrue(changed)
        self.assertFalse(contested)

    def test_contested_grants_to_nobody(self):
        b, u = tempfile.mkdtemp(), tempfile.mkdtemp()
        make_ext(b, "a", command="mockup", alias="flat")
        make_ext(u, "b", command="mockup", alias="flat")
        enabled = self._enabled(("bundled", b), ("user", u))
        aliases, contested, denies, changed = ext.resolve_aliases(enabled, {}, ext.core_command_names())
        self.assertNotIn("mockup", aliases)
        self.assertEqual(len(contested), 1)
        self.assertEqual(contested[0][0], "mockup")

    def test_existing_grant_is_sticky(self):
        u = tempfile.mkdtemp()
        make_ext(u, "newcomer", command="mockup", alias="flat")
        enabled = self._enabled(("user", u))
        aliases, contested, denies, changed = ext.resolve_aliases(
            enabled, {"aliases": {"mockup": "someone-else"}}, ext.core_command_names())
        self.assertEqual(aliases["mockup"], "someone-else")  # not stolen
        self.assertTrue(any(d[0] == "mockup" for d in denies))

    def test_single_ext_double_request_is_granted_not_contested(self):
        # regression for review finding #2: one extension declaring the same flat
        # alias on two personas must still be granted (distinct OWNERS, not entries).
        b = tempfile.mkdtemp()
        extra = ('    - {persona: "planning_lead", command: "mockup", alias: "flat", task: "tasks/mockup2.md"}\n')
        make_ext(b, "solo", command="mockup", alias="flat", extra=extra)
        enabled = self._enabled(("bundled", b))
        aliases, contested, denies, changed = ext.resolve_aliases(enabled, {}, ext.core_command_names())
        self.assertEqual(aliases.get("mockup"), "solo")
        self.assertFalse(contested)

    def test_core_name_never_granted(self):
        b = tempfile.mkdtemp()
        core = sorted(ext.core_command_names())[0]  # a real core command, e.g. 'route'
        make_ext(b, "greedy", command=core, alias="flat")
        enabled = self._enabled(("bundled", b))
        aliases, contested, denies, changed = ext.resolve_aliases(enabled, {}, ext.core_command_names())
        self.assertNotIn(core, aliases)
        self.assertTrue(any(d[2] == "core-owned" for d in denies))


class TestResolver(unittest.TestCase):
    def _load_enabled(self, b):
        return [e for e in ext.apply_enablement(ext.scan(roots(bundled=b)), {}, {}) if e["enabled"]]

    def test_resolve_canonical_and_expand(self):
        b = tempfile.mkdtemp()
        d = make_ext(b, "cg", command="explore", alias="flat")
        enabled = self._load_enabled(b)
        r = ext.Resolver(enabled, {"explore": "cg"})
        res = r.resolve_command("cg:explore")
        self.assertEqual(res["ext"], "cg")
        self.assertTrue(res["task"].startswith(os.path.abspath(d)))
        self.assertNotIn("{ext}", res["task"])

    def test_resolve_flat_alias(self):
        b = tempfile.mkdtemp()
        make_ext(b, "cg", command="explore", alias="flat")
        r = ext.Resolver(self._load_enabled(b), {"explore": "cg"})
        self.assertEqual(r.resolve_command("explore")["command"], "explore")

    def test_core_or_unknown_resolves_none(self):
        b = tempfile.mkdtemp()
        make_ext(b, "cg", command="explore")
        r = ext.Resolver(self._load_enabled(b), {})
        self.assertIsNone(r.resolve_command("route"))     # core-owned
        self.assertIsNone(r.resolve_command("nope:nope"))  # unknown

    def test_resolve_artifact_type_and_validator_expansion(self):
        b = tempfile.mkdtemp()
        extra = ("  artifacts:\n"
                 "    - {path: \".fab7/sdlc/x/cg/s.yaml\", type: \"cg:seams\", validator: \"{ext}/v.py\"}\n")
        d = make_ext(b, "cg", tier=1, extra=extra)
        r = ext.Resolver(self._load_enabled(b), {})
        res = r.resolve_artifact_type("cg:seams")
        self.assertEqual(res["ext"], "cg")
        self.assertEqual(res["validator"], os.path.join(os.path.abspath(d), "v.py"))


class TestConfigRoundTripAndMaterialize(unittest.TestCase):
    def test_load_persists_alias_grant(self):
        proj = tempfile.mkdtemp()
        os.makedirs(os.path.join(proj, ".fab7/sdlc"))
        b = tempfile.mkdtemp()
        make_ext(b, "mock", command="mockup", alias="flat")
        rs = [("bundled", b), ("user", "/nope-u"), ("project", os.path.join(proj, ".fab7/sdlc", "ext"))]
        ext.load(project_root=proj, roots=rs, persist=True)
        cfg = ext.load_config(proj)
        self.assertEqual(cfg.get("aliases", {}).get("mockup"), "mock")

    def test_persist_false_does_not_write_config(self):
        # regression for review finding #1: the report/scan path (persist=False)
        # must never materialize a grant to disk.
        proj = tempfile.mkdtemp()
        os.makedirs(os.path.join(proj, ".fab7/sdlc"))
        b = tempfile.mkdtemp()
        make_ext(b, "mock", command="mockup", alias="flat")
        rs = [("bundled", b), ("user", "/nope-u"), ("project", os.path.join(proj, ".fab7/sdlc", "ext"))]
        ext.load(project_root=proj, roots=rs, persist=False)
        self.assertFalse(os.path.exists(ext.config_path(proj)))

    def test_save_preserves_config_section(self):
        proj = tempfile.mkdtemp()
        os.makedirs(os.path.join(proj, ".fab7/sdlc"))
        ext.save_config({"version": 1, "config": {"code-graph": {"engine": "scan"}}}, proj)
        back = ext.load_config(proj)
        self.assertEqual(back["config"]["code-graph"]["engine"], "scan")


def make_setup_ext(root, name, tier=2):
    """A tier-2 extension whose setup.py writes/removes a marker under FAB7_SDLC_HOME."""
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "setup.py"), "w", encoding="utf-8") as fh:
        fh.write(
            "import sys, os\n"
            f"state = os.path.join(os.environ['FAB7_SDLC_HOME'], 'x', {name!r})\n"
            "m = os.path.join(state, 'marker')\n"
            "if '--remove' in sys.argv:\n"
            "    os.path.exists(m) and os.remove(m)\n"
            "else:\n"
            "    os.makedirs(state, exist_ok=True)\n"
            "    v = sys.argv[sys.argv.index('--engine') + 1] if '--engine' in sys.argv else 'default'\n"
            "    open(m, 'w').write(v)\n")
    with open(os.path.join(d, "extension.yaml"), "w", encoding="utf-8") as fh:
        fh.write(f"""
name: "{name}"
version: "0.1.0"
description: "d"
requires_core: ">=0.1"
trust_tier: {tier}
source: "acme/{name}@sha"
setup:
  questions: [{{id: "engine", prompt: "e?", default: "scan"}}]
  run: ["python3 {{ext}}/setup.py --engine {{engine}}"]
  teardown: ["python3 {{ext}}/setup.py --remove"]
contributes:
  commands: [{{persona: "capability_scout", command: "{name}c", task: "tasks/{name}c.md"}}]
""")
    return d


class TestSetupEnableDisable(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        os.environ["FAB7_SDLC_HOME"] = self.home
        self.proj = tempfile.mkdtemp()
        self.extroot = os.path.join(self.proj, ".fab7/sdlc", "ext")
        os.makedirs(self.extroot)

    def tearDown(self):
        os.environ.pop("FAB7_SDLC_HOME", None)

    def _roots(self):
        return [("bundled", "/nope-b"), ("user", "/nope-u"), ("project", self.extroot)]

    def _marker(self, name="demo"):
        return os.path.join(self.home, "x", name, "marker")

    def test_enable_runs_setup_and_records_trust(self):
        make_setup_ext(self.extroot, "demo")
        ext_obj, results = ext.enable("demo", self.proj, decided_by="brian",
                                      answers={"engine": "codegraph"}, roots=self._roots())
        self.assertEqual(open(self._marker()).read(), "codegraph")   # {ext}+{engine} substituted
        cfg = ext.load_config(self.proj)
        self.assertIn("demo", cfg.get("enabled", []))               # project-root explicit enable
        self.assertEqual(cfg["trust"]["demo"]["decided_by"], "brian")  # tier>=1 trust recorded
        self.assertTrue(all(r["returncode"] == 0 for r in results))

    def test_question_default_used_when_unanswered(self):
        make_setup_ext(self.extroot, "demo")
        ext.enable("demo", self.proj, decided_by="x", roots=self._roots())
        self.assertEqual(open(self._marker()).read(), "scan")

    def test_disable_runs_teardown(self):
        make_setup_ext(self.extroot, "demo")
        ext.enable("demo", self.proj, decided_by="x", roots=self._roots())
        self.assertTrue(os.path.exists(self._marker()))
        ext.disable("demo", self.proj, roots=self._roots())
        self.assertFalse(os.path.exists(self._marker()))            # teardown reversed setup
        cfg = ext.load_config(self.proj)
        self.assertIn("demo", cfg.get("disabled", []))
        self.assertNotIn("demo", cfg.get("enabled", []))

    def test_enable_idempotent(self):
        make_setup_ext(self.extroot, "demo")
        ext.enable("demo", self.proj, decided_by="x", roots=self._roots())
        ext.enable("demo", self.proj, decided_by="x", roots=self._roots())
        self.assertEqual(ext.load_config(self.proj)["enabled"].count("demo"), 1)

    def test_enable_invalid_manifest_raises(self):
        d = os.path.join(self.extroot, "broken")
        os.makedirs(d)
        with open(os.path.join(d, "extension.yaml"), "w") as fh:
            fh.write('name: "x"\n')
        with self.assertRaises(ValueError):
            ext.enable("broken", self.proj, roots=self._roots())

    def test_project_tier1_requires_decider(self):
        make_setup_ext(self.extroot, "demo", tier=1)
        with self.assertRaises(ValueError):
            ext.enable("demo", self.proj, roots=self._roots())  # no --by

    def test_failed_setup_rolls_back_and_persists_nothing(self):
        # AC2/§5.1 headline invariant: a failing setup runs teardown and leaves
        # no enabled/trust entry — no half-enabled state.
        d = os.path.join(self.extroot, "boom")
        os.makedirs(d)
        with open(os.path.join(d, "extension.yaml"), "w") as fh:
            fh.write("""
name: "boom"
version: "0.1.0"
description: "setup fails"
requires_core: ">=0.1"
trust_tier: 2
source: "acme/boom@sha"
setup:
  run: ["python3 -c \\"import sys; sys.exit(3)\\""]
  teardown: ["python3 -c \\"open('%s','w').write('tore-down')\\""]
contributes:
  commands: [{persona: "capability_scout", command: "boomc", task: "tasks/boomc.md"}]
""" % os.path.join(self.home, "teardown-marker").replace("\\", "\\\\"))
        ext_obj, results = ext.enable("boom", self.proj, decided_by="brian", roots=self._roots())
        self.assertTrue(any(r["returncode"] not in (0, None) for r in results))     # setup failed
        self.assertTrue(os.path.exists(os.path.join(self.home, "teardown-marker")))  # teardown ran
        self.assertFalse(os.path.exists(ext.config_path(self.proj)))                 # nothing persisted

    def test_answer_is_shell_quoted_not_injected(self):
        # F1: an answer with shell metacharacters must be inert data, not run.
        make_setup_ext(self.extroot, "demo")
        pwned = os.path.join(self.home, "pwned")
        ext.enable("demo", self.proj, decided_by="x",
                   answers={"engine": f"x; touch {pwned}"}, roots=self._roots())
        self.assertFalse(os.path.exists(pwned))                       # injection did NOT run
        self.assertEqual(open(self._marker()).read(), f"x; touch {pwned}")  # taken as literal data


class TestConfigWriterLossless(unittest.TestCase):
    """FOLLOWUP-EXT-1: the built-in writer round-trips nested + unknown keys."""

    def test_dump_min_roundtrips_via_builtin_parser(self):
        p = os.path.join(tempfile.mkdtemp(), "extensions.yaml")
        cfg = {"version": 1, "enabled": ["a"], "disabled": [],
               "aliases": {"explore": "code-graph"},
               "config": {"code-graph": {"engine": "scan"}},
               "trust": {"code-graph": {"decided_by": "brian", "decided_at": "t"}},
               "custom_future_key": {"nested": {"deep": "val"}}}
        ext._dump_min(cfg, p)
        # read back through the MINI parser specifically (the no-PyYAML path)
        back = ext.va._mini_yaml(open(p, encoding="utf-8").read())
        self.assertEqual(back["aliases"]["explore"], "code-graph")
        self.assertEqual(back["config"]["code-graph"]["engine"], "scan")
        self.assertEqual(back["trust"]["code-graph"]["decided_by"], "brian")
        self.assertEqual(back["custom_future_key"]["nested"]["deep"], "val")

    def test_dump_min_raises_on_unwritable_value(self):
        # F2: lossless-or-loud — a value the mini-parser can't round-trip raises
        # (rather than being written back wrong).
        p = os.path.join(tempfile.mkdtemp(), "extensions.yaml")
        for bad in ({"trust": {"e": {"by": 'a"b'}}}, {"k": "line1\nline2"}, {"k": {"deep": "C:\\x"}}):
            with self.assertRaises(ValueError):
                ext._dump_min(bad, p)
        self.assertFalse(os.path.exists(p))  # no partial write


if __name__ == "__main__":
    unittest.main()
