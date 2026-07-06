# Task: extend

**Persona:** Ada (Delivery Orchestrator)
**Phase:** orchestrate
**Command:** `extend`
**Output:** Extension enable/disable result + updated `.fab7/sdlc/extensions.yaml`; Worker Result Contract

## Purpose

Manage fab7-sdlc extensions — the userland capabilities under `ext/` (see
`docs/extensions.md`). Enabling runs the extension's own **setup** (its
installer); disabling runs its **teardown** (reverses setup). All of it goes
through `scripts/extensions.py`, the single read/scan/resolve layer.

## Inputs

- The action: `list` | `enable <name>` | `disable <name>` | `status [<name>]`
  | `scaffold <name> --shape provider|citizen`
- For `enable`: the human recording the trust decision (`--by`) and any setup
  answers (`--set key=value`)
- The three scan roots (bundled `<skill>/ext/`, user `~/.fab7/sdlc/ext/`, project
  `.fab7/sdlc/ext/`) and `.fab7/sdlc/extensions.yaml`

## Trust model (where the record lives)

- **Bundled** (`<skill>/ext/`) — trusted at skill install; default-enabled.
- **User** (`~/.fab7/sdlc/ext/`) — trusted by presence: Scout records the
  `G_SKILLS_TRUST` decision when it installs the extension there (STORY-008).
- **Project** (`.fab7/sdlc/ext/`) — **never auto-enabled**; `enable` records a
  project-scoped trust entry in `.fab7/sdlc/extensions.yaml` (`trust: {<name>:
  {decided_by, decided_at}}`). A `tier >= 1` extension is only enabled with a
  recorded decider (`--by`).

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. **list / status**: `python3 scripts/extensions.py status [<name>]` (or `list`)
   — report each extension's enabled state, root, tier, and reason. Surface any
   contested-alias or denied-alias lines from the scan.
2. **enable**: confirm the human decision owner (`--by`) for a `tier >= 1`
   extension — **never infer trust**. Run
   `python3 scripts/extensions.py enable <name> --by <human> [--set k=v ...]`.
   This records trust, un-disables/project-enables, persists
   `.fab7/sdlc/extensions.yaml`, and runs the extension's `setup.run`. Report the
   setup steps and any failures.
3. **disable**: `python3 scripts/extensions.py disable <name>` — runs the
   extension's `setup.teardown` first, then marks it disabled. Confirm teardown
   reversed the setup (state/artifacts removed).
4. After enable/disable, a re-gen picks up the new contribution surface
   (STORY-004 overlay); note that the caller should run `gen.py` to refresh
   adapters if the extension contributes commands.
5. **scaffold**: `python3 scripts/extensions.py scaffold <name> --shape
   provider|citizen [--dir <parent>]` — emit a pre-wired, conforming extension
   tree (docs/extensions.md §12). `provider` is the minimal T1 pole (fills a
   slot + a command or two); `citizen` is the full T2 pole (one worked example
   of every socket class). The default target is the current directory; pass
   `--dir <skill>/ext` **explicitly** to create a bundled extension (never
   implicit). Reserved ids are rejected up front. Then hand off to `conform`:
   `python3 scripts/extensions.py conform --path <name> --force` (or, once
   bundled, `conform <name>`) must pass before the new extension is trusted.

## HALT / Blocking conditions

- `enable` of a `tier >= 1` extension without a named human decider → `blocked`;
  trust is a human-decision gate (`G_SKILLS_TRUST`), never inferred.
- A setup step fails (non-zero exit) → report `blocked` with the failing command
  and stderr; do not mark the extension enabled-and-working.
- `enable` of a project-root extension is explicit only — never auto-enable.

## Output contract

- **Writes/updates:** `.fab7/sdlc/extensions.yaml` (enabled/disabled/trust), plus
  whatever the extension's setup writes under `~/.fab7/sdlc/x/<name>/` or
  `.fab7/sdlc/x/<name>/` (never inside the extension folder).
- **Returns:** Worker Result Contract naming the action, the extension, trust
  decider (for enable), setup/teardown step results, and next action.

## Done when

- The requested action is applied, `.fab7/sdlc/extensions.yaml` reflects it, setup
  (or teardown) ran with results reported, tier ≥ 1 enables carry a recorded
  human decider, and the result contract is returned.
