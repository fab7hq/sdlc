#!/usr/bin/env python3
"""Validate fab7-sdlc artifacts against their required-field contracts.

This is the deterministic check behind the gates: a worker result, an
assignment packet, or the status ledger either has its required fields or it
does not. Use it in G2_SCOPE / G6_STATUS and before trusting any worker output.

The required-field lists for assignment packets and worker results are read
from the canonical registry `agents/subagents.yaml`, so this script never
hard-codes a second copy of the contract. Ledger checks mirror the Status
Ledger template in `references/templates.md`.

Usage:
    validate_artifacts.py --type result         .fab7/sdlc/assignments/STORY-001.result.yaml
    validate_artifacts.py --type assignment      .fab7/sdlc/assignments/STORY-001.packet.yaml
    validate_artifacts.py --type ledger          .fab7/sdlc/status.yaml
    validate_artifacts.py --type gate            .fab7/sdlc/reviews/STORY-001.gate.yaml
    validate_artifacts.py --type skills-manifest .fab7/sdlc/skills/manifest.yaml
    validate_artifacts.py --type result FILE1 FILE2 ...     # many files at once

Targets may be YAML or JSON. PyYAML is used when installed; otherwise a small
built-in parser handles the indent-based YAML subset these contracts use.

The `gate` type checks the advisory QA gate (decision enum + waiver fields).
The `skills-manifest` type checks the decoration manifest: per-skill fields
plus a deterministic quality+trust bar (install count >= 1000, source owner on
the allowlist, recorded human sign-off) for any skill marked approved/installed.

Exit code 0 = all files valid, 1 = at least one missing field, 2 = usage/IO error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(REPO_ROOT, "agents", "subagents.yaml")

# Ledger required fields mirror the Status Ledger template. Per-story fields are
# checked for every entry under `stories`.
LEDGER_TOP = ["version", "updated_at", "owner", "stories"]
LEDGER_PER_STORY = ["title", "status", "write_scope", "gates"]

# QA gate (advisory, feeds G4_REVIEW). Mirrors the QA Gate template.
GATE_TOP = ["review_id", "story", "decision", "evidence", "decided_by", "decided_at"]
GATE_DECISIONS = {"PASS", "CONCERNS", "FAIL", "WAIVED"}

# Skills manifest (skill-decoration layer). Mirrors the Skills Manifest
# template. Skills marked approved/installed must clear the deterministic
# quality bar AND carry a recorded human G_SKILLS_TRUST sign-off.
SKILLS_TOP = ["version", "discovered_at", "skills"]
SKILL_PER_FIELD = ["name", "source", "install_count", "status", "decorates", "phase", "trust_decision"]
SKILL_STATUSES = {"proposed", "approved", "installed", "rejected"}
# The closed lifecycle phase set (constitution — SKILL.md phase table; no
# extension adds one, §7 `phase:*`). Held here as a validator constant so a
# manifest `decorates: [phase:<name>]` address validates against the same set
# core routes on; tests/test_skills_manifest_addresses.py cross-checks it
# against SKILL.md so the two never drift. Persona role keys are NOT held here —
# they come live from the points registry (agents/subagents.yaml, §7).
LIFECYCLE_PHASES = {
    "discover", "design", "plan", "build", "review", "validate", "release", "learn",
}
# Fallback quality bar, used only when no policy file is present. The live
# values come from config/policy.yaml (skill) overridden by .fab7/sdlc/policy.yaml
# (project) — see _load_policy().
SKILL_TRUSTED_OWNERS = {"vercel-labs", "anthropics", "anthropic", "microsoft"}
SKILL_INSTALL_MIN = 1000
SKILL_STARS_MIN = 100

# Skill-level improvement proposal (M2.1 tune-skill). Mirrors the skills-manifest
# coupling: a proposal marked approved/applied needs a recorded human decision.
PROPOSAL_TOP = ["id", "created_at", "trigger", "change_kind", "target_file",
                "proposed_diff", "rationale", "eval_case", "status", "trust_decision"]
PROPOSAL_STATUSES = {"proposed", "approved", "applied", "rejected"}
PROPOSAL_CHANGE_KINDS = {"checklist-item", "task-halt-condition", "gate-evidence",
                         "sink-pattern", "eval-case"}

# Retrospective (learn stage). ENFORCES that mistakes are turned into lessons:
# a retro is invalid unless it carries >=1 lesson, each naming the mistake, the
# lesson, and a routed follow-up. This is the mechanical backing for "extract
# lessons at the sprint retro" — the learn gate fails on a lesson-less retro.
RETRO_TOP = ["scope", "type", "lessons"]
RETRO_TYPES = {"story", "batch", "sprint", "epic", "incident", "review-cycle"}
RETRO_LESSON_FIELDS = ["mistake", "lesson", "followup"]

# Extension manifest (docs/extensions.md §3/§7/§8). One extension.yaml validated
# here so every downstream mechanism (scanner, overlay, dispatcher) only ever
# sees valid manifests. Unknown contribution keys are an ERROR, never ignored.
EXT_TOP = ["name", "version", "description", "requires_core", "trust_tier", "contributes"]
EXT_CONTRIB_KEYS = {"commands", "agents", "skill", "hooks", "strengthens", "artifacts", "checklists", "templates", "risk_rules"}
EXT_CMD_FIELDS = ["persona", "command", "task"]
EXT_ARTIFACT_FIELDS = ["path", "type", "validator"]
EXT_TIERS = {0, 1, 2}
EXT_NAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")
# A command becomes a filesystem path in gen.py's overlay (.claude/commands/…),
# a persona becomes a subagent id — both must be safe tokens so a manifest can
# never inject `..`/`/`/`:` into a generated path (§4.1/§4.2).
EXT_CMD_NAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")
EXT_PERSONA_RE = re.compile(r"^[a-z][a-z0-9_]*$")
EXT_RESERVED_BASE = {"core", "fab7", "fab7-sdlc"}
_SEMVER_CLAUSE_RE = re.compile(r"^\s*(>=|<=|>|<|\^|~|=)?\s*\d+(\.\d+){0,2}\s*$")

# Legal story status transitions (M1.4). from -> {allowed to}. A no-op (same ->
# same) is always allowed. Anything not listed is an illegal transition.
STORY_STATUSES = {"ready", "in-progress", "review", "done", "blocked", "deferred", "rolled-back"}
LEGAL_TRANSITIONS = {
    "ready": {"in-progress", "blocked", "deferred"},
    "in-progress": {"review", "blocked", "deferred"},
    "review": {"done", "in-progress", "blocked", "deferred"},
    "done": {"rolled-back"},
    "blocked": {"ready", "in-progress", "deferred"},
    "deferred": {"ready", "in-progress"},
    "rolled-back": {"in-progress", "ready"},
}


# --------------------------------------------------------------------------- #
# Loading                                                                      #
# --------------------------------------------------------------------------- #
_MINI_YAML_WARNED = False


def load_data(path):
    """Load a YAML or JSON file into Python objects.

    Prefers PyYAML. Falls back to the built-in indent-based parser only when
    PyYAML is absent — and warns once, because the fallback covers only the
    subset these contracts use and can silently misparse richer YAML. Set
    FAB7_SDLC_REQUIRE_PYYAML=1 to make a missing PyYAML a hard error instead.
    """
    global _MINI_YAML_WARNED
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    if path.endswith(".json"):
        return json.loads(text)
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text)
    except ModuleNotFoundError:
        if os.environ.get("FAB7_SDLC_REQUIRE_PYYAML") == "1":
            fail("PyYAML required (FAB7_SDLC_REQUIRE_PYYAML=1) but not installed: pip install pyyaml", code=2)
        if not _MINI_YAML_WARNED:
            print("warning: PyYAML not installed — using the built-in YAML subset parser, "
                  "which may misparse complex YAML. Install PyYAML (pip install pyyaml) for "
                  "full coverage; set FAB7_SDLC_REQUIRE_PYYAML=1 to require it.", file=sys.stderr)
            _MINI_YAML_WARNED = True
        return _mini_yaml(text)


def _mini_yaml(text):
    """Parse the indent-based YAML subset used by fab7-sdlc contracts.

    Supports nested mappings, sequences of scalars, sequences of mappings,
    quoted/plain scalars, comments, and empty values (-> None). It is not a
    general YAML parser; install PyYAML for full coverage.
    """
    lines = []
    for raw in text.splitlines():
        stripped = raw.split("#", 1)[0].rstrip() if not _in_quotes_hash(raw) else raw.rstrip()
        if stripped.strip() == "":
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        lines.append((indent, stripped.strip()))

    pos = [0]

    def parse_block(min_indent):
        if pos[0] >= len(lines):
            return None
        indent, content = lines[pos[0]]
        if content.startswith("- "):
            return parse_seq(indent)
        return parse_map(indent)

    def parse_map(indent):
        result = {}
        while pos[0] < len(lines):
            cur_indent, content = lines[pos[0]]
            if cur_indent < indent or content.startswith("- "):
                break
            if cur_indent > indent:
                break
            pos[0] += 1
            key, _, val = content.partition(":")
            key = key.strip()
            val = val.strip()
            if val == "":
                # Look ahead: nested block, flush-style sequence, or empty value.
                if pos[0] < len(lines):
                    nxt_indent, nxt_content = lines[pos[0]]
                    if nxt_indent > indent:
                        result[key] = parse_block(indent + 1)
                    elif nxt_indent == indent and nxt_content.startswith("- "):
                        # A block sequence may sit at the same indent as its key.
                        result[key] = parse_seq(indent)
                    else:
                        result[key] = None
                else:
                    result[key] = None
            else:
                result[key] = _scalar(val)
        return result

    def parse_seq(indent):
        items = []
        while pos[0] < len(lines):
            cur_indent, content = lines[pos[0]]
            if cur_indent != indent or not content.startswith("- "):
                break
            pos[0] += 1
            rest = content[2:].strip()
            if ":" in rest and not _looks_scalar(rest):
                # Inline first key of a mapping item; re-feed as a map line.
                lines.insert(pos[0], (indent + 2, rest))
                items.append(parse_map(indent + 2))
            else:
                items.append(_scalar(rest))
        return items

    return parse_block(0)


def _in_quotes_hash(raw):
    # Conservative: if a '#' sits inside quotes, don't treat it as a comment.
    h = raw.find("#")
    if h == -1:
        return False
    seg = raw[:h]
    return seg.count('"') % 2 == 1 or seg.count("'") % 2 == 1


def _looks_scalar(rest):
    # A sequence item like "command: x" is a mapping; a bare path is a scalar.
    key = rest.split(":", 1)[0]
    return " " in key or "/" in key or "." in key


def _scalar(val):
    if val in ("null", "~", ""):
        return None
    if val in ("[]",):
        return []
    if val in ("{}",):
        return {}
    if len(val) >= 2 and val[0] in "\"'" and val[-1] == val[0]:
        return val[1:-1]
    return val


# --------------------------------------------------------------------------- #
# Required-field extraction from the canonical registry                        #
# --------------------------------------------------------------------------- #
def required_fields_from_registry(section):
    """Read a `required_fields:` list under a top-level key in subagents.yaml.

    Done with a tiny line scan so this script has no dependency on the target
    file being loadable, and stays a single source of truth with the registry.
    """
    if not os.path.exists(REGISTRY):
        fail(f"registry not found: {REGISTRY}", code=2)
    fields = []
    in_section = False
    in_list = False
    with open(REGISTRY, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.rstrip("\n")
            if line.startswith(section + ":"):
                in_section = True
                continue
            if in_section and not line.startswith(" ") and line.strip():
                break  # next top-level key
            if in_section and line.strip() == "required_fields:":
                in_list = True
                continue
            if in_list:
                s = line.strip()
                if s.startswith("- "):
                    fields.append(s[2:].strip())
                elif s and not s.startswith("- "):
                    in_list = False
    return fields


# --------------------------------------------------------------------------- #
# Checking                                                                     #
# --------------------------------------------------------------------------- #
def get_dotted(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return (False, None)
        cur = cur[part]
    return (True, cur)


def check_fields(obj, fields):
    missing = []
    for f in fields:
        present, value = get_dotted(obj, f)
        # Present-but-None counts as missing; empty list/str is allowed (e.g.
        # write_scope_used: [] for a read-only worker).
        if not present or value is None:
            missing.append(f)
    return missing


def _load_policy():
    """Resolve the skills-trust quality bar: config/policy.yaml (skill default)
    overridden by .fab7/sdlc/policy.yaml (project). Falls back to the built-in
    constants when neither exists, so the check never hard-depends on config."""
    policy = {
        "install_count_min": SKILL_INSTALL_MIN,
        "stars_min": SKILL_STARS_MIN,
        "owner_allowlist": set(SKILL_TRUSTED_OWNERS),
    }
    candidates = [
        os.path.join(REPO_ROOT, "config", "policy.yaml"),
        os.path.join(os.getcwd(), ".fab7/sdlc", "policy.yaml"),
    ]
    for path in candidates:
        if not os.path.exists(path):
            continue
        try:
            data = load_data(path) or {}
        except Exception:  # noqa: BLE001 - a broken policy file falls back to defaults
            continue
        st = (data.get("skills_trust") or {}) if isinstance(data, dict) else {}
        ic = _as_int(st.get("install_count_min"))
        if ic is not None:
            policy["install_count_min"] = ic
        sm = _as_int(st.get("stars_min"))
        if sm is not None:
            policy["stars_min"] = sm
        owners = st.get("owner_allowlist")
        if isinstance(owners, list) and owners:
            policy["owner_allowlist"] = {str(o) for o in owners}
    return policy


def _parse_iso(value):
    """True if value parses as an ISO-8601 timestamp (accepts trailing Z)."""
    if not isinstance(value, str) or not value.strip():
        return False
    text = value.strip().replace("Z", "+00:00")
    try:
        from datetime import datetime
        datetime.fromisoformat(text)
        return True
    except (ValueError, ImportError):
        return False


def check_ledger(obj, semantic=True, path=None):
    missing = []
    if not isinstance(obj, dict):
        return ["<root must be a mapping>"]
    for f in LEDGER_TOP:
        if obj.get(f) is None:
            missing.append(f)
    # Project root = parent of the .fab7/sdlc/ dir holding the ledger, so
    # audit.validation_artifact paths resolve where the agent wrote them.
    proj_root = None
    if path:
        fab7_sdlc_dir = os.path.dirname(os.path.abspath(path))   # <root>/.fab7/sdlc
        proj_root = os.path.dirname(os.path.dirname(fab7_sdlc_dir))  # parent of .fab7
    if semantic and obj.get("updated_at") is not None and not _parse_iso(obj.get("updated_at")):
        missing.append(f"updated_at is not ISO-8601: {obj.get('updated_at')!r}")
    stories = obj.get("stories")
    if isinstance(stories, dict):
        for sid, story in stories.items():
            if not isinstance(story, dict):
                missing.append(f"stories.{sid} (must be a mapping)")
                continue
            for f in LEDGER_PER_STORY:
                if story.get(f) is None:
                    missing.append(f"stories.{sid}.{f}")
            if semantic:
                missing.extend(_ledger_semantic(sid, story, proj_root))
    return missing


def _ledger_semantic(sid, story, proj_root):
    """Meaning checks beyond field presence: a green ledger must be a true one."""
    problems = []
    status = story.get("status")
    if status is not None and status not in STORY_STATUSES:
        problems.append(f"stories.{sid}.status invalid: {status!r}")
    # A passed gate must name its evidence and decider — the whole point of gates.
    gates = story.get("gates")
    if isinstance(gates, dict):
        for gname, grec in gates.items():
            if not isinstance(grec, dict):
                continue
            if grec.get("decision") == "pass":
                if _is_empty(grec.get("evidence")):
                    problems.append(f"stories.{sid}.gates.{gname}: decision pass with empty evidence")
                if _is_empty(grec.get("decided_by")):
                    problems.append(f"stories.{sid}.gates.{gname}: decision pass with no decided_by")
    # A `done` story must point at validation evidence that exists on disk.
    if status == "done":
        audit = story.get("audit") if isinstance(story.get("audit"), dict) else {}
        artifact = audit.get("validation_artifact")
        if _is_empty(artifact):
            problems.append(f"stories.{sid}: status done but audit.validation_artifact is empty")
        elif proj_root is not None:
            resolved = artifact if os.path.isabs(artifact) else os.path.join(proj_root, artifact)
            if not os.path.exists(resolved):
                problems.append(f"stories.{sid}: validation_artifact not found on disk: {artifact}")
    return problems


def check_transitions(prev_obj, cur_obj):
    """Compare two ledger snapshots; flag any illegal per-story status move."""
    problems = []
    prev_stories = (prev_obj or {}).get("stories") or {}
    cur_stories = (cur_obj or {}).get("stories") or {}
    if not isinstance(prev_stories, dict) or not isinstance(cur_stories, dict):
        return problems
    for sid, cur in cur_stories.items():
        if not isinstance(cur, dict):
            continue
        prev = prev_stories.get(sid)
        if not isinstance(prev, dict):
            continue  # new story: no prior status to transition from
        old, new = prev.get("status"), cur.get("status")
        if old is None or new is None or old == new:
            continue
        if new not in LEGAL_TRANSITIONS.get(old, set()):
            problems.append(f"illegal transition: {old} -> {new} for {sid}")
    return problems


def _as_int(value):
    """Coerce a scalar to int, or None if not numeric. The mini YAML parser
    yields strings; PyYAML yields ints. Both must compare against thresholds."""
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _is_empty(value):
    """A required field is missing if absent, None, or an empty string/collection."""
    if value is None:
        return True
    if isinstance(value, (str, list, dict, tuple)):
        return len(value) == 0 or (isinstance(value, str) and value.strip() == "")
    return False


def check_gate(obj):
    missing = []
    if not isinstance(obj, dict):
        return ["<root must be a mapping>"]
    # Gate fields must be non-empty: a FAIL with no evidence or no named decider
    # is exactly what this contract exists to reject.
    for f in GATE_TOP:
        present, value = get_dotted(obj, f)
        if not present or _is_empty(value):
            missing.append(f)
    decision = obj.get("decision")
    if decision is not None and decision not in GATE_DECISIONS:
        missing.append(f"decision must be one of {sorted(GATE_DECISIONS)} (got {decision!r})")
    # A waiver must name a human, a reason, and an expiry.
    if decision == "WAIVED":
        for wf in ("waiver.owner", "waiver.reason", "waiver.expiry"):
            present, value = get_dotted(obj, wf)
            if not present or value is None:
                missing.append(f"{wf} (required when decision is WAIVED)")
    return missing


def _registry_persona_addresses():
    """The `persona:<role_key>` address set from the points registry (§7,
    sourced from agents/subagents.yaml). Returns None when extensions.py is
    unavailable — the sealed-core registry lives there and this module imports
    it lazily (extensions.py imports THIS one, so a top-level import is
    circular). A None result degrades persona-key checking to shape-only, never
    crashes the manifest check; phase addresses still validate against the
    local LIFECYCLE_PHASES constant either way."""
    try:
        import extensions as _ext  # noqa: E402 — scripts/ is on sys.path
    except ImportError:
        return None
    try:
        return {r["address"] for r in _ext.points_rows()
                if r["address"].startswith("persona:")}
    except Exception:
        return None


def _check_decorates_address(value, persona_addrs):
    """One `decorates` entry must be a component address: `persona:<role_key>`
    (STORY-023 AC1 — role keys from agents/subagents.yaml, never display names)
    or `phase:<name>` (the closed lifecycle set). Returns an error fragment, or
    None when the address is valid. The message always shows the correct
    address form — including for the legacy display-name form (AC2: this
    validator REJECTS old-form values rather than normalizing them, so there is
    one target vocabulary and no core-held display-name→key map to drift)."""
    form = "use persona:<role_key> (from agents/subagents.yaml, not a display name) or phase:<name>"
    if not isinstance(value, str) or not value.strip():
        return f"{value!r} is not a component address — {form}"
    kind, sep, leaf = value.partition(":")
    if not sep or not leaf:
        return f"{value!r} is not a component address — {form}"
    if kind == "persona":
        # persona_addrs None => registry unavailable; accept a well-formed
        # persona:<key> without the membership check (shape-only degrade).
        if persona_addrs is not None and value not in persona_addrs:
            return f"{value!r} is not a known role — {form}"
        return None
    if kind == "phase":
        if leaf not in LIFECYCLE_PHASES:
            return (f"{value!r} is not a known phase — use phase:<name> where "
                    f"<name> is one of {sorted(LIFECYCLE_PHASES)}")
        return None
    return f"{value!r} is not a component address — {form}"


def check_skills_manifest(obj):
    problems = []
    if not isinstance(obj, dict):
        return ["<root must be a mapping>"]
    persona_addrs = _registry_persona_addresses()
    policy = _load_policy()
    install_min = policy["install_count_min"]
    stars_min = policy["stars_min"]
    trusted_owners = policy["owner_allowlist"]
    for f in SKILLS_TOP:
        if obj.get(f) is None:
            problems.append(f)
    skills = obj.get("skills")
    if skills is None:
        return problems
    if not isinstance(skills, list):
        return problems + ["skills (must be a list)"]
    for i, sk in enumerate(skills):
        if not isinstance(sk, dict):
            problems.append(f"skills[{i}] (must be a mapping)")
            continue
        label = f"skills[{i}]" + (f" ({sk.get('name')})" if sk.get("name") else "")
        for f in SKILL_PER_FIELD:
            present, value = get_dotted(sk, f)
            if not present or value is None:
                problems.append(f"{label}.{f}")
        # decorates values are component addresses validated against the points
        # registry address space (STORY-023 AC1): persona:<role_key> / phase:<name>.
        decorates = sk.get("decorates")
        if decorates is not None:
            if not isinstance(decorates, list):
                problems.append(f"{label}.decorates (must be a list of component addresses)")
            else:
                for j, addr in enumerate(decorates):
                    err = _check_decorates_address(addr, persona_addrs)
                    if err:
                        problems.append(f"{label}.decorates[{j}] {err}")
        status = sk.get("status")
        if status is not None and status not in SKILL_STATUSES:
            problems.append(f"{label}.status must be one of {sorted(SKILL_STATUSES)} (got {status!r})")
        # Deterministic quality + trust bar for skills that will actually run.
        if status in ("approved", "installed"):
            install_count = _as_int(sk.get("install_count"))
            if install_count is None or install_count < install_min:
                problems.append(
                    f"{label}: install_count {sk.get('install_count')!r} below the quality bar "
                    f"{install_min} (status {status})"
                )
            source = str(sk.get("source") or "")
            if "/" not in source:
                problems.append(
                    f"{label}: source {source!r} is not a valid owner/repo@skill reference (status {status})"
                )
            elif source.split("/", 1)[0] not in trusted_owners:
                problems.append(
                    f"{label}: source owner {source.split('/', 1)[0]!r} not on the allowlist (status {status})"
                )
            decided_by = get_dotted(sk, "trust_decision.decided_by")[1]
            if _is_empty(decided_by):
                problems.append(
                    f"{label}: trust_decision.decided_by missing — G_SKILLS_TRUST sign-off required before {status}"
                )
            stars = _as_int(sk.get("stars"))
            if stars is not None and stars < stars_min:
                problems.append(f"{label}: stars {stars} below the quality bar {stars_min} (status {status})")
    return problems


def check_proposal(obj):
    """Skill-evolution proposal (M2.1). Applied/approved needs a human decision."""
    problems = []
    if not isinstance(obj, dict):
        return ["<root must be a mapping>"]
    for f in PROPOSAL_TOP:
        present, value = get_dotted(obj, f)
        if not present or _is_empty(value):
            problems.append(f)
    status = obj.get("status")
    if status is not None and status not in PROPOSAL_STATUSES:
        problems.append(f"status must be one of {sorted(PROPOSAL_STATUSES)} (got {status!r})")
    kind = obj.get("change_kind")
    if kind is not None and kind not in PROPOSAL_CHANGE_KINDS:
        problems.append(f"change_kind must be one of {sorted(PROPOSAL_CHANGE_KINDS)} (got {kind!r})")
    if status in ("approved", "applied"):
        decided_by = get_dotted(obj, "trust_decision.decided_by")[1]
        if _is_empty(decided_by):
            problems.append(
                f"trust_decision.decided_by missing — G_SKILL_EVOLUTION sign-off required before {status}"
            )
    return problems


def check_retro(obj):
    """Sprint/learn retrospective. Enforces that lessons were actually extracted:
    at least one lesson, each naming the mistake, the lesson, and a follow-up."""
    problems = []
    if not isinstance(obj, dict):
        return ["<root must be a mapping>"]
    for f in RETRO_TOP:
        present, value = get_dotted(obj, f)
        if not present or _is_empty(value):
            problems.append(f)
    rtype = obj.get("type")
    if rtype is not None and rtype not in RETRO_TYPES:
        problems.append(f"type must be one of {sorted(RETRO_TYPES)} (got {rtype!r})")
    lessons = obj.get("lessons")
    if lessons is None:
        return problems
    if not isinstance(lessons, list) or not lessons:
        return problems + ["lessons must be a non-empty list — a retro must extract at least one lesson"]
    for i, les in enumerate(lessons):
        if not isinstance(les, dict):
            problems.append(f"lessons[{i}] (must be a mapping)")
            continue
        for f in RETRO_LESSON_FIELDS:
            if _is_empty(les.get(f)):
                problems.append(f"lessons[{i}].{f} (mistake, lesson, and follow-up are all required)")
    return problems


def _ext_reserved_names():
    """Reserved extension ids: core keywords + every persona role_key (read live
    from the registry so the list can never drift)."""
    names = set(EXT_RESERVED_BASE)
    try:
        data = load_data(REGISTRY) or {}
        names.update((data.get("roles") or {}).keys())
    except Exception:  # noqa: BLE001 - unreadable registry: keep the base set
        pass
    return names


def _valid_semver_range(value):
    """Permissive semver range: comma-separated clauses like '>=0.1', '^1.2.0'."""
    if not isinstance(value, str) or not value.strip():
        return False
    # clauses separate on comma OR whitespace, so ">=0.1 <0.2" is accepted too
    return all(_SEMVER_CLAUSE_RE.match(c) for c in re.split(r"[,\s]+", value.strip()) if c)


def check_extension(obj, path=None):
    """Extension manifest contract (docs/extensions.md §3/§7/§8)."""
    problems = []
    if not isinstance(obj, dict):
        return ["<root must be a mapping>"]
    for f in EXT_TOP:
        present, value = get_dotted(obj, f)
        if not present or _is_empty(value):
            problems.append(f)

    name = obj.get("name")
    if isinstance(name, str) and name:
        if not EXT_NAME_RE.match(name):
            problems.append(f"name {name!r} must match [a-z][a-z0-9-]* (§4.1)")
        if name in _ext_reserved_names():
            problems.append(f"name {name!r} is reserved (core/fab7/fab7-sdlc or a persona id) (§4.1)")

    tier = obj.get("trust_tier")
    tier_int = _as_int(tier)
    if tier is not None and tier_int not in EXT_TIERS:
        problems.append(f"trust_tier must be one of {sorted(EXT_TIERS)} (got {tier!r})")

    rc = obj.get("requires_core")
    if not _is_empty(rc) and not _valid_semver_range(rc):
        problems.append(f"requires_core {rc!r} is not a valid semver range (§8)")

    contributes = obj.get("contributes")
    if not isinstance(contributes, dict):
        if not _is_empty(contributes):
            problems.append("contributes must be a mapping (§3)")
        contributes = {}
    for k in contributes:
        if k not in EXT_CONTRIB_KEYS:
            problems.append(f"contributes.{k}: unknown contribution key — bump requires_core "
                            f"for a newer core, don't add undeclared keys (§3)")
    if contributes and not any(not _is_empty(contributes.get(k)) for k in EXT_CONTRIB_KEYS):
        problems.append("contributes must declare at least one non-empty contribution (§3)")

    # Tier ↔ contribution coupling (§7): code-running contributions need tier 2;
    # instruction/artifact contributions need tier >= 1.
    runs_code = (not _is_empty(get_dotted(obj, "setup.run")[1])
                 or not _is_empty(get_dotted(obj, "setup.teardown")[1])
                 or not _is_empty(contributes.get("hooks")))
    # Per §7 + AC3: these require tier >= 1. `checklists` is a tier-0 knowledge
    # contribution (§7 row 0); `agents` is deferred (§5.3) and not in AC3, so it is
    # deliberately excluded from the tier-1 requirement. `templates` register at T1
    # (§5.8, STORY-020 AC4); `risk_rules` contribute-rule at T1 (§5.8, STORY-021 —
    # a domain rule teaching the risk engine is trusted knowledge). The per-mode
    # tiers are also enforced by extensions.check_manifest; this is the field floor.
    has_t1 = any(not _is_empty(contributes.get(k))
                 for k in ("commands", "strengthens", "artifacts", "templates", "risk_rules"))
    if runs_code and tier_int != 2:
        problems.append("trust_tier must be 2 when setup.run/teardown or hooks are present (§7)")
    elif has_t1 and (tier_int is None or tier_int < 1):
        problems.append("trust_tier must be >= 1 when commands/strengthens/artifacts/templates/risk_rules are present (§7)")

    # Third-party (tier >= 1) manifests must pin their source (§8).
    if tier_int is not None and tier_int >= 1:
        source = obj.get("source")
        if _is_empty(source) or "@" not in str(source):
            problems.append("source must be pinned as owner/repo@<sha-or-tag> when trust_tier >= 1 (§8)")

    for i, c in enumerate(contributes.get("commands") or []):
        if not isinstance(c, dict):
            problems.append(f"contributes.commands[{i}] (must be a mapping)")
            continue
        for f in EXT_CMD_FIELDS:
            if _is_empty(c.get(f)):
                problems.append(f"contributes.commands[{i}].{f}")
        cmd_name = c.get("command")
        if isinstance(cmd_name, str) and cmd_name and not EXT_CMD_NAME_RE.match(cmd_name):
            problems.append(f"contributes.commands[{i}].command {cmd_name!r} must match "
                            f"[a-z][a-z0-9-]* (becomes a path/command name) (§4.2)")
        persona = c.get("persona")
        if isinstance(persona, str) and persona and not EXT_PERSONA_RE.match(persona):
            problems.append(f"contributes.commands[{i}].persona {persona!r} must match "
                            f"[a-z][a-z0-9_]* (a persona id) (§4.2)")

    for i, a in enumerate(contributes.get("artifacts") or []):
        if not isinstance(a, dict):
            problems.append(f"contributes.artifacts[{i}] (must be a mapping)")
            continue
        for f in EXT_ARTIFACT_FIELDS:
            if _is_empty(a.get(f)):
                problems.append(f"contributes.artifacts[{i}].{f}")
        ap = a.get("path")
        if isinstance(ap, str) and name and not ap.startswith(f".fab7/sdlc/x/{name}/"):
            problems.append(f"contributes.artifacts[{i}].path must start with .fab7/sdlc/x/{name}/ (§4.2)")
        at = a.get("type")
        if isinstance(at, str) and name and not at.startswith(f"{name}:"):
            problems.append(f"contributes.artifacts[{i}].type must be '{name}:<type>' (§4.2)")

    # Field floor for risk_rules (§5.8, STORY-021): a rule must be a mapping with a
    # name (the provenance handle). The raise-only schema (allowed keys, matchers,
    # list shapes) is enforced deeper by extensions.check_manifest; a nameless or
    # non-mapping rule is caught here so it is never silently dropped by normalize.
    for i, r in enumerate(contributes.get("risk_rules") or []):
        if not isinstance(r, dict):
            problems.append(f"contributes.risk_rules[{i}] (must be a mapping)")
            continue
        if _is_empty(r.get("name")):
            problems.append(f"contributes.risk_rules[{i}].name")

    # Registry-checked decoration legality (STORY-013 / FR-3): every normalized
    # decoration must address a real socket with an accepted mode at a declared
    # tier, and every hook record must be well-shaped (§8). The registry knowledge
    # lives in extensions.py (sealed core owns its own sockets); import it lazily
    # so this module stays importable when extensions.py is absent — that module
    # imports THIS one, so a top-level import here would be circular. A missing
    # extensions module degrades to the field checks above (pre-STORY-013 floor);
    # a bug inside the check is loud (not swallowed).
    try:
        import extensions as _ext  # noqa: E402 — scripts/ is on sys.path (script dir / caller)
    except ImportError:
        _ext = None
    if _ext is not None:
        problems.extend(_ext.check_manifest(obj))

    return problems


def validate_one(path, kind, semantic=True, prev=None):
    try:
        data = load_data(path)
    except FileNotFoundError:
        return [f"file not found: {path}"]
    except Exception as exc:  # noqa: BLE001 - report parse errors per file
        return [f"could not parse {path}: {exc}"]
    if data is None:
        return ["file is empty or unparseable"]

    if kind == "assignment":
        fields = required_fields_from_registry("shared_assignment_packet")
        return check_fields(data, fields)
    if kind == "result":
        fields = required_fields_from_registry("shared_result_contract")
        return check_fields(data, fields)
    if kind == "ledger":
        problems = check_ledger(data, semantic=semantic, path=path)
        if prev:
            try:
                prev_data = load_data(prev)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"could not parse --prev {prev}: {exc}")
            else:
                problems.extend(check_transitions(prev_data, data))
        return problems
    if kind == "gate":
        return check_gate(data)
    if kind == "skills-manifest":
        return check_skills_manifest(data)
    if kind == "proposal":
        return check_proposal(data)
    if kind == "retro":
        return check_retro(data)
    if kind == "extension":
        return check_extension(data, path)
    fail(f"unknown --type {kind}", code=2)


def fail(msg, code=2):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--type",
        required=True,
        choices=["assignment", "result", "ledger", "gate", "skills-manifest", "proposal", "retro", "extension"],
        help="contract to validate each file against",
    )
    parser.add_argument("--no-semantic", dest="semantic", action="store_false",
                        help="check required fields only; skip meaning checks (ledger)")
    parser.add_argument("--prev", help="prior ledger snapshot, to check status transitions (ledger only)")
    parser.set_defaults(semantic=True)
    parser.add_argument("files", nargs="+", help="artifact files (YAML or JSON)")
    args = parser.parse_args(argv)

    had_error = False
    for path in args.files:
        missing = validate_one(path, args.type, semantic=args.semantic, prev=args.prev)
        if missing:
            had_error = True
            print(f"FAIL {path}")
            for m in missing:
                print(f"  missing: {m}")
        else:
            print(f"OK   {path}")
    return 1 if had_error else 0


if __name__ == "__main__":
    sys.exit(main())
