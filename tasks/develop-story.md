# Task: develop-story

**Persona:** Devin (Build Engineer)
**Phase:** build
**Command:** `develop-story`
**Output:** Scoped implementation + `.fab7/sdlc/assignments/<id>.result.yaml`; Worker Result Contract

## Purpose

Implement exactly one ready story end to end, within its write scope, with tests and validation evidence — using a strict order-of-execution loop so the agent never marks work done before it is proven.

## Inputs

- One story contract (`.fab7/sdlc/stories/STORY-<id>.md`) with acceptance criteria, write scope, invariants, and validation commands
- Current status snapshot for this story (must be `ready`/`in-progress`)
- Any `decorations` (skills the Capability Scout attached for this story's stack)

## Preconditions

- `G0_PRECHECK`, `G1_READY`, and `G2_SCOPE` have passed for this story
- Acceptance criteria and validation commands are available and unambiguous
- This agent owns status, or status ownership is explicitly delegated by the orchestrator

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. Read the **entire** story contract and only the project context it cites. Do not load the PRD/architecture unless the story's notes direct you to. Load any `decorations` relevant to the write scope.
2. Mark the story `in-progress` in the ledger **only if** this agent owns status (otherwise note it for the orchestrator).
3. Select the next acceptance criterion to satisfy, in order. Track your progress in your own working notes — **do not edit the story contract; it is a Sol-owned spec, not a worksheet.**
4. Implement that criterion and its subtasks. Edit only paths inside the declared **write scope**.
5. Write or update tests that prove the criterion.
6. Run the story-specific validations for this criterion (`validation_commands`).
7. Only if **all** validations for the criterion pass: move on. Record the file(s) changed in your running file list (for the result contract).
8. Repeat steps 3–7 until every acceptance criterion is covered.
9. Run the full validation set (story tests, then the broader suite/lint). **Execute all tests — do not skip for time.**
10. Run the `story-dod-checklist` via `execute-checklist`. Resolve every item or record it as a blocker.
11. Write the dev-done result to `.fab7/sdlc/assignments/<id>.result.yaml` and the Worker Result Contract: files changed, tests added, per-criterion validation evidence, residual risk. **(elicit: false — agent-authored)**
12. Propose the story status `review` in the result contract (Ada records it in the ledger; set it yourself only if status ownership is delegated to you). **HALT** — do not self-review or proceed to the next story. **Do not write status or notes into the story file.**

## HALT / Blocking conditions

Return `status: blocked` (do not guess) when:

- Acceptance criteria conflict with each other or with an invariant.
- The write scope is insufficient to satisfy a criterion, or the change would touch paths outside scope.
- An unapproved new dependency is required.
- The same validation fails 3 times for the same reason.
- A regression appears in tests outside the story's scope.
- Unrelated user edits overlap the write scope mid-build.
- Any step requires a human product/UX/architecture/data/safety/spend decision.

## Output contract

- **Writes/updates:** files within the write scope; `.fab7/sdlc/assignments/<id>.result.yaml` (the dev-done result). **Never edits the story contract** — status, notes, and completion evidence live in the ledger and evidence artifacts, not the story.
- **Returns:** Worker Result Contract with files changed, acceptance coverage, validation evidence (`ran`/`not_run`), residual risk, `findings`, `open_decisions`, and `handoff` → `review`.

## Done when

- Every acceptance criterion is covered by passing tests, the full suite + lint pass (or failures are recorded as blockers), the DoD checklist is satisfied, the dev-done result is written with a proposed status of `review`, and the result contract is returned.
