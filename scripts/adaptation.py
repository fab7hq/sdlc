#!/usr/bin/env python3
"""fab7-sdlc adaptation detector — propose default changes, never make them.

The review warned that a governance skill must never silently adapt. This script
is the deterministic trigger behind that rule: it reads the append-only waiver
history (`.fab7/sdlc/memory/waivers.yaml`) and flags when the same gate has been
waived on N+ consecutive stories — the point at which the current default is
arguably wrong. It only ever RAISES the question (an `adaptation_proposed`
event); a human, not this script, changes the profile default. Human-decision
gates are excluded from adaptation entirely.

Usage:
    adaptation.py scan --waivers .fab7/sdlc/memory/waivers.yaml
    adaptation.py scan --waivers <path> --threshold 3 --emit   # also log events
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate_artifacts import load_data  # noqa: E402
import events as ev  # noqa: E402

# Gates whose waiver is a human-decision and must never be auto-adapted.
HUMAN_ONLY = {"G7_RELEASE", "G_SKILLS_TRUST", "G_SKILL_EVOLUTION"}
DEFAULT_THRESHOLD = 3


def trailing_streak(waivers):
    """Return (gate, [stories]) for the trailing run of identically-gated
    waivers, ordered by decided_at. Empty tuple if none."""
    rows = [w for w in (waivers or []) if isinstance(w, dict) and w.get("gate")]
    rows.sort(key=lambda w: str(w.get("decided_at", "")))
    if not rows:
        return None, []
    last_gate = rows[-1]["gate"]
    streak = []
    for w in reversed(rows):
        if w.get("gate") == last_gate:
            streak.append(w)
        else:
            break
    streak.reverse()
    return last_gate, [w.get("story") for w in streak]


def detect(waivers, threshold=DEFAULT_THRESHOLD):
    """Return a list of adaptation proposals (0 or 1 for the trailing streak)."""
    gate, stories = trailing_streak(waivers)
    if not gate or gate in HUMAN_ONLY or len(stories) < threshold:
        return []
    return [{
        "gate": gate,
        "count": len(stories),
        "stories": stories,
        "context": f"{gate} waived on {len(stories)} consecutive stories: {', '.join(str(s) for s in stories)}",
        "question": f"{gate} has been waived {len(stories)} times in a row. "
                    f"Make a documented waiver the default for this context? "
                    f"(records to the user profile only on your confirmation)",
    }]


def _load_waivers(path):
    data = load_data(path) or {}
    return data.get("waivers") or []


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="detect adaptation candidates from waiver history")
    s.add_argument("--waivers", required=True, help="path to memory/waivers.yaml")
    s.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD)
    s.add_argument("--emit", action="store_true", help="append adaptation_proposed events")
    args = ap.parse_args(argv)

    if not os.path.exists(args.waivers):
        print("no waiver history — nothing to adapt")
        return 0
    proposals = detect(_load_waivers(args.waivers), threshold=args.threshold)
    if not proposals:
        print("no adaptation threshold reached")
        return 0
    # Log next to the waiver file's own .fab7/sdlc/ (memory/waivers.yaml -> ../events.jsonl),
    # never relative to cwd — so scanning never writes into an unrelated tree.
    fab7_sdlc_dir = os.path.dirname(os.path.dirname(os.path.abspath(args.waivers)))
    events_path = os.path.join(fab7_sdlc_dir, "events.jsonl")
    for p in proposals:
        print(f"ADAPT? {p['question']}")
        if args.emit:
            ev.append({"event": "adaptation_proposed", "gate": p["gate"],
                       "context": p["context"]}, path=events_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
