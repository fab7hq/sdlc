#!/usr/bin/env python3
"""fab7-sdlc extension scanner + resolver (docs/extensions.md §2/§4/§6/§7/§8).

The single read layer for "which extensions are enabled and what do they
contribute". Every later mechanism (setup runner, gen overlay, event dispatcher)
consults the resolver produced here, so enable/disable is one state change.

Scope (STORY-002): scan the three roots with precedence, apply the enablement
policy (project-root NEVER auto-enables), enforce `requires_core`, materialize
flat-alias grants into `.fab7/sdlc/extensions.yaml`, and expose a resolver with
`{ext}` absolute-path expansion. Setup/teardown and the `/fab7-sdlc:extend` command
are STORY-003; the gen overlay is STORY-004; the dispatcher is STORY-005.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import validate_artifacts as va  # noqa: E402


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRECEDENCE = {"bundled": 1, "user": 2, "project": 3}  # nearer wins


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
def global_dir():
    return os.environ.get("FAB7_SDLC_HOME") or os.path.expanduser("~/.fab7/sdlc")


def core_version():
    try:
        with open(os.path.join(SKILL_ROOT, "VERSION"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return "0.0.0"


def core_command_names():
    """Command names owned by core (never grantable as an extension flat alias)."""
    names = set()
    data = va.load_data(va.REGISTRY) or {}
    for role in (data.get("roles") or {}).values():
        for c in role.get("commands") or []:
            if c.get("command"):
                names.add(c["command"])
    return names


def _find_project_root(start=None):
    cur = os.path.abspath(start or os.getcwd())
    while True:
        if os.path.isdir(os.path.join(cur, ".fab7/sdlc")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return os.path.abspath(start or os.getcwd())
        cur = parent


def default_roots(project_root=None):
    pr = os.path.abspath(project_root or _find_project_root())
    return [
        ("bundled", os.path.join(SKILL_ROOT, "ext")),
        ("user", os.path.join(global_dir(), "ext")),
        ("project", os.path.join(pr, ".fab7/sdlc", "ext")),
    ]


# --------------------------------------------------------------------------- #
# Scan + precedence
# --------------------------------------------------------------------------- #
def scan(roots):
    """Discover extensions across roots; higher-precedence root wins a same name.
    Each result: {name, root_kind, path(abs), manifest, tier, valid, problems}."""
    found = {}
    for kind, root in roots:
        if not os.path.isdir(root):
            continue
        for entry in sorted(os.listdir(root)):
            d = os.path.join(root, entry)
            man = os.path.join(d, "extension.yaml")
            if not os.path.isfile(man):
                continue
            problems = va.validate_one(man, "extension")
            try:
                manifest = va.load_data(man) or {}
            except Exception:  # noqa: BLE001 - unparsable manifest handled as invalid
                manifest = {}
            if not isinstance(manifest, dict):
                manifest = {}
            name = manifest.get("name") or entry
            ext = {
                "name": name, "root_kind": kind, "path": os.path.abspath(d),
                "manifest": manifest, "tier": va._as_int(manifest.get("trust_tier")),
                "valid": not problems, "problems": problems,
            }
            prev = found.get(name)
            if prev is None or PRECEDENCE[kind] >= PRECEDENCE[prev["root_kind"]]:
                found[name] = ext
    return list(found.values())


# --------------------------------------------------------------------------- #
# requires_core compatibility (§8)
# --------------------------------------------------------------------------- #
def _ver_tuple(v):
    parts = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in (parts + ["0", "0", "0"])[:3])


def satisfies(version, rng):
    """Minimal semver-range satisfaction (>=, >, <=, <, =, ^, ~, comma/space)."""
    if not isinstance(rng, str) or not rng.strip():
        return True
    vt = _ver_tuple(version)
    for clause in re.split(r"[,\s]+", rng.strip()):
        if not clause:
            continue
        m = re.match(r"^(>=|<=|>|<|\^|~|=)?\s*(\d+(?:\.\d+){0,2})$", clause)
        if not m:
            return False
        op, ct = m.group(1) or "=", _ver_tuple(m.group(2))
        if op == ">=" and not vt >= ct:
            return False
        if op == ">" and not vt > ct:
            return False
        if op == "<=" and not vt <= ct:
            return False
        if op == "<" and not vt < ct:
            return False
        if op == "=" and not vt == ct:
            return False
        if op == "^":
            ok = (vt[0] == ct[0] and vt >= ct) if ct[0] > 0 else (vt[:2] == ct[:2] and vt >= ct)
            if not ok:
                return False
        if op == "~" and not (vt[:2] == ct[:2] and vt >= ct):
            return False
    return True


# --------------------------------------------------------------------------- #
# Enablement policy (§2 table, §7 security invariant)
# --------------------------------------------------------------------------- #
def _split_env(v):
    return [x for x in re.split(r"[,\s]+", v or "") if x]


def apply_enablement(exts, config=None, env=None):
    # `is None`, not `or`: an explicit empty {} means "no config / neutral env"
    # (used to compute the deterministic committed index), NOT "fall back to the
    # process environment" — otherwise a stray FAB7_SDLC_EXT in the shell would leak.
    config = {} if config is None else config
    env = os.environ if env is None else env
    kill = str(env.get("FAB7_SDLC_EXT", "")).lower() == "off"
    disabled = set(config.get("disabled") or []) | set(_split_env(env.get("FAB7_SDLC_EXT_DISABLE")))
    enabled_cfg = set(config.get("enabled") or [])
    cv = core_version()
    for ext in exts:
        if not ext["valid"]:
            ext["enabled"], ext["reason"] = False, "invalid manifest: " + "; ".join(ext["problems"][:3])
        elif (rc := ext["manifest"].get("requires_core")) and not satisfies(cv, rc):
            ext["enabled"], ext["reason"] = False, f"requires_core {rc!r} not satisfied by core {cv}"
        elif kill:
            ext["enabled"], ext["reason"] = False, "FAB7_SDLC_EXT=off"
        elif ext["name"] in disabled:
            ext["enabled"], ext["reason"] = False, "disabled in config/env"
        elif ext["root_kind"] == "project":
            # SECURITY: project-root extensions never auto-enable (§7 invariant 1).
            if ext["name"] in enabled_cfg:
                ext["enabled"], ext["reason"] = True, "project-root, explicitly enabled"
            else:
                ext["enabled"], ext["reason"] = False, "project-root requires explicit enable (security)"
        else:
            ext["enabled"], ext["reason"] = True, f"{ext['root_kind']}-root default-enabled"
    return exts


# --------------------------------------------------------------------------- #
# Materialized alias grants (§4.3)
# --------------------------------------------------------------------------- #
def resolve_aliases(enabled_exts, config, core_cmds):
    """Return (aliases, contested, denies, changed). Uncontested flat-alias
    requests are granted and recorded; contested ones go to nobody; existing
    grants are sticky; core names are never grantable."""
    aliases = dict(config.get("aliases") or {})
    denies, requests = [], {}
    for ext in enabled_exts:
        for c in (ext["manifest"].get("contributes") or {}).get("commands") or []:
            if not isinstance(c, dict) or c.get("alias") != "flat":
                continue
            flat = c.get("command")
            if not flat:
                continue
            if flat in core_cmds:
                denies.append((flat, ext["name"], "core-owned"))
            elif flat in aliases:
                if aliases[flat] != ext["name"]:
                    denies.append((flat, ext["name"], f"already granted to {aliases[flat]}"))
            else:
                owners = requests.setdefault(flat, [])
                if ext["name"] not in owners:  # dedup: distinct EXTENSIONS, not entries
                    owners.append(ext["name"])
    contested, changed = [], False
    for flat, owners in requests.items():
        if len(owners) == 1:  # exactly one extension wants it -> grant (§4.3)
            aliases[flat] = owners[0]
            changed = True
        else:  # two+ extensions -> nobody, human resolves
            contested.append((flat, sorted(owners)))
    return aliases, contested, denies, changed


# --------------------------------------------------------------------------- #
# Resolver (§4.4)
# --------------------------------------------------------------------------- #
class Resolver:
    def __init__(self, enabled_exts, aliases):
        self._by_name = {e["name"]: e for e in enabled_exts}
        self._aliases = dict(aliases or {})
        self._commands, self._artifact_types = {}, {}
        for e in enabled_exts:
            contributes = e["manifest"].get("contributes") or {}
            for c in contributes.get("commands") or []:
                if isinstance(c, dict) and c.get("command"):
                    self._commands[f"{e['name']}:{c['command']}"] = (e, c)
            for a in contributes.get("artifacts") or []:
                if isinstance(a, dict) and a.get("type"):
                    self._artifact_types[a["type"]] = (e, a)

    def expand(self, ext, template):
        e = ext if isinstance(ext, dict) else self._by_name.get(ext)
        if not e or not isinstance(template, str):
            return template
        return template.replace("{ext}", e["path"])

    def _cmd_result(self, e, c):
        task = self.expand(e, f"{{ext}}/{c['task']}") if c.get("task") else None
        return {"ext": e["name"], "command": c["command"], "persona": c.get("persona"), "task": task}

    def resolve_command(self, name):
        if name in self._commands:  # canonical <ext>:<cmd>
            return self._cmd_result(*self._commands[name])
        if ":" not in name and name in self._aliases:  # granted flat alias
            owner = self._aliases[name]
            for e, c in self._commands.values():
                if e["name"] == owner and c["command"] == name:
                    return self._cmd_result(e, c)
        return None  # core-owned or unknown -> caller falls back to core

    def resolve_artifact_type(self, t):
        if t in self._artifact_types:
            e, a = self._artifact_types[t]
            return {"ext": e["name"], "type": t, "validator": self.expand(e, a.get("validator"))}
        return None

    def commands(self):
        return [self._cmd_result(e, c) for e, c in self._commands.values()]


# --------------------------------------------------------------------------- #
# extensions.yaml (§6)
# --------------------------------------------------------------------------- #
def config_path(project_root=None):
    pr = os.path.abspath(project_root or _find_project_root())
    return os.path.join(pr, ".fab7/sdlc", "extensions.yaml")


def load_config(project_root=None):
    p = config_path(project_root)
    return (va.load_data(p) or {}) if os.path.exists(p) else {}


def save_config(config, project_root=None):
    p = config_path(project_root)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    try:
        import yaml  # preserves unrelated keys faithfully
        with open(p, "w", encoding="utf-8") as fh:
            yaml.safe_dump(config, fh, sort_keys=True, default_flow_style=False)
        return
    except ImportError:
        pass
    _dump_min(config, p)  # fallback: our known keys only


# Chars the mini-parser cannot round-trip (it does not unescape). The built-in
# writer refuses them rather than write YAML that reads back wrong.
_UNWRITABLE = ('"', "\\", "\n", "\r", "\t")


def _emit(key, value, lines, indent=0):
    """Emit one key in the indent-based YAML subset the built-in parser reads
    back correctly: nested map-of-map (config/trust), string lists, and scalars.
    Values the mini-parser cannot round-trip (embedded quotes/backslash/newline,
    or nested lists/objects) raise — lossless-or-loud, never silent corruption.
    (The PyYAML path in save_config handles the full YAML space; this fallback
    covers the config schema's actual value types + simple unknown keys.)"""
    pad = "  " * indent
    if isinstance(value, dict):
        lines.append(f"{pad}{key}:")
        for k, v in value.items():
            _emit(k, v, lines, indent + 1)
    elif isinstance(value, bool):  # before int: bool is an int subclass
        lines.append(f"{pad}{key}: {str(value).lower()}")
    elif isinstance(value, (int, float)):
        lines.append(f"{pad}{key}: {value}")
    elif value is None:
        lines.append(f"{pad}{key}: null")
    elif isinstance(value, list):
        if not value:
            lines.append(f"{pad}{key}: []")
        else:
            lines.append(f"{pad}{key}:")
            for item in value:
                if not isinstance(item, str) or any(c in item for c in _UNWRITABLE):
                    raise ValueError(f"extensions.yaml: value under {key!r} needs PyYAML to "
                                     f"serialize losslessly (install PyYAML)")
                lines.append(f'{pad}  - "{item}"')
    elif isinstance(value, str):
        if any(c in value for c in _UNWRITABLE):
            raise ValueError(f"extensions.yaml: value {value!r} under {key!r} needs PyYAML to "
                             f"serialize losslessly (install PyYAML)")
        lines.append(f'{pad}{key}: "{value}"')
    else:
        raise ValueError(f"extensions.yaml: unsupported value type for {key!r} without PyYAML")


def _dump_min(config, path):
    # Built-in writer (no PyYAML). Build all lines first so an unwritable value
    # raises BEFORE the file is touched (no partial write). Lossless for the
    # config schema + simple unknown keys; raises for anything needing PyYAML.
    lines = []
    for k, v in config.items():
        _emit(k, v, lines)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


# --------------------------------------------------------------------------- #
# Top-level: scan -> enable -> aliases -> resolver
# --------------------------------------------------------------------------- #
def load(project_root=None, roots=None, persist=True, env=None):
    pr = os.path.abspath(project_root or _find_project_root())
    roots = roots or default_roots(pr)
    config = load_config(pr)
    exts = apply_enablement(scan(roots), config, env)
    enabled = [e for e in exts if e["enabled"]]
    aliases, contested, denies, changed = resolve_aliases(enabled, config, core_command_names())
    if persist and changed:
        config.setdefault("version", 1)
        config["aliases"] = aliases
        save_config(config, pr)
    report = {"all": exts, "enabled": enabled, "aliases": aliases,
              "contested": contested, "denies": denies}
    return Resolver(enabled, aliases), report


# --------------------------------------------------------------------------- #
# Setup / teardown + enable / disable (§5.1, §6, §7)
# --------------------------------------------------------------------------- #
def find_extension(name, project_root=None, roots=None):
    """The precedence-resolved extension by name (enabled or not), or None."""
    pr = os.path.abspath(project_root or _find_project_root())
    for e in scan(roots or default_roots(pr)):
        if e["name"] == name:
            return e
    return None


def _answers(ext, given):
    """Merge given answers with each setup question's default."""
    m = dict(given or {})
    for q in ((ext["manifest"].get("setup") or {}).get("questions") or []):
        if isinstance(q, dict) and q.get("id") and q["id"] not in m and "default" in q:
            m[q["id"]] = q["default"]
    return m


def _expand(ext, template, answers):
    """Single-pass token substitution into a setup command. Every substituted
    value ({ext} and each answer) is shell-quoted, so an answer is inert DATA in
    the shell — no injection, no breakage on spaces/`$`/`;`. Single pass means a
    value containing another `{token}` is never re-expanded. Unknown tokens are
    left literal."""
    tokens = {"ext": shlex.quote(ext["path"])}
    for k, v in answers.items():
        tokens[k] = shlex.quote(str(v))
    return re.sub(r"\{([A-Za-z0-9_]+)\}", lambda m: tokens.get(m.group(1), m.group(0)), template)


def _run_phase(ext, phase, answers=None, project_root=None, dry_run=False):
    cmds = ((ext["manifest"].get("setup") or {}).get(phase)) or []
    ans = _answers(ext, answers)
    results = []
    for c in cmds:
        cmd = _expand(ext, c, ans)
        if dry_run:
            results.append({"cmd": cmd, "returncode": None})
            continue
        p = subprocess.run(cmd, shell=True, cwd=project_root, capture_output=True, text=True)
        results.append({"cmd": cmd, "returncode": p.returncode, "stderr": p.stderr[:500]})
        if p.returncode != 0:
            break  # stop on first failure; caller rolls back
    return results


def run_setup(ext, answers=None, project_root=None, dry_run=False):
    return _run_phase(ext, "run", answers, project_root, dry_run)


def run_teardown(ext, project_root=None, dry_run=False):
    return _run_phase(ext, "teardown", None, project_root, dry_run)


def _record_trust(config, name, decided_by):
    config.setdefault("trust", {})[name] = {
        "decided_by": decided_by or "unknown", "decided_at": _now()}


# --------------------------------------------------------------------------- #
# Local trust store (§7 invariant 1) — the AUTHORITATIVE record for running a
# project-root extension's tier-2 code.
#
# The project `.fab7/sdlc/extensions.yaml` `trust:` block is human-visible
# provenance, but it is *project state that may be committed* — so a cloned repo
# could ship a fabricated trust record and turn `enabled:` into drive-by code
# execution. The dispatcher therefore trusts ONLY this store, which lives under
# the user's global dir (never committed) and is keyed by the absolute project
# path, so it cannot travel with a repo.
# --------------------------------------------------------------------------- #
def local_trust_path():
    return os.path.join(global_dir(), "trust.json")


def _read_local_trust_all():
    p = local_trust_path()
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - a corrupt store means "nothing trusted", never a crash
        return {}


def load_local_trust(project_root=None):
    """Locally-recorded trust decisions for this project: {name: {decided_by, decided_at}}."""
    pr = os.path.abspath(project_root or _find_project_root())
    entry = _read_local_trust_all().get(pr) or {}
    return entry if isinstance(entry, dict) else {}


def record_local_trust(project_root, name, decided_by):
    """Record — in the non-committed global store — that a human authorized this
    project-root extension to run its tier-2 code. Atomic (write-temp + rename)."""
    pr = os.path.abspath(project_root or _find_project_root())
    p = local_trust_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    data = _read_local_trust_all()
    data.setdefault(pr, {})[name] = {
        "decided_by": decided_by or "unknown", "decided_at": _now()}
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
    os.replace(tmp, p)


def enable(name, project_root=None, decided_by=None, answers=None, roots=None):
    """Enable an extension. Trust is required (never inferred) for a tier >= 1
    non-bundled extension. Setup runs FIRST; the enablement is persisted only if
    setup fully succeeds, and a failed setup is torn down — so the ledger never
    records a half-enabled extension. Returns (ext, setup_results)."""
    pr = os.path.abspath(project_root or _find_project_root())
    ext = find_extension(name, pr, roots)
    if ext is None:
        raise ValueError(f"extension not found: {name}")
    if not ext["valid"]:
        raise ValueError(f"extension {name} has an invalid manifest: {'; '.join(ext['problems'][:3])}")
    # Trust: bundled = trusted at skill install; user = trusted by presence
    # (Scout recorded it in ~/.fab7/sdlc/ext at install); PROJECT-root tier>=1 is the
    # case that needs an explicit, recorded decider here (§7, tasks/extend.md).
    needs_decider = ext["root_kind"] == "project" and (ext["tier"] or 0) >= 1
    if needs_decider and not decided_by:
        raise ValueError(f"{name} is a project-root tier-{ext['tier']} extension — enabling "
                         f"requires a named human decider (trust is a human gate; never inferred)")

    results = run_setup(ext, answers, pr)
    if any(r.get("returncode") not in (0, None) for r in results):
        run_teardown(ext, pr)  # best-effort rollback; do NOT persist enablement
        return ext, results

    config = load_config(pr)
    config.setdefault("version", 1)
    config["disabled"] = [d for d in (config.get("disabled") or []) if d != name]
    if ext["root_kind"] == "project" and name not in (config.get("enabled") or []):
        config.setdefault("enabled", []).append(name)
    if needs_decider:
        _record_trust(config, name, decided_by)      # human-visible provenance (may be committed)
        record_local_trust(pr, name, decided_by)     # AUTHORITATIVE, non-committed (dispatcher reads this)
    save_config(config, pr)
    return ext, results


def disable(name, project_root=None, roots=None):
    """Run teardown (reverse setup), then mark disabled. Returns teardown results."""
    pr = os.path.abspath(project_root or _find_project_root())
    ext = find_extension(name, pr, roots)
    teardown = run_teardown(ext, pr) if ext else []
    config = load_config(pr)
    config.setdefault("version", 1)
    if name not in (config.get("disabled") or []):
        config.setdefault("disabled", []).append(name)
    config["enabled"] = [e for e in (config.get("enabled") or []) if e != name]
    save_config(config, pr)
    return teardown


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", help="project root (default: nearest .fab7/sdlc upward)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan", help="scan roots and report enabled/disabled with reasons")
    sub.add_parser("list", help="list enabled extensions")
    rz = sub.add_parser("resolve", help="resolve a command or artifact type")
    rz.add_argument("kind", choices=["command", "artifact-type"])
    rz.add_argument("name")
    en = sub.add_parser("enable", help="enable an extension and run its setup")
    en.add_argument("name"); en.add_argument("--by", help="human recording the trust decision")
    en.add_argument("--set", action="append", metavar="k=v", help="answer a setup question (repeatable)")
    di = sub.add_parser("disable", help="run an extension's teardown and disable it")
    di.add_argument("name")
    stp = sub.add_parser("status", help="show status of one or all extensions")
    stp.add_argument("name", nargs="?")
    args = ap.parse_args(argv)

    # Diagnostic CLI is read-only; materialization happens in the lifecycle
    # (programmatic load(persist=True)), never as a side effect of reporting.
    resolver, report = load(args.root, persist=False)
    if args.cmd == "scan":
        for e in report["all"]:
            mark = "on " if e["enabled"] else "off"
            print(f"  [{mark}] {e['name']:20} ({e['root_kind']}) — {e['reason']}")
        for flat, names in report["contested"]:
            print(f"  alias '{flat}' contested ({', '.join(names)}) — assign it in "
                  f".fab7/sdlc/extensions.yaml aliases:", file=sys.stderr)
        for flat, name, why in report["denies"]:
            print(f"  alias '{flat}' denied to {name} ({why})", file=sys.stderr)
        return 0
    if args.cmd == "list":
        for e in report["enabled"]:
            print(f"{e['name']}\t{e['root_kind']}\t{e['path']}")
        return 0
    if args.cmd == "resolve":
        r = (resolver.resolve_command(args.name) if args.kind == "command"
             else resolver.resolve_artifact_type(args.name))
        if r is None:
            print(f"no extension resolves {args.kind} {args.name!r} (core-owned or unknown)", file=sys.stderr)
            return 1
        print(json.dumps(r))
        return 0
    if args.cmd == "enable":
        answers = dict(kv.split("=", 1) for kv in (args.set or []) if "=" in kv)
        try:
            ext_obj, results = enable(args.name, args.root, args.by, answers)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        ok = all(r.get("returncode") in (0, None) for r in results)
        if ok:
            print(f"enabled {args.name} ({ext_obj['root_kind']}); setup steps: {len(results)}")
        else:
            print(f"setup FAILED for {args.name} — NOT enabled (rolled back); see stderr")
            for r in results:
                if r.get("returncode") not in (0, None):
                    print(f"  FAILED: {r['cmd']}\n  {r.get('stderr','')}", file=sys.stderr)
        return 0 if ok else 1
    if args.cmd == "disable":
        run = disable(args.name, args.root)
        print(f"disabled {args.name}; teardown steps: {len(run)}")
        return 0
    if args.cmd == "status":
        rows = [e for e in report["all"] if (args.name is None or e["name"] == args.name)]
        if not rows:
            print(f"no such extension: {args.name}", file=sys.stderr)
            return 1
        for e in rows:
            print(f"{e['name']}: {'enabled' if e['enabled'] else 'disabled'} "
                  f"({e['root_kind']}, tier {e['tier']}) — {e['reason']}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
