# Fab7 SDLC Core Architecture

Status: describes core as shipped — **mechanism v1** plus the **component
model v2** (epics M1–M6, all done): §6 decoration algebra, §7 points registry
(schema v2, enumerating the `template:*`/`phase:*`/`command:*` sockets — closes
FOLLOWUP-EXT-8), and §8 events + dispatch are all implemented (see each
section's own note). Deferred by design, each waiting on its trigger: the
`annotate`/`propose` hook-verb *execution* and the event-set freeze (both land
with the first bridge extension, `plan-sync`), and new personas from extensions
(v2-open). · Owner: brian
Companion doc: [`docs/extensions.md`](extensions.md) — the extension system
(manifest, scan roots, naming, trust, developer contract). This doc describes
**core**: what it is made of, how each component is structured, its lifecycle,
the events it announces, the hooks it runs, and the sockets it exposes for
decoration. Core never names a specific extension; this doc doesn't either.

---

## 1. What core is

Core is a **microkernel** for AI-assisted software delivery. It ships exactly
two things:

- **Constitution** — the lifecycle and personas, the gate ladder, artifact
  contracts + the deterministic validator, the enforcement hooks, memory
  tiers, telemetry, the human trust gates, retro enforcement, and the
  decoration algebra (§6).
- **Mechanism** — the extension scanner/loader and resolver, the manifest
  contract, the adapter generator (`gen.py`), the trust ladder, and the
  points registry + event dispatcher.

Everything else is **userland**: an extension loaded through the mechanism.
Four corollaries govern the boundary (stated normatively in
`docs/extensions.md` §1):

1. **Zero-dep core** — Python stdlib (+ optional PyYAML); anything needing a
   third-party tool is an extension by definition.
2. **Extensions add, never subtract** — strengthen a gate, add a command,
   contribute evidence; never waive a gate, write the ledger, or weaken an
   invariant.
3. **Sealed core** — core knows the mechanism, never a member: no core file
   names a specific extension; capabilities are addressed by slot and
   resolved from manifests at scan time.
4. **Influence is decoration; reaction is a hook** — anything that affects an
   *outcome* must be a scan-time-composed decoration obeying the algebra
   (§6); anything that *reacts* to an outcome must be a run-time hook (§8)
   that can never change what it observed. No third category exists.

## 2. Anatomy

```text
fab7-sdlc/
  SKILL.md                  # agent entry point: operating model, phases, gates, contracts
  agents/
    subagents.yaml          # THE canonical registry: personas, commands, contracts
    interface.yaml          # skill-level display metadata
  tasks/*.md                # one executable procedure per command (1:1)
  references/               # lazy-loaded knowledge
    commands.md             #   persona → command → task → output → gate index
    lifecycle.md            #   phase playbooks, gate details, incident loop
    agents.md               #   assignment packet + worker result contracts
    templates.md            #   named template blocks for every durable artifact
    skills-decoration.md    #   the decoration layer (Scout) rules
  checklists/*.md           # content gates, run via execute-checklist
  config/
    policy.yaml             # quality bars, gate requirements — constitution
    risk-rubric.yaml        # path/keyword/fan-in triggers → risk level → gates
  scripts/                  # the engines (table below)
  hooks/
    scope_guard.py          # PreToolUse: write-scope enforcement
    artifact_guard.py       # PostToolUse: artifact validation + event dispatch
  evals/evals.json          # behavioral regression cases
  ext/                      # bundled extensions — userland, not core (extensions.md §2)
```

The engines:

| Script | Job |
|---|---|
| `gen.py` | codegen from `agents/subagents.yaml`: committed drift-checked doc tables + generated per-install adapters (§10) |
| `validate_artifacts.py` | deterministic required-field validation behind the gates — "is this done?" as an exit code |
| `risk.py` | rubric-driven risk level + required gate set; `route` records it as `risk_basis` |
| `extensions.py` | scanner/resolver: the single read layer for "what is enabled and what does it contribute" (§12); also the `conform` entry point running the L0–L4 conformance suite, and `scaffold` emitting a pre-wired provider/citizen extension tree that conforms out of the box |
| `ledger_cas.py` | compare-and-swap check for ledger writes — lost updates become detectable, not silent |
| `events.py` | append-only telemetry at `.fab7/sdlc/events.jsonl` |
| `adaptation.py` | detects repeated-waiver patterns and *proposes* default changes — never makes them |
| `registry.py` | global project registry (`~/.fab7/sdlc/registry.yaml`) — the zero-dep cross-repo memory infrastructure |
| `manage_hooks.py` | installs/removes the two enforcement hooks natively per ecosystem |
| `run_evals.py` | turns `evals/evals.json` into runnable regressions |

Three planes organize everything core does: **lifecycle** (§3 — who does
what), **governance** (§4 — what may proceed), **state** (§5 — what persists).
The component model (§6–§7) gives every piece of those planes one uniform
shape; events/hooks (§8) and enforcement (§9) are how the planes talk and how
they are policed.

## 3. The lifecycle plane

**Phases.** Eight, closed set: discover → design → plan → build → review →
validate → release → learn (learn feeds back). Small low-risk work compresses
to build/review/learn; high-risk runs the full path. Phase transitions are
guarded by gates, never by hooks.

**Personas.** Fourteen named specialists, one control plane: the orchestrator
(Ada) owns routing, gates, the ledger, and handoffs, and never does worker
work; each worker owns one phase and a small command surface (Scout, Mara,
Paul, John, Uma, Sol, Devin, Reva, Quinn, Sam, Val, Rex, Lena). Review is
deliberately three independent layers — correctness (Reva), risk/NFR (Quinn),
security (Sam). `agents/subagents.yaml` is the single source of truth; every
other surface (doc tables, subagent adapters, required-field contracts) is
generated or read from it, so registry and enforcement cannot drift.

**Commands and tasks.** Every persona command maps 1:1 to a task file with a
fixed section contract — `Purpose / Inputs / Preconditions / Procedure
(sequential) / HALT conditions / Output contract / Done when`, plus an
optional `Engine` section that composes a native runtime skill (code-review,
security-review, verify/run, deep-research) instead of re-deriving it in
prose. Tasks are self-contained: the orchestrator routes from the command
index alone; the worker needs only its one task file plus cited artifacts.

**Lazy loading.** Personas declare tasks/checklists/templates/references as
named dependencies, resolved `{type}/{name}` and loaded only when a command
runs. Loading a dependency pulls in evidence and tooling, never instructions
that override governance.

**Delegation.** Every persona installs as a real, natively-adapted subagent
(`fab7-sdlc-<role_key>`) in whichever tools the user installed. A worker gets
an **Assignment Packet** (objective, inputs, read/write scope, validation
expectations, output artifact, stop conditions, optional `decorations`) and
must return the **Worker Result Contract** before its output feeds any gate
or status transition. Shared status writes serialize through Ada.

**The decoration layer.** Personas are base skills. Scout (the Capability
Scout) maps vetted external skills onto the specialists a project's domain
and stack need — candidates come from whichever enabled extension fills the
`discovery-provider` capability slot, and with none enabled discovery
degrades to inspection-only. Core keeps the governance end to end: the
deterministic quality bar (`config/policy.yaml skills_trust`), the manifest
(`.fab7/sdlc/skills/manifest.yaml`), the `G_SKILLS_TRUST` human gate, and
decoration attachment to packets. This is the **bootstrap rule**: the trust
machinery that vets extensions cannot itself live in an extension.

## 4. The governance plane

**The gate ladder.** `G0_PRECHECK → G1_READY → G2_SCOPE → G3_DEV_DONE →
G4_REVIEW → G5_VALIDATE → G6_STATUS → G7_RELEASE`, plus named human gates
(`G_SKILLS_TRUST`, `G_SKILL_EVOLUTION`, and the spend/safety/legal/production
class). Two enforcement styles, deliberately distinct:

- **Structural gates are checked by a program, not by eye** —
  `validate_artifacts.py --type <ledger|result|assignment|gate|retro|…>`
  turns "is this done?" into an exit code; the required-field lists come from
  `agents/subagents.yaml` so the check and the registry cannot drift.
- **Human-decision gates are never resolved by inference** — a recorded
  decider + timestamp or the gate is not passed. No automation, core or
  extension, can resolve one; decorations may only add evidence for the
  human.

**Risk.** `risk.py assess` scores changed paths, request keywords, and
(optionally) the `blast-radius` evidence slot against `config/risk-rubric.yaml`
and returns the risk level plus required gate set — recorded as `risk_basis`,
so ceremony is auditable, not vibes. A profile's ceremony may only **add**
gates for high-risk work, never remove a human gate.

**Checklists** are content gates: `execute-checklist` runs a named checklist
item by item and records pass/fail; the caller decides the gate.

**Waivers & adaptation.** Waivers are recorded, append-only. When the same
gate is waived on 3+ consecutive stories, `adaptation.py` emits
`adaptation_proposed` — the system asks whether the default is wrong, and a
human answers. Governance never silently adapts.

## 5. The state plane

**Run state** — everything durable lives under `.fab7/sdlc/` (one tree per
project): `status.yaml` (the one authoritative ledger), `discovery/`,
`design/`, `stories/`, `skills/`, `assignments/`, `reviews/`, `validation/`,
`releases/`, `incidents/`, `retros/`, `handoffs/`, plus generated local state
(`extensions.yaml`, `extensions-index.md`) and extension state under
`x/<name>/`.

**The ledger** is the single shared-write surface, and it is defended twice:
all writes route through Ada (workers return results; they never write
status), and `ledger_cas.py` makes the serialization mechanical — capture
`updated_at` at load, check it immediately before write, and a mismatch means
someone else wrote in between: abort and reconcile via `resume`, never
clobber.

**Memory tiers.** Run memory (the `.fab7/sdlc/` tree) · project memory
(`.fab7/sdlc/memory/` — validation commands, invariants, waivers, lessons;
read as *evidence* by route/gate-check) · user/org profile
(`~/.fab7/sdlc/profile.yaml` — ceremony/risk defaults and sign-off owners).
Plus **global memory** (`~/.fab7/sdlc/registry.yaml`): the zero-dep registry
of every project that installed the skill — core infrastructure that
cross-repo extensions consume; anything built on top of it is theirs.

**Telemetry.** `events.py` appends one JSON object per line to
`.fab7/sdlc/events.jsonl` — gate outcomes, HALTs, waivers, adaptation
proposals — so "which gate escapes the most" is a query, not a narrative. The
PostToolUse hook writes a harness-guaranteed floor of gate events whether or
not the model remembers to.

**The improvement loop.** Every retro must produce a validated
`<scope>.retro.yaml` with at least one lesson (mistake + lesson + routed
follow-up) — the validator and hook reject a lesson-less retro. Recurring
lessons or gate escapes become `tune-skill` proposals: a diff to fab7-sdlc
itself carrying the regression eval case that would have caught the failure,
applied only after `G_SKILL_EVOLUTION` human sign-off. Incidents run the same
loop through gate-escape analysis: name the gate that should have caught it
and the specific invariant/test/check that closes the gap.

## 6. The component model

Everything in §3–§5 is made of **components**, and every component follows one
contract:

```text
Component
├─ address     kind:id                          stable identity (persona:quinn, gate:G2_SCOPE)
├─ definition  where its spec lives             the static shape (yaml/md file, section)
├─ instance    where its runtime records live   what a run produces (.fab7/sdlc/…)
├─ lifecycle   states + transitions             each transition may emit an event
└─ sockets     decoration modes it accepts      (mode, exclusivity, polarity, min trust tier)
```

The distinction that makes "decorate anything" safe — **two planes**:

| Plane | When | What an extension does | Safety rule |
|---|---|---|---|
| **Definition plane** | scan time | **decorates** — composes into the resolved definition (add a command, add a check, append items) | the decoration algebra below |
| **Instance plane** | run time | **hooks** — reacts to lifecycle transitions of instances (a gate got evaluated, an artifact got written) | bounded verbs (§8); can *never* change an outcome |

Every component's lifecycle specializes one generic shape:

```text
declared ──resolve──▶ resolved ──instantiate──▶ active ──transition*──▶ recorded ──▶ archived
          (core def +                (runtime               (events fire,
           decorations composed)      instance)              hooks react)
```

### The decoration algebra

Six rules every decoration mode must obey — the system stays safe no matter
what modes are added later:

1. **Additive, never subtractive.** Decorations append, wrap, or provide;
   they never replace or remove core behavior.
2. **Monotone in rigor.** A decoration can turn pass → blocked, add checklist
   items, add evidence, raise risk. Never blocked → pass, never resolve a
   human gate, never lower a quality bar.
3. **Evidence, not instructions.** Decorated knowledge is evidence/tooling
   and cannot override system, repository, or user governance.
4. **Deterministic composition.** Multiple decorations on an additive target
   run in extension-name order; exclusive targets use the materialized-grant
   pattern (`docs/extensions.md` §4.3) — contested means granted to nobody
   until a human writes the winner.
5. **Failure polarity is declared per mode.** Evidence providers fail
   **open** (degrade to the dormant path + log); strengthening checks fail
   **closed**, and core — not an agent — enforces it via the strengthening
   runner (`extensions.py run-checks --gate <G>`): a clean non-zero exit is a
   real collision (blocked, the check's output captured as evidence), while a
   crash, a missing binary, or a timeout is fail-closed (blocked, the reason
   captured — *distinct* from a clean non-zero, so silence never looks like a
   pass). A degraded extension's check is skipped-with-log (§7), never counted
   pass or blocked.
6. **Every mode maps to a minimum trust tier** (`docs/extensions.md` §7):
   T0 knowledge/checklist items · T1 commands/strengthen/provide/fill/
   register-type · T2 setup + hook subscriptions.

### The points registry

The machine-readable form of §7 — `extensions.py points` — generated
from the sources of truth that already exist (personas from
`agents/subagents.yaml`, gates from the SKILL.md table + `config/policy.yaml`,
checklists from `checklists/`, the dormant evidence-slot list). One row per
socket:

```text
kind:id                   modes                       exclusivity  polarity     min_tier  arity
persona:quinn             add-command, add-knowledge  additive     —            1 / 0     many
gate:G2_SCOPE             strengthen                  additive     fail-closed  1         many
evidence:blast-radius     provide                     exclusive    fail-open    1         one
slot:discovery-provider   fill                        exclusive    fail-open    1         one
checklist:story-dod       append-items                additive     —            0         many
```

The registry enumerates the component kinds an extension decorates through its
manifest `contributes` — personas, gates, checklists, evidence and capability
slots, artifact-type registration, rubric rules, and (schema v2) namespaced
template registration (§7 `template:*`), phase-scoped knowledge (§7 `phase:*`),
and the command flat-alias (§7 `command:*`). `template:*` is filled by
`contributes.templates`; `phase:*` and `command:*` are enumerated for
completeness — the flat-alias grant is materialized by the resolver (§7) and the
registry describes it without re-implementing it. Adding a socket is a
schema-version bump so a consumer that pinned an earlier registry knows the
address space grew.

The registry is the public extension API: an author discovers what they can
touch by querying core, not by reading core's prose — and manifest validation
checks every decoration against it, so an illegal decoration fails at enable
time (`gate:G4_REVIEW does not accept mode 'fill'`), not mid-run. The
sealed-core invariant gets *stronger*: core defines the sockets and may
enumerate its own sockets freely, because sockets are mechanism, never
members. Removing a socket or tightening a mode is a breaking core change,
versioned by core VERSION.

## 7. Component catalog

The full address space: every core component kind, its five facets, and its
sockets. This is the human-readable form of the points registry; the registry
is generated, this is the rationale.

### `phase:*` — the eight lifecycle phases
- **Definition:** SKILL.md phase table + `references/lifecycle.md`. Closed
  set — phases are constitution; no extension adds one.
- **Instance:** implicit span in the ledger (a story being "in build").
- **Lifecycle:** `entered → active → exited` — entry/exit guarded by gates,
  never by hooks.
- **Events:** `phase:entered`, `phase:exited`.
- **Sockets:** `add-knowledge` (phase-scoped guidance, lazy-loaded, T0).
  Nothing else — phases are pure structure.

### `persona:*` — the named roles
- **Definition:** `agents/subagents.yaml` role entry (identity, commands,
  dependencies, contracts).
- **Instance:** a spawned subagent holding an Assignment Packet.
- **Lifecycle:** `declared → resolved` (extension commands + knowledge
  composed at scan) `→ spawned → working → returned → released`. The packet
  is the instantiation; the result contract is the exit record.
- **Events:** `packet:built`, `result:returned`.
- **Sockets:** `add-command` (additive, T1); `add-knowledge` (additive, T0 —
  two sources, one socket: manifest-static and Scout's runtime human-gated
  path, `docs/extensions.md` §5.4). Both sources address personas the same way:
  the skills manifest's `decorates:` values are `persona:<role_key>` /
  `phase:<name>` addresses, validated against this registry by
  `--type skills-manifest` (STORY-023). New personas from extensions: deferred.

### `command:*` — the invocable surface
- **Definition:** persona entry → 1:1 task file; extension commands carry the
  canonical `<ext>:<command>` form.
- **Lifecycle:** `declared → alias-granted` (materialized, sticky)
  `→ generated` (adapters, tagged) `→ invoked → completed`; disable prunes
  exactly the generated surfaces.
- **Events:** none of its own — invocation is covered by
  `packet:built`/`result:returned`; alias grants surface in the scan report.
- **Sockets:** the flat alias is the one exclusive resource. Core command
  names are unshadowable, period.

### `task:*` — the executable procedures
- **Definition:** `tasks/*.md` with the fixed section contract (§3) — *the*
  task schema.
- **Sockets: none.** Deliberate: a task is the unit of procedure integrity;
  splicing extension steps into core procedures is where monotonicity would
  die. Extensions influence tasks only through the sockets tasks already
  consume: slots, evidence, strengthening, knowledge.
- **The one idiom (shipped, CI-enforced):** every core task that touches
  extensions uses exactly one sentence shape — *"apply the enabled decorations
  for `<target>`: `python3 scripts/extensions.py decorations --target
  <target>`"*. The v1 per-capability query subcommands it replaced were **removed**
  in v2 (STORY-027, no alias) and `tests/test_sealed_core.py` fails if a removed
  form reappears on any runtime surface (core, `ext/`, `docs/`). An exclusive slot whose consumer
  must *run* the provider's commands (e.g. `discovery-provider`) applies the
  slot decorations for the owner, then the owner's `add-command` decorations for
  the commands — still the one idiom, two targets.

### `gate:*` — the ladder + human gates
- **Definition:** SKILL.md gate table + `config/policy.yaml` (risk → required
  gates).
- **Instance:** gate record in the ledger
  (`decision/evidence/decided_by/decided_at`).
- **Lifecycle:** `not-run → evaluating → pass | blocked | waived(human) →
  recorded`. Evaluation order is fixed: core checks first, then strengthening
  decorations in extension-name order.
- **Events:** `gate:evaluated` (post only — nothing hooks *into* an
  evaluation).
- **Sockets:** `strengthen` (additive, monotone pass→blocked, fail-closed,
  T1), executed by the strengthening runner (`extensions.py run-checks`). On a
  human-decision gate a `strengthen` decoration may add a *blocking pre-check*
  (more evidence the human must clear before deciding); nothing an extension
  contributes can *resolve* the human decision itself — that verdict stays a
  recorded human act. Extensions cannot define new `G*` gates — an extension
  that needs its own quality bar ships a namespaced *advisory* record, not a
  gate.

### `checklist:*` — content gates
- **Definition:** `checklists/*.md`, itemized.
- **Lifecycle:** `resolved` (core items + appended items) `→ executed →
  recorded` (pass/fail per item).
- **Sockets:** `append-items` (additive, T0, provenance-tagged
  `[from <ext>]` in the resolved checklist and its record — a reviewer always
  sees which rigor came from where). Items append after the core floor in
  extension-name order; a failed appended item blocks the gate like a core one
  (monotone). Removal or reordering of core items: never. `append-items` is
  knowledge, not execution, so it stays LIVE under degradation (not in the
  dormant set).

### `template:*` — artifact shapes
- **Definition:** named blocks in `references/templates.md` (core) or an
  extension's skill dir (`<ext>:<name>`).
- **Lifecycle:** `registered → resolved` (lazy-loaded when an artifact of that
  type is produced, via `extensions.py decorations --target template:<ext>:<name>`,
  `{ext}`-expanded) `→ rendered`.
- **Sockets:** `register` (additive, T1, namespaced). Extensions register their
  **own namespaced templates** only; no fragment injection into core templates —
  core templates back core validators, and a foreign fragment is a schema change
  in disguise. A template name is `<ext>:<leaf>`; a bare/unprefixed name or a leaf
  that shadows a core block is rejected at validation, and core template names
  always resolve from `references/templates.md` first and only. A needed field on
  a core artifact is an evidence slot, not a template edit.

### `artifact:*` — durable outputs
- **Definition:** core types in `validate_artifacts.py`; extension types
  registered `<ext>:<type>` with their own validator, instances only under
  `.fab7/sdlc/x/<ext>/`.
- **Lifecycle:** `produced → validated` (synchronous, at the write) `→ cited`
  (as gate evidence) `→ archived`.
- **Events:** `artifact:written` — the busiest event; carries the resolved
  type so subscriptions filter cheaply.
- **Sockets:** `register-type` (T1, namespaced); the `validate` hook verb on
  own types. Core types are core-owned — an extension cannot re-validate
  `status.yaml`.

### `evidence:*` — dormant input slots
- **Definition:** the named inputs core declares and leaves dormant
  (`evidence:blast-radius`, `evidence:lessons.graph_anchor`). The list is core
  API — adding a slot is a core change; filling one is userland.
- **Lifecycle:** `dormant → provided` (an enabled extension binds a command)
  `→ queried` (at each use site) `→ cited` (in the record that used it).
- **Sockets:** `provide` (T1, fail-open, per-slot arity — `blast-radius` is
  single-arity: two competing blast-radius numbers are worse than none, so a
  contested single-arity slot is granted to nobody).

### `slot:*` — capability slots
- **Definition:** capability names core prose addresses
  (`slot:discovery-provider`).
- **Lifecycle:** `empty → filled | contested → human-resolved`. Empty is a
  *supported* state — every consumer documents its degraded path (e.g.
  discovery falls back to inspection-only).
- **Sockets:** `fill` (T1, exclusive, contested-to-nobody, materialized in
  `.fab7/sdlc/extensions.yaml`).

### `config:*` — rubrics and policy
- `config:risk-rubric`: `contribute-rule` (additive, T1). An extension's
  `contributes.risk_rules` (rubric-shaped `{name, paths|keywords}`) normalize
  here; `risk.py assess` merges them after core rules in extension-name order,
  and a match is recorded as `<ext>:<name>` in `risk_basis`. **Monotone by
  construction:** the rule shape carries only match inputs, so a contributed rule
  can only *raise* risk (mark work high-risk) — a gate-set / ceremony / threshold
  / risk-level field is rejected at manifest validation, never merged. Disabled
  extensions' rules never load; a degraded extension's still apply (static data).
- `config:policy` (quality bars, gate requirements): **no sockets** —
  constitution.

### `memory:*` and `artifact:ledger` — the untouchables
- Lessons, ledger, status: **no decoration sockets, no hook write access.**
  The only paths in are the ones humans already use: `propose` (routes
  through Ada), retro (routes through Lena), and evidence slots
  (`lessons.graph_anchor` — core cites, a provider supplies). Extensions get
  read access like any worker.

### `extension:*` — the loaded unit itself
- **Lifecycle:** `discovered → validated → trust-checked → enabled(setup) →
  active → degraded → disabled(teardown) → orphaned(GC)`. **`degraded` is a
  first-class state** (required tool missing → its commands report the gap,
  its strengthening checks are skipped-with-log, its slots read as empty): it
  is the difference between "extension broke the run" and "run continued at
  the core floor". **Implemented** (`extensions.py`): a scan does an offline
  PATH lookup of each enabled manifest's `requires_tools`; a missing binary
  marks the extension `degraded` (reported by `scan`/`status` and flagged in
  the generated index), whereupon its `strengthen`/`fill`/`provide`
  decorations go dormant (`strengthen` skipped-with-log, `fill`/`provide` read
  empty) while its commands stay invocable. Detection cannot yet map a tool to
  the *specific* contributions that need it (no manifest vocabulary), so the
  **whole** extension degrades when any declared binary is missing — `optional`
  is surfaced but does not narrow the blast radius; per-contribution
  degradation is a future `requires_tools` schema addition.
- **Events:** `extension:enabled/disabled`, `scan:completed`. Entering or
  leaving `degraded` across scans appends an `extension_degraded` telemetry
  line to `.fab7/sdlc/events.jsonl`.
- **Sockets: none.** No extension decorates another; a decoration target with
  an `<ext>:` prefix is rejected at manifest validation.

The center of gravity, one line: **core = a closed set of addressed
components, each declaring what may be added to it and announcing what
happened to it — an extension is a list of additions and reactions, validated
against those declarations.**

## 8. Events & dispatch

Core is the only event emitter. Events are `<kind>:<transition>` with one
envelope:

```yaml
event: gate:evaluated
subject: gate:G2_SCOPE          # component address
instance: STORY-014             # which run/story/artifact
actor: ada                      # who drove the transition
outcome: {decision: pass, evidence: "…"}
ts: 2026-07-05T19:20:00Z
```

**The v1 event set (closed, small — this is the whole injection surface):**

| Event | Fired by | Typical subscriber |
|---|---|---|
| `phase:entered` / `phase:exited` | route / gate-check | sync bridges, telemetry |
| `gate:evaluated` | gate-check | status mirrors, audit trails |
| `artifact:written` | artifact_guard (PostToolUse) | `validate` on own types, `enqueue` |
| `packet:built` | Ada building an assignment | `annotate` (attach evidence/decorations) |
| `result:returned` | worker result ingestion | `enqueue`, `propose` |
| `story:status-changed` | ledger write (via Ada) | sync bridges |
| `scan:completed` · `extension:enabled/disabled` | extensions.py | extensions reacting to their own lifecycle |

**Emission (v2, implemented — STORY-017).** `scripts/events.py` carries the
envelope: `emit(event, subject, instance, actor, outcome)` (CLI `events.py emit
…`) appends one `{event, subject, instance, actor, outcome, ts}` line and
rejects any `<core-kind>:<transition>` outside the closed set above — so growing
the core event set is a code change to `events.py`, never config or a stray
emit. It shares the append-only `events.jsonl` with the v1 telemetry lines (told
apart by the `:` in `event`), so `adaptation.py` and the artifact hook's floor
are unchanged. Emission is **never load-bearing**: a failed emit logs and the
transition it records still stands. Emitters: `scan:completed` and
`extension:enabled`/`disabled` fire mechanically from `extensions.py` (each
persisted scan / enable / disable); `gate:evaluated` (gate-check),
`phase:entered`/`exited` (route, gate-check), `story:status-changed`
(update-status), `packet:built`/`result:returned` (Ada, per
`references/agents.md`) are instructed in the owning procedures;
`artifact:written` stays with the PostToolUse hook. Every OTHER emitted event
fans out to subscribers through the SAME dispatcher from `events.emit`
(STORY-018) — see *Dispatch* below.

**Hook verbs (closed set):**

| Verb | May do | Polarity |
|---|---|---|
| `validate` | run a declared validator on the subscriber's **own** artifact types | fail-**closed** (the one blocking verb, own namespace only) |
| `enqueue` | append to the subscriber's own outbox (`.fab7/sdlc/x/<ext>/outbox/`) | fail-open |
| `annotate` | attach origin-tagged evidence to the packet/record being built — additive only | fail-open |
| `propose` | write a proposal artifact routed through Ada as new work — never a direct state write | fail-open |

No `pre:` interception: the only pre-action seam is `validate`, constrained
to the subscriber's own namespace. Everything else observes. Hooks can never
block or alter a core outcome — the only way to *influence* an outcome is a
decoration (§6), which is composed, ordered, and algebra-bound. Network calls
happen only in extension *commands*, never in hook execution.

**Dispatch: single core dispatcher (decided, implemented — STORY-018).** The
user's settings files carry only core's two hook entries, ever. The artifact
hook (`hooks/artifact_guard.py`) exposes the matching/execution core as
`dispatch(events, match, proj_root, …)`: the PostToolUse path calls it for
`artifact:written` (+ `story:status-changed`) on a write, and `events.emit`
calls the SAME function for every other core event. Matching hook records run
**in extension-name order, time-bounded per subscriber (`budget_ms`), fail-open**
(`validate`, own artifact type only, is the declared exception). The reserved
verbs `annotate`/`propose` are observed-not-executed (their execution lands with
the first bridge extension). Emission is fail-open at the call site too — a
broken or absent dispatcher can never fail the transition it records. One process
per edit regardless of extension count, one place to reason about ordering and
budgets, and enabling an extension never touches settings files again. Every
hook run appends a telemetry line to `events.jsonl`.

Growing the event set is a core change (versioned; see `docs/extensions.md`
§10 open question 6 — validate sufficiency with the first bridge extension
before freezing).

## 9. Enforcement hooks (OS level)

Two guards, installed natively into whichever tools the user picked
(`manage_hooks.py` wires them into Claude Code's `settings.local.json`,
Codex's `hooks.json`, Cursor's `hooks.json`), both tagged for clean removal:

- **`hooks/scope_guard.py` (PreToolUse).** Turns bounded write scopes from an
  honor-system instruction into a mechanical guarantee: any Edit/Write is
  checked against the union of write scopes of the stories currently
  `in-progress` in the nearest `status.yaml`; outside the union → blocked.
- **`hooks/artifact_guard.py` (PostToolUse).** After any write under
  `.fab7/sdlc/`, runs the deterministic field validator on the artifact and
  surfaces missing fields back to the agent immediately — a gate fires
  whether or not the model remembered to run the check — and appends the
  harness-guaranteed telemetry floor. In v2 it doubles as the event
  dispatcher (§8).

These two are core-only forever. Extensions never install OS-level hooks;
they get the semantic bus instead — that asymmetry is what keeps "an
extension can react to anything" from becoming "an extension can intercept
anything".

## 10. Generation & adapters

`gen.py` treats `agents/subagents.yaml` as the single source of truth and
emits two distinct kinds of output:

- **Committed, drift-checked doc tables** — the persona/command tables in
  `references/*.md`, rewritten between `<!-- gen:begin/end -->` markers;
  `gen.py --check` fails CI when the registry and the docs disagree.
- **Generated per-install adapters** — native subagents, slash commands, and
  hook wiring for each ecosystem (`.claude/`, `.codex/`, `.cursor/`), plus
  the local extensions index (`.fab7/sdlc/extensions-index.md`). These are
  local state, never committed to core; extension contributions are tagged
  `_fab7_sdlc_ext: <name>` so disable/uninstall prunes exactly them, and
  regeneration is idempotent (orphan GC prunes surfaces whose source is
  gone).

The same one-source rule powers enforcement: `validate_artifacts.py` reads
required-field contracts from the registry, so the docs, the adapters, and
the gate checks can never drift from each other — they are all projections of
one file.

## 11. The extension surface, from core's side

Core's entire knowledge of extensions is: scan three roots for manifests,
validate each against the points registry and trust ladder, compose
decorations per target, generate tagged adapters, answer resolver queries,
emit events, dispatch subscriptions. Adding, renaming, or removing an
extension changes **zero committed core files** — that is the sealed-core
invariant, and `tests/test_sealed_core.py` enforces it in CI (no bundled
extension name may appear on any core surface; the capability wiring must
stay reachable via slot resolution).

Everything extension-side — manifest shape, scan roots and precedence,
naming/aliases, path rules, setup/teardown, trust tiers, versioning, the
developer contract, conformance, and the scaffold — lives in
[`docs/extensions.md`](extensions.md):

| Topic | There |
|---|---|
| Layout & scan roots | §2 |
| Manifest + sugar → decoration/hook records | §3 |
| Naming, aliases, path rules | §4 |
| Contribution points (author's view) | §5 |
| Scan → enable pipeline | §6 |
| Trust model | §7 |
| Versioning | §8 |
| Reference extensions & roadmap | §9 |
| Developer contract, conformance, scaffold | §12 |
