# STORY-001 — Add password reset endpoint

**Epic:** EPIC-001 · **Status:** ready · **Priority:** P1

## Acceptance Criteria
1. `POST /auth/reset` accepts an email and issues a time-boxed reset token.
2. Tokens expire within 15 minutes (invariant).
3. Invalid or expired tokens return 400 without leaking account existence.

## Write Scope
- `src/auth/`

## Validation Commands
- `npm test -- auth`

## Tasks
- [ ] Add reset-token model + expiry
- [ ] Add `POST /auth/reset` handler
- [ ] Tests for happy path, expiry, and invalid token

## Implementation Notes
_(filled by Devin during build)_
