# Templates

Read this reference when you need durable SDLC artifacts. Adapt field names to the repository's existing conventions when they already exist.

Write each artifact to its default location under `.fab7/sdlc/` (see the Artifact Layout in `SKILL.md`), unless the project already has an equivalent home:

| Artifact | Default path |
|---|---|
| Status Ledger | `.fab7/sdlc/status.yaml` |
| Discovery Brief | `.fab7/sdlc/discovery/brief.md` |
| PRD | `.fab7/sdlc/design/prd.md` |
| Architecture | `.fab7/sdlc/design/architecture.md` |
| ADR | `.fab7/sdlc/design/adr/<id>.md` |
| UX Spec | `.fab7/sdlc/design/ux-spec.md` |
| Skills Manifest | `.fab7/sdlc/skills/manifest.yaml` |
| Story Contract | `.fab7/sdlc/stories/STORY-<id>.md` |
| Gate Record | inline in the ledger, or `.fab7/sdlc/<phase>/` notes |
| Handoff | `.fab7/sdlc/handoffs/<name>.md` |
| Review Report | `.fab7/sdlc/reviews/<id>.md` |
| Risk Profile | `.fab7/sdlc/reviews/<id>.risk.md` |
| NFR Assessment | `.fab7/sdlc/reviews/<id>.nfr.md` |
| Threat Model | `.fab7/sdlc/reviews/<id>.threat.md` |
| QA Gate | `.fab7/sdlc/reviews/<id>.gate.yaml` |
| Validation Record | `.fab7/sdlc/validation/<id>.md` |
| Release Record | `.fab7/sdlc/releases/<id>.md` |
| Incident / Rollback Record | `.fab7/sdlc/incidents/INC-<id>.md` |
| Retrospective | `.fab7/sdlc/retros/<scope>.retro.yaml` (enforced) + `.fab7/sdlc/retros/<scope>.md` |
| Worker Assignment | `.fab7/sdlc/assignments/<id>.packet.yaml` |
| Worker Result | `.fab7/sdlc/assignments/<id>.result.yaml` |
| Skill Proposal | `.fab7/sdlc/improvements/PROP-<id>.yaml` |
| Project Memory | `.fab7/sdlc/memory/{validation-commands,invariants,waivers,lessons}.yaml` |
| User Profile | `~/.fab7/sdlc/profile.yaml` |
| Extension Manifest | `ext/<name>/extension.yaml` |
| Extension State | `.fab7/sdlc/extensions.yaml` |

Extension State (`.fab7/sdlc/extensions.yaml`, written by `extend`) has no template block here — its canonical shape lives in `docs/extensions.md` §6 (Per-project state).

Code-graph state (manifest, index, seams) is **not** a core artifact — it is
produced by the bundled `code-graph` extension under its namespaced dirs
(`.fab7/sdlc/x/code-graph/`, `~/.fab7/sdlc/x/code-graph/`), docs/extensions.md §9. Core
keeps only the dormant evidence slots the extension fills (`risk.fan_in`,
`lessons.graph_anchor`).

The Status Ledger, Worker Assignment, and Worker Result are field-checked by `scripts/validate_artifacts.py` (types `ledger`, `assignment`, `result`). The QA Gate and Skills Manifest are YAML contracts with the required fields shown below; the validator also field-checks them (types `gate`, `skills-manifest`). Run the relevant check before using any of these to pass a gate.

## Section Ownership

The Story Contract is a **specification, authored entirely by Sol (Planning Lead)**. It states what to build — source-cited context, acceptance criteria, disjoint write scope, invariants, validation — and is not edited after the story is ready. Live status, gate decisions, and completion evidence do **not** live in the story: they belong in the ledger (`.fab7/sdlc/status.yaml`) and in the phase evidence artifacts (`.fab7/sdlc/reviews/`, `.fab7/sdlc/validation/`, `.fab7/sdlc/assignments/`). Build, review, QA, and validation workers write those artifacts and propose ledger changes to Ada — they never write back into the story. This keeps one source of truth for state and prevents the story spec from drifting out of sync with the ledger.

## Status Ledger

Use one live ledger for current state.

```yaml
version: 1
updated_at: "YYYY-MM-DDTHH:MM:SSZ"
owner: "orchestrator"
# Code-graph state is the code-graph extension's, recorded under
# .fab7/sdlc/x/code-graph/manifest.yaml — not a core ledger block (§9). Extensions
# never write the ledger directly (§7).
stories:
  STORY-001:
    title: "Short user-value title"
    status: "ready | in-progress | review | done | blocked | deferred | rolled-back"
    epic: "EPIC-001"
    sprint: "Sprint name or null"
    priority: "P0 | P1 | P2"
    dependencies: []
    blocked_by: []
    write_scope:
      - "path/or/module"
    validation_commands:
      - "command to run"
    invariants:
      - "constraint that must remain true"
    gates:
      G0_PRECHECK:
        decision: "pass | blocked | not-run"
        evidence: "artifact, command, or note"
        decided_by: "agent or human"
        decided_at: "YYYY-MM-DDTHH:MM:SSZ"
    audit:
      commit: null
      completed_at: null
      validation_artifact: null
      last_run_id: null
      status_reason: null
      blocked_reason: null
```

## Story Contract

````markdown
# STORY-001: Title

<!-- Specification, authored by Sol (Planning Lead). Not edited after the story is ready.
     Live status, gate decisions, and completion evidence do NOT go here — they live in
     .fab7/sdlc/status.yaml and .fab7/sdlc/{reviews,validation,assignments}/. -->

## Source
- PRD:
- UX:
- Architecture:
- Discovery:

## User Value

## Acceptance Criteria
- Criterion with observable behavior

## Nonfunctional Requirements
- performance:
- accessibility:
- security:
- reliability:

## Write Scope
- `path/or/module`

## Dependencies
- STORY-000

## Human Gates
| Gate | Question | Owner | Evidence Needed | Allowed Outcomes |
|---|---|---|---|---|

## Validation
```bash
command-to-run
```

## Invariants
- Constraint that cannot be violated
````

## Gate Record

```markdown
## Gate: G1_READY

Status: pass | blocked | not-run
Decision owner:
Evidence:
Blocked stories:
Reason:
Next action:
Decided at:
```

## Handoff

```markdown
# Handoff: Run or Story Name

## Current Phase

## Completed

## Artifacts Updated
- path:

## Status Changes

## Validations
| Check | Result | Evidence |
|---|---|---|

## Open Decisions
| Decision | Owner | Blocks | Evidence Needed |
|---|---|---|---|

## Next Recommended Phase

## Resume Instructions
```

## Review Report

```markdown
# Review Report

## Target
- Diff, branch, commit, story, or artifact:
- Spec context:

## Findings
| Classification | Severity | File/Artifact | Finding | Recommendation |
|---|---|---|---|---|

## Patches Applied

## Decisions Blocked

## Validations

## Status Recommendation
done | patch again | return to build | return to plan | ask human
```

## Retrospective

The learn stage produces **two** artifacts. The structured `<scope>.retro.yaml`
is the enforced one: `validate_artifacts.py --type retro` (and the PostToolUse
hook) reject it unless it extracts **≥1 lesson**, each naming the mistake, the
lesson, and a routed follow-up. The narrative `.md` is for humans.

Structured (`.fab7/sdlc/retros/<scope>.retro.yaml`) — **enforced**:

```yaml
scope: "sprint-2"
type: "sprint"                 # story | batch | sprint | epic | incident | review-cycle
completed_at: "YYYY-MM-DDTHH:MM:SSZ"
completed: ["STORY-001", "STORY-002"]
failed_or_blocked: ["STORY-003 blocked on data decision"]
lessons:                       # NON-EMPTY — a retro must extract at least one
  - mistake: "G4_REVIEW missed a null-deref that reached validation"
    lesson: "review must check nullable inputs to new public functions"
    followup: "add a DoD checklist item; propose via tune-skill"
    followup_phase: "review"   # discover|design|plan|build|review|validate|release
    graph_anchor: null         # optional <repo>/<symbol-or-seam-id> (M3.4)
# For a genuinely clean sprint, still record one:
#   - {mistake: "none observed", lesson: "<what kept it clean>", followup: "keep-doing", followup_phase: "learn"}
```

Narrative (`.fab7/sdlc/retros/<scope>.md`) — for humans:

```markdown
# Retrospective

## Scope

## What Completed

## What Changed Compared With Plan

## What Failed or Blocked

## Review and Validation Gaps

## Lessons
| Mistake | Lesson | Follow-Up Phase | Owner |
|---|---|---|---|

## Docs Updated

## Deferred Work
```

## Incident / Rollback Record

Use when a released change is rolled back or a production regression is traced to recent SDLC work. Pairs with the Incident and Rollback loop in `references/lifecycle.md`.

```markdown
# Incident INC-<id>: Short title

## Summary
- Trigger:            # which release rollback trigger fired, or external report
- Symptom:
- Blast radius:       # who and what was affected
- Severity:           # sev1 | sev2 | sev3
- Detected at:
- Resolved at:

## Linked Work
- Story:              # STORY-<id>, now `rolled-back`
- Release record:     # .fab7/sdlc/releases/<id>.md

## Rollback
| Field | Value |
|---|---|
| Action taken |       <!-- flag flip / revert / redeploy previous --> |
| Pulled by | |
| Time | |
| Resulting state |    <!-- fully reverted / partial / mitigated --> |
| Symptom cleared? |   <!-- yes / no, after rollback --> |

## Gate-Escape Analysis
| Escaped Gate | Why it passed | Fix that closes the gap | Follow-Up Phase | Owner |
|---|---|---|---|---|

## Corrective Actions (restore the feature safely)
-

## Preventive Actions (stop recurrence)
-

## Status
Ledger updated: story `rolled-back`; follow-ups routed with owners.
```

## Worker Assignment

Use this template before spawning or simulating any subagent. See the Role Registry index in `references/agents.md` and the command surface in `references/commands.md`; read each persona block and the command's task from the canonical `agents/subagents.yaml`.

```yaml
assignment_id: "short-stable-id"
role: "<persona display_name, e.g. Devin (Build Engineer)>"
command: "<the persona's command, e.g. develop-story>"
phase: "discover | design | plan | build | review | validate | release | learn"
objective: "one-sentence task"
inputs:
  user_request: ""
  source_artifacts: []
  status_snapshot: ""
  constraints: []
  human_decisions: []
scope:
  read_paths: []
  write_paths: []
validation:
  commands: []
  required_evidence: []
output:
  artifact_path: ""
  response_format: "Worker Result Contract"
stop_conditions: []
```

## Worker Result

Require this shape from every subagent before using its result for gates or status changes.

```yaml
assignment_id: ""
role: ""
status: "completed | blocked | partial"
summary: ""
artifacts:
  created_or_updated: []
  proposed_only: []
write_scope_used: []
validation:
  ran: []
  not_run: []
findings: []
open_decisions: []
handoff:
  next_phase: ""
  next_action: ""
```

## Discovery Brief

Owner: Mara (Discovery Analyst). Output of `write-brief`.

```markdown
# Discovery Brief: <topic>

## Problem / Opportunity
<one sentence>

## Users / Stakeholders

## Evidence
| Observation | Source | Evidence or assumption |
|---|---|---|

## Constraints

## Risks & Unknowns

## Decision Points
| Decision | Type (product/technical/data/operational/human) | Owner |
|---|---|---|

## Out of Scope

## Recommended Next Phase
```

## PRD

Owner: Paul (Product Manager). Output of `create-prd` / `create-epic`.

```markdown
# PRD: <product or feature>

## Source
- Discovery:

## Problem & Goals

## Users & Personas

## Functional Requirements
| ID | Requirement | Source | Maps to capability |
|---|---|---|---|

## Nonfunctional Requirements
| ID | NFR | Owner | Test strategy |
|---|---|---|---|

## Epics
| Epic | Goal | Acceptance theme |
|---|---|---|

## Out of Scope

## Open Decisions
| Decision | Owner | Blocks |
|---|---|---|
```

## Architecture

Owner: John (Solution Architect). Output of `create-architecture` / `tech-eval`.

```markdown
# Architecture: <system or feature>

## Source
- PRD:

## Context & Constraints

## Decisions
| ID | Decision | Rationale | ADR |
|---|---|---|---|

## Components & Data Flow

## Invariants
- Constraint that must remain true

## Implementation Guardrails

## Risks & Tradeoffs

## Open Decisions
| Decision | Owner | Blocks |
|---|---|---|
```

## ADR

Owner: John (Solution Architect). Output of `write-adr`. One decision per file.

```markdown
# ADR-<id>: <title>

## Status
proposed | accepted | superseded by ADR-<id>

## Context

## Decision

## Consequences

## Alternatives Considered
```

## UX Spec

Owner: Uma (UX Designer). Output of `create-ux-spec`.

```markdown
# UX Spec: <feature>

## Source
- PRD:

## Flows

## States & Edge Cases

## Accessibility

## UX Acceptance Criteria
- [ ] Observable UX behavior

## Non-Goals

## Open Decisions
| Decision | Owner | Blocks |
|---|---|---|
```

## Risk Profile

Owner: Quinn (Test Architect). Output of `risk-profile`. Score = probability x impact (each 1–3, so 1–9). Bands: `>= 9` FAIL, `>= 6` CONCERNS, else acceptable.

```markdown
# Risk Profile: STORY-<id>

## Risks
| Risk | Probability (1-3) | Impact (1-3) | Score | Band |
|---|---|---|---|---|

## Top Risks & Mitigations

## Residual Risk
```

## NFR Assessment

Owner: Quinn (Test Architect). Output of `nfr-assess`. Advisory input to `G4_REVIEW` — it does not hard-block. Status per attribute: `PASS` (target met with evidence), `CONCERNS` (gap or unverified target), `FAIL` (target violated).

```markdown
# NFR Assessment: <id>

## Story & Targets
- Story:
- Declared NFR targets:      <!-- unknown targets stay unknown; never invent a threshold -->

## Attributes
| Attribute | Status | Evidence |
|---|---|---|
| security | | |
| performance | | |
| reliability | | |
| maintainability | | |

## Gaps & Recommended Follow-Ups

## Targets Needing a Human
| Target | Owner |
|---|---|
<!-- targets only a human can set or waive; never inferred -->
```

## Threat Model

Owner: Sam (Security Reviewer). Output of `threat-model`. Feeds `G4_REVIEW`. Every residual risk is classified (`decision_needed | patch | defer | dismiss`) — unresolved security risk is a decision blocker, never silently dismissed.

```markdown
# Threat Model: <id>

## Assets
<!-- what an attacker would want: data, credentials, capabilities, high-impact state -->

## Entry Points
<!-- where untrusted input enters: requests, params, files, queues, model/tool output -->

## Trust Boundaries

## Threats & Required Invariants
| Boundary | Threat | Security Invariant That Must Hold |
|---|---|---|

## Residual Risk
| Finding | Classification | Reason |
|---|---|---|
<!-- Classification: decision_needed | patch | defer | dismiss (with reason) -->

## Human Security Decisions
| Decision | Owner |
|---|---|
<!-- never accepted by inference -->
```

## QA Gate

Owner: Quinn (Test Architect). Output of `qa-gate`. Advisory input to `G4_REVIEW` — a `FAIL` is required evidence the orchestrator must resolve, not a unilateral stop. Field-checked by `validate_artifacts.py --type gate`.

```yaml
review_id: ""
story: ""
decision: "PASS | CONCERNS | FAIL | WAIVED"
evidence:
  - "path to risk/nfr/trace artifact"
top_issues:
  - "issue that drove the decision"
waiver:
  owner: null            # named human; required only for WAIVED
  reason: null
  expiry: null
note: "Advisory input to G4_REVIEW; the orchestrator records the gate."
decided_by: ""
decided_at: ""
```

## Validation Record

Owner: Val (Validation Runner). Output of `run-validations` / `capture-evidence`.

```markdown
# Validation Record: STORY-<id>

## Environment

## Checks
| Check | Command | Result | Evidence |
|---|---|---|---|
<!-- Result: pass | fail | blocked | skipped -->

## Failures & Follow-ups

## Residual Risk
```

## Release Record

Owner: Rex (Release Manager). Output of `plan-release` / `rollback-plan` / `signoff-check` / `post-release-check`. Required for high-risk releases (`G7_RELEASE`).

```markdown
# Release Record: <id>

## Change
- Story:

## Preconditions
- G4_REVIEW: <complete, no unresolved decision_needed>
- G5_VALIDATE: <passed, or failures accepted by owner>

## Deploy
- Target:
- Mechanism (who or what executes):

## Rollback Plan
| Field | Value |
|---|---|
| Action |   <!-- flag flip / revert / redeploy previous --> |
| Trigger | |
| Who can pull | |

## Human Sign-Off
| Approver | Decision | Time |
|---|---|---|
<!-- never inferred -->

## Post-Release Validation
| Check | Result | Owner |
|---|---|---|
```

## Skills Manifest

Owner: Scout (Capability Scout). Output of `discover-skills` / `rank-skills` / `decorate-roles`. The project's capability decoration registry. No skill is installed before its `trust_decision` is recorded by a human at `G_SKILLS_TRUST`. Field-checked by `validate_artifacts.py --type skills-manifest`.

```yaml
version: 1
discovered_at: "YYYY-MM-DDTHH:MM:SSZ"
skills:
  - name: "nextjs"
    source: "vercel-labs/skills@nextjs"
    install_count: 12000
    stars: 800
    reputation: "trusted-owner"          # allowlist hit | unknown
    decorates: ["John (Solution Architect)", "Devin (Build Engineer)"]
    phase: ["design", "build"]
    status: "proposed | approved | installed | rejected"
    rank: null
    trust_decision:
      decided_by: null                    # named human; required before install
      decided_at: null
      rationale: null
```

## Skill Proposal

Owner: Lena (Learning Scribe). Output of `tune-skill`. A proposed diff to fab7-sdlc
**itself**, gated by `G_SKILL_EVOLUTION`: applied only after a human records
`trust_decision`. Field-checked by `validate_artifacts.py --type proposal`; the
`approved`/`applied` statuses require a recorded decider. Every proposal carries
the regression `eval_case` that would have caught the gap.

```yaml
id: "PROP-001"
created_at: "YYYY-MM-DDTHH:MM:SSZ"
trigger: "incident INC-003 gate-escape: G4_REVIEW missed a null-deref class"
change_kind: "checklist-item"   # | task-halt-condition | gate-evidence | sink-pattern | eval-case
target_file: "checklists/story-dod-checklist.md"
proposed_diff: |
  --- a/checklists/story-dod-checklist.md
  +++ b/checklists/story-dod-checklist.md
  @@
  +- [ ] Nullable inputs to new public functions have an explicit guard or test
rationale: "This class of defect escaped review 3× in the last 2 sprints."
eval_case:                       # appended to evals/evals.json on apply
  id: 13
  prompt: "Use fab7-sdlc to review a diff that dereferences an optional without a guard."
  checks:
    - {type: output_matches, pattern: "null|guard|optional"}
status: "proposed"               # proposed | approved | applied | rejected
trust_decision:
  decided_by: null               # named human; required before approved/applied
  decided_at: null
  rationale: null
```

## Project Memory

Owner: Lena writes lessons/waivers; Sol/Devin/Val read validation-commands;
John/Sam read invariants. Tier-2 (project) structural memory under
`.fab7/sdlc/memory/`. All files are optional — absent means "fall back to current
behavior". Memory is **evidence**, never governance-overriding instructions.

```yaml
# .fab7/sdlc/memory/validation-commands.yaml — the project's REAL check commands,
# discovered once and reused instead of re-derived each run.
version: 1
commands:
  test: "npm test"
  lint: "npm run lint"
  typecheck: "tsc --noEmit"
```

```yaml
# .fab7/sdlc/memory/invariants.yaml — durable constraints; source ties each to why.
version: 1
invariants:
  - id: "INV-001"
    statement: "totals are never negative"
    source: "adr"          # adr | incident | seam
    guard_test: "test/checkout/total.spec.ts::negative"
```

```yaml
# .fab7/sdlc/memory/waivers.yaml — append-only history of gate waivers (drives the
# ≥3-consecutive adaptation proposal; see scripts/adaptation.py).
version: 1
waivers:
  - gate: "G5_VALIDATE"
    story: "STORY-014"
    reason: "flaky e2e suite, tracked in INC-002"
    decided_by: "brian"
    decided_at: "2026-07-01T00:00:00Z"
```

```yaml
# .fab7/sdlc/memory/lessons.yaml — durable lessons; graph_anchor (M3.4) links a
# lesson to a symbol/seam so route surfaces it when scope touches the anchor.
version: 1
lessons:
  - id: "LES-001"
    lesson: "Migrations must ship with a backfill or a down-migration."
    source_retro: ".fab7/sdlc/retros/sprint-2.md"
    graph_anchor: null       # <repo>/<symbol-or-seam-id> (M3.4)
    surfaced_count: 0
```

## User Profile

Tier-3 (user/org) memory at `~/.fab7/sdlc/profile.yaml`. Sets **defaults** for
ceremony and risk and names sign-off owners; it never resolves a human-decision
gate. Adaptation writes here only after explicit human confirmation.

```yaml
version: 1
ceremony: "standard"          # minimal | standard | strict
default_risk: "normal"        # normal | high
signoff_owners:
  release: "brian"
  skills_trust: "brian"
  skill_evolution: "brian"
trusted_skill_owners: []      # extends config/policy.yaml owner_allowlist
```

## Seams Manifest

Owner: Scout (Capability Scout). Output of `discover-seams`. Cross-repo
connections that live in no AST (shared DB tables, request-path strings, queue
topics, RPC stubs). Field-checked by `validate_artifacts.py --type seams`. A seam
becomes a governing invariant only on human confirmation: `confirmed` requires a
recorded `trust_decision` (the `G_SKILLS_TRUST` pattern). Every seam cites the
concrete evidence it was inferred from.

```yaml
version: 1
discovered_at: "YYYY-MM-DDTHH:MM:SSZ"
seams:
  - id: "verdict-enum"
    kind: "shared-db"        # shared-db | http | grpc | pubsub | websocket | other
    endpoints: ["core/Verdict", "backend/VerdictEnum"]
    evidence:                # non-empty; file:line or table/route citations only
      - "core/verdict.go:12 defines Verdict (ALLOW=0..HALT=4)"
      - "backend/verdict.enum.ts:3 defines VerdictEnum with the same integers"
    status: "proposed"       # proposed | confirmed | rejected
    trust_decision:
      decided_by: null       # named human; required before confirmed
      decided_at: null
      rationale: null
    invariant: null          # filled on confirmation; mirrored to memory/invariants.yaml
```

## Extension Manifest

Lives at `ext/<name>/extension.yaml`; its presence IS the extension's
registration (see `docs/extensions.md`). Field-checked by
`validate_artifacts.py --type extension`: unknown keys under `contributes` are an
**error** (bump `requires_core` for a newer core, never add undeclared keys), the
`trust_tier` must match the contributions (code-running → 2; commands/artifacts →
≥ 1), and a `trust_tier >= 1` manifest must pin its `source`.

```yaml
name: "code-graph"           # [a-z][a-z0-9-]* ; not reserved (core/fab7/fab7-sdlc or a persona id)
version: "0.1.0"
description: "Cross-repo code graph: blast-radius scopes, /fab7-sdlc:explore"
requires_core: ">=0.1"       # semver range against core VERSION
trust_tier: 2                # 0 knowledge · 1 commands/artifacts · 2 setup/hooks
source: "fab7hq/code-graph@0.1.0"   # required (owner/repo@<sha-or-tag>) when trust_tier >= 1
requires_tools:              # external binaries; checked at setup, never auto-installed
  - {bin: "codegraph", install_url: "https://github.com/colbymchenry/codegraph", optional: true}
setup:                       # runs at ENABLE (tier 2); teardown must reverse it
  questions:
    - {id: "engine", prompt: "Code graph engine?", options: ["codegraph", "scan", "none"], default: "scan"}
  run: ["python3 {ext}/scripts/setup.py --engine {engine}"]      # {ext} -> absolute ext dir at gen time
  teardown: ["python3 {ext}/scripts/setup.py --remove"]
contributes:                 # at least one non-empty; only the keys below are allowed
  commands:
    - {persona: "capability_scout", command: "explore", task: "tasks/explore.md", alias: "flat"}
  agents: []                 # new personas (namespaced fab7-sdlc-<name>-<persona>)
  skill: "skill/"            # optional agent-facing knowledge dir
  hooks: []                  # declarative event subscriptions (tier 2)
  strengthens:
    - {gate: "G2_SCOPE", evidence: "blast-radius disjointness",
       check: "python3 {ext}/scripts/graph.py disjoint --a {a} --b {b}"}
  artifacts:
    - {path: ".fab7/sdlc/x/code-graph/seams.yaml", type: "code-graph:seams",
       validator: "{ext}/scripts/validate_seams.py"}   # path under .fab7/sdlc/x/<name>/ ; type "<name>:<type>"
  checklists: []             # may ADD items to existing checklists, never remove
```
