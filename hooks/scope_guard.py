#!/usr/bin/env python3
"""fab7-sdlc write-scope guard — PreToolUse hook.

Turns the skill's central safety claim (bounded write scopes) from an
honor-system instruction into a mechanical guarantee. On any Edit/Write/
NotebookEdit it checks the target path against the union of write scopes of the
stories currently `in-progress` in the nearest `.fab7/sdlc/status.yaml`, and blocks
edits outside that scope.

Fails OPEN by design: no ledger, no in-progress story, an unparseable ledger, or
the kill-switch `FAB7_SDLC_SCOPE_GUARD=off` all ALLOW — the guard only ever blocks
when it is certain an active story's scope excludes the path. This keeps the hook
from ever wedging a repo that isn't running fab7-sdlc.

Wire-up (settings.json), managed by install.sh --hooks:
  PreToolUse matcher "Edit|Write|NotebookEdit" -> command
  "python3 <skill>/hooks/scope_guard.py"

Protocol: reads the tool-call JSON on stdin; exit 0 = allow, exit 2 with a
message on stderr = deny (the message is shown to the agent).
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys

# Import the ledger loader from the sibling validator so scope parsing matches
# exactly how gates read the ledger (PyYAML when present, mini-YAML otherwise).
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
try:
    from validate_artifacts import load_data  # type: ignore
except Exception:  # noqa: BLE001 - if we can't load the validator, fail open
    load_data = None

ALLOW, DENY = 0, 2
# Edit tools across environments: Claude/Cursor report Edit/Write/…; Codex
# routes every file edit through `apply_patch`.
EDIT_TOOLS = {"Edit", "Write", "NotebookEdit", "MultiEdit", "apply_patch"}


def _allow():
    sys.exit(ALLOW)


def _deny(msg):
    print(msg, file=sys.stderr)
    sys.exit(DENY)


def _find_ledger(start):
    cur = os.path.abspath(start)
    while True:
        cand = os.path.join(cur, ".fab7/sdlc", "status.yaml")
        if os.path.isfile(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def _emit(event, proj_root=None):
    """Best-effort telemetry; never let a logging failure affect the decision.
    Writes to the resolved project's .fab7/sdlc/, not the hook process cwd."""
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
        import events  # type: ignore
        path = os.path.join(proj_root, ".fab7/sdlc", "events.jsonl") if proj_root else None
        events.append(event, path=path)
    except Exception:  # noqa: BLE001
        pass


# File paths named in a Codex apply_patch body (`*** Update/Add/Delete File: p`)
# or a unified diff (`+++ b/p`). Best-effort — if we can't find any, the caller
# fails open.
_PATCH_FILE = re.compile(r'^\*\*\*\s+(?:Update|Add|Delete|Move to)\s+File:\s*(.+?)\s*$', re.M)
_DIFF_FILE = re.compile(r'^\+\+\+\s+(?:b/)?(.+?)\s*$', re.M)


def _patch_paths(tool_input):
    paths = []
    for val in tool_input.values() if isinstance(tool_input, dict) else []:
        if isinstance(val, str) and ("*** " in val or "+++ " in val):
            paths += _PATCH_FILE.findall(val) + _DIFF_FILE.findall(val)
    return [p for p in paths if p and p not in ("/dev/null",)]


def _target_paths(tool_input):
    """Every file an edit tool would touch. Direct-path tools name one file;
    Codex apply_patch can name several inside its patch body."""
    if not isinstance(tool_input, dict):
        return []
    for key in ("file_path", "path", "notebook_path"):
        if tool_input.get(key):
            return [tool_input[key]]
    return _patch_paths(tool_input)


def _target_path(tool_input):
    paths = _target_paths(tool_input)
    return paths[0] if paths else None


def _matches(rel_path, scope_globs):
    """True if rel_path falls under any scope glob. A bare dir/prefix in the
    ledger (e.g. 'src/' or 'src') matches everything beneath it; a glob
    ('src/**', '*.py') is matched with fnmatch."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    for g in scope_globs:
        if not g:
            continue
        gg = g.replace("\\", "/").lstrip("./")
        if any(ch in gg for ch in "*?[]"):
            if fnmatch.fnmatch(norm, gg) or fnmatch.fnmatch(norm, gg.rstrip("/") + "/**"):
                return True
        else:
            prefix = gg.rstrip("/")
            if norm == prefix or norm.startswith(prefix + "/"):
                return True
    return False


def main():
    if os.environ.get("FAB7_SDLC_SCOPE_GUARD", "").lower() == "off":
        _allow()
    try:
        payload = json.load(sys.stdin)
    except Exception:  # noqa: BLE001 - malformed payload: fail open
        _allow()

    tool = payload.get("tool_name") or payload.get("tool") or ""
    if tool not in EDIT_TOOLS:
        _allow()
    tool_input = payload.get("tool_input") or payload.get("input") or {}
    targets = _target_paths(tool_input)
    if not targets or load_data is None:
        _allow()

    cwd = payload.get("cwd") or os.getcwd()
    ledger_path = _find_ledger(cwd)
    if not ledger_path:
        _allow()  # not a fab7-sdlc project

    # ledger_path = <root>/.fab7/sdlc/status.yaml → proj_root is the parent of .fab7
    proj_root = os.path.dirname(os.path.dirname(os.path.dirname(ledger_path)))

    try:
        ledger = load_data(ledger_path) or {}
    except Exception:  # noqa: BLE001 - unparseable ledger: fail open
        _allow()

    stories = ledger.get("stories") or {}
    active = {sid: s for sid, s in stories.items()
             if isinstance(s, dict) and s.get("status") == "in-progress"}
    if not active:
        _emit({"event": "scope_warn", "path": str(targets[0])}, proj_root)
        _allow()  # nothing in-progress: don't police non-story work

    scope = []
    for s in active.values():
        ws = s.get("write_scope") or []
        if isinstance(ws, list):
            scope.extend(ws)

    # Deny if ANY file the tool would touch falls outside the union of scopes.
    # (Codex apply_patch can name several files in one call.)
    for target in targets:
        abs_target = target if os.path.isabs(target) else os.path.join(cwd, target)
        try:
            rel = os.path.relpath(abs_target, proj_root)
        except ValueError:
            continue  # unresolvable path: don't block on it
        # Writes to the fab7-sdlc control tree itself are always allowed.
        if rel.replace("\\", "/").startswith(".fab7/sdlc/"):
            continue
        if _matches(rel, scope):
            continue
        sid = ", ".join(sorted(active))
        _emit({"event": "scope_block", "path": rel, "story": sid}, proj_root)
        _deny(
            f"fab7-sdlc scope guard: {rel} is outside the write scope of {sid} "
            f"(scope: {scope}). Route back to Sol to widen the scope or Ada to gate it."
        )
    _allow()


if __name__ == "__main__":
    main()
