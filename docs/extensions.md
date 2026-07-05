# fab7-sdlc Extension System — design

Status: **design draft** (not implemented) · Owner: brian
Open edges are marked **[OPEN]** with the current lean. Nothing here is frozen
until the loader ships; the reference extractions (`code-graph`, `skills-discover`)
are the acceptance test for this design.

Decided (brian, 2026-07-04): §4.3 aliases kept, conflicts handled by
**materialized grants** · §5.5 events via the **single core dispatcher** ·
§2 bundled root = **copy-with-skill**, made safe by the path rules in §4.5.
Decided (brian, 2026-07-05): §4.1 built-in extension names follow
**`{noun}-{verb}`** — `skills-discover`, `plan-sync`, `ui-mock`.
Decided (brian, 2026-07-05): **sealed core** — core carries only the ability
to load/enable/disable extensions; core text/config/tasks never name a
specific extension; extensions write only their own folders and core loads
them at scan time (§1 corollary 3, §5.4, §5.6).

---

## 1. Principle: microkernel

Core ships **only the constitution and the composition mechanism**:

- **Constitution** — lifecycle + personas, gate ladder, artifacts + validator,
  enforcement hooks, memory tiers, telemetry, trust gates, retro enforcement.
- **Mechanism** — the extension scanner/loader, manifest contract, adapter
  overlay (`gen.py`), and the trust ladder.

Everything else — including our own code graph and the find-skills binding — is
**userland**: an extension living in `ext/`. The discipline is borrowed from VS
Code's built-in extensions (git, markdown ship in-repo but pass through the
public extension API): if `code-graph` must use the same contribution points a
third party would, core can never grow private shortcuts, and the mechanism
stays honest.

Three corollaries:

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
trust_tier: 2                    # 0 knowledge · 1 commands · 2 setup/hooks/events (§7)
source: "fab7hq/code-graph@<sha>"   # provenance; third-party MUST pin a sha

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
    - {input: risk.fan_in, command: "python3 {ext}/scripts/graph.py blast-radius {paths}"}
  artifacts:
    - {path: ".fab7/sdlc/x/code-graph/seams.yaml", type: "code-graph:seams",
       validator: "{ext}/scripts/validate_seams.py"}
  checklists: []                 # may ADD items to existing checklists, never remove
```

Validated by `validate_artifacts.py --type extension` (field contract + tier
coupling: `trust_tier >= 1` requires recorded trust for non-bundled roots;
unknown contribution keys are an error, not ignored — forward-compat happens via
`requires_core`).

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
prefix is userland. You can tell what owns a file from its path alone.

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

### 4.4 Resolver contract (what core implements)

A single `resolve(kind, name) -> path | definition` used by gen.py, the artifact
hook, gate-check, and the lazy-load convention. Resolution order: exact core
match → enabled extensions by precedence. The resolver is also the *only* place
that reads the scan result, so enable/disable is one state change, everywhere.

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
violations fail at enable time, not at 2 a.m. in a user's project.

## 5. Contribution points

### 5.1 Setup / teardown

Runs when an extension is **enabled** (not at core install). Setup may ask its
own questions (this is where "Code graph engine?" moves — core's installer drops
to three questions: targets, scope, hooks). Teardown must reverse everything
setup did; `--uninstall` of core runs teardown for every enabled extension
first. Setup is tier-2 (arbitrary code) → trust rules in §7 apply.

### 5.2 Commands on existing personas

Manifest maps `persona → command → task file`. gen.py's overlay emits them into
every ecosystem's native adapter (Claude subagents/commands, Codex TOML +
global prompts, Cursor md/commands) tagged `_fab7_sdlc_ext: <ext>` so disable
prunes exactly these entries. The task file follows the same contract as core
tasks (Purpose/Inputs/Procedure/HALT/Output).

### 5.3 New personas

Allowed but namespaced (`fab7-sdlc-<ext>-<name>`) and listed separately in the
generated roles table. **[OPEN]** whether v1 allows this at all — lean: defer
to v2; both reference extensions attach to Scout/Ada, and new-persona UX
(does Ada route to it? does it join review?) needs its own design pass.

### 5.4 Extension skills (agent-facing knowledge)

The edge: how does an extension's *knowledge* reach the agent without bloating
core's SKILL.md?

- An extension may ship a `skill/` dir. At enable, it installs as a **separate,
  namespaced skill** per ecosystem — e.g. `.claude/skills/fab7-sdlc-x-code-graph/`
  (own SKILL.md, own frontmatter description so the runtime triggers it
  natively). Uninstall/disable removes it. Core SKILL.md is never edited.
- Additionally, gen.py maintains one marker-guarded **extensions index** — one
  line per enabled extension (name, commands, one-line usage). Ada loads it at
  `G0_PRECHECK`, so routing knows `/fab7-sdlc:explore` exists without any core
  prose changing. **Location (sealed-core rule): generated local state**
  (`.fab7/sdlc/extensions-index.md`, written at scan/enable alongside
  `extensions.yaml`), NOT a committed core file — a committed
  `references/extensions-index.md` made core churn with every bundled
  extension and is removed.

**[OPEN] context budget.** Each enabled extension adds a skill description +
index line to what the agent may load. Lean: hard-cap the index line length,
keep extension SKILL.md lazy (runtime loads it only when triggered), and treat
"how many extensions before routing degrades" as an eval question.

### 5.5 Hooks / events (tier 2)

Declarative subscriptions only — **no arbitrary code in the write path**:

- `on: artifact:<type>` / `on: gate` / `on: status_change` → allowed `action`s:
  `enqueue` (append to `.fab7/sdlc/x/<ext>/outbox/`) or `validate` (run a declared
  validator). Network calls happen only in the extension's *commands* (e.g.
  `/fab7-sdlc:plan-sync:flush`), never inside hook execution.
- **Dispatch (decided): single core dispatcher.** The settings files carry only
  core's two hook entries, ever; the artifact hook doubles as the dispatcher —
  after its own validation it reads the enabled manifests' subscriptions and
  executes matching actions **in extension-name order, time-bounded per
  extension, fail-open** (a broken subscriber logs a telemetry event and never
  blocks the write). One process per edit regardless of extension count, one
  place to reason about ordering and budgets, and enabling an extension never
  touches the user's settings files again.

### 5.6 Gate strengthening & evidence slots

`strengthens` entries attach extra deterministic checks to existing gates
(`G2_SCOPE` blast-radius disjointness) or fill core's optional evidence slots
(`risk.fan_in`, `lessons.graph_anchor` surfacing). gate-check consults enabled
extensions' checks after core checks; a strengthening check can turn pass →
blocked, never blocked → pass. Extensions cannot define new `G*` gates in v1.

### 5.7 Artifact types & validators

Extensions register `path pattern → type → validator`. The artifact hook and
`validate_artifacts.py` consult the resolver for non-core paths (everything
under `.fab7/sdlc/x/<ext>/` routes to that extension's validators). Core types
remain core-owned; an extension cannot re-validate `status.yaml`.

## 6. Scan → enable lifecycle

```text
scan (3 roots) → validate manifests → resolve names/aliases (deny-report)
  → enablement policy (§2 table + .fab7/sdlc/extensions.yaml overrides)
  → trust check (tier vs recorded decision)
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

Per-project state — `.fab7/sdlc/extensions.yaml`:

```yaml
version: 1
enabled: []                   # explicit enables (required for project-root exts)
disabled: [code-graph]        # opt-outs of default-enabled bundled/user exts
config:
  code-graph: {engine: scan}
  plan-sync: {repo: fab7hq/sdlc, project: "Delivery"}
```

## 7. Trust model

| Tier | May contribute | Bar |
|---|---|---|
| 0 | knowledge/skill dirs, checklist items | quality bar (existing G_SKILLS_TRUST path) |
| 1 | commands/tasks, strengthens, artifact types | + recorded human sign-off, version pinned |
| 2 | setup/teardown code, event subscriptions | + explicit sign-off naming the code that runs; sha-pinned |

Security invariants (non-negotiable):

1. **Project-root extensions never auto-enable.** A cloned repo carrying
   `.fab7/sdlc/ext/evil/` must be inert until a human enables it — otherwise
   opening a repo is drive-by code execution.
2. Bundled extensions inherit the install-time trust of the skill tree itself;
   that is why they may default-enable.
3. No secrets in manifests or artifacts, ever — extensions use pre-authenticated
   CLIs/MCP servers (`gh`, Stitch MCP).
4. Extensions add rigor, never remove it (no gate waivers, no ledger writes;
   all shared-state writes route through Ada like any worker).

## 8. Versioning & compatibility

- `requires_core` semver range checked at scan; incompatible → disabled with a
  report line, never a crash.
- Third-party manifests must pin `source` to a sha; Scout records it in the
  trust decision. Bundled extensions are version-locked to the skill release.
- Core's contribution-point schema is versioned by core VERSION; unknown keys
  fail validation (see §3) so an extension written for a newer core degrades
  loudly, not silently.

## 9. Reference extensions (the roadmap)

| Extension | Kind(s) | Proves |
|---|---|---|
| `code-graph` (extract) | setup + commands + strengthens + artifacts | every mechanism; core visibly shrinks (installer loses the graph question; Scout loses explore/map-code/discover-seams; `scripts/graph.py` and `config/graph-providers.yaml` move) |
| `skills-discover` (extract, binds find-skills) | discovery provider + T0 knowledge | kills core's third-party requirement; bootstraps the marketplace path |
| `plan-sync` (binds GitHub) | events/outbox + commands + checklist item | bridge kind; ledger-wins truth model (inbound changes arrive as *proposals* routed through Ada) |
| `ui-mock` (binds Google Stitch) | commands (Uma) | T1 command contribution; mockups land in `.fab7/sdlc/x/ui-mock/` as evidence for the human UX decision |

What core keeps that looks graph-ish but isn't: the **project registry in
global memory** (`~/.fab7/sdlc/registry.yaml`) — zero-dep memory infrastructure
that `code-graph` consumes to build its workspace — and the optional evidence
slots (`risk.fan_in`, `graph_anchor`), which stay dormant without the extension.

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

Still open:

1. **New personas from extensions**: defer to v2 (lean).
2. **Context budget**: how many enabled extensions before routing/eval quality
   degrades; needs an eval case, not an opinion.
3. **Cross-extension dependencies** (`plan-sync` reading `code-graph`
   output?): disallowed in v1 (lean) — revisit with real demand.
4. **Extension eval/test integration in core CI**: matrix over `ext/*/tests`
   (lean) vs separate pipelines.
5. **Migration visibility**: extraction removes `/fab7-sdlc:explore` etc. from
   default installs unless bundled+default-enabled — bundling code-graph and
   skills-discover (lean) makes the extraction invisible to users while still
   proving the mechanism.

## 11. Build order

1. Mechanism: manifest contract (`--type extension`), scanner + resolver,
   enablement policy + `.fab7/sdlc/extensions.yaml`, setup/teardown runner,
   gen.py overlay + extensions index, scan report.
2. Extract **`code-graph`** as the bundled reference extension (no behavior
   change for users; core shrinks).
3. Extract **`skills-discover`** (the find-skills binding).
4. New: **`plan-sync`** (events/outbox), then **`ui-mock`**.
