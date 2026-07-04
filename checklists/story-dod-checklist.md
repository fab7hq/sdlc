# Checklist: story-dod

**Informs gate:** `G3_DEV_DONE` (definition of done for a built story)
**Evaluates:** the diff + `.fab7/sdlc/assignments/<id>.result.yaml` (files changed, tests, evidence) against `.fab7/sdlc/stories/STORY-<id>.md` (the spec — acceptance criteria, write scope, invariants)
**Run by:** `execute-checklist` (Devin at the end of `develop-story`; Ada at `G3_DEV_DONE`)
**Pass rule:** every item passes or is recorded as a blocker. Any unresolved fail means the story is not done — keep it `in-progress`, do not move it to `review`.

## Implementation
- [ ] Every acceptance criterion is implemented — *evidence: criterion → code/test mapping*
- [ ] Only paths inside the declared write scope were changed — *evidence: result file list vs the story's Write Scope*
- [ ] No new dependency was added without recorded approval — *evidence: dependency diff*
- [ ] Named invariants still hold — *evidence: invariant checks/tests*

## Tests and validation
- [ ] Tests were added or updated for each acceptance criterion — *evidence: new/updated test files*
- [ ] Story-specific validations pass; the broader suite + lint pass or failures are recorded as blockers — *evidence: command output*

## Record
- [ ] The dev-done result records files changed, tests added, validation evidence, and residual risk — *evidence: `.fab7/sdlc/assignments/<id>.result.yaml`*
- [ ] Residual risk is stated explicitly (or "none") — *evidence: Residual risk line*

## Human-decision items (never inferred)
- [ ] Any decision surfaced during build that needs product/UX/architecture/data/safety input is recorded as an open decision, not resolved by guess — *owner: named human; evidence: open_decisions*
