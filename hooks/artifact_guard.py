#!/usr/bin/env python3
"""fab7-sdlc artifact auto-validation + extension event dispatcher — PostToolUse hook.

After any Edit/Write under `.fab7/sdlc/`, run the deterministic field validator on
the written artifact and surface any missing fields back to the agent
immediately — so a gate fires whether or not the model remembered to run the
check. Also appends a `gate`-type telemetry event recording the validation, the
harness-guaranteed floor under the model-emitted events.

This hook also doubles as the **single core event dispatcher** (docs/extensions.md
§5.5, architecture §8): after its own validation it fans the write out to enabled
extensions' declarative `contributes.hooks` subscriptions (the v2 hook-record
vocabulary — `on`/`verb`/`filter`/`run`/`budget_ms`). The dispatch is ordered
(extension-name), time-bounded per subscriber (`budget_ms`), and fail-open — a
broken subscriber logs telemetry and NEVER blocks the write. Because dispatch
lives inside this one hook, the settings files carry only core's two hook entries
ever; enabling an extension never touches the user's settings.

Path -> contract inference:
  status.yaml                      -> ledger
  assignments/*.packet.yaml        -> assignment
  assignments/*.result.yaml        -> result
  reviews/*.gate.yaml              -> gate
  skills/manifest.yaml             -> skills-manifest
  improvements/*.yaml              -> proposal
  retros/*.retro.yaml              -> retro
  x/<ext>/…                        -> an enabled extension's OWN artifact type
                                     (resolved from its manifest); not core-
                                     validated, but fanned out so the extension's
                                     `validate` hook fires on its own write
  (anything else)                  -> no-op

Protocol: reads tool-call JSON on stdin; exit 0 = silent pass, exit 2 with a
message on stderr = feedback shown to the agent. Never blocks non-.fab7/sdlc work.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import sys

HOOK_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HOOK_DIR, "..", "scripts")
sys.path.insert(0, SCRIPTS)
try:
    import validate_artifacts as va  # type: ignore
except Exception:  # noqa: BLE001
    va = None

PASS, FEEDBACK = 0, 2
# Claude/Cursor report Edit/Write/…; Codex routes file edits through apply_patch.
EDIT_TOOLS = {"Edit", "Write", "NotebookEdit", "MultiEdit", "apply_patch"}


def _infer_type(rel):
    rel = rel.replace("\\", "/")
    base = os.path.basename(rel)
    if "/.fab7/sdlc/" not in ("/" + rel) and not rel.startswith(".fab7/sdlc/"):
        return None
    if base == "status.yaml":
        return "ledger"
    if base == "manifest.yaml" and "/skills/" in ("/" + rel):
        return "skills-manifest"
    if "/improvements/" in ("/" + rel) and base.endswith(".yaml"):
        return "proposal"
    if "/retros/" in ("/" + rel) and base.endswith(".retro.yaml"):
        return "retro"
    if "/reviews/" in ("/" + rel) and base.endswith(".gate.yaml"):
        return "gate"
    if "/assignments/" in ("/" + rel):
        if base.endswith(".packet.yaml"):
            return "assignment"
        if base.endswith(".result.yaml"):
            return "result"
    return None


def _emit(event, proj_root=None):
    try:
        import events  # type: ignore
        path = os.path.join(proj_root, ".fab7/sdlc", "events.jsonl") if proj_root else None
        events.append(event, path=path)
    except Exception:  # noqa: BLE001
        pass


# --------------------------------------------------------------------------- #
# Extension event dispatcher (docs/extensions.md §5.5, architecture §8) — reads
# the v2 hook-record vocabulary (`on`/`verb`/`filter`/`run`/`budget_ms`).
# --------------------------------------------------------------------------- #
_ENABLED_CACHE = {}
# Hard upper bound on a single subscriber's synchronous run (seconds). A manifest
# `budget_ms` is trusted tier-2 input, but a typo (budget_ms: 5000000) must not
# hang the agent inside the PostToolUse hook on the extension's own writes. The
# operator env override is authoritative and NOT clamped (a human chose it).
_MAX_DISPATCH_BUDGET = 60.0


def _dispatch_budget(sub):
    """Per-subscriber wall-clock budget in seconds for an executable verb (§8).
    FAB7_SDLC_DISPATCH_TIMEOUT overrides (operator cap / test hook) when set —
    authoritative, uncapped; otherwise the record's positive-int `budget_ms`,
    clamped to _MAX_DISPATCH_BUDGET so a fat-fingered budget can't hang the hook;
    else a 5s floor. Parsed defensively — a malformed value must never crash the
    hook (that would suppress core artifact validation, not just dispatch)."""
    env = os.environ.get("FAB7_SDLC_DISPATCH_TIMEOUT")
    if env not in (None, ""):
        try:
            return float(env)
        except (TypeError, ValueError):
            return 5.0
    try:
        ms = int(sub.get("budget_ms"))
        if ms > 0:
            return min(ms / 1000.0, _MAX_DISPATCH_BUDGET)
    except (TypeError, ValueError, AttributeError):
        pass
    return 5.0


def _enabled_extensions(proj_root):
    """(enabled_exts, resolver, trust) for this project — read-only via the
    resolver, cached per root. Fail-open: any problem yields no subscribers, so a
    missing/broken extension layer never blocks a write."""
    key = proj_root or ""
    if key in _ENABLED_CACHE:
        return _ENABLED_CACHE[key]
    result = ([], None, {})
    try:
        import extensions as X  # type: ignore
        resolver, report = X.load(proj_root, persist=False)  # never materializes config
        # Trust for the code-running path comes from the LOCAL store only, never
        # the (committable) project config — see extensions.load_local_trust.
        trust = X.load_local_trust(proj_root)
        result = (report["enabled"], resolver, trust if isinstance(trust, dict) else {})
    except Exception:  # noqa: BLE001 - dispatch is best-effort, never load-bearing
        result = ([], None, {})
    _ENABLED_CACHE[key] = result
    return result


def _events_for(kind):
    """The §8 lifecycle events this PostToolUse hook emits for a write. Every
    recognized write is an `artifact:written`; a ledger write is additionally a
    `story:status-changed`. The other §8 events (gate:evaluated, packet:built, …)
    are emitted by their own components, never by a file write — a subscription to
    them validates fine but is dispatched elsewhere (V2-M2)."""
    evs = ["artifact:written"]
    if kind == "ledger":
        evs.append("story:status-changed")
    return evs


def _sub_matches(sub, events, art_type):
    """Does this v2 subscription fire for one of the emitted `events`? For
    `artifact:written`, an optional `filter.type` narrows to the written artifact
    type (`art_type`); an absent/empty filter matches any type."""
    on = _sub_on(sub)
    if on not in events:
        return False
    if on == "artifact:written":
        filt = sub.get("filter")
        ftype = filt.get("type") if isinstance(filt, dict) else None
        return ftype is None or ftype == art_type
    return True


def _resolve_ext_type(rel, proj_root):
    """The extension artifact TYPE (`<ext>:<type>`) for a write under
    `.fab7/sdlc/x/<ext>/`, matched against enabled extensions' declared
    `contributes.artifacts[].path` — or None. Read-only, fail-open."""
    rel = rel.replace("\\", "/")
    enabled, _resolver, _trust = _enabled_extensions(proj_root)
    for ext in enabled:
        for a in (ext.get("manifest", {}).get("contributes") or {}).get("artifacts") or []:
            if isinstance(a, dict) and a.get("path") and a.get("type"):
                if a["path"].replace("\\", "/") == rel:
                    return a["type"]
    return None


def _sub_on(sub):
    """The subscription's `on` value. PyYAML (YAML 1.1) parses the bare key
    `on:` as the boolean True, so an authored `on: artifact:x` arrives keyed
    under True; map it back. The stdlib mini-parser keys it under "on" — handle
    both so dispatch is identical with or without PyYAML."""
    if "on" in sub:
        return sub.get("on")
    if True in sub:
        return sub.get(True)
    return None


def _project_ext_trusted(ext, trust):
    """A project-root, code-running (tier-2) extension may run hook code only with
    a LOCAL recorded trust decision (§7 invariant 1): a cloned repo's committed
    extensions.yaml must not turn `enabled` into drive-by execution. Bundled/user
    extensions are trusted by install-time presence."""
    if ext.get("root_kind") != "project":
        return True
    rec = trust.get(ext.get("name")) if isinstance(trust, dict) else None
    return isinstance(rec, dict) and bool(rec.get("decided_by"))


def _dispatch(kind, art_type, rel, abs_target, core_ok, proj_root):
    """Fan a recognized artifact write out to enabled extensions' subscriptions:
    extension-name order, each executable verb time-bounded, fail-open (§8)."""
    if str(os.environ.get("FAB7_SDLC_DISPATCH", "")).lower() == "off":
        return
    enabled, resolver, trust = _enabled_extensions(proj_root)
    if not enabled:
        return
    events = _events_for(kind)
    for ext in sorted(enabled, key=lambda e: e.get("name") or ""):
        subs = (ext.get("manifest", {}).get("contributes") or {}).get("hooks") or []
        if not subs:
            continue
        # Event subscriptions are tier-2 only (§5.5/§7). A valid+enabled manifest
        # guarantees hooks ⇒ tier 2; re-checked so non-tier-2 never runs here.
        if (ext.get("tier") or 0) < 2:
            continue
        if not _project_ext_trusted(ext, trust):
            _dispatch_event(f"dispatch:{ext.get('name')}", "blocked",
                            "untrusted project extension — tier-2 hooks not dispatched", rel, proj_root)
            continue
        for sub in subs:
            if isinstance(sub, dict) and _sub_matches(sub, events, art_type):
                _run_subscription(ext, sub, kind, art_type, rel, abs_target, core_ok, resolver, proj_root)


def _run_subscription(ext, sub, kind, art_type, rel, abs_target, core_ok, resolver, proj_root):
    name = ext.get("name") or "?"
    on, verb = _sub_on(sub), sub.get("verb")
    label = f"dispatch:{name}:{on}:{verb}"
    try:
        if verb == "enqueue":
            _enqueue(name, {"on": on, "verb": "enqueue", "artifact": rel, "kind": kind,
                            "type": art_type, "valid": core_ok, "ext": name}, proj_root)
            _dispatch_event(label, "pass", None, rel, proj_root)
        elif verb == "validate":
            rc = _run_validator(ext, sub, abs_target, resolver, proj_root)
            _dispatch_event(label, "pass" if rc == 0 else "blocked",
                            None if rc == 0 else f"validator exit {rc}", rel, proj_root)
        elif verb in ("annotate", "propose"):
            # Reserved verbs (§8): accepted at validation, but their dispatch is
            # V2-M2. Observe only — never execute, never touch a core outcome.
            _dispatch_event(label, "pass", f"reserved verb {verb!r} — not dispatched (V2-M2)",
                            rel, proj_root)
        else:
            _dispatch_event(label, "blocked", f"unsupported verb {verb!r}", rel, proj_root)
    except subprocess.TimeoutExpired:
        _dispatch_event(label, "blocked", f"timeout after {_dispatch_budget(sub)}s", rel, proj_root)
    except Exception as exc:  # noqa: BLE001 - fail-open: a subscriber never breaks the write
        _dispatch_event(label, "blocked", f"{type(exc).__name__}: {exc}"[:200], rel, proj_root)


def _enqueue(name, record, proj_root):
    """Append the event record to the extension's outbox (§5.5). No network — a
    command like `/fab7-sdlc:<ext>:flush` drains it later."""
    outbox = os.path.join(proj_root or os.getcwd(), ".fab7/sdlc", "x", name, "outbox")
    os.makedirs(outbox, exist_ok=True)
    line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
    fd = os.open(os.path.join(outbox, "events.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)


def _run_validator(ext, sub, abs_target, resolver, proj_root):
    """Run a `validate` subscriber's `run` command against the written artifact,
    `{ext}` expanded to the extension's absolute path and `{path}` (if present) to
    the artifact — else the quoted path is appended — time-bounded by the
    subscriber's budget (§8). Returns the exit code (nonzero => the subscriber
    flagged the artifact — logged, not blocking). Runs in its own session so a
    timeout kills the whole process group, not just the shell (no orphaned
    grandchildren). Raises TimeoutExpired on timeout."""
    template = sub.get("run")
    if not template:
        raise ValueError("validate subscription missing 'run'")
    cmd = resolver.expand(ext, template) if resolver else template.replace("{ext}", ext["path"])
    full = cmd.replace("{path}", shlex.quote(abs_target)) if "{path}" in cmd \
        else f"{cmd} {shlex.quote(abs_target)}"
    proc = subprocess.Popen(full, shell=True, cwd=proj_root, start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        proc.wait(timeout=_dispatch_budget(sub))
        return proc.returncode
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)  # whole group, incl. grandchildren
        except Exception:  # noqa: BLE001 - fall back to killing just the child
            proc.kill()
        proc.wait()
        raise


def _dispatch_event(command, result, reason, rel, proj_root):
    # Reuse the `validation` telemetry type (command + result). Extra keys (reason,
    # path, persona) are permitted; the write is itself fail-open via _emit.
    _emit({"event": "validation", "command": command, "result": result,
           "reason": reason, "path": rel, "persona": "dispatch"}, proj_root)


_PATCH_FILE = re.compile(r'^\*\*\*\s+(?:Update|Add|Move to)\s+File:\s*(.+?)\s*$', re.M)
_DIFF_FILE = re.compile(r'^\+\+\+\s+(?:b/)?(.+?)\s*$', re.M)


def _target_paths(tool_input):
    """Every file the edit wrote. Direct-path tools name one; Codex apply_patch
    can name several inside its patch body (Delete is skipped — nothing to
    validate)."""
    if not isinstance(tool_input, dict):
        return []
    for key in ("file_path", "path", "notebook_path"):
        if tool_input.get(key):
            return [tool_input[key]]
    paths = []
    for val in tool_input.values():
        if isinstance(val, str) and ("*** " in val or "+++ " in val):
            paths += _PATCH_FILE.findall(val) + _DIFF_FILE.findall(val)
    return [p for p in paths if p and p != "/dev/null"]


def main():
    if va is None:
        sys.exit(PASS)
    try:
        payload = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        sys.exit(PASS)

    tool = payload.get("tool_name") or payload.get("tool") or ""
    if tool not in EDIT_TOOLS:
        sys.exit(PASS)
    tool_input = payload.get("tool_input") or payload.get("input") or {}
    targets = _target_paths(tool_input)
    if not targets:
        sys.exit(PASS)

    cwd = payload.get("cwd") or os.getcwd()
    failures = []  # (rel, kind, problems)
    for target in targets:
        abs_target = target if os.path.isabs(target) else os.path.join(cwd, target)
        if not os.path.exists(abs_target):
            continue

        # Determine the path relative to the project root (parent of .fab7/sdlc/).
        parts = abs_target.replace("\\", "/").split("/.fab7/sdlc/")
        rel = ".fab7/sdlc/" + parts[1] if len(parts) == 2 else os.path.basename(abs_target)
        proj_root = parts[0] if len(parts) == 2 else None
        kind = _infer_type(rel)          # core contract type, or None
        art_type = kind
        if kind is not None:
            problems = va.validate_one(abs_target, kind)
            ok = not problems
            _emit({
                "event": "gate", "gate": f"artifact:{kind}", "result": "pass" if ok else "blocked",
                "persona": "hook", "path": rel,
                "reason": None if ok else "; ".join(problems[:5]),
            }, proj_root)
        else:
            # Not a core artifact — maybe an enabled extension's OWN artifact type,
            # written under .fab7/sdlc/x/<ext>/. Core does not field-validate it
            # (an extension re-validating core types is forbidden, §5.7); we still
            # fan the write out so the extension's own `validate` hook fires.
            art_type = None
            if proj_root and rel.replace("\\", "/").startswith(".fab7/sdlc/x/"):
                art_type = _resolve_ext_type(rel, proj_root)
            if art_type is None:
                continue
            problems, ok = [], True
        # Fan out to enabled extensions' subscriptions (fully fail-open internally;
        # wrapped again so nothing here can ever change the write's outcome).
        try:
            _dispatch(kind, art_type, rel, abs_target, ok, proj_root)
        except Exception:  # noqa: BLE001
            pass
        if not ok:
            failures.append((rel, kind, problems))

    if not failures:
        sys.exit(PASS)
    lines = []
    for rel, kind, problems in failures:
        lines.append(f"fab7-sdlc artifact guard: {rel} fails the {kind} contract:")
        lines += [f"  missing: {p}" for p in problems]
    lines.append("Fix these fields before treating the artifact as gate evidence.")
    print("\n".join(lines), file=sys.stderr)
    sys.exit(FEEDBACK)


if __name__ == "__main__":
    main()
