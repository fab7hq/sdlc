#!/usr/bin/env python3
"""Validator for the `code-graph:seams` artifact (docs/extensions.md §5.7).

Registered by the extension manifest as the validator for
`.fab7/sdlc/x/code-graph/seams.yaml`. Self-contained (§1): it carries its own field
contract rather than importing core's `validate_artifacts`. This extension is the
sole owner of the seams contract (core's `--type seams` was removed in STORY-008
under the sealed-core ruling). A seam becomes a governing invariant only on human
confirmation, so a `confirmed` seam requires a recorded `trust_decision.decided_by`.

    validate_seams.py <path>      # exit 0 clean, 1 on violations, 2 on load error
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _yaml import load_data  # noqa: E402  (bundled loader; no core import)

SEAMS_TOP = ["version", "discovered_at", "seams"]
SEAM_PER_FIELD = ["id", "kind", "endpoints", "evidence", "status", "trust_decision"]
SEAM_STATUSES = {"proposed", "confirmed", "rejected"}
SEAM_KINDS = {"shared-db", "http", "grpc", "pubsub", "websocket", "other"}


def _is_empty(value):
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) == 0
    return False


def _get_dotted(obj, dotted):
    """Return (present, value) for a dotted key path over nested mappings."""
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def check_seams(obj):
    """Cross-repo seam manifest. Confirmed needs a human trust decision."""
    problems = []
    if not isinstance(obj, dict):
        return ["<root must be a mapping>"]
    for f in SEAMS_TOP:
        if obj.get(f) is None:
            problems.append(f)
    seams = obj.get("seams")
    if seams is None:
        return problems
    if not isinstance(seams, list):
        return problems + ["seams (must be a list)"]
    for i, sm in enumerate(seams):
        if not isinstance(sm, dict):
            problems.append(f"seams[{i}] (must be a mapping)")
            continue
        label = f"seams[{i}]" + (f" ({sm.get('id')})" if sm.get("id") else "")
        for f in SEAM_PER_FIELD:
            present, value = _get_dotted(sm, f)
            if not present or _is_empty(value):
                problems.append(f"{label}.{f}")
        kind = sm.get("kind")
        if kind is not None and kind not in SEAM_KINDS:
            problems.append(f"{label}.kind must be one of {sorted(SEAM_KINDS)} (got {kind!r})")
        status = sm.get("status")
        if status is not None and status not in SEAM_STATUSES:
            problems.append(f"{label}.status must be one of {sorted(SEAM_STATUSES)} (got {status!r})")
        if status == "confirmed":
            decided_by = _get_dotted(sm, "trust_decision.decided_by")[1]
            if _is_empty(decided_by):
                problems.append(f"{label}: trust_decision.decided_by required before a seam is confirmed")
    return problems


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print("usage: validate_seams.py <seams.yaml>", file=sys.stderr)
        return 2
    path = argv[0]
    try:
        data = load_data(path)
    except FileNotFoundError:
        print(f"file not found: {path}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"could not parse {path}: {exc}", file=sys.stderr)
        return 2
    if data is None:
        print("file is empty or unparseable", file=sys.stderr)
        return 2
    problems = check_seams(data)
    if problems:
        print(f"FAIL {path}", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    print(f"OK   {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
