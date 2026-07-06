#!/usr/bin/env python3
"""fab7-sdlc telemetry — append-only event log at .fab7/sdlc/events.jsonl.

One JSON object per line. This is the quantitative substrate the review called
for: it turns "which gate catches / escapes the most", "how often is this gate
waived", and "where do builds HALT" into queryable data instead of narrative.

Two guarantees make it trustworthy:
  * append() writes a single line via one O_APPEND write(), so concurrent
    writers never interleave a partial record.
  * required keys are validated per event type before the write, so a malformed
    event fails loudly at the source instead of poisoning later aggregation.

Two line shapes share this one log (docs/architecture.md §8):
  * legacy telemetry — a bare `event` type (`gate`, `route`, `halt`, …) with
    per-type required keys (below); the quantitative substrate above.
  * the v2 envelope — `{event, subject, instance, actor, outcome, ts}` where
    `event` is a `<kind>:<transition>` from the closed v1 core set (or an
    `<ext>:*` namespaced event). Core is the only emitter of core events.
They are told apart by the `:` in `event`, so both coexist without breaking the
legacy consumers (adaptation.py, the artifact hook's floor). Emission is
instructed in the task files (route, gate-check, update-status, HALT) and the
mechanical lifecycle (extensions.py scan/enable/disable); the M1.2 PostToolUse
hook also appends the harness-guaranteed floor whenever the validator runs.

Usage:
    events.py append --event gate --story STORY-001 --gate G4_REVIEW --result pass
    events.py append --json '{"event":"route","phase":"design","persona":"paul"}'
    echo '{...}' | events.py append --json -
    events.py emit --event gate:evaluated --subject gate:G2_SCOPE \
                   --instance STORY-017 --actor ada --outcome '{"decision":"pass"}'
    events.py query --event gate --result blocked
    events.py query --story STORY-001 --since 2026-07-01
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

# Per-type required keys (beyond the always-present ts + event). A key listed
# here must be present AND non-empty, or append() raises.
REQUIRED = {
    "gate": ["gate", "result"],
    "status_change": ["story", "from", "to"],
    "halt": ["reason"],
    "validation": ["command", "result"],
    "route": ["phase"],
    "scope_warn": ["path"],
    "scope_block": ["path"],
    "adaptation_proposed": ["context"],
    "seam_proposed": ["seam"],
    "skill_evolution_proposed": ["proposal"],
    # An enabled extension entering/leaving the degraded state across scans
    # (extensions.py, STORY-015 / FR-5). `ext` names it; `to` is the state it
    # moved to. `tool` (the missing binary) is optional context.
    "extension_degraded": ["ext", "to"],
}
GATE_RESULTS = {"pass", "blocked", "not-run"}
DEGRADED_STATES = {"degraded", "ok"}

# --------------------------------------------------------------------------- #
# v2 event envelope (docs/architecture.md §8). Core is the only emitter of core
# events; extensions emit only <ext>:* (§4.2). The v1 telemetry lines above and
# the v2 envelope lines share this one append-only log and this one
# validate()/append() path — they are told apart by whether `event` carries a
# `:` (an envelope `<kind>:<transition>`) or is a bare legacy type. The two
# shapes coexist so adaptation.py and the artifact hook's floor never break.
# --------------------------------------------------------------------------- #
# The closed v1 core event set — the whole injection surface. GROWING THIS IS A
# CORE CHANGE BY CONSTRUCTION: a <core-kind>:<unknown-transition> pair is rejected
# at the source, so a new core event can only appear by editing this set.
V2_CORE_EVENTS = {
    "phase:entered", "phase:exited",
    "gate:evaluated",
    "artifact:written",
    "packet:built", "result:returned",
    "story:status-changed",
    "scan:completed",
    "extension:enabled", "extension:disabled",
}
# The kinds core owns. A `<kind>:<transition>` whose kind is one of these MUST be
# in V2_CORE_EVENTS; any other kind is read as an <ext>:* namespaced event (§4.2)
# and validated for envelope shape only (events.py can't enumerate extension
# names, and doing so would couple this zero-dep module to the extension layer).
CORE_EVENT_KINDS = {k.split(":", 1)[0] for k in V2_CORE_EVENTS}
# Envelope identity keys that must be present + non-empty. `ts` is auto-stamped;
# `outcome` is optional but shape-checked (a mapping or string) when present.
ENVELOPE_KEYS = ("subject", "instance", "actor")


def default_log_path(start=None):
    """Locate .fab7/sdlc/events.jsonl by walking up from `start` (or cwd).

    If no .fab7/sdlc/ exists yet, return the path under cwd/.fab7/sdlc so the first
    append creates it — the same place the ledger lives.
    """
    cur = os.path.abspath(start or os.getcwd())
    while True:
        cand = os.path.join(cur, ".fab7/sdlc")
        if os.path.isdir(cand):
            return os.path.join(cand, "events.jsonl")
        parent = os.path.dirname(cur)
        if parent == cur:
            return os.path.join(os.path.abspath(start or os.getcwd()), ".fab7/sdlc", "events.jsonl")
        cur = parent


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_empty(v):
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip() == ""
    return False


def _validate_envelope(event, etype):
    """Validate a v2 envelope event (docs/architecture.md §8). A core-kind event
    must be in the closed v1 set; any other kind is read as an <ext>:* namespaced
    event (§4.2) and only shape-checked. Growing the core set is a core change:
    a <core-kind>:<unknown-transition> pair is rejected right here."""
    problems = []
    kind = etype.split(":", 1)[0]
    if kind in CORE_EVENT_KINDS and etype not in V2_CORE_EVENTS:
        problems.append(
            f"unknown core event: {etype!r} — not in the closed v1 set "
            f"{sorted(V2_CORE_EVENTS)} (growing the core event set is a core change)")
        return problems
    for key in ENVELOPE_KEYS:
        if _is_empty(event.get(key)):
            problems.append(f"{etype}: missing required envelope key {key!r}")
    outcome = event.get("outcome")
    if outcome is not None and not isinstance(outcome, (dict, str)):
        problems.append(f"{etype}: outcome must be a mapping or string "
                        f"(got {type(outcome).__name__})")
    return problems


def validate(event):
    """Return a list of problems (empty == valid). A `<kind>:<transition>` event
    is validated as a v2 envelope (§8); a bare type is a legacy telemetry line."""
    problems = []
    if not isinstance(event, dict):
        return ["event must be a JSON object"]
    etype = event.get("event")
    if _is_empty(etype):
        return ["missing required key: event"]
    if isinstance(etype, str) and ":" in etype:
        return _validate_envelope(event, etype)
    if etype not in REQUIRED:
        problems.append(f"unknown event type: {etype!r} (known: {sorted(REQUIRED)})")
        return problems
    for key in REQUIRED[etype]:
        if _is_empty(event.get(key)):
            problems.append(f"{etype}: missing required key {key!r}")
    if etype == "gate" and event.get("result") not in GATE_RESULTS:
        problems.append(f"gate.result must be one of {sorted(GATE_RESULTS)} (got {event.get('result')!r})")
    if etype == "extension_degraded" and event.get("to") not in DEGRADED_STATES:
        problems.append(f"extension_degraded.to must be one of {sorted(DEGRADED_STATES)} "
                        f"(got {event.get('to')!r})")
    return problems


def append(event, path=None):
    """Validate and atomically append one event. Raises ValueError if invalid."""
    problems = validate(event)
    if problems:
        raise ValueError("; ".join(problems))
    event.setdefault("ts", _now())
    event.setdefault("run_id", os.environ.get("FAB7_SDLC_RUN_ID", "adhoc"))
    path = path or default_log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = json.dumps(event, separators=(",", ":"), sort_keys=True) + "\n"
    # One O_APPEND write == one atomic record even under concurrent writers.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)
    return event


def emit(event, subject, instance, actor, outcome=None, path=None):
    """Append one v2 envelope event (docs/architecture.md §8):
    `{event, subject, instance, actor, outcome, ts}`. Thin wrapper over append()
    — raises ValueError on an unknown core event or a missing envelope key. The
    caller decides whether emission is best-effort (wrap and swallow) or not;
    emission is never load-bearing for the transition it records.

    After the record is durably appended, the event fans out to enabled
    extensions' hook subscriptions through the single shared dispatcher
    (STORY-018) — best-effort and fully fail-open, so dispatch can never turn a
    successful emit into a failure."""
    rec = {"event": event, "subject": subject, "instance": instance, "actor": actor}
    if outcome is not None:
        rec["outcome"] = outcome
    written = append(rec, path=path)
    _dispatch_envelope(event, subject, instance, path)
    return written


def _proj_root_for(path):
    """The project root (parent of `.fab7/sdlc/`) for a log path, or None — so the
    dispatcher scans the right project's enabled extensions."""
    p = os.path.abspath(path or default_log_path())
    parts = p.replace("\\", "/").split("/.fab7/sdlc/")
    return parts[0] if len(parts) == 2 else None


def _dispatch_envelope(event, subject, instance, path):
    """Fan a just-emitted CORE envelope event out to enabled extensions' hook
    subscriptions via the ONE shared dispatcher (`hooks/artifact_guard.py`),
    STORY-018. Scope is precisely the non-hook-owned core events (AC1):

      * legacy bare-type telemetry (no `:`) and `<ext>:*` namespaced events are
        NOT in `V2_CORE_EVENTS` → skipped here;
      * the write-triggered events the PostToolUse hook already fans out
        (`artifact:written`, `story:status-changed` — `HOOK_DISPATCHED_EVENTS`)
        are skipped so a subscriber never fires twice per transition;
      * everything else (`gate:evaluated`, `phase:*`, `packet:built`,
        `result:returned`, `scan:completed`, `extension:enabled/disabled`)
        dispatches here.

    Best-effort and FULLY fail-open (AC4): a missing dispatcher, a broken
    extension layer, or a crashing subscriber can NEVER fail the emit() that
    already recorded the transition. Kept a LAZY import so events.py stays
    zero-dep — importable without the extension/validation layer. The dispatcher
    loads extensions read-only (persist=False), which emits nothing, so this
    never mutates config and never recurses."""
    try:
        if event not in V2_CORE_EVENTS:      # bare types + <ext>:* never fan out here
            return
        hooks_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks")
        if hooks_dir not in sys.path:
            sys.path.insert(0, hooks_dir)
        import artifact_guard as guard  # noqa: PLC0415 - lazy: keep events.py zero-dep
        if event in guard.HOOK_DISPATCHED_EVENTS:  # the hook already fanned these out
            return
        env = {"subject": subject, "instance": instance, "type": None}
        guard.dispatch([event], env, _proj_root_for(path), payload=dict(env))
    except Exception:  # noqa: BLE001 - emission/dispatch is never load-bearing
        return


def read_all(path=None):
    path = path or default_log_path()
    if not os.path.exists(path):
        return []
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                out.append(json.loads(raw))
            except ValueError:
                continue  # tolerate a torn last line rather than crash a query
    return out


def query(path=None, since=None, event=None, gate=None, story=None, result=None):
    rows = read_all(path)
    def keep(r):
        if since and str(r.get("ts", "")) < since:
            return False
        if event and r.get("event") != event:
            return False
        if gate and r.get("gate") != gate:
            return False
        if story and r.get("story") != story:
            return False
        if result and r.get("result") != result:
            return False
        return True
    return [r for r in rows if keep(r)]


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _cmd_append(args):
    if args.json:
        blob = sys.stdin.read() if args.json == "-" else args.json
        event = json.loads(blob)
    else:
        event = {"event": args.event}
        for kv in args.set or []:
            k, _, v = kv.partition("=")
            event[k] = v
        for name in ("story", "gate", "result", "phase", "persona", "command",
                     "reason", "path", "seam", "proposal", "context"):
            val = getattr(args, name, None)
            if val is not None:
                event[name] = val
        if args.from_ is not None:
            event["from"] = args.from_
        if args.to is not None:
            event["to"] = args.to
    try:
        written = append(event, path=args.path)
    except ValueError as exc:
        print(f"error: invalid event: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(written, sort_keys=True))
    return 0


def _cmd_emit(args):
    outcome = None
    if args.outcome_set:
        outcome = {}
        for kv in args.outcome_set:
            k, _, v = kv.partition("=")
            outcome[k] = v
    elif args.outcome is not None:
        try:                                     # accept a JSON object; else keep the raw string
            parsed = json.loads(args.outcome)
            outcome = parsed if isinstance(parsed, dict) else args.outcome
        except ValueError:
            outcome = args.outcome
    try:
        written = emit(args.event, args.subject, args.instance, args.actor,
                       outcome, path=args.path)
    except ValueError as exc:
        print(f"error: invalid event: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(written, sort_keys=True))
    return 0


def _cmd_query(args):
    rows = query(path=args.path, since=args.since, event=args.event,
                 gate=args.gate, story=args.story, result=args.result)
    if args.count:
        print(len(rows))
        return 0
    for r in rows:
        print(json.dumps(r, sort_keys=True))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--path", help="events.jsonl path (default: nearest .fab7/sdlc/events.jsonl)")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("append", help="append one event")
    a.add_argument("--json", help="full event as a JSON object, or '-' for stdin")
    a.add_argument("--event", help="event type", choices=sorted(REQUIRED))
    a.add_argument("--story"); a.add_argument("--gate"); a.add_argument("--result")
    a.add_argument("--phase"); a.add_argument("--persona"); a.add_argument("--command")
    a.add_argument("--reason")
    a.add_argument("--seam"); a.add_argument("--proposal"); a.add_argument("--context")
    a.add_argument("--from", dest="from_"); a.add_argument("--to")
    a.add_argument("--set", action="append", help="extra key=value (repeatable)")
    a.set_defaults(fn=_cmd_append)

    em = sub.add_parser("emit", help="append one v2 envelope event (§8)")
    em.add_argument("--event", required=True,
                    help="<kind>:<transition>, e.g. gate:evaluated (closed core set) or <ext>:*")
    em.add_argument("--subject", required=True, help="component address, e.g. gate:G2_SCOPE")
    em.add_argument("--instance", required=True, help="which run/story/artifact, e.g. STORY-017")
    em.add_argument("--actor", required=True, help="who drove the transition, e.g. ada")
    em.add_argument("--outcome", help="outcome as a string, or a JSON object if it parses")
    em.add_argument("--outcome-set", action="append", metavar="k=v",
                    help="build the outcome mapping key by key (repeatable; overrides --outcome)")
    em.set_defaults(fn=_cmd_emit)

    q = sub.add_parser("query", help="filter and print events")
    q.add_argument("--since"); q.add_argument("--event"); q.add_argument("--gate")
    q.add_argument("--story"); q.add_argument("--result")
    q.add_argument("--count", action="store_true", help="print only the match count")
    q.set_defaults(fn=_cmd_query)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
