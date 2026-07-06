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

Emission is instructed in the task files (route, gate-check, update-status,
HALT), but the M1.2 PostToolUse hook also appends a `gate` event whenever the
validator runs — a harness-guaranteed floor under the model-followed events.

Usage:
    events.py append --event gate --story STORY-001 --gate G4_REVIEW --result pass
    events.py append --json '{"event":"route","phase":"design","persona":"paul"}'
    echo '{...}' | events.py append --json -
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


def validate(event):
    """Return a list of problems (empty == valid)."""
    problems = []
    if not isinstance(event, dict):
        return ["event must be a JSON object"]
    etype = event.get("event")
    if _is_empty(etype):
        return ["missing required key: event"]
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

    q = sub.add_parser("query", help="filter and print events")
    q.add_argument("--since"); q.add_argument("--event"); q.add_argument("--gate")
    q.add_argument("--story"); q.add_argument("--result")
    q.add_argument("--count", action="store_true", help="print only the match count")
    q.set_defaults(fn=_cmd_query)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
