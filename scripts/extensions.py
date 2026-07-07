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
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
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
# Degraded detection (docs/architecture.md §7 `extension:*`, STORY-015 / FR-5) —
# an enabled extension whose declared `requires_tools` binary is absent from PATH
# is `degraded`: a FIRST-CLASS state, the difference between "extension broke the
# run" and "run continued at the core floor, visibly". Detection is an OFFLINE
# PATH lookup (shutil.which — no exec, no network), cheap enough to run at every
# scan and at G0_PRECHECK staleness checks.
#
# The current manifest vocabulary does NOT map a tool to the specific
# contributions that need it, so per-contribution degradation (AC4) is not
# distinguishable — the WHOLE extension degrades when any declared binary is
# missing, `optional` or not. `optional` is SURFACED (so a human sees the missing
# tool was optional) but does not change the outcome under today's schema;
# distinguishing it needs a new manifest key and is a docs/extensions.md §3
# change needing sign-off (STORY-015 stop condition -> FOLLOWUP-EXT-10), not an
# invented key here. Degradation is fail-open for slots/evidence (they read
# empty) and skip-with-log for strengthening (a check that cannot run is never a
# silent pass); it never blocks the run by itself.
# --------------------------------------------------------------------------- #
def _which(bin_name, env=None):
    """PATH lookup for a binary, honoring an explicit env's PATH (so a test can
    inject a fake/empty PATH). Offline; no execution. An explicit env WITHOUT a
    `PATH` key resolves to "" (nothing found -> degraded), never a silent fallback
    to the real process PATH — masking degradation is the dangerous direction."""
    env = os.environ if env is None else env
    return shutil.which(bin_name, path=env.get("PATH", ""))


def _scoped_contributions(t):
    """The decoration-target addresses a `requires_tools` entry scopes to (§3,
    FOLLOWUP-EXT-10), or None when the entry is UNSCOPED (no `contributions` key,
    or a malformed / empty one). A scoped entry degrades only those targets; an
    unscoped entry degrades the whole extension. Malformed/empty scoping falls back
    to unscoped — the conservative direction (degrade more, never mask a gap)."""
    c = t.get("contributions")
    if not isinstance(c, list):
        return None
    addrs = [a for a in c if isinstance(a, str) and a]
    return addrs or None


def missing_tools(ext, env=None):
    """The `requires_tools` entries of `ext` whose binary is absent from PATH —
    each {bin, install_url, optional[, contributions]}. Offline (PATH lookup
    only). A malformed `requires_tools` (not a list / a non-dict entry / no `bin`)
    contributes nothing, so detection never crashes on a fat-fingered manifest.
    An entry carrying a valid `contributions` list is PER-CONTRIBUTION scoped (§3,
    FOLLOWUP-EXT-10): the `contributions` key is echoed so `detect_degraded` can
    dormant only those targets instead of the whole extension."""
    tools = (ext.get("manifest") or {}).get("requires_tools")
    if not isinstance(tools, list):
        return []
    out = []
    for t in tools:
        if not isinstance(t, dict) or not t.get("bin"):
            continue
        if _which(t["bin"], env) is None:
            entry = {"bin": t["bin"], "install_url": t.get("install_url"),
                     "optional": bool(t.get("optional"))}
            scoped = _scoped_contributions(t)
            if scoped is not None:
                entry["contributions"] = scoped
            out.append(entry)
    return out


def detect_degraded(enabled_exts, env=None):
    """Annotate each enabled ext IN PLACE with `missing_tools`, `degraded`, and
    `degraded_targets`, and return the set of WHOLE-degraded names.

    A missing UNSCOPED tool (no `contributions`) degrades the whole extension
    (`degraded=True`) — the simple default. A missing SCOPED tool degrades ONLY
    the decoration targets it names (`degraded_targets`), leaving the rest of the
    extension healthy (§3/§7, FOLLOWUP-EXT-10). `optional` is still surfaced but
    never changes the outcome. Enabled-only: a disabled extension is not running,
    so not degraded."""
    degraded = set()
    for e in enabled_exts:
        miss = missing_tools(e, env)
        e["missing_tools"] = miss
        whole = any("contributions" not in m for m in miss)   # any unscoped miss -> whole ext
        e["degraded"] = whole
        e["degraded_targets"] = sorted({t for m in miss if "contributions" in m
                                        for t in m["contributions"]})
        if whole:
            degraded.add(e["name"])
    return degraded


# --------------------------------------------------------------------------- #
# The exclusive-socket rule (§4.3), shared by flat aliases, capability slots, and
# single-arity evidence — one mechanism, never a bespoke third. Given the NEW
# requests for an exclusive key (keys the caller has already excluded when a
# sticky grant exists, denying the newcomer inline), grant an uncontested request
# and materialize it; send a contested one to nobody. Callers persist the returned
# grant map so the decision is durable config, not scan-order luck.
# --------------------------------------------------------------------------- #
def _contest(requests, grants):
    """(grants, contested, changed) for the new exclusive requests. `requests`:
    {key: [ext_name, ...]} (distinct extensions). `grants`: existing {key: ext}.
    Exactly one requester -> granted + recorded (changed); two+ -> contested,
    granted to nobody (a human writes the winner)."""
    grants = dict(grants or {})
    contested, changed = [], False
    for key, owners in requests.items():
        if len(owners) == 1:  # exactly one extension wants it -> grant (§4.3)
            grants[key] = owners[0]
            changed = True
        else:  # two+ extensions -> nobody, human resolves
            contested.append((key, sorted(owners)))
    return grants, contested, changed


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
    aliases, contested, changed = _contest(requests, aliases)
    return aliases, contested, denies, changed


# --------------------------------------------------------------------------- #
# Capability slots (§1 corollary 3, §5.6) — a manifest may declare
# `provides: [<slot>, ...]` (top-level, sibling to `contributes`). Core prose
# names a *slot* ("the enabled discovery provider"), never a member; the filled
# slot is resolved from enabled manifests at scan time. Contested slots behave
# exactly like contested aliases (§4.3): granted to nobody, surfaced in the scan.
# --------------------------------------------------------------------------- #
def resolve_slots(enabled_exts):
    """Return (slots, contested). slots: {slot: ext_name} for uncontested; a
    slot two+ enabled extensions declare goes to nobody and lands in contested
    [(slot, [ext_names])]. A malformed `provides` (not a list, or non-string
    entries) is ignored, never fatal — the scanner must not crash on a
    fat-fingered manifest (`provides` shape is not yet validator-enforced)."""
    requests = {}
    for e in enabled_exts:
        provides = e["manifest"].get("provides")
        if not isinstance(provides, list):  # scalar/None/dict -> no slots (never iterate a string char-by-char)
            continue
        for slot in provides:
            if not isinstance(slot, str) or not slot:
                continue
            owners = requests.setdefault(slot, [])
            if e["name"] not in owners:  # distinct EXTENSIONS, not entries
                owners.append(e["name"])
    slots, contested = {}, []
    for slot, owners in requests.items():
        if len(owners) == 1:
            slots[slot] = owners[0]
        else:
            contested.append((slot, sorted(owners)))
    return slots, contested


# --------------------------------------------------------------------------- #
# Single-arity evidence grants (§5.6, §4.3) — an evidence slot core declares as
# arity `one` (`blast-radius`: two competing blast-radius numbers are worse than
# none) is an EXCLUSIVE socket, so it contests + materializes EXACTLY like a flat
# alias (resolve_aliases above), through the same _contest mechanism — never a
# bespoke third rule. Many-arity evidence (`lessons.graph_anchor`) is additive and
# is not tracked here (it composes in name order at query time, §5.5). Grants land
# in `.fab7/sdlc/extensions.yaml` under `evidence_grants:` (mirroring `aliases:`)
# and are sticky: a provider enabled after a grant exists is DENIED (report line),
# never steals it — resolution is always a deliberate human config edit.
# --------------------------------------------------------------------------- #
def single_arity_evidence_slots():
    """Evidence slots core declares as arity `one` — the exclusive evidence slots."""
    return {n for n, s in CORE_SLOTS.items()
            if s["kind"] == "evidence" and s.get("arity") == "one"}


def resolve_evidence_grants(enabled_exts, config):
    """Return (grants, contested, denies, changed) for the single-arity evidence
    slots, mirroring resolve_aliases: an uncontested sole provider is granted +
    materialized; two providers with no grant contest to nobody; an existing grant
    is sticky (a later provider is denied). `grants` maps slot -> ext name."""
    grants = dict(config.get("evidence_grants") or {})
    single = single_arity_evidence_slots()
    denies, requests = [], {}
    for e in enabled_exts:
        for s in (e["manifest"].get("contributes") or {}).get("strengthens") or []:
            if not isinstance(s, dict):
                continue
            slot = s.get("input")
            if slot not in single or not s.get("command"):
                continue
            if slot in grants:
                if grants[slot] != e["name"]:  # sticky: newcomer denied, grant kept
                    denies.append((slot, e["name"], f"already granted to {grants[slot]}"))
            else:
                owners = requests.setdefault(slot, [])
                if e["name"] not in owners:  # distinct EXTENSIONS, not entries
                    owners.append(e["name"])
    grants, contested, changed = _contest(requests, grants)
    return grants, contested, denies, changed


# --------------------------------------------------------------------------- #
# Manifest normalization (docs/extensions.md §3.1, docs/architecture.md §6) —
# the ergonomic `contributes`/`provides` keys are SUGAR over exactly two internal
# record shapes, and v2 normalizes every key into them at scan time:
#
#   decoration record  {ext, target, mode, payload}  — definition plane (§5.0):
#       composes into a resolved definition (add a command, fill a slot, strengthen
#       a gate, provide evidence, register an artifact type, append checklist items,
#       add knowledge). `target` is a points-registry address `kind:id`.
#   hook record  {ext, on, filter, verb, run, budget_ms} — instance plane (§5.5):
#       reacts to a lifecycle transition. Carried verbatim; DISPATCH IS UNTOUCHED
#       here (that generalization is V2-M2) — this only parses + exposes them.
#
# Manifests do NOT change (the sugar keys stay); this is the single normalized form
# every later mechanism reads instead of re-walking `contributes`. Values keep their
# raw `{ext}` tokens — expansion to absolute paths happens at query time, exactly as
# the v1 resolver did. Normalization is static + total: a malformed entry is skipped,
# never fatal (registry-checked validation is STORY-013 / FR-3), so the scanner
# cannot crash on a fat-fingered manifest.
#
# The §3.1 map (manifest key -> record):
#   contributes.commands  -> persona:<key>      / add-command
#   provides: [<slot>]    -> slot:<name>        / fill
#   strengthens: {gate}   -> gate:<id>          / strengthen
#   strengthens: {input}  -> evidence:<name>    / provide
#   contributes.artifacts -> artifact:<type>    / register-type
#   contributes.checklists-> checklist:<name>   / append-items
#   contributes.skill     -> persona:*          / add-knowledge
#   contributes.hooks     -> hook records, verbatim
# --------------------------------------------------------------------------- #
def _hook_on(h):
    """A hook subscription's `on` value, tolerating the PyYAML (YAML 1.1) quirk
    that parses the bare key `on:` as the boolean True; the stdlib mini-parser
    keys it under "on". Mirror of hooks/artifact_guard._sub_on so normalization
    (and thus validation) sees the same event the dispatcher does — without it,
    hook records silently vanish whenever PyYAML is installed."""
    if "on" in h:
        return h.get("on")
    if True in h:
        return h.get(True)
    return None


def normalize_manifest(ext):
    """Compile one extension's manifest sugar keys into internal decoration/hook
    records (§3.1). Returns {"decorations": [...], "hooks": [...]}."""
    name = ext["name"]
    manifest = ext.get("manifest")
    if not isinstance(manifest, dict):
        manifest = {}
    contributes = manifest.get("contributes")
    if not isinstance(contributes, dict):  # a non-dict `contributes` is malformed -> nothing to normalize
        contributes = {}
    decos, hooks = [], []

    def deco(target, mode, payload):
        decos.append({"ext": name, "target": target, "mode": mode, "payload": payload})

    # contributes.commands -> persona:<key> / add-command. A command with no
    # `persona` has no `persona:<key>` target and cannot normalize (§3.1) — skipped.
    for c in contributes.get("commands") or []:
        if isinstance(c, dict) and c.get("command") and c.get("persona"):
            task = f"{{ext}}/{c['task']}" if c.get("task") else None
            deco(f"persona:{c['persona']}", "add-command",
                 {"command": c["command"], "persona": c["persona"],
                  "task": task, "alias": c.get("alias")})
    # provides: [<slot>] -> slot:<name> / fill  (same list-only guard as resolve_slots)
    provides = manifest.get("provides")
    if isinstance(provides, list):
        for slot in provides:
            if isinstance(slot, str) and slot:
                deco(f"slot:{slot}", "fill", {"slot": slot})
    # strengthens: {gate} -> gate:<id>/strengthen ; {input} -> evidence:<name>/provide
    for s in contributes.get("strengthens") or []:
        if not isinstance(s, dict):
            continue
        if s.get("gate") and s.get("check"):
            deco(f"gate:{s['gate']}", "strengthen",
                 {"check": s["check"], "evidence": s.get("evidence", "")})
        if s.get("input") and s.get("command"):
            deco(f"evidence:{s['input']}", "provide", {"command": s["command"]})
    # contributes.artifacts -> artifact:<type> / register-type (type is namespaced <ext>:<t>)
    for a in contributes.get("artifacts") or []:
        if isinstance(a, dict) and a.get("type"):
            deco(f"artifact:{a['type']}", "register-type",
                 {"path": a.get("path"), "type": a["type"], "validator": a.get("validator")})
    # contributes.checklists -> checklist:<name> / append-items (additive, T0)
    for cl in contributes.get("checklists") or []:
        if isinstance(cl, dict) and cl.get("name"):
            deco(f"checklist:{cl['name']}", "append-items",
                 {"name": cl["name"], "items": cl.get("items") or []})
    # contributes.templates -> template:<ext>:<name> / register (own-namespace only,
    # §5.8). `name` is the namespaced id (<ext>:<leaf>, like an artifact type); `file`
    # ships in the extension's skill dir and is stored {ext}-prefixed so query-time
    # expansion yields its absolute path (the lazy-load convention, references/commands.md).
    for t in contributes.get("templates") or []:
        if isinstance(t, dict) and t.get("name"):
            file = f"{{ext}}/{t['file']}" if t.get("file") else None
            deco(f"template:{t['name']}", "register", {"name": t["name"], "file": file})
    # contributes.risk_rules -> config:risk-rubric / contribute-rule (§5.8, STORY-021).
    # A rubric-shaped rule {name, paths|keywords}; a MATCH means high risk, the same
    # semantics as a core rule. The socket is additive + raise-only BY CONSTRUCTION:
    # the payload carries only match inputs, never a gate-set / ceremony / threshold
    # / risk-level field, so a contributed rule can only ADD a high-risk match, never
    # lower rigor (check_risk_rules rejects any other key). The RAW rule is kept as
    # the payload so validation sees every key; risk.py reads only name/paths/keywords.
    for rr in contributes.get("risk_rules") or []:
        if isinstance(rr, dict) and rr.get("name"):
            deco("config:risk-rubric", "contribute-rule", dict(rr))
    # contributes.skill -> persona:* / add-knowledge (global agent-facing knowledge, §5.4)
    skill = contributes.get("skill")
    if isinstance(skill, str) and skill:
        deco("persona:*", "add-knowledge", {"skill": f"{{ext}}/{skill}"})
    # contributes.hooks -> hook records, verbatim (instance plane, §5.5). `on` is
    # resolved through _hook_on so the PyYAML `on:`->True quirk never hides a hook.
    for h in contributes.get("hooks") or []:
        if not isinstance(h, dict):
            continue
        on = _hook_on(h)
        if on:
            hooks.append({"ext": name, "on": on, "filter": h.get("filter") or {},
                          "verb": h.get("verb"), "run": h.get("run"),
                          "budget_ms": h.get("budget_ms")})
    return {"decorations": decos, "hooks": hooks}


# --------------------------------------------------------------------------- #
# Resolver (§4.4)
# --------------------------------------------------------------------------- #
# Decoration modes that go DORMANT when the contributing extension is degraded
# (§7): the capability-CLAIMING modes. A degraded ext's `strengthen` checks are
# skipped-with-log (never a silent gate pass — the gate keeps its core floor) and
# its `fill`/`provide` read empty so consumers take their documented degraded
# path. `add-command` / `add-knowledge` / `register-type` / `append-items` stay
# LIVE — commands remain invocable and report the gap themselves (AC6), and
# knowledge/artifacts/checklists are passive.
_DORMANT_WHEN_DEGRADED = {"strengthen", "provide", "fill"}

# The strengthening runner (STORY-016 / FR-8, docs/architecture.md §6 rule 5).
# A hung check is as fail-closed as a crashing one — silence never looks like a
# pass — so an unbounded check is killed after this many seconds and reported as
# blocked/timeout. An operator override is authoritative and uncapped.
_DEFAULT_CHECK_TIMEOUT = 120


def _run_check_subprocess(argv, timeout):
    """Execute one strengthening check as an argv list WITHOUT a shell: the
    substituted values are already inert data (shlex-quoted then re-split), and a
    shell would only re-open the injection surface FOLLOWUP-EXT-5 closes. Returns
    (returncode, stdout, stderr). Propagates subprocess.TimeoutExpired on a hang
    and OSError on a missing binary — the caller maps both to fail-closed."""
    p = subprocess.run(argv, shell=False, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


class Resolver:
    def __init__(self, enabled_exts, aliases, slots=None,
                 evidence_grants=None, contested_evidence=None, degraded=None):
        self._enabled = list(enabled_exts)
        self._by_name = {e["name"]: e for e in enabled_exts}
        self._aliases = dict(aliases or {})
        self._slots = dict(slots or {})
        # Single-arity evidence resolution (§5.6): the materialized grant map and
        # the set of slots currently contested (granted to nobody). Default empty
        # so a bare Resolver over a single-provider set behaves exactly as before.
        self._evidence_grants = dict(evidence_grants or {})
        self._contested_evidence = {s for s, _ in (contested_evidence or [])}
        # Degraded extensions (§7, STORY-015). Passed explicitly by load(); when
        # omitted, read from the annotated ext dicts (detect_degraded) so a
        # Resolver over an un-annotated set is degraded-free — byte-identical to
        # the pre-degradation behavior (single-provider parity).
        self._degraded = (set(degraded) if degraded is not None
                          else {e["name"] for e in enabled_exts if e.get("degraded")})
        self._commands, self._artifact_types = {}, {}
        for e in enabled_exts:
            contributes = e["manifest"].get("contributes") or {}
            for c in contributes.get("commands") or []:
                if isinstance(c, dict) and c.get("command"):
                    self._commands[f"{e['name']}:{c['command']}"] = (e, c)
            for a in contributes.get("artifacts") or []:
                if isinstance(a, dict) and a.get("type"):
                    self._artifact_types[a["type"]] = (e, a)
        # Normalized records (§3.1), built once in EXTENSION-NAME order so every
        # additive query composes deterministically (§5.5, algebra rule 4) — never
        # scan order. Values keep raw {ext}; expansion is at query time. A degraded
        # ext's capability-claiming decorations are routed to `_skipped` (dormant),
        # kept out of every query but surfaced by skipped_decorations() as the
        # skip-with-log substrate.
        self._decorations, self._hooks, self._skipped = [], [], []
        for e in sorted(enabled_exts, key=lambda x: x["name"]):
            norm = normalize_manifest(e)
            deg_whole = e["name"] in self._degraded
            # Per-contribution scoping (§3, FOLLOWUP-EXT-10): a scoped missing tool
            # dormants only the targets it named; an unscoped one degrades the whole
            # extension (deg_whole). Read from the ext annotation, so a Resolver over
            # an un-annotated set stays whole-only — byte-identical to before.
            deg_targets = set(e.get("degraded_targets") or [])
            for d in norm["decorations"]:
                dormant = (d["mode"] in _DORMANT_WHEN_DEGRADED
                           and (deg_whole or d["target"] in deg_targets))
                (self._skipped if dormant else self._decorations).append(d)
            self._hooks.extend(norm["hooks"])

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

    def _expand_payload(self, ext_name, payload):
        """Copy `payload` with every string value {ext}-expanded for `ext_name`.
        Non-string values (lists, numbers, None) pass through untouched."""
        e = self._by_name.get(ext_name)
        return {k: (self.expand(e, v) if isinstance(v, str) else v)
                for k, v in payload.items()}

    def decorations(self, target=None, mode=None, ext=None):
        """The generic query core prose converges on (§5.6): every enabled
        decoration matching the filters, {ext}-expanded, in extension-name order
        (the composition order — additive targets compose here, exclusive targets
        are resolved by the v1 aliases below). Filters: `target` (points address
        `kind:id`, e.g. gate:G2_SCOPE / slot:discovery-provider / persona:quinn),
        `mode`, `ext`. All optional — omitting `target` lists across targets."""
        out = []
        for r in self._decorations:
            if target is not None and r["target"] != target:
                continue
            if mode is not None and r["mode"] != mode:
                continue
            if ext is not None and r["ext"] != ext:
                continue
            out.append({"ext": r["ext"], "target": r["target"], "mode": r["mode"],
                        "payload": self._expand_payload(r["ext"], r["payload"])})
        return out

    def skipped_decorations(self, target=None, mode=None, ext=None):
        """Decorations suppressed because their contributing extension is degraded
        (§7) — the SKIP-WITH-LOG substrate. A dormant strengthening check surfaced
        here is a check that CANNOT run, never a silent pass; callers log it so the
        gap is visible while the gate keeps its core floor. Same shape + {ext}
        expansion + name order as decorations(); empty when nothing is degraded."""
        out = []
        for r in self._skipped:
            if target is not None and r["target"] != target:
                continue
            if mode is not None and r["mode"] != mode:
                continue
            if ext is not None and r["ext"] != ext:
                continue
            out.append({"ext": r["ext"], "target": r["target"], "mode": r["mode"],
                        "payload": self._expand_payload(r["ext"], r["payload"])})
        return out

    def hooks(self, ext=None):
        """Enabled hook records (instance plane, §5.5), `run` {ext}-expanded, in
        extension-name order. PARSE + EXPOSE only — dispatch is unchanged (V2-M2):
        artifact_guard keeps reading what it reads today."""
        out = []
        for h in self._hooks:
            if ext is not None and h["ext"] != ext:
                continue
            e = self._by_name.get(h["ext"])
            run = self.expand(e, h["run"]) if isinstance(h.get("run"), str) else h.get("run")
            out.append({**h, "run": run})
        return out

    # ------------------------------------------------------------------- #
    # Internal resolution helpers over the normalized records (§5.6). These
    # reshape `decorations(...)` into the per-capability views the resolver and
    # its tests read; the v1 per-capability query CLI subcommands they once backed
    # were removed in STORY-027 (straight to v2, no compat) — the public query
    # surface is `decorations --target`.
    # ------------------------------------------------------------------- #
    def resolve_slot(self, slot):
        """The enabled extension filling capability slot `slot`, with the commands
        it contributes — or None if the slot is empty, contested, or its fill is
        dormant. Ownership from the resolved slot map (contested -> nobody, §4.3);
        a live `fill` decoration is the single "usable" condition — it is routed to
        `_skipped` when the owner is wholly degraded OR its slot-fill is
        per-contribution degraded (§3/§7), so absence of a live fill covers both."""
        owner = self._slots.get(slot)
        if not owner or not self.decorations(f"slot:{slot}", mode="fill", ext=owner):
            return None
        cmds = [{"ext": r["ext"], "command": r["payload"]["command"],
                 "persona": r["payload"]["persona"], "task": r["payload"]["task"]}
                for r in self.decorations(mode="add-command", ext=owner)]
        return {"slot": slot, "ext": owner, "commands": cmds}

    def strengthens_for_gate(self, gate):
        """Every enabled extension's `strengthens` check bound to `gate`, {ext}
        expanded — "the enabled strengthening checks for G2_SCOPE" without naming
        an extension (§5.6). Extension-name order (§5.5)."""
        return [{"ext": r["ext"], "gate": gate,
                 "evidence": r["payload"]["evidence"], "check": r["payload"]["check"]}
                for r in self.decorations(f"gate:{gate}", mode="strengthen")]

    def resolve_evidence(self, slot):
        """Resolve evidence slot `slot` to (records, contested), applying declared
        arity (§5.6). A single-arity slot (`blast-radius`) yields the granted or
        sole provider's records — or `([], True)` when two+ providers contend with
        no grant (contested → nobody, like an alias). A many-arity slot yields all
        providers in extension-name order (unchanged). Records are the raw
        `provide` decorations, {ext}-expanded; an unknown slot is treated as
        many-arity (fail-open). This is the single arity chokepoint every evidence
        surface (strengthens_inputs, the CLI) funnels through."""
        recs = self.decorations(f"evidence:{slot}", mode="provide")
        if CORE_SLOTS.get(slot, {}).get("arity") != "one":
            return recs, False
        if slot in self._contested_evidence:
            return [], True
        owner = self._evidence_grants.get(slot)
        if owner:
            return [r for r in recs if r["ext"] == owner], False
        return recs, False  # sole provider (or none) — no contest

    def strengthens_inputs(self, slot):
        """Every enabled extension's `strengthens` entry that fills core's optional
        evidence input `slot` (e.g. blast-radius), {ext}-expanded (§5.6), with the
        slot's declared arity applied — a single-arity slot resolves to its granted
        provider or, if contested, to nobody (empty)."""
        recs, _ = self.resolve_evidence(slot)
        return [{"ext": r["ext"], "input": slot, "command": r["payload"]["command"]}
                for r in recs]

    # ------------------------------------------------------------------- #
    # The strengthening runner (§5.6, docs/architecture.md §6 rule 5) — the
    # mechanical form of "silence never looks like a pass". Core, not an agent,
    # executes each enabled strengthening check for a gate with the DECIDED
    # polarity: a clean non-zero exit is a real collision (blocked, its output
    # captured as evidence); a crash, a missing binary, an unparseable command,
    # or a timeout is fail-closed (blocked, the reason captured — DISTINCT from a
    # clean non-zero). A degraded extension's check is skipped-with-log (§7):
    # reported, never counted pass, never counted blocked. A strengthening check
    # can only turn pass -> blocked, never blocked -> pass.
    # ------------------------------------------------------------------- #
    def run_strengthening(self, gate, subs=None, timeout=None, runner=None, emit=None):
        """Run the enabled strengthening checks bound to `gate` and return a
        per-check result list in extension-name order (§5.5). Each result:
            {ext, gate, cmd, evidence, status, reason, detail, output}
        with `status` in {pass, blocked, skipped} and `reason` the machine code
        (ok / nonzero-exit / crash / timeout / degraded). `subs` maps the check
        template's `{a}`/`{b}`/`{paths}` placeholders to values, each shlex-quoted
        into inert data before substitution (closes FOLLOWUP-EXT-5). `runner(argv,
        timeout) -> (rc, out, err)` is injectable (tests fake crash/timeout);
        `emit(result)` records one best-effort telemetry event per executed
        check. The aggregate verdict is the caller's: blocked iff any result is
        blocked (skips never block)."""
        subs = subs or {}
        timeout = _DEFAULT_CHECK_TIMEOUT if timeout is None else timeout
        run = runner or _run_check_subprocess
        target = f"gate:{gate}"
        results = []
        # Live checks. self._decorations is already in extension-name order, and a
        # degraded ext's strengthen records live in self._skipped, never here.
        for r in self._decorations:
            if r["target"] == target and r["mode"] == "strengthen":
                results.append(self._exec_strengthen(r, gate, subs, timeout, run, emit))
        # Degraded checks — skip-with-log (§7): the gap is surfaced, but the gate
        # keeps its core floor. Never pass, never blocked.
        for r in self._skipped:
            if r["target"] == target and r["mode"] == "strengthen":
                results.append({"ext": r["ext"], "gate": gate, "cmd": None,
                                "evidence": r["payload"].get("evidence", ""),
                                "status": "skipped", "reason": "degraded", "output": "",
                                "detail": "extension degraded (required tool missing); "
                                          "check cannot run — gate keeps its core floor (§7)"})
        results.sort(key=lambda x: x["ext"])  # stable: same-ext order preserved
        return results

    def _exec_strengthen(self, rec, gate, subs, timeout, run, emit):
        e = self._by_name.get(rec["ext"])
        base = {"ext": rec["ext"], "gate": gate,
                "evidence": rec["payload"].get("evidence", "")}
        # Single-pass substitution with EVERY token shlex-quoted ({ext} + each
        # sub) so a value with spaces or shell metacharacters is data, never
        # syntax; unknown tokens stay literal. Mirrors _expand for setup commands.
        tokens = {"ext": shlex.quote(e["path"] if e else rec["ext"])}
        for k, v in subs.items():
            tokens[k] = shlex.quote(str(v))
        cmd = re.sub(r"\{([A-Za-z0-9_]+)\}",
                     lambda m: tokens.get(m.group(1), m.group(0)),
                     rec["payload"]["check"])
        base["cmd"] = cmd
        try:
            argv = shlex.split(cmd)
        except ValueError as exc:
            return self._verdict(base, "blocked", "crash", f"unparseable check command: {exc}", emit)
        if not argv:
            return self._verdict(base, "blocked", "crash", "empty check command", emit)
        try:
            rc, out, err = run(argv, timeout)
        except subprocess.TimeoutExpired:
            return self._verdict(base, "blocked", "timeout",
                                 f"check exceeded {timeout}s and was killed — fail-closed", emit)
        except Exception as exc:  # noqa: BLE001 - missing binary / OSError etc. == fail-closed
            return self._verdict(base, "blocked", "crash", f"check could not run: {exc}", emit)
        if rc == 0:
            return self._verdict(base, "pass", "ok", "", emit, output=(out or "")[:2000])
        return self._verdict(base, "blocked", "nonzero-exit", f"check exited {rc}", emit,
                             output=((err or out) or "")[:2000])

    @staticmethod
    def _verdict(base, status, reason, detail, emit, output=""):
        result = {**base, "status": status, "reason": reason, "detail": detail, "output": output}
        # Telemetry for EXECUTED checks only (a skip is not a run). Best-effort —
        # a strengthening verdict never depends on whether its event was recorded.
        if emit is not None and status in ("pass", "blocked"):
            try:
                emit(result)
            except Exception:  # noqa: BLE001 - emission is never load-bearing (§7)
                pass
        return result


# --------------------------------------------------------------------------- #
# Points registry (docs/architecture.md §6 "The points registry", §7 catalog) —
# the machine-readable socket API. `extensions.py points` enumerates every core
# decoration point as one row so an author discovers what they may touch by
# querying core, not by reading 700 lines of prose. Generated at call time from
# the sources of truth that already exist (personas from the registry, gates
# from the SKILL.md gate table, checklists from checklists/) plus the one
# declared slot list below — never a committed data file, so registry output and
# its sources cannot drift.
#
# Sealed core gets STRONGER here: core enumerates its own SOCKETS (mechanism),
# never a member extension. Removing a socket or tightening a mode is a breaking
# core change (NFR-7), versioned by core VERSION; `points` carries a schema
# version so a consumer can pin it.
# --------------------------------------------------------------------------- #
# v2 (STORY-020, closes FOLLOWUP-EXT-8): the catalog now enumerates the
# template:*/phase:*/command:* sockets it previously left off. Adding a socket is a
# schema-version bump so a consumer that pinned v1 knows the address space grew.
POINTS_SCHEMA_VERSION = 2

# The one declared core slot list (STORY-011 AC2): capability slots + dormant
# evidence slots, in one place. Adding a slot is a core change; filling one is
# userland. Arity `one` => exclusive, contested-to-nobody (§4.3 / §7 evidence);
# `blast-radius` is the single-arity evidence slot — two competing blast-radius
# numbers are worse than none. The slot rename risk.fan_in -> blast-radius was
# RULED by brian 2026-07-06 (hard rename, no legacy alias; a manifest still
# declaring the old key surfaces via unknown_evidence_inputs() in the scan).
CORE_SLOTS = {
    "discovery-provider":   {"kind": "slot",     "mode": "fill",    "exclusivity": "exclusive", "polarity": "fail-open", "min_tier": "1", "arity": "one"},
    "blast-radius":         {"kind": "evidence", "mode": "provide", "exclusivity": "exclusive", "polarity": "fail-open", "min_tier": "1", "arity": "one"},
    "lessons.graph_anchor": {"kind": "evidence", "mode": "provide", "exclusivity": "additive",  "polarity": "fail-open", "min_tier": "1", "arity": "many"},
}

# Kind-level sockets for the enumerable core component kinds (§7 catalog): the
# decoration mode(s) each kind accepts + its algebra facets. persona carries two
# modes at two tiers (add-command T1, add-knowledge T0 -> "1 / 0"). These kinds
# have an enumerable finite address list (one row per persona/gate/checklist).
_KIND_SOCKETS = {
    "persona":   {"modes": ["add-command", "add-knowledge"], "exclusivity": "additive", "polarity": "",            "min_tier": "1 / 0", "arity": "many"},
    "gate":      {"modes": ["strengthen"],                   "exclusivity": "additive", "polarity": "fail-closed", "min_tier": "1",     "arity": "many"},
    "checklist": {"modes": ["append-items"],                 "exclusivity": "additive", "polarity": "",            "min_tier": "0",     "arity": "many"},
}

# Sockets addressed by a single wildcard row (§7): the register/rubric sockets, the
# phase knowledge socket, and the exclusive command flat-alias. Instances are
# namespaced <ext>:<...> (or, for phase, one of the closed lifecycle phase ids).
#   artifact:*  register an ext's own artifact type + validator (§5.7).
#   template:*  register an ext's own namespaced template (§5.8, STORY-020) — no
#               fragment injection into core templates; core names are unshadowable.
#   phase:*     phase-scoped knowledge (add-knowledge, T0). Phases are a closed
#               set — no extension adds one — so the socket is one wildcard row.
#   command:*   the flat alias is the one exclusive resource (§7). This row
#               DESCRIBES the materialized-grant mechanism (resolve_aliases); it
#               does not re-implement it — no normalized decoration carries a
#               `command:` target (commands normalize to persona:<key>/add-command).
#   config:risk-rubric  raise-only risk rules (§5.8, STORY-021 consumes it).
_SINGLETON_SOCKETS = {
    "artifact:*":         {"modes": ["register-type"],   "exclusivity": "additive",  "polarity": "", "min_tier": "1", "arity": "many"},
    "template:*":         {"modes": ["register"],        "exclusivity": "additive",  "polarity": "", "min_tier": "1", "arity": "many"},
    "phase:*":            {"modes": ["add-knowledge"],   "exclusivity": "additive",  "polarity": "", "min_tier": "0", "arity": "many"},
    "command:*":          {"modes": ["add-command"],     "exclusivity": "exclusive", "polarity": "", "min_tier": "1", "arity": "one"},
    "config:risk-rubric": {"modes": ["contribute-rule"], "exclusivity": "additive",  "polarity": "", "min_tier": "1", "arity": "many"},
}


def known_evidence_slots():
    """Evidence-input slot keys core declares (the domain of `strengthens.input`)."""
    return {n for n, s in CORE_SLOTS.items() if s["kind"] == "evidence"}


def unknown_evidence_inputs(enabled_exts):
    """(ext_name, key) for every `strengthens.input` an enabled manifest declares
    that is NOT a known core evidence slot — surfaces a legacy or typo'd key
    (e.g. the pre-2026-07-06 `risk.fan_in`) clearly in the scan report. This is a
    report, not a rejection: registry-checked validation is STORY-013 (FR-3)."""
    known = known_evidence_slots()
    out = []
    for e in enabled_exts:
        for s in (e["manifest"].get("contributes") or {}).get("strengthens") or []:
            if isinstance(s, dict) and s.get("input") and s["input"] not in known:
                out.append((e["name"], s["input"]))
    return out


def _persona_addresses():
    data = va.load_data(va.REGISTRY) or {}
    return [f"persona:{k}" for k in sorted((data.get("roles") or {}).keys())]


def _gate_ids():
    """Gate ids = the SKILL.md gate-table set (constitution). config/policy.yaml
    supplies each gate's quality bar (e.g. skills_trust), not the id list, so the
    enumerable id source is the gate table."""
    ids = []
    try:
        with open(os.path.join(SKILL_ROOT, "SKILL.md"), encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r"\|\s*`(G[0-9A-Za-z_]+)`\s*\|", line)
                if m and m.group(1) not in ids:
                    ids.append(m.group(1))
    except (OSError, UnicodeError):  # missing or non-UTF-8 core file -> degrade, never crash points
        pass
    return ids


def _checklist_ids():
    d = os.path.join(SKILL_ROOT, "checklists")
    if not os.path.isdir(d):
        return []
    return [re.sub(r"-checklist$", "", f[:-3]) for f in sorted(os.listdir(d)) if f.endswith(".md")]


def _slug(text):
    """Slugify a heading to the id form a template name would take (lower, spaces
    and punctuation -> single hyphens, trimmed)."""
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.strip().lower())).strip("-")


def core_template_blocks():
    """The named core template blocks — the level-2 (`## `) headings in
    references/templates.md, slugified (architecture §7: "named blocks in
    references/templates.md"). An extension template whose leaf name shadows one of
    these is rejected (§5.8: core templates back core validators, unshadowable like
    core command names, §4.3). Degrades to an empty set on a missing/non-UTF-8
    file, never crashes the check."""
    blocks = set()
    try:
        with open(os.path.join(SKILL_ROOT, "references", "templates.md"), encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r"##\s+(.+?)\s*$", line)
                if m:
                    blocks.add(_slug(m.group(1)))
    except (OSError, UnicodeError):
        pass
    return blocks


def points_rows():
    """Every core socket as one row (§6), in a deterministic order: personas,
    gates, checklists, capability slots, evidence slots, then singleton sockets."""
    rows = []

    def add(address, spec):
        rows.append({
            "address": address,
            "modes": list(spec["modes"]) if "modes" in spec else [spec["mode"]],
            "exclusivity": spec["exclusivity"],
            "polarity": spec["polarity"] or None,
            "min_tier": spec["min_tier"],
            "arity": spec["arity"],
        })

    for a in _persona_addresses():
        add(a, _KIND_SOCKETS["persona"])
    for g in _gate_ids():
        add(f"gate:{g}", _KIND_SOCKETS["gate"])
    for c in _checklist_ids():
        add(f"checklist:{c}", _KIND_SOCKETS["checklist"])
    for name, spec in CORE_SLOTS.items():
        if spec["kind"] == "slot":
            add(f"slot:{name}", spec)
    for name, spec in CORE_SLOTS.items():
        if spec["kind"] == "evidence":
            add(f"evidence:{name}", spec)
    for address, spec in _SINGLETON_SOCKETS.items():
        add(address, spec)
    return rows


def points_registry():
    """The socket registry with its schema version (registry-as-API, NFR-7)."""
    return {"schema_version": POINTS_SCHEMA_VERSION, "sockets": points_rows()}


# --------------------------------------------------------------------------- #
# Registry-checked manifest validation (docs/extensions.md §3.1/§7, architecture
# §6/§7/§8; STORY-013 / FR-3) — every NORMALIZED decoration must address a real
# socket (`extensions.py points`) with a mode that socket accepts, at a trust tier
# the manifest declares; hook records must carry a legal §8 shape. Static + offline:
# the manifest + core's own socket registry go in, a verdict comes out — extension
# code is NEVER executed and no scan state is read. `validate_artifacts.py --type
# extension` calls check_manifest() so an illegal decoration fails AT ENABLE TIME
# (scan -> validate_one -> invalid -> enable() refuses; §6 lifecycle), not mid-run
# in someone's project. This is where the sealed-core knowledge lives; the
# validator just wires it in. The check runs at the RECORD level, so it is correct
# for both today's sugar keys and the raw decoration-record authoring path (§3.1).
# --------------------------------------------------------------------------- #

# Per-MODE minimum trust tier (§7 table). The tier is a property of the MODE, not
# the socket — a persona row is "1 / 0" because add-command needs T1 while
# add-knowledge needs only T0 — so the authoritative source is this per-mode map,
# not a socket row's `min_tier`.
MODE_MIN_TIER = {
    "add-knowledge": 0, "append-items": 0,
    "add-command": 1, "strengthen": 1, "provide": 1, "fill": 1,
    "register-type": 1, "register": 1, "contribute-rule": 1,
}

# Core component kinds that carry decoration sockets (§7 catalog). A decoration
# target whose kind is none of these is either an unknown kind or an `<ext>:`
# cross-decoration — rejected, because no extension decorates another (§7
# `extension:*`: "a decoration target with an `<ext>:` prefix is rejected").
_DECORABLE_KINDS = {"persona", "gate", "checklist", "slot", "evidence", "artifact", "config", "template"}

# Lifecycle events a hook may subscribe to (architecture §8, closed set) and the
# closed hook-verb set. `validate`/`enqueue` are executable today; `annotate`/
# `propose` are accepted as reserved (their dispatch is V2-M2). These are the
# single source of truth for both manifest validation here and the dispatcher.
HOOK_EVENTS = {
    "phase:entered", "phase:exited", "gate:evaluated", "artifact:written",
    "packet:built", "result:returned", "story:status-changed",
    "scan:completed", "extension:enabled", "extension:disabled",
}
HOOK_VERBS = {"validate", "enqueue", "annotate", "propose"}


def _accepted_modes(target, rows_by_addr):
    """(known, accepted_modes) for a decoration target against the socket rows.
    Wildcard resolution: `persona:*` (skill add-knowledge) -> the persona kind's
    modes; `artifact:<ext>:<type>` -> the `artifact:*` singleton socket. A concrete
    address must appear verbatim in the registry. known=False => not a socket."""
    if target == "persona:*":
        return True, _KIND_SOCKETS["persona"]["modes"]
    if target.startswith("artifact:"):
        return True, _SINGLETON_SOCKETS["artifact:*"]["modes"]
    if target.startswith("template:"):  # template:<ext>:<name> -> the template:* socket
        return True, _SINGLETON_SOCKETS["template:*"]["modes"]
    if target in rows_by_addr:
        return True, rows_by_addr[target]
    return False, []


def check_decoration(target, mode, tier, rows_by_addr):
    """Registry-check one decoration record; returns a list of problem strings
    (empty = legal). Covers AC1 (target×mode legality), AC2 (per-mode trust tier),
    AC3 (no `<ext>:` cross-decoration). `tier` is the manifest's trust_tier as int
    (or None). Every message names the target, the mode, and the violated rule."""
    kind = target.split(":", 1)[0] if ":" in target else target
    # AC3: a target whose kind is not a decorable core component — an `<ext>:`
    # cross-decoration or an unknown kind — is rejected outright.
    if kind not in _DECORABLE_KINDS:
        return [f"decoration target {target!r} (mode {mode!r}): kind {kind!r} is not a decorable "
                f"core component — a target with an '<ext>:' prefix is rejected; no extension "
                f"decorates another (§7 extension:*)"]
    known, modes = _accepted_modes(target, rows_by_addr)
    if not known:  # AC1: unknown target
        return [f"decoration target {target!r} (mode {mode!r}) is not a known socket in the points "
                f"registry (see `extensions.py points`) (§3.1)"]
    if mode not in modes:  # AC1: mode the socket does not accept
        return [f"target {target} does not accept mode {mode!r} (accepts: "
                f"{', '.join(modes) or 'none'}) (§3.1/§7)"]
    min_tier = MODE_MIN_TIER.get(mode)  # AC2: per-mode trust tier
    if min_tier is not None and (tier is None or tier < min_tier):
        return [f"mode {mode!r} on {target} requires trust_tier >= {min_tier}; manifest declares "
                f"{tier if tier is not None else 'none'} (§7)"]
    return []


def check_hook_record(name, h):
    """Registry-check one hook subscription (AC4); returns a list of problem
    strings. `h` is a normalized hook record {ext, on, filter, verb, run,
    budget_ms}. Rules (architecture §8): `on` is a known event kind; `verb` is in
    the closed set; `filter` (if present) is a mapping; the executable verbs carry
    a positive-int `budget_ms` and a `run` command; `validate` — the one blocking
    verb — may run only on the extension's OWN artifact types (`<name>:<type>`)."""
    problems = []
    on, verb, run = h.get("on"), h.get("verb"), h.get("run")
    label = f"hook on {on!r}"
    if on not in HOOK_EVENTS:
        problems.append(f"{label}: unknown event kind — known: {', '.join(sorted(HOOK_EVENTS))} (§8)")
    if verb not in HOOK_VERBS:
        problems.append(f"{label}: verb {verb!r} is not in the closed set "
                        f"{sorted(HOOK_VERBS)} (§8)")
    filt = h.get("filter")
    if filt not in (None, {}) and not isinstance(filt, dict):
        problems.append(f"{label}: `filter` must be a mapping (§3.1)")
    # A `budget_ms`, if present, must be a positive int (dispatch is time-bounded).
    b_raw = h.get("budget_ms")
    b = va._as_int(b_raw)
    if b_raw is not None and (b is None or b <= 0):
        problems.append(f"{label}: `budget_ms` must be a positive integer (§8)")
    # `validate` is the one blocking verb (§8): it runs an external command
    # (`run`) time-bounded by `budget_ms`, only on the extension's OWN artifact
    # types (`<name>:<type>`). `enqueue` is a fast internal outbox append — no
    # `run`, no external budget required.
    if verb == "validate":
        if not (isinstance(run, str) and run.strip()):
            problems.append(f"{label}: verb 'validate' requires a `run` validator command (§8)")
        if b_raw is None or b is None or b <= 0:
            problems.append(f"{label}: verb 'validate' requires a positive-integer `budget_ms` "
                            f"(the subscriber's wall-clock budget, §8)")
        ftype = filt.get("type") if isinstance(filt, dict) else None
        if not (isinstance(ftype, str) and ftype.startswith(f"{name}:")):
            problems.append(f"{label}: verb 'validate' may run only on the extension's OWN artifact "
                            f"types — require filter.type '{name}:<type>' (§8)")
    return problems


def check_append_items(target, payload):
    """Statically validate an `append-items` payload shape (STORY-019 AC5).
    `items` must be a NON-EMPTY list; each item is either a non-empty string, or a
    mapping with a non-empty string `item` and an optional string `evidence` hint
    (the two forms `execute-checklist` renders). Returns a list of problem strings
    (empty = legal). An empty or malformed list is a manifest error, never a silent
    no-op: an extension declaring a checklist contribution must actually add rigor."""
    items = payload.get("items") if isinstance(payload, dict) else None
    label = f"checklist decoration {target} (mode 'append-items')"
    if not isinstance(items, list) or not items:
        return [f"{label}: `items` must be a non-empty list of strings "
                f"(or {{item, evidence}} mappings) (§5.8)"]
    problems = []
    for i, it in enumerate(items):
        if isinstance(it, str):
            if not it.strip():
                problems.append(f"{label}: item {i} is an empty string (§5.8)")
        elif isinstance(it, dict):
            text = it.get("item")
            if not (isinstance(text, str) and text.strip()):
                problems.append(f"{label}: item {i} mapping requires a non-empty "
                                f"string `item` (§5.8)")
            ev = it.get("evidence")
            if ev is not None and not isinstance(ev, str):
                problems.append(f"{label}: item {i} `evidence` hint must be a string (§5.8)")
        else:
            problems.append(f"{label}: item {i} must be a string or a mapping with "
                            f"`item`/`evidence` (§5.8)")
    return problems


def check_templates(target, payload, ext_name, skill_dir, core_blocks):
    """Statically validate a `register` (template) decoration (STORY-020 AC1/AC3).
    Returns a list of problem strings (empty = legal). An extension registers only
    its OWN namespaced templates (§5.8):
      * the name must be `<ext>:<leaf>` — a bare unprefixed or foreign-prefixed name
        is rejected (an extension cannot register a top-level or another ext's name);
      * the leaf must not shadow a core template block (core templates back core
        validators and always resolve from references/templates.md first and only);
      * `file` must ship under the extension's declared skill dir with no traversal
        (templates ship in the skill dir; nothing is written to the ext folder at
        runtime, §4.5 rule 2)."""
    name = payload.get("name")
    file = payload.get("file")
    label = f"template decoration {target} (mode 'register')"
    problems = []
    prefix = f"{ext_name}:"
    if not (isinstance(name, str) and name.startswith(prefix) and len(name) > len(prefix)):
        problems.append(f"{label}: name {name!r} must be namespaced '{ext_name}:<leaf>' — a bare "
                        f"unprefixed or foreign name is rejected (an extension registers only its "
                        f"own templates; core names are unshadowable, §4.3/§5.8)")
    else:
        leaf = name[len(prefix):]
        if _slug(leaf) in core_blocks:
            problems.append(f"{label}: leaf {leaf!r} shadows the core template block "
                            f"'{_slug(leaf)}' — core templates are unshadowable and resolve from "
                            f"references/templates.md first and only (§5.8)")
    # `file` is stored {ext}-prefixed by normalize; it must live under the declared
    # skill dir. No skill dir => nowhere legal for a template to ship.
    if not skill_dir:
        problems.append(f"{label}: a registered template needs a skill dir to ship in — declare "
                        f"`contributes.skill` (§5.8)")
    elif not (isinstance(file, str) and file):
        problems.append(f"{label}: requires a `file` under the skill dir '{skill_dir}/' (§5.8)")
    else:
        expected = f"{{ext}}/{skill_dir}/"
        # A file must be a leaf UNDER the skill dir — the bare dir itself (len ==
        # len(expected)) is a directory, not a template file (REV-022 nit).
        if ".." in file.split("/") or not file.startswith(expected) or len(file) == len(expected):
            problems.append(f"{label}: `file` must be a file under the skill dir '{skill_dir}/' with "
                            f"no '..' traversal — templates ship in the skill dir, never a runtime "
                            f"path (§4.5 rule 2 / §5.8)")
    return problems


# A contributed rubric rule may carry ONLY these keys (STORY-021 AC2). Anything
# else — a gate-set override, a ceremony change, a `graph_fan_in_high` threshold,
# a `risk`/`level` field — could LOWER rigor and is rejected: monotonicity is
# enforced by the schema, not by reviewer vigilance.
_RISK_RULE_ALLOWED = {"name", "paths", "keywords"}


def check_risk_rules(target, payload):
    """Statically validate a `contribute-rule` payload (STORY-021 AC2). A
    contributed rubric rule is RAISE-ONLY by construction: it may carry a non-empty
    string `name` (provenance `<ext>:<name>`) and at least one matcher — `paths`
    and/or `keywords`, each a list of non-empty strings. A MATCH means high risk,
    identical to a core rule; there is no field that can lower a risk level, shrink
    a gate set, or move a threshold, so a contributed rule can only add ceremony.
    Any other key is rejected with a named reason. Returns a list of problem
    strings (empty = legal)."""
    label = f"risk-rule decoration {target} (mode 'contribute-rule')"
    if not isinstance(payload, dict):
        return [f"{label}: rule must be a mapping (§5.8)"]
    problems = []
    name = payload.get("name")
    if not (isinstance(name, str) and name.strip()):
        problems.append(f"{label}: requires a non-empty string `name` — the provenance shown as "
                        f"'<ext>:<name>' in risk_basis (§5.8)")
    extra = sorted(k for k in payload if k not in _RISK_RULE_ALLOWED)
    if extra:
        problems.append(f"{label}: forbidden field(s) {extra} — a contributed rule may only RAISE "
                        f"risk (a match marks work high-risk); gate-set / ceremony / threshold / "
                        f"risk-level fields could LOWER rigor and are rejected (monotone by schema, "
                        f"not by reviewer vigilance, §5.8)")
    if not any(payload.get(k) for k in ("paths", "keywords")):
        problems.append(f"{label}: requires at least one matcher — `paths` or `keywords` (a rule "
                        f"that matches nothing raises nothing) (§5.8)")
    for key in ("paths", "keywords"):
        v = payload.get(key)
        if v is not None and not (isinstance(v, list)
                                  and all(isinstance(x, str) and x.strip() for x in v)):
            problems.append(f"{label}: `{key}` must be a list of non-empty strings (§5.8)")
    return problems


def check_manifest(obj):
    """Registry-check a whole extension manifest's normalized decorations + hook
    records (FR-3). Returns a list of problem strings (empty = every decoration is
    legal). Pure function of the manifest + core's socket registry — offline and
    deterministic, so it is safe to run inside the PostToolUse validator."""
    if not isinstance(obj, dict):
        return []
    name = obj.get("name") or "?"
    tier = va._as_int(obj.get("trust_tier"))
    norm = normalize_manifest({"name": name, "manifest": obj, "path": ""})
    rows_by_addr = {r["address"]: r["modes"] for r in points_rows()}
    skill_dir = str((obj.get("contributes") or {}).get("skill") or "").rstrip("/")
    core_blocks = core_template_blocks()
    problems = []
    for d in norm["decorations"]:
        probs = check_decoration(d["target"], d["mode"], tier, rows_by_addr)
        problems.extend(probs)
        # Only inspect the payload shape once the target×mode is itself legal, so a
        # bad id reports one clear "unknown socket" line, not two. append-items,
        # register, and contribute-rule carry payload contracts beyond target×mode
        # (§5.8).
        if not probs and d["mode"] == "append-items":
            problems.extend(check_append_items(d["target"], d["payload"]))
        if not probs and d["mode"] == "register":
            problems.extend(check_templates(d["target"], d["payload"], name, skill_dir, core_blocks))
        if not probs and d["mode"] == "contribute-rule":
            problems.extend(check_risk_rules(d["target"], d["payload"]))
    for h in norm["hooks"]:
        problems.extend(check_hook_record(name, h))
    # requires_tools[].contributions (§3, FOLLOWUP-EXT-10): a per-contribution
    # scope must name a decoration target THIS manifest declares — a scope matching
    # nothing would guard nothing (a silent typo). An UNSCOPED entry (no
    # `contributions` key) is the simple default and is left alone.
    declared = {d["target"] for d in norm["decorations"]}
    rt = obj.get("requires_tools")
    if isinstance(rt, list):
        for i, t in enumerate(rt):
            if not isinstance(t, dict) or "contributions" not in t:
                continue
            c = t.get("contributions")
            if not (isinstance(c, list) and c and all(isinstance(x, str) and x for x in c)):
                problems.append(f"requires_tools[{i}].contributions must be a non-empty list of "
                                f"decoration target addresses (§3)")
                continue
            for addr in c:
                if addr not in declared:
                    problems.append(f"requires_tools[{i}].contributions: {addr!r} is not a decoration "
                                    f"target this manifest declares — a scope that matches nothing "
                                    f"guards nothing (§3); declared: {sorted(declared)}")
    return problems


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
# Extensions index — GENERATED LOCAL STATE (§5.4, sealed-core rule).
#
# One row per enabled extension (name, command invocations, purpose). Ada reads
# it at G0_PRECHECK to learn which extension commands exist without any core
# prose changing. It is written under `.fab7/sdlc/` alongside `extensions.yaml`
# at scan/enable time — NOT a committed core file (a committed index made core
# churn with every bundled extension). Deterministic across clones: no absolute
# paths, sorted by name.
# --------------------------------------------------------------------------- #
def index_path(project_root=None):
    pr = os.path.abspath(project_root or _find_project_root())
    return os.path.join(pr, ".fab7/sdlc", "extensions-index.md")


def _cell(text):
    """Escape a value for a markdown table cell."""
    return str(text or "").replace("|", "\\|").replace("\n", " ").strip()


def _ext_invocation(name, command, aliases):
    return f"/fab7-sdlc:{command}" if aliases.get(command) == name else f"/fab7-sdlc:{name}:{command}"


# --- Index line budget (§5.4 context-budget lean) --------------------------- #
# One declared cap governs the roster's width: no index row exceeds
# INDEX_LINE_CAP characters. An over-long purpose is truncated with an ellipsis
# so its row fits; the extension's name and canonical invocation ALWAYS survive
# (a roster that can't name an extension can't route to it — the §5.4
# distinguishability invariant). The total roster budget is derived, not a
# second knob: rows × INDEX_LINE_CAP. Changing this constant is a visible core
# change (§5.4 / §10 item 2).
INDEX_LINE_CAP = 120
_ELLIPSIS = "…"
_ROW_SUFFIX = " |"


def _index_row(name_cell, invs, purpose):
    """One roster row, hard-capped at INDEX_LINE_CAP at generation (§5.4). The
    name cell and invocations are the routing identity and always survive; only
    the purpose is truncated (with an ellipsis) to fit — or dropped entirely if
    the identity alone already fills the line. Never wraps, never drops a row."""
    prefix = f"| {name_cell} | {', '.join(invs)} | "
    room = INDEX_LINE_CAP - len(prefix) - len(_ROW_SUFFIX)
    if room <= 0:
        purpose = ""
    elif len(purpose) > room:
        purpose = purpose[:room - 1] + _ELLIPSIS
    return f"{prefix}{purpose}{_ROW_SUFFIX}"


def extensions_index_body(exts, aliases=None):
    """The index table body: one row per enabled extension. No absolute paths so
    it is deterministic across clones (§5.4)."""
    aliases = aliases or {}
    if not exts:
        return "_No extensions enabled._"
    rows = ["| Extension | Commands | Purpose |", "|---|---|---|"]
    for e in sorted(exts, key=lambda x: x["name"]):
        name = e["name"]
        invs = []
        for c in (e["manifest"].get("contributes") or {}).get("commands") or []:
            if isinstance(c, dict) and c.get("command"):
                invs.append(f"`{_ext_invocation(name, c['command'], aliases)}`")
        # Degraded marker (§7, AC3) so Ada sees it at G0_PRECHECK. Only annotated
        # when degraded, so a healthy roster is byte-identical to before.
        cell = f"`{_cell(name)}`"
        if e.get("degraded"):
            miss = ", ".join(m["bin"] for m in (e.get("missing_tools") or []) if m.get("bin"))
            cell += f" ⚠️ **degraded** (missing: {_cell(miss)})"
        rows.append(_index_row(cell, invs, _cell(e["manifest"].get("description", ""))))
    return "\n".join(rows)


_INDEX_HEADER = (
    "# Extensions Index (generated local state — do not edit or commit)\n\n"
    "Machine-generated roster of the extensions **enabled for this project** —\n"
    "the one place Ada consults at `G0_PRECHECK` to learn which extension commands\n"
    "exist without any core prose changing. Rewritten on every scan/enable\n"
    "(`scripts/extensions.py`); lives under `.fab7/sdlc/` (run state), never committed.\n\n"
)


def write_index(report, project_root=None):
    """Write the extensions index to `.fab7/sdlc/extensions-index.md`. No-op
    (returns None) when `.fab7/sdlc/` does not exist yet (pre-init): the index is
    run state, and a consumer treats its absence as "no roster — scan directly".
    Atomic (write-temp + rename). Returns the path written, or None."""
    pr = os.path.abspath(project_root or _find_project_root())
    d = os.path.join(pr, ".fab7/sdlc")
    if not os.path.isdir(d):
        return None
    content = _INDEX_HEADER + extensions_index_body(report["enabled"], report.get("aliases")) + "\n"
    p = index_path(pr)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(content)
    os.replace(tmp, p)
    return p


# --------------------------------------------------------------------------- #
# Degraded telemetry (§7, AC5) — a scan appends one `extension_degraded` line to
# `.fab7/sdlc/events.jsonl` per extension ENTERING or LEAVING the degraded state
# since the last scan. The event log is the append-only substrate we already own,
# so it is also the memory of the previous scan's state: the believed-degraded
# set is reconstructed from the most recent event per extension (no extra state
# file). Emission is BEST-EFFORT — a missing/unwritable log, an absent events
# module, or a bad append is swallowed, because degradation reporting must never
# block the run by itself.
# --------------------------------------------------------------------------- #
def _events_path(project_root):
    return os.path.join(os.path.abspath(project_root), ".fab7/sdlc", "events.jsonl")


def _emit_degraded_transitions(project_root, degraded, enabled):
    """Append an events.jsonl line for each extension whose degraded state changed
    since the last scan. No-op when `.fab7/sdlc/` is absent (pre-init) or on any
    telemetry error."""
    pr = os.path.abspath(project_root)
    if not os.path.isdir(os.path.join(pr, ".fab7/sdlc")):
        return
    try:
        import events as ev  # noqa: PLC0415 - lazy: telemetry is best-effort
        path = _events_path(pr)
        last = {}
        for r in ev.read_all(path):
            if r.get("event") == "extension_degraded" and r.get("ext"):
                last[r["ext"]] = r.get("to")
        prior = {name for name, to in last.items() if to == "degraded"}
        detail = {e["name"]: (e.get("missing_tools") or []) for e in enabled}
        for name in sorted(degraded - prior):          # entered degraded
            tool = (detail.get(name) or [{}])[0].get("bin")
            ev.append({"event": "extension_degraded", "ext": name, "to": "degraded",
                       "tool": tool}, path=path)
        for name in sorted(prior - degraded):          # left degraded (recovered or disabled)
            ev.append({"event": "extension_degraded", "ext": name, "to": "ok"}, path=path)
    except Exception:  # noqa: BLE001 - a telemetry failure never blocks a scan (§7)
        return


def _emit_check_event(project_root, result):
    """Best-effort telemetry for one executed strengthening check (AC4). Records
    a `validation` event (command + result), so the run is queryable without a
    new event type. NEVER load-bearing — any failure (no log dir, absent events
    module, invalid event) is swallowed; the check's verdict already stands."""
    pr = os.path.abspath(project_root)
    if not os.path.isdir(os.path.join(pr, ".fab7/sdlc")):
        return
    try:
        import events as ev  # noqa: PLC0415 - lazy: telemetry is best-effort
        ev.append({"event": "validation",
                   "command": result.get("cmd") or "(no command)",
                   "result": result["status"], "gate": result.get("gate"),
                   "ext": result.get("ext"), "reason": result.get("reason")},
                  path=_events_path(pr))
    except Exception:  # noqa: BLE001 - a telemetry failure never blocks a run (§7)
        return


def _emit_envelope(project_root, event, subject, instance, actor, outcome=None):
    """Best-effort v2 envelope emission for a lifecycle transition (STORY-017,
    docs/architecture.md §8). Core is the only emitter of the mechanical core
    events `scan:completed` / `extension:enabled` / `extension:disabled`. NEVER
    load-bearing — a missing/unwritable log, an absent events module, or a
    rejected event is swallowed: the transition it records already stands."""
    pr = os.path.abspath(project_root)
    if not os.path.isdir(os.path.join(pr, ".fab7/sdlc")):
        return
    try:
        import events as ev  # noqa: PLC0415 - lazy: telemetry is best-effort
        ev.emit(event, subject, instance, actor, outcome, path=_events_path(pr))
    except Exception:  # noqa: BLE001 - a telemetry failure never blocks the lifecycle
        return


# --------------------------------------------------------------------------- #
# Top-level: scan -> enable -> degraded -> aliases -> slots -> resolver
# --------------------------------------------------------------------------- #
def load(project_root=None, roots=None, persist=True, env=None):
    pr = os.path.abspath(project_root or _find_project_root())
    roots = roots or default_roots(pr)
    config = load_config(pr)
    exts = apply_enablement(scan(roots), config, env)
    enabled = [e for e in exts if e["enabled"]]
    degraded = detect_degraded(enabled, env)   # annotates each enabled ext in place (§7)
    aliases, contested, denies, changed = resolve_aliases(enabled, config, core_command_names())
    slots, contested_slots = resolve_slots(enabled)
    evidence_grants, contested_evidence, evidence_denies, ev_changed = \
        resolve_evidence_grants(enabled, config)
    if persist and (changed or ev_changed):
        config.setdefault("version", 1)
        # Only materialize each grant map once it actually holds a grant, so a
        # project that materializes one map never gains an empty sibling key.
        if aliases:
            config["aliases"] = aliases
        if evidence_grants:
            config["evidence_grants"] = evidence_grants
        save_config(config, pr)
    report = {"all": exts, "enabled": enabled, "aliases": aliases,
              "contested": contested, "denies": denies,
              "slots": slots, "contested_slots": contested_slots,
              "evidence_grants": evidence_grants,
              "contested_evidence": contested_evidence,
              "evidence_denies": evidence_denies,
              "degraded": sorted(degraded),
              "degraded_detail": {e["name"]: e["missing_tools"]
                                  for e in enabled if e.get("degraded")},
              # Per-contribution degradation (§3, FOLLOWUP-EXT-10): the extension
              # is otherwise healthy, only these targets are dormant.
              "scope_degraded": {e["name"]: {"missing": e["missing_tools"],
                                             "targets": e["degraded_targets"]}
                                 for e in enabled
                                 if e.get("degraded_targets") and not e.get("degraded")},
              "unknown_inputs": unknown_evidence_inputs(enabled)}
    if persist:  # index + telemetry are regenerated run state — refresh on every scan
        _emit_degraded_transitions(pr, degraded, enabled)
        _emit_envelope(pr, "scan:completed", "scan:all",
                       os.environ.get("FAB7_SDLC_RUN_ID", "adhoc"), "core",
                       {"enabled": sorted(e["name"] for e in enabled),
                        "degraded": sorted(degraded)})
        write_index(report, pr)
    return Resolver(enabled, aliases, slots, evidence_grants,
                    contested_evidence, degraded), report


def contributed_risk_rules(project_root=None, env=None, resolver=None):
    """Enabled extensions' contributed rubric rules (config:risk-rubric /
    contribute-rule), in extension-name order, as `{ext, name, paths, keywords}`
    — the raise-only knowledge risk.py merges after core rules (STORY-021 FR-11).
    A DISABLED extension is never in the enabled set, so its rules never load; a
    DEGRADED one keeps its rules (static data, no binary to miss — contribute-rule
    is not in _DORMANT_WHEN_DEGRADED). Read-only: `load(persist=False)` scans but
    writes nothing. Fail-open — if the extension mechanism is unavailable or errors,
    risk assessment proceeds on core rules alone rather than crash the risk gate;
    the no-extension result is then byte-identical to a core-only tree (NFR parity).
    `resolver` may be injected (tests); otherwise one is loaded."""
    try:
        if resolver is None:
            resolver, _ = load(project_root=project_root, persist=False, env=env)
        out = []
        for d in resolver.decorations("config:risk-rubric", "contribute-rule"):
            p = d.get("payload") or {}
            out.append({"ext": d["ext"], "name": p.get("name"),
                        "paths": p.get("paths"), "keywords": p.get("keywords")})
        return out
    except Exception:  # noqa: BLE001 - a broken/absent mechanism must not break risk assessment
        return []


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
    load(pr, roots=roots, persist=True)   # refresh the generated index to reflect this enable (§5.4)
    _emit_envelope(pr, "extension:enabled", f"extension:{name}", name,
                   decided_by or "core",
                   {"tier": ext.get("tier"), "root_kind": ext.get("root_kind")})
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
    load(pr, roots=roots, persist=True)   # refresh the generated index to reflect this disable (§5.4)
    _emit_envelope(pr, "extension:disabled", f"extension:{name}", name, "core",
                   {"root_kind": ext.get("root_kind")} if ext else None)
    return teardown


# --------------------------------------------------------------------------- #
# Conformance suite (docs/extensions.md §12; STORY-024 / FR-14) — L0..L4 as ONE
# entry point an author runs to learn how far an extension is from shippable, the
# SAME bar CI enforces for the bundled set. Static levels (L0-L2) NEVER execute
# extension code — the manifest + core's own socket registry go in, a verdict
# comes out. L3/L4 EXECUTE extension code and are §7 trust-gated (bundled, or
# explicit --force) and sandboxed (a temp scan root under a temp FAB7_SDLC_HOME +
# temp project), never touching the live project or user state. conform REPORTS;
# it never mutates the extension or real project state (outside its sandbox).
# --------------------------------------------------------------------------- #
# Core modules an extension's scripts/ must never import (§4.5 copy-with-skill:
# an ext is standalone code; a core import couples it to internals that move).
_CORE_MODULES = ("adaptation", "events", "extensions", "gen", "ledger_cas",
                 "manage_hooks", "registry", "risk", "run_evals", "validate_artifacts")
# The §12 package layout: the only entries a source-only ext folder carries.
_CONFORM_ALLOWED_TOP = {"extension.yaml", "README.md", "skill", "tasks",
                        "scripts", "config", "tests", "evals", ".gitignore"}
# A bare relative `scripts/` self-reference (§4.5 rule 1) — `scripts/` NOT
# preceded by a word char, `/`, or `}`, so `{ext}/scripts/` and `a/b/scripts/`
# are fine, ` scripts/x.py` at a token boundary is flagged.
_RE_BARE_SCRIPTS = re.compile(r"(?<![\w/}])scripts/")
_RE_CORE_IMPORT = re.compile(r"^\s*(?:from|import)\s+(" + "|".join(_CORE_MODULES) + r")\b")
# A write sink (open-for-write, mkdir, write/write_text/bytes, shutil copy/move).
# `,\s*['"][wax]...['"]\s*\)` matches the write-mode arg of open() even when the
# path expression carries nested parens (`open(join(dirname(__file__),'x'),'w')`).
_RE_WRITE_SINK = re.compile(
    r"os\.makedirs\s*\(|\.mkdir\s*\(|\.write_text\s*\(|\.write_bytes\s*\(|"
    r"\.write\s*\(|shutil\.(?:copy|copytree|move)\b|"
    r"\bopen\s*\([^)]*['\"][wax]|,\s*['\"][wax]b?\+?['\"]\s*\)")


def _chk(name, ok, detail=""):
    return {"name": name, "status": "pass" if ok else "fail", "detail": detail}


def _skip(name, detail=""):
    return {"name": name, "status": "skip", "detail": detail}


def _level(level, title, checks, mandatory, ran=True):
    if not ran:
        status = "skip"
    elif any(c["status"] == "fail" for c in checks):
        status = "fail"
    else:
        status = "pass"
    return {"level": level, "name": title, "checks": checks,
            "mandatory": bool(mandatory), "status": status}


def _iter_files(root, exts):
    """Every file under `root` with a suffix in `exts` (a tuple, or None for all),
    __pycache__ pruned, deterministic order."""
    if not os.path.isdir(root):
        return
    for dp, dn, fn in os.walk(root):
        dn[:] = sorted(d for d in dn if d != "__pycache__")
        for f in sorted(fn):
            if exts is None or f.endswith(exts):
                yield os.path.join(dp, f)


def _read_lines(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.readlines()
    except (OSError, UnicodeError):
        return []


def _is_sha_pinned(source):
    """A non-bundled `source` must pin to a git sha: `<ref>@<7-40 hex>` (§8)."""
    if not isinstance(source, str) or "@" not in source:
        return False
    return bool(re.fullmatch(r"[0-9a-fA-F]{7,40}", source.rsplit("@", 1)[1].strip()))


# --- L0 manifest (static) -------------------------------------------------- #
def _conform_l0(ext):
    checks = []
    probs = ext.get("problems") or []
    checks.append(_chk("manifest passes --type extension", not probs,
                       "; ".join(probs[:4]) if probs else "valid"))
    manifest = ext.get("manifest") or {}
    rc = manifest.get("requires_core")
    cv = core_version()
    if rc:
        ok = satisfies(cv, rc)
        checks.append(_chk(f"requires_core {rc!r} satisfiable by core {cv}", ok,
                           "" if ok else f"core {cv} does not satisfy {rc!r} (§8)"))
    else:
        checks.append(_chk("requires_core satisfiable", True,
                           f"none declared — matches any core (current {cv}) (§8)"))
    if ext["root_kind"] == "bundled":
        checks.append(_skip("source sha-pinned",
                            "bundled: version-locked to the skill release, no sha pin (§8)"))
    else:
        src = manifest.get("source")
        checks.append(_chk("source sha-pinned (non-bundled)", _is_sha_pinned(src),
                           f"source={src!r}; a non-bundled manifest must pin source to a "
                           f"sha ('<ref>@<hex-sha>', §8)"))
    return _level("L0", "manifest", checks, mandatory=True)


# --- L1 hygiene (static) --------------------------------------------------- #
def _conform_l1(ext):
    root = ext["path"]
    checks = []
    bare = []
    for sub in ("tasks", "skill"):
        for f in _iter_files(os.path.join(root, sub), (".md",)):
            for i, line in enumerate(_read_lines(f), 1):
                if _RE_BARE_SCRIPTS.search(line):
                    bare.append(f"{os.path.relpath(f, root)}:{i}")
    checks.append(_chk("{ext} path lint (no bare relative scripts/ self-ref)", not bare,
                       "; ".join(bare[:6]) if bare
                       else "task/skill self-refs go through {ext}/ (§4.5 rule 1)"))
    stray = []
    if os.path.isdir(root):
        for entry in sorted(os.listdir(root)):
            if entry == "__pycache__" or entry.endswith(".pyc"):
                continue
            if entry not in _CONFORM_ALLOWED_TOP:
                stray.append(entry)
    for dp, _dn, _fn in os.walk(root):
        if os.path.basename(dp) == ".fab7":
            stray.append(os.path.relpath(dp, root))
    checks.append(_chk("state-dir lint (only source tracked in ext folder)", not stray,
                       ("unexpected: " + ", ".join(sorted(set(stray))[:6])) if stray
                       else "only §12 source entries present (§4.5 rule 2)"))
    selfw = []
    for f in _iter_files(os.path.join(root, "scripts"), (".py",)):
        for i, line in enumerate(_read_lines(f), 1):
            if _RE_WRITE_SINK.search(line) and ("{ext}" in line or "__file__" in line):
                selfw.append(f"{os.path.relpath(f, root)}:{i}")
    checks.append(_chk("state-dir lint (no code writes into the ext folder)", not selfw,
                       "; ".join(selfw[:6]) if selfw
                       else "writes target state dirs, not {ext}/__file__ (§4.5 rule 2)"))
    coreimp = []
    for f in _iter_files(os.path.join(root, "scripts"), (".py",)):
        for i, line in enumerate(_read_lines(f), 1):
            m = _RE_CORE_IMPORT.match(line)
            if m:
                coreimp.append(f"{os.path.relpath(f, root)}:{i} imports {m.group(1)}")
    checks.append(_chk("no core-module imports in scripts/", not coreimp,
                       "; ".join(coreimp[:6]) if coreimp else "scripts/ import no core module"))
    return _level("L1", "hygiene", checks, mandatory=True)


# --- L2 algebra (static) --------------------------------------------------- #
def _conform_l2(ext):
    checks = []
    manifest = ext.get("manifest") or {}
    name = ext["name"]
    tier = va._as_int(manifest.get("trust_tier"))
    norm = normalize_manifest({"name": name, "manifest": manifest, "path": ext["path"]})
    rows_by_addr = {r["address"]: r["modes"] for r in points_rows()}
    skill_dir = str((manifest.get("contributes") or {}).get("skill") or "").rstrip("/")
    core_blocks = core_template_blocks()
    if not norm["decorations"] and not norm["hooks"]:
        return _level("L2", "algebra",
                      [_skip("decoration algebra", "manifest declares no decorations")],
                      mandatory=True)
    for d in norm["decorations"]:
        probs = check_decoration(d["target"], d["mode"], tier, rows_by_addr)
        if not probs and d["mode"] == "append-items":
            probs = check_append_items(d["target"], d["payload"])
        if not probs and d["mode"] == "register":
            probs = check_templates(d["target"], d["payload"], name, skill_dir, core_blocks)
        if not probs and d["mode"] == "contribute-rule":
            probs = check_risk_rules(d["target"], d["payload"])
        checks.append(_chk(f"{d['target']} / {d['mode']}", not probs,
                           "; ".join(probs) if probs else "legal vs points registry"))
    for h in norm["hooks"]:
        probs = check_hook_record(name, h)
        checks.append(_chk(f"hook on {h.get('on')!r} / {h.get('verb')}", not probs,
                           "; ".join(probs) if probs else "legal §8 hook record"))
    return _level("L2", "algebra", checks, mandatory=True)


# --- L3 behavior (executes ext code; sandboxed) ---------------------------- #
def _skill_headings(root):
    out = []
    for f in _iter_files(os.path.join(root, "skill"), (".md",)):
        for line in _read_lines(f):
            m = re.match(r"#{1,6}\s+(.+?)\s*$", line)
            if m:
                out.append(m.group(1).strip().lower())
    return out


def _dir_fingerprint(root):
    """Sorted (relpath, sha1) of every file under `root`, transient bytecode
    (__pycache__/*.pyc) excluded — so it detects any real write into the tree."""
    out = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in sorted(fn):
            if f.endswith(".pyc"):
                continue
            p = os.path.join(dp, f)
            try:
                with open(p, "rb") as fh:
                    digest = hashlib.sha1(fh.read()).hexdigest()
            except OSError:
                digest = "?"
            out.append((os.path.relpath(p, root), digest))
    return sorted(out)


def _state_file_set(state_dir):
    if not os.path.isdir(state_dir):
        return set()
    return {os.path.relpath(os.path.join(dp, f), state_dir)
            for dp, _dn, fn in os.walk(state_dir) for f in fn}


def _run_own_tests(tests_dir):
    try:
        p = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", tests_dir, "-q"],
            capture_output=True, text=True, cwd=SKILL_ROOT, timeout=300)
        return p.returncode, (p.stdout + p.stderr)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"could not run tests: {exc}"


def _sandbox_round_trip(ext):
    """Enable then disable the extension inside a throwaway sandbox and confirm the
    round-trip leaves no trace: the ext folder is byte-unchanged (read-only code,
    §4.5 rule 2) and teardown reverses setup (its state dir returns to the
    pre-enable file set). The ext is copied into a temp `bundled` scan root under a
    temp FAB7_SDLC_HOME + temp project, so every setup/teardown write lands in the
    sandbox — the live project and user state are never touched. Returns
    (ok, detail); a sandbox failure is reported, never raised (the stop condition:
    if global state cannot be isolated, surface it — never run teardown against
    real user state)."""
    name = ext["name"]
    tmp = tempfile.mkdtemp(prefix="fab7-conform-")
    saved_home = os.environ.get("FAB7_SDLC_HOME")
    try:
        home = os.path.join(tmp, "home")
        proj = os.path.join(tmp, "proj")
        bundled_root = os.path.join(tmp, "bundled")
        ext_copy = os.path.join(bundled_root, name)
        os.makedirs(os.path.join(proj, ".fab7/sdlc"))
        os.makedirs(bundled_root)
        shutil.copytree(ext["path"], ext_copy,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        # Isolate global state (trust store, user ext root, events) into the
        # sandbox before any enable/disable runs.
        os.environ["FAB7_SDLC_HOME"] = home
        roots = [("bundled", bundled_root),
                 ("user", os.path.join(home, "ext")),
                 ("project", os.path.join(proj, ".fab7/sdlc", "ext"))]
        state_dir = os.path.join(proj, ".fab7/sdlc", "x", name)
        before_ext = _dir_fingerprint(ext_copy)
        before_state = _state_file_set(state_dir)
        _obj, results = enable(name, project_root=proj, decided_by="conform-sandbox", roots=roots)
        setup_ok = all(r.get("returncode") in (0, None) for r in results)
        disable(name, project_root=proj, roots=roots)
        after_ext = _dir_fingerprint(ext_copy)
        after_state = _state_file_set(state_dir)
        problems = []
        if not setup_ok:
            problems.append("setup did not succeed in the sandbox")
        if before_ext != after_ext:
            problems.append("ext folder changed during enable/disable — not read-only (§4.5 rule 2)")
        leaked = after_state - before_state
        if leaked:
            problems.append(f"teardown left state behind: {sorted(leaked)[:4]}")
        if problems:
            return False, "; ".join(problems)
        return True, "ext folder byte-unchanged; teardown reversed setup"
    except Exception as exc:  # noqa: BLE001 - a sandbox failure is a conformance failure, reported
        return False, f"sandbox round-trip error: {exc}"
    finally:
        if saved_home is None:
            os.environ.pop("FAB7_SDLC_HOME", None)
        else:
            os.environ["FAB7_SDLC_HOME"] = saved_home
        shutil.rmtree(tmp, ignore_errors=True)


def _conform_l3(ext):
    root = ext["path"]
    checks = []
    heads = _skill_headings(root)
    degraded_heads = [h for h in heads if "degrad" in h]
    checks.append(_chk("skill/SKILL.md has a Degraded path section", bool(degraded_heads),
                       "; ".join(degraded_heads) if degraded_heads
                       else "no skill heading names a degraded/fallback path (§12)"))
    rt_ok, rt_detail = _sandbox_round_trip(ext)
    checks.append(_chk("enable->disable round-trip leaves no trace (sandboxed)", rt_ok, rt_detail))
    tests_dir = os.path.join(root, "tests")
    if os.path.isdir(tests_dir):
        rc, out = _run_own_tests(tests_dir)
        checks.append(_chk("extension's own tests green", rc == 0,
                           "own test suite passed" if rc == 0 else out.strip()[-400:]))
    else:
        checks.append(_chk("extension's own tests green", False,
                           "no tests/ dir — an extension carries its own tests (§10 q4)"))
    return _level("L3", "behavior", checks, mandatory=True)


# --- L4 evals (executes ext eval cases) ------------------------------------ #
def _run_ext_evals(evals_dir):
    """Run an extension's eval cases with the SAME machinery as core (run_evals'
    static check runner) over `<ext>/evals/evals.json` + `<ext>/evals/golden/<id>/`
    — builder's call, recorded: reuse the core harness so authors learn ONE eval
    format and core owns ONE check implementation, rather than a per-ext harness.
    Returns (ok, detail)."""
    try:
        import run_evals as re_mod  # scripts/ already on sys.path
    except Exception as exc:  # noqa: BLE001
        return False, f"eval harness unavailable: {exc}"
    try:
        with open(os.path.join(evals_dir, "evals.json"), encoding="utf-8") as fh:
            cases = json.load(fh).get("evals") or []
    except Exception as exc:  # noqa: BLE001
        return False, f"could not read evals.json: {exc}"
    runnable = [c for c in cases if c.get("checks")]
    if not runnable:
        return False, ("evals.json has no case with encoded `checks` — an eval is a "
                       "regression, not prose (§12/§10.2)")
    golden = os.path.join(evals_dir, "golden")
    npass = nfail = 0
    fails = []
    for case in runnable:
        cid = str(case.get("id"))
        base = os.path.join(golden, cid)
        if not os.path.isdir(base):
            nfail += 1
            fails.append(f"case {cid}: no golden tree under evals/golden/{cid}/")
            continue
        out_txt = None
        cap = os.path.join(base, "output.txt")
        if os.path.isfile(cap):
            out_txt = "".join(_read_lines(cap))  # "" for an empty file, never a list
        for ok, desc in re_mod.run_case(case, base, out_txt):
            if ok is False:
                nfail += 1
                fails.append(f"case {cid}: {desc}")
            elif ok is True:
                npass += 1
    ok = nfail == 0 and npass > 0
    detail = (f"{npass} eval check(s) passed" if ok
              else "; ".join(fails[:5]) or "no passing eval checks")
    return ok, detail


def _conform_l4(ext, mandatory):
    evals_dir = os.path.join(ext["path"], "evals")
    where = "mandatory for bundled" if mandatory else "informational"
    if not os.path.isfile(os.path.join(evals_dir, "evals.json")):
        return _level("L4", "evals",
                      [_chk("extension eval cases present and passing", False,
                            f"no evals/evals.json — L4 expects extension eval cases "
                            f"({where}, §12)")],
                      mandatory=mandatory)
    ok, detail = _run_ext_evals(evals_dir)
    return _level("L4", "evals",
                  [_chk("extension eval cases present and passing", ok, detail)],
                  mandatory=mandatory)


# --- orchestrator ---------------------------------------------------------- #
def _load_ext_record(path):
    """Build an ext record from a not-yet-registered tree (`--path`), root_kind
    'path' (untrusted unless --force)."""
    p = os.path.abspath(path)
    man = os.path.join(p, "extension.yaml")
    if not os.path.isfile(man):
        return {"name": os.path.basename(p), "root_kind": "path", "path": p,
                "manifest": {}, "tier": None, "valid": False,
                "problems": [f"no extension.yaml under {path}"]}
    problems = va.validate_one(man, "extension")
    try:
        manifest = va.load_data(man) or {}
    except Exception:  # noqa: BLE001
        manifest = {}
    if not isinstance(manifest, dict):
        manifest = {}
    return {"name": manifest.get("name") or os.path.basename(p), "root_kind": "path",
            "path": p, "manifest": manifest, "tier": va._as_int(manifest.get("trust_tier")),
            "valid": not problems, "problems": problems}


def _conform_target(name=None, path=None, project_root=None, roots=None):
    if path:
        return _load_ext_record(path)
    if not name:
        return None
    pr = os.path.abspath(project_root or _find_project_root())
    for e in scan(roots or default_roots(pr)):
        if e["name"] == name:
            return e
    return None


def conform(name=None, path=None, project_root=None, roots=None, force=False):
    """Run the L0-L4 conformance suite for one extension (§12, FR-14). Returns
    {name, path, root_kind, trusted, forced, levels:[...], exit_code}. Static
    levels (L0-L2) never execute extension code; L3/L4 execute it and run only for
    a TRUSTED root (bundled) or with explicit --force (§7). exit_code is non-zero
    iff a MANDATORY level fails — L0-L2 always mandatory; L3 mandatory when it runs;
    L4 mandatory for the bundled root (brian 2026-07-07), informational elsewhere."""
    ext = _conform_target(name, path, project_root, roots)
    if ext is None:
        return {"name": name, "error": f"extension not found: {name}",
                "exit_code": 2, "levels": []}
    trusted = ext["root_kind"] == "bundled"
    run_exec = trusted or force
    levels = [_conform_l0(ext), _conform_l1(ext), _conform_l2(ext)]
    if run_exec:
        levels.append(_conform_l3(ext))
        levels.append(_conform_l4(ext, mandatory=(ext["root_kind"] == "bundled")))
    else:
        why = (f"untrusted {ext['root_kind']}-root extension — executing its code needs "
               f"explicit --force (§7 trust ladder); ran L0-L2 only")
        levels.append(_level("L3", "behavior", [_skip("behavior checks", why)],
                             mandatory=False, ran=False))
        levels.append(_level("L4", "evals", [_skip("eval cases", why)],
                             mandatory=False, ran=False))
    exit_code = 1 if any(lv["mandatory"] and lv["status"] == "fail" for lv in levels) else 0
    return {"name": ext["name"], "path": ext["path"], "root_kind": ext["root_kind"],
            "trusted": trusted, "forced": bool(force and not trusted),
            "levels": levels, "exit_code": exit_code}


# --------------------------------------------------------------------------- #
# Scaffold templates. Column-0 strings carrying only `__NAME__` / `__UNDER__` /
# `__SOURCE__` placeholders, so every `{ext}` / `{a}` / `{paths}` and YAML inline
# mapping stays literal in the emitted files. _SHARED_FILES land in both shapes.
# --------------------------------------------------------------------------- #
_README = """\
# __NAME__ (fab7-sdlc extension)

Scaffolded by `extensions.py scaffold` (docs/extensions.md §12). This is a
working, CONFORMING starting point — edit it into your real extension.

## The contract (three sentences, §12)

1. Reference your own files through `{ext}` (§4.5).
2. Write state only under `.fab7/sdlc/x/__NAME__/` (never inside this folder).
3. Decorations may add rigor and capability, never remove either (§5.0).

## Prove it still conforms

    python3 <core>/scripts/extensions.py conform --path . --force

`--force` runs the behavior levels (L3/L4) on this untrusted path root; drop it
to run the static levels only. A bundled extension (under the skill's `ext/`) is
trusted and runs every level without `--force`.
"""

_GITIGNORE = "__pycache__/\n*.pyc\n"

_EVALS_JSON = """\
{
  "evals": [
    {
      "id": 1,
      "name": "__NAME__-smoke",
      "prompt": "Scaffold smoke: the extension's marker artifact is present.",
      "checks": [
        {"type": "artifact_exists", "path": "marker.txt"}
      ]
    }
  ]
}
"""

_EVAL_MARKER = "ok\n"

_TEST_PY = '''\
"""Own tests for the __NAME__ extension + a conformance invocation (§12).

An extension carries its own tests and they gate its CI (docs/extensions.md
§10 q4). The conformance test runs core's static levels over THIS tree when core
is reachable (a checkout / the bundled skill) and skips otherwise, so this file
is always importable — core is never imported at module load.
"""
import os
import subprocess
import sys
import unittest

EXT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(EXT_ROOT, "extension.yaml")


def _core_extensions_py():
    """Nearest `scripts/extensions.py` (core) walking up from this file, or None."""
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        cand = os.path.join(d, "scripts", "extensions.py")
        if os.path.isfile(cand):
            return cand
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


class TestManifestPresent(unittest.TestCase):
    def test_manifest_declares_this_extension(self):
        with open(MANIFEST, encoding="utf-8") as fh:
            self.assertIn("name: __NAME__", fh.read())


class TestConformance(unittest.TestCase):
    def test_static_levels_pass(self):
        core = _core_extensions_py()
        if not core:
            self.skipTest("core scripts/extensions.py not reachable from this tree")
        with open(MANIFEST, encoding="utf-8") as fh:
            if "@bundled" in fh.read():
                self.skipTest("bundled tree: conform by name in CI, not via --path")
        # Static levels only (no --force): L0-L2 never execute extension code, so
        # this is safe to run from inside the extension's own suite (no recursion).
        p = subprocess.run([sys.executable, core, "conform", "--path", EXT_ROOT],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
'''

_SHARED_FILES = {
    "README.md": _README,
    ".gitignore": _GITIGNORE,
    "evals/evals.json": _EVALS_JSON,
    "evals/golden/1/marker.txt": _EVAL_MARKER,
    "tests/test___UNDER__.py": _TEST_PY,
}

# --- provider pole (the minimal T1 shape) ---------------------------------- #
_PROVIDER_MANIFEST = """\
name: __NAME__
version: 0.1.0
description: "__NAME__: <one line — the capability this provider binds>"
requires_core: ">=0.1"
trust_tier: 1                       # T1: commands + T0 knowledge, no setup/hook code (§7)
source: "__SOURCE__"

requires_tools:
  - {bin: your-provider-cli, install_url: "https://example.com/your-provider-cli", optional: true}

provides: [discovery-provider]      # the shipped capability slot (§5.6): core prose asks for
                                    # "the enabled discovery provider" by slot, never by name.
                                    # Fill whichever slot core exposes for your capability.

contributes:
  commands:
    - {persona: capability_scout, command: __NAME__,        task: tasks/__NAME__.md,        alias: flat}
    - {persona: capability_scout, command: __NAME__-status, task: tasks/__NAME__-status.md, alias: flat}
  skill: skill/                     # agent-facing knowledge (§5.4)
"""

_PROVIDER_SKILL = """\
---
name: __NAME__
description: "Provider extension scaffolded for fab7-sdlc (§12)"
---

# __NAME__ (fab7-sdlc extension)

A T1 **provider**: it fills a capability slot and adds a command or two for
Scout — no setup, no hook code (§12, the minimal T1 pole).

## Commands (Scout)

- `__NAME__` — <what it does>. Task: `{ext}/tasks/__NAME__.md`.
- `__NAME__-status` — report provider readiness. Task: `{ext}/tasks/__NAME__-status.md`.

## What it provides

Fills the `discovery-provider` capability slot (§5.6): core asks for it by slot,
never by name, so swapping providers is a config change, not a prose edit.

## Degraded path

When the provider tool is missing (`requires_tools`, optional), the extension is
DEGRADED: the slot it fills reads empty and its slot-backed decorations go
dormant, so consumers take their documented fallback. The commands stay invocable
and report the gap themselves — the run continues at the core floor, never
silently (§7).
"""

_PROVIDER_TASK = """\
# Task: __NAME__

**Persona:** Scout (Capability Scout)
**Command:** `__NAME__`
**Output:** the provider's result + Worker Result Contract

## Purpose

<One line: the capability this command surfaces.>

## Procedure

1. Check readiness: `python3 {ext}/scripts/provider.py check`. If the provider
   tool is missing, report the degraded path (skill/SKILL.md) and stop.
2. Run the provider: `python3 {ext}/scripts/provider.py run --query <q>`.
3. Return the result as evidence — a PROPOSAL for a human decision, never an
   auto-applied change.
"""

_PROVIDER_STATUS_TASK = """\
# Task: __NAME__-status

**Persona:** Scout (Capability Scout)
**Command:** `__NAME__-status`
**Output:** provider readiness + Worker Result Contract

## Procedure

1. Run `python3 {ext}/scripts/provider.py check`.
2. Report `available` or the degraded path (skill/SKILL.md).
"""

_PROVIDER_ENGINE = '''\
#!/usr/bin/env python3
"""__NAME__ provider engine — self-contained, imports no core module (§4.5).

Runtime is `python3 {ext}/scripts/provider.py ...`; only this scripts dir is on
the path, so it stands alone. A provider is read-only: it writes NO state, least
of all into the extension folder (§4.5 rule 2).
"""
from __future__ import annotations

import argparse
import shutil
import sys

TOOL = "your-provider-cli"   # the external binary this provider binds


def available():
    """True when the provider's tool is installed (drives the degraded path)."""
    return shutil.which(TOOL) is not None


def run(query):
    if not available():
        print(f"__NAME__: {TOOL!r} not found — degraded; no results", file=sys.stderr)
        return []
    # Replace with a real call to the provider tool; keep results as proposals.
    return [{"query": query, "result": "example"}]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="report whether the provider tool is available")
    r = sub.add_parser("run", help="run a provider query")
    r.add_argument("--query", default="")
    args = ap.parse_args(argv)
    if args.cmd == "check":
        print("available" if available() else f"degraded: {TOOL!r} not found")
        return 0
    for item in run(args.query):
        print(item)
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

_PROVIDER_CONFIG = """\
# __NAME__ provider defaults (env-overridable, §12). Provider config only —
# state belongs under .fab7/sdlc/x/__NAME__/.
tool: your-provider-cli
timeout_seconds: 30
"""

_PROVIDER_FILES = {
    "extension.yaml": _PROVIDER_MANIFEST,
    "skill/SKILL.md": _PROVIDER_SKILL,
    "tasks/__NAME__.md": _PROVIDER_TASK,
    "tasks/__NAME__-status.md": _PROVIDER_STATUS_TASK,
    "scripts/provider.py": _PROVIDER_ENGINE,
    "config/__NAME__.yaml": _PROVIDER_CONFIG,
}

# --- citizen pole (the full T2 shape) -------------------------------------- #
_CITIZEN_MANIFEST = """\
name: __NAME__
version: 0.1.0
description: "__NAME__: <one line — the capability this citizen adds>"
requires_core: ">=0.1"
trust_tier: 2                       # T2: ships setup/teardown + hook code (§7)
source: "__SOURCE__"

requires_tools:
  - {bin: your-citizen-cli, install_url: "https://example.com/your-citizen-cli", optional: true}

setup:                              # §5.1 — runs at enable, reversed at disable
  questions:
    - {id: mode, prompt: "__NAME__ mode?", options: [basic, full], default: basic}
  run:      ["python3 {ext}/scripts/setup.py --mode {mode}"]
  teardown: ["python3 {ext}/scripts/setup.py --remove"]

contributes:
  commands:
    - {persona: capability_scout, command: __NAME__,       task: tasks/__NAME__.md, alias: flat}
    - {persona: capability_scout, command: __NAME__-flush, task: tasks/flush.md,    alias: flat}
  skill: skill/                     # agent-facing knowledge (§5.4)
  strengthens:
    - {gate: G2_SCOPE, evidence: "__NAME__ scope check",
       check: "python3 {ext}/scripts/engine.py check --a {a} --b {b}"}
    - {input: lessons.graph_anchor,
       command: "python3 {ext}/scripts/engine.py anchor {paths}"}
  artifacts:
    - {path: ".fab7/sdlc/x/__NAME__/report.yaml", type: "__NAME__:report",
       validator: "{ext}/scripts/validate_report.py"}
  checklists:
    - {name: story-dod, items: ["__NAME__: attach the report artifact as DoD evidence"]}
  templates:
    - {name: "__NAME__:report", file: "skill/report-template.md"}
  risk_rules:
    - {name: "touches-__NAME__-state", paths: [".fab7/sdlc/x/__NAME__/**"]}
  hooks:
    # enqueue — a fast internal outbox append (no run): the bridge pattern. The
    # subscriber appends to .fab7/sdlc/x/__NAME__/outbox/ and __NAME__-flush drains
    # it; inbound truth is a proposal routed through Ada, never a silent write.
    - {on: "artifact:written",     verb: enqueue, filter: {type: "__NAME__:report"}}
    - {on: "story:status-changed", verb: enqueue}
    # validate — the one blocking verb: runs only on THIS extension's OWN artifact
    # type, time-bounded by budget_ms (§8).
    - {on: "artifact:written", verb: validate, filter: {type: "__NAME__:report"},
       run: "python3 {ext}/scripts/validate_report.py", budget_ms: 3000}
"""

_CITIZEN_SKILL = """\
---
name: __NAME__
description: "Citizen extension scaffolded for fab7-sdlc (§12)"
---

# __NAME__ (fab7-sdlc extension)

A T2 **citizen**: it ships setup/teardown and hook code and works one example of
every other socket class (§12, the full T2 pole) — commands, gate
strengthening, evidence, its own artifact type + validator, a checklist item, a
namespaced template, a raise-only risk rule, and hook subscriptions. (Filling a
capability slot is the provider pole — see the `provider` scaffold.)

## Commands (Scout)

- `__NAME__` — <what it does>. Task: `{ext}/tasks/__NAME__.md`.
- `__NAME__-flush` — drain the outbox (the bridge pattern). Task: `{ext}/tasks/flush.md`.

## What it strengthens

- Gate `G2_SCOPE`: `{ext}/scripts/engine.py check` adds a scope check on top of
  the core floor (additive, fail-closed — a crash blocks, §6).
- Evidence `lessons.graph_anchor`: `{ext}/scripts/engine.py anchor` supplies the
  input (additive — coexists with other providers).

## Artifacts

Owns the `__NAME__:report` type under `.fab7/sdlc/x/__NAME__/report.yaml`,
validated by `{ext}/scripts/validate_report.py` (a `validate` hook runs it on
write, §8). Registers the namespaced `__NAME__:report` template
(skill/report-template.md; core template names stay unshadowable, §5.8).

## Outbox / bridge pattern

`enqueue` hooks append to `.fab7/sdlc/x/__NAME__/outbox/` on `artifact:written`
and `story:status-changed`; `__NAME__-flush` drains it. Inbound truth is a
PROPOSAL routed through Ada — never a silent ledger write (§11).

## Degraded path

When the citizen's tool is missing (`requires_tools`, optional), it is DEGRADED:
its gate check is skipped-with-log (the gate keeps its core floor, never a silent
pass) and its evidence reads empty, so consumers take the documented fallback.
Commands stay invocable and report the gap (§7).
"""

_CITIZEN_REPORT_TEMPLATE = """\
# __NAME__ report

<!-- The `__NAME__:report` template (§5.8). Namespaced; core template names are
     unshadowable. Copy this skeleton when producing a report artifact. -->

summary: <one line>
status: <draft | ready>
"""

_CITIZEN_TASK = """\
# Task: __NAME__

**Persona:** Scout (Capability Scout)
**Command:** `__NAME__`
**Output:** a `__NAME__:report` artifact + Worker Result Contract

## Purpose

<One line: the capability this command adds.>

## Procedure

1. Produce the report under `.fab7/sdlc/x/__NAME__/report.yaml` (the
   `__NAME__:report` type; the `validate` hook checks it on write).
2. Attach it as evidence — a PROPOSAL for a human decision, never an auto-applied
   change.
"""

_CITIZEN_FLUSH_TASK = """\
# Task: __NAME__-flush

**Persona:** Scout (Capability Scout)
**Command:** `__NAME__-flush`
**Output:** drained outbox entries + Worker Result Contract

## Purpose

Drain `.fab7/sdlc/x/__NAME__/outbox/` — the entries the `enqueue` hooks appended
on `artifact:written` / `story:status-changed` (the bridge pattern).

## Procedure

1. Run `python3 {ext}/scripts/engine.py flush`.
2. Route each entry as a PROPOSAL through Ada — never a silent ledger write (§11).
"""

_CITIZEN_SETUP = '''\
#!/usr/bin/env python3
"""__NAME__ setup / teardown (§5.1). Runs at ENABLE, reversed at DISABLE.

Records the chosen mode into the extension's project state dir so the engine
resolves it later; teardown reverses EXACTLY what setup wrote, leaving no residue.
State is written under `.fab7/sdlc/x/__NAME__/` relative to the current working
directory (the enable runner sets cwd to the project root, §5.1) — NEVER inside
the extension folder (§4.5 rule 2).

    setup.py --mode <basic|full|...>   # setup
    setup.py --remove                   # teardown
"""
from __future__ import annotations

import argparse
import os
import sys

STATE_DIR = os.path.join(".fab7/sdlc", "x", "__NAME__")
MODE_FILE = os.path.join(STATE_DIR, "mode")


def do_setup(mode):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(MODE_FILE, "w", encoding="utf-8") as fh:
        fh.write((mode or "basic").strip() + "\\n")
    print(f"__NAME__: mode recorded ({mode or 'basic'}) at {MODE_FILE}")
    return 0


def do_teardown():
    if os.path.isfile(MODE_FILE):
        os.remove(MODE_FILE)
    # Remove state dirs only if setup's file was the sole occupant — never destroy
    # a user's accumulated state (e.g. an undrained outbox).
    for d in (STATE_DIR, os.path.dirname(STATE_DIR)):
        if os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
    print("__NAME__: mode removed (teardown complete)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mode")
    ap.add_argument("--remove", action="store_true")
    args = ap.parse_args(argv)
    return do_teardown() if args.remove else do_setup(args.mode)


if __name__ == "__main__":
    sys.exit(main())
'''

_CITIZEN_ENGINE = '''\
#!/usr/bin/env python3
"""__NAME__ engine — self-contained, imports no core module (§4.5).

Runtime is `python3 {ext}/scripts/engine.py ...`; it stands alone. All state goes
under `.fab7/sdlc/x/__NAME__/` relative to the project root (cwd), never inside
the extension folder (§4.5 rule 2).

    engine.py check --a <A> --b <B>   # a G2_SCOPE strengthening check (exit!=0 blocks)
    engine.py anchor <paths...>        # emit an evidence line for lessons.graph_anchor
    engine.py enqueue --entry <E>      # append an outbox entry (the bridge pattern)
    engine.py flush                    # drain the outbox
"""
from __future__ import annotations

import argparse
import json
import os
import sys

STATE_DIR = os.path.join(".fab7/sdlc", "x", "__NAME__")
OUTBOX = os.path.join(STATE_DIR, "outbox")


def check(a, b):
    # Replace with a real cross-check; a non-zero exit is fail-closed at the gate.
    return 0 if a != b else 1


def anchor(paths):
    print(json.dumps({"anchor": "__NAME__", "paths": list(paths)}))
    return 0


def enqueue(entry):
    os.makedirs(OUTBOX, exist_ok=True)
    n = len(os.listdir(OUTBOX))
    with open(os.path.join(OUTBOX, f"{n:06d}.json"), "w", encoding="utf-8") as fh:
        json.dump({"entry": entry}, fh)
    return 0


def flush():
    if not os.path.isdir(OUTBOX):
        print("__NAME__: outbox empty")
        return 0
    for name in sorted(os.listdir(OUTBOX)):
        print(f"flush {name}")
        os.remove(os.path.join(OUTBOX, name))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--a", required=True)
    c.add_argument("--b", required=True)
    a = sub.add_parser("anchor")
    a.add_argument("paths", nargs="*")
    e = sub.add_parser("enqueue")
    e.add_argument("--entry", default="")
    sub.add_parser("flush")
    args = ap.parse_args(argv)
    if args.cmd == "check":
        return check(args.a, args.b)
    if args.cmd == "anchor":
        return anchor(args.paths)
    if args.cmd == "enqueue":
        return enqueue(args.entry)
    if args.cmd == "flush":
        return flush()
    return 2


if __name__ == "__main__":
    sys.exit(main())
'''

_CITIZEN_VALIDATOR = '''\
#!/usr/bin/env python3
"""Validator for the `__NAME__:report` artifact type (§5.7). Self-contained —
imports no core module. Invoked by the `validate` hook on write and usable
standalone: `python3 {ext}/scripts/validate_report.py <file>`. Prints problems to
stderr and exits non-zero when the artifact is malformed."""
from __future__ import annotations

import os
import sys


def validate(path):
    if not os.path.isfile(path):
        return [f"no such report: {path}"]
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        return [f"cannot read {path}: {exc}"]
    # A minimal shape check without a YAML dependency: require the two fields a
    # report must carry. Replace with your real schema.
    problems = []
    for field in ("summary:", "status:"):
        if field not in text:
            problems.append(f"missing required field {field.rstrip(':')!r}")
    return problems


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: validate_report.py <file>", file=sys.stderr)
        return 2
    problems = validate(argv[0])
    for p in problems:
        print(f"__NAME__:report — {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
'''

_CITIZEN_CONFIG = """\
# __NAME__ citizen defaults (env-overridable, §12). State belongs under
# .fab7/sdlc/x/__NAME__/, never here.
mode: basic
outbox_batch: 50
"""

_CITIZEN_FILES = {
    "extension.yaml": _CITIZEN_MANIFEST,
    "skill/SKILL.md": _CITIZEN_SKILL,
    "skill/report-template.md": _CITIZEN_REPORT_TEMPLATE,
    "tasks/__NAME__.md": _CITIZEN_TASK,
    "tasks/flush.md": _CITIZEN_FLUSH_TASK,
    "scripts/setup.py": _CITIZEN_SETUP,
    "scripts/engine.py": _CITIZEN_ENGINE,
    "scripts/validate_report.py": _CITIZEN_VALIDATOR,
    "config/__NAME__.yaml": _CITIZEN_CONFIG,
}


# --------------------------------------------------------------------------- #
# Scaffold (§12, FR-15) — emit a pre-wired, CONFORMING extension tree in one
# command, in one of two shapes: the poles proven by the shipped reference
# extensions (§9). A `provider` (the minimal T1 pole) fills a slot and adds a
# command or two; a `citizen` (the full T2 pole) works one example
# of every OTHER socket class. Everything it emits uses only public contribution
# points — nothing a third party could not have written (§1 microkernel). The
# output is a folder of source files; it never lands in `ext/` implicitly (§12
# invariant), and it passes `conform` immediately (FR-15 self-acceptance).
# --------------------------------------------------------------------------- #
SCAFFOLD_SHAPES = ("provider", "citizen")

# Placeholder sha for a non-bundled scaffold's `source` (§8 requires a sha pin for
# a non-bundled manifest; L0 checks it). It is a real, well-formed hex placeholder
# so a fresh tree conforms out of the box — the author replaces it with the release
# sha they pin to. A bundled-root scaffold uses `@bundled` instead (version-locked
# to the skill release, no pin, §8).
_SCAFFOLD_PLACEHOLDER_SHA = "0000000"


def _scaffold_source(name, bundled):
    return (f"fab7hq/{name}@bundled" if bundled
            else f"your-org/{name}@{_SCAFFOLD_PLACEHOLDER_SHA}")


def _scaffold_naming(name, bundled):
    """(problems, warnings) for a proposed extension id. Reuses the core manifest
    validator's rules (EXT_NAME_RE + reserved set) so the scaffold rejects up front
    EXACTLY what `--type extension` would — plus the §4.1 noun-verb convention:
    REQUIRED for a bundled-root scaffold, a warning for a third-party root."""
    problems, warnings = [], []
    if not va.EXT_NAME_RE.match(name):
        problems.append(f"name {name!r} must match [a-z][a-z0-9-]* (§4.1)")
    if name in va._ext_reserved_names():
        problems.append(f"name {name!r} is reserved (core/fab7/fab7-sdlc or a persona id) (§4.1)")
    if "-" not in name:
        msg = f"name {name!r} is not noun-verb (§4.1 convention, e.g. plan-sync, ui-mock)"
        (problems if bundled else warnings).append(
            msg + (" — required for a bundled extension" if bundled
                   else " — convention only for a third-party extension"))
    return problems, warnings


def _scaffold_files(name, shape, bundled):
    """The {relpath: content} map for one scaffold, tokens already substituted.
    Templates carry only `__NAME__`/`__UNDER__`/`__SOURCE__` placeholders so every
    `{ext}`/`{a}`/`{paths}` and YAML inline mapping stays literal in the output."""
    src = _scaffold_source(name, bundled)
    body = _PROVIDER_FILES if shape == "provider" else _CITIZEN_FILES
    files = dict(_SHARED_FILES)
    files.update(body)
    under = name.replace("-", "_")
    out = {}
    for rel, text in files.items():
        rel_out = rel.replace("__UNDER__", under).replace("__NAME__", name)
        out[rel_out] = (text.replace("__NAME__", name)
                            .replace("__UNDER__", under)
                            .replace("__SOURCE__", src))
    return out


def scaffold(name, shape, root=None, force=False):
    """Emit a conforming extension tree for `name` in `shape` (provider|citizen)
    under `root` (default: the current working directory). Returns
    {name, shape, path, bundled, files:[relpaths], warnings:[...]}. Raises
    ValueError on a bad shape, a rejected id, an implicit bundled target, or an
    existing non-empty destination (the scaffold never overwrites, and never lands
    in `ext/` unless `--root` names it explicitly — bundling is a deliberate act)."""
    if shape not in SCAFFOLD_SHAPES:
        raise ValueError(f"shape must be one of {list(SCAFFOLD_SHAPES)} (got {shape!r})")
    explicit_root = root is not None
    parent = os.path.abspath(root) if explicit_root else os.path.abspath(os.getcwd())
    bundled = parent == os.path.join(SKILL_ROOT, "ext")
    if bundled and not explicit_root:
        raise ValueError(
            "creating a bundled extension is a deliberate act — pass `--root "
            f"{os.path.join(SKILL_ROOT, 'ext')}` explicitly; the scaffold never lands "
            "in ext/ implicitly (§12 invariant)")
    problems, warnings = _scaffold_naming(name, bundled)
    if problems:
        raise ValueError("; ".join(problems))
    dest = os.path.join(parent, name)
    if os.path.isdir(dest) and os.listdir(dest) and not force:
        raise ValueError(f"{dest} already exists and is not empty — refusing to overwrite "
                         f"(pass --force to write anyway)")
    files = _scaffold_files(name, shape, bundled)
    written = []
    for rel, text in sorted(files.items()):
        p = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        written.append(rel)
    return {"name": name, "shape": shape, "path": dest, "bundled": bundled,
            "files": written, "warnings": warnings}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", help="project root (default: nearest .fab7/sdlc upward)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan", help="scan roots and report enabled/disabled with reasons")
    sub.add_parser("sync", help="materialize grants + regenerate the index (the persisting scan "
                   "run at project bootstrap, e.g. init-ledger)")
    sub.add_parser("list", help="list enabled extensions")
    rz = sub.add_parser("resolve", help="resolve a command or artifact type to its owning extension")
    rz.add_argument("kind", choices=["command", "artifact-type"])
    rz.add_argument("name")
    rc = sub.add_parser("run-checks",
                        help="RUN the enabled strengthening checks for a gate, fail-closed "
                             "(crash/timeout blocks; degraded skips-with-log)")
    rc.add_argument("--gate", required=True, help="gate id, e.g. G2_SCOPE")
    rc.add_argument("--sub", action="append", metavar="k=v",
                    help="substitute a check placeholder, e.g. --sub a=<pathA> --sub b=<pathB> "
                         "(value is shlex-quoted; repeatable)")
    rc.add_argument("--timeout", type=float, metavar="SECS",
                    help=f"per-check timeout in seconds (default {_DEFAULT_CHECK_TIMEOUT}); a hung "
                         f"check is fail-closed")
    rc.add_argument("--json", action="store_true")
    sub.add_parser("points", help="the socket registry: every core decoration point as one row"
                   ).add_argument("--json", action="store_true")
    dec = sub.add_parser("decorations",
                         help="the composed, {ext}-expanded decorations for a target (the generic query)")
    dec.add_argument("--target", help="points address kind:id, e.g. gate:G2_SCOPE, slot:discovery-provider")
    dec.add_argument("--mode", help="filter by decoration mode, e.g. strengthen, add-command, fill")
    dec.add_argument("--ext", help="filter by contributing extension name")
    dec.add_argument("--json", action="store_true")
    hk = sub.add_parser("hooks", help="enabled hook records (instance plane; parse+expose only)")
    hk.add_argument("--ext", help="filter by contributing extension name")
    hk.add_argument("--json", action="store_true")
    en = sub.add_parser("enable", help="enable an extension and run its setup")
    en.add_argument("name"); en.add_argument("--by", help="human recording the trust decision")
    en.add_argument("--set", action="append", metavar="k=v", help="answer a setup question (repeatable)")
    di = sub.add_parser("disable", help="run an extension's teardown and disable it")
    di.add_argument("name")
    stp = sub.add_parser("status", help="show status of one or all extensions")
    stp.add_argument("name", nargs="?")
    cf = sub.add_parser("conform",
                        help="run the L0-L4 conformance suite for one extension (§12)")
    cf.add_argument("name", nargs="?", help="extension name (or use --path)")
    cf.add_argument("--path", help="conform a not-yet-registered extension tree")
    cf.add_argument("--force", action="store_true",
                    help="run L3/L4 (EXECUTES ext code) for an untrusted root — §7 warning applies")
    cf.add_argument("--json", action="store_true")
    sc = sub.add_parser("scaffold",
                        help="emit a pre-wired, conforming extension tree (§12, provider|citizen)")
    sc.add_argument("name", help="the new extension id (kebab-case, §4.1)")
    sc.add_argument("--shape", required=True, choices=list(SCAFFOLD_SHAPES),
                    help="provider (T1 slot+commands) or citizen (T2, every socket class)")
    sc.add_argument("--dir", dest="scaffold_root",
                    help="parent directory to write <name>/ into (default: cwd). Naming the "
                         "skill's ext/ makes it a deliberate bundled extension")
    sc.add_argument("--force", action="store_true", help="write even if the destination is non-empty")
    sc.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    # scaffold is a generator, not a scan query — it needs no resolver/report and
    # must work with no project present, so it runs before the load() below.
    if args.cmd == "scaffold":
        try:
            rep = scaffold(args.name, args.shape, root=args.scaffold_root, force=args.force)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(rep, indent=2))
        else:
            for w in rep["warnings"]:
                print(f"warning: {w}", file=sys.stderr)
            print(f"scaffolded {rep['shape']} extension {rep['name']} at {rep['path']} "
                  f"({len(rep['files'])} files)")
            print(f"  next: python3 scripts/extensions.py conform --path {rep['path']} --force")
        return 0

    # `sync` is the one DELIBERATE materialization entry point (§4.3, §5.4): it
    # runs the persisting scan so a bundled extension's uncontested flat-alias
    # grants land in .fab7/sdlc/extensions.yaml and the generated index refreshes.
    # Project bootstrap (init-ledger) calls it as soon as .fab7/sdlc/ exists, so a
    # grant becomes sticky config the first time the project is live — not
    # scan-order luck at every later scan. Idempotent: grants are sticky and the
    # index regenerates deterministically, so re-running changes nothing.
    if args.cmd == "sync":
        pr = os.path.abspath(args.root or _find_project_root())
        if not os.path.isdir(os.path.join(pr, ".fab7/sdlc")):
            print(f"error: no .fab7/sdlc project at {pr} — run init-ledger first "
                  f"(sync materializes grants into an existing project)", file=sys.stderr)
            return 2
        _, report = load(pr, persist=True)
        granted = report.get("aliases") or {}
        ev = report.get("evidence_grants") or {}
        print(f"synced {pr}: {len(report['enabled'])} extension(s) enabled, "
              f"{len(granted)} flat-alias grant(s), {len(ev)} evidence grant(s) "
              f"materialized in .fab7/sdlc/extensions.yaml")
        for flat, owner in sorted(granted.items()):
            print(f"  alias '{flat}' -> {owner}")
        for flat, names in report.get("contested", []):
            print(f"  alias '{flat}' contested ({', '.join(names)}) — granted to nobody; "
                  f"assign it in .fab7/sdlc/extensions.yaml aliases:", file=sys.stderr)
        return 0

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
        for slot, owner in sorted(report["slots"].items()):
            print(f"  slot '{slot}' -> {owner}")
        for slot, names in report["contested_slots"]:
            print(f"  slot '{slot}' contested ({', '.join(names)}) — granted to nobody; "
                  f"resolve by disabling all but one provider", file=sys.stderr)
        for slot, names in report.get("contested_evidence", []):
            print(f"  evidence slot '{slot}' contested ({', '.join(names)}) — granted to "
                  f"nobody; assign it in .fab7/sdlc/extensions.yaml evidence_grants:",
                  file=sys.stderr)
        for slot, name, why in report.get("evidence_denies", []):
            print(f"  evidence slot '{slot}' denied to {name} ({why})", file=sys.stderr)
        for ext_name, key in report.get("unknown_inputs", []):
            print(f"  evidence input '{key}' (declared by {ext_name}) is not a known core "
                  f"slot — known: {', '.join(sorted(known_evidence_slots()))}", file=sys.stderr)
        for name in report.get("degraded", []):
            miss = ", ".join(
                f"{m['bin']} (install: {m.get('install_url') or 'n/a'}"
                f"{', optional' if m.get('optional') else ''})"
                for m in report.get("degraded_detail", {}).get(name) or [])
            print(f"  extension '{name}' DEGRADED — missing tool(s): {miss}; its strengthening "
                  f"checks are skipped-with-log and its slots/evidence read empty (commands stay "
                  f"invocable) (§7)", file=sys.stderr)
        for name, info in sorted(report.get("scope_degraded", {}).items()):
            miss = ", ".join(
                f"{m['bin']} (install: {m.get('install_url') or 'n/a'})"
                for m in info["missing"])
            print(f"  extension '{name}' partially degraded — missing tool(s): {miss}; only these "
                  f"contributions are dormant (skipped-with-log): {', '.join(info['targets'])}; the "
                  f"rest of the extension stays live (§3/§7)", file=sys.stderr)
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
    if args.cmd == "run-checks":
        subs = {}
        for kv in args.sub or []:
            if "=" not in kv:
                # A malformed --sub is a typo, not a substitution; warn loudly so
                # its unfilled {token} does not silently block the check (REV-018).
                print(f"warning: ignoring --sub {kv!r} — expected k=v", file=sys.stderr)
                continue
            k, _, v = kv.partition("=")
            subs[k] = v
        pr = os.path.abspath(args.root or _find_project_root())
        results = resolver.run_strengthening(
            args.gate, subs=subs, timeout=args.timeout,
            emit=lambda r: _emit_check_event(pr, r))
        blocked = [r for r in results if r["status"] == "blocked"]
        skipped = [r for r in results if r["status"] == "skipped"]
        ran = [r for r in results if r["status"] in ("pass", "blocked")]
        if args.json:
            print(json.dumps(results, indent=2))
        else:
            print(f"gate {args.gate} — strengthening checks: {len(ran)} run, "
                  f"{len(blocked)} blocked, {len(skipped)} skipped")
            for r in results:
                tag = {"pass": "pass   ", "blocked": "BLOCKED", "skipped": "skip   "}[r["status"]]
                head = f"  [{tag}] {r['ext']}"
                if r["status"] != "skipped":
                    head += f" ({r['reason']})"
                print(head)
                if r.get("detail"):
                    print(f"            {r['detail']}")
                elif r["status"] == "pass" and r.get("evidence"):
                    print(f"            {r['evidence']}")
                if r["status"] == "blocked" and r.get("output"):
                    print(f"            output: {r['output'].strip()[:400]}", file=sys.stderr)
            if not results:
                print("  (no enabled strengthening checks for this gate — core floor stands)")
        return 1 if blocked else 0
    if args.cmd == "points":
        reg = points_registry()
        if args.json:
            print(json.dumps(reg, indent=2))
            return 0
        rows = reg["sockets"]
        print(f"# points registry — schema v{reg['schema_version']}: every core socket as "
              f"one row (sockets are core API; removing one or tightening a mode is a "
              f"breaking core change, versioned by core VERSION)")
        hdr = ("kind:id", "modes", "exclusivity", "polarity", "min_tier", "arity")

        def modes(r):
            return ", ".join(r["modes"])

        def pol(r):
            return r["polarity"] or "—"
        w = [max(len(hdr[0]), *(len(r["address"]) for r in rows)),
             max(len(hdr[1]), *(len(modes(r)) for r in rows)),
             max(len(hdr[2]), *(len(r["exclusivity"]) for r in rows)),
             max(len(hdr[3]), *(len(pol(r)) for r in rows)),
             max(len(hdr[4]), *(len(str(r["min_tier"])) for r in rows)),
             max(len(hdr[5]), *(len(r["arity"]) for r in rows))]

        def line(cols):
            return "  ".join(str(c).ljust(width) for c, width in zip(cols, w))
        print(line(hdr))
        for r in rows:
            print(line((r["address"], modes(r), r["exclusivity"], pol(r),
                        r["min_tier"], r["arity"])))
        return 0
    if args.cmd == "decorations":
        # A single-arity evidence target is exclusive: route it through the arity
        # chokepoint (resolve_evidence) so `decorations --target evidence:<slot>`
        # honors the grant/contest — a contested slot reads empty and exits
        # non-zero (§5.6). All other targets stay the raw composed view.
        contested_ev = False
        ev_slot = (args.target.split(":", 1)[1]
                   if args.target and args.target.startswith("evidence:") else None)
        if ev_slot and CORE_SLOTS.get(ev_slot, {}).get("arity") == "one":
            recs, contested_ev = resolver.resolve_evidence(ev_slot)
            if args.mode is not None:
                recs = [r for r in recs if r["mode"] == args.mode]
            if args.ext is not None:
                recs = [r for r in recs if r["ext"] == args.ext]
        else:
            recs = resolver.decorations(args.target, args.mode, args.ext)
        # Skip-with-log: a degraded ext's dormant decorations for this target are
        # never silently dropped — surface each one so the gap is visible (§7).
        for r in resolver.skipped_decorations(args.target, args.mode, args.ext):
            print(f"  decoration {r['target']} {r['mode']} from '{r['ext']}' SKIPPED — "
                  f"extension degraded (required tool missing) (§7)", file=sys.stderr)
        if args.json:
            print(json.dumps(recs, indent=2))
            return 1 if contested_ev else 0
        if contested_ev:
            print(f"target '{args.target}' is a contested single-arity evidence slot — "
                  f"granted to nobody; resolve in .fab7/sdlc/extensions.yaml evidence_grants:",
                  file=sys.stderr)
            return 1
        if not recs:
            sel = " ".join(f"{k}={v}" for k, v in
                           (("target", args.target), ("mode", args.mode), ("ext", args.ext)) if v)
            print(f"no enabled decorations{(' for ' + sel) if sel else ''}", file=sys.stderr)
            return 0
        for r in recs:
            print(f"{r['ext']}\t{r['target']}\t{r['mode']}\t{json.dumps(r['payload'])}")
        return 0
    if args.cmd == "hooks":
        recs = resolver.hooks(args.ext)
        if args.json:
            print(json.dumps(recs, indent=2))
            return 0
        if not recs:
            print("no enabled hook records", file=sys.stderr)
            return 0
        for h in recs:
            print(f"{h['ext']}\t{h['on']}\t{h.get('verb')}\t{h.get('run')}")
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
            if e["enabled"] and e.get("degraded"):
                miss = ", ".join(
                    f"{m['bin']} ({m.get('install_url') or 'no url'})"
                    for m in e.get("missing_tools") or [])
                state = f"degraded — missing: {miss}"
            else:
                state = "enabled" if e["enabled"] else "disabled"
            print(f"{e['name']}: {state} ({e['root_kind']}, tier {e['tier']}) — {e['reason']}")
        return 0
    if args.cmd == "conform":
        if not args.name and not args.path:
            print("error: conform needs an extension <name> or --path <tree>", file=sys.stderr)
            return 2
        rep = conform(args.name, args.path, args.root, force=args.force)
        if args.json:
            print(json.dumps(rep, indent=2))
            return rep["exit_code"]
        if rep.get("error"):
            print(f"error: {rep['error']}", file=sys.stderr)
            return rep["exit_code"]
        if rep.get("forced"):
            print(f"WARNING: --force runs L3/L4 which EXECUTE {rep['name']}'s code; do this only "
                  f"for an extension you trust (§7 trust ladder).", file=sys.stderr)
        head = rep["name"] + f" ({rep['root_kind']}" + (", trusted" if rep["trusted"] else "") + ")"
        print(f"# conformance — {head}")
        for lv in rep["levels"]:
            tag = {"pass": "PASS", "fail": "FAIL", "skip": "skip"}[lv["status"]]
            mand = "" if lv["mandatory"] else " (informational)"
            print(f"[{tag}] {lv['level']} {lv['name']}{mand}")
            for c in lv["checks"]:
                ctag = {"pass": "ok  ", "fail": "FAIL", "skip": "skip"}[c["status"]]
                line = f"      [{ctag}] {c['name']}"
                if c.get("detail"):
                    line += f" — {c['detail']}"
                print(line)
        print("\nexit " + str(rep["exit_code"]) + " — "
              + ("a mandatory level failed" if rep["exit_code"] else "all mandatory levels pass"))
        return rep["exit_code"]
    return 2


if __name__ == "__main__":
    sys.exit(main())
