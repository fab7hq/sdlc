#!/usr/bin/env python3
"""skills-discover engine — the find-skills discovery-provider binding.

Binds the find-skills marketplace (the `npx skills` CLI + the skills.sh
leaderboard) as fab7-sdlc's default skill-discovery provider. Core keeps the
governance — the `G_SKILLS_TRUST` gate, the skills manifest, and decoration
attachment (docs/extensions.md §9 bootstrap rule: the machinery that vets
extensions cannot itself live in one). This engine only SEARCHES a marketplace
and INSTALLS an already-human-approved skill; it never writes the manifest, never
gates, never installs without an explicit request from `decorate-roles`.

Microkernel rule (§1): imports no core module. Reads its own provider defaults
from `{ext}/config/find-skills.yaml` via the self-contained `_yaml` loader, and
its state (if any) would live under `.fab7/sdlc/x/skills-discover/` — never inside
the extension folder (§4.5).

    find_skills.py search "<query>" [--owner O]   # npx skills find + quality filter
    find_skills.py install <owner/repo@skill>      # npx skills add (post-approval)
    find_skills.py defaults                         # print resolved provider defaults
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _yaml  # noqa: E402  (self-contained loader; NOT a core import)

EXT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # ext/skills-discover
CONFIG = os.path.join(EXT_ROOT, "config", "find-skills.yaml")

_FALLBACK = {
    "marketplace": "find-skills",
    "leaderboard_url": "https://skills.sh/",
    "search_cmd": "npx skills find",
    "install_cmd": "npx skills add",
    "quality_bar": {"install_count_min": 1000, "stars_min": 100},
    "owner_allowlist": ["vercel-labs", "anthropics", "anthropic", "microsoft"],
}


def _as_int(value):
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def defaults():
    """Resolve provider defaults from config/find-skills.yaml, falling back to the
    built-in constants so the engine never hard-depends on the config file. Env
    vars FAB7_SDLC_EXT_SKILLS_DISCOVER_{INSTALL_MIN,STARS_MIN} override the bar."""
    data = {}
    try:
        data = _yaml.load_data(CONFIG) or {}
    except OSError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    bar = dict(_FALLBACK["quality_bar"])
    cfg_bar = data.get("quality_bar") if isinstance(data.get("quality_bar"), dict) else {}
    for k in ("install_count_min", "stars_min"):
        v = _as_int(cfg_bar.get(k))
        if v is not None:
            bar[k] = v
    env_min = _as_int(os.environ.get("FAB7_SDLC_EXT_SKILLS_DISCOVER_INSTALL_MIN"))
    if env_min is not None:
        bar["install_count_min"] = env_min
    env_stars = _as_int(os.environ.get("FAB7_SDLC_EXT_SKILLS_DISCOVER_STARS_MIN"))
    if env_stars is not None:
        bar["stars_min"] = env_stars
    owners = data.get("owner_allowlist")
    if not isinstance(owners, list) or not owners:
        owners = list(_FALLBACK["owner_allowlist"])
    return {
        "marketplace": data.get("marketplace") or _FALLBACK["marketplace"],
        "leaderboard_url": data.get("leaderboard_url") or _FALLBACK["leaderboard_url"],
        "search_cmd": data.get("search_cmd") or _FALLBACK["search_cmd"],
        "install_cmd": data.get("install_cmd") or _FALLBACK["install_cmd"],
        "quality_bar": bar,
        "owner_allowlist": [str(o) for o in owners],
    }


def _owner_of(candidate):
    """The source owner: explicit `owner`, else the prefix of `source` (owner/repo@skill)."""
    if candidate.get("owner"):
        return str(candidate["owner"])
    source = str(candidate.get("source") or "")
    return source.split("/", 1)[0] if "/" in source else ""


def quality_filter(candidates, cfg=None):
    """The provider's deterministic pre-screen (AC2 quality-bar constants). Pure:
    partitions candidates into (kept, rejected) where each rejection carries a
    reason. This is the PROVIDER's default bar; core re-checks the enforced bar
    (config/policy.yaml) at G_SKILLS_TRUST — passing here only makes a candidate
    eligible to be PROPOSED, never trusted."""
    cfg = cfg or defaults()
    install_min = cfg["quality_bar"]["install_count_min"]
    stars_min = cfg["quality_bar"]["stars_min"]
    allowlist = set(cfg["owner_allowlist"])
    kept, rejected = [], []
    for c in candidates or []:
        reasons = []
        ic = _as_int(c.get("install_count"))
        if ic is None or ic < install_min:
            reasons.append(f"install_count {c.get('install_count')!r} < {install_min}")
        owner = _owner_of(c)
        if owner not in allowlist:
            reasons.append(f"owner {owner!r} not on allowlist")
        stars = _as_int(c.get("stars"))
        if stars is not None and stars < stars_min:
            reasons.append(f"stars {stars} < {stars_min}")
        if reasons:
            rejected.append({**c, "rejected_reason": "; ".join(reasons)})
        else:
            kept.append(c)
    return kept, rejected


def rank(candidates, cfg=None):
    """Order survivors for the human shortlist: allowlisted owner first, then
    install_count desc, then stars desc (the precedence rank-skills documents)."""
    cfg = cfg or defaults()
    allowlist = set(cfg["owner_allowlist"])

    def key(c):
        return (
            0 if _owner_of(c) in allowlist else 1,
            -(_as_int(c.get("install_count")) or 0),
            -(_as_int(c.get("stars")) or 0),
        )

    return sorted(candidates or [], key=key)


# --------------------------------------------------------------------------- #
# The binding proper — shells out to the find-skills CLI. Not unit-tested
# offline (it needs the network + npx); kept thin and defensive.
# --------------------------------------------------------------------------- #
def _run(cmd_str, extra_args):
    argv = shlex.split(cmd_str) + list(extra_args)
    return subprocess.run(argv, capture_output=True, text=True)


def _parse_candidates(stdout):
    """Best-effort parse of `npx skills find` output into candidate dicts. Accepts
    a JSON array, JSON-lines, or falls back to an empty list — the provider CLI's
    exact shape is its own; we only need owner/source/install_count/stars."""
    text = (stdout or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("results") or data.get("skills") or []
        return [c for c in data if isinstance(c, dict)]
    except json.JSONDecodeError:
        pass
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except json.JSONDecodeError:
            continue
    return out


def search(query, owner=None, cfg=None):
    """Run the find-skills search and pre-screen it. Returns
    {kept, rejected, provider}. Requires `npx`/network — call from the
    find-skills command, not from a hermetic test."""
    cfg = cfg or defaults()
    extra = [query] + (["--owner", owner] if owner else [])
    proc = _run(cfg["search_cmd"], extra)
    if proc.returncode != 0:
        return {"kept": [], "rejected": [], "provider": cfg["marketplace"],
                "error": (proc.stderr or "search failed").strip()[:500]}
    candidates = _parse_candidates(proc.stdout)
    kept, rejected = quality_filter(candidates, cfg)
    return {"kept": rank(kept, cfg), "rejected": rejected, "provider": cfg["marketplace"]}


def install(ref, cfg=None):
    """Run the find-skills install for one already-approved skill (§9: install
    only after a recorded G_SKILLS_TRUST decision; decorate-roles enforces that,
    this only executes it). Returns {ref, returncode, stderr}."""
    cfg = cfg or defaults()
    proc = _run(cfg["install_cmd"], [ref])
    return {"ref": ref, "returncode": proc.returncode, "stderr": (proc.stderr or "").strip()[:500]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search", help="find-skills search + provider quality pre-screen")
    s.add_argument("query")
    s.add_argument("--owner", help="restrict to one source owner")
    i = sub.add_parser("install", help="install one human-approved skill (npx skills add)")
    i.add_argument("ref", help="owner/repo@skill")
    sub.add_parser("defaults", help="print the resolved provider defaults (JSON)")
    args = ap.parse_args(argv)

    if args.cmd == "defaults":
        print(json.dumps(defaults(), indent=2, sort_keys=True))
        return 0
    if args.cmd == "search":
        result = search(args.query, args.owner)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1 if result.get("error") else 0
    if args.cmd == "install":
        result = install(args.ref)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["returncode"] == 0 else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
