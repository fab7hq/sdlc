# Fab7 Implementation Readiness Checklist

Status: draft v4.9-aligned, 2026-07-09

Use this checklist before starting the pivot implementation. Its purpose is to
turn `docs/pivot_plan.md` into a controlled first build slice and prevent the
new architecture from becoming another large, fused system or a 1:1 Spec Kit
clone.

The implementation target is **Phase 1 only** unless this checklist explicitly
promotes more scope.

---

## 1. Freeze Decisions Before Coding

- [x] Freeze the founder-facing fabric name.
  - **UPDATED (founder, 2026-07-09): `fab7:denim`** is the
    founder/vibe-coder fabric. It bridges founder intent to engineer-grade
    execution by translating human intent into the right maturity level:
    prototype, MVP, public feedback release, or production-ready.
  - `fab7:muslin` is removed from committed product scope; Denim prototype
    mode is the low-ceremony front door.
  - Package/plugin/runtime naming may proceed for `fab7` and `fab7:denim`.
- [ ] Confirm the core data path:
  - `.fab7/ledger/`
  - `.fab7/state/`
  - `.fab7/fabrics/`
  - `.fab7/policy.yaml`
- [ ] Confirm Phase 1 is limited to:
  - `fab7` core CLI/library
  - ledger spec
  - per-work-item JSONL ledger
  - `record submit`
  - `ci-check`
  - `audit report`
  - `doctor`
  - Claude plugin distribution wrapper
  - minimal advisory Claude hook integration
- [ ] Confirm Phase 1 excludes:
  - `denim` clean rewrite
  - `muslin`
  - Spec Kit clone functionality
  - fabric extension points
  - extension trust model
  - external recorders
  - Codex/Cursor packaging
  - dashboard
  - marketplace submission
  - migration tool
- [ ] Decide whether Phase 1 includes `scope` records as load-bearing or only
  advisory.
  - Recommended: load-bearing only when a scope record exists; no scope record
    means the scope check is skipped with a warning, not a pass/fail blocker.
- [ ] Decide the v0 work item id derivation:
  - Recommended: explicit `--work-item` when supplied.
  - Else derive from PR number in CI.
  - Else derive from branch name.

---

## 2. Clear Current Repo State

This checkout now has local Spec Kit generated state from the competitive
review (`.specify/` untracked and `.agents/` ignored). Treat it as research
state, not Fab7 implementation input. Keep the Phase 1 branch free of
committed runtime state unless a test fixture intentionally creates it.

- [ ] Commit or intentionally leave untracked review artifacts before starting
  implementation:
  - `docs/pivot_plan.md`
  - this checklist
- [ ] Decide what to do with local Spec Kit research state before the first
  implementation PR:
  - `.specify/`
  - `.agents/skills/speckit-*`
  - Recommended: keep uncommitted/ignored for reference, or move into a
    documented fixture only if a future `fab7:speckit` adapter test needs it.
- [ ] Do not delete the current SDLC implementation.
  - Keep it working as a fallback and reference source while the clean rewrite
    is built.
  - Reference candidates: proven Python/Bash utilities, hook payload
    handling, ledger setup patterns, generated-registry discipline, and useful
    tests/fixtures.
  - Do not copy the BMad-shaped lifecycle, agent roster, task catalog, phase
    gates, or coupled core/workflow state model into the new core or Denim by
    default.
  - Do not copy Spec Kit's technical spec/plan/tasks UX into Denim as the
    product surface; Denim should speak founder intent and hide ceremony.
- [ ] Do not create committed `.fab7/` project state except explicit test
  fixtures.
- [ ] Do not commit generated host adapter state:
  - `.claude/`
  - `.codex/`
  - `.cursor/`
  - `.agents/`
- [ ] If local generated adapter directories appear during tests, make sure
  they are either:
  - created under a temp fixture directory, or
  - ignored and removed before commit.
- [ ] Treat `.fab7/sdlc/` as legacy data.
  - No migration tool in Phase 1.
  - No deletion of user data.
  - Document-only mapping later:
    - `stories/*` -> `denim.work_packet` or `denim.intent` after review
    - `assignments/*` -> `denim.work_packet`
    - `reviews/*` -> `evidence:review`
    - `retros/*` -> `denim.learning`

---

## 3. Write Specs Before Code

Create these small specs before implementation work spreads.

- [x] `docs/ledger_spec_v0.md`
  - [x] record envelope
  - [x] simplified required envelope fields
  - [x] 8 core record types
  - [x] enum registry / guard script requirement
  - [x] JSONL file format
  - [x] canonical JSON hash input
  - [x] `prev_hash` semantics
  - [x] work item id derivation
  - [x] append-only CI check
  - [x] `git_ref` freshness rule
  - [x] claim/evidence link rule
  - [x] approval/waiver field validation
  - [x] error codes and machine-readable error shape
- [x] `docs/phase1_implementation_plan.md`
  - [x] task list
  - [x] file ownership
  - [x] acceptance tests
  - [x] explicit out-of-scope list
  - [x] `uv tool install` CLI installation model
- [x] `docs/plugin_build_v0.md`
  - [x] provider-agnostic shared source layout plus provider-scoped surfaces
  - [x] provider support matrix:
    - Claude: commands, `bin/`, dependencies, hooks
    - Codex: skills, hooks, `.app.json`, `.mcp.json`, assets; no assumed
      commands, `bin/`, or dependency auto-install
  - [x] Claude build output layout
  - [x] `.claude-plugin/plugin.json` generation
  - [x] `bin/fab7` launcher generation
  - [x] Claude hook wiring generation
  - [x] skill and provider-command copy rules
  - [x] local Claude install/test procedure
  - [x] Codex build target explicitly deferred
- [ ] `docs/fabric_contract_v0.md`
  - [ ] only if Phase 2 planning begins
  - [ ] keep v0 to validate/register/route/map
  - [ ] defer generation, scaffolding, conformance, marketplace, and extensions
- [ ] `docs/denim_founder_experience_v0.md`
  - [ ] only before Phase 2, not Phase 1
  - [ ] target user: non-technical founder / vibe-coder
  - [ ] maturity levels: prototype, MVP, public feedback, production-ready
  - [ ] default recommendation behavior when the user is unsure
  - [ ] human-readable plan shape
  - [ ] what technical details Denim hides vs explains
  - [ ] evidence expectations per maturity level
  - [ ] how Denim bridges founder language to engineer-grade work packets
  - [ ] explicit non-goal: cloning Spec Kit's command workflow
- [ ] `docs/denim_backend_interface_v0.md`
  - [ ] only before Phase 2, not Phase 1
  - [ ] define `denim-native` as the required fallback backend
  - [ ] define optional `denim-speckit` as a backend, not a hard dependency
  - [ ] define backend input: intent, maturity level, repo context,
    constraints
  - [ ] define backend output: human plan, technical plan, work packets,
    evidence profile, risks
  - [ ] define normalization rules into Fab7 records
  - [ ] prohibit backend-specific artifacts from becoming the founder-facing
    product contract
- [ ] `docs/fab7_denim_speckit_usage_v0.md`
  - [ ] only before Phase 3, not Phase 1
  - [ ] document project setup when Fab7, Denim, and Spec Kit coexist
  - [ ] distinguish `fab7:speckit` direct governance adapter from
    `denim-speckit` planning backend
  - [ ] document founder path: Denim -> backend -> work packets -> Fab7
  - [ ] document technical path: Spec Kit -> `fab7:speckit` -> Fab7
  - [ ] prove Denim is not required for Spec Kit to use Fab7
  - [ ] prove Spec Kit is not required for Denim to use Fab7

---

## 4. Phase 1 Component Boundary

Create only the minimum new implementation surface.

Recommended new layout (v4.4 authored→built model — separated `core/`,
abstract plugin sources, bundler emits committed per-host artifacts):

```text
core/
  fab7/
    __init__.py
    cli.py
    ledger.py
    records.py
    schema.py
    ci_check.py
    audit.py
    doctor.py
    git.py
    errors.py
  tests/

plugins/                     # abstract sources, no host manifests here
  fab7/
    plugin.yaml              # one authored manifest; hosts:{claude:…} overrides
    skills/using-fab7/SKILL.md
    surfaces/claude/commands/init.md
    surfaces/claude/commands/audit.md
    surfaces/claude/commands/doctor.md
    hooks.yaml               # abstract: event → script → timeout

scripts/
  build_plugins.py           # claude target ONLY in Phase 1

build/                       # generated + committed, CI drift-checked
  plugins/claude/fab7/
    .claude-plugin/plugin.json
    skills/  commands/  hooks/hooks.json
    bin/fab7
    lib/fab7/                # core vendored BY THE BUILD

pyproject.toml               # pip package built from core/
action/
  action.yml
```

Checklist:

- [ ] `core/fab7` imports no fabric package.
- [ ] `core/fab7` names no fabric in code, schemas, or default policy.
- [ ] `core/` is the single source of truth; `build/` is never edited by
  hand (CI rebuild must produce zero diff).
- [ ] `scripts/build_plugins.py` is deterministic: stable file order, no
  timestamps, byte-identical output for identical input.
- [ ] Built `bin/fab7` is a thin launcher into the built `lib/`.
- [ ] CI uses pip-installed host-neutral core, never the Claude plugin
  machinery.
- [ ] Marketplace entries point at `./build/plugins/claude/*` paths.
- [ ] codex/cursor bundler targets are NOT built in Phase 1; the
  `build/plugins/<host>/` namespace just leaves room for them.
- [ ] Existing `scripts/` and `hooks/` are not moved wholesale until there is a
  direct Phase 1 need.

---

## 5. Data Model Checklist

Phase 1 ledger records must be boring and stable.

- [ ] Implement per-work-item JSONL:
  - `.fab7/ledger/records/<work_item_id>.jsonl`
- [ ] Use one chain per work item.
- [ ] Define the genesis hash.
- [ ] Define canonical JSON:
  - sorted keys
  - compact separators
  - UTF-8
  - no unstable whitespace
- [ ] Define `prev_hash` value:
  - previous canonical record hash
  - not the raw previous line
- [ ] Define current record hash:
  - hash = sha256(canonical full record with `prev_hash` set)
  - records never store their own hash; verification recomputes it
  - developers never provide `prev_hash`; append code computes it under lock
- [ ] Keep raw command output out of records.
  - CLI computes `output_digest` only when output is supplied or captured.
  - Missing `output_digest` is allowed in Phase 1.
  - Optionally store retention pointer later, not in Phase 1.
- [ ] Keep record-submit developer experience simple.
  - Developer supplies record type, summary, artifact path, command,
    exit code, and links.
  - CLI derives envelope fields and computes digests.
  - No user-facing workflow should require hand-authored ledger JSON.
- [ ] Validate `git_ref` exists or is syntactically acceptable in non-git test
  fixtures.
- [ ] Define terminal claims:
  - `claim` records with payload kind `done`
  - or another explicit terminal marker
- [ ] Define linked evidence:
  - evidence links to claim id
  - claim can be terminal only if linked evidence exists and is fresh
- [ ] Define waiver expiry format and comparison timezone.
  - Recommended: UTC ISO 8601 only.

---

## 6. CLI Checklist

Implement command families, not every future convenience command.

- [ ] `fab7 init`
  - creates `.fab7/ledger/records/`
  - creates `.fab7/state/`
  - creates `.fab7/fabrics/`
  - creates `.fab7/policy.yaml`
  - never overwrites existing policy without explicit flag
- [ ] `fab7 record submit`
  - supports core record types
  - requires work item id or derives it
  - validates envelope
  - appends atomically
  - emits record id
- [ ] `fab7 ci-check`
  - validates append-only ledger changes vs merge base
  - validates schemas
  - validates integrity chain
  - validates terminal claim -> evidence links
  - validates approval/waiver fields
  - returns stable exit codes
- [ ] `fab7 audit report`
  - reads one work item
  - prints concise human report
  - optionally emits JSON
- [ ] `fab7 doctor`
  - checks Python/runtime dependencies
  - checks repo root and `.fab7/`
  - checks policy file
  - checks ledger validity
  - checks Claude plugin install if running inside Claude
  - does not require Claude in CI
- [ ] internal `fab7 hook ...` entrypoint
  - plugin-support only, not a sixth user command family
  - advisory-only in Phase 1
  - does not enforce scope or validate legacy SDLC/BMad artifacts

Do not implement in Phase 1:

- [ ] `fab7 fabric scaffold`
- [ ] `fab7 fabric register`
- [ ] `fab7 migrate`
- [ ] dedicated approval/waiver sugar commands
- [ ] marketplace commands
- [ ] dashboard commands

---

## 7. CI Gate Checklist

The CI gate is the flagship. It should be implemented before rich plugin UX.

- [ ] Define merge base detection.
  - GitHub Actions examples must use `actions/checkout` with
    `fetch-depth: 0`, or explicitly fetch the base ref.
- [ ] Define append-only check:
  - new ledger lines allowed
  - modified ledger lines rejected
  - deleted ledger lines rejected
  - renamed ledger files rejected unless explicitly allowed
- [ ] Define behavior when no ledger exists.
  - Recommended: policy-owned (`policy.yaml`), default fail with "fab7 not
    initialized" on protected branches — hardcoding fail would make gradual
    adoption on existing repos impossible; the knob belongs to policy, the
    default stays strict.
- [ ] Define behavior when no terminal claim exists.
  - Recommended: fail for PR merge unless policy disables terminal-claim
    requirement.
- [ ] Define behavior when evidence is stale.
  - Recommended: fail if evidence `git_ref` is not in the PR head lineage or
    does not match configured freshness rule.
- [ ] Define behavior when scope is absent.
  - Recommended: warn in Phase 1, unless policy requires scope.
- [ ] Emit machine-readable JSON failures for GitHub annotations later.
- [ ] GitHub Action wraps `fab7 ci-check`; it does not implement policy itself.

---

## 8. Claude Plugin Checklist

Phase 1 Claude plugin is a distribution wrapper around core.

- [ ] Verify current Claude plugin reference immediately before PR5/plugin
  builder work.
- [ ] Create provider-agnostic `plugins/fab7/plugin.yaml`.
- [ ] Create `build/plugins/claude/fab7/.claude-plugin/plugin.json` via
  `scripts/build_plugins.py`; do not author it by hand.
- [ ] Include generated `bin/fab7`.
- [ ] Include copied `skills/using-fab7/SKILL.md`.
- [ ] Include generated/copied Claude commands:
  - `init`
  - `audit`
  - `doctor`
- [ ] Include generated Claude hook config that calls `bin/fab7 hook ...`.
- [ ] Avoid shell-string quoting where the plugin format supports structured
  command/args.
- [ ] Use `${CLAUDE_PLUGIN_ROOT}` for plugin-local paths.
- [ ] Add a build drift check: regenerate `build/plugins/claude/fab7` and fail
  if it differs from committed output.
- [ ] Test plugin command discovery.
- [ ] Test hook invocation with sample payloads.
- [ ] Test `fab7 ci-check` outside Claude to preserve host neutrality.

Do not do in Phase 1:

- [ ] marketplace submission
- [ ] fabric plugin dependencies
- [ ] denim plugin packaging
- [ ] muslin packaging or product work
- [ ] Spec Kit adapter packaging
- [ ] Codex/Cursor packaging

---

## 9. Legacy Hardening Checklist

Before or alongside Phase 1, fix known issues in the current implementation so
the existing SDLC remains trustworthy while the pivot is built.

- [ ] Project extension local-trust enforcement for all code-executing paths.
- [ ] Cursor artifact validation payload fix:
  - native `afterFileEdit` top-level `file_path` + `edits`, or
  - re-register on a post-tool hook whose payload matches the parser.
- [ ] Cursor hook tests with real payload shapes.
- [ ] PyYAML dependency truth-up:
  - explicit dependency, or
  - manifest authoring restricted to parser-supported subset.
- [ ] `doctor` check for installed adapters/hooks.

---

## 10. Test Checklist

Minimum tests before Phase 1 is considered usable:

- [ ] `init` creates expected directories and policy.
- [ ] `record submit` appends valid records.
- [ ] malformed record is rejected.
- [ ] unknown core record type is rejected.
- [ ] namespaced record is accepted but not gate-load-bearing by default.
- [ ] hash chain verifies for valid ledger.
- [ ] modified prior ledger line fails.
- [ ] deleted ledger line fails.
- [ ] terminal claim without evidence fails.
- [ ] terminal claim with fresh evidence passes.
- [ ] stale evidence fails.
- [ ] invalid waiver expiry fails.
- [ ] approval missing `decided_by` fails.
- [ ] `ci-check` exits nonzero on failure.
- [ ] `ci-check` exits zero on valid minimal work item.
- [ ] `audit report` prints claim/evidence/decision summary.
- [ ] `doctor` works outside Claude.
- [ ] Claude plugin exposes `bin/fab7`.
- [ ] Claude hook sample payload reaches core hook handler.
- [ ] Phase 1 hook sample produces advisory output and does not block edits.
- [ ] sealed-core test: `core/fab7` names no fabric.
- [ ] enum guard test: `scripts/check_enums.py --check` catches undocumented
  closed values.
- [ ] concurrent append to the same work item: second writer detects the
  conflict (lock/CAS), never silently interleaves or clobbers.
- [ ] work item id derivation precedence: explicit `--work-item` wins, then
  PR number in CI, then branch name.
- [ ] build drift check: rebuilding `build/plugins/claude/fab7` from sources
  produces zero diff against the committed tree.
- [ ] build determinism: two consecutive builds are byte-identical.
- [ ] sealed-build test: built claude artifact contains the manifest, hooks,
  bin, lib, skills it should — and nothing from other hosts or fabrics.

---

## 11. Deferral List

If any of these appear in Phase 1 implementation, stop and re-scope:

- [ ] `fab7:denim`
- [ ] `fab7:muslin`
- [ ] `fab7:speckit`
- [ ] Spec Kit-compatible spec/plan/tasks command surface
- [ ] founder conversation UI/skills
- [ ] maturity ladder implementation
- [ ] Denim planning backend interface implementation
- [ ] `denim-native`
- [ ] `denim-speckit`
- [ ] fabric extension points
- [ ] extension trust model
- [ ] `code-graph` rewrite/integration
- [ ] `skills-discover` rewrite/integration
- [ ] external recorders
- [ ] Superpowers adapter
- [ ] Feature Dev capture
- [ ] GitHub adapter beyond the CI Action wrapper
- [ ] Codex packaging
- [ ] Cursor packaging
- [ ] public marketplace repo/submission
- [ ] dashboard
- [ ] signatures or in-toto integration
- [ ] migration tool
- [ ] policy language
- [ ] generic plugin ecosystem

---

## 12. Go / No-Go Gate

Start PR0 / Phase 1 implementation only when all of these are true:

- [ ] Naming is frozen.
- [ ] `docs/ledger_spec_v0.md` exists.
- [ ] `docs/phase1_implementation_plan.md` exists.
- [ ] Phase 1 out-of-scope list is accepted.
- [ ] Founder-facing Denim scope is documented as Phase 2+ and explicitly
  excluded from the first core PR.
- [ ] Current SDLC stays working as fallback/reference until rewritten denim
  covers the workflows the team still needs.
- [ ] The first implementation PR can be limited to docs/spec plus the core
  skeleton.

Do not start if the plan still requires building fabrics, external recorders,
extension points, or public marketplace distribution in the first
implementation slice.

Just-in-time reference checks:

- [ ] Before PR5, re-verify the current Claude plugin reference.
- [ ] Before any Codex packaging work, re-verify the current Codex plugin build
  reference and the Phase 3 deferral assumptions.
