#!/usr/bin/env python3
"""Add or remove fab7-sdlc's enforcement hooks for Claude Code, Codex, or Cursor.

Every target gets the SAME two guards — a write-scope PreToolUse guard and an
artifact-validation PostToolUse guard (`hooks/scope_guard.py`,
`hooks/artifact_guard.py`) — wired into that tool's native hook config:

  claude -> <root>/.claude/settings.local.json   (PreToolUse/PostToolUse, nested)
  codex  -> <root>/.codex/hooks.json             (PreToolUse/PostToolUse, nested)
  cursor -> <root>/.cursor/hooks.json            (preToolUse/afterFileEdit, flat,
                                                  version:1)

install.sh points the Claude settings at the personal, gitignored
settings.local.json — hook commands carry absolute machine-specific paths and
must never be written to the shared, committed settings.json.

Kept separate from install.sh so the merge is a real JSON operation, not fragile
shell string-editing: it preserves unrelated settings keys and is idempotent.
Managed hook entries are tagged with `"_fab7_sdlc": true` so remove() strips exactly
what add() wrote and re-runs never duplicate.

Codex additionally requires the project to be trusted before project-scoped
hooks load; the `trust`/`untrust` subcommands manage a marked block in
`~/.codex/config.toml`.

Usage:
    manage_hooks.py add    --settings <path> --skill-root <dir> [--target T]
    manage_hooks.py remove --settings <path> [--target T]
    manage_hooks.py trust   --home <dir> --project <root>
    manage_hooks.py untrust --home <dir> --project <root>
"""
from __future__ import annotations

import argparse
import json
import os
import sys

# Per-target hook wiring. Each entry: (event, matcher, script filename). The
# matchers name the edit tools each environment reports: Claude/Cursor use
# Edit/Write; Codex routes edits through `apply_patch`.
SPECS = {
    "claude": {
        "nested": True,
        "extra": {},
        "events": [
            ("PreToolUse", "Edit|Write|NotebookEdit|MultiEdit", "scope_guard.py"),
            ("PostToolUse", "Edit|Write|NotebookEdit|MultiEdit", "artifact_guard.py"),
        ],
    },
    "codex": {
        "nested": True,
        "extra": {},
        "events": [
            ("PreToolUse", "apply_patch|Edit|Write", "scope_guard.py"),
            ("PostToolUse", "apply_patch|Edit|Write", "artifact_guard.py"),
        ],
    },
    # Cursor hooks.json: version 1, flat per-hook entries (no nested "hooks"
    # array, lowercase events). afterFileEdit fires post-write for validation
    # feedback; scope blocking happens in preToolUse (exit 2 = deny).
    "cursor": {
        "nested": False,
        "extra": {"version": 1},
        "events": [
            ("preToolUse", "Write", "scope_guard.py"),
            ("afterFileEdit", "Write", "artifact_guard.py"),
        ],
    },
}

TRUST_MARKER = "# fab7_sdlc-managed trust"


def load(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            try:
                return json.load(fh)
            except ValueError:
                return {}
    return {}


def save(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")


def _hook_cmd(skill_root, script):
    return f'python3 "{os.path.join(skill_root, "hooks", script)}"'


def _strip_managed_nested(entries):
    """Remove only the individual hooks tagged `_fab7_sdlc: true` (nested shape).

    Filters at the hook level, never the group level: any non-fab7-sdlc hook is
    preserved even when it shares a matcher group with one of ours. A group is
    dropped only when it has no hooks left after ours are removed.
    """
    kept = []
    for group in entries or []:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            kept.append(group)
            continue
        remaining = [h for h in group["hooks"]
                     if not (isinstance(h, dict) and h.get("_fab7_sdlc"))]
        if not remaining:
            continue  # the whole group was ours
        if len(remaining) != len(group["hooks"]):
            group = dict(group)
            group["hooks"] = remaining
        kept.append(group)
    return kept


def _strip_managed_flat(entries):
    """Remove tagged entries from a flat (Cursor-shape) event list."""
    return [e for e in (entries or [])
            if not (isinstance(e, dict) and e.get("_fab7_sdlc"))]


def remove(settings_path, target="claude"):
    spec = SPECS[target]
    strip = _strip_managed_nested if spec["nested"] else _strip_managed_flat
    events = {ev for ev, _, _ in spec["events"]}
    data = load(settings_path)
    hooks = data.get("hooks")
    if isinstance(hooks, dict):
        for event in events:
            if event in hooks:
                hooks[event] = strip(hooks[event])
                if not hooks[event]:
                    del hooks[event]
        if not hooks:
            del data["hooks"]
    # Drop a version stamp only if it was ours and nothing of ours remains.
    if not data.get("hooks") and spec["extra"].get("version") is not None \
            and data.get("version") == spec["extra"]["version"]:
        data.pop("version", None)
    save(settings_path, data)
    return 0


def add(settings_path, skill_root, target="claude"):
    spec = SPECS[target]
    strip = _strip_managed_nested if spec["nested"] else _strip_managed_flat
    data = load(settings_path)
    for k, v in spec["extra"].items():
        data.setdefault(k, v)
    hooks = data.setdefault("hooks", {})
    # Start clean so re-running never duplicates our entries.
    for event in {ev for ev, _, _ in spec["events"]}:
        if event in hooks:
            hooks[event] = strip(hooks[event])
    for event, matcher, script in spec["events"]:
        cmd = _hook_cmd(skill_root, script)
        if spec["nested"]:
            entry = {"matcher": matcher,
                     "hooks": [{"type": "command", "command": cmd, "_fab7_sdlc": True}]}
        else:
            entry = {"matcher": matcher, "type": "command", "command": cmd, "_fab7_sdlc": True}
        hooks.setdefault(event, []).append(entry)
    save(settings_path, data)
    return 0


# --------------------------------------------------------------------------- #
# Codex project trust — project-scoped hooks/config load only for trusted repos.
# --------------------------------------------------------------------------- #
def _codex_config(home):
    return os.path.join(home, ".codex", "config.toml")


def _trust_block(project):
    esc = project.replace("\\", "\\\\").replace('"', '\\"')
    return (f'\n[projects."{esc}"]  {TRUST_MARKER}\n'
            f'trust_level = "trusted"\n')


def _read(path):
    return open(path, encoding="utf-8").read() if os.path.exists(path) else ""


def trust(home, project):
    """Idempotently mark a project trusted in ~/.codex/config.toml so its
    project-scoped hooks load. No-op if the project already appears anywhere in
    a [projects.*] table (respects a user's own trust entry)."""
    path = _codex_config(home)
    text = _read(path)
    if '[projects."' in text and project in text:
        return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(_trust_block(project))
    return 0


def untrust(home, project):
    """Remove only the trust block we added (identified by TRUST_MARKER + path)."""
    path = _codex_config(home)
    if not os.path.exists(path):
        return 0
    esc = project.replace("\\", "\\\\").replace('"', '\\"')
    header = f'[projects."{esc}"]  {TRUST_MARKER}'
    out, skip = [], False
    for line in _read(path).splitlines():
        if line.strip() == header.strip():
            skip = True  # drop this header and the trust_level line that follows
            continue
        if skip:
            skip = False
            if line.strip().startswith("trust_level"):
                continue  # drop the managed value line
            out.append(line)  # unexpected content; keep it
            continue
        out.append(line)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out).rstrip("\n") + ("\n" if out else ""))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--settings", required=True)
    a.add_argument("--skill-root", required=True)
    a.add_argument("--target", default="claude", choices=sorted(SPECS))
    r = sub.add_parser("remove")
    r.add_argument("--settings", required=True)
    r.add_argument("--target", default="claude", choices=sorted(SPECS))
    t = sub.add_parser("trust")
    t.add_argument("--home", required=True)
    t.add_argument("--project", required=True)
    u = sub.add_parser("untrust")
    u.add_argument("--home", required=True)
    u.add_argument("--project", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "add":
        return add(args.settings, args.skill_root, args.target)
    if args.cmd == "remove":
        return remove(args.settings, args.target)
    if args.cmd == "trust":
        return trust(args.home, args.project)
    return untrust(args.home, args.project)


if __name__ == "__main__":
    sys.exit(main())
