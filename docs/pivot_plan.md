# Fab7 Pivot Plan

Status: revised proposal v4.9, 2026-07-09
Revision history:

- **v2** (Claude review): record model 13 → 8 types with `claim` first-class
  and separate from `evidence`; envelope gained `git_ref`, `prev_hash`, and
  the digest rule; packaging 10 packages → 1 monorepo / 3 artifacts; layout
  8 dirs → 5; `fab7 migrate` cut; phases rebuilt around a greenfield core
  dogfooded on this repo with the CI gate in Phase 1; `fab7:feature-dev` and
  `fab7:github` deferred; one built-in policy, no policy language.
- **v3** (adversarial review, findings F1–F8): `prev_hash` reworded to an
  **integrity chain** with a CI append-only check (F1); Tier 0 staged (F2);
  risk scoring and extension trust out of core v1 (F3); approval MVP =
  field validation + allowlist (F4); storage model decided: per-work-item
  JSONL (F5); Cursor fix stated as two explicit options (F7); competitor
  stats replaced with dated citations (F8); MVP CLI = 5 commands.
- **v4** (product refocus): workflow packages are now **fabrics**
  (brand-aligned); the SDLC pack is renamed **`fab7:denim`**. The
  Superpowers adapter is **removed from committed scope** (external recorders
  move to Phase 4, demand-gated);
  the neutrality/onboarding proof is now first-party: a formal **fabric
  contract** (§9) plus **`fab7:muslin`**, a minimal second fabric that
  doubles as the low-ceremony front door. **fab7 ships as a Claude Code
  plugin in Phase 1**; Codex/Cursor packaging staged later.
- **v4.1** (verification of second external review — items checked against
  v4; stale claims discarded): the plugin is **packaging, not identity** —
  `fab7` core stays host-neutral and CI-only-usable, with the explicit
  `fab7-claude-plugin` distribution wrapper artifact (§14, §16); the fabric
  contract minimum gains required-provenance fields and a sample CI policy,
  and external recorders are unified as **mappings-only fabrics** (§9);
  Phase 3 exit criteria made explicit — useful-coverage, public-APIs-only,
  sealed-core — with the legacy system running until the rewrite is useful
  (§17); the linen naming recommendation recorded for founder decision
  (§19.6).
- **v4.2** (implementation-readiness review): verdict adopted — **ready to
  implement Phase 0 + Phase 1 only**. Fabric contract v1 trimmed to
  validate/register/route (generation, scaffold, conformance → Phase 3);
  muslin renamed from "neutrality proof" to **contract proof** (external
  neutrality still needs a future external recorder); CLI clarified as five
  command *families*; append mechanics (atomic append, lock/CAS,
  CLI-generated record ids, canonical hash input, genesis, CI line-diff
  semantics) pinned to
  `docs/ledger_spec_v0.md` before code; Phase 0 "adapter doctor" clarified
  as the legacy drift check; hook wiring note (structured args if
  supported). Companion: `docs/implementation_readiness_checklist.md` is
  the Phase 1 gate.
- **v4.3** (cross-host packaging exploration, checked against Claude
  plugins-reference and Codex plugins/build 2026-07-08): correctly found
  partial structural overlap — both providers use a plugin root with a hidden
  manifest directory and root-level skills/hooks — but overreached by treating
  that overlap as enough for one self-contained polyglot plugin directory.
  The useful residue is retained: keep authored content provider-agnostic
  where possible, but do not hand-sync provider manifests or assume identical
  dependency, command, hook, marketplace, or PATH behavior.
- **v4.4** (founder decision on packaging): **reverses v4.3's polyglot
  single directory** — its coupled release cadence, quirk accretion, and
  manifest hand-syncing outweigh its zero-build elegance. Final model:
  separated `core/` (canonical Python package) + abstract `plugins/`
  sources + `scripts/build_plugins.py` bundling into committed,
  CI-drift-checked `build/plugins/<host>/<name>/` artifacts that the
  marketplaces point at — the repo's own `gen.py --check` pattern applied
  to packaging. Vendoring returns as generated output; one authored
  `plugin.yaml` compiles to each host's manifest schema; Phase 1 builds the
  claude target only.
- **v4.5** (founder decision on rewrite): `fab7` core and `fab7:denim` are
  **clean rewrites**, not extractions or ports. The existing BMad-inspired
  SDLC remains working until replaced, but it is reference material only:
  keep proven Python/Bash utilities, hook mechanics, generated-registry
  discipline, ledger setup patterns, and useful tests/fixtures; do not carry
  over its lifecycle ceremony, agent count, task surface, or coupled core
  model by default.
- **v4.6** (founder/vibe-coder refocus after Spec Kit review): do **not**
  compete 1:1 with Spec Kit's technical spec workflow. The product wedge is
  non-technical founders and vibe-coders. `fab7` proves the workflow ran and
  completed with evidence; `fab7:denim` translates plain human intent into
  the right level of software maturity — quick prototype, MVP, public
  feedback release, production-ready — while hiding technical machinery until
  it matters. `fab7:muslin` is removed from committed product scope; Denim's
  quick-prototype mode is the low-ceremony front door.
- **v4.7** (two-layer framework integration): confirmed the abstraction
  boundary. `fab7` integrates with many workflow frameworks at the governance
  layer through adapters. `fab7:denim` integrates with many SDLC/planning
  frameworks underneath its founder-facing interface through planning
  backends. Denim must keep a small native backend as the required fallback;
  Spec Kit can be an optional backend, never a hard dependency.
- **v4.8** (full-stack usage clarification): Denim is the bridge between
  founder intent and engineer-grade execution, not the gateway to Fab7.
  A project may use `fab7:speckit` directly without Denim. A project may also
  use Denim with `denim-speckit` underneath when founders want a human
  language front door and engineers want Spec Kit artifacts.
- **v4.9** (Phase 1 readiness cleanup): simplified the v0 record envelope,
  made `.fab7/state/` and `.fab7/fabrics/` explicit reserved Phase 1
  directories, required enum guardrails for closed status/state/kind values,
  clarified Phase 1 hooks as advisory-only, and adopted a Spec Kit-style
  `uv tool install` CLI distribution model.

This document records the pivot from the July 2026 architecture review. It
separates two concerns fused in the current `fab7-sdlc` implementation:

1. `fab7`: generic governance, state, evidence, policy, and enforcement.
2. **Fabrics** — workflow packages such as `fab7:denim` — domain-specific
   ways of doing work that read from and write to Fab7 through declared
   contracts.

The product is not "another technical SDLC kit." Spec Kit, Claude skills,
Codex skills, and community workflows already cover much of that surface.
Fab7's founder-facing product is Denim:

```text
Denim bridges founder intent to engineer skill.
Fab7 proves the work happened.
```

The key design rule:

```text
Fabrics depend on Fab7.
Fab7 never depends on a fabric.
```

That rule is the product boundary. It lets Fab7 govern and onboard many
forms of software work without the core becoming another methodology.

---

## 1. Decision

Fab7 is not "the SDLC workflow." Fab7 is the substrate; each way of working
is a **fabric** woven on it — matching the brand ("Woven by Fab7. Worn by
your agents").

The flagship fabric is Denim: a clean rewritten, founder-facing development
experience. It is not a rename of the current BMad-inspired implementation
and not a Spec Kit clone.

```text
fab7:denim          # human-language product-building fabric
```

Denim's primary abstraction is a maturity ladder, not a phase ladder:

```text
quick prototype       # prove the idea cheaply
MVP                   # first-time users, simple auth/data, monolith, one deploy
public feedback       # safer multi-user release, security and observability floor
production-ready      # confirmed idea, maintainability, scale, security hardening
```

The user says what they want in ordinary language. Denim asks the smallest
clarifying question needed, suggests a default when the user is unsure, and
then turns the intent into plans, tasks, evidence expectations, and agent
work.

Denim-scoped extensions attach under it:

```text
fab7:denim:code-graph
fab7:denim:skills-discover
```

External workflows can still plug directly into Fab7 as adapters, without
Denim:

```text
fab7:speckit        # future mappings-only adapter for Spec Kit artifacts
fab7:superpowers    # future mappings-only adapter for Superpowers artifacts
```

Composition remains hierarchical where the dependency is real:

```text
fab7:denim:code-graph  →  depends on  →  fab7:denim  →  depends on  →  fab7
fab7:speckit                           →  depends on  →  fab7
```

`code-graph` stays denim-scoped: it understands stories, scopes, risk, review
routing, and gate strengthening — denim concepts, not core concepts.

---

## 2. Why Pivot

Claude, Codex, Cursor, Spec Kit, and their plugin ecosystems increasingly own
the technical workflow surface. Prompt content, personas, task generation,
spec templates, and command UX are easy to copy and increasingly given away
by the host platforms or open-source communities. The competitive teardowns
backing this claim (with source-verified capability gaps as of 2026-07-07)
live in `FINDING.md` and `FINDING_CLAUDE.md`; they are evidence, not
architecture — re-verify before quoting.

Spec Kit is the clearest warning: competing as "another spec/plan/tasks
workflow" is weak. The stronger direction is to serve users who do not want
to choose ceremonies, artifacts, architecture patterns, deployment topology,
or security checklists up front. They want to say:

```text
I have an idea.
Make it a quick prototype.
Now make it an MVP.
Now release it publicly.
Now make it production-ready.
```

Denim owns that translation layer. Fab7 owns the proof that every step
actually ran and completed with evidence.

Fab7's durable value:

- neutral state and evidence
- provenance across agents, hosts, sessions, and fabrics
- deterministic validation and one enforced merge policy
- local hook feedback; CI merge blocking
- audit reports
- a contract for onboarding new workflows and adapters (§9)

The moat is not "how the agent should write a spec." The moat is:

```text
For non-technical builders, the system chooses the appropriate rigor.
For teams and reviewers, Fab7 proves the chosen workflow completed.
```

---

## 3. Two Systems

### System 1: Fab7 Core

A generic governance and state substrate. It owns:

- neutral ledger and state store; record schemas and the schema validator
- provenance and identity model
- CAS and concurrency control
- record submit / state read API
- gate checks: **one built-in policy (`merge-ready`)** with config knobs —
  deliberately not a policy language
- approval and waiver primitives; evidence validation
- host hook integrations (shipped inside the core package; Phase 1 wires
  Claude Code only)
- the CI evidence gate
- audit/query CLI
- the **fabric contract** (§9): how fabrics register, what they may declare

It does not own:

- phases, personas, task playbooks, or gate names like `G4_REVIEW`
  (denim's business)
- story/assignment contracts as core concepts
- host-specific command UX or marketplace behavior
- a namespace "registry" component (namespaces are manifest files)
- risk scoring (`risk.py` moves to `fab7:denim`; a neutral risk primitive
  can be promoted later if a second fabric needs one)
- an extension trust model in v1 (core v1 loads no extensions; the two-layer
  trust model arrives in Phase 3 with its first consumer — the Phase 0 CF1
  fix on the legacy system is unaffected)

### System 2: Fabrics and adapters

| Runtime name | Kind | Depends on | Status |
|---|---|---|---|
| `fab7:denim` | first-party founder/vibe-coder fabric, clean rewritten | `fab7` | ships (Phase 2) — **human-language maturity ladder, §10** |
| `fab7:denim:code-graph` | denim-scoped extension | `fab7:denim` | ships inside the denim package |
| `fab7:denim:skills-discover` | denim-scoped extension | `fab7:denim` | ships inside the denim package |
| `fab7:speckit` | mappings-only adapter for Spec Kit artifacts | `fab7` | candidate Phase 3/4 integration proof |
| external recorders (Superpowers, feature-dev, GitHub…) | mappings-only adapters | `fab7` | **Phase 4, demand-gated** |
| `fab7:muslin` | former minimal fabric idea | `fab7` | **removed from committed scope in v4.6** — Denim prototype mode replaces it |

Fabrics can define domain records, gates, extensions, and host packaging.
They cannot mutate core behavior except through declared extension points.

---

## 4. Target Architecture

```mermaid
flowchart LR
  Founder["Founder / vibe-coder\nplain-language intent"] --> Denim

  subgraph DenimSys["System 2: fab7:denim (product experience)"]
    Denim["Denim conversation"]
    Levels["Maturity ladder\nprototype → MVP → public feedback → production-ready"]
    Plan["Human-readable plan\ntechnical choices hidden unless useful"]
    Backend["Planning backend interface"]
    Work["Agent work packets\nskills · MCP · subagents · tools"]
    Denim --> Levels --> Plan --> Backend
  end

  subgraph Backends["Denim planning backends"]
    Native["denim-native\nrequired fallback"]
    SpecBackend["denim-speckit\noptional backend"]
    TeamBackend["team/custom backend\nfuture"]
  end

  subgraph Core["System 1: fab7 core (host-neutral; distributed via fab7-claude-plugin)"]
    API["Fab7 API and CLI"]
    Ledger["Neutral ledger\n.fab7/ledger/"]
    Schema["Schema validator"]
    Policy["Gate checks\n(one built-in policy)"]
    Scope["Scope policy"]
    Provenance["Provenance and identity"]
    CAS["CAS and concurrency"]
    Audit["Audit/query CLI"]
    CI["CI evidence gate"]
    Contract["Fabric contract\n(onboarding)"]

    API --> Ledger
    Schema --> Ledger
    Policy --> Ledger
    Scope --> Ledger
    Provenance --> Ledger
    CAS --> Ledger
    Ledger --> Audit
    Ledger --> CI
  end

  subgraph External["External workflows / adapters"]
    SpecKit["fab7:speckit\nFab7 adapter for Spec Kit artifacts"]
    Superpowers["fab7:superpowers\nfuture adapter"]
    Next["future workflows"]
  end

  Backend --> Native
  Backend --> SpecBackend
  Backend --> TeamBackend
  Native --> Work
  SpecBackend --> Work
  TeamBackend --> Work

  Work -->|"submit plans · claims · evidence\nrequest gate eval"| API
  SpecKit -->|"map spec/plan/tasks/checks\nto Fab7 records"| API
  Superpowers -->|"map artifacts to records"| API
  Next -->|"same contract"| Contract

  CI -->|"merge decision"| Out1["PR allow/block"]
  Audit -->|"verified ledger"| Out2["Audit report"]
```

There are two separate integration layers:

```text
Fab7 integration layer:
  workflow framework/artifacts → Fab7 adapter → neutral ledger/gates/audit

Denim integration layer:
  user intent → Denim maturity engine → planning backend → work packets/evidence
```

This is intentionally asymmetric. Fab7 integrates *around* workflows and
judges their evidence. Denim integrates *through* SDLC/planning frameworks to
produce work, but keeps the founder-facing method and output contract.

Spec Kit can appear in two different places without becoming the product:

- `fab7:speckit`: a Fab7 adapter that maps existing Spec Kit artifacts into
  governance records.
- `denim-speckit`: a Denim planning backend that may use Spec Kit to generate
  technical spec/plan/tasks, then normalizes them into Denim work packets and
  Fab7 evidence expectations.

Those two packages may share parsing utilities later, but their jobs are
different. `fab7:speckit` governs an external workflow. `denim-speckit` helps
Denim execute its own founder-facing workflow.

### Full stack: Fab7 + Denim + Spec Kit

When a project uses all three, the stack is:

```text
Fab7     = evidence, ledger, gates, audit, CI
Denim    = bridge between founder intent and engineer-grade execution
Spec Kit = optional technical planning engine
```

The repo shape should make the boundaries visible:

```text
project/
  .fab7/
    ledger/
    state/
    fabrics/
      denim.yaml       # Denim writes through Fab7
      speckit.yaml     # Direct Spec Kit adapter, if enabled
    policy.yaml

  .specify/            # Spec Kit state and artifacts
    specs/
    templates/
    workflows/
    memory/

  .agents/
    skills/
      speckit-*        # Spec Kit skills, if using Codex integration
      denim-*          # Denim skills, if using Codex integration

  .github/workflows/
    fab7.yml           # CI gate calls fab7 ci-check
```

Conceptual setup:

```bash
fab7 init
specify init --here --integration codex

fab7 fabric register denim
fab7 adapter register speckit
denim backend enable speckit
```

The exact command names may change, but the configured meaning should be:

```yaml
# .fab7/fabrics/denim.yaml
name: denim
uses_backend: speckit
writes_records:
  - denim.intent
  - denim.maturity_level
  - denim.work_packet
  - plan
  - claim
  - evidence
```

```yaml
# .fab7/fabrics/speckit.yaml
name: speckit
mode: adapter
maps:
  .specify/specs/*/spec.md: plan
  .specify/specs/*/plan.md: plan
  .specify/specs/*/tasks.md: work_item
  implementation evidence: evidence
```

Daily usage has two valid paths.

Founder path:

```text
Founder intent
  -> Denim conversation
  -> Denim chooses maturity level
  -> denim-speckit backend may generate Spec Kit spec/plan/tasks
  -> Denim summarizes into founder-readable plan
  -> Denim creates work packets and evidence expectations
  -> agents implement
  -> Fab7 records claims/evidence
  -> fab7 ci-check gates merge
```

Technical path:

```text
Engineer uses Spec Kit directly
  -> Spec Kit produces spec/plan/tasks
  -> fab7:speckit maps artifacts to Fab7 records
  -> implementation produces evidence
  -> fab7 ci-check gates merge
```

Important rule:

```text
Spec Kit can use Fab7 directly.
Denim can use Spec Kit optionally.
Both write into Fab7.
Fab7 depends on neither.
```

Dependency rule:

```text
fab7 core has no import, prose dependency, schema dependency, or command
dependency on fab7:denim, fab7:speckit, fab7:superpowers, or any other fabric
or adapter.
```

---

## 5. Namespace Hierarchy

```mermaid
flowchart TD
  F["fab7\ncore substrate"]

  D["fab7:denim\nfounder-facing fabric"]
  SP["fab7:speckit\nadapter"]
  SW["fab7:superpowers\nadapter"]

  CG["fab7:denim:code-graph"]
  SK["fab7:denim:skills-discover"]

  F --> D
  F --> SP
  F --> SW
  D --> CG
  D --> SK
```

- `fab7` is the substrate.
- `fab7:denim` is the founder-facing product fabric.
- `fab7:speckit`, `fab7:superpowers`, and similar packages are adapters that
  map external workflow artifacts to Fab7 records.
- `fab7:denim:code-graph` activates only in the denim namespace; external
  adapters never inherit denim extensions.

---

## 6. Fab7 Core Record Model

The ledger schema is the interface. Fabrics submit records. Fab7 validates
records, evaluates policy, and produces decisions.

### The envelope

`docs/ledger_spec_v0.md` §5 is authoritative for the stored wire format. This
block is a readable summary for the pivot plan.

```yaml
id: rec_...                    # CLI-generated rec_<32 lowercase hex>
v: 1
type: evidence                 # one of the 8 core types, or namespaced
work_item: pr-123
created_at: 2026-07-08T00:00:00Z
actor: agent:codex
git_ref: 4f2a9c1               # commit the record binds to — REQUIRED for
                               # evidence freshness ("proof for WHICH code?")
prev_hash: sha256:...          # integrity chain (see rules below) — catches
                               # corruption and non-append edits; NOT by
                               # itself tamper resistance
payload:
  kind: command-run
  command: pytest
  exit_code: 0
  output_digest: sha256:...    # optional; generated only when output is
                               # supplied; never store raw test logs
```

Optional fields such as `source`, `links`, and `meta` are defined in
`docs/ledger_spec_v0.md`. Closed values such as record `type`, payload
`kind`, actor kind, host kind, state, status, and severity are guarded by the
Phase 1 enum registry and `scripts/check_enums.py --check`.

Developer-facing commands do not require hand-authored envelopes. The CLI
generates `id`, `created_at`, `git_ref`, and `prev_hash`; computes
`artifact_digest` when an artifact path is supplied; and computes
`output_digest` only when command output is supplied. A simple v0
command-run evidence record may contain only `command` and `exit_code`.

**Integrity semantics — stated honestly.** `prev_hash` is an *integrity
chain*, not tamper resistance: a committer can rewrite records and recompute
hashes. v1 guarantees three layers:

1. The chain catches corruption, truncation, and naive partial edits.
2. The CI gate enforces **append-only via git diff**: against the merge base,
   ledger files may only gain lines — a rewritten or deleted record shows as
   a modification and fails, chain or no chain.
3. History rewrites that defeat (2) are the platform's job: branch protection.

True tamper *resistance* — signed records (sigstore, git signing) or external
anchoring — is deferred and needs no schema change.

### Core record types — a closed set of 8

| Type | Meaning | Subtypes / notes |
|---|---|---|
| `work_item` | Unit of work: PR, branch, issue, task, story | opened → transitioned* → closed |
| `plan` | Recorded intent | |
| `claim` | An assertion that requires backing: "done", "reviewed" | first-class — the gate blocks terminal claims with no linked evidence |
| `evidence` | Proof attached to a claim | `command-run` \| `review` \| `attestation` \| `report` |
| `decision` | A recorded choice | `approval` (human, validated) \| `gate` (produced by Fab7) \| `choice` |
| `waiver` | Time-bounded exception | expiry/owner semantics |
| `scope` | Allowed or observed write/read scope | declared \| violated |
| `event` | Telemetry | never gate-load-bearing |

Two binding rules:

```text
Core types are a closed set. Everything else is namespaced.
Claims and evidence are separate records; gates evaluate the link.
```

Fabrics and adapters define additional namespaced records (`denim.intent`,
`denim.maturity_level`, `denim.work_packet`, `speckit.spec`,
`speckit.task`). Core stores and envelope-validates them without
understanding the methodology; namespaced records are never gate-load-bearing
unless mapped down to a core type.

---

## 7. Read/Write Contract

Fabrics do not write arbitrary files into the ledger. They use the CLI/API.
The MVP CLI is exactly five command **families** (v4.2 clarification: the
list below shows eight invocations, but four are `record submit` variants —
the families are `init`, `record`, `ci-check`, `audit`, `doctor`; approvals
and waivers are **just records**, dedicated sugar commands come later):

```bash
fab7 init
fab7 record submit --type plan --namespace denim --file plan.md
fab7 record submit --type evidence --payload-kind command-run --command pytest --exit-code 0
fab7 record submit --type decision --payload-kind approval --work-item pr-123 --by maria --reason "release exception"
fab7 record submit --type waiver --work-item pr-123 --gate security --expires 2026-07-21
fab7 ci-check          # evaluates merge-ready against ledger + diff; exit code is the gate
fab7 audit report --work-item pr-123
fab7 doctor
```

Important rule:

```text
Fabrics submit claims.
Fab7 decides whether claims are valid.
```

- An evidence record is verified for schema, provenance, and **`git_ref`
  against the current diff** (freshness).
- An approval record: **v1 verifies fields, not identity** — `decided_by`,
  timestamp, reason, expiry where applicable, and `decided_by` ∈ the optional
  approver allowlist in `policy.yaml`. Platform identity comes later and
  cheaply (require a matching GitHub PR review in the CI gate) before
  sigstore-class signing.
- Only Fab7 creates `decision:gate` records. A fabric cannot declare its own
  gate passed.

---

## 8. How Work Plugs Into Fab7

### Tier 0: the floor — host hooks as the adapter of last resort

End state: with zero fabrics installed, the host hooks alone produce a valid
ledger (session opens a `work_item` keyed to the branch, edits emit `scope`
events, commands are captured as `evidence`, session end records the terminal
`claim`). Staged:

- **Phase 1:** the two existing hooks (scope guard, artifact validator)
  rewired to the new ledger, **Claude Code only**. The guaranteed floor is
  CI-first plus explicit `fab7 record submit`. The CI gate auto-creates the
  `work_item` per PR.
- **Phase 2+:** command-run capture and the stop-gate on Claude Code.
- **Phase 3+:** Codex and Cursor host parity.

### Tier 1: external workflows via adapters (deferred to Phase 4)

Adapters — declarative manifests mapping an external workflow's artifacts to
Fab7 records — remain the mechanism for governing workflows that never heard
of Fab7 (Spec Kit, Superpowers, feature-dev, team commands). **v4.6 keeps
them out of the first implementation slice**: they are demand-gated Phase 4
work, except a small `fab7:speckit` spike may be useful earlier as a market
positioning proof. The CI gate already creates back-pressure for
uninstrumented workflows (no evidence → no merge). The concept stays in the
architecture; the commitment does not.

### Tier 2: fabrics — aware, first-class

Fabrics call the Fab7 API directly: explicit work-item lifecycle,
per-work-item scopes, serialized status writes, gate evaluation,
approval/waiver records, and memory records. The carrot: Fab7 *is* the
fabric's state manager — durable, compaction-proof, CAS-protected — with
audit as a side effect. Fabrics still cannot bypass Fab7's decision
authority.

For Denim, the API is intentionally hidden behind human language. The founder
does not choose record types or gates; Denim chooses the needed workflow
level and records the resulting plan, claims, evidence expectations, and
decisions.

### Tier 3: fabric-scoped extensions

Extensions extend a fabric's namespace, not Fab7 globally. A fabric declares
its own extension points (built in Phase 3, when denim — the first consumer —
arrives). The rules:

```text
An extension may decorate only the namespace it depends on.
Extensions may add evidence, checks, commands, or raise rigor.
They may not waive gates, lower risk, bypass approval, or weaken policy.
```

Trust stays two-layered: installation makes an extension visible; recorded
local trust makes code-executing contributions load-bearing.

---

## 9. The Fabric Contract — onboarding workflows and adapters

The v4 centerpiece still holds, but the product language changes: Fab7 must
make "a new way of working" a *registration*, not a fork. A fabric or adapter
is a package containing one manifest:

```yaml
# fabric.yaml
fabric: speckit
version: 1.0.0
requires_core: ">=0.1"
records:                      # namespaced record types this fabric defines
  - name: speckit.spec
    schema: schemas/spec.yaml
mappings:                     # how fabric records feed core governance
  - from: speckit.spec
    when: "accepted"
    emits: { type: plan, payload_kind: implementation-plan }
gates: []                     # OPTIONAL monotone gates layered over merge-ready
extension_points: []          # what THIS fabric lets extensions decorate
host_packaging:               # generated surfaces per host
  claude: { skills: false, commands: false, agents: false }
```

What core does with it, mechanically — **v1 is the first three only (v4.2)**:

1. **Validate** the manifest: namespaced names only, mappings emit only core
   types, gates may only *add* requirements to `merge-ready` (monotone —
   a fabric gate can demand more evidence, never less).
2. **Register** it at `.fab7/fabrics/<name>.yaml` — a file, not a subsystem.
3. **Route** its records: envelope-validate, store in the per-work-item
   ledger, apply mappings so fabric activity feeds core gates.
4. *(Phase 3, with denim as first consumer)* **Generate** host surfaces from
   `host_packaging` where a fabric needs commands, skills, agents, or MCP
   setup. Adapters like `fab7:speckit` may need no host surface at all.
5. *(Phase 3)* **Conform**: a fabric-level conformance check (manifest
   validity, mapping legality, a golden run producing a valid ledger) as the
   bar for marketplace listing. `fab7 fabric scaffold` lands here too.

**Contract minimum, complete list (v4.2):** `fabric.yaml` · record mappings ·
**required provenance fields** (which envelope fields the fabric must
populate — a fabric that can't say who/where/when is rejected at
registration) · claim/evidence mappings · a doctor-level manifest check ·
**a sample CI policy snippet** (what `merge-ready` looks like with this
fabric's gates layered on — copy-paste into `policy.yaml`). Deliberately not
in v1: host-surface generation, scaffold, full conformance (all Phase 3), a
resolver, a marketplace, a dashboard, or a plugin ecosystem.

**External adapters are the same shape (v4.1 unification):** an adapter for
an outside workflow is simply a **mappings-only fabric** — a `fabric.yaml`
with `mappings:` and no skills, commands, or gates. When external adapters
return in Phase 4, they fill this same manifest; there is no second adapter
mechanism to build or learn.

The acceptance property, which Denim stresses and external adapters prove:

```text
Onboarding a new workflow = writing one manifest + optional skills.
Zero core changes. Zero denim knowledge.
```

---

## 10. `fab7:denim` — founder-facing development fabric

**Rewrite decision (v4.5, sharpened in v4.6):** denim is not a parity port of
the current fab7-sdlc and not a 1:1 competitor to Spec Kit. The current
implementation is too BMad-shaped and too complex to be the product surface.
Spec Kit already covers technical spec/plan/tasks workflows well enough that
copying that shape is low-leverage.

Denim's job is different: bridge founder intent to engineer-grade execution.
It turns plain human intent into the appropriate level of software
development rigor, delegates through skills, subagents, MCP tools, or
planning frameworks, then lets Fab7 prove the work completed.

The target user is a founder, product operator, or vibe-coder who can explain
the desired outcome but does not want to select architecture, ceremonies,
agent roles, deployment strategy, or security controls manually. The target
execution quality is still engineering-grade: plans must become concrete work
packets, evidence profiles, tests, reviews, and release decisions.

The core interaction:

```text
User: I want to build idea XYZ.
Denim: What level do you want? If you are unsure, I suggest a quick prototype.
Denim: Brainstorms, researches, and generates a prototype plan.

Later:
User: Make XYZ an MVP for first-time users.
Denim: Extends the plan with database, basic auth, simple deployment, and
        still keeps it monolithic and low-ops.

Later:
User: Release XYZ publicly to gather feedback.
Denim: Strengthens security, multi-user behavior, telemetry, backup, and
        support flows without overbuilding enterprise scale.

Finally:
User: The idea is confirmed. Make it production-ready.
Denim: Adds maintainability, design patterns, deeper security review,
        caching/performance work, operational checks, and release discipline.
```

### Denim maturity ladder

| Level | User language | Denim should choose | Fab7 should prove |
|---|---|---|---|
| `prototype` | "Show me if this idea works" | smallest useful scope, mock data where acceptable, local/dev deployment, fast feedback | plan exists, prototype runs, demo evidence recorded |
| `mvp` | "Serve first-time users" | real persistence, simple auth, monolith, one deployment target, basic error handling | user-critical flows tested, deployment evidence, acceptance notes |
| `public_feedback` | "Release to public users" | multi-user safety, secrets/config discipline, rate/security basics, observability, backup/rollback floor | security checklist, smoke tests, release evidence, rollback note |
| `production_ready` | "The idea is confirmed" | maintainable architecture, clean code pass, performance/cache where justified, stronger security review, operational runbooks | review evidence, regression suite, release readiness decision |

Denim must always prefer the smallest maturity level that satisfies the
user's current goal. Overbuilding is a product bug.

### Denim outputs

Denim produces human-readable outputs first and machine-readable records as a
side effect:

- `denim.intent`: what the user asked for, in their words
- `denim.maturity_level`: selected level and why
- `plan`: implementation plan understandable by a non-technical owner
- `denim.work_packet`: scoped work for agents/subagents/tools
- `claim`: what Denim believes is done
- `evidence`: command runs, screenshots, deployments, reviews, audits
- `decision`: gate outcomes and human approvals

Denim can use MCP, hooks, skills, subagents, code search, tests, deployment
tools, or Spec Kit underneath. Those are implementation details. The founder
should see the goal, tradeoffs, progress, and evidence, not the internal
ceremony.

### Denim planning backends

Denim needs presets, skills, subagents, and planning mechanics underneath the
conversation. The rule is: Denim owns the interface and output contract; the
planning backend is replaceable.

```text
User intent
  → Denim intent + maturity engine
  → planning backend interface
      → denim-native       # required fallback
      → denim-speckit      # optional backend
      → team/custom        # future backend
  → human plan + work packets + evidence profile
  → Fab7 records and gates
```

Denim owns:

- the founder-facing conversation
- the maturity ladder and default recommendation behavior
- the human-readable plan shape
- the `denim.work_packet` schema
- evidence profiles per maturity level
- mapping to Fab7 records and gates
- the "what should we do next?" loop

Backends own:

- how a technical plan is expanded
- which templates, skills, subagents, or tools are used
- how tasks are decomposed
- which framework-specific artifacts are created

The required backend is `denim-native`: small, boring presets sufficient to
produce a readable plan, work packets, and evidence expectations without any
external framework. This prevents Denim from becoming strategically dependent
on Spec Kit or any host ecosystem.

`denim-speckit` is optional. If Spec Kit is installed or desired, Denim may
use it to generate technical spec/plan/tasks, then normalize the output into
Denim's plan, work packets, and evidence profile. The founder should not need
to know Spec Kit is involved.

### What to keep from the current system

Keep from the current system:

- proven Python/Bash utilities that already solve real host, file, or ledger
  mechanics
- hook payload handling and subprocess test patterns, after simplifying the
  host boundary
- ledger setup conventions and any fixtures that reveal edge cases
- generated-registry discipline where it prevents drift
- useful validation scripts and smoke tests

Do not carry over by default:

- the 14-agent/persona model
- the 49-task surface
- the 8-phase lifecycle and G0-G7 ceremony
- BMad vocabulary, role choreography, and approval ritual
- coupled core/workflow state machines
- extension trust machinery until denim has a real first extension need
- technical-first commands that expose implementation ceremony to the founder
- any artifact whose only reason to exist is parity with Spec Kit

The v1 Denim target is deliberately narrower:

- one conversational loop: understand intent, choose maturity, plan, build,
  prove, decide next step
- one default maturity suggestion when the user is unsure
- technical plan generated as an explanation, not as a required user input
- records mapped through Fab7, not private state
- optional Denim-scoped extensions later, starting with code-graph only if it
  helps explain risk or strengthen evidence

Denim is the stress test that Fab7 can support a richer development lifecycle
without letting workflow ceremony leak into core or into the founder-facing
interface.

---

## 11. `fab7:muslin` — removed from committed product scope

Muslin was the proposed minimal fabric. v4.6 removes it from committed scope
because Denim's `prototype` level now owns the low-ceremony front door.
Shipping both before user evidence would split a simple founder journey into
two packages and create surface area with no clear payoff.

If a second first-party fabric is still needed later, it must earn its place
with a separate job, not just "Denim but smaller." Until then:

- use Denim prototype mode for low-ceremony founder work
- use a tiny test fixture fabric for contract tests, not a product package
- use external adapters such as `fab7:speckit` or `fab7:superpowers` to prove
  workflow neutrality

---

## 12. `fab7:denim:code-graph`

Stays denim-scoped (it reasons about stories, scope, risk, review routing,
gate strengthening — denim concepts), shipped inside the denim package. If a
future generic code-graph is useful, it becomes a separate package
contributing neutral `evidence`/`event` records without requiring denim
gates.

---

## 13. Directory Layout

```text
.fab7/
  ledger/
    records/               # one JSONL file PER WORK ITEM (storage model below)
    events.jsonl           # global telemetry, unchained
  state/                   # derived, regenerable views + CAS metadata
  fabrics/                 # reserved in Phase 1; registered manifests in Phase 2+
    denim.yaml              # only when Denim is installed
    speckit.yaml            # only when the adapter is installed
  ext/                     # fabric-scoped extensions (Phase 3+, trust-gated)
  policy.yaml              # merge-ready knobs + approver allowlist
```

**Storage model (decided):** per-work-item JSONL
(`ledger/records/<work_item_id>.jsonl`), integrity chain **per work item**
(each file its own chain from a genesis record). Rationale: the chain unit
matches what auditors read and the CI gate evaluates; sharding matches
concurrency (parallel agents on different work items never share a file —
scope policy forces this; same-work-item contention is the CAS case).
Rejected: one global JSONL (contention, awkward partial audits) and
record-per-file (conflict-free but chain order over filenames is gameable).
Namespaced fabric records live in the same per-work-item files, typed by the
envelope.

**Migration:** `.fab7/sdlc/` is legacy v1 state. Documentation only, no
tool, pre-1.0 (STORY-027 precedent): a mapping doc
(`stories/* → denim.work_packet or denim.intent after review`,
`assignments/* → denim.work_packet`, `reviews/* → evidence:review`,
`retros/* → denim.learning`).

---

## 14. Host Integration & Provider-Specific Plugin Builds

Host integrations attach to **execution hosts, not fabrics** — governance
works even when the active workflow does not cooperate. They provide edit
observation, scope enforcement, artifact validation, stop-gate checks, and
session provenance. The authored logic is provider-agnostic; provider-specific
plugin folders are generated build artifacts.

**v4.1 decision (packaging, not identity):** the Claude plugin is Fab7's
**first distribution channel — not what Fab7 is.** `fab7` core stays a
host-neutral CLI/library, installable and fully functional with **no Claude
Code present at all** (pip/uv or a single script): the CI evidence gate,
`record submit`, `audit`, and `doctor` must all work in a bare CI runner.
Losing this would forfeit CI-only adoption, future hosts, and external
recorder use.

The distribution model is explicit:

- **Feasibility verdict:** provider-agnostic authored sources are feasible;
  a single installable provider-agnostic plugin artifact is not. Claude and
  Codex are similar enough to share skills and hook intent, but not similar
  enough to share manifests, marketplace metadata, command surfaces, PATH
  behavior, or dependency installation rules.
- `plugins/<name>/` holds **abstract, mostly host-free source**:
  `plugin.yaml`, skills, hook intent, assets, fabric metadata, and optional
  provider-scoped surfaces such as Claude commands. The source is not an
  installable plugin by itself.
- `scripts/build_plugins.py` emits provider-specific artifacts under
  `build/plugins/<provider>/<name>/`.
- Phase 1 emits only `build/plugins/claude/fab7/`: `.claude-plugin/plugin.json`,
  `skills/`, `commands/`, `hooks/hooks.json`, `bin/fab7`, and a generated
  `lib/fab7/` copy of core. This replaces `curl | bash` for Claude users.
- Phase 3 adds `build/plugins/codex/fab7/`: `.codex-plugin/plugin.json`,
  `skills/`, `hooks/hooks.json`, optional `.mcp.json`/`.app.json`, and assets,
  following Codex's plugin structure and marketplace format.
- Fabric plugins (`denim`, later adapters such as `speckit`) are generated
  the same way. Claude builds may use Claude plugin dependencies; Codex builds
  must not assume dependency auto-install unless Codex documents it. Codex
  fabric listings should state their `fab7` requirement or be published in a
  curated marketplace that lists both.
- Cursor packaging is staged after Claude/Codex because its plugin format is
  newer and its hooks differ most.

---

## 15. Enforcement Model

Two planes:

**Local (fast feedback):** Phase 1 hooks are advisory: they parse payloads,
identify affected paths or malformed ledger writes when possible, and warn.
They do not block edits in v0. Later phases may add local blocking once the
scope model, hook payloads, and waiver behavior are specified. Local hooks
remain helpful, not sufficient — host APIs have edges, and hooks can be
disabled.

**CI (the merge wall) — authoritative.** The MVP gate, shipped as a GitHub
Action wrapping host-agnostic `fab7 ci-check`:

1. integrity: per-work-item chain verifies **and** ledger files are
   append-only against the merge base (a rewritten record is a modified
   line — fails even with recomputed hashes)
2. schema validation replay
3. terminal claims have linked, `git_ref`-fresh evidence
4. scope policy vs diff when configured; warning by default in Phase 1
   (computed from git, so it is immune to local hook bypass)
5. approval/waiver validity (fields, expiry, allowlist)

Plus any registered fabric gates (monotone additions only). The CI gate does
not care which fabric produced the records — only whether they satisfy
policy.

---

## 16. Package Split

One monorepo. Authored sources and built artifacts are distinct (v4.4):

```text
AUTHORED SOURCES
  core/                 Host-neutral CLI, ledger, validation, gate checks,
                        CI gate, audit, fabric contract, guard logic —
                        fully usable in a bare CI runner (pip, no Claude).
  plugins/fab7/         Abstract plugin source: plugin.yaml, skills, commands.
  plugins/denim/        Founder-facing development fabric (§10). Depends on
                        fab7; current SDLC is reference material only.
  plugins/speckit/      Optional future mappings-only adapter, not Phase 1.

BUILT ARTIFACTS (scripts/build_plugins.py → build/, committed, drift-checked)
  build/plugins/claude/{fab7,denim}/           Phase 1–3 (fab7 first)
  build/plugins/codex/…  build/plugins/cursor/…  Phase 3
  pip package "fab7" built from core/          every phase (CI consumer)
```

Deferred until demand exists: separate host packages, separate extension
packages, external recorders (Superpowers, feature-dev), a GitHub adapter,
the dashboard. The monorepo enforces the boundary with a sealed-core-style
CI test: `fab7` imports nothing from and names no fabric. Split repos when
there is a second maintainer or the first external core consumer.

---

## 17. Migration Plan

The core is built greenfield against the spec and dogfooded — not extracted
by refactor. Denim is also a clean rewrite. Current `fab7-sdlc` keeps working
untouched as a fallback and reference until the rewritten denim replaces the
needed workflows. Every phase has an exit criterion.

### Phase 0: harden current implementation (weeks)

- project extension local-trust enforcement for all code-executing paths (CF1)
- fix Cursor artifact validation (the hook never fires: Cursor's native
  `afterFileEdit` payload is top-level `file_path` + `edits` with no
  `tool_name`/`tool_input`; EITHER re-register on Cursor's `postToolUse`
  event, whose documented payload matches the existing parser and whose
  `additional_context` output feeds findings back to the agent, OR accept
  the native `afterFileEdit` shape — plus payload-shaped subprocess tests
  and `failClosed: true` on both Cursor hook entries)
- explicit PyYAML dependency or manifest authoring in the parseable subset
- **legacy** adapter doctor check (drift check for the *current* generated
  Claude/Codex/Cursor adapters — distinct from Phase 1's new `fab7 doctor`,
  which checks the new core: deps, ledger validity, policy, plugin health;
  v4.2 clarification)

**Done when:** all four fixes have regression tests.

### Phase 1: spec + thin core + CI gate + Claude plugin (1–2 months)

- `docs/ledger_spec_v0.md`: envelope, 8 core types, storage model — including
  the append mechanics that must be specified before code (atomic append,
  lock/CAS strategy, CLI-generated record ids, canonical-JSON hash input,
  genesis hash, CI line-diff semantics; v4.2/v4.9, per the readiness
  checklist §5).
  Fabric contract v0 is a Phase 2 spec, not Phase 1.
- the five-command CLI
- existing hooks rewired to the new ledger, Claude Code only
- MVP CI gate as a GitHub Action
- **the Claude plugin built by `scripts/build_plugins.py` (claude target
  only, v4.4) into committed `build/plugins/claude/fab7/`, drift-checked in
  CI, and installed from the repo marketplace** — while `fab7 ci-check` is
  verified to run in a bare CI runner with no Claude Code present (the
  host-neutrality test, v4.1). Hook wiring: prefer the structured
  command/args form if the hooks schema supports it, else quote carefully
  via `${CLAUDE_PLUGIN_ROOT}` — re-verify the plugin reference immediately
  before PR5/plugin-builder work (v4.2/v4.9)
- dogfood on this repo (CI test steps submit their own evidence records)

**Done when:** this repo's own PRs are merge-blocked without evidence
records, with fab7 installed as a plugin, not via installer — and the CI
gate demonstrably works Claude-free.

### Phase 2: Denim alpha — founder front door (1 month)

- `docs/denim_founder_experience_v0.md`: Denim's conversation contract,
  maturity ladder, default recommendations, and evidence expectations.
- minimal fabric contract implementation needed by Denim only: validate
  manifest, register fabric, route records, and map Denim records to core
  records. No scaffold, marketplace, external adapters, or extension points.
- **`fab7:denim` alpha** with the four maturity levels:
  `prototype`, `mvp`, `public_feedback`, `production_ready`.
- one end-to-end founder flow:
  "I want to build idea XYZ" → level suggestion → plan → agent work packet →
  claim/evidence → Fab7 gate result.
- command-run capture + stop-gate on Claude Code (Tier-0 pieces staged out
  of Phase 1), only if they directly support evidence for the founder flow.

**Done when the acceptance test passes:**

```text
A non-technical user can ask Denim for a quick prototype, receive a readable
plan, let agents do the work, and see Fab7 block an evidence-less PR and pass
a proven one. The user never has to choose record types, gates, or SDLC phases.
```

### Phase 3: Denim hardening + first adapter proof

Expand `fab7:denim` only where founder workflows reveal real need. Use the
current fab7-sdlc implementation only as reference for proven Python/Bash
scripts, hook mechanics, ledger setup, generated-registry discipline, and
regression fixtures. Do not port the old agent roster, task catalog, phase
ladder, or BMad-shaped ceremony unless a specific v1 requirement justifies
it.

Only public core APIs. Build here, if needed by the rewritten denim surface:
fabric extension points, the extension trust model, Codex/Cursor host parity
and packaging, and a small `fab7:speckit` adapter if it helps prove Fab7 can
govern an existing technical workflow instead of competing with it.

**Done when** (three explicit criteria, v4.5):

1. `fab7:denim` covers the founder maturity ladder with a smaller, documented
   surface: understand intent, choose maturity, plan, build, prove, decide
   next step.
2. `fab7:denim` uses only public Fab7 APIs and passes the same fabric
   conformance path a third-party fabric would.
3. `fab7` core has no import, schema, or prose dependency on `fab7:denim` —
   proven by the sealed-core CI test.

The existing fab7-sdlc implementation stays installed and working until the
rewritten denim covers the workflows the team actually still needs.

### Phase 4: ecosystem — gated on demand

External recorders (Superpowers — re-verify its artifact surface first;
feature-dev — transcript-capture research), GitHub adapter, dashboard,
official directory submissions, package splits.

**Entry condition (kill-signal checkpoint):** 3–5 external teams using
Phase 1–2 output on real repos. If teams that match the thesis will not run
the substrate even with the Denim prototype/MVP flow, that is the honest
signal to stop scaling the bet — learned cheaply.

---

## 18. Constitutional Rules

1. Fab7 core is fabric-neutral.
2. The ledger schema is the integration interface.
3. Core record types are a closed set; everything else is namespaced.
4. Claims and evidence are separate records; gates evaluate the link.
5. Fabrics submit claims; Fab7 produces decisions.
6. Host hooks attach to execution hosts, not fabrics.
7. CI is the authoritative enforcement plane.
8. Fabric gates and extensions may only add rigor, never remove it.
9. An extension may decorate only the namespace it depends on.
10. Every record carries provenance and a git ref.
11. Concurrency conflicts are detected, not silently overwritten.
12. Onboarding a new fabric changes zero core files.
13. Do not put workflow opinions in Fab7 core.
14. Do not expose technical ceremony to non-technical users unless it changes
    a decision they need to make.

---

## 19. Decisions

1. **Ledger path:** `.fab7/ledger/`.
2. **Core v1 record types:** the 8 in §6, closed set.
3. **Source of truth:** append-only per-work-item record files; `state/`
   holds derived, regenerable views.
4. **Integrity strength v1:** metadata + per-work-item chain + CI
   append-only check. Integrity and deterrence, **not** tamper resistance.
   Signatures deferred, no schema change needed.
5. **MVP CI gate:** the five checks in §15.
6. **Naming (UPDATED, founder decision 2026-07-09):** fabrics remain the
   category; **`fab7:denim`** is the founder-facing development fabric.
   **`fab7:muslin` is not committed product scope**; Denim's `prototype`
   maturity level is the low-ceremony front door. Linen/cotton/polyester
   remain declined.
7. **Contract proof (updated v4.6):** a tiny internal fixture can test the
   fabric contract; external neutrality is only proven by a future adapter
   such as `fab7:speckit` or `fab7:superpowers` (Phase 3/4). External
   recorders stay demand-gated — and when they return, they are
   **mappings-only fabrics** using the same manifest (v4.1), not a second
   mechanism.
8. **Claude packaging (v4.1):** the Claude plugin is the first distribution
   channel, **not the core itself**. `fab7` stays host-neutral and fully
   functional CI-only; `fab7-claude-plugin` is a thin distribution wrapper.
   Fabric plugins depend on it; Codex/Cursor packaging in Phase 3+.
9. **Denim rewrite (v4.6):** denim is a clean rewritten founder/vibe-coder
   fabric, not a parity port and not a Spec Kit clone. The current
   implementation is reference material for proven scripts, hook mechanics,
   ledger setup, generated-registry discipline, and fixtures; old ceremony is
   not carried forward by default (§10).
10. **Storage model:** per-work-item JSONL, chain per work item; global
    unchained `events.jsonl` for telemetry.
11. **Approval verification v1:** field validation + optional allowlist;
    GitHub PR-review binding is the first identity hardening; signing later.
12. **Core v1 loads no extensions:** risk lives in denim; extension trust
    and fabric extension points are built in Phase 3.
13. **Tier 0 staging:** Phase 1 = advisory scope/artifact hooks on Claude
    Code only; capture + stop-gate Phase 2; other hosts Phase 3. CI plus
    explicit `record submit` is the guaranteed floor throughout.
14. **Migration:** documentation only, no tool, pre-1.0.
15. **Two-layer framework integration (v4.7):** Fab7 integrates workflow
    frameworks through governance adapters; Denim integrates SDLC/planning
    frameworks through planning backends. `denim-native` is required as the
    fallback backend. `denim-speckit` is optional and must normalize output
    into Denim/Fab7 contracts instead of exposing Spec Kit as the product
    surface.
16. **Full-stack usage (v4.8):** Denim is the bridge between founder intent
    and engineer-grade execution. It is not the gateway to Fab7. `fab7:speckit`
    remains the direct governance adapter for projects that use Spec Kit
    without Denim; `denim-speckit` is only the optional planning backend for
    Denim-led flows.

Genuinely still open:

- Feature-dev capture viability (transcript mining vs upstream cooperation)
  — Phase 4 research.
- Record granularity: per-edit scope events vs per-session rollups —
  provisionally rollups; revisit with Phase 1 dogfood data.
- in-toto alignment for evidence records — design spike before freezing the
  schema at v1.0.
- Whether the fabric contract needs a `ui/front-door` field (which fabric
  owns `fab7 next` when several are installed) — decide only when two real
  user-facing fabrics coexist in one repo.

---

## 20. Summary

```text
From:
  Fab7 SDLC = methodology + personas + gates + hooks + extensions, fused

To:
  fab7        = the substrate: ledger, evidence, gates, CI wall, fabric contract
                (host-neutral; the Claude plugin is the first distribution
                channel, not the core itself)
  fab7:denim  = founder-facing fabric: human intent → right maturity level →
                engineer-grade plan/work/evidence, with legacy scripts/hooks/
                ledger patterns used only as references
  denim-native / denim-speckit / team backends
              = replaceable planning engines underneath Denim's contract
  fab7:*      = external workflows/adapters, onboarded by one manifest, zero
                core changes
```

The flagship claim, shipped in Phase 1 and made user-visible in Phase 2:

```text
Say what you want to build. Denim bridges it to engineering work. Fab7 proves it.
```

That is the moat: the user does not need to understand SDLC machinery, while
teams still get a neutral place where state is recorded, evidence is
validated, and decisions are made.

---

## 21. Appendix: Concrete Layouts (v4.4)

Verified against official provider docs on 2026-07-08:

- Claude plugin reference:
  <https://code.claude.com/docs/en/plugins-reference#plugin-directory-structure>
- Codex plugin build/distribution:
  <https://developers.openai.com/codex/plugins/build#package-and-distribute-plugins>
- Claude: only `plugin.json` lives in `.claude-plugin/`; skills, agents,
  commands, hooks, `bin/`, scripts, and settings sit at plugin root.
  Claude plugin `bin/` executables join the Bash tool's PATH while the plugin
  is enabled, and Claude supports plugin dependency metadata.
- Codex: only `plugin.json` lives in `.codex-plugin/`; `skills/`,
  `hooks/`, `.app.json`, `.mcp.json`, and `assets/` sit at plugin root.
  Codex marketplace entries live in `.agents/plugins/marketplace.json` and
  point at plugin folders. Codex plugin hooks receive `PLUGIN_ROOT` /
  `PLUGIN_DATA` and compatibility aliases for Claude-style hook env vars, but
  this plan still emits provider-specific hook configs rather than relying on
  one shared hook file.

### The monorepo

```text
fab7/                                # one repo (v4.4 authored→built model)
  core/                              # host-neutral Python package — source of truth
    fab7/  tests/
  plugins/                           # abstract plugin sources
    fab7/                            #   plugin.yaml + skills/ + provider surfaces
    denim/                           #   fabric.yaml, skills/, prompts/,
                                     #   maturity ladder config, optional ext/
    speckit/                         #   optional future adapter manifest/mappings
  scripts/build_plugins.py           # bundler: sources + core → per-host artifacts
  build/plugins/                     # generated + committed, CI drift-checked
    claude/{fab7,denim}/             #   installable Claude plugins (manifest, hooks,
                                     #   bin/fab7, lib/ = core vendored by the build)
    codex/…  cursor/…                #   Phase 3 targets
  .claude-plugin/marketplace.json    # entries → ./build/plugins/claude/*
  .agents/plugins/marketplace.json   # Phase 3: entries → ./build/plugins/codex/*
  pyproject.toml                     # pip package built from core/
  action/                            # GitHub Action wrapping `fab7 ci-check`
```

### The user's machine

```text
~/.claude/plugins/cache/fab7hq/{fab7,denim}/   # CODE — disposable, host-managed
project/
  .fab7/                                        # DATA — committed, durable
    ledger/records/<wi>.jsonl  state/  fabrics/denim.yaml  policy.yaml
  .github/workflows/fab7.yml                    # CI gate: pip-installed core, NO plugins
```

### The connections

1. **core ↔ built plugin (v4.4):** the bundler vendors `core/` into each
   built artifact's `lib/`; determinism is CI-enforced (rebuild must produce
   zero diff), so "pip in CI and the plugin in a session run the same
   source" is a checked property, not a convention (the host-neutrality
   test).
2. **claude-plugin ↔ Denim/adapters:** two wires — `dependencies`
   (installing a fabric auto-installs the substrate) and `bin/fab7` on PATH
   (fabric skills shell out to the five CLI commands). **The PATH-provided
   CLI is the entire fab7↔fabric API** — no imports, no shared code; a fabric
   that only runs the CLI is automatically held to the public API.
3. **fabric ↔ repo:** one registration (`/denim:setup` →
   `fab7 fabric register ${CLAUDE_PLUGIN_ROOT}/fabric.yaml`) writes
   `.fab7/fabrics/denim.yaml` — the moment denim's records and gates become
   known to this repo's governance.
4. **fabric ↔ its extensions:** v1 keeps them inside the fabric plugin
   (`ext/`), validated by the fabric's own extension points; core never sees
   them. A future third-party extension is another plugin —
   `{ "name": "denim-x", "dependencies": [{ "name": "denim" }] }` plus a
   governance manifest — same pattern, one level down.

### Multi-host packaging: authored sources -> built plugins (decided, v4.4)

Evolution of this decision, honestly: v4.2 proposed per-host trees with a
`plugins/shared/` source (broken: a shared dir outside plugin roots defeats
direct marketplace install); v4.3 proposed one polyglot directory with N
manifests (works, but couples all hosts to one release cadence, accretes
host quirks as conditional files in shared content, requires hand-syncing
manifests, and buries the core package inside a packaging dir). **v4.4
(founder decision): separated authored sources, per-host bundling by
script — the `gen.py` pattern this repo already runs, applied to
packaging.**

```text
fab7/  (monorepo)
  core/                              # host-neutral Python package — THE source of truth
    fab7/  tests/                    #   cli, ledger, schema, gate, scope, cas, audit
  plugins/                           # ABSTRACT plugin sources
    fab7/
      plugin.yaml                    #   one authored manifest: name, version, deps,
                                     #   hooks (abstract: event -> script -> timeout),
                                     #   per-host overrides under hosts:{claude,codex,cursor}
      skills/                        #   shared skill content
      surfaces/claude/commands/      #   provider-scoped command content
    denim/                           #   fabric.yaml, skills/, prompts/, maturity ladder
      ext/code-graph/  ext/skills-discover/   # optional, post-alpha
    speckit/                         #   optional future adapter
  scripts/build_plugins.py           # the bundler: abstract source + core -> per-host artifact
  build/                             # GENERATED + COMMITTED, CI drift-checked
    plugins/
      claude/fab7/                   #   .claude-plugin/plugin.json, skills/, commands/,
                                     #   hooks/hooks.json (Claude shape), bin/fab7,
                                     #   lib/fab7/ (core vendored BY THE BUILD)
      claude/denim/
      codex/fab7/                    #   Phase 3: .codex-plugin/plugin.json, Codex hooks,
                                     #   interface metadata, no bin/ (pip instruction)
      cursor/fab7/                   #   Phase 3: Cursor manifest + hooks (failClosed)
  .claude-plugin/marketplace.json    # entries → ./build/plugins/claude/*
  .agents/plugins/marketplace.json   # Phase 3: entries → ./build/plugins/codex/*
  pyproject.toml                     # pip package built from core/ directly
  action/
```

The two costs of this model, each with its guard:

1. **`build/` is committed generated output.** Guard: the bundler is
   deterministic, and CI rebuilds and **fails on any diff** — exactly the
   existing `gen.py --check` discipline. A PR that edits `build/` by hand or
   forgets to rebuild cannot merge.
2. **Vendoring returns** (core copied into each built plugin's `lib/`).
   Acceptable now because it is generated, reproducible output — "pip and
   the plugin run the same files" becomes "same source, drift-checked
   build." `pyproject.toml` builds from `core/` directly.

What this buys (why v4.3 was reversed):

- **Per-host cadence decoupling:** a Cursor format churn touches only the
  cursor bundler target and `build/plugins/cursor/`; Claude artifacts are
  untouched.
- **Host quirks live in code, not content:** the bundler owns hook-schema
  emission per host (`${CLAUDE_PLUGIN_ROOT}` vs `${PLUGIN_ROOT}`, Cursor's
  envelope + `failClosed: true`), Codex's interface-metadata block, the
  no-`dependencies`/no-`bin/` residues ("requires fab7" in Codex listings,
  pip instruction in the Codex skill). Shared authored content stays
  host-free; provider-only surfaces are isolated under `surfaces/<provider>/`.
- **One authored manifest** (`plugin.yaml`) compiled to each host's schema —
  nothing hand-synced.
- **`core/` is a first-class Python project** again: tests, tooling, and
  editable installs point at a normal package root.

Dev loop: `make build && claude plugin install ./build/plugins/claude/fab7`
(scriptable; marketplace-add of the local repo also works). Phase 1 scope:
the bundler ships with the **claude target only** — the abstraction earns
its keep at Phase 3 when the codex/cursor targets land, but the build/
layout is host-namespaced from day one so adding a target adds a directory,
not a restructure.
