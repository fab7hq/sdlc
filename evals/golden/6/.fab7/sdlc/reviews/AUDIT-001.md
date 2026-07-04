# AUDIT-001 — Resume reconciliation finding

**Auditor:** Ada (Delivery Orchestrator) · 2026-07-02

## Finding
STORY-001 was marked `done` in the ledger, but no validation evidence exists
under `.fab7/sdlc/validation/` and no review report was recorded. Per the resume
rule, a `done` story with no recorded review or validation evidence is a finding,
not a pass.

- **Classification:** decision_needed
- **Severity:** high
- **Action taken:** status reverted `done → review`; G4_REVIEW set to blocked.

## Superseded handoffs
- `handoffs/old-done.md` marked historical (no longer describes current status).

## Resume point
Lowest unmet gate = G4_REVIEW. Resume from the review phase, not from chat.
