# Changelog

## Unreleased

### Component model v2 — one primitive, one injection surface (2026-07-07)

The extension system moved from seven special-cased contribution points to a
single generic model: **decoration** (anything that shapes an outcome, composed
at scan time under a declared algebra) and **hooks** (bounded reactions to
lifecycle events). Delivered across six epics (M1→M6); every socket the
architecture declares is now enumerable, validatable, and enforced, and the
design docs (`docs/architecture.md`, `docs/extensions.md`) carry no stale
"(v2) / not-yet-implemented" markers — they are the acceptance criteria again.

- **M1 sockets** — `extensions.py points` emits the machine-readable socket
  registry (kind:id, modes, exclusivity, polarity, min-tier, arity); manifest
  sugar keys compile to decoration/hook records queried by one generic
  `decorations --target <kind>:<id>`; illegal target×mode / trust-tier /
  `<ext>:`-target decorations are rejected at enable time; single-arity
  evidence slots (`blast-radius`) contest-to-nobody with a materialized grant;
  a tool-less extension degrades visibly instead of failing.
- **M2 events** — an event envelope in `events.py` and the full v1 emission set
  (`scan:completed`, `extension:enabled/disabled`, `gate:evaluated`,
  `phase:entered/exited`, `story:status-changed`, `packet:built`,
  `result:returned`); a shared dispatcher serves every event with per-record
  `budget_ms`; strengthening-check crashes block their gate (fail-closed) while
  reaction hooks never block a write (fail-open). `annotate`/`propose` verbs are
  reserved in schema; their execution lands with the first bridge extension.
- **M3 socket-fill** — checklist `append-items` (provenance-tagged `[from
  <ext>]`), namespaced `<ext>:<name>` templates (no core shadowing), and
  `config:risk-rubric` `contribute-rule` (raise-only, provenance in
  `risk_basis`) are all consumed by core, not just declared.
- **M4 one-idiom** — core prose consults extensions through exactly one sentence
  shape (`apply the enabled decorations for <target>`), CI-guarded against the
  legacy incantations; Scout's skills manifest speaks component addresses.
- **M5 devkit** — `extensions.py conform` runs L0–L4 as one entry point;
  `extend scaffold <name>` emits a pre-wired provider or citizen extension; both
  bundled extensions (`code-graph`, `skills-discover`) pass conformance L0–L4 in
  CI unmodified in behavior — the acceptance test that v2 changed wording, not
  behavior.
- **M6 hardening** — the context-budget question became a cap + a measurement
  (`INDEX_LINE_CAP` enforced at generation + a fat-roster routing eval), and the
  docs truth-up removed every v2 marker against its shipping story.
- The v1 per-capability query CLI forms (`resolve --slot`,
  `strengthens --gate/--input`) were **removed outright** — no deprecation shim
  (pre-1.0, straight to v2). Manifest sugar keys are the authoring API and are
  unchanged.

### Codex & Cursor parity with Claude Code
- The installer now generates each ecosystem's NATIVE integration from the one
  canonical registry (`agents/subagents.yaml`), so Codex and Cursor get the same
  experience as Claude Code instead of only an `AGENTS.md` pointer:
  - **Subagents** — Codex `.codex/agents/fab7-sdlc-*.toml` (`developer_instructions`),
    Cursor `.cursor/agents/fab7-sdlc-*.md`. The persona/contract body is shared
    verbatim with the Claude Code subagents, so a delegated worker behaves
    identically regardless of which tool loads it.
  - **Slash commands** — Cursor `.cursor/commands/fab7-sdlc-*.md`; Codex
    `~/.codex/prompts/fab7-sdlc-*.md` (Codex only scans the global prompts dir, so
    these are written to `$HOME` and removed on uninstall).
  - **Enforcement hooks** — the same write-scope + artifact-validation guards
    wire into `.codex/hooks.json` and `.cursor/hooks.json` (blocking via exit 2 /
    `permission: deny`). Codex additionally gets a marked project-trust entry in
    `~/.codex/config.toml` (project hooks load only for trusted projects); Cursor
    gets an always-applied discovery rule at `.cursor/rules/fab7-sdlc.mdc`.
  - The write-scope and artifact hooks now understand Codex `apply_patch` payloads
    (multi-file patches are checked per file) alongside Claude/Cursor Edit/Write.
- New installer flags `--codex` / `--cursor` (emit one ecosystem); `--agents` and
  `--all` emit both. Enforcement-hook install and `--uninstall` now cover all
  three targets, and CI's install/uninstall smoke asserts the new adapters.

## 0.1.0 — first release

fab7-sdlc: a software development lifecycle for AI agents — durable artifacts,
enforced gates, independent review, cross-repo memory, and lessons that compound
over time. Works with Claude Code and Codex / agents-standard tools.

### Lifecycle & governance
- Eight-phase lifecycle (discover → design → plan → build → review → validate →
  release → learn) run by 14 named specialist personas, each a real subagent
  (`subagent_type: fab7-sdlc-<role>`) with a bounded command surface, an assignment
  packet, and a required Worker Result Contract. `agents/subagents.yaml` is the
  single canonical registry; docs and adapters are generated from it.
- Deterministic gate ladder (`G0`–`G7`) plus human-only gates
  (`G_SKILLS_TRUST`, `G_SKILL_EVOLUTION`) that are never resolved by inference.
- Durable artifacts under `.fab7/sdlc/` (ledger, stories, reviews, validation,
  releases, incidents, retros, handoffs) — any later agent resumes from disk,
  not chat. Plain YAML/Markdown; no lock-in.
- Artifact validator (`scripts/validate_artifacts.py`) with structural and
  semantic checks: field contracts for 8 artifact types, legal status
  transitions, `done` requires on-disk validation evidence, passed gates require
  evidence + decider, waivers require a named human.
- Deterministic risk rubric (`scripts/risk.py` + `config/risk-rubric.yaml`):
  path/keyword triggers and graph fan-in decide risk level and required gates;
  ceremony can add rigor for high-risk work, never remove a human gate.
- Ledger compare-and-swap (`scripts/ledger_cas.py`) so concurrent status writes
  are detected instead of clobbered.

### Mechanical enforcement (Claude Code hooks)
- Write-scope guard (PreToolUse): blocks edits outside an in-progress story's
  write scope; fails open when fab7-sdlc isn't active.
- Artifact auto-validation (PostToolUse): every `.fab7/sdlc/` artifact write is
  validated on the spot.
- Hooks are installed into the personal, gitignored `.claude/settings.local.json`
  (hook commands carry machine-specific paths and never belong in the shared
  `settings.json`); only fab7-sdlc-tagged entries are ever added or removed.

### Composition & skill decoration
- Personas compose existing runtime skills as engines — `code-review`,
  `security-review`, `verify`/`run`, `deep-research` — with inline fallbacks.
- Scout (Capability Scout) discovers external skills via the find-skills
  algorithm and decorates the matching specialist; installs pass a deterministic
  quality bar plus recorded human sign-off (`G_SKILLS_TRUST`). Requires the
  `find-skills` skill.

### Learning & memory
- Three memory tiers: run (`.fab7/sdlc/`), project (`.fab7/sdlc/memory/` — lessons,
  invariants, waivers, validation commands), and user (`~/.fab7/sdlc/profile.yaml`).
- Lesson extraction is enforced: a retro must produce a validated
  `<scope>.retro.yaml` with at least one lesson (mistake + lesson + routed
  follow-up) or the learn gate fails.
- Adaptation is proposed, never silent: a gate waived on 3+ consecutive stories
  raises an `adaptation_proposed` question for the human (`scripts/adaptation.py`).
- Skill evolution: recurring lessons become a human-gated diff to fab7-sdlc itself
  (`tune-skill` → `G_SKILL_EVOLUTION`), shipped with the regression eval case
  that would have caught the mistake.
- Append-only telemetry (`.fab7/sdlc/events.jsonl` via `scripts/events.py`):
  gates, transitions, HALTs, waivers — queryable for retros.

### Cross-repo code graph & explore
- Every install registers the repo in global memory (`~/.fab7/sdlc/registry.yaml`)
  and symlinks it into `~/.fab7/sdlc/graph/workspace/`, so one graph spans all
  repos that use fab7-sdlc; uninstall deregisters and prunes.
- Provider-agnostic graph (`scripts/graph.py` + `config/graph-providers.yaml`):
  external engines (codegraph, …) preferred, with a portable stdlib `scan`
  fallback that always works. `build --global` indexes the whole workspace
  (codegraph's SQLite spans every repo when installed).
- `/fab7-sdlc:explore <question>` answers "how/where does X work" across all
  registered repos — symbol definitions, usages, blast radius — preferring
  codegraph's MCP and citing `repo/path` for every claim.
- Graph-aware governance: write scopes derived from blast radius (`G2_SCOPE`
  catches caller-overlap collisions path prefixes miss), risk scoring rises with
  fan-in, and cross-language relations come from human-confirmed seams
  (`discover-seams`), never guessed AST edges.

### Installer & tooling
- One-command interactive installer (`curl … install.sh | bash`): choose target
  (Claude Code `.claude/skills/` and/or Codex `.agents/skills/` + AGENTS.md
  pointer), scope, enforcement hooks, and code-graph provider. Idempotent
  upgrades; clean `--uninstall` reverses everything.
- Per-environment adapters (Claude Code subagents + `/fab7-sdlc:*` slash commands)
  are generated at install time from the registry (`scripts/gen.py`); committed
  doc tables are drift-checked in CI.
- Executable eval harness (`scripts/run_evals.py`) with golden artifact trees,
  a unit test suite (80 tests), and CI covering tests, evals, codegen drift, and
  a full install/uninstall smoke.
