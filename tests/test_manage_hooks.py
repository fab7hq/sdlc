"""Unit tests for scripts/manage_hooks.py — add/remove only touch _fab7_sdlc hooks."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import manage_hooks as mh  # noqa: E402

SKILL_ROOT = "/skill/fab7-sdlc"


def settings_with(*, extra_group=None, extra_hook_in_our_group=None):
    """Build a settings.json dict, optionally seeding a foreign hook group and/or
    a foreign hook that shares our PreToolUse matcher group."""
    pre_hooks = [{"type": "command", "command": "python3 /skill/fab7-sdlc/hooks/scope_guard.py", "_fab7_sdlc": True}]
    if extra_hook_in_our_group:
        pre_hooks.append(extra_hook_in_our_group)
    hooks = {
        "PreToolUse": [{"matcher": "Edit|Write|NotebookEdit|MultiEdit", "hooks": pre_hooks}],
        "PostToolUse": [{"matcher": "Edit|Write|NotebookEdit|MultiEdit",
                         "hooks": [{"type": "command", "command": "python3 /skill/fab7-sdlc/hooks/artifact_guard.py", "_fab7_sdlc": True}]}],
    }
    if extra_group:
        hooks.setdefault("PreToolUse", []).insert(0, extra_group)
    return {"model": "opus", "hooks": hooks}


def write(data):
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh)
    return path


def load(path):
    with open(path) as fh:
        return json.load(fh)


def all_fab7_sdlc_hooks(d):
    return [h for ev in ("PreToolUse", "PostToolUse")
            for g in d.get("hooks", {}).get(ev, []) for h in g.get("hooks", [])
            if h.get("_fab7_sdlc")]


class TestManageHooks(unittest.TestCase):
    def test_remove_only_fab7_sdlc(self):
        p = write(settings_with())
        mh.remove(p)
        d = load(p)
        self.assertEqual(all_fab7_sdlc_hooks(d), [])
        self.assertEqual(d.get("model"), "opus")  # unrelated key preserved

    def test_remove_preserves_foreign_group(self):
        foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
        p = write(settings_with(extra_group=foreign))
        mh.remove(p)
        d = load(p)
        self.assertEqual(all_fab7_sdlc_hooks(d), [])
        # the foreign Bash group survives
        cmds = [h["command"] for g in d["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertIn("echo hi", cmds)

    def test_remove_preserves_foreign_hook_sharing_our_group(self):
        foreign_hook = {"type": "command", "command": "echo mine"}  # no _fab7_sdlc tag
        p = write(settings_with(extra_hook_in_our_group=foreign_hook))
        mh.remove(p)
        d = load(p)
        self.assertEqual(all_fab7_sdlc_hooks(d), [])
        # the foreign hook that shared our matcher group must survive
        cmds = [h["command"] for g in d["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertIn("echo mine", cmds)
        self.assertNotIn("scope_guard.py", " ".join(cmds))

    def test_add_is_idempotent(self):
        p = write({"model": "opus"})
        mh.add(p, SKILL_ROOT)
        mh.add(p, SKILL_ROOT)
        self.assertEqual(len(all_fab7_sdlc_hooks(load(p))), 2)  # one Pre, one Post

    def test_add_preserves_existing_and_remove_restores(self):
        p = write({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}]}})
        mh.add(p, SKILL_ROOT)
        self.assertEqual(len(all_fab7_sdlc_hooks(load(p))), 2)
        mh.remove(p)
        d = load(p)
        self.assertEqual(all_fab7_sdlc_hooks(d), [])
        cmds = [h["command"] for g in d["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertEqual(cmds, ["echo hi"])


class TestCodexHooks(unittest.TestCase):
    """Codex uses the same nested Pre/PostToolUse shape as Claude, apply_patch matcher."""

    def test_add_and_remove_roundtrip(self):
        p = write({})
        mh.add(p, SKILL_ROOT, target="codex")
        d = load(p)
        self.assertEqual(len(all_fab7_sdlc_hooks(d)), 2)
        matcher = d["hooks"]["PreToolUse"][0]["matcher"]
        self.assertIn("apply_patch", matcher)
        mh.remove(p, target="codex")
        self.assertEqual(all_fab7_sdlc_hooks(load(p)), [])

    def test_add_is_idempotent(self):
        p = write({})
        mh.add(p, SKILL_ROOT, target="codex")
        mh.add(p, SKILL_ROOT, target="codex")
        self.assertEqual(len(all_fab7_sdlc_hooks(load(p))), 2)


class TestCursorHooks(unittest.TestCase):
    """Cursor uses a flat, lowercase-event shape stamped with version:1."""

    def _fab7_sdlc(self, d):
        return [e for ev in ("preToolUse", "afterFileEdit")
                for e in d.get("hooks", {}).get(ev, []) if e.get("_fab7_sdlc")]

    def test_add_writes_flat_versioned_entries(self):
        p = write({})
        mh.add(p, SKILL_ROOT, target="cursor")
        d = load(p)
        self.assertEqual(d.get("version"), 1)
        entries = self._fab7_sdlc(d)
        self.assertEqual(len(entries), 2)
        # Flat shape: command lives on the entry itself, no nested "hooks" list.
        self.assertIn("command", entries[0])
        self.assertNotIn("hooks", entries[0])

    def test_add_is_idempotent_and_remove_clears_version(self):
        p = write({})
        mh.add(p, SKILL_ROOT, target="cursor")
        mh.add(p, SKILL_ROOT, target="cursor")
        self.assertEqual(len(self._fab7_sdlc(load(p))), 2)
        mh.remove(p, target="cursor")
        d = load(p)
        self.assertEqual(self._fab7_sdlc(d), [])
        self.assertNotIn("version", d)  # our version stamp is cleaned up

    def test_remove_preserves_foreign_flat_hook(self):
        p = write({})
        mh.add(p, SKILL_ROOT, target="cursor")
        d = load(p)
        d["hooks"]["preToolUse"].append({"matcher": "Write", "command": "echo mine"})
        with open(p, "w") as fh:
            json.dump(d, fh)
        mh.remove(p, target="cursor")
        cmds = [e["command"] for e in load(p)["hooks"]["preToolUse"]]
        self.assertEqual(cmds, ["echo mine"])


class TestCodexTrust(unittest.TestCase):
    def test_trust_is_idempotent_and_untrust_reverts(self):
        home = tempfile.mkdtemp()
        proj = "/tmp/my project"  # a space exercises TOML quoting
        mh.trust(home, proj)
        mh.trust(home, proj)  # idempotent
        cfg = os.path.join(home, ".codex", "config.toml")
        text = open(cfg).read()
        self.assertEqual(text.count(mh.TRUST_MARKER), 1)
        self.assertIn(proj, text)
        try:
            import tomllib
            self.assertTrue(tomllib.loads(text)["projects"][proj]["trust_level"] == "trusted")
        except ImportError:
            pass
        mh.untrust(home, proj)
        self.assertNotIn(mh.TRUST_MARKER, open(cfg).read())

    def test_trust_respects_existing_user_entry(self):
        home = tempfile.mkdtemp()
        proj = "/tmp/proj"
        cfg = os.path.join(home, ".codex")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "config.toml"), "w") as fh:
            fh.write(f'[projects."{proj}"]\ntrust_level = "trusted"\n')
        mh.trust(home, proj)  # user already trusts it -> no managed block added
        self.assertNotIn(mh.TRUST_MARKER, open(os.path.join(cfg, "config.toml")).read())


if __name__ == "__main__":
    unittest.main()
