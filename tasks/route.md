# Task: route

**Persona:** Ada (Delivery Orchestrator)
**Phase:** orchestrate
**Command:** `route`
**Output:** Routing decision recorded against the ledger; Worker Result Contract

## Purpose

Classify the request into the next useful phase and select the worker role(s) that own it, so work flows to the right specialist on evidence — never by guesswork. Ada routes; she never implements.

## Inputs

- The user request and the current ledger snapshot (`.fab7/sdlc/status.yaml`)
- Repository rules and located project docs
- Open worker results and prior handoffs in `.fab7/sdlc/assignments/` and `.fab7/sdlc/handoffs/`
- **Project memory** (if present): `.fab7/sdlc/memory/{invariants,lessons,waivers}.yaml`
- **User profile** (if present): `~/.fab7/sdlc/profile.yaml` (ceremony/risk defaults, sign-off owners)

## Preconditions

- `G0_PRECHECK` has passed: repo rules loaded, required docs located, workspace state classified, invariants known
- If `.fab7/sdlc/` already exists, `resume` has reconciled the ledger first

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. Read the request and the ledger. Determine the current phase from artifacts and status, not from where chat left off.
2. Classify the next useful phase using the Phase Routing table in `SKILL.md` (discover … learn). Small low-risk work may compress to build → review → learn.
3. Assess risk deterministically: `python3 scripts/risk.py assess --paths <changed paths> --text "<request>" [--fan-in <blast-radius count>] --ceremony <profile ceremony>`. Record its `risk`, matched rules, and `required_gates` as the routing decision's `risk_basis`. The profile's `ceremony`/`default_risk` set the *starting* rigor, but ceremony may only **add** gates for high-risk work, never remove a human-decision gate. Surface any `lessons` whose scope touches this work as evidence: when a lesson carries a `graph_anchor` and this work's write scope (or, when an enabled extension contributes a blast-radius command — apply the enabled decorations for `evidence:blast-radius` (`python3 scripts/extensions.py decorations --target evidence:blast-radius`) — that command's blast radius) touches that anchor, cite the lesson in the routing decision and increment its `surfaced_count`.
4. Select the worker role(s) from `agents/subagents.yaml` whose `phase` and `commands` own that phase. Split work only when the questions or write scopes are independent and disjoint.
5. Confirm the next phase's entry gate is satisfied (or route to `gate-check`). Never route past an unmet human-decision gate.
6. Record the routing decision in the ledger: next phase, selected role(s), rationale, and the entry gate to clear. **(elicit: true when the next phase needs a human decision to start)** Then emit the lifecycle event for the phase being entered — `python3 scripts/events.py emit --event phase:entered --subject phase:<NEXT_PHASE> --instance <STORY_ID or run id> --actor ada --outcome '{"role":"<selected role>"}'`. Emission is best-effort telemetry: a failed emit is logged, never a reason to withhold the route.
7. Return the Worker Result Contract describing the route. **HALT** — do not author the worker's artifact yourself.

## HALT / Blocking conditions

- The request cannot be classified into a phase, or spans several incompatible asks → `blocked`; ask the user to disambiguate.
- The next phase requires a human product/UX/architecture/data/safety/spend decision that is unresolved → `blocked`; name the owner.
- The ledger and reality disagree → `blocked`; route to `resume`/`audit` before routing forward.

## Output contract

- **Writes/updates:** the routing decision in `.fab7/sdlc/status.yaml` (Ada owns this write).
- **Returns:** Worker Result Contract with the chosen phase, selected role(s), the entry gate, `open_decisions` with owners, and `handoff.next_phase`/`next_action`.

## Done when

- The next phase and worker role(s) are recorded against the ledger with a rationale, the entry gate is named, and unresolved decisions are listed with owners.
