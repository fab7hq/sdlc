"""Unit tests for scripts/gen.py.

Two output kinds:
  (A) committed doc tables in references/*.md — drift-checked via --check;
  (B) per-install Claude Code adapters — generated into an install root on demand
      (NOT committed; .claude/ is gitignored because install.sh generates the
      right adapters per selected environment).
"""
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GEN = os.path.join(ROOT, "scripts", "gen.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import gen  # noqa: E402


def run(*args):
    return subprocess.run([sys.executable, GEN, *args], capture_output=True, text=True)


class TestDocTables(unittest.TestCase):
    """(A) committed doc tables."""

    def test_check_passes_on_committed_tree(self):
        # The committed references/ tables must already be in sync with the
        # registry — this is what a fresh clone / CI sees, with no .claude present.
        r = run("--check")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_check_only_covers_committed_surfaces(self):
        # --check must not require any .claude adapter to exist.
        roles = gen.load_roles()
        for path in gen.doc_table_outputs(roles):
            self.assertNotIn(os.sep + ".claude" + os.sep, path)

    def test_generated_cells_have_no_raw_pipes(self):
        idx = os.path.join(ROOT, "references", "commands.md")
        text = open(idx, encoding="utf-8").read()
        block = text.split("gen:begin commands-table")[1].split("gen:end")[0]
        for line in block.splitlines():
            if line.startswith("|") and "---" not in line:
                self.assertEqual(line.replace("\\|", "").count("|"), 5, line)


class TestClaudeAdapters(unittest.TestCase):
    """(B) per-install adapters."""

    def test_target_claude_writes_adapters(self):
        d = tempfile.mkdtemp()
        r = run("--target", "claude", "--out", d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(d, ".claude/agents/fab7-sdlc-delivery-orchestrator.md")))
        self.assertTrue(os.path.isfile(os.path.join(d, ".claude/commands/fab7-sdlc/route.md")))

    def test_target_requires_out(self):
        r = run("--target", "claude")
        self.assertEqual(r.returncode, 2)

    def test_adapters_are_idempotent(self):
        d = tempfile.mkdtemp()
        roles = gen.load_roles()
        first = gen.claude_adapter_outputs(roles, d)
        second = gen.claude_adapter_outputs(roles, d)
        self.assertEqual(first, second)

    def test_agent_count_matches_registry(self):
        d = tempfile.mkdtemp()
        run("--target", "claude", "--out", d)
        agents = os.listdir(os.path.join(d, ".claude/agents"))
        self.assertEqual(len(agents), len(gen.load_roles()))


class TestCodexAdapters(unittest.TestCase):
    """(B) Codex adapters: project TOML subagents + GLOBAL prompt commands."""

    def test_target_codex_writes_toml_and_global_prompts(self):
        d = tempfile.mkdtemp()
        h = tempfile.mkdtemp()
        r = run("--target", "codex", "--out", d, "--home", h)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(d, ".codex/agents/fab7-sdlc-delivery-orchestrator.toml")))
        # Prompts are global-only — under --home, not the project.
        self.assertTrue(os.path.isfile(os.path.join(h, ".codex/prompts/fab7-sdlc-route.md")))
        self.assertFalse(os.path.isdir(os.path.join(d, ".codex/prompts")))

    def test_codex_toml_parses_and_has_required_fields(self):
        try:
            import tomllib  # py3.11+
        except ImportError:
            self.skipTest("tomllib unavailable")
        roles = gen.load_roles()
        for role_key, role in roles:
            data = tomllib.loads(gen.codex_agent_toml(role_key, role))
            for field in ("name", "description", "developer_instructions"):
                self.assertIn(field, data)
            self.assertEqual(data["name"], f"fab7-sdlc-{role_key.replace('_', '-')}")

    def test_codex_agent_count_matches_registry(self):
        d = tempfile.mkdtemp()
        run("--target", "codex", "--out", d, "--home", tempfile.mkdtemp())
        agents = os.listdir(os.path.join(d, ".codex/agents"))
        self.assertEqual(len(agents), len(gen.load_roles()))


class TestCursorAdapters(unittest.TestCase):
    """(B) Cursor adapters: Markdown subagents, flat commands, discovery rule."""

    def test_target_cursor_writes_agents_commands_and_rule(self):
        d = tempfile.mkdtemp()
        r = run("--target", "cursor", "--out", d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(d, ".cursor/agents/fab7-sdlc-delivery-orchestrator.md")))
        # Cursor commands are flat (filename is the command name), not nested.
        self.assertTrue(os.path.isfile(os.path.join(d, ".cursor/commands/fab7-sdlc-route.md")))
        self.assertTrue(os.path.isfile(os.path.join(d, ".cursor/rules/fab7-sdlc.mdc")))

    def test_cursor_rule_is_always_applied(self):
        self.assertIn("alwaysApply: true", gen.cursor_rule_mdc())

    def test_cursor_agent_has_frontmatter(self):
        roles = gen.load_roles()
        md = gen.cursor_agent_md(*roles[0])
        self.assertTrue(md.startswith("---\n"))
        self.assertIn("model: inherit", md)


class TestFrontmatterYaml(unittest.TestCase):
    """STORY-002 AC6 — every generated frontmatter block parses as YAML.

    Pins REV-002 F1: registry use_when/summary values containing ': ' used to
    be emitted unquoted, yielding unparseable frontmatter in 12 adapters."""

    # A role whose use_when and summary carry ': ' — the regression trigger.
    COLON_ROLE = ("demo_role", {
        "display_name": "Demo (Role)",
        "phase": "build",
        "use_when": "Decoration layer: spawn when the value carries a colon",
        "commands": [{"command": "demo-run", "task": "tasks/demo.md",
                      "summary": "Always the control plane: quote me",
                      "output": "out.md"}],
    })

    @staticmethod
    def _yaml():
        try:
            import yaml  # noqa: PLC0415
            return yaml
        except ImportError:
            return None

    def _assert_parses(self, yaml_mod, text, origin):
        m = re.match(r"^---\n(.*?\n)---\n", text, re.S)
        self.assertIsNotNone(m, f"{origin}: no frontmatter block")
        try:
            data = yaml_mod.safe_load(m.group(1))
        except yaml_mod.YAMLError as exc:
            self.fail(f"{origin}: frontmatter does not parse: {exc}")
        self.assertIsInstance(data, dict, origin)
        return data

    def test_every_generated_frontmatter_block_parses(self):
        yaml_mod = self._yaml()
        if yaml_mod is None:
            self.skipTest("PyYAML unavailable")
        checked = 0
        for target in sorted(gen.ADAPTER_OUTPUTS):
            d, home = tempfile.mkdtemp(), tempfile.mkdtemp()
            r = run("--target", target, "--out", d, "--home", home)
            self.assertEqual(r.returncode, 0, r.stderr)
            for root in (d, home):
                for dirpath, _dirs, files in os.walk(root):
                    for name in files:
                        if not name.endswith((".md", ".mdc")):
                            continue
                        path = os.path.join(dirpath, name)
                        text = open(path, encoding="utf-8").read()
                        if not text.startswith("---\n"):
                            continue  # Cursor commands are frontmatter-less
                        self._assert_parses(yaml_mod, text, path)
                        checked += 1
        # The committed registry carries colon-bearing use_when/summary values,
        # so this walk exercises the REV-002 defect on real data.
        self.assertGreater(checked, 100)

    def test_colon_bearing_values_survive_roundtrip(self):
        yaml_mod = self._yaml()
        if yaml_mod is None:
            self.skipTest("PyYAML unavailable")
        role_key, role = self.COLON_ROLE
        cmd = role["commands"][0]
        for origin, text, expect in (
            ("agent_md", gen.agent_md(role_key, role), role["use_when"]),
            ("cursor_agent_md", gen.cursor_agent_md(role_key, role), role["use_when"]),
            ("command_md", gen.command_md(role_key, role, cmd), cmd["summary"]),
            ("codex_prompt_md", gen.codex_prompt_md(role_key, role, cmd), cmd["summary"]),
        ):
            data = self._assert_parses(yaml_mod, text, origin)
            self.assertEqual(data["description"], expect, origin)

    def test_ext_emitters_quote_colon_summaries(self):
        yaml_mod = self._yaml()
        if yaml_mod is None:
            self.skipTest("PyYAML unavailable")
        cmd = {"ext": "demo", "persona": "", "command": "demo-run",
               "task": "/abs/ext/demo/tasks/run.md",
               "summary": "Run the demo: with a colon", "output": "out.md"}
        for origin, text in (("_ext_claude_command", gen._ext_claude_command(cmd)),
                             ("_ext_codex_prompt", gen._ext_codex_prompt(cmd))):
            data = self._assert_parses(yaml_mod, text, origin)
            self.assertEqual(data["description"], cmd["summary"], origin)
            self.assertEqual(data["_fab7_sdlc_ext"], "demo", origin)

    def test_yaml_str_quotes_only_when_needed(self):
        # Plainly safe values stay byte-stable with prior output.
        self.assertEqual(gen.yaml_str("Write a resumable handoff"), "Write a resumable handoff")
        self.assertEqual(gen.yaml_str("a: b"), '"a: b"')
        self.assertEqual(gen.yaml_str("true"), '"true"')
        self.assertEqual(gen.yaml_str(""), '""')


class TestRegistryValidation(unittest.TestCase):
    """STORY-002 AC5 (option B, brian 2026-07-05) — generation refuses to run
    from a malformed registry: non-zero exit naming the file and the defect."""

    GOOD_REGISTRY = """\
roles:
  demo_role:
    display_name: "Demo"
    phase: "build"
    use_when: "when testing"
    commands:
      - command: "demo"
        task: "tasks/demo.md"
        summary: "Run the demo"
        output: "out.md"
"""

    def _registry(self, text):
        path = os.path.join(tempfile.mkdtemp(), "subagents.yaml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def _assert_refuses(self, text, *needles):
        path = self._registry(text)
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), self.assertRaises(SystemExit) as ctx:
            gen.load_roles(path)
        self.assertNotEqual(ctx.exception.code, 0)
        msg = buf.getvalue()
        self.assertIn(path, msg)
        for needle in needles:
            self.assertIn(needle, msg)

    def test_missing_roles_key(self):
        self._assert_refuses("version: 2\nusage: x\n", "roles mapping missing")

    def test_empty_roles_mapping(self):
        self._assert_refuses("roles: {}\n", "roles mapping missing or empty")

    def test_role_missing_required_field(self):
        text = self.GOOD_REGISTRY.replace('    use_when: "when testing"\n', "")
        self._assert_refuses(text, "role 'demo_role' missing use_when")

    def test_role_with_no_commands(self):
        text = self.GOOD_REGISTRY.split("    commands:")[0]
        self._assert_refuses(text, "role 'demo_role' missing commands")

    def test_command_missing_required_field(self):
        text = self.GOOD_REGISTRY.replace('        task: "tasks/demo.md"\n', "")
        self._assert_refuses(text, "command #1 missing task")

    def test_valid_registry_loads(self):
        roles = gen.load_roles(self._registry(self.GOOD_REGISTRY))
        self.assertEqual([k for k, _ in roles], ["demo_role"])

    def test_committed_registry_is_valid(self):
        self.assertEqual(gen.registry_defects(gen.load_data(gen.REGISTRY)), [])

    def test_main_refuses_before_generating(self):
        # Every entrypoint goes through load_roles(), so --target never emits a
        # single adapter from a malformed registry.
        bad = self._registry("roles: {}\n")
        out = tempfile.mkdtemp()
        buf = io.StringIO()
        with unittest.mock.patch.object(gen, "REGISTRY", bad), \
                contextlib.redirect_stderr(buf), \
                self.assertRaises(SystemExit) as ctx:
            gen.main(["--target", "claude", "--out", out])
        self.assertNotEqual(ctx.exception.code, 0)
        self.assertFalse(os.path.isdir(os.path.join(out, ".claude")))


class TestSharedBody(unittest.TestCase):
    """The persona/contract body is identical across every target."""

    def test_body_is_shared_verbatim(self):
        role_key, role = gen.load_roles()[0]
        body = gen.subagent_body(role_key, role)
        self.assertIn(body, gen.agent_md(role_key, role))
        self.assertIn(body, gen.cursor_agent_md(role_key, role))
        # Codex escapes the body into a TOML string, so compare a stable line.
        self.assertIn("## Contract", gen.codex_agent_toml(role_key, role))


# --------------------------------------------------------------------------- #
# STORY-004: extension overlay (docs/extensions.md §5.2, §5.4, §4.5)
# --------------------------------------------------------------------------- #
DEMO_MANIFEST = """\
name: demo
version: 0.1.0
description: "Demo extension for overlay tests"
requires_core: ">=0.1"
trust_tier: 1
source: "acme/demo@abc123"
contributes:
  commands:
    - persona: capability_scout
      command: demo-run
      task: tasks/run.md
      summary: "Run the demo"
      output: ".fab7/sdlc/x/demo/out.md"
      alias: flat
"""

GOOD_TASK = """\
# Run the demo
1. Execute `python3 {ext}/scripts/demo.py --engine scan`.
2. Read config from `{ext}/config/demo.yaml`; write only under .fab7/sdlc/x/demo/.
"""

BAD_TASK = """\
# Run the demo (mis-authored)
1. Execute `python3 scripts/demo.py` right here.
"""


def _make_project(task_body=GOOD_TASK, enabled=("demo",), manifest=DEMO_MANIFEST):
    """A temp project carrying one project-root extension `demo`, enabled."""
    proj = tempfile.mkdtemp()
    extdir = os.path.join(proj, ".fab7/sdlc", "ext", "demo")
    os.makedirs(os.path.join(extdir, "tasks"))
    with open(os.path.join(extdir, "extension.yaml"), "w") as fh:
        fh.write(manifest)
    with open(os.path.join(extdir, "tasks", "run.md"), "w") as fh:
        fh.write(task_body)
    with open(os.path.join(proj, ".fab7/sdlc", "extensions.yaml"), "w") as fh:
        fh.write("version: 1\nenabled:\n" + "".join(f"  - {n}\n" for n in enabled))
    roots = [("project", os.path.join(proj, ".fab7/sdlc", "ext"))]
    return proj, extdir, roots


class TestExtLint(unittest.TestCase):
    """AC6 — scan-time lint on relative self-references."""

    def test_good_task_is_clean(self):
        self.assertEqual(gen.lint_task_file(GOOD_TASK), [])

    def test_bare_relative_self_reference_is_flagged(self):
        bad = gen.lint_task_file(BAD_TASK)
        self.assertEqual(len(bad), 1)
        self.assertIn("scripts/demo.py", bad[0][1])

    def test_ext_prefixed_absolute_and_url_are_clean(self):
        text = ("run `python3 {ext}/scripts/x.py`\n"
                "run `python3 /opt/tool/scripts/x.py`\n"
                "see https://example.com/scripts/x.py\n"
                "run `bash ~/bin/scripts/x.py`")
        self.assertEqual(gen.lint_task_file(text), [])

    def test_quoted_relative_self_reference_is_flagged(self):
        # A quoted path must not evade the lint (Reva F3).
        self.assertEqual(len(gen.lint_task_file('run `python3 "scripts/demo.py"`')), 1)
        self.assertEqual(len(gen.lint_task_file("run `python3 'scripts/demo.py'`")), 1)

    def test_non_self_dir_relative_path_not_flagged(self):
        # A relative path that is not into an ext-owned subdir is not a §4.5 footgun.
        self.assertEqual(gen.lint_task_file("run `python3 build/out/x.py`"), [])

    def test_lint_ext_commands_reports_missing_task_file(self):
        cmds = [{"ext": "demo", "task": "/nonexistent/path/tasks/run.md"}]
        v = gen.lint_ext_commands(cmds)
        self.assertIn("demo", v)


class TestExtEmitters(unittest.TestCase):
    """AC1/AC3/AC4 — per-target emitters: abs task path, prune tag, forms."""

    CMD = {"ext": "demo", "persona": "Scout", "command": "demo-run",
           "task": "/abs/ext/demo/tasks/run.md", "summary": "Run it",
           "output": ".fab7/sdlc/x/demo/out.md"}

    def test_claude_command_tagged_and_absolute(self):
        body = gen._ext_claude_command(self.CMD)
        self.assertIn("_fab7_sdlc_ext: demo", body)
        self.assertIn("/abs/ext/demo/tasks/run.md", body)
        self.assertNotIn("{ext}", body)

    def test_codex_and_cursor_tagged(self):
        self.assertIn("_fab7_sdlc_ext: demo", gen._ext_codex_prompt(self.CMD))
        # Cursor commands are frontmatter-less, so the tag rides an HTML comment.
        self.assertIn("<!-- _fab7_sdlc_ext: demo -->", gen._ext_cursor_command(self.CMD))

    def test_claude_canonical_always_flat_only_when_aliased(self):
        base = tempfile.mkdtemp()
        canon = os.path.join(base, ".claude/commands/fab7-sdlc/demo/demo-run.md")
        flat = os.path.join(base, ".claude/commands/fab7-sdlc/demo-run.md")

        no_alias = gen.ext_claude_outputs([self.CMD], {}, base)
        self.assertIn(canon, no_alias)
        self.assertNotIn(flat, no_alias)

        with_alias = gen.ext_claude_outputs([self.CMD], {"demo-run": "demo"}, base)
        self.assertIn(canon, with_alias)
        self.assertIn(flat, with_alias)

    def test_flat_alias_body_is_marked_canonical_is_not(self):
        # §4.3: the flat /fab7-sdlc:<command> entry is marked as an alias of its
        # canonical <ext>:<command>, so the two palette entries are distinct; the
        # canonical /fab7-sdlc:<ext>:<command> keeps the plain summary.
        base = tempfile.mkdtemp()
        canon = os.path.join(base, ".claude/commands/fab7-sdlc/demo/demo-run.md")
        flat = os.path.join(base, ".claude/commands/fab7-sdlc/demo-run.md")
        out = gen.ext_claude_outputs([self.CMD], {"demo-run": "demo"}, base)
        # `(...)` forces YAML quoting of the description value.
        self.assertIn('description: "demo:demo-run (alias)"', out[flat])
        self.assertIn("description: Run it", out[canon])
        self.assertNotIn("(alias)", out[canon])

    def test_codex_prompts_are_global_and_flat_named(self):
        home = tempfile.mkdtemp()
        out = gen.ext_codex_outputs([self.CMD], {"demo-run": "demo"}, tempfile.mkdtemp(), home)
        self.assertIn(os.path.join(home, ".codex/prompts/fab7-sdlc-demo-demo-run.md"), out)
        self.assertIn(os.path.join(home, ".codex/prompts/fab7-sdlc-demo-run.md"), out)

    def test_cursor_commands_are_flat_files(self):
        base = tempfile.mkdtemp()
        out = gen.ext_cursor_outputs([self.CMD], {}, base)
        self.assertIn(os.path.join(base, ".cursor/commands/fab7-sdlc-demo-demo-run.md"), out)


class TestExtIndex(unittest.TestCase):
    """AC5 — extensions index body."""

    def test_empty_placeholder(self):
        self.assertEqual(gen.extensions_index_body([], {}), "_No extensions enabled._")

    def test_row_uses_flat_form_when_aliased_else_canonical(self):
        ext = {"name": "demo", "manifest": {"description": "d",
               "contributes": {"commands": [{"command": "demo-run"}]}}}
        self.assertIn("/fab7-sdlc:demo-run", gen.extensions_index_body([ext], {"demo-run": "demo"}))
        self.assertIn("/fab7-sdlc:demo:demo-run", gen.extensions_index_body([ext], {}))

    def test_committed_index_removed_from_core_tree(self):
        # Sealed-core (§5.4, STORY-009): the extensions index is generated LOCAL
        # state (.fab7/sdlc/extensions-index.md), never a committed core file.
        self.assertFalse(
            os.path.exists(os.path.join(ROOT, "references", "extensions-index.md")),
            "committed references/extensions-index.md must be deleted (sealed-core §5.4)")

    def test_doc_table_outputs_excludes_index(self):
        # gen.py --check no longer regenerates or verifies a committed index.
        roles = gen.load_roles()
        for path in gen.doc_table_outputs(roles):
            self.assertNotIn("extensions-index", os.path.basename(path))


class TestExtOverlayIntegration(unittest.TestCase):
    """AC1/AC2/AC3 — full path through the resolver on a synthetic project ext."""

    def test_load_ext_commands_expands_ext_and_reads_alias(self):
        proj, extdir, roots = _make_project()
        cmds, aliases = gen.load_ext_commands(project_root=proj, roots=roots, env={})
        self.assertEqual(len(cmds), 1)
        c = cmds[0]
        self.assertEqual(c["ext"], "demo")
        self.assertEqual(c["task"], os.path.join(extdir, "tasks", "run.md"))
        self.assertNotIn("{ext}", c["task"])
        self.assertEqual(aliases.get("demo-run"), "demo")  # uncontested flat grant

    def test_load_ext_commands_does_not_persist(self):
        proj, _extdir, roots = _make_project()
        cfg = os.path.join(proj, ".fab7/sdlc", "extensions.yaml")
        with open(cfg) as fh:
            before = fh.read()
        gen.load_ext_commands(project_root=proj, roots=roots, env={})
        with open(cfg) as fh:
            after = fh.read()
        self.assertEqual(before, after)  # generation is read-only (persist=False)

    def test_overlay_outputs_reference_absolute_task(self):
        proj, extdir, roots = _make_project()
        cmds, aliases = gen.load_ext_commands(project_root=proj, roots=roots, env={})
        out = gen.ext_claude_outputs(cmds, aliases, tempfile.mkdtemp())
        body = next(iter(out.values()))
        self.assertIn(os.path.join(extdir, "tasks", "run.md"), body)
        self.assertIn("_fab7_sdlc_ext: demo", body)

    def test_ext_token_expanded_in_summary_and_output(self):
        # AC3: no literal {ext} survives in any emitted field, not just task (F4).
        manifest = DEMO_MANIFEST.replace(
            'output: ".fab7/sdlc/x/demo/out.md"', 'output: "{ext}/artifacts/out.md"')
        proj, extdir, roots = _make_project(manifest=manifest)
        cmds, _ = gen.load_ext_commands(project_root=proj, roots=roots, env={})
        self.assertNotIn("{ext}", cmds[0]["output"])
        self.assertIn(os.path.join(extdir, "artifacts", "out.md"), cmds[0]["output"])

    def test_missing_summary_falls_back_to_generated_description(self):
        # A manifest command with no `summary` must still emit a non-blank
        # description so the flat alias and its canonical twin are not both blank
        # (which reads as an accidental duplicate in a command palette).
        manifest = DEMO_MANIFEST.replace('      summary: "Run the demo"\n', "")
        proj, _extdir, roots = _make_project(manifest=manifest)
        cmds, _ = gen.load_ext_commands(project_root=proj, roots=roots, env={})
        self.assertEqual(cmds[0]["summary"], "demo-run — from the demo extension")
        body = gen._ext_claude_command(cmds[0])
        self.assertNotIn('description: ""', body)

    def test_declared_summary_wins_over_fallback(self):
        proj, _extdir, roots = _make_project()  # DEMO_MANIFEST declares a summary
        cmds, _ = gen.load_ext_commands(project_root=proj, roots=roots, env={})
        self.assertEqual(cmds[0]["summary"], "Run the demo")

    def test_neutral_env_ignores_shell_kill_switch(self):
        # F1: env={} means neutral; a stray FAB7_SDLC_EXT in the process env must not
        # leak into generation (it would make the committed index non-deterministic).
        proj, _extdir, roots = _make_project()
        with unittest.mock.patch.dict(os.environ, {"FAB7_SDLC_EXT": "off"}):
            neutral, _ = gen.load_ext_commands(project_root=proj, roots=roots, env={})
            respects, _ = gen.load_ext_commands(project_root=proj, roots=roots, env=None)
        self.assertEqual(len(neutral), 1)   # env={} ignores the kill switch
        self.assertEqual(respects, [])      # env=None honors the real environment

    def test_injecting_command_name_is_rejected_by_contract(self):
        # F2: a manifest whose command name escapes the path is invalid → the ext
        # never enables → the overlay never writes outside its dir.
        manifest = DEMO_MANIFEST.replace("command: demo-run", "command: ../../../../etc/pwned")
        proj, _extdir, roots = _make_project(manifest=manifest)
        cmds, _ = gen.load_ext_commands(project_root=proj, roots=roots, env={})
        self.assertEqual(cmds, [])


class TestExtNoRegression(unittest.TestCase):
    """AC7 — the overlay contributes nothing on the committed (extension-less) tree."""

    def test_no_extensions_yields_empty_overlay(self):
        empty = tempfile.mkdtemp()
        cmds, aliases = gen.load_ext_commands(
            project_root=empty, roots=[("project", os.path.join(empty, "none"))], env={})
        self.assertEqual((cmds, aliases), ([], {}))

    def test_committed_check_is_green(self):
        r = run("--check")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_target_overlay_excludes_linted_extension(self):
        # A mis-authored ext is skipped (nonzero exit) but core adapters still land.
        proj, _extdir, roots = _make_project(task_body=BAD_TASK)
        cmds, _ = gen.load_ext_commands(project_root=proj, roots=roots, env={})
        violations = gen.lint_ext_commands(cmds)
        self.assertIn("demo", violations)

    @staticmethod
    def _quiet_main(argv):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return gen.main(argv)

    def test_main_target_with_bad_ext_fails_loud_keeps_core(self):
        # F5: drive main() end-to-end — nonzero exit, core adapters present,
        # violator's files NOT written (project-root ext discovered via --out).
        proj, _extdir, _roots = _make_project(task_body=BAD_TASK)
        rc = self._quiet_main(["--target", "claude", "--out", proj])
        self.assertEqual(rc, 1)
        self.assertTrue(os.path.isfile(
            os.path.join(proj, ".claude/agents/fab7-sdlc-delivery-orchestrator.md")))
        self.assertFalse(os.path.isdir(os.path.join(proj, ".claude/commands/fab7-sdlc/demo")))

    def test_main_target_with_good_ext_emits_and_returns_zero(self):
        proj, _extdir, _roots = _make_project()  # GOOD_TASK, flat alias granted
        rc = self._quiet_main(["--target", "claude", "--out", proj])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.isfile(
            os.path.join(proj, ".claude/commands/fab7-sdlc/demo/demo-run.md")))
        self.assertTrue(os.path.isfile(  # flat alias variant
            os.path.join(proj, ".claude/commands/fab7-sdlc/demo-run.md")))


if __name__ == "__main__":
    unittest.main()
