#!/usr/bin/env python3
"""fab7-sdlc global memory — the registry of projects that use the skill.

Global memory lives in one place per machine/user: `~/.fab7/sdlc/` (override with
$FAB7_SDLC_HOME). When a project installs fab7-sdlc, install.sh registers it here,
so cross-repo tooling — anything that reasons over more than the current repo —
can discover which repos the user has opted in and where they live. Extensions
keep their own cross-repo state under `~/.fab7/sdlc/x/<name>/`. Uninstall
deregisters.

Registry file (`~/.fab7/sdlc/registry.yaml`), written in the simple block style the
built-in parser also reads:

    version: 1
    projects:
      - name: "fab7-sdlc"
        path: "/abs/path/fab7-sdlc"
        targets: "claude"
        registered_at: "2026-07-03T00:00:00Z"

Usage:
    registry.py register --path /repo [--name X] [--target claude]
    registry.py deregister --path /repo
    registry.py list [--paths]
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate_artifacts import load_data  # noqa: E402


def global_dir():
    return os.environ.get("FAB7_SDLC_HOME") or os.path.expanduser("~/.fab7/sdlc")


def registry_path():
    return os.path.join(global_dir(), "registry.yaml")


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def projects():
    """Return the list of registered project entries (dicts)."""
    path = registry_path()
    if not os.path.exists(path):
        return []
    data = load_data(path) or {}
    out = data.get("projects") or []
    return [p for p in out if isinstance(p, dict) and p.get("path")]


def _write(entries):
    os.makedirs(global_dir(), exist_ok=True)
    lines = ["version: 1", "projects:"]
    if not entries:
        lines[-1] = "projects: []"
    for e in entries:
        lines.append(f'  - name: "{e.get("name","")}"')
        lines.append(f'    path: "{e.get("path","")}"')
        lines.append(f'    targets: "{e.get("targets","")}"')
        lines.append(f'    registered_at: "{e.get("registered_at","")}"')
    with open(registry_path(), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def register(path, name=None, targets=None):
    """Idempotently add/update a project by absolute path."""
    ap = os.path.abspath(path)
    name = name or os.path.basename(ap.rstrip("/"))
    targets = targets or ""
    entries = [p for p in projects() if os.path.abspath(str(p.get("path"))) != ap]
    entries.append({"name": name, "path": ap, "targets": targets, "registered_at": _now()})
    entries.sort(key=lambda e: str(e.get("name")))
    _write(entries)
    return ap


def deregister(path):
    ap = os.path.abspath(path)
    before = projects()
    entries = [p for p in before if os.path.abspath(str(p.get("path"))) != ap]
    _write(entries)
    return len(before) - len(entries)


def existing_project_paths():
    """Registered paths that still exist on disk (stale entries are skipped)."""
    return [os.path.abspath(str(p["path"])) for p in projects()
            if os.path.isdir(str(p["path"]))]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("register")
    r.add_argument("--path", required=True)
    r.add_argument("--name")
    r.add_argument("--target", action="append", help="repeatable (claude, agents)")
    d = sub.add_parser("deregister"); d.add_argument("--path", required=True)
    ls = sub.add_parser("list"); ls.add_argument("--paths", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "register":
        p = register(args.path, args.name, ",".join(args.target or []))
        print(f"registered {p} in {registry_path()}")
        return 0
    if args.cmd == "deregister":
        n = deregister(args.path)
        print(f"deregistered {n} entry from {registry_path()}")
        return 0
    if args.cmd == "list":
        for e in projects():
            print(e["path"] if args.paths else f'{e.get("name")}\t{e.get("path")}\t{e.get("targets")}')
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
