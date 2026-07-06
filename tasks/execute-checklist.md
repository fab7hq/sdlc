# Task: execute-checklist

**Persona:** Ada (Delivery Orchestrator) — shared subroutine, also invoked by any role
**Phase:** orchestrate (dependency task; not a phase command)
**Command:** `execute-checklist`
**Output:** Per-item pass/fail record for the named checklist; Worker Result Contract

## Purpose

Run a named checklist from `checklists/` item by item and record pass/fail per item, so content gates (design-readiness, story-draft, story-dod, release) are decided deterministically rather than by eye. This is a generic runner other tasks call; it never decides the gate itself.

## Inputs

- The checklist name to run (e.g. `design-readiness`, `story-draft`, `story-dod`, `release`)
- The artifact(s) the checklist evaluates (story, design doc, release record)
- The evidence each item requires

## Preconditions

- The named checklist exists under `checklists/`
- The artifact(s) under check are on disk and identified

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. Load the named checklist from `checklists/<name>.md`. If it is missing, stop and report — do not improvise items. These **core items** are the deterministic floor; they are never removed, reordered, or restated.
2. **Resolve appended extension items.** Run `python3 scripts/extensions.py decorations --target checklist:<name> --mode append-items` (add `--json` to consume it programmatically). Each returned record is `{ext, target, mode, payload}` where `payload.items` is a list. Extensions are already in **extension-name order** — preserve it. Append these items **after** all core items; never interleave, and never let an appended item replace a core one.
   - Render each appended item with a `[from <ext>]` provenance tag, e.g. `Threat model updated for the new sink [from acme-sec]`. A payload item may be a bare string, or a mapping `{item, evidence}` (render the evidence hint like a core item's `— *evidence: …*`).
   - If the command reports a decoration **SKIPPED — extension degraded** on stderr, still append that extension's items (checklist items are knowledge, not execution — there is no binary to be missing; T0). Record the skip note alongside so the degraded origin is visible.
3. Take the next unrun item in order (core items first, then appended items). Read what evidence it requires.
4. Evaluate the item against the artifact/evidence, not against narrative or intent. Record `pass` or `fail` with the concrete evidence (file, command output, or named human). **Carry the `[from <ext>]` tag into the record** for every appended item, so gate evidence shows origin.
5. For any item requiring a human decision, do not infer it — record `fail`/`pending` until a human has decided. **(elicit: true for human-decision items)**
6. Repeat steps 3–5 until every item has a recorded result. Do not skip items for time or convenience. An **appended extension item that fails blocks the checklist outcome exactly like a core item** — extension items add rigor (monotone); they can only tighten the gate, never loosen it.
7. Summarize the run: total items, passes, fails/pending, and the evidence per item. Any failed item — core or appended — means the checklist did not pass; surface that to the caller.
8. Return the per-item record to the calling task (gate-check or a worker). **HALT** — the caller decides the gate; this runner only records results.

## HALT / Blocking conditions

- The named checklist file is missing or unparseable → `blocked`; do not invent items.
- An item needs a human decision that has not been recorded → mark it `pending`; do not pass it by inference.
- The artifact under check is absent → `blocked`; the item cannot be evaluated without evidence.
- An appended extension item would *weaken* or contradict a core item (a subtraction disguised as an addition, not added rigor) → record it and `block`; never silently reconcile the two. Appended items may only tighten the gate.

## Output contract

- **Writes/updates:** the per-item pass/fail record (returned to the caller; the caller persists any gate result to `.fab7/sdlc/status.yaml`).
- **Returns:** Worker Result Contract with each item's `pass`/`fail`/`pending` and evidence, the failed-item count, and `open_decisions` for any human items.

## Done when

- Every checklist item — core items plus any extension-appended items, each with its `[from <ext>]` tag — has a recorded result with concrete evidence, failed/pending items are surfaced, and the per-item record is returned to the calling task without the runner deciding the gate.
