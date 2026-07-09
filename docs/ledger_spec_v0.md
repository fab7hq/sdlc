# Fab7 Ledger Spec v0

Status: draft v0, 2026-07-09

This spec defines the Phase 1 Fab7 ledger. It is intentionally small enough to
implement before Denim, adapters, dashboards, signatures, or policy language.

Authority:

1. this document for the Phase 1 ledger wire format, hashing, validation, and
   CI semantics
2. `docs/pivot_plan.md` for product and architecture direction
3. `docs/implementation_readiness_checklist.md` for implementation gates

If an example envelope in another document conflicts with this spec, this
spec wins for implementation.

Phase 1 goal:

```text
A repo can record work evidence, verify the ledger deterministically, and block
PR merge when terminal claims are not backed by fresh evidence.
```

---

## 1. Scope

Included in v0:

- `.fab7/ledger/records/<work_item_id>.jsonl`
- append-only per-work-item record files
- one integrity chain per work item
- 8 closed core record types
- namespaced records accepted but not gate-load-bearing by default
- claim/evidence linking
- approval and waiver field validation
- CI append-only check
- evidence freshness against git history
- stable machine-readable errors

Excluded from v0:

- signatures, sigstore, external anchoring, or in-toto attestations
- migration from `.fab7/sdlc/`
- fabric registration or fabric record mapping
- Denim, Muslin, Spec Kit adapter behavior
- dashboards
- policy language
- identity verification beyond field validation and optional allowlists

---

## 2. Directory Layout

Fab7 project data lives under `.fab7/`.

```text
.fab7/
  ledger/
    records/
      <work_item_id>.jsonl
    events.jsonl
  state/                  # reserved derived state; no Phase 1 writer
  fabrics/                # reserved registration path; no Phase 1 resolver
  policy.yaml
```

Only `.fab7/ledger/records/*.jsonl` is chain-verified in Phase 1.
`.fab7/ledger/events.jsonl` is reserved for global telemetry and is not
gate-load-bearing in Phase 1.

`state/` is reserved derived state. Phase 1 creates the directory so the repo
shape is stable, but no Phase 1 command writes authoritative state there. It
must never be required for `ci-check` to validate the ledger.

`fabrics/` is also created in Phase 1, but it is reserved until fabric
registration lands in Phase 2. Phase 1 must not require any file inside it.

---

## 3. Work Item IDs

A work item is the unit of ledger sharding and CI evaluation. Each work item
has one JSONL file:

```text
.fab7/ledger/records/<work_item_id>.jsonl
```

Derivation precedence:

1. explicit `--work-item <id>`
2. PR number in CI, formatted as `pr-<number>`
3. current branch name

Normalization:

- lowercase
- trim surrounding whitespace
- replace `/`, whitespace, and repeated non-alphanumeric separators with `-`
- allow only `a-z`, `0-9`, `_`, `.`, and `-`
- max length: 120 characters
- reject empty values, `.` and `..`

Examples:

| Input | Work item id |
|---|---|
| `--work-item PR-123` | `pr-123` |
| GitHub PR `42` | `pr-42` |
| branch `feature/Auth MVP` | `feature-auth-mvp` |

---

## 4. JSONL File Format

Each ledger file is UTF-8 JSON Lines:

- one JSON object per line
- line ending: `\n`
- no blank lines
- no trailing comments
- no duplicate JSON object keys
- no `NaN`, `Infinity`, or `-Infinity`
- records are ordered by append order, not timestamp

New files are allowed. Existing files may only grow by appending complete
lines. Rewrites, deletions, truncation, and renames fail CI.

---

## 5. Record Envelope

Developer experience rule:

```text
Developers do not hand-author full ledger envelopes.
Fab7 CLI fills derived fields.
```

Normal users provide only the useful work information: record type, payload
kind, summary, artifact path, command, exit code, or links. Fab7 fills:

- `id`
- `v`
- normalized `work_item`
- `created_at`
- default `actor`
- `git_ref`
- `prev_hash`
- artifact/output digests when an artifact or output file is supplied

Typical developer-facing inputs:

```bash
fab7 record submit plan \
  --summary "Implement ledger v0" \
  --artifact docs/phase1_implementation_plan.md

fab7 record submit evidence \
  --kind command-run \
  --summary "pytest passed" \
  --command "pytest" \
  --exit-code 0 \
  --output-file /tmp/fab7-pytest.log \
  --claim rec_7a38c1d2e9f04a5db6c7e8f901234567

fab7 record submit claim \
  --kind done \
  --summary "Ledger append and verification implemented"
```

The stored record uses the envelope below. v0 keeps the required envelope
small and moves richer provenance to optional fields.

Minimum valid envelope:

```json
{
  "id": "rec_8f14e45fceea4f3f9ad92f6f0b7a1c2d",
  "v": 1,
  "type": "evidence",
  "work_item": "pr-123",
  "created_at": "2026-07-09T00:00:00Z",
  "actor": "agent:codex",
  "git_ref": "4f2a9c1d4b4f9d0f3fb0d4a6c6fe1d4da7a4b5c6",
  "prev_hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "payload": {
    "kind": "command-run",
    "command": "pytest",
    "exit_code": 0
  }
}
```

Envelope with optional provenance and links:

```json
{
  "id": "rec_8f14e45fceea4f3f9ad92f6f0b7a1c2d",
  "v": 1,
  "type": "evidence",
  "work_item": "pr-123",
  "created_at": "2026-07-09T00:00:00Z",
  "actor": "agent:codex",
  "git_ref": "4f2a9c1d4b4f9d0f3fb0d4a6c6fe1d4da7a4b5c6",
  "prev_hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "source": {
    "fabric": "manual",
    "host": "cli",
    "session_id": "sess_5a7b6e2c9f1d4a0db3e8c7f6a5b4c3d2"
  },
  "payload": {
    "kind": "command-run",
    "command": "pytest",
    "exit_code": 0,
    "output_digest": "sha256:5f70bf18a0860070168a1d1c8f1b2c4f3a4b5c6d7e8f90123456789abcdef012"
  },
  "links": {
    "claim": "rec_7a38c1d2e9f04a5db6c7e8f901234567"
  }
}
```

Required envelope fields:

| Field | Rule |
|---|---|
| `id` | string, `rec_` plus 32 lowercase hex chars, generated with `uuid.uuid4().hex` in Phase 1 |
| `v` | integer, exactly `1` for this spec |
| `type` | one core type or a namespaced type |
| `work_item` | normalized work item id |
| `created_at` | UTC ISO 8601 timestamp ending in `Z` |
| `actor` | string formatted as `<actor_kind>:<actor_id>` |
| `git_ref` | commit SHA or resolvable ref; see freshness rules |
| `prev_hash` | previous record hash in this work item's chain |
| `payload` | object |

Derived field defaults:

| Field | Default |
|---|---|
| `id` | generated by CLI |
| `v` | `1` |
| `work_item` | explicit `--work-item`, else PR number in CI, else branch name |
| `created_at` | current UTC time |
| `actor` | `FAB7_ACTOR`, else `human:<git user.email>`, else `agent:unknown` |
| `git_ref` | `git rev-parse HEAD`, unless `--git-ref` is supplied |
| `prev_hash` | previous record hash in the same work item file, computed under lock |

Optional envelope fields:

| Field | Rule |
|---|---|
| `source.fabric` | producer namespace; `manual` is allowed |
| `source.host` | execution host enum, for example `cli`, `claude-code`, `github-actions` |
| `source.session_id` | string; may be `sess_ci` in CI |
| `links` | object containing references to related records |
| `meta` | object for non-gating diagnostic metadata |

Unknown top-level fields fail schema validation. Unknown payload fields are
allowed only inside namespaced record types.

---

## 6. Core Record Types

Core types are closed in v0:

| Type | Purpose | Gate-load-bearing |
|---|---|---|
| `work_item` | opens, updates, or closes a unit of work | yes |
| `plan` | records implementation intent | yes |
| `claim` | records an assertion that may need proof | yes |
| `evidence` | proves or supports a claim | yes |
| `decision` | records approvals, choices, and Fab7 gate results | yes |
| `waiver` | records a time-bounded exception | yes |
| `scope` | declares or observes allowed work scope | advisory by default |
| `event` | telemetry or non-gating lifecycle event | no |

Everything else must be namespaced with a dot:

```text
workflow.intent
adapter.spec
team.release_note
```

Namespaced records are stored and envelope-validated, but they are not
gate-load-bearing in Phase 1 because fabric mappings are Phase 2+.

---

## 7. Enum Guardrails

All closed string values must be centrally enumerated and script-checked.
Phase 1 must not scatter ad hoc status, state, or kind strings through the
codebase.

Authoritative enum source:

```text
core/fab7/enums.py
```

Required check:

```bash
python scripts/check_enums.py --check
```

The enum check must fail when:

- code uses a closed value not declared in `core/fab7/enums.py`
- docs list a closed value not declared in `core/fab7/enums.py`
- schemas accept a closed value not declared in `core/fab7/enums.py`
- tests introduce a new closed value without updating the enum registry

Closed values in v0 include:

| Enum | Values |
|---|---|
| `RecordType` | `work_item`, `plan`, `claim`, `evidence`, `decision`, `waiver`, `scope`, `event` |
| `ActorKind` | `human`, `agent`, `system` |
| `WorkItemKind` | `opened`, `updated`, `closed` |
| `ClaimKind` | `done`, `reviewed`, `validated` |
| `EvidenceKind` | `command-run`, `review`, `attestation`, `report` |
| `DecisionKind` | `approval`, `gate`, `choice` |
| `ApprovalDecision` | `approved`, `rejected` |
| `ScopeKind` | `declared`, `observed`, `violated` |
| `EventKind` | `session-start`, `session-end`, `hook-warning` |
| `HostKind` | `cli`, `github-actions`, `claude-code`, `unknown` |
| `MergeReadyState` | `pass`, `fail`, `warn` |
| `ErrorSeverity` | `error`, `warning` |
| `PlanKind` | `implementation-plan` |

Namespaced record types are not part of `RecordType`; they must pass the
namespace rule instead. Future fabrics can declare their own enums when the
fabric contract exists, but Phase 1 core may not hardcode them.

Phase 1 core has no free-form `status` or `state` fields. If a future record
or state view introduces them, the values must be added to
`core/fab7/enums.py` and covered by `scripts/check_enums.py --check` before
the schema accepts them.

---

## 8. Payload Rules

### `work_item`

Required:

```json
{
  "kind": "opened",
  "title": "Implement ledger v0"
}
```

Allowed `kind` values: `opened`, `updated`, `closed`.

### `plan`

Required:

```json
{
  "kind": "implementation-plan",
  "summary": "Short human-readable plan"
}
```

Allowed `kind` values: `implementation-plan`.

When an artifact path is supplied, Fab7 stores the artifact path and computes
the artifact digest:

```json
{
  "kind": "implementation-plan",
  "summary": "Short human-readable plan",
  "artifact": "docs/phase1_implementation_plan.md",
  "artifact_digest": "sha256:..."
}
```

`artifact` is optional when the plan is submitted inline. If `artifact` is
present, `artifact_digest` is required in the stored record, but the developer
does not provide it manually; the CLI computes it from the artifact file bytes.

### `claim`

Required:

```json
{
  "kind": "done",
  "summary": "Ledger append and verification implemented",
  "terminal": true
}
```

Terminal claim rule:

- `payload.terminal == true` means this claim can satisfy completion.
- `payload.kind` values `done`, `reviewed`, and `validated` imply terminal
  unless `terminal` is explicitly `false`.
- a terminal claim must be backed by linked evidence before `ci-check` passes.

### `evidence`

Required common fields:

```json
{
  "kind": "command-run",
  "summary": "pytest passed"
}
```

Allowed `kind` values in v0:

- `command-run`
- `review`
- `attestation`
- `report`

For `command-run`, required fields:

```json
{
  "kind": "command-run",
  "command": "pytest",
  "exit_code": 0
}
```

When command output is supplied, Fab7 stores a digest:

```json
{
  "kind": "command-run",
  "command": "pytest",
  "exit_code": 0,
  "output_digest": "sha256:..."
}
```

Raw command output must not be stored in ledger records. In Phase 1,
`output_digest` is optional: it is present when the CLI receives an
`--output-file` or equivalent captured output, and omitted when the developer
only records the command and exit code. This keeps the first version usable
while still allowing stronger evidence when a team wants it.

### `decision`

Allowed `kind` values:

- `approval`
- `gate`
- `choice`

Only Fab7 may create `decision` records with `kind: "gate"`.

Approval payload:

```json
{
  "kind": "approval",
  "decision": "approved",
  "decided_by": "maria",
  "decided_at": "2026-07-09T00:00:00Z",
  "reason": "Approved for release"
}
```

Approval validation:

- `decision` must be `approved` or `rejected`.
- `decided_by`, `decided_at`, and `reason` are required.
- if `.fab7/policy.yaml` defines an approver allowlist, `decided_by` must be
  in it.
- v0 does not verify platform identity.

### `waiver`

Required:

```json
{
  "gate": "scope",
  "reason": "Temporary exception for generated snapshot",
  "owner": "maria",
  "expires_at": "2026-07-21T00:00:00Z"
}
```

Waiver validation:

- `expires_at` must be UTC ISO 8601 ending in `Z`.
- expired waivers fail.
- waivers cannot bypass schema validation, hash-chain validation, or the CI
  append-only check.

### `scope`

Required:

```json
{
  "kind": "declared",
  "paths": ["core/fab7/**", "docs/ledger_spec_v0.md"]
}
```

Allowed `kind` values: `declared`, `observed`, `violated`.

Scope is advisory by default in Phase 1 unless policy explicitly requires it.

### `event`

Required:

```json
{
  "kind": "session-start",
  "summary": "Claude Code session started"
}
```

Events are never gate-load-bearing in Phase 1.

---

## 9. Canonical JSON, Digests, and Hashing

Developer experience rule:

```text
Users never calculate hashes or digests by hand.
Fab7 writes them when it appends the record.
```

Digest format:

```text
sha256:<64 lowercase hex characters>
```

Artifact and output digests:

- `artifact_digest` is `sha256` over the exact artifact file bytes at submit
  time.
- `output_digest` is `sha256` over the exact command output bytes supplied to
  the CLI.
- Fab7 does not normalize line endings, trim whitespace, or parse output
  before hashing.
- Missing files fail before append.
- Raw command output is not embedded in the ledger.

These digests prove what bytes Fab7 saw at submit time. They are not a storage
system and they do not replace rerunning tests in CI.

Canonical JSON input for hashing:

- parse the JSON object
- reject duplicate keys
- serialize using sorted keys
- use compact separators: `,` and `:`
- encode as UTF-8
- no trailing newline in the hash input
- timestamps must already be normalized to UTC `Z`

Python reference behavior:

```python
json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
```

The record hash is:

```text
sha256(canonical_json(record_with_prev_hash_set))
```

Records do not store their own hash. Verification recomputes each record hash
while walking the file.

The developer never supplies `prev_hash`. The append code computes it under
the ledger lock from the previous stored line. The current record's computed
hash becomes the `prev_hash` for the next record in the same work item file.

Genesis hash:

```text
sha256:0000000000000000000000000000000000000000000000000000000000000000
```

For the first record in a work item file, `prev_hash` must equal the genesis
hash. For every later record, `prev_hash` must equal the computed hash of the
previous record in the same file.

This is an integrity chain, not tamper resistance. A committer can rewrite
records and recompute hashes. CI's append-only check is what catches rewrites
in normal protected-branch workflow.

---

## 10. Append Protocol

The append protocol must prevent silent interleaving or clobbering when two
writers target the same work item.

Required behavior:

1. derive the work item id
2. acquire an exclusive lock for `.fab7/ledger/records/<work_item_id>.jsonl`
3. read the current last record and compute its hash
4. set `prev_hash` on the new record
5. validate the complete record
6. append exactly one canonical JSON line plus `\n`
7. release the lock

Lock implementation for Phase 1:

- preferred: advisory file lock on `<work_item_id>.jsonl.lock`
- fallback for platforms without advisory locks: atomic lock directory
  creation at `<work_item_id>.jsonl.lockdir`

Writers must not read last hash, release the lock, and append later. The read,
hash, validate, and append sequence is one critical section.

If a writer cannot acquire the lock within the configured timeout, it fails
with `FAB7_LEDGER_LOCK_TIMEOUT`.

---

## 11. CI Append-Only Check

`fab7 ci-check` compares the PR head to the merge base.

CI runners must fetch enough git history to compute that merge base. For
GitHub Actions, the documented workflow must use `actions/checkout` with
`fetch-depth: 0`, or explicitly fetch the base ref before running
`fab7 ci-check`.

For each file under `.fab7/ledger/records/*.jsonl`:

- new files are allowed
- deleted files fail
- renamed files fail
- changed existing files pass only when the base file is a byte-for-byte line
  prefix of the head file
- additions must be complete JSONL lines

This prefix rule catches:

- modified historical records
- deleted historical records
- truncated ledgers
- inserted records before the end of the file

It intentionally allows:

- appending new records to an existing work item file
- creating a new work item file

CI must verify both the base and head versions when a base version exists.
Failing to parse the base ledger is a failure, not a reason to skip validation.

---

## 12. Git Ref Freshness

All records carry `git_ref`. For Phase 1, only evidence freshness blocks merge.

In a git-backed repo, evidence is fresh when:

1. `git_ref` resolves to a commit
2. `git_ref` is reachable from the PR head
3. the merge base is an ancestor of `git_ref`
4. no non-ledger file differs between `git_ref` and the PR head

Rule 3 is an ancestry rule, not a timestamp rule. Commit dates are not
authoritative for freshness.

Rule 4 allows this common sequence:

```text
commit A: code changes
run tests against commit A
commit B: append Fab7 evidence record referring to commit A
```

That passes when commit B only changes Fab7 ledger files. It fails if code
changes after the evidence commit.

In non-git test fixtures, validation may use a documented fixture mode. Fixture
mode must never be enabled automatically in CI.

---

## 13. Claim and Evidence Linking

A terminal claim is backed when at least one valid evidence record in the same
work item links to it.

Supported link shapes:

Evidence-to-claim:

```json
"links": {
  "claim": "rec_7a38c1d2e9f04a5db6c7e8f901234567"
}
```

Claim-to-evidence:

```json
"links": {
  "evidence": ["rec_e4b2c9a8f1d04c5eb6a7d8e9f0123456"]
}
```

Validation rules:

- linked records must exist in the same work item file
- linked evidence must have type `evidence`
- linked evidence must be fresh according to Section 12
- a terminal claim without linked evidence fails `merge-ready`
- non-terminal claims may exist without evidence

If both link shapes exist, either can satisfy the claim.

---

## 14. Merge-Ready Policy v0

Phase 1 has one built-in policy: `merge-ready`.

Default checks:

1. ledger files are append-only vs merge base
2. all records parse and validate against schema
3. each work item chain verifies from genesis
4. each terminal claim has linked fresh evidence
5. approvals and waivers are field-valid and not expired
6. scope is checked against diff only when policy requires scope

Default behavior:

- no `.fab7/` on a protected PR: fail with `FAB7_NOT_INITIALIZED`
- no terminal claim: fail with `FAB7_CLAIM_MISSING`
- no scope record: warn, unless policy requires scope

Minimal policy file:

```yaml
version: 1
merge_ready:
  require_terminal_claim: true
  require_scope: false
  allow_no_ledger: false
approvers: []
```

`policy.yaml` controls knobs only. It is not a policy language in Phase 1.

---

## 15. Error Shape

Human output may be concise, but every command that validates the ledger must
be able to emit JSON errors.

```json
{
  "ok": false,
  "errors": [
    {
      "code": "FAB7_CLAIM_EVIDENCE_MISSING",
      "message": "Terminal claim rec_7a38c1d2e9f04a5db6c7e8f901234567 has no linked evidence",
      "work_item": "pr-123",
      "record_id": "rec_7a38c1d2e9f04a5db6c7e8f901234567",
      "path": ".fab7/ledger/records/pr-123.jsonl",
      "line": 7,
      "severity": "error"
    }
  ],
  "warnings": []
}
```

Required fields:

- `code`
- `message`
- `severity`

Optional fields:

- `work_item`
- `record_id`
- `path`
- `line`
- `details`

Stable v0 error codes:

| Code | Meaning |
|---|---|
| `FAB7_NOT_INITIALIZED` | `.fab7/` or required ledger paths are missing |
| `FAB7_POLICY_INVALID` | `policy.yaml` is malformed |
| `FAB7_WORK_ITEM_INVALID` | work item id cannot be derived or normalized |
| `FAB7_JSON_INVALID` | a JSONL line cannot be parsed |
| `FAB7_SCHEMA_INVALID` | a record violates the envelope or payload schema |
| `FAB7_CHAIN_INVALID` | `prev_hash` does not match the previous record |
| `FAB7_LEDGER_REWRITE` | CI found deleted, modified, inserted, or renamed ledger history |
| `FAB7_LEDGER_LOCK_TIMEOUT` | writer could not acquire append lock |
| `FAB7_GIT_REF_INVALID` | `git_ref` cannot be resolved |
| `FAB7_EVIDENCE_STALE` | evidence does not cover current non-ledger diff |
| `FAB7_CLAIM_MISSING` | merge-ready requires a terminal claim but none exists |
| `FAB7_CLAIM_EVIDENCE_MISSING` | terminal claim has no linked fresh evidence |
| `FAB7_APPROVAL_INVALID` | approval record is missing required fields or approver is not allowed |
| `FAB7_WAIVER_INVALID` | waiver is malformed, expired, or targets an unwaivable check |
| `FAB7_SCOPE_VIOLATION` | diff violates required scope policy |

---

## 16. Command Exit Codes

Exit codes:

| Exit | Meaning |
|---|---|
| `0` | success |
| `1` | validation or policy failure |
| `2` | usage/configuration error |
| `3` | unexpected runtime error |

`ci-check` must use exit `1` for merge-blocking failures, not exit `3`.

---

## 17. Acceptance Tests

Minimum tests for this spec:

- valid ledger with one terminal claim and fresh linked evidence passes
- malformed JSONL fails
- unknown core record type fails
- namespaced record validates but is not gate-load-bearing
- first record must use genesis hash
- second record must use previous record hash
- modified historical line fails append-only check
- deleted historical line fails append-only check
- inserted historical line fails append-only check
- new ledger file passes append-only check
- terminal claim without evidence fails
- terminal claim with stale evidence fails
- plan artifact submit computes `artifact_digest`
- command-run evidence without `output_digest` validates in Phase 1
- command-run evidence with output file computes `output_digest`
- approval missing `decided_by` fails
- expired waiver fails
- no scope record warns by default
- required scope with violating diff fails
- enum guard fails when a closed value appears in schema/docs/code without
  `core/fab7/enums.py`
- concurrent append to same work item detects conflict or serializes safely
