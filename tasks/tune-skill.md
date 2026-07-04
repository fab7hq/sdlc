# Task: tune-skill

**Persona:** Lena (Learning Scribe)
**Phase:** learn
**Command:** `tune-skill`
**Output:** `.fab7/sdlc/improvements/PROP-<id>.yaml` (status: proposed); Worker Result Contract

## Purpose

Close the loop the review called out: today lessons harden a gate **within one
project**, and the skill itself never improves. `tune-skill` turns a recurring
lesson, a gate-escape, or a telemetry pattern into a **proposed diff to fab7-sdlc
itself** — a checklist item, a task HALT condition, a gate-evidence rule, a new
Sam sink pattern, or a new eval case — carrying the regression that would have
caught it. Applying a proposal is a human decision at **`G_SKILL_EVOLUTION`**;
this task only ever writes a `proposed` artifact.

## Inputs

- Retros (`.fab7/sdlc/retros/`) and, for incidents, the gate-escape analysis
- Telemetry aggregates: `python3 scripts/events.py query --event gate --result blocked`,
  and repeated-HALT / repeated-waiver patterns
- The incident record (`.fab7/sdlc/incidents/INC-<id>.md`) when the trigger is an incident
- The fab7-sdlc skill tree itself (the change target)

## Preconditions

- A lesson or pattern recurs, or a gate escaped in an incident — a one-off does
  not justify changing the skill
- The improvement can be expressed as a concrete diff to a skill file

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. Name the trigger precisely: the incident/retro id, the gate that missed
   (`G3`–`G7`), or the telemetry pattern (e.g. "G4 blocked 4× on the same
   null-deref class").
2. Decide the smallest durable change that closes the gap and its `change_kind`
   (`checklist-item | task-halt-condition | gate-evidence | sink-pattern |
   eval-case`). Prefer hardening an existing gate/checklist over adding surface.
3. Write the `proposed_diff` as a unified diff against the skill tree
   (`tasks/…`, `checklists/…`, `references/…`, or `agents/subagents.yaml`).
4. **Author the `eval_case`** — a new `evals/evals.json` entry (with `checks`)
   that FAILS against the current skill and PASSES once the diff is applied.
   A proposal without a regression case is incomplete; do not skip it.
5. Set `status: proposed` and leave `trust_decision` null — never self-approve.
6. Write `.fab7/sdlc/improvements/PROP-<id>.yaml` from the `skill-proposal`
   template, then field-check it:
   `python3 scripts/validate_artifacts.py --type proposal .fab7/sdlc/improvements/PROP-<id>.yaml`.
   Emit `skill_evolution_proposed` telemetry
   (`python3 scripts/events.py append --event skill_evolution_proposed --proposal PROP-<id>`).
7. Return the Worker Result Contract with the proposal path and the
   `G_SKILL_EVOLUTION` decision owner in `open_decisions`. **HALT** — do not
   apply the diff.

## Applying (human-gated — NOT part of this task)

After a human records `trust_decision` (approving `G_SKILL_EVOLUTION`), the diff
is applied to the fab7-sdlc checkout, the eval case is appended to `evals/`, the
`VERSION` is bumped, and a `CHANGELOG.md` entry is added. Set the proposal
`status: applied`. The appended eval case then guards the fix forever — the
compounding loop.

## HALT / Blocking conditions

Return `status: blocked` (do not guess) when:

- The trigger is a genuine one-off, not a recurring pattern → record it as a
  normal retro follow-up instead.
- No regression eval case can be authored → the change is not verifiable; stop.
- The change would relax a human-decision gate → refuse; those are never tuned.

## Output contract

- **Writes/updates:** `.fab7/sdlc/improvements/PROP-<id>.yaml` (status: proposed),
  validator-clean, with a `proposed_diff` and an `eval_case`.
- **Returns:** Worker Result Contract with the proposal path, the trigger in
  `findings`, and `G_SKILL_EVOLUTION` sign-off in `open_decisions` (owner: human).

## Done when

- A validator-clean proposal exists with a concrete diff and a regression eval
  case, telemetry is emitted, the change is left `proposed` (never self-applied),
  and the result contract names the human decision owner.
