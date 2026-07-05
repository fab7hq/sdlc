# Fab7 SDLC

<p align="center">
  <img src=".github/assets/banner.jpg" alt="Fab7 SDLC banner" width="100%">
</p>

<p align="center"><strong>Woven by Fab7. Worn by your agents.</strong></p>

<p align="center">
  <a href="https://github.com/fab7hq/sdlc/actions/workflows/ci.yaml"><img src="https://img.shields.io/github/actions/workflow/status/fab7hq/sdlc/ci.yaml?branch=main&style=flat" alt="CI Status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache_2.0-blue.svg?style=flat" alt="License"></a>
  <a href="https://github.com/fab7hq/sdlc/releases"><img src="https://img.shields.io/badge/version-0.1.0-orange.svg?style=flat" alt="Version"></a>
</p>

Give your AI coding agents a real SDLC: durable artifacts, enforced gates, independent review, and lessons that compound over time — instead of one long chat that forgets, skips review, and repeats its mistakes.

Fab7 SDLC is the first fabric woven by **Fab7** — the discipline your AI agents wear to ship well-made work.

Works with Claude Code, Codex, and Cursor as first-class targets — each gets native, delegatable subagents, real slash commands, and blocking enforcement hooks — plus any other agents-standard tool via `AGENTS.md`. One command to install.

---

## 1. Why Agents Need This

An AI agent in a raw chat is powerful but ungoverned. Left alone it will:

- Forget: state lives in a transcript that gets compacted; the next session reconstructs context from scratch.
- Skip critical steps: review, validation evidence, rollback plans.
- Edit outside its lane: touch files no one scoped it to.
- Repeat mistakes: the same bug class escapes review sprint after sprint.

Fab7 SDLC turns chat-driven work into a governed pipeline:

| Raw Agent Chat | With Fab7 SDLC |
| :--- | :--- |
| State in the transcript | Durable artifacts under `.fab7/sdlc/` — any later agent resumes from disk |
| "Looks done" | Deterministic gates validated by a checker, not by eye |
| Edits anywhere | Write scopes enforced by a hook |
| Mistakes forgotten | Retro must extract lessons; recurring ones propose a fix to the skill itself |
| Fixed capabilities | A sealed extension mechanism — extensions add commands, gate checks, and evidence without touching core |

```mermaid
flowchart LR
  D[Discover] --> DE[Design] --> P[Plan] --> B[Build] --> R[Review] --> V[Validate] --> RE[Release] --> L[Learn]
  L -.-> D
```

The lifecycle is owned by named specialists (an orchestrator and workers), each a subagent with a bounded job and an explicit contract. Small low-risk work compresses to build, review, and learn; high-risk work runs the full path.

---

## 2. Installation

Run the interactive installer to set up target paths, scopes, and hooks:

```bash
curl -fsSL https://raw.githubusercontent.com/fab7hq/sdlc/main/install.sh | bash
```

Pick **Claude Code**, **Agents standard**, or both. Whichever you pick, the installer generates that ecosystem's *native* integration from the one canonical registry (`agents/subagents.yaml`), so the experience matches across tools:

| Tool | Subagents | Slash commands | Enforcement hooks |
| :--- | :--- | :--- | :--- |
| Claude Code | `.claude/agents/fab7-sdlc-*.md` | `/fab7-sdlc:*` (`.claude/commands/fab7-sdlc/`) | `settings.local.json` (Pre/PostToolUse) |
| Codex | `.codex/agents/fab7-sdlc-*.toml` | `/fab7-sdlc-*` (`~/.codex/prompts/`, global) | `.codex/hooks.json` (+ project trust) |
| Cursor | `.cursor/agents/fab7-sdlc-*.md` | `/fab7-sdlc-*` (`.cursor/commands/`) | `.cursor/hooks.json` (+ `.cursor/rules/`) |

The **Agents standard** target emits both Codex and Cursor adapters and an `AGENTS.md` pointer, so any agents-standard tool can also discover the skill. Non-interactive: `--claude`, `--codex`, `--cursor`, `--agents`, or `--all` (with `--yes`). Re-run to upgrade; `--uninstall` reverses everything, including the global Codex prompts and project-trust entry.

---

## 3. Features

- Durable lifecycle & deterministic gates: every phase writes artifacts under `.fab7/sdlc/`. A validator (`scripts/validate_artifacts.py`) turns "is this done?" into an exit code. A story marked done with no evidence fails.
- Specialized subagents: 14 named personas. Delegation spawns `subagent_type: fab7-sdlc-<role>` with an assignment packet and a strict result contract.
- Mechanical enforcement: a pre-edit hook blocks writes outside a story's write scope; a post-edit hook auto-validates any `.fab7/sdlc/` artifact. The same two guards install natively into Claude Code, Codex, and Cursor.
- Composes existing skills: review, security, validation, and research personas invoke native tools like `code-review`, `security-review`, `verify`/`run`, and `deep-research` as engines.
- Skill decoration with a human trust gate: Scout (the Capability Scout) maps vetted external skills onto the specialists a project needs. Core owns the governance — the quality bar, the manifest, and the `G_SKILLS_TRUST` sign-off; the candidate search itself comes from whichever enabled extension fills the `discovery-provider` capability slot (none enabled → discovery falls back to inspection only).
- Compounds learning: three memory tiers (run, project, user). A retro must extract lessons; repeated waivers or failures propose a change and generate tests.
- Extensible microkernel: core is a sealed kernel that only loads, enables, and disables extensions — it never names a specific one. Extensions live under `ext/<name>/`, self-describe via manifests and their own skill dirs and READMEs, and contribute commands, gate-strengthening checks, and evidence commands resolved at scan time. Core internals (components, events, hooks, decoration) are in [`docs/architecture.md`](docs/architecture.md); the extension system is in [`docs/extensions.md`](docs/extensions.md).
- Human gates: high-risk gates (spend, safety, legal, production release, skill trust, skill evolution) require manual sign-off and are never resolved by automated inference.

---

## 4. Usage

### Run a Phase

Ask inside your agent interface:

> Use Fab7 SDLC to turn this feature request into a plan with stories and gates.

> Use Fab7 SDLC to build STORY-014, then run independent review.

> Use Fab7 SDLC to resume — reconcile the ledger and tell me the next action.

Or use slash commands: `/fab7-sdlc:route`, `/fab7-sdlc:discover-skills`, `/fab7-sdlc:develop-story`, `/fab7-sdlc:qa-gate`, `/fab7-sdlc:retro`, `/fab7-sdlc:extend`.

### End-to-End Sprint Workflow

The orchestrator (Ada) routes tasks to specialists and checks gates. Workers run independently and return structured results.

```mermaid
sequenceDiagram
    actor You
    participant Ada as Ada · orchestrate
    participant Sol as Sol · plan
    participant Devin as Devin · build
    participant Review as Reva / Quinn / Sam · review
    participant Val as Val · validate
    participant Lena as Lena · learn
    You->>Ada: Use Fab7 SDLC to ship STORY-014
    Ada->>Sol: route to plan
    Sol-->>Ada: stories + disjoint write scopes  (G2_SCOPE)
    Ada->>Devin: build STORY-014  (scope-guarded by hook)
    Devin-->>Ada: diff + tests  (G3_DEV_DONE)
    Ada->>Review: independent review (correctness · risk · security)
    Review-->>Ada: findings classified  (G4_REVIEW)
    Ada->>Val: validate
    Val-->>Ada: command evidence  (G5_VALIDATE)
    Ada->>Lena: retro
    Lena-->>Ada: lessons to memory (required), recurring to tune-skill
```

Gates run between phases (`G0`–`G7`). Structural gates are validated deterministically:

```bash
python3 scripts/validate_artifacts.py --type ledger .fab7/sdlc/status.yaml
python3 scripts/validate_artifacts.py --type retro  .fab7/sdlc/retros/sprint-2.retro.yaml
```

### Learning from Mistakes

A retro must produce a validated `<scope>.retro.yaml` with at least one lesson detailing the mistake, the lesson, and a follow-up action. Lessons are stored in `.fab7/sdlc/memory/lessons.yaml`. When a mistake recurs, the `tune-skill` script proposes a skill adjustment and generates a regression test.

### Extensions

Optional capabilities load from extension manifests; core stays sealed and names no specific extension:

```bash
python3 scripts/extensions.py list   # what is registered and enabled
```

Enabling and disabling goes through `/fab7-sdlc:extend` (which runs the extension's gated setup). An enabled extension contributes commands — invoked as `/fab7-sdlc:<ext>:<command>` or a granted flat alias — plus gate-strengthening checks and evidence commands, all resolved from manifests at scan time and rostered in the generated local index `.fab7/sdlc/extensions-index.md`. Each bundled extension ships its own walkthrough under `ext/<name>/README.md`; the mechanism is [`docs/extensions.md`](docs/extensions.md).

---

## License

This project is licensed under the [Apache 2.0 License](LICENSE).
