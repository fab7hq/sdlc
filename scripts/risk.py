#!/usr/bin/env python3
"""fab7-sdlc risk rubric — deterministic risk level + required gate set.

Replaces "is this high risk?" as a per-run judgment with a rubric: changed paths,
keywords, and (optionally) graph fan-in decide the risk level, which decides the
required gates. `route` records the outcome as `risk_basis` so the decision is
auditable. The user profile's `ceremony` may only ADD gates for high-risk work —
never remove one — so a lighter default can never weaken a high-risk change.

Usage:
    risk.py assess --paths src/auth/x.py,migrations/003.sql
    risk.py assess --text "add payment refund path" --ceremony minimal
    risk.py assess --paths src/util/fmt.py --fan-in 40   # structural signal
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate_artifacts import load_data, _as_int  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_rubric():
    for path in (os.path.join(os.getcwd(), ".fab7/sdlc", "risk-rubric.yaml"),
                 os.path.join(REPO_ROOT, "config", "risk-rubric.yaml")):
        if os.path.exists(path):
            data = load_data(path)
            if data:
                return data
    return {}


def _contributed_rules():
    """Enabled extensions' contributed rubric rules (STORY-021 / FR-11), or [] if
    the extension mechanism is absent or errors. Lazily imported so risk.py has no
    hard dependency on extensions.py (sealed core, zero-dep) and degrades to core
    rules alone rather than crash the risk gate."""
    try:
        import extensions  # noqa: E402 - scripts/ is on sys.path; lazy to stay zero-dep
    except ImportError:
        return []
    return extensions.contributed_risk_rules()


def _path_hit(patterns, paths):
    for pat in patterns or []:
        for p in paths:
            pp = p.replace("\\", "/")
            if fnmatch.fnmatch(pp, pat) or fnmatch.fnmatch(pp, pat.replace("**/", "")):
                return True
    return False


def _kw_hit(keywords, text):
    low = (text or "").lower()
    return any(k.lower() in low for k in (keywords or []))


def assess(paths=None, text="", fan_in=None, ceremony="standard", rubric=None,
           contributed=None):
    """Return {risk, matched, required_gates, basis}.

    `contributed` is the list of enabled extensions' contributed rubric rules
    (STORY-021 / FR-11), each `{ext, name, paths, keywords}`. They are merged
    AFTER core rules, in extension-name order, and a matched one is recorded with
    `<ext>:<name>` provenance so the ledger's `risk_basis` shows exactly which
    extension raised the risk. A contributed rule can only ADD a high-risk match
    (raise-only by schema, §5.8) — it never removes a core match or a gate. When
    `contributed` is empty/None the output is byte-identical to a core-only tree
    (no-extension parity)."""
    rubric = rubric if rubric is not None else _load_rubric()
    paths = paths or []
    gate_sets = rubric.get("gate_sets") or {}
    full = gate_sets.get("full") or ["G0_PRECHECK", "G1_READY", "G2_SCOPE", "G3_DEV_DONE",
                                     "G4_REVIEW", "G5_VALIDATE", "G6_STATUS", "G7_RELEASE"]
    standard = gate_sets.get("standard") or ["G0_PRECHECK", "G2_SCOPE", "G3_DEV_DONE",
                                             "G4_REVIEW", "G5_VALIDATE", "G6_STATUS"]
    minimal = gate_sets.get("minimal") or ["G3_DEV_DONE", "G4_REVIEW", "G6_STATUS"]

    matched = []
    for rule in rubric.get("rules") or []:
        if _path_hit(rule.get("paths"), paths) or _kw_hit(rule.get("keywords"), text):
            matched.append(rule.get("name", "rule"))
    # Contributed rules merge after core, provenance-tagged (§5.8 monotone).
    for cr in contributed or []:
        if _path_hit(cr.get("paths"), paths) or _kw_hit(cr.get("keywords"), text):
            matched.append(f"{cr.get('ext', '?')}:{cr.get('name', 'rule')}")

    basis = list(matched)
    fan_in = _as_int(fan_in)
    threshold = _as_int(rubric.get("graph_fan_in_high"))
    if fan_in is not None and threshold is not None and fan_in >= threshold:
        matched.append(f"graph-fan-in>={threshold}")
        basis.append(f"blast radius {fan_in} callers >= {threshold}")

    risk = "high" if matched else "normal"

    if risk == "high":
        # High risk always gets the full lifecycle; ceremony can only add.
        gates = set(full)
    else:
        base = {"minimal": minimal, "strict": full}.get(ceremony, standard)
        gates = set(base)
    # ceremony strict may add gates even at normal risk.
    if ceremony == "strict":
        gates |= set(full)

    return {
        "risk": risk,
        "matched": matched,
        "required_gates": sorted(gates),
        "basis": basis or ["no high-risk trigger matched"],
        "ceremony": ceremony,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("assess", help="assess risk + required gates")
    a.add_argument("--paths", default="", help="comma-separated changed paths")
    a.add_argument("--text", default="", help="request/diff text to scan for keywords")
    a.add_argument("--fan-in", help="blast-radius caller count (from an enabled "
                   "extension's blast-radius evidence command, if any)")
    a.add_argument("--ceremony", default="standard", choices=["minimal", "standard", "strict"])
    a.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    paths = [p for p in args.paths.split(",") if p]
    result = assess(paths=paths, text=args.text, fan_in=args.fan_in, ceremony=args.ceremony,
                    contributed=_contributed_rules())
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"risk: {result['risk']}  (ceremony: {result['ceremony']})")
        print(f"basis: {', '.join(result['basis'])}")
        print(f"required gates: {', '.join(result['required_gates'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
