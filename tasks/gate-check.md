# Task: gate-check

**Persona:** Ada (Delivery Orchestrator)
**Phase:** orchestrate
**Command:** `gate-check`
**Output:** Gate record (`pass | blocked | not-run`) with evidence and decider; Worker Result Contract

## Purpose

Evaluate one gate (`G0_PRECHECK` … `G7_RELEASE`) against its required evidence before allowing a phase transition. Gates are decided on recorded evidence, never by eye.

## Inputs

- The gate to evaluate and the story/run it applies to
- The story's ledger entry and the artifacts that gate cites as evidence
- For structural gates, the relevant artifact files (assignment, result, ledger, qa-gate, skills-manifest)

## Preconditions

- The authoritative ledger (`.fab7/sdlc/status.yaml`) is loaded and structurally valid
- The owning phase's worker result(s), if any, are available

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. Identify the gate's required evidence from the gate table in `SKILL.md`.
2. For **structural** gates (`G2_SCOPE`, `G3_DEV_DONE`, `G4_REVIEW`, `G6_STATUS`), run the deterministic field check first:
   - `python3 scripts/validate_artifacts.py --type result <path>` / `--type assignment <path>` / `--type ledger <path>`
   - A non-zero exit means the gate **fails** — record it as `blocked`, not a formatting nit.
   - For `G2_SCOPE` with parallel stories, verify **path-prefix** disjointness as the deterministic floor. Then let core run any enabled strengthening checks for this gate — do not hand-run each check command: `python3 scripts/extensions.py run-checks --gate G2_SCOPE --sub a=<scopeA> --sub b=<scopeB>` executes every enabled extension's check (in extension-name order, without a shell, substitutions shlex-quoted) and reports each as `pass` / `blocked` / `skipped`. A non-zero runner exit means at least one check blocked (e.g. a blast-radius collision path prefixes miss); the captured output is the gate evidence. A crashing or hanging check blocks fail-closed (silence never looks like a pass); a degraded extension's check is skipped-with-log and the gate keeps its core floor. A strengthening check can turn pass → blocked, never blocked → pass. With no strengthening extension enabled, path-prefix disjointness is the floor.
3. For **content** gates, run the matching checklist via `execute-checklist` (e.g. `design-readiness`, `story-draft`, `story-dod`, `security` at `G4_REVIEW` when the change touches a security boundary, `release`). Any failed item fails the gate.
4. For **human-decision** gates (`G7_RELEASE` sign-off, `G_SKILLS_TRUST`, `G_SKILL_EVOLUTION`, and any spend/safety/legal/data/architecture decision), confirm a **human** recorded the decision. Never infer it. Absent sign-off → `blocked`.
   - When a gate is **waived**, append the waiver to `.fab7/sdlc/memory/waivers.yaml` (gate, story, reason, decided_by, decided_at). Then run `python3 scripts/adaptation.py scan --waivers .fab7/sdlc/memory/waivers.yaml --emit`: if it flags a gate waived on 3+ consecutive stories, surface the `adaptation_proposed` question to the human — never change a default silently, and never adapt a human-only gate.
5. Confirm the evidence is concrete: the `evidence` and `decided_by` fields are non-empty and point at a real artifact, command, or named human.
6. Record the gate result in the ledger: `decision`, `evidence`, `decided_by`, `decided_at`. **(elicit: true when the decision owner is human)** Then emit the lifecycle event — `python3 scripts/events.py emit --event gate:evaluated --subject gate:<GATE_ID> --instance <STORY_ID> --actor <decided_by> --outcome '{"decision":"<decision>"}'`. Emission is best-effort telemetry: a failed emit is logged, never a reason to reverse or re-decide the gate.
7. If the gate passes, signal the next phase and emit `python3 scripts/events.py emit --event phase:exited --subject phase:<PHASE_JUST_CLEARED> --instance <STORY_ID> --actor <decided_by>` (the exit gate for that phase just cleared). If it fails, route back to the owning phase or to the named decision owner.

## HALT / Blocking conditions

- The validator or a checklist fails → gate `blocked`; do not pass it because the remaining issue is inconvenient.
- A human-only decision has no recorded human sign-off → `blocked`, escalate to the owner.
- The ledger and reality disagree (e.g. story `done` but no validation evidence) → `blocked`; route to `resume`/`audit`.

## Output contract

- **Writes/updates:** the gate record in `.fab7/sdlc/status.yaml` (Ada owns this write).
- **Returns:** Worker Result Contract noting the gate, its decision, the evidence, the decider, and the next phase or the owning phase to route back to.

## Done when

- The gate is recorded as `pass`/`blocked`/`not-run` with concrete evidence and a decider, and the next action (advance vs route-back vs escalate) is stated.
