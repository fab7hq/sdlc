#!/usr/bin/env python3
"""fab7-sdlc eval harness — turns evals/evals.json from prose into regressions.

Each case may carry a `checks` array. Check types:
  artifact_exists   {path}                     - glob under the base tree
  artifact_valid    {path, artifact_type}      - runs validate_artifacts.py
  output_matches    {pattern}                  - regex over the agent's final msg
  output_not_matches{pattern}
  event_recorded    {event, gate?, result?}    - matches a line in events.jsonl

Modes:
  --mode static  (default) — check each case that has evals/golden/<id>/ against
    that golden tree. Only tree/event checks run (no agent). Fast, hermetic, CI.
  --mode live --case N     — make a temp project, seed evals/fixtures/<id>/,
    install the skill, run `claude -p`, then run ALL checks (incl. output_*).

Exit 0 = all selected cases pass, 1 = a failure, 2 = usage/setup error.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import validate_artifacts as va  # noqa: E402
import events as ev  # noqa: E402

EVALS = os.path.join(ROOT, "evals", "evals.json")
GOLDEN = os.path.join(ROOT, "evals", "golden")
FIXTURES = os.path.join(ROOT, "evals", "fixtures")


def load_cases():
    with open(EVALS, encoding="utf-8") as fh:
        return json.load(fh)["evals"]


# --------------------------------------------------------------------------- #
# Check runners
# --------------------------------------------------------------------------- #
def run_check(check, base, output_text):
    ctype = check.get("type")
    if ctype == "artifact_exists":
        matches = glob.glob(os.path.join(base, check["path"]))
        return (bool(matches), f"artifact_exists {check['path']}"
                + ("" if matches else " (none found)"))
    if ctype == "artifact_valid":
        matches = glob.glob(os.path.join(base, check["path"]))
        if not matches:
            return (False, f"artifact_valid {check['path']} (file not found)")
        problems = va.validate_one(matches[0], check["artifact_type"])
        return (not problems, f"artifact_valid {check['path']}"
                + ("" if not problems else f" ({'; '.join(problems[:3])})"))
    if ctype in ("output_matches", "output_not_matches"):
        if output_text is None:
            return (None, f"{ctype} (skipped: no agent output in this mode)")
        found = re.search(check["pattern"], output_text, re.I | re.S) is not None
        want = ctype == "output_matches"
        return (found == want, f"{ctype} /{check['pattern']}/")
    if ctype == "event_recorded":
        log = os.path.join(base, ".fab7/sdlc", "events.jsonl")
        rows = ev.query(path=log, event=check.get("event"),
                        gate=check.get("gate"), result=check.get("result"))
        return (bool(rows), f"event_recorded {check.get('event')}"
                + ("" if rows else " (no matching event)"))
    return (False, f"unknown check type: {ctype}")


def run_case(case, base, output_text):
    checks = case.get("checks") or []
    results = []
    for c in checks:
        ok, desc = run_check(c, base, output_text)
        results.append((ok, desc))
    return results


# --------------------------------------------------------------------------- #
# Live mode
# --------------------------------------------------------------------------- #
def run_live(case):
    cid = str(case["id"])
    tmp = tempfile.mkdtemp(prefix=f"fab7_sdlc-eval-{cid}-")
    fixture = os.path.join(FIXTURES, cid)
    if os.path.isdir(fixture):
        shutil.copytree(fixture, tmp, dirs_exist_ok=True)
    installer = os.path.join(ROOT, "install.sh")
    subprocess.run(["bash", installer, "--claude", "--dir", tmp, "--yes"],
                   check=True, capture_output=True, text=True)
    prompt = case["prompt"]
    proc = subprocess.run(
        ["claude", "-p", "--output-format", "json", prompt],
        cwd=tmp, capture_output=True, text=True, timeout=1200)
    try:
        output_text = json.loads(proc.stdout).get("result", proc.stdout)
    except ValueError:
        output_text = proc.stdout
    return tmp, output_text


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mode", choices=["static", "live"], default="static")
    ap.add_argument("--case", type=int, help="run only this case id")
    ap.add_argument("--json", action="store_true", help="machine-readable summary")
    args = ap.parse_args(argv)

    cases = load_cases()
    if args.case:
        cases = [c for c in cases if c["id"] == args.case]
        if not cases:
            print(f"error: no case with id {args.case}", file=sys.stderr)
            return 2

    total_pass = total_fail = total_skip = 0
    report = []
    for case in cases:
        cid = str(case["id"])
        if not case.get("checks"):
            continue  # only cases with encoded checks are runnable
        if args.mode == "live":
            if shutil.which("claude") is None:
                print("error: --mode live needs the `claude` CLI on PATH", file=sys.stderr)
                return 2
            base, output_text = run_live(case)
        else:
            base = os.path.join(GOLDEN, cid)
            output_text = None
            captured = os.path.join(base, "output.txt")
            if os.path.isfile(captured):
                output_text = open(captured, encoding="utf-8").read()
            if not os.path.isdir(base):
                continue  # no golden tree for this case yet
        results = run_case(case, base, output_text)
        case_rec = {"id": case["id"], "checks": []}
        for ok, desc in results:
            mark = "SKIP" if ok is None else ("PASS" if ok else "FAIL")
            if ok is None:
                total_skip += 1
            elif ok:
                total_pass += 1
            else:
                total_fail += 1
            case_rec["checks"].append({"result": mark, "desc": desc})
            if not args.json:
                print(f"[{mark}] case {case['id']}: {desc}")
        report.append(case_rec)

    if args.json:
        print(json.dumps({"pass": total_pass, "fail": total_fail,
                          "skip": total_skip, "cases": report}, indent=2))
    else:
        print(f"\n{total_pass} passed, {total_fail} failed, {total_skip} skipped")
    return 1 if total_fail else 0


if __name__ == "__main__":
    sys.exit(main())
