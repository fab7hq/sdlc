#!/usr/bin/env python3
"""fab7-sdlc eval harness — turns evals/evals.json from prose into regressions.

Each case may carry a `checks` array. Check types:
  artifact_exists   {path}                     - glob under the base tree
  artifact_valid    {path, artifact_type}      - runs validate_artifacts.py
  output_matches    {pattern}                  - regex over the agent's final msg
  output_not_matches{pattern}
  event_recorded    {event, gate?, result?}    - matches a line in events.jsonl
  index_budget      {path}                     - the extensions index at <path>
    obeys the §5.4 context budget: every row within INDEX_LINE_CAP, total within
    rows×cap, and every extension distinguishable (unique name + surviving
    invocation) — the deterministic property routing depends on (STORY-028).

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
import extensions as ext  # noqa: E402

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
    if ctype == "index_budget":
        return _check_index_budget(os.path.join(base, check["path"]))
    return (False, f"unknown check type: {ctype}")


# --------------------------------------------------------------------------- #
# STORY-028 — the deterministic context-budget signal. Routing over a roster can
# only stay correct if the index (a) keeps every line within the declared cap
# and (b) leaves every extension distinguishable — a unique name and a surviving
# invocation. Live LLM route-classification is a --mode live concern; this
# static check pins the two properties that classification depends on, so a cap
# or truncation regression fails CI instead of silently eating routing identity.
# --------------------------------------------------------------------------- #
def _check_index_budget(path):
    if not os.path.isfile(path):
        return (False, f"index_budget {os.path.basename(path)} (file not found)")
    lines = open(path, encoding="utf-8").read().splitlines()
    cap = ext.INDEX_LINE_CAP
    rows = [ln for ln in lines if ln.startswith("|")]
    # Drop the header row and the |---| separator; what remains is one row/ext.
    content = [ln for ln in rows
               if not ln.startswith("| Extension ") and set(ln) - set("|- ")]
    over = [ln for ln in content if len(ln) > cap]
    names, no_invocation = [], []
    for ln in content:
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        m = re.search(r"`([^`]+)`", cells[0] if cells else "")
        names.append(m.group(1) if m else ln)
        if len(cells) < 2 or not re.search(r"`/fab7-sdlc:[^`]+`", cells[1]):
            no_invocation.append(names[-1])
    n = len(content)
    total = sum(len(ln) for ln in content)
    budget = n * cap
    dupes = sorted({x for x in names if names.count(x) > 1})
    max_line = max((len(ln) for ln in content), default=0)
    problems = []
    if over:
        problems.append(f"{len(over)} row(s) over cap {cap} (max {max_line})")
    if total > budget:
        problems.append(f"total {total} > budget {budget}")
    if dupes:
        problems.append(f"ambiguous names: {', '.join(dupes)}")
    if no_invocation:
        problems.append(f"no invocation survived: {', '.join(no_invocation)}")
    desc = (f"index_budget {os.path.basename(path)}: {n} exts, "
            f"max_line {max_line}/{cap}, total {total}/{budget}, "
            f"distinguishable {n - len(dupes) - len(no_invocation)}/{n}")
    return (not problems, desc + ("" if not problems else f" — {'; '.join(problems)}"))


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
