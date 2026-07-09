# Fab7 Phase 1 Implementation Plan

Status: draft v0, 2026-07-09

This plan turns `docs/pivot_plan.md`,
`docs/implementation_readiness_checklist.md`, and
`docs/ledger_spec_v0.md` into the first implementation slice.

Phase 1 is not the full pivot. Phase 1 is the smallest shippable Fab7 core:

```text
ledger + record submit + ci-check + audit report + doctor + Claude plugin wrapper
```

---

## 1. Implementation Workflow

Use Spec Kit or ordinary issues to manage the work until Fab7 can govern
itself. Do not use the legacy Fab7 SDLC as the primary workflow for this
rewrite.

Reasoning:

- the legacy implementation is the BMad-shaped system being replaced
- Denim does not exist yet
- Fab7 governance cannot be dogfooded until the ledger and `ci-check` exist
- Spec Kit is useful now as an external planning discipline and future
  `fab7:speckit` adapter candidate

Dogfood sequence:

```text
Phase 1 prep:
  Spec Kit or issue tracker produces implementation tasks.

Phase 1 after ledger + ci-check:
  New PRs must submit Fab7 evidence records and pass fab7 ci-check.

Phase 2:
  Denim starts driving founder-facing work.
```

Dogfooding rhythm after PR 2:

```text
1. make code/docs changes
2. run validation against that commit
3. append Fab7 evidence in a ledger-only commit
4. do not change non-ledger files after the evidence commit without rerunning
   validation and appending fresh evidence
```

This follows the freshness rule in `docs/ledger_spec_v0.md`: evidence is stale
when non-ledger files differ between the evidence `git_ref` and PR head.

---

## 2. Goals

Phase 1 must prove these claims:

1. Fab7 core is usable without Claude Code.
2. A repo can initialize `.fab7/`.
3. A session or CI job can submit valid records.
4. A PR with an evidence-less terminal claim is blocked.
5. A PR with fresh evidence passes.
6. The Claude plugin is a distribution wrapper, not the identity of Fab7.
7. Generated plugin output is deterministic and drift-checked.

---

## 3. Non-Goals

Do not implement in Phase 1:

- Denim
- Muslin
- Spec Kit adapter
- Denim planning backends
- fabric registration
- fabric extension points
- extension trust model
- Codex or Cursor plugin packaging
- dashboard
- public marketplace submission
- migration from `.fab7/sdlc/`
- policy language
- signatures, sigstore, or in-toto
- GitHub identity binding for approvals
- rich MCP server
- blocking local hook enforcement

Any PR that introduces these surfaces in Phase 1 should be re-scoped.

---

## 4. CLI Installation Model

Fab7's primary install surface is a Python CLI tool. The Claude plugin wraps
that CLI; it is not the primary package.

Public install after release should mirror Spec Kit's GitHub-based `uv tool`
pattern documented in
<https://github.com/github/spec-kit/blob/main/docs/installation.md>:

```bash
uv tool install fab7-cli --from git+https://github.com/fab7hq/fab7.git@vX.Y.Z
fab7 --version
fab7 init
```

Local development install:

```bash
uv tool install --editable .
fab7 --version
```

Package requirements:

- Python 3.11+
- package/distribution name: `fab7-cli`
- console script: `fab7`
- `fab7 ci-check` must work after `uv tool install` with no Claude plugin
- GitHub Action uses the same CLI package path, not the Claude plugin

The repo must avoid publishing an unrelated PyPI package before the release
story is decided. Until then, GitHub-tag installs are the canonical
distribution path.

Record-submit DX contract:

- developers submit intent and evidence, not full JSON envelopes
- the CLI derives `id`, `v`, `work_item`, `created_at`, `actor`, `git_ref`,
  and `prev_hash`
- the CLI computes `artifact_digest` when `--artifact` is supplied
- the CLI computes `output_digest` when `--output-file` or equivalent captured
  output is supplied
- `output_digest` is optional in Phase 1 so a basic command/exit-code record
  remains easy to create
- raw command output is never stored in the ledger

Example:

```bash
fab7 record submit evidence \
  --kind command-run \
  --summary "pytest passed" \
  --command "pytest" \
  --exit-code 0 \
  --output-file /tmp/fab7-pytest.log \
  --claim rec_7a38c1d2e9f04a5db6c7e8f901234567
```

---

## 5. Target Layout

Authored source:

```text
core/
  fab7/
    __init__.py
    cli.py
    enums.py
    records.py
    ledger.py
    schema.py
    ci_check.py
    audit.py
    doctor.py
    git.py
    errors.py
    hooks.py
  tests/

plugins/
  fab7/
    plugin.yaml
    skills/
      using-fab7/
        SKILL.md
    surfaces/
      claude/
        commands/
          init.md
          audit.md
          doctor.md
    hooks.yaml
    scripts/
      fab7-hook.sh

scripts/
  build_plugins.py
  check_enums.py

build/
  plugins/
    claude/
      fab7/
        .claude-plugin/plugin.json
        skills/
        commands/
        hooks/hooks.json
        bin/fab7
        lib/fab7/

action/
  action.yml

pyproject.toml
```

Rules:

- `core/fab7` imports no fabric package.
- `core/fab7` names no Denim, Muslin, Spec Kit, or Superpowers namespace.
- `build/` is generated and committed.
- developers edit `core/`, `plugins/`, and `scripts/build_plugins.py`, never
  generated plugin files by hand.
- CI rebuilds plugin output and fails on diff.
- CI runs `python scripts/check_enums.py --check`.
- CI uses the Python package from `core/`, not the Claude plugin.

---

## 6. File Ownership

| File or directory | Purpose |
|---|---|
| `core/fab7/cli.py` | argument parsing and command dispatch |
| `core/fab7/enums.py` | single source of truth for closed values |
| `core/fab7/records.py` | record dataclasses/types, ID generation, canonical JSON |
| `core/fab7/schema.py` | envelope and payload validation |
| `core/fab7/ledger.py` | JSONL read/write, locking, chain verification |
| `core/fab7/ci_check.py` | merge-base diff checks, merge-ready policy |
| `core/fab7/audit.py` | human and JSON reports for one work item |
| `core/fab7/doctor.py` | repo, policy, dependency, and plugin health checks |
| `core/fab7/git.py` | git wrappers and freshness logic |
| `core/fab7/errors.py` | stable error codes and JSON error shape |
| `core/fab7/hooks.py` | minimal hook payload entrypoint for plugin hooks |
| `core/tests/` | unit and integration tests |
| `plugins/fab7/` | provider-agnostic plugin source |
| `scripts/build_plugins.py` | deterministic Claude plugin builder |
| `scripts/check_enums.py` | checks docs/schemas/code do not drift from enum registry |
| `build/plugins/claude/fab7/` | generated installable Claude plugin |
| `action/action.yml` | GitHub Action wrapper around `fab7 ci-check` |

---

## 7. PR Slices

### PR 0: specs and skeleton

Deliver:

- `docs/ledger_spec_v0.md`
- `docs/phase1_implementation_plan.md`
- `docs/plugin_build_v0.md`
- `pyproject.toml`
- empty package skeleton under `core/fab7`
- `core/fab7/enums.py`
- `scripts/check_enums.py --check`
- no generated plugin output yet unless the builder exists

Acceptance:

- docs are internally consistent
- package exposes `fab7 --help` after editable `uv tool install`
- no fabric imports or names in `core/fab7`
- enum check passes

### PR 1: ledger and record submit

Deliver:

- `fab7 init`
- `fab7 record submit`
- record envelope validation
- per-work-item JSONL append
- canonical hash and chain verification
- lock/CAS behavior
- CLI-derived fields and digests described in section 4

Acceptance:

- valid records append
- developers can create a useful record without hand-authoring JSON,
  `prev_hash`, or digest values
- malformed records fail
- artifact and output digests are computed by the CLI when source files are
  supplied
- concurrent same-work-item append serializes or fails safely
- hash chain verifies

### PR 2: ci-check

Deliver:

- `fab7 ci-check`
- merge-base detection
- append-only ledger diff check
- schema replay
- chain verification
- terminal claim/evidence validation
- evidence freshness validation
- approval and waiver field validation
- scope warning by default

Acceptance:

- evidence-less terminal claim blocks merge
- fresh evidence passes
- stale evidence blocks
- modified/deleted historical ledger lines block
- exit codes follow `docs/ledger_spec_v0.md`

### PR 3: audit and doctor

Deliver:

- `fab7 audit report --work-item <id>`
- optional `--json`
- `fab7 doctor`

Acceptance:

- audit summarizes work item, plans, claims, evidence, decisions, waivers
- doctor works outside Claude Code
- doctor reports missing `.fab7/`, invalid policy, invalid ledger, and plugin
  health when plugin context is present

### PR 4: GitHub Action

Deliver:

- `action/action.yml`
- documented workflow snippet for `.github/workflows/fab7.yml`
- workflow snippet uses `actions/checkout` with `fetch-depth: 0`, or an
  explicit base-ref fetch before `fab7 ci-check`

Acceptance:

- action invokes host-neutral `fab7 ci-check`
- action does not depend on Claude Code
- action returns merge-blocking failures as CI failures
- action has enough git history to compute the PR merge base

### PR 5: Claude plugin builder

Deliver:

- `plugins/fab7/plugin.yaml`
- `plugins/fab7/skills/using-fab7/SKILL.md`
- Claude commands for init/audit/doctor
- abstract hook intent in `plugins/fab7/hooks.yaml`
- `scripts/build_plugins.py`
- generated `build/plugins/claude/fab7/`

Acceptance:

- builder is deterministic
- rebuilding produces zero diff
- generated plugin has manifest, skills, commands, hooks, bin launcher, and
  vendored core
- generated plugin contains no Codex/Cursor artifacts

### PR 6: minimal Claude hooks

Deliver:

- hook handler entrypoint in `core/fab7/hooks.py`
- generated Claude hook config calls `bin/fab7 hook ...`
- sample payload tests

Acceptance:

- hook payload reaches core handler
- malformed hook payload produces a warning and does not block the edit
- Phase 1 hooks are advisory-only: they parse payloads, identify affected
  paths, warn on malformed Fab7 ledger writes, and may emit non-gating
  diagnostics
- Phase 1 hooks do not enforce scope, do not validate BMad/legacy artifacts,
  and do not replace explicit `record submit`
- hook behavior does not replace CI enforcement

---

## 8. CLI Contract

Implement command families only:

```bash
fab7 init
fab7 record submit ...
fab7 ci-check
fab7 audit report --work-item <id>
fab7 doctor
```

Internal plugin-support entrypoint:

```bash
fab7 hook scope-guard
fab7 hook artifact-validator
```

`fab7 hook` is not a user-facing command family. It exists so generated host
plugins have one stable entrypoint into core. Phase 1 hook handlers are
advisory-only; CI remains authoritative.

Dedicated sugar commands for approvals, waivers, migration, fabric
registration, and marketplace work are out of scope. Approval and waiver are
submitted through `fab7 record submit`.

Required exit codes:

| Exit | Meaning |
|---|---|
| `0` | success |
| `1` | validation or merge-ready failure |
| `2` | usage/configuration error |
| `3` | unexpected runtime error |

---

## 9. Validation Matrix

Minimum tests before Phase 1 is considered usable:

| Area | Required tests |
|---|---|
| init | creates `.fab7/ledger/records/`, `.fab7/state/`, `.fab7/fabrics/`, `.fab7/policy.yaml`; does not overwrite existing policy without explicit flag |
| reserved dirs | `state/` and `fabrics/` exist for stable repo shape, but no Phase 1 command depends on files inside them |
| record submit | appends valid records; rejects malformed JSON; derives work item id correctly |
| schema | rejects unknown core type; accepts namespaced type as non-gating |
| chain | verifies valid chain; rejects wrong genesis; rejects wrong `prev_hash` |
| append-only | rejects modified, deleted, inserted, truncated, or renamed ledger history |
| evidence | terminal claim without evidence fails; terminal claim with fresh evidence passes; stale evidence fails |
| approvals | missing `decided_by` fails; allowlist is enforced when configured |
| waivers | expired waiver fails; waiver cannot bypass integrity/schema checks |
| scope | absent scope warns by default; required scope can fail |
| audit | report summarizes claim/evidence/decision state |
| doctor | works outside Claude; detects invalid repo state |
| enums | `scripts/check_enums.py --check` fails on undocumented closed values |
| build | two consecutive builds are byte-identical |
| plugin | Claude artifact contains expected files and no other-host files |
| sealed core | `core/fab7` imports no fabric and names no fabric namespace |

Suggested commands:

```bash
python -m pytest core/tests
python scripts/build_plugins.py --target claude --check
fab7 doctor
fab7 ci-check --json
```

The exact command runner can change when `pyproject.toml` is created, but the
checks above must exist.

---

## 10. CI Jobs

Minimum repository CI for Phase 1:

1. lint/format check, if the repo adopts one
2. unit tests for `core/fab7`
3. integration tests using temp repos
4. plugin build drift check
5. enum drift check
6. sealed-core check
7. `fab7 ci-check` dogfood once PR 2 lands

The dogfood step starts as non-blocking until the repo has valid Fab7 records.
It becomes blocking before Phase 1 is declared complete.

---

## 11. Sealed-Core Check

Phase 1 must prevent accidental coupling to Denim or other adapters.

The sealed-core test should fail if `core/fab7` contains:

- imports from `plugins/`
- strings that name `denim`, `muslin`, `speckit`, `superpowers`, or
  `feature-dev` outside test fixtures explicitly marked as negative examples
- schemas for fabric-specific records
- fabric-specific gates

Allowed:

- generic terms such as `fabric`, `adapter`, `namespace`
- test fixtures under a path named `fixtures/negative/`

---

## 12. Human Decisions Before Coding

These checklist items still need explicit acceptance before implementation:

1. Phase 1 scope is limited to the surfaces in this document.
2. Core data path is `.fab7/ledger/`, `.fab7/state/`, `.fab7/fabrics/`,
   `.fab7/policy.yaml`.
3. Scope records are advisory by default in Phase 1.
4. Work item id derivation follows `docs/ledger_spec_v0.md`.
5. Generated `build/` output is committed and drift-checked.
6. Local Spec Kit state remains research state and is not copied into Phase 1
   implementation.
7. CLI distribution uses `uv tool install` with package name `fab7-cli` and
   console script `fab7`.

---

## 13. Done Criteria

Phase 1 is done when:

- this repo can run `fab7 init`
- a PR can submit a terminal claim and evidence
- `fab7 ci-check` blocks an evidence-less PR
- `fab7 ci-check` passes a proven PR
- `fab7 audit report` explains the work item state
- `fab7 doctor` works in a bare CI runner and inside Claude when plugin context
  is present
- Claude plugin installs from generated `build/plugins/claude/fab7/`
- CI proves generated plugin output is not drifted
- CI proves enum registry, schemas, docs, and code agree on closed values
- CI proves Fab7 core has no fabric dependency
- implementation did not add Denim, Spec Kit adapter, Codex/Cursor packaging,
  dashboard, migration, or extension system
