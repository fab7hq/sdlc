#!/usr/bin/env python3
"""code-graph extension setup / teardown (docs/extensions.md §5.1).

Runs when the extension is ENABLED, not at core install. It records the chosen
engine into the extension's project state dir so `graph.py` resolves it later.
Teardown (`--remove`) reverses EXACTLY what setup wrote — the engine file and,
if it is then empty, the project state dir — leaving no residue.

Legacy adoption (STORY-007 / §10.5 "migration visibility"): before STORY-007 the
code graph lived in core, so an existing install carries core-era state — a
provider preference in `.fab7/sdlc/graph.provider` (or `~/.fab7/sdlc/graph.provider`)
and a built index under `.fab7/sdlc/graph/` / `~/.fab7/sdlc/graph/`. On enable this
setup ADOPTS that state into the extension's namespaced dirs so the extraction
is invisible: the legacy provider becomes the recorded engine (on first enable
only, so an explicit re-enable is still honored), and the legacy state dirs move
to `.fab7/sdlc/x/code-graph/` / `~/.fab7/sdlc/x/code-graph/` — non-destructively (never
clobbering the extension's own newer state) and fail-open (a migration error
never blocks enable). Adoption is one-way: teardown reverses only setup's own
engine write and never restores or destroys adopted user data (STORY-006
precedent — a disable must not delete a built index).

State is written under `.fab7/sdlc/x/code-graph/` relative to the current working
directory, which the enable runner sets to the project root (§5.1). Nothing is
ever written inside the extension folder (§4.5 rule 2).

    setup.py --engine <scan|codegraph|none|...>   # setup (adopts legacy state)
    setup.py --remove                              # teardown
"""
from __future__ import annotations

import argparse
import os
import sys

STATE_DIR = os.path.join(".fab7/sdlc", "x", "code-graph")
ENGINE_FILE = os.path.join(STATE_DIR, "engine")


def global_dir():
    # Mirror graph.py's resolution so adoption targets the same global root.
    return os.environ.get("FAB7_SDLC_HOME") or os.path.expanduser("~/.fab7/sdlc")


def global_state_dir():
    return os.path.join(global_dir(), "x", "code-graph")


# Legacy (pre-extraction, core-era) locations this extension supersedes.
LEGACY_PROJECT_PROVIDER = os.path.join(".fab7/sdlc", "graph.provider")
LEGACY_PROJECT_STATE = os.path.join(".fab7/sdlc", "graph")


def legacy_global_provider():
    return os.path.join(global_dir(), "graph.provider")


def legacy_global_state():
    return os.path.join(global_dir(), "graph")


def _read_provider(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def _adopt_dir(src, dst):
    """Move legacy state `src` into the extension's dir `dst`, non-destructively:
    a whole-dir rename when `dst` is absent, else fill only the names `dst` lacks
    (the extension's own newer state always wins). Best-effort; never raises."""
    if not os.path.isdir(src):
        return False
    try:
        if not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.rename(src, dst)
            return True
        moved = False
        for name in os.listdir(src):
            s, d = os.path.join(src, name), os.path.join(dst, name)
            if not os.path.exists(d):
                os.rename(s, d)
                moved = True
        if not os.listdir(src):
            os.rmdir(src)
        return moved
    except OSError:
        return False


def adopt_legacy():
    """Adopt a pre-extraction core install's state so extraction is invisible
    (§10.5). Returns the adopted provider name (or None). Idempotent and
    fail-open — a failure here must never block enable."""
    provider = _read_provider(LEGACY_PROJECT_PROVIDER) or _read_provider(legacy_global_provider())
    _adopt_dir(LEGACY_PROJECT_STATE, STATE_DIR)
    _adopt_dir(legacy_global_state(), global_state_dir())
    # Retire the legacy provider files — the extension owns the preference now.
    for p in (LEGACY_PROJECT_PROVIDER, legacy_global_provider()):
        try:
            if os.path.isfile(p):
                os.remove(p)
        except OSError:
            pass
    return provider


def do_setup(engine):
    # Adopt legacy state first (extraction invisible, §10.5). Only on a first
    # enable (no engine recorded yet) does a legacy provider win over the passed
    # default; an explicit re-enable with a chosen engine is honored.
    first_enable = not os.path.isfile(ENGINE_FILE)
    adopted = adopt_legacy()
    effective = (engine or "scan").strip()
    if first_enable and adopted:
        effective = adopted
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(ENGINE_FILE, "w", encoding="utf-8") as fh:
        fh.write(effective + "\n")
    msg = f"code-graph: engine recorded ({effective}) at {ENGINE_FILE}"
    if adopted:
        msg += f" [adopted legacy provider '{adopted}']"
    print(msg)
    return 0


def do_teardown():
    if os.path.isfile(ENGINE_FILE):
        os.remove(ENGINE_FILE)
    # Remove the state dir only if setup's file was the sole occupant, so a user's
    # built (or adopted) index is never destroyed by a disable.
    if os.path.isdir(STATE_DIR) and not os.listdir(STATE_DIR):
        os.rmdir(STATE_DIR)
        parent = os.path.dirname(STATE_DIR)  # .fab7/sdlc/x
        if os.path.isdir(parent) and not os.listdir(parent):
            os.rmdir(parent)
    print("code-graph: engine preference removed (teardown complete)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--engine", help="graph engine to record (scan, codegraph, none, …)")
    ap.add_argument("--remove", action="store_true", help="teardown: reverse setup")
    args = ap.parse_args(argv)
    if args.remove:
        return do_teardown()
    return do_setup(args.engine)


if __name__ == "__main__":
    sys.exit(main())
