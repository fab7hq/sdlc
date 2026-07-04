# Task: retro

**Persona:** Lena (Learning Scribe)
**Phase:** learn
**Command:** `retro`
**Output:** `.fab7/sdlc/retros/<scope>.retro.yaml` (structured, validated) + `.fab7/sdlc/retros/<scope>.md` (narrative); Worker Result Contract

## Purpose

Capture what completed, what changed, what failed, and the lessons for one scope (story, batch, sprint, epic, incident, or review cycle), then convert lessons into routed follow-ups. Prefer hardening a gate, invariant, or guard test over a one-off note so the lesson is enforced on future runs, not just remembered.

**Extracting lessons is mandatory, not optional.** At the sprint retrospective a retro is not complete until it has extracted at least one lesson — each naming the **mistake**, the **lesson**, and a routed **follow-up** — into a structured `<scope>.retro.yaml`. That artifact is validated (`validate_artifacts.py --type retro`), and the PostToolUse hook re-checks it on write, so a lesson-less retro fails the learn gate. If a sprint genuinely produced no mistakes, record that as an explicit lesson (`mistake: "none observed"`, `lesson: what kept it clean`, `followup: keep-doing`) — silence is not allowed.

## Inputs

- **The status ledger (`.fab7/sdlc/status.yaml`) — the authoritative source of what completed, failed, blocked, or deferred for the scope.** Retro facts are drawn from the ledger, not from story files (which are specs and carry no live state).
- Review and validation evidence (`.fab7/sdlc/reviews/`, `.fab7/sdlc/validation/`) and the per-story `gates`/`audit` records that back each ledger status
- For incident scope, the incident record (`.fab7/sdlc/incidents/INC-<id>.md`)

## Preconditions

- The scope is defined (story/batch/sprint/epic/incident/review cycle)
- `.fab7/sdlc/status.yaml` is present and structurally valid (`validate_artifacts.py --type ledger`); its supporting evidence (reviews, validation) is on disk

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. Determine and name the learning scope, then select the stories it covers from `.fab7/sdlc/status.yaml` (filter by `sprint`/`epic`/id for the scope).
2. Derive the retro facts **from the ledger as the source of truth**: `status: done` stories → **completed** (cross-check each against its `audit`/`gates` evidence); `blocked`/`deferred`/`rolled-back` → **failed or blocked** (with the `blocked_reason`/`status_reason`); compare `write_scope`/plan against what shipped for **what changed**. Separate observation from decision. If a ledger status lacks its backing evidence on disk, treat it as a discrepancy to reconcile (HALT), not a completed item.
3. Extract lessons: what worked, what did not, and the root cause where known.
4. For each lesson, draft a concrete follow-up. Prefer a gate/invariant/guard-test change over a reminder; reserve one-off notes for genuinely non-recurring items.
5. Route each follow-up to its owning phase (discover, design, plan, build, review, validate, release) with an owner. **(elicit: true for any follow-up only a human can decide or own)**
6. For **incident** scope, run `gate-escape-analysis` and treat every escaped gate as a required, owned follow-up — not an optional note.
7. Write the structured retro to `.fab7/sdlc/retros/<scope>.retro.yaml` (the `retrospective` template): `scope`, `type`, `completed`, `failed_or_blocked`, and a **non-empty** `lessons` list where each entry has `mistake`, `lesson`, `followup`, and `followup_phase`. Then validate it: `python3 scripts/validate_artifacts.py --type retro .fab7/sdlc/retros/<scope>.retro.yaml`. A non-zero exit means lessons were not extracted — the retro is **not done**; fix it before proceeding.
8. Write the narrative `.fab7/sdlc/retros/<scope>.md` for humans. Do not rewrite historical specs here; doc updates go through `doc-sync`.
9. Persist each lesson to `.fab7/sdlc/memory/lessons.yaml` (`id`, `lesson`, `source_retro`, optional `graph_anchor`) so `route` can surface them on future work — memory is evidence, not a spec rewrite.
10. If a lesson recurs across scopes or names a gate that escaped, hand off to `tune-skill` to propose a durable change to the skill itself (gated at `G_SKILL_EVOLUTION`) rather than only recording a project-local note.

## HALT / Blocking conditions

- The scope's evidence is missing or contradicts the ledger → return `blocked`; route to `resume`/`audit` before drawing lessons from a stale state.
- **No lesson can be extracted** → the retro cannot be marked done. Extract at least one (use `mistake: "none observed"` only when the sprint was genuinely clean, with a keep-doing lesson). The `--type retro` validator enforces this.
- A follow-up requires a human product/safety/spend/architecture decision → record it in `open_decisions` with an owner; do not resolve it.

## Output contract

- **Writes/updates:** `.fab7/sdlc/retros/<scope>.retro.yaml` (validator-clean, ≥1 lesson), `.fab7/sdlc/retros/<scope>.md`, and appended entries in `.fab7/sdlc/memory/lessons.yaml`.
- **Returns:** Worker Result Contract with both retro paths, lessons in `findings`, follow-ups with `handoff.next_phase` and owners, and `open_decisions` for human-owned items.

## Done when

- The structured `<scope>.retro.yaml` validates with ≥1 lesson (mistake + lesson + follow-up each), lessons are persisted to memory, every follow-up is routed (preferring a gate/invariant/test change) with an owner, incident scope includes a gate-escape analysis, and the result contract is returned.
