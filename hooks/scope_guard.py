#!/usr/bin/env python3
"""fab7-sdlc write-scope guard — PreToolUse hook.

Turns the skill's central safety claim (bounded write scopes) from an
honor-system instruction into a mechanical guarantee. On any Edit/Write/
NotebookEdit it checks the target path against the union of write scopes of the
stories currently `in-progress` in the nearest `.fab7/sdlc/status.yaml`, and blocks
edits outside that scope.

Failure policy (fail CLOSED when governed state exists but is unreadable —
brian's REV-003 F1 option-B ruling):
  - an EXISTING but unparseable ledger (`.fab7/sdlc/status.yaml` present, YAML
    parse fails) BLOCKS (exit 2), naming the corrupt file;
  - an EXISTING ledger that parses to the wrong shape (not a mapping, missing
    `stories`, or a non-mapping `stories`) BLOCKS the same way — the mini-YAML
    fallback can "successfully" misparse corrupt YAML instead of raising, so
    contract shape is checked, not just parse success (REV-007 NF-1);
  - an unparseable hook payload (stdin is not valid JSON) BLOCKS (exit 2);
  - any unexpected error after governed state was located BLOCKS rather than
    crashing non-blockingly (REV-007 NF-1);
  - a MISSING ledger still ALLOWS — projects that aren't running fab7-sdlc
    must never be wedged by the hook;
  - no in-progress story, or the kill-switch `FAB7_SDLC_SCOPE_GUARD=off`,
    ALLOWS as before;
  - an unimportable validator (broken skill install) still fails open.
Bypass: set `FAB7_SCOPE_GUARD_FAIL_OPEN=1` to restore the old fail-open
behavior for the two blocking cases above — the write is allowed and a warning
is printed to stderr. Use it only where a deployment genuinely needs fail-open.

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


def _fail_closed(reason):
    """Governed state exists but is unreadable — block (brian's REV-003 F1
    option-B ruling), unless the explicit FAB7_SCOPE_GUARD_FAIL_OPEN=1 bypass
    restores the old fail-open behavior (allow with a warning on stderr)."""
    if os.environ.get("FAB7_SCOPE_GUARD_FAIL_OPEN", "") == "1":
        print(f"fab7-sdlc scope guard warning: {reason} — allowing anyway "
              "(FAB7_SCOPE_GUARD_FAIL_OPEN=1 bypass active).", file=sys.stderr)
        _allow()
    _deny(
        f"fab7-sdlc scope guard: {reason}. Blocking because scope cannot be "
        "verified (fail-closed). Fix the input, or set FAB7_SCOPE_GUARD_FAIL_OPEN=1 "
        "to bypass with fail-open behavior if this deployment requires it."
    )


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
    except Exception:  # noqa: BLE001 - malformed payload: fail closed (F1)
        _fail_closed("hook payload on stdin is not parseable JSON, so the "
                     "write target cannot be determined")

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
    except Exception:  # noqa: BLE001 - existing but unparseable ledger: fail closed (F1)
        _fail_closed(f"ledger {ledger_path} exists but is not parseable YAML, "
                     "so write scopes cannot be verified")

    # The mini-YAML fallback (no PyYAML) can misparse corrupt YAML into a
    # scalar or a stray mapping instead of raising — treat a ledger whose parse
    # violates the contract shape (not a mapping, no 'stories' key, or a
    # non-mapping 'stories') exactly like an unparseable one (REV-007 NF-1).
    if not isinstance(ledger, dict) or "stories" not in ledger:
        _fail_closed(f"ledger {ledger_path} exists but did not parse to a "
                     "ledger-shaped mapping (no 'stories'), so write scopes "
                     "cannot be verified")
    stories = ledger.get("stories") or {}
    if not isinstance(stories, dict):
        _fail_closed(f"ledger {ledger_path} exists but its 'stories' entry is "
                     "not a mapping, so write scopes cannot be verified")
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
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - crash = fail closed, not exit 1 (REV-007 NF-1)
        _fail_closed(f"unexpected error while verifying write scope ({exc.__class__.__name__}: {exc})")
