#!/usr/bin/env python3
"""fab7-sdlc ledger compare-and-swap check — the mechanical half of safe status
writes. "Serialize through Ada" was advisory; this makes a lost update detectable.

Protocol (in update-status.md): capture `updated_at` when you LOAD the ledger;
immediately before writing, run `ledger_cas.py check --ledger <path> --expected
<that value>`. A non-zero exit means someone else wrote in between — abort the
write and route to `resume` to reconcile, rather than clobbering their change.

Usage:
    ledger_cas.py check --ledger .fab7/sdlc/status.yaml --expected "2026-07-02T10:00:00Z"

Exit 0 = ledger's updated_at still matches (safe to write); 1 = changed (abort);
2 = ledger missing/unreadable.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate_artifacts import load_data  # noqa: E402


def current_updated_at(ledger_path):
    data = load_data(ledger_path) or {}
    if not isinstance(data, dict):
        return None
    return data.get("updated_at")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="verify the ledger has not changed since load")
    c.add_argument("--ledger", required=True)
    c.add_argument("--expected", required=True,
                   help="the updated_at value captured when the ledger was loaded")
    args = ap.parse_args(argv)

    if not os.path.exists(args.ledger):
        print(f"error: ledger not found: {args.ledger}", file=sys.stderr)
        return 2
    actual = current_updated_at(args.ledger)
    if actual is None:
        print(f"error: could not read updated_at from {args.ledger}", file=sys.stderr)
        return 2
    if str(actual) != str(args.expected):
        print(f"CONFLICT: ledger updated_at changed since load "
              f"(expected {args.expected!r}, now {actual!r}). "
              f"Abort the write and run `resume` to reconcile.", file=sys.stderr)
        return 1
    print("OK: ledger unchanged since load — safe to write")
    return 0


if __name__ == "__main__":
    sys.exit(main())
