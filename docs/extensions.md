# fab7-sdlc Extension System — design

Status: **mechanism v1 shipped** (scanner/resolver, capability slots, gate
strengthening, materialized aliases, generated index, setup/teardown —
`scripts/extensions.py`) · **component model v2 shipped** (epics M1–M6:
sockets, events, socket-fill, one-idiom, devkit, hardening). Deferred by
design: `annotate`/`propose` verb *execution* and the event-set freeze (both
land with the first bridge, `plan-sync`), new personas (v2-open). · Owner: brian
Companion doc: [`docs/architecture.md`](architecture.md) — **core** in depth:
the component model, decoration algebra, points registry, component catalog,
events, and enforcement hooks. This doc describes the **extension system**
itself: what an extension is, its manifest, layout, naming, lifecycle, trust,
and how to build one.
Open edges are marked **[OPEN]** with the current lean. The reference
extensions (`code-graph`, `skills-discover`) are the acceptance test for this
design; v2 normalizes what they proved into one primitive.

Decided (brian, 2026-07-04): §4.3 aliases kept, conflicts handled by
**materialized grants** · §5.5 events via the **single core dispatcher** ·
§2 bundled root = **copy-with-skill**, made safe by the path rules in §4.5.
Decided (brian, 2026-07-05): §4.1 built-in extension names follow
**`{noun}-{verb}`** — `skills-discover`, `plan-sync`, `ui-mock`.
Decided (brian, 2026-07-05): **sealed core** — core carries only the ability
to load/enable/disable extensions; core text/config/tasks never name a
specific extension; extensions write only their own folders and core loads
them at scan time (§1 corollary 3, §5.4, §5.6).
Direction (brian, 2026-07-05): **v2 component model** — decoration is the one
generic primitive (any core component can be decorated at a declared socket)
and hooks are the one injection surface (bounded reactions to lifecycle
events); every existing contribution point normalizes onto these two. The
model itself (component contract, algebra, points registry, catalog, events)
is core architecture — `docs/architecture.md` §6–§8; this doc keeps the
extension-side view (§5.0, §12).
Decided (brian, 2026-07-06): the §5.6 evidence slot `risk.fan_in` is renamed
**`blast-radius`** — a hard rename, no legacy alias (pre-1.0; the only shipping
manifest is bundled and version-locked), closing FOLLOWUP-EXT-6. The
`extensions.py points` registry now freezes the slot vocabulary as public API,
so the neutral name is the one that ships (`scanner reports an unknown legacy
key clearly`).
Decided (brian, 2026-07-07): **straight to v2, no backward compatibility** — the
v1 per-capability query CLI forms (slot resolution + the strengthening/evidence
listers) are REMOVED, not kept as aliases; the one generic query
`decorations --target <kind>:<id>` (§5.6) is the whole public query surface. No
deprecation shim, warning, or grace path. Manifest sugar keys
(`contributes.*`/`provides`/`strengthens:`) are the authoring API and are
untouched — the removal is of query spellings, never a capability (STORY-027).
Decided (brian, 2026-07-07): **conformance L4 (evals) is mandatory for the
bundled root** — the retrofit added real hermetic `evals/` to both bundled
extensions and the CI `conform` step is blocking; third-party stays
optional-but-expected (§12; STORY-024/STORY-026).

---

## 1. Principle: microkernel

Core ships **only the constitution and the composition mechanism**:

- **Constitution** — lifecycle + personas, gate ladder, artifacts + validator,
  enforcement hooks, memory tiers, telemetry, trust gates, retro enforcement,
  and the decoration algebra in §5.0.
- **Mechanism** — the extension scanner/loader, manifest contract, adapter
  overlay (`gen.py`), the trust ladder, and the points registry + event
  dispatcher.

Everything else — including our own code graph and the find-skills binding — is
**userland**: an extension living in `ext/`. The discipline is borrowed from VS
Code's built-in extensions (git, markdown ship in-repo but pass through the
public extension API): if `code-graph` must use the same contribution points a
third party would, core can never grow private shortcuts, and the mechanism
stays honest.

Four corollaries:

- **Zero-dep core.** Core runs on Python stdlib (+ optional PyYAML). Anything
  needing a third-party tool (`codegraph`, `npx skills`, `gh`, Stitch) is an
  extension by definition.
- **Extensions add, never subtract.** An extension may strengthen a gate, add a
  command, contribute evidence. It can never waive a gate, write the ledger
  directly, or weaken any core invariant.
- **Sealed core.** Core knows the *mechanism* (scan, trust, enable/disable,
  overlay, capability slots), never a *member*: no core file — task, reference,
  config, installer, persona — names a specific extension, bundled or not.
  Core tasks address capabilities generically (e.g. "the enabled discovery
  provider", "enabled extensions' `strengthens` checks for this gate"),
  resolved at scan time from manifests. Extensions write only their own
  folders (`ext/<name>/`, state under `x/<name>/`); anything core must load
  about them is derived from manifests, never committed into core.
- **Influence is decoration; reaction is a hook.** Anything that affects an
  *outcome* (a gate decision, a risk score, a checklist, what a persona can
  do) must be a scan-time-composed **decoration** obeying the algebra (§5.0).
  Anything that *reacts* to an outcome (mirroring, syncing, enqueueing,
  proposing follow-up work) must be a run-time **hook** (§5.5), which can
  never change the outcome it observed. There is no third category, so there
  is no gray zone for an extension to exploit.

## 2. Layout

### In the repo (monorepo: kernel + bundled userland)

```text
fab7-sdlc/
  SKILL.md  agents/  tasks/  references/  scripts/  hooks/  config/   # kernel only
  ext/                          # bundled extensions — userland, same repo
    code-graph/
      extension.yaml            # manifest = registration (its presence IS discovery)
      tasks/  scripts/  config/ # fully self-contained
      skill/                    # optional agent-facing knowledge (see §5.4)
      tests/  evals/            # every extension carries its own
    skills-discover/                    # binds the find-skills algorithm
      extension.yaml  ...
```

### Installed — three scan roots

| Root | Who puts things there | Default enablement |
|---|---|---|
| `<skill>/ext/` (bundled) | ships with the skill, upgrades with it | **enabled** — same trust boundary as core: you trusted this exact tree at install |
| `~/.fab7/sdlc/ext/` (user) | Scout's discover→trust→install pipeline | enabled — presence implies a recorded human trust decision at install time |
| `<project>/.fab7/sdlc/ext/` (project) | vendored into a repo | **never auto-enabled** — see §7 |

**Precedence for a same-named extension: project > user > bundled.** Nearer
wins, which gives pinning/patching for free (a project can vendor a fixed
`code-graph` that shadows the bundled one).

**Decided: copy-with-skill** (`<skill>/ext/` is a scan root). Bundled
extensions upgrade atomically with the skill and `--uninstall` removes them
with the skill dir; the multi-root scan must exist anyway for project
vendoring. Copying is safe for extensions that reference their own files
*because of* the path rules in §4.5 — an extension that follows them cannot
break when its folder is copied, upgraded, or relocated.

## 3. Manifest (`extension.yaml`)

```yaml
name: code-graph                 # id; kebab-case; see naming rules §4.1
version: 0.1.0
description: "Cross-repo code graph: blast-radius scopes, /fab7-sdlc:explore"
requires_core: ">=0.1"           # semver range against core VERSION
requires_tools:                  # external binaries; checked at setup, never auto-installed
  - {bin: codegraph, install_url: "https://github.com/colbymchenry/codegraph", optional: true}
                                 # optional `contributions: [<target>...]` scopes a missing binary to
                                 # only those decoration targets (§7 per-contribution degradation);
                                 # omit it and a missing binary degrades the WHOLE extension (default)
trust_tier: 2                    # 0 knowledge · 1 commands · 2 setup/hooks/events (§7)
source: "fab7hq/code-graph@<sha>"   # provenance; third-party MUST pin a sha

provides: []                     # §5.6 capability slots this ext fills (e.g. [discovery-provider]);
                                 # core prose names the slot, resolves the member at scan time

setup:                           # §5.1 — runs at enable, not at core install
  questions:
    - {id: engine, prompt: "Code graph engine?", options: [codegraph, scan, none], default: scan}
  run:      ["python3 {ext}/scripts/setup.py --engine {engine}"]
  teardown: ["python3 {ext}/scripts/setup.py --remove"]

contributes:                     # §5 — every contribution point is declarative
  commands:
    - {persona: capability_scout, command: explore,  task: tasks/explore.md,  alias: flat}
    - {persona: capability_scout, command: map-code, task: tasks/map-code.md, alias: flat}
  agents: []                     # new personas (namespaced; §4.2)
  skill: skill/                  # agent-facing knowledge dir (§5.4)
  hooks: []                      # event subscriptions (§5.5; tier 2 only)
  strengthens:
    - {gate: G2_SCOPE, evidence: "blast-radius disjointness",
       check: "python3 {ext}/scripts/graph.py disjoint --a {a} --b {b}"}
    - {input: blast-radius, command: "python3 {ext}/scripts/graph.py blast-radius {paths}"}
  artifacts:
    - {path: ".fab7/sdlc/x/code-graph/seams.yaml", type: "code-graph:seams",
       validator: "{ext}/scripts/validate_seams.py"}
  checklists: []                 # may ADD items to existing checklists, never remove (§5.8)
  templates: []                  # register OWN namespaced templates <ext>:<name> (§5.8);
                                 # {name: <ext>:<leaf>, file: skill/<name>.md} — never a core-block name
  risk_rules: []                 # raise-only rubric rules (§5.8); {name, paths|keywords} —
                                 # a match marks work high-risk, never lowers rigor
```

Validated by `validate_artifacts.py --type extension` (field contract + tier
coupling: `trust_tier >= 1` requires recorded trust for non-bundled roots;
unknown contribution keys are an error, not ignored — forward-compat happens via
`requires_core`).

### 3.1 v2: the manifest keys are sugar over two records

The ergonomic keys above stay (they read well, and the two shipped manifests
keep working unchanged). Internally, v2 **normalizes every key** into exactly
two record shapes — the whole extension API an author needs to understand:

```yaml
# Decoration record — definition plane (§5.0): composes into a resolved definition
- target: gate:G2_SCOPE            # must exist in `extensions.py points` (§5.0)
  mode: strengthen                 # must be a mode that target's socket accepts
  payload: {check: "python3 {ext}/scripts/graph.py disjoint --a {a} --b {b}",
            evidence: "blast-radius disjointness"}
  # inherited from the points registry, never author-writable:
  #   exclusivity: additive · polarity: fail-closed · min_tier: 1

# Hook record — instance plane (§5.5): reacts to a lifecycle transition
- on: artifact:written
  filter: {type: "code-graph:seams"}
  verb: validate                   # validate | enqueue | annotate | propose
  run: "python3 {ext}/scripts/validate_seams.py {path}"
  budget_ms: 2000
```

Normalization map (today's key → decoration record):

| Manifest key | Normalizes to |
|---|---|
| `contributes.commands` | `target: persona:<key>` · `mode: add-command` |
| `provides: [<slot>]` | `target: slot:<name>` · `mode: fill` |
| `strengthens: {gate}` | `target: gate:<id>` · `mode: strengthen` |
| `strengthens: {input}` | `target: evidence:<name>` · `mode: provide` |
| `contributes.artifacts` | `target: artifact:<ext>:<type>` · `mode: register-type` |
| `contributes.checklists` | `target: checklist:<name>` · `mode: append-items` |
| `contributes.templates` | `target: template:<ext>:<name>` · `mode: register` |
| `contributes.risk_rules` | `target: config:risk-rubric` · `mode: contribute-rule` |
| `contributes.skill` | `target: persona:*` · `mode: add-knowledge` |
| `contributes.hooks` | hook records, verbatim |

Every `target`+`mode` pair is checked against the points registry at manifest
validation, so an illegal decoration fails **at enable time** with a line like
`gate:G4_REVIEW does not accept mode 'fill'` — an author never learns the
rules by breaking a run.

## 4. Namespaces & the naming resolver

The central edge. Every name an extension can introduce gets a deterministic,
collision-proof resolution rule.

### 4.1 Extension ids

Kebab-case `[a-z][a-z0-9-]*`, unique per scan (precedence resolves same-name
across roots). Reserved: `core`, `fab7`, `fab7-sdlc`, and every core persona
`role_key`.

**Built-in (bundled) extensions additionally follow `{noun}-{verb}`** — the
name reads as "*verb* the *noun*": `code-graph` (graph the code),
`skills-discover` (discover the skills), `plan-sync` (sync the plan),
`ui-mock` (mock the UI). The noun is the **fab7 domain object** the extension
acts on, never the external tool it binds (`github-sync` → `plan-sync`;
Stitch → `ui-mock`) — tools are implementation detail and get swapped;
the domain object is the stable identity. Kebab-case is the mechanical
charset (this regex flows into skill dir names `fab7-sdlc-x-<ext>` and state
dirs `x/<ext>/`); the noun-verb order is the convention. Third-party
extensions are not bound by it.

### 4.2 Canonical names — one table

| Thing | Canonical form | Example |
|---|---|---|
| Component address (decoration target) | `<kind>:<id>` (core kinds: `docs/architecture.md` §7) | `persona:quinn`, `gate:G2_SCOPE` |
| Command (canonical) | `<ext>:<command>` | `code-graph:explore` |
| Command (flat alias) | `<command>` if unclaimed | `/fab7-sdlc:explore` |
| New persona/subagent | `fab7-sdlc-<ext>-<persona>` | `fab7-sdlc-plan-sync-liaison` |
| Task reference | `ext:<ext>/tasks/<file>` | `ext:code-graph/tasks/explore.md` |
| Artifact type | `<ext>:<type>` | `code-graph:seams` |
| Project artifact dir | `.fab7/sdlc/x/<ext>/` | `.fab7/sdlc/x/code-graph/` |
| Global state dir | `~/.fab7/sdlc/x/<ext>/` | `~/.fab7/sdlc/x/code-graph/graph/` |
| Event names | `<ext>:<event>` | `plan-sync:outbox_flushed` |
| Env vars | `FAB7_SDLC_EXT_<NAME>_*` | `FAB7_SDLC_EXT_CODE_GRAPH_ENGINE` |
| Hook/adapter tags | `_fab7_sdlc_ext: <ext>` | pruning marker in settings/hooks files |

Core names never carry a prefix; anything with `x/`, `ext:`, or an `<ext>:`
prefix is userland. You can tell what owns a file from its path alone. A
decoration target that starts with `<ext>:` is **denied at validation** —
extensions never decorate other extensions (v1; §10.3).

### 4.3 Command alias policy — materialized grants (decided)

The **canonical namespaced form always exists**: `/fab7-sdlc:code-graph:explore`
(Claude), `fab7-sdlc-code-graph-explore` (Cursor/Codex flat filenames). `alias:
flat` *requests* the short form (`/fab7-sdlc:explore`). Conflicts between extensions
are handled by making every grant **explicit, written config** — never implicit
ordering:

1. **Core owns its names outright.** An extension can never take or shadow a
   core command. Collision with core → alias denied, always.
2. **Uncontested request → grant, materialized.** If exactly one enabled
   extension requests an alias, the scan grants it by *writing* the assignment
   into `.fab7/sdlc/extensions.yaml`:
   ```yaml
   aliases:
     explore: code-graph        # materialized at first grant — visible, editable
   ```
   From that moment the alias is ordinary explicit config, not scan-order luck.
3. **Contested request → nobody wins implicitly.** If two enabled extensions
   request the same alias (`sync` from both `github-sync` and `gitlab-sync`),
   *neither* gets it; both keep canonical forms, and the scan report says:
   `alias 'sync' contested (github-sync, gitlab-sync) — assign it in
   .fab7/sdlc/extensions.yaml aliases:`. A human writes the winner.
4. **Grants are sticky.** Because grants live in config, enabling a new
   extension later can never silently steal an alias already granted — the
   newcomer's request is denied with a report line (muscle memory and docs
   stay valid). Reassignment is always a deliberate config edit.
5. Aliases are metadata only: task files, telemetry, and logs always use the
   canonical name, so a reassigned alias never makes history ambiguous.

This keeps the developer-friendly short names while making every conflict a
visible, human-resolved, durable decision — the same pattern as gate waivers.
It is also the general rule for **every exclusive socket** (§5.0): capability
slots and single-arity evidence slots contest and materialize the same way.

### 4.4 Resolver contract (what core implements)

A single `resolve(kind, name) -> path | definition` used by gen.py, the artifact
hook, gate-check, and the lazy-load convention. Resolution order: exact core
match → enabled extensions by precedence. The resolver is also the *only* place
that reads the scan result, so enable/disable is one state change, everywhere.
The `resolve command|artifact-type` CLI stays (command/artifact-type lookup); the
generic query `extensions.py decorations --target <kind>:<id>` (§5.6) is the whole
per-capability surface. The v1 per-capability query subcommands it superseded were
**removed** in v2 (STORY-027) — see the 2026-07-07 Decided line; no alias remains.

### 4.5 Path rules — why copying an extension can't break it

The question copy-with-skill raises: if an extension's tasks/skill reference its
own scripts *relative to its own folder*, does the copy break them? **No —
provided these three rules hold** (the loader enforces them, and a scan-time
lint flags violations):

1. **Self-references only via `{ext}`, expanded to an absolute path at gen
   time.** An extension task never writes `python3 scripts/graph.py` (relative
   to cwd — broken); it writes `python3 {ext}/scripts/graph.py`, and the scan
   expands `{ext}` to the winning root's absolute folder in every generated
   surface (adapters, commands, strengthens checks, dispatcher entries,
   extensions index). This is the same trick the hook installer already uses —
   settings entries carry absolute paths stamped at install.
2. **The extension folder is read-only code at runtime.** State never lives in
   the ext dir — it goes to `.fab7/sdlc/x/<ext>/` (project state) or
   `~/.fab7/sdlc/x/<ext>/` (global state) per the §4.2 table. Rationale: upgrades
   replace the folder wholesale (state written there would be lost), and the
   same extension may be shadowed by a different root tomorrow (state must
   survive the switch).
3. **Regeneration is idempotent and re-run on scan.** Upgrade, relocation of
   the skill dir, or a precedence flip (project copy shadowing bundled) just
   re-expands `{ext}` on the next scan; orphan GC prunes surfaces pointing at
   a root that no longer exists.

Corollary: an extension author's contract is exactly two sentences — *reference
your own files through `{ext}`; write state only under your `x/` dirs.* The
scan-time lint rejects task files with bare relative `scripts/` references, so
violations fail at enable time, not at 2 a.m. in a user's project. v2 adds the
third sentence: *decorations may add rigor and capability, never remove
either* (§5.0).

## 5. Contribution points = sockets on components

### 5.0 Sockets & the decoration algebra (defined in core architecture)

Every contribution point in §5.1–§5.8 is a **socket on a core component**.
The model behind that sentence — the component contract, the definition/
instance planes, the generic component lifecycle, the six-rule **decoration
algebra**, the **points registry** (`extensions.py points`), and the full
component catalog — is core architecture and lives in
[`docs/architecture.md`](architecture.md) §6–§7. What an author must hold in
their head is short:

- **Targets are component addresses** (`persona:quinn`, `gate:G2_SCOPE`,
  `slot:discovery-provider`); the points registry declares which modes each
  target accepts, its exclusivity, failure polarity, and minimum trust tier.
  Manifest validation checks every decoration against it (§3.1), so an
  illegal decoration fails at enable time, not mid-run.
- **Decorations influence outcomes; hooks react to them** (§5.5) — and only
  decorations can influence: additive, monotone in rigor (pass → blocked but
  never blocked → pass), evidence-not-instructions, composed in
  extension-name order, exclusive targets contested-to-nobody (§4.3).
- **Polarity:** evidence providers fail open (core degrades to its floor);
  strengthening checks fail closed (a crash blocks — silence never looks
  like a pass).

### 5.1 Setup / teardown

Runs when an extension is **enabled** (not at core install). Setup may ask its
own questions (this is where "Code graph engine?" moves — core's installer drops
to three questions: targets, scope, hooks). Teardown must reverse everything
setup did; `--uninstall` of core runs teardown for every enabled extension
first. Setup is tier-2 (arbitrary code) → trust rules in §7 apply. Setup is
not a decoration — it is a transition of the extension's *own* lifecycle
(the `extension:*` lifecycle, `docs/architecture.md` §7).

### 5.2 Commands on existing personas

Manifest maps `persona → command → task file`; normalizes to
`{target: persona:<key>, mode: add-command}` (additive, T1). gen.py's overlay
emits them into every ecosystem's native adapter (Claude subagents/commands,
Codex TOML + global prompts, Cursor md/commands) tagged `_fab7_sdlc_ext: <ext>`
so disable prunes exactly these entries. The task file follows the same
contract as core tasks (Purpose/Inputs/Procedure/HALT/Output).

### 5.3 New personas

Allowed but namespaced (`fab7-sdlc-<ext>-<name>`) and listed separately in the
generated roles table. **[OPEN]** whether v1 allows this at all — lean: defer
to v2; both reference extensions attach to Scout/Ada, and new-persona UX
(does Ada route to it? does it join review?) needs its own design pass.

### 5.4 Knowledge decorations (extension skills & the runtime path)

The edge: how does an extension's *knowledge* reach the agent without bloating
core's SKILL.md? v2 names this the **`add-knowledge` socket** on `persona:*`
and `phase:*` targets — one socket, two sources:

- **Manifest-sourced (static).** An extension may ship a `skill/` dir. At
  enable, it installs as a **separate, namespaced skill** per ecosystem — e.g.
  `.claude/skills/fab7-sdlc-x-code-graph/` (own SKILL.md, own frontmatter
  description so the runtime triggers it natively). Uninstall/disable removes
  it. Core SKILL.md is never edited.
- **Runtime-sourced (human-gated).** Scout's discover → rank → trust →
  decorate pipeline acquires external skills mid-project. It is the same
  decoration, entered through the `G_SKILLS_TRUST` gate instead of a manifest:
  the skills manifest's `decorates:` values **are** component addresses
  (`persona:<role_key>` from `agents/subagents.yaml`, optionally `phase:<name>`),
  so both sources share one target vocabulary and one trust ladder (§7 tier 0).
  `validate_artifacts.py --type skills-manifest` checks each `decorates` address
  against the points registry (unknown role key / phase, or a legacy
  display-name value, fails with the correct address form). Shipped in
  STORY-023.

Additionally, gen.py maintains one marker-guarded **extensions index** — one
line per enabled extension (name, commands, one-line usage). Ada loads it at
`G0_PRECHECK`, so routing knows an extension's commands exist without any core
prose changing. **Location (sealed-core rule): generated local state**
(`.fab7/sdlc/extensions-index.md`, written at scan/enable alongside
`extensions.yaml`), NOT a committed core file — a committed
`references/extensions-index.md` made core churn with every bundled
extension and is removed.

**Context budget (enforced, STORY-028).** Each enabled extension adds a skill
description + one index line to what the agent may load. The lean is now the
mechanism:

- **Hard-capped index line.** No roster row exceeds `INDEX_LINE_CAP`
  (`scripts/extensions.py`, one declared constant tied to this section — 120
  today). Truncation happens at generation: an over-long purpose is cut with an
  ellipsis, but the extension's name and canonical invocation always survive, so
  the roster stays routable and no consumer re-truncates. The total roster
  budget is derived, not a second knob: rows × cap.
- **Lazy skill knowledge.** An extension's `skill/` loads only when its native
  trigger fires (§5.4 above) — it is never resident in core's SKILL.md.
- **Degradation is an eval, not folklore.** `evals/` case 14 generates a fat
  roster (N = 24) and the `index_budget` check asserts every line is within cap
  and every extension stays distinguishable (unique name + surviving
  invocation) — the deterministic property routing depends on. It runs in
  `run_evals.py --mode static`, so a cap or truncation regression fails CI.

### 5.5 Events & hooks (the instance plane)

Run-time injection, generalized. The OS-level guard hooks (`scope_guard`,
`artifact_guard`) stay core-only forever — extensions never touch the user's
settings files. What extensions get instead is the **semantic layer**: core
emits a small closed set of lifecycle events, and extensions subscribe with a
small closed set of verbs. Declarative subscriptions only — **no arbitrary
code in the write path**; network calls happen only in the extension's
*commands* (e.g. `/fab7-sdlc:plan-sync:flush`), never inside hook execution.

**What an author subscribes to.** The event grammar, envelope, and the
closed v1 event set (`phase:entered/exited`, `gate:evaluated`,
`artifact:written`, `packet:built`, `result:returned`,
`story:status-changed`, `scan:completed`, `extension:enabled/disabled`) are
core architecture — [`docs/architecture.md`](architecture.md) §8. A
subscription is a hook record (§3.1): an event, an optional filter, one of
the four verbs, and a `budget_ms`.

**Hook verbs (closed set):** `validate` (a declared validator on the
extension's **own** artifact types — the one fail-**closed**, blocking verb,
own namespace only) · `enqueue` (append to the extension's own outbox,
`.fab7/sdlc/x/<ext>/outbox/`) · `annotate` (attach origin-tagged evidence to
the packet/record being built — additive only) · `propose` (write a proposal
artifact routed through Ada as new work — never a direct state write). All
but `validate` are fail-open.

No `pre:` interception in v1: the only pre-action seam is `validate`, and it
is constrained to the extension's own namespace. Everything else observes.
Hooks can never block or alter a core outcome — the only way to *influence*
an outcome is a decoration (§1 corollary 4).

**Dispatch (decided, implemented — STORY-018): single core dispatcher.** The
settings files carry only core's two hook entries, ever; the artifact hook
carries the one dispatcher and exposes it (`dispatch(events, match, proj_root,
…)`) so the SAME matching/execution serves the whole event set — the PostToolUse
path fans out `artifact:written` on a write, and `events.emit` fans out every
other core event (`gate:evaluated`, `story:status-changed`, `phase:*`, …). A
record's optional `filter` matches the envelope's `type`/`subject`/`instance`;
a filterless record matches every instance of its `on` event. Matching records
execute **in extension-name order, time-bounded per extension (`budget_ms`),
fail-open** (a broken subscriber logs a telemetry event and never blocks the
transition; `validate` — own artifact type only — is the declared exception; the
reserved `annotate`/`propose` are observed-not-executed until the first bridge
extension). Emission is fail-open at the call site too — a broken/absent
dispatcher never fails the transition it records. One process per edit regardless
of extension count, one place to reason about ordering and budgets, and enabling
an extension never touches the user's settings files again. Every hook run
appends a telemetry line.

### 5.6 Gate strengthening, evidence slots & capability slots

`strengthens` entries attach extra deterministic checks to existing gates
(`G2_SCOPE` blast-radius disjointness) or fill core's optional evidence slots
(`blast-radius`, `lessons.graph_anchor` surfacing). gate-check runs enabled
extensions' checks after core checks via the **strengthening runner**
(`extensions.py run-checks --gate <G> --sub a=… --sub b=…`), in extension-name
order, without a shell, every substitution shlex-quoted. Core — not an agent —
applies the polarity: a strengthening check can turn pass → blocked, never
blocked → pass; a clean non-zero exit is a real collision (blocked, its output
kept as evidence); a **crashing, missing-binary, or timing-out check blocks**
fail-closed (reason recorded — *distinct* from a clean non-zero, so silence
never looks like a pass — the algebra's polarity rule, `docs/architecture.md`
§6); a degraded extension's check is skipped-with-log (§7) and the gate keeps
its core floor. Each executed check appends a telemetry event.
Extensions cannot define new `G*` gates in v1 — an extension that needs its
own quality bar ships a namespaced *advisory* record, not a gate. On a human-
decision gate a `strengthen` decoration may add a blocking pre-check, but no
decoration can resolve the decision itself — that stays a recorded human act.

**Evidence slots** are the named inputs core declares and leaves dormant
(`evidence:blast-radius`, `evidence:lessons.graph_anchor`). Adding a slot is a
core change; filling one is userland (`mode: provide`, fail-open — provider
errors degrade to the dormant path and log; evidence is enrichment, never a
dependency). **Arity is declared per slot** in the points registry:
`blast-radius` is `one` (two competing blast-radius numbers are worse than none —
contested → nobody, like slots); a future many-arity slot composes in
extension-name order. A single-arity slot is an **exclusive socket**, so it
materializes exactly like a flat alias (§4.3): a sole provider is auto-granted
into `.fab7/sdlc/extensions.yaml` under `evidence_grants:` and thereafter sticky;
a contested slot is granted to nobody and surfaced in the scan report
(`evidence slot 'blast-radius' contested (…) — assign it in … evidence_grants:`)
for a human to resolve. `decorations --target evidence:<slot>` returns empty and
exits non-zero while contested. A contested single-arity slot where one contender
is **degraded stays contested** (FOLLOWUP-EXT-11): the contest is computed from
manifest declarations, not live availability, so an outage never silently promotes
the surviving contender — the materialized grant is the only resolution.

**Capability slots (sealed-core resolution).** So a core task can name a
*capability* — "the enabled discovery provider", "the enabled strengthening
checks for this gate" — instead of a member, `extensions.py` answers these
queries from enabled manifests at scan time. Nothing in core hardcodes an
extension name or an `{ext}/...` invocation:

```bash
# v2 — the one generic query for every per-capability lookup:
python3 scripts/extensions.py decorations --target gate:G2_SCOPE --mode strengthen
python3 scripts/extensions.py decorations --target evidence:blast-radius
python3 scripts/extensions.py decorations --target slot:discovery-provider

# RUN a gate's strengthening checks fail-closed (§6 polarity), not just list them:
python3 scripts/extensions.py run-checks --gate G2_SCOPE --sub a=<scopeA> --sub b=<scopeB>
```

The v1 per-capability query subcommands (slot resolution + the strengthening and
evidence listers) were **removed** in v2 — no alias survives (see the 2026-07-07
Decided line). `decorations --target <kind>:<id>` is the whole surface, and the
converged idiom for core task prose is one sentence shape: *"apply the enabled
decorations for `<target>`: `python3 scripts/extensions.py decorations --target
<target>`"*. This is **CI-enforced**: `tests/test_sealed_core.py` fails if a
removed form reappears on any runtime surface (core, `ext/`, `docs/`) — the forms
no longer exist to alias. For an exclusive slot whose consumer must *run* the provider's
commands (e.g. `discovery-provider`), the idiom is two targets: apply the slot
decorations to name the sole filler (empty, or two-plus filling it — contested —
means **no usable provider**, the documented degraded path), then apply that
owner's `add-command` decorations (`decorations --target persona:<key> --mode
add-command --ext <owner>`) for the commands to run.

A slot two enabled extensions both fill is **contested** and granted to
nobody — same rule as a contested alias (§4.3) — and surfaced in the scan report;
a human resolves it by disabling all but one provider or writing the grant.
An *empty* slot is a **supported state**: every consumer must document its
degraded path (e.g. discovery falls back to inspection-only). This is the
mechanism the sealed-core rule (§1 corollary 3) rests on: adding, renaming, or
removing an extension changes zero committed core files because core resolves
members by slot, not by name.

### 5.7 Artifact types & validators

Extensions register `path pattern → type → validator`
(`mode: register-type`, namespaced `<ext>:<type>`, instances only under
`.fab7/sdlc/x/<ext>/`). The artifact hook and `validate_artifacts.py` consult
the resolver for non-core paths (everything under `.fab7/sdlc/x/<ext>/` routes
to that extension's validators). Core types remain core-owned; an extension
cannot re-validate `status.yaml`.

### 5.8 Checklist items, templates & config rules

- **Checklists** — `mode: append-items` (additive, T0). `tasks/execute-checklist`
  resolves the enabled items for the named checklist
  (`extensions.py decorations --target checklist:<name> --mode append-items`) and
  appends them **after** all core items, in extension-name order. Every appended
  item is provenance-tagged `[from <ext>]` in the resolved checklist and in its
  execution record, so a reviewer always sees which rigor came from where; a
  failed appended item blocks the gate exactly like a core one (monotone — items
  only tighten). Removal or reordering of core items: never. The `items` payload
  is statically validated (`extensions.py` `check_manifest`): a **non-empty list**
  of strings, or `{item, evidence}` mappings — an empty or malformed list fails
  `--type extension`, so a checklist contribution that adds no rigor is a manifest
  error, not a silent no-op. A **degraded** extension's checklist items are still
  appended: a checklist item is knowledge, not execution, so `append-items` never
  goes dormant (unlike `strengthen`/`fill`/`provide`, §7).
- **Templates** — `contributes.templates` is a list of `{name, file}` where
  `name` is the namespaced id `<ext>:<leaf>` and `file` ships **under the
  extension's skill dir**. Each normalizes to a `template:<ext>:<name> /
  register` decoration (additive, T1). A reference of the form `<ext>:<name>`
  resolves to the registered file through the same lazy-load convention as core
  templates (`references/commands.md`): `python3 scripts/extensions.py
  decorations --target template:<ext>:<name>` returns the record with `file`
  `{ext}`-expanded to its absolute path. Extensions register their **own
  namespaced templates only** — **no fragment injection into core templates**:
  core templates back core validators and always resolve from
  `references/templates.md` first and only. Manifest validation
  (`extensions.py check_manifest`, run by `--type extension`) rejects, with a
  named reason, a template whose name is bare/unprefixed, whose leaf shadows a
  core template block, or whose `file` escapes the skill dir (templates ship in
  the skill dir; nothing is written to the ext folder at runtime, §4.5 rule 2).
  If an extension needs a field on a core artifact, that is an evidence slot (a
  dormant field core declares), not a template edit.
- **Config** — `contributes.risk_rules` is a list of rubric-shaped rules
  `{name, paths|keywords}`, each normalizing to a `config:risk-rubric /
  contribute-rule` decoration (additive, T1). A rule matches exactly like a core
  rule — any changed path hits a `paths` glob, or the request text hits a
  `keyword` — and a match marks the work **high-risk**. `risk.py assess` merges
  the enabled extensions' rules **after** core rules in extension-name order, and
  a contributed match appears in `matched`/`basis` as `<ext>:<name>`, so the
  ledger's `risk_basis` shows exactly which extension raised the risk. The shape
  is **monotone BY CONSTRUCTION**: a rule carries only `name` + matchers, so it
  can only ADD a high-risk match. Any field that could lower rigor — a gate-set
  override, a ceremony change, a `graph_fan_in_high` threshold, a risk-level
  field — is **rejected at manifest validation** (`extensions.py
  check_manifest`, run by `--type extension`) with a named reason, so
  monotonicity is enforced by the schema, not by reviewer vigilance. A rule from
  a **disabled** extension never loads; from a **degraded** one it still applies
  (static data, no binary to miss). `config:policy` (quality bars, gate
  requirements) has **no sockets** — it is constitution.

## 6. Scan → enable lifecycle

```text
scan (3 roots) → validate manifests (fields + target×mode×tier vs points registry)
  → normalize sugar into decoration/hook records (§3.1)
  → resolve names/aliases (deny-report)
  → enablement policy (§2 table + .fab7/sdlc/extensions.yaml overrides)
  → trust check (tier vs recorded decision, per mode)
  → compose per target (additive: name-order · exclusive: grant/contest §4.3)
  → run setup for newly-enabled
  → gen.py overlay (adapters + extensions index, all tagged)
  → write scan report
```

- Triggered by: core install/upgrade, `/fab7-sdlc:extend` (enable/disable), and a
  cheap staleness check at `G0_PRECHECK`.
- **Self-healing / orphan GC**: a generated contribution whose source extension
  no longer exists (folder deleted without teardown) is pruned on the next scan
  — same philosophy as workspace-symlink pruning. Convention-based systems must
  clean up after convention violations.
- Kill switches: `FAB7_SDLC_EXT=off` (all), `FAB7_SDLC_EXT_DISABLE=<name,name>`.

The run-time counterpart (the dispatch pipeline) lives in §5.5: transition
happens → core does its own work first → emit envelope → dispatcher matches
enabled hook records → run verbs in name order, budgeted → telemetry.

Per-project state — `.fab7/sdlc/extensions.yaml`:

```yaml
version: 1
enabled: []                   # explicit enables (required for project-root exts)
disabled: [code-graph]        # opt-outs of default-enabled bundled/user exts
aliases:                      # materialized flat-alias grants (§4.3), sticky
  explore: code-graph
evidence_grants:              # materialized single-arity evidence grants (§5.6), sticky
  blast-radius: code-graph
config:
  code-graph: {engine: scan}
  plan-sync: {repo: fab7hq/sdlc, project: "Delivery"}
```

`aliases:` and `evidence_grants:` are the two materialized-grant maps: a sole
requester is auto-written here and thereafter sticky (enabling a second provider
later is denied, never steals the grant); a simultaneous contest is left for a
human to resolve by writing the winner. Same exclusive-socket rule, §4.3.

## 7. Trust model

| Tier | May contribute (decoration modes / hooks) | Bar |
|---|---|---|
| 0 | `add-knowledge`, `append-items` | quality bar (existing G_SKILLS_TRUST path) |
| 1 | `add-command`, `strengthen`, `provide`, `fill`, `register-type`, `contribute-rule` | + recorded human sign-off, version pinned |
| 2 | setup/teardown code, hook subscriptions (all verbs) | + explicit sign-off naming the code that runs; sha-pinned |

The tier is declared once per manifest and checked **per mode**: a manifest
whose decorations require a higher tier than it declares fails validation.

Security invariants (non-negotiable):

1. **Project-root extensions never auto-enable.** A cloned repo carrying
   `.fab7/sdlc/ext/evil/` must be inert until a human enables it — otherwise
   opening a repo is drive-by code execution.
2. Bundled extensions inherit the install-time trust of the skill tree itself;
   that is why they may default-enable.
3. No secrets in manifests or artifacts, ever — extensions use pre-authenticated
   CLIs/MCP servers (`gh`, Stitch MCP).
4. Extensions add rigor, never remove it (no gate waivers, no ledger writes;
   all shared-state writes route through Ada like any worker). The decoration
   algebra (§5.0) is the mechanical form of this invariant.

## 8. Versioning & compatibility

- `requires_core` semver range checked at scan; incompatible → disabled with a
  report line, never a crash.
- Third-party manifests must pin `source` to a sha; Scout records it in the
  trust decision. Bundled extensions are version-locked to the skill release.
- Core's contribution-point schema is versioned by core VERSION; unknown keys
  fail validation (see §3) so an extension written for a newer core degrades
  loudly, not silently. The points registry (§5.0) is part of that schema:
  removing a socket or tightening a mode is a breaking core change.

## 9. Reference extensions (the roadmap)

| Extension | Kind(s) | Proves |
|---|---|---|
| `code-graph` (extracted ✅) | setup + commands + strengthens + artifacts | every v1 mechanism; core visibly shrank (installer lost the graph question; Scout lost explore/map-code/discover-seams; `scripts/graph.py` and `config/graph-providers.yaml` moved) |
| `skills-discover` (extracted ✅, binds find-skills) | discovery provider + T0 knowledge | kills core's third-party requirement; bootstraps the marketplace path |
| `plan-sync` (binds GitHub) | events/outbox + commands + checklist item | bridge kind; first consumer of the §5.5 dispatcher (`enqueue`, `annotate`, `propose`); ledger-wins truth model (inbound changes arrive as *proposals* routed through Ada) |
| `ui-mock` (binds Google Stitch) | commands (Uma) + namespaced template | T1 command contribution; mockups land in `.fab7/sdlc/x/ui-mock/` as evidence for the human UX decision |

In v2 vocabulary, the two shipped extensions are the two poles of the
developer template (§12):

| | `skills-discover` (minimal T1 "provider") | `code-graph` (full T2 "citizen") |
|---|---|---|
| Decorations | `slot:discovery-provider ← fill` · `persona:capability_scout ← add-command ×2` · `add-knowledge` | `persona:capability_scout ← add-command ×3` · `gate:G2_SCOPE ← strengthen` · `evidence:blast-radius ← provide` · `register-type code-graph:seams` · `add-knowledge` |
| Hooks | — | `artifact:written[type=code-graph:seams] → validate` |
| Setup | — | questions + run/teardown (T2) |
| Degraded path | inspection-only discovery | path-prefix scope floor, no fan-in evidence |
| Conformance | passes `conform` L0–L4 in CI ✅ | passes `conform` L0–L4 in CI ✅ |

Both poles now pass the full conformance suite (L0–L4, evals included) in CI —
the same bar a third party faces (STORY-026). The devkit's acceptance test is
the product itself: V2 changed wording, not behavior.

What core keeps that looks graph-ish but isn't: the **project registry in
global memory** (`~/.fab7/sdlc/registry.yaml`) — zero-dep memory infrastructure
that a cross-repo extension consumes to build its workspace — and the dormant
evidence slots (`blast-radius`, `graph_anchor`), which stay inert without a
provider.

Likewise what core keeps that looks skills-ish but isn't (**the bootstrap
rule** — the trust machinery that vets extensions cannot itself live in one):
the trust gate (`G_SKILLS_TRUST`), the skills manifest
(`.fab7/sdlc/skills/manifest.yaml`, `--type skills-manifest`), and decoration
attachment to assignment packets. `skills-discover` binds a **discovery
provider**; core keeps the governance — the §7 tier-0 path.

## 10. Open questions

Resolved 2026-07-04 (see the Decided line in the header): bundled root =
copy-with-skill (§2, §4.5) · aliases = materialized grants (§4.3) · event
dispatch = single core dispatcher (§5.5).

Resolved by the v2 component model (leans, this revision):

- **Strengthening failure polarity**: fail-closed — a crashing check blocks
  with stderr as evidence; silence never looks like a pass (the algebra's
  polarity rule, `docs/architecture.md` §6; §5.6).
- **Task sockets**: none in v1 — a task is the unit of procedure integrity;
  extensions influence tasks only through the sockets tasks consume (slots,
  evidence, strengthening, knowledge). Task wrapping is the first v2 candidate
  if real demand shows up (`task:*` in `docs/architecture.md` §7).
- **Core-template fragment injection**: never — extensions register namespaced
  templates instead; a needed field on a core artifact is an evidence slot
  (§5.8).
- **Evidence-slot arity**: declared per slot in the points registry;
  `blast-radius` is single-arity, contested-to-nobody (§5.6).
- **Extensions decorating extensions**: denied at validation in v1 — a target
  with an `<ext>:` prefix is rejected (§4.2); revisit with cross-extension
  dependencies (item 3).

Resolved during the v2 build (dispositions match the ledger):

- **Context budget** (was open item): **resolved — STORY-028 (2026-07-07)**.
  The index line is hard-capped at generation (`INDEX_LINE_CAP`, §5.4) and a
  fat-roster eval (`evals/` case 14, N = 24) measures the deterministic routing
  property: within cap + every extension distinguishable. Measured result: 24
  rows, every line at or under 120 chars, 24/24 distinguishable. **Reopen
  signal:** a realistic roster whose routing quality measurably degrades under
  the cap (a `--mode live` classification miss the static check can't see) —
  that reopens the design question rather than tuning the cap silently.
- **Extension eval/test integration in core CI** (was open item): **resolved —
  the matrix lean shipped**. `conform` runs L0–L4 (evals = L4) per bundled
  extension as a blocking CI step (STORY-024/STORY-026); `ext/*/tests` run in
  the same matrix, not a separate pipeline.
- **Migration visibility** (was open item): **resolved** — both reference
  extensions are bundled + default-enabled, so extraction stays invisible to
  users while still proving the mechanism.
- **Per-contribution `requires_tools` + contested×degraded** (FOLLOWUP-EXT-10 /
  EXT-11): **closed — STORY-027**. `requires_tools[].contributions` scopes
  degradation per target, and a contested single-arity slot with a degraded
  contender stays contested (the contest is computed from declarations, not
  availability; §5.6).
- **Persona-less command target** (FOLLOWUP-EXT-9): **moot** — persona is
  already a required command field, so a persona-less command already fails the
  field contract (STORY-013).

Still open (each names the dependency that unblocks it):

1. **New personas from extensions**: deferred — **v2-open by design** (§5.3).
   Both reference extensions attach to existing personas (Scout/Ada), so no
   bundled consumer forces the new-persona UX yet; unblocks when an extension
   genuinely needs a role core doesn't have.
2. **Cross-extension dependencies** (`plan-sync` reading `code-graph`
   output?): disallowed in v1; **blocked on a real cross-ext demand** — the
   first bridge that needs another extension's output (candidate: `plan-sync`).
3. **Event-set sufficiency**: is the §5.5 v1 event set enough for a real
   bridge? **Blocked on `plan-sync`** — validate before freezing the closed
   set; additions to it are core changes.

## 11. Build order

v1 (shipped):

1. Mechanism: manifest contract (`--type extension`), scanner + resolver,
   enablement policy + `.fab7/sdlc/extensions.yaml`, setup/teardown runner,
   gen.py overlay + extensions index, scan report. ✅
2. Extract **`code-graph`** as the bundled reference extension (no behavior
   change for users; core shrinks). ✅
3. Extract **`skills-discover`** (the find-skills binding). ✅

v2 (the normalization, in order — each step is independently shippable):

4. **Points registry** — `extensions.py points`, generated from existing
   files; pure derivation, zero behavior change, and everything after
   validates against it. ✅ (STORY-011)
5. **Manifest normalization** — compile the sugar keys into decoration/hook
   records; add `decorations --target`; validate every decoration against the
   registry; converge core task prose on the one idiom (§5.6). ✅ (STORY-012
   normalization + `decorations --target`, STORY-013 registry-checked
   validation, STORY-022 the prose sweep). The v1 per-capability query forms
   shipped first as parity aliases, then were **removed outright** — no shim
   (STORY-027, the 2026-07-07 Decided line).
6. **Dispatcher v1** — event envelope + `validate`/`enqueue` verbs inside the
   artifact hook. ✅ (STORY-017 envelope + full v1 emission set, STORY-018
   dispatch-on-emit across the event set); `annotate`/`propose` stay reserved
   and land with the first consumer.
7. **Scout vocabulary unification** — skills-manifest `decorates:` values
   are component addresses (§5.4), validated against the points registry;
   vocabulary change only. ✅ (STORY-023)
8. **Conformance suite** — the §12 L0–L4 lints as one entry point
   (`extensions.py conform`), wired into CI per bundled extension. ✅ (STORY-024)
   Then the **scaffold** — `/fab7-sdlc:extend scaffold <name>` emits a pre-wired
   extension (STORY-025) — and the bundled retrofit to full L0–L4 (STORY-026).

Then the new reference extensions: **`plan-sync`** (first hook consumer, and
the test of open question 6), then **`ui-mock`**.

## 12. Extension developer contract — templates & conformance

### Package layout

```text
ext/<name>/
  extension.yaml      # manifest: identity + decorations + hooks + setup (§3)
  skill/SKILL.md      # agent-facing knowledge; MUST include a "Degraded path" section
  tasks/*.md          # task-contract files for every added command
  scripts/            # {ext}-addressed code; imports no core module
  config/             # provider defaults (env-overridable)
  tests/              # the extension's own tests + a conformance invocation
  evals/              # eval cases (evals.json + golden/<id>/); mandatory for the bundled root (L4)
  README.md           # the human walkthrough (core README never carries it)
```

### The contract (three sentences)

1. Reference your own files through `{ext}` (§4.5).
2. Write state only under `.fab7/sdlc/x/<name>/` / `~/.fab7/sdlc/x/<name>/`.
3. Decorations may add rigor and capability, never remove either (§5.0).

### Conformance suite (shipped by core, run by every extension's CI)

Shipped as **one entry point** (STORY-024): `extensions.py conform <name>`
(or `--path <tree>` for a not-yet-registered folder; `--json` for machine
output). It prints a per-level verdict and exits non-zero iff a **mandatory**
level fails. Static levels (L0–L2) never execute extension code — the manifest
and core's own points registry go in, a verdict comes out. L3/L4 **execute**
extension code, so they are §7 trust-gated: they run for a trusted root
(bundled) or with an explicit `--force` (with the §7 warning); on an untrusted
project-root extension `conform` runs L0–L2 and says why. The behavior levels
run in a **sandbox** — a temp scan root under a temp `FAB7_SDLC_HOME` and temp
project — so the enable→disable round-trip never touches the live project or
user state. `conform` reports; it never mutates the extension or real state.

| Level | Checks |
|---|---|
| **L0 manifest** | `validate_artifacts.py --type extension` passes; `requires_core` satisfiable against core VERSION; sha-pinned source for non-bundled |
| **L1 hygiene** (static) | `{ext}` path lint (no bare relative `scripts/` self-references); state-dir lint (only source tracked in the ext folder; no code writing into it); no core-module imports |
| **L2 algebra** (static) | every decoration's target×mode exists in the points registry; declared `trust_tier` covers every mode used; no `<ext>:`-prefixed targets (reuses the `--type extension` registry check) |
| **L3 behavior** (executes, trust-gated) | skill/SKILL.md has a Degraded path section; the sandboxed enable→disable round-trip leaves no trace (ext folder byte-unchanged, teardown reverses setup); own tests green |
| **L4 evals** (executes) | extension eval cases present and passing (`<ext>/evals/`, run with core's eval harness). **Mandatory for the bundled root** (brian 2026-07-07); informational (expected) for third-party |

### Scaffold ✅ (STORY-025)

`extensions.py scaffold <name> --shape provider|citizen [--dir <parent>]`
(exposed through `/fab7-sdlc:extend scaffold`) emits the layout above pre-wired
to run the conformance suite, in one of two shapes — the poles proven by the
shipped reference extensions (§9):

- **Provider template** (the minimal T1 pole): fills the `discovery-provider`
  capability slot, adds a command or two on Scout, documents the degraded path.
  No setup, no hook code — a morning's work.
- **Citizen template** (the full T2 pole): setup question + reversible teardown,
  gate strengthening, evidence provision, its own artifact type + validator, a
  checklist item, a namespaced template, a raise-only risk rule, and `enqueue` +
  `validate` hook subscriptions with the `.fab7/sdlc/x/<name>/outbox/` bridge
  pattern — **one worked example of every socket class** (slot fill excepted,
  that being the provider pole's signature).

The scaffold uses **only public contribution points** — nothing a third party
could not write (§1 microkernel). It never lands in `ext/` implicitly: the
default target is the current directory, and writing into the skill's `ext/`
needs `--dir <skill>/ext` **explicitly** (bundling is a deliberate act). Ids are
gated up front by the same rules as `--type extension` (kebab-case, reserved
names — core/fab7/fab7-sdlc/persona ids — rejected); a bundled-root scaffold
additionally requires the `{noun}-{verb}` §4.1 form (a warning for third-party).

**Self-acceptance:** a freshly scaffolded extension (either shape) passes
`conform` immediately (`--force` for the untrusted path root) — the FR-15
acceptance test, asserted in `tests/test_scaffold.py`. The same suite keeps two
**backbone fixtures** — a plan-sync-shaped citizen (the enqueue-outbox bridge)
and a ui-mock-shaped provider (`ux_designer` commands + a namespaced template +
artifacts under `x/<name>/`) — that pass conformance L0–L3 out of the box, the
executable spec STORY-006 / STORY-007 start from. A shape gap found later is a
failing fixture test here, not a scaffold rewrite there.

### Retrofit ✅ (STORY-026)

Both bundled reference extensions pass `conform` L0–L4 in CI — the flag
`extensions.py conform` uses is now **blocking**, no longer staged. The retrofit
was behavior-preserving (prose, layout, and new evals only; both extension test
suites and the parity tests are unchanged): `code-graph` and `skills-discover`
each gained a titled **Degraded path** section (L3) and an `evals/` directory
(L4). The evals are real, hermetic captures of the extension's own behavior, not
placeholders:

- **code-graph** — `graph.py disjoint` reports a `COLLISION` between two write
  scopes that share no directory but are linked by an imported symbol (the
  blast-radius reasoning path-prefix disjointness cannot see), and `blast-radius`
  fans out to the importer.
- **skills-discover** — `find_skills.py defaults` binds the find-skills
  marketplace with its quality bar, and the degraded path returns `kept: []`
  when the provider CLI fails — never a silently fabricated candidate.
