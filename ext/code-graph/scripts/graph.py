#!/usr/bin/env python3
"""code-graph extension — provider-agnostic structural-memory engine.

Extracted from core into a bundled extension (docs/extensions.md §9/§11). It is
**self-contained**: it imports no core module (§1). It reads exactly two
documented files as data — its own `config/graph-providers.yaml` (resolved via
`{ext}`) and the project registry `~/.fab7/sdlc/registry.yaml` (the global-memory
infrastructure core keeps for code-graph to consume, §9). All state lives under
the extension's namespaced dirs: `.fab7/sdlc/x/code-graph/` (per project) and
`~/.fab7/sdlc/x/code-graph/` (cross-repo superset), never inside the ext folder
(§4.5), so it coexists with core's still-present `.fab7/sdlc/graph/` until STORY-007.

Two layers, deliberately separated so the graph is a *reference*, not one tool:

  * BUILD is pluggable. `build` picks the first available provider (codegraph,
    scip, ctags, … or the built-in `scan`) and records which one in
    `.fab7/sdlc/x/code-graph/manifest.yaml`. Richer external tools win; none required.

  * QUERY is normalized and portable. `blast-radius` / `disjoint` run against a
    stdlib symbol/reference index the built-in `scan` provider produces, so the
    graph always has blast-radius even with no external CLI installed.

This is what lets G2_SCOPE reason in blast-radius terms — two stories editing
different directories still COLLIDE if one defines a symbol the other calls, and
path prefixes cannot see that.

Usage:
    graph.py detect
    graph.py build [--provider NAME] [--root .] [--global]
    graph.py explore <query> ... [--root .] [--json]
    graph.py workspace
    graph.py blast-radius <path> [<path> ...] [--root .] [--depth 1]
    graph.py disjoint --a p1,p2 --b p3,p4 [--root .]
    graph.py symbols <path> [--root .]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _yaml import load_data  # noqa: E402  (bundled loader; no core import)

EXT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # ext/code-graph/
PROVIDERS_CFG = os.path.join(EXT_ROOT, "config", "graph-providers.yaml")

# Namespaced state dirs (§4.2 table). Project state and the cross-repo superset
# both live under x/code-graph/ so they survive upgrades and never collide with
# core's .fab7/sdlc/graph/ (which STORY-007 will remove).
EXT_NAME = "code-graph"


def global_dir():
    return os.environ.get("FAB7_SDLC_HOME") or os.path.expanduser("~/.fab7/sdlc")


def project_state_dir(root):
    return os.path.join(os.path.abspath(root), ".fab7/sdlc", "x", EXT_NAME)


def global_state_dir():
    return os.path.join(global_dir(), "x", EXT_NAME)


# Only source code belongs in the graph. Skips come from two sources:
#   1. config/graph-providers.yaml `skip_dirs` — predefined BY LANGUAGE, unioned.
#   2. each project's own .gitignore — parsed per root and appended.
# This constant is only the fallback when the config is unreadable.
FALLBACK_SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", "out",
                      ".codegraph", "__pycache__", "target", "bin", "obj",
                      ".venv", "venv", ".tox", "site-packages", "coverage",
                      ".cache", ".fab7/sdlc", ".claude", ".agents"}

_SKIP_CACHE = None


def base_skip_dirs():
    """Union of all language skip lists from config (cached); fallback constant
    when the config is missing or unparsable."""
    global _SKIP_CACHE
    if _SKIP_CACHE is not None:
        return _SKIP_CACHE
    skips = set()
    try:
        cfg = load_data(PROVIDERS_CFG) or {}
        for lang, dirs in (cfg.get("skip_dirs") or {}).items():
            if isinstance(dirs, list):
                skips.update(str(d).strip().strip("/") for d in dirs if d)
    except Exception:  # noqa: BLE001 - unreadable config: use the fallback
        pass
    _SKIP_CACHE = skips or set(FALLBACK_SKIP_DIRS)
    return _SKIP_CACHE


def gitignore_skip_dirs(root):
    """Simple directory names ignored by the project's own .gitignore. Only
    bare-name patterns prune the walk (`dist/`, `/build`, `.next`); wildcards,
    inner-slash paths, and negations are left to the walk (and to codegraph)."""
    path = os.path.join(os.path.abspath(root), ".gitignore")
    out = set()
    if not os.path.isfile(path):
        return out
    try:
        for raw in open(path, encoding="utf-8", errors="ignore"):
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("!"):
                continue
            name = line.strip("/")
            if not name or "/" in name or any(ch in name for ch in "*?[]"):
                continue
            out.add(name)
    except OSError:
        pass
    return out


CODE_EXTS = (".ts", ".tsx", ".js", ".jsx", ".go", ".py", ".rs", ".java", ".kt", ".rb", ".cs")

# Language-agnostic definition signatures -> the defined symbol name.
DEF_PATTERNS = [
    re.compile(r"\bdef\s+([A-Za-z_]\w+)\s*\("),                       # python
    re.compile(r"\bfunc(?:tion)?\s+([A-Za-z_]\w+)\s*\("),            # go / js
    re.compile(r"\bfn\s+([A-Za-z_]\w+)\s*\("),                        # rust
    re.compile(r"\bclass\s+([A-Za-z_]\w+)"),                          # class
    re.compile(r"\b(?:export\s+)?(?:const|let|var)\s+([A-Za-z_]\w+)\s*="),  # js binding
    re.compile(r"\bexport\s+function\s+([A-Za-z_]\w+)"),             # js export fn
]
IDENT_RE = re.compile(r"[A-Za-z_]\w+")
# Symbols too generic to treat as a graph edge (would connect everything).
STOPWORDS = {"if", "for", "in", "return", "const", "let", "var", "func", "function",
             "def", "class", "import", "from", "export", "new", "this", "self",
             "true", "false", "null", "None", "async", "await", "type", "int",
             "string", "bool", "error", "err", "value", "data", "result", "get",
             "set", "add", "list", "map", "fn", "pub", "use"}


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #
def providers():
    cfg = load_data(PROVIDERS_CFG) or {}
    return cfg.get("providers") or []


def _which(binary):
    from shutil import which
    return which(binary) is not None


def detect():
    """Return providers available on this machine, in preference order."""
    out = []
    for p in providers():
        if p.get("detect") is None or _which(p["detect"]):
            out.append(p)
    return out


def preferred_provider(root="."):
    """The engine chosen at setup (or via env), or None for auto-detect.

    Resolution order: env FAB7_SDLC_EXT_CODE_GRAPH_ENGINE (§4.2 env convention),
    project `.fab7/sdlc/x/code-graph/engine`, then global
    `~/.fab7/sdlc/x/code-graph/engine`. The literal `none` disables the graph.
    """
    env = os.environ.get("FAB7_SDLC_EXT_CODE_GRAPH_ENGINE")
    if env:
        return env.strip()
    for path in (os.path.join(project_state_dir(root), "engine"),
                 os.path.join(global_state_dir(), "engine")):
        if os.path.isfile(path):
            try:
                val = open(path, encoding="utf-8").read().strip()
                if val:
                    return val
            except OSError:
                pass
    return None


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- #
# Built-in scan index (the normalized, always-available layer)
# --------------------------------------------------------------------------- #
def _iter_files(root, skips=None):
    if skips is None:
        skips = base_skip_dirs() | gitignore_skip_dirs(root)
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skips]
        for fn in files:
            if fn.endswith(CODE_EXTS) and not fn.endswith((".d.ts", ".min.js")):
                yield os.path.join(dirpath, fn)


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return f.read()
    except OSError:
        return ""


def _extract_defs(text):
    names = set()
    for pat in DEF_PATTERNS:
        for m in pat.findall(text):
            if m not in STOPWORDS and len(m) >= 3:
                names.add(m)
    return names


def build_index_from_roots(roots):
    """Build a normalized index over one or more (prefix, path) roots. Single
    project: prefix="" (repo-relative keys). Cross-repo superset: prefix="<repo>/"
    so keys carry their repo. Returns {defs, file_defs, file_refs}."""
    file_defs = {}
    file_text = {}
    base = base_skip_dirs()
    for prefix, root in roots:
        root = os.path.abspath(root)
        skips = base | gitignore_skip_dirs(root)
        for fp in _iter_files(root, skips):
            rel = prefix + os.path.relpath(fp, root).replace("\\", "/")
            text = _read(fp)
            file_text[rel] = text
            file_defs[rel] = sorted(_extract_defs(text))

    defs = {}
    for rel, names in file_defs.items():
        for n in names:
            defs.setdefault(n, []).append(rel)

    file_refs = {}
    for rel, text in file_text.items():
        idents = set(IDENT_RE.findall(text)) - STOPWORDS
        file_refs[rel] = sorted(s for s in idents if s in defs and rel not in defs[s])
    return {"defs": defs, "file_defs": file_defs, "file_refs": file_refs}


def build_scan_index(root):
    """Single-project normalized index (file keys are repo-relative)."""
    return build_index_from_roots([("", root)])


def _index_path(root):
    return os.path.join(project_state_dir(root), "index.json")


def load_index(root):
    """Load the normalized index, building it on the fly if absent."""
    path = _index_path(root)
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except ValueError:
            pass
    return build_scan_index(root)


# --------------------------------------------------------------------------- #
# Cross-repo superset — built from global memory (registry read as DATA, §9)
# --------------------------------------------------------------------------- #
def _registered_projects():
    """Read the project registry ~/.fab7/sdlc/registry.yaml as data (never by
    importing core's registry.py). Returns the list of project entry dicts."""
    path = os.path.join(global_dir(), "registry.yaml")
    if not os.path.exists(path):
        return []
    try:
        data = load_data(path) or {}
    except Exception:  # noqa: BLE001 - unreadable registry: no repos to span
        return []
    out = (data.get("projects") or []) if isinstance(data, dict) else []
    return [p for p in out if isinstance(p, dict) and p.get("path")]


def global_graph_dir():
    return global_state_dir()


def global_index_path():
    return os.path.join(global_graph_dir(), "index.json")


def workspace_dir():
    """The symlink workspace: ~/.fab7/sdlc/x/code-graph/workspace/<repo> -> real repo.
    Gives an external indexer (codegraph) one tree spanning all registered repos."""
    return os.path.join(global_graph_dir(), "workspace")


def _registered_roots():
    """{unique-name: real-path} for every registered repo that exists on disk."""
    roots = {}
    seen = set()
    for p in _registered_projects():
        path = os.path.abspath(str(p.get("path")))
        if not os.path.isdir(path):
            continue
        name = str(p.get("name") or os.path.basename(path.rstrip("/")))
        base, i = name, 2
        while name in seen:
            name = f"{base}-{i}"; i += 1
        seen.add(name)
        roots[name] = path
    return roots


def assemble_workspace():
    """Symlink every registered repo into the workspace and prune stale links.
    Returns (workspace_path, {name: real_path})."""
    ws = workspace_dir()
    os.makedirs(ws, exist_ok=True)
    wanted = _registered_roots()
    for name, path in wanted.items():
        link = os.path.join(ws, name)
        if os.path.islink(link):
            if os.path.realpath(link) != os.path.realpath(path):
                os.unlink(link)
                os.symlink(path, link)
        elif os.path.exists(link):
            continue  # a real file/dir is in the way — do not clobber
        else:
            os.symlink(path, link)
    for entry in os.listdir(ws):
        full = os.path.join(ws, entry)
        if os.path.islink(full) and entry not in wanted:
            os.unlink(full)  # prune a deregistered repo's link
    return ws, wanted


def _write_workspace_gitignore(ws):
    """Managed .gitignore at the workspace root so codegraph (which honours
    .gitignore during its walk) indexes only source."""
    body = ("# Managed by code-graph extension graph.py — scopes codegraph indexing to source.\n"
            + "".join(f"{d}/\n" for d in sorted(base_skip_dirs() - {".git"})))
    path = os.path.join(ws, ".gitignore")
    cur = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    if cur != body:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)


def build_global_index(run_codegraph=False):
    """Cross-repo superset from global memory. Always builds the portable scan
    index (DB in the global x/code-graph folder, keyed by <repo>/<path>). When
    run_codegraph is set and the CLI is available, also runs codegraph over the
    symlink workspace so its SQLite spans all repos too."""
    ws, wanted = assemble_workspace()
    roots = [(name + "/", path) for name, path in sorted(wanted.items())]
    idx = build_index_from_roots(roots)
    os.makedirs(global_graph_dir(), exist_ok=True)
    with open(global_index_path(), "w", encoding="utf-8") as fh:
        json.dump(idx, fh)

    codegraph_db = "none"
    if run_codegraph:
        cg = next((p for p in providers() if p.get("name") == "codegraph"), None)
        if cg and _which("codegraph") and cg.get("build"):
            _write_workspace_gitignore(ws)
            try:
                subprocess.run(cg["build"].format(root=ws), shell=True, check=True,
                               capture_output=True, text=True, cwd=ws)
                db = os.path.join(ws, cg.get("db", ".codegraph/codegraph.db"))
                codegraph_db = db if os.path.exists(db) else "none"
            except (subprocess.CalledProcessError, OSError):
                codegraph_db = "none"

    manifest = {
        "version": 1,
        "built_at": _now(),
        "repos": [r[0].rstrip("/") for r in roots],
        "files_indexed": len(idx["file_defs"]),
        "symbols_indexed": len(idx["defs"]),
        "workspace": ws,
        "scan_index": global_index_path(),
        "codegraph_db": codegraph_db,
    }
    with open(os.path.join(global_graph_dir(), "manifest.yaml"), "w", encoding="utf-8") as fh:
        for k, v in manifest.items():
            fh.write(f"{k}: {json.dumps(v) if not isinstance(v, str) else v}\n")
    return manifest


def load_global_index(rebuild_if_missing=True):
    path = global_index_path()
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except ValueError:
            pass
    if rebuild_if_missing:
        build_global_index(run_codegraph=False)  # fast scan; never blocks a query
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
    return {"defs": {}, "file_defs": {}, "file_refs": {}}


def explore(query, index):
    """Cross-repo symbol search: rank defined symbols by relevance to the query
    and report where each is defined and how widely it is used (blast radius)."""
    tokens = [t.lower() for t in IDENT_RE.findall(query or "")
              if len(t) >= 3 and t.lower() not in STOPWORDS]
    if not tokens:
        return []
    defs = index.get("defs", {})
    file_refs = index.get("file_refs", {})
    results = []
    for sym, files in defs.items():
        sl = sym.lower()
        score = sum(3 if sl == t else (1 if t in sl else 0) for t in tokens)
        if score == 0:
            continue
        refs = [rel for rel, rs in file_refs.items() if sym in rs]
        results.append({
            "symbol": sym,
            "defined_in": sorted(files),
            "referenced_by": len(refs),
            "sample_refs": sorted(refs)[:5],
            "score": score,
        })
    results.sort(key=lambda r: (-r["score"], -r["referenced_by"], r["symbol"]))
    return results[:20]


# --------------------------------------------------------------------------- #
# Normalized queries
# --------------------------------------------------------------------------- #
def _norm(paths, root):
    """Expand scope entries (dir prefixes or files) to the set of indexed files."""
    idx = load_index(root)
    all_files = set(idx["file_defs"]) | set(idx["file_refs"])
    out = set()
    for p in paths:
        pp = p.replace("\\", "/").lstrip("./").rstrip("/")
        for f in all_files:
            if f == pp or f.startswith(pp + "/"):
                out.add(f)
    return out, idx


def blast_radius(paths, root, depth=1):
    """Files impacted by editing `paths`: the paths plus (transitively, to
    `depth`) every file that references a symbol they define."""
    scope, idx = _norm(paths, root)
    impacted = set(scope)
    frontier = set(scope)
    for _ in range(max(1, depth)):
        changed_syms = set()
        for f in frontier:
            changed_syms.update(idx["file_defs"].get(f, []))
        callers = {rel for rel, refs in idx["file_refs"].items()
                   if any(s in changed_syms for s in refs)}
        new = callers - impacted
        if not new:
            break
        impacted |= new
        frontier = new
    return sorted(impacted)


def disjoint(a_paths, b_paths, root, depth=1):
    """Two write scopes are disjoint only if neither's blast radius touches the
    other's scope (and they don't define the same symbol). Returns
    (is_disjoint, reason)."""
    a_scope, idx = _norm(a_paths, root)
    b_scope, _ = _norm(b_paths, root)
    overlap = a_scope & b_scope
    if overlap:
        return False, f"scopes share files: {sorted(overlap)}"
    a_blast = set(blast_radius(a_paths, root, depth))
    b_blast = set(blast_radius(b_paths, root, depth))
    cross_a = a_blast & b_scope
    if cross_a:
        return False, f"scope A's blast radius reaches scope B: {sorted(cross_a)}"
    cross_b = b_blast & a_scope
    if cross_b:
        return False, f"scope B's blast radius reaches scope A: {sorted(cross_b)}"
    a_syms = {s for f in a_scope for s in idx["file_defs"].get(f, [])}
    b_syms = {s for f in b_scope for s in idx["file_defs"].get(f, [])}
    shared = a_syms & b_syms
    if shared:
        return False, f"scopes define the same symbol(s): {sorted(shared)}"
    return True, "disjoint by blast radius"


# --------------------------------------------------------------------------- #
# Build (pluggable) + manifest
# --------------------------------------------------------------------------- #
def build(root, provider_name=None):
    """Per-project build: the portable scan index ONLY.

    External providers (codegraph, …) never run per-repo — their DB would land
    inside the repo. They run exclusively in `build --global`, over the symlink
    workspace, so the codegraph SQLite lives at
    `~/.fab7/sdlc/x/code-graph/workspace/.codegraph/`. The recorded engine preference
    governs that global build; per-project it only matters as `none` (disabled).
    """
    root = os.path.abspath(root)
    if provider_name is None:
        provider_name = preferred_provider(root)
    if provider_name == "none":
        return {"status": "disabled",
                "note": "code graph disabled by preference (engine = none)"}
    if provider_name and provider_name != "scan":
        note = (f"external provider {provider_name!r} runs at the global level "
                f"(graph.py build --global), never per-repo; building the local scan index")
    else:
        note = None

    graph_dir = project_state_dir(root)
    os.makedirs(graph_dir, exist_ok=True)
    idx = build_scan_index(root)
    with open(_index_path(root), "w", encoding="utf-8") as fh:
        json.dump(idx, fh)

    manifest = {
        "version": 1,
        "provider": "scan",
        "built_at": _now(),
        "status": "fresh",
        "db_path": ".fab7/sdlc/x/code-graph/index.json",
        "root": ".",
        "symbols_indexed": len(idx["defs"]),
        "files_indexed": len(idx["file_defs"]),
        "global_engine": provider_name or "auto",
    }
    if note:
        manifest["note"] = note
    with open(os.path.join(graph_dir, "manifest.yaml"), "w", encoding="utf-8") as fh:
        for k, v in manifest.items():
            fh.write(f"{k}: {json.dumps(v) if not isinstance(v, str) else v}\n")
    return manifest


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("detect", help="list available graph providers")

    b = sub.add_parser("build", help="build the graph via the best available provider")
    b.add_argument("--provider"); b.add_argument("--root", default=".")
    b.add_argument("--global", dest="is_global", action="store_true",
                   help="build the cross-repo superset from global memory (~/.fab7/sdlc/x/code-graph/)")

    ex = sub.add_parser("explore", help="cross-repo symbol search over the global superset")
    ex.add_argument("query", nargs="+")
    ex.add_argument("--root", help="explore one project instead of the global superset")
    ex.add_argument("--json", action="store_true")

    sub.add_parser("workspace", help="symlink registered repos into the global workspace and print its path")

    br = sub.add_parser("blast-radius", help="files impacted by editing the given paths")
    br.add_argument("paths", nargs="+"); br.add_argument("--root", default=".")
    br.add_argument("--depth", type=int, default=1)

    dj = sub.add_parser("disjoint", help="check two write scopes don't collide")
    dj.add_argument("--a", required=True); dj.add_argument("--b", required=True)
    dj.add_argument("--root", default="."); dj.add_argument("--depth", type=int, default=1)

    sy = sub.add_parser("symbols", help="symbols defined under a path")
    sy.add_argument("path"); sy.add_argument("--root", default=".")

    args = ap.parse_args(argv)

    if args.cmd == "detect":
        av = detect()
        print("available providers (preference order): " +
              (", ".join(p["name"] for p in av) or "none"))
        return 0
    if args.cmd == "workspace":
        ws, wanted = assemble_workspace()
        print(ws)
        for name in sorted(wanted):
            print(f"  {name} -> {wanted[name]}")
        return 0
    if args.cmd == "build":
        if getattr(args, "is_global", False):
            info = build_global_index(run_codegraph=True)
            print(json.dumps(info))
            return 0
        info = build(args.root, args.provider)
        print(json.dumps(info))
        return 0 if info.get("status") in ("fresh", "disabled") else 1
    if args.cmd == "explore":
        query = " ".join(args.query)
        index = load_index(args.root) if args.root else load_global_index()
        results = explore(query, index)
        if args.json:
            print(json.dumps(results, indent=2))
        else:
            if not results:
                print("no matching symbols across the indexed repos")
            for r in results:
                print(f"{r['symbol']}  (score {r['score']}, {r['referenced_by']} refs)")
                print(f"    defined in: {', '.join(r['defined_in'])}")
                if r['sample_refs']:
                    print(f"    used by:    {', '.join(r['sample_refs'])}")
        return 0
    if args.cmd == "blast-radius":
        for f in blast_radius(args.paths, args.root, args.depth):
            print(f)
        return 0
    if args.cmd == "disjoint":
        ok, reason = disjoint(args.a.split(","), args.b.split(","), args.root, args.depth)
        print(("DISJOINT: " if ok else "COLLISION: ") + reason)
        return 0 if ok else 1
    if args.cmd == "symbols":
        idx = load_index(args.root)
        scope, _ = _norm([args.path], args.root)
        syms = sorted({s for f in scope for s in idx["file_defs"].get(f, [])})
        for s in syms:
            print(s)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
