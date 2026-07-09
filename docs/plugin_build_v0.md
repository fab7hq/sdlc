# Fab7 Plugin Build Spec v0

Status: draft v0, 2026-07-09

This spec defines Phase 1 plugin packaging for Fab7.

Phase 1 builds only:

```text
build/plugins/claude/fab7/
```

Codex and Cursor targets are documented for boundary-setting only. They are
not implemented in Phase 1.

Official references checked on 2026-07-09:

- Claude Code plugins reference:
  <https://code.claude.com/docs/en/plugins-reference#plugin-directory-structure>
- Codex plugin build and distribution:
  <https://developers.openai.com/codex/plugins/build#package-and-distribute-plugins>

Re-check both references immediately before implementation.

---

## 1. Packaging Decision

Fab7 core is a host-neutral Python package. A provider plugin is only a
distribution wrapper.

The primary CLI installation path is `uv tool install fab7-cli ...`; the
Claude plugin vendors the same core package so Claude sessions can run
`fab7` without requiring a separate global install.

The repo uses an authored-source to generated-artifact model:

```text
core/                 # source of truth for Fab7 Python package
plugins/fab7/         # provider-agnostic plugin source
scripts/build_plugins.py
build/plugins/claude/fab7/  # generated and committed
```

Rules:

- `core/` is usable in a bare CI runner without Claude, Codex, or Cursor.
- `plugins/fab7/` is not directly installable.
- `build/plugins/<provider>/<name>/` is installable for that provider.
- Generated output is committed.
- CI rebuilds generated output and fails on diff.
- Developers do not edit `build/` by hand.
- Phase 1 implements only the Claude target.

---

## 2. Provider Support Matrix

| Capability | Claude Phase 1 | Codex later | Notes |
|---|---|---|---|
| Manifest | `.claude-plugin/plugin.json` | `.codex-plugin/plugin.json` | each provider gets its own generated manifest |
| Skills | `skills/<name>/SKILL.md` | `skills/<name>/SKILL.md` | shared source can be copied |
| Commands | `commands/*.md` | not assumed | Codex uses skills; do not assume Claude-style flat commands |
| Agents | deferred | deferred | not needed for Fab7 core wrapper |
| Hooks | `hooks/hooks.json` | `hooks/hooks.json` later | hook schema emitted per provider |
| MCP | deferred | deferred | no MCP server in Phase 1 |
| Apps/connectors | not applicable | deferred `.app.json` | Codex-only future surface |
| Assets | not needed | deferred `assets/` | Codex install surfaces may need assets later |
| Executable PATH | `bin/` supported | not assumed | Claude adds plugin `bin/` to Bash PATH; Codex target must not rely on this |
| Dependencies | Claude metadata may express dependencies | not assumed | Phase 1 avoids plugin dependency complexity |
| Marketplace | local/repo flow later | `.agents/plugins/marketplace.json` later | no public marketplace submission in Phase 1 |

Important asymmetry:

```text
Shared intent is authored once.
Provider-specific manifests and hook files are generated separately.
```

Do not create a single polyglot plugin directory with both provider manifests.

---

## 3. Authored Source Layout

Phase 1 authored plugin source:

```text
plugins/
  fab7/
    plugin.yaml
    skills/
      using-fab7/
        SKILL.md
    surfaces/
      claude/
        commands/
          init.md
          audit.md
          doctor.md
    hooks.yaml
    scripts/
      fab7-hook.sh
```

`plugin.yaml` is the only authored manifest.

Example:

```yaml
name: fab7
version: 0.1.0
display_name: Fab7
description: Evidence ledger, audit, and merge gate for agent-assisted work.
author:
  name: Fab7
homepage: https://github.com/fab7hq/fab7
license: MIT
hosts:
  claude:
    skills: true
    commands: true
    hooks: true
    bin: true
  codex:
    phase: deferred
```

`hooks.yaml` describes provider-neutral intent:

```yaml
hooks:
  - id: scope-guard
    event: PreToolUse
    matcher: "Write|Edit|MultiEdit"
    command: "fab7 hook scope-guard"
    mode: advisory
  - id: artifact-validator
    event: PostToolUse
    matcher: "Write|Edit|MultiEdit"
    command: "fab7 hook artifact-validator"
    mode: advisory
```

The builder owns translation from this abstract shape to provider-specific
hook JSON. The abstract hook file is not loaded directly by any provider.

---

## 4. Claude Build Output

Generated output:

```text
build/plugins/claude/fab7/
  .claude-plugin/
    plugin.json
  skills/
    using-fab7/
      SKILL.md
  commands/
    init.md
    audit.md
    doctor.md
  hooks/
    hooks.json
  bin/
    fab7
  lib/
    fab7/
      __init__.py
      ...
```

Claude structure rules:

- only `plugin.json` belongs inside `.claude-plugin/`
- `skills/`, `commands/`, `agents/`, `hooks/`, `bin/`, `.mcp.json`, and other
  components sit at plugin root
- `hooks/hooks.json` is the hook configuration
- `bin/` executables are available on PATH while the plugin is enabled
- hook commands should use `${CLAUDE_PLUGIN_ROOT}` for plugin-local paths

The generated Claude artifact must not contain:

- `.codex-plugin/`
- `.app.json`
- Codex-specific marketplace metadata
- Cursor-specific files
- Denim, Muslin, Spec Kit, or other fabric plugin files

---

## 5. Generated Claude Manifest

Minimum generated `.claude-plugin/plugin.json`:

```json
{
  "name": "fab7",
  "displayName": "Fab7",
  "version": "0.1.0",
  "description": "Evidence ledger, audit, and merge gate for agent-assisted work.",
  "author": {
    "name": "Fab7"
  },
  "skills": "./skills/",
  "commands": "./commands/",
  "hooks": "./hooks/hooks.json"
}
```

Rules:

- manifest fields are generated from `plugins/fab7/plugin.yaml`
- paths are relative to the plugin root and start with `./`
- output JSON uses deterministic key order and indentation
- no timestamp, local username, absolute path, or machine-specific value is
  allowed in generated output

If Claude's manifest schema changes, update this spec before changing the
builder.

---

## 6. Generated Claude Launcher

Generated file:

```text
build/plugins/claude/fab7/bin/fab7
```

Behavior:

- executable
- POSIX shell
- resolves plugin root from `${CLAUDE_PLUGIN_ROOT}` when present
- falls back to the parent of `bin/`
- prepends `lib/` to `PYTHONPATH`
- runs the vendored core package

Reference shape:

```sh
#!/usr/bin/env sh
set -eu

if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ]; then
  ROOT="$CLAUDE_PLUGIN_ROOT"
else
  SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd)
  ROOT=$(CDPATH= cd "$SCRIPT_DIR/.." && pwd)
fi

PYTHONPATH="$ROOT/lib${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH

exec python3 -m fab7.cli "$@"
```

The actual script must use a shell-portable root resolver. It must not depend
on a globally installed `fab7`.

---

## 7. Generated Claude Hooks

Generated file:

```text
build/plugins/claude/fab7/hooks/hooks.json
```

Phase 1 hooks:

- advisory scope observer around file writes
- advisory Fab7 ledger validator after file writes

Generated shape:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [
          {
            "type": "command",
            "command": "\"${CLAUDE_PLUGIN_ROOT}\"/bin/fab7 hook scope-guard"
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [
          {
            "type": "command",
            "command": "\"${CLAUDE_PLUGIN_ROOT}\"/bin/fab7 hook artifact-validator"
          }
        ]
      }
    ]
  }
}
```

Rules:

- use provider-supported structured args if Claude adds them; otherwise emit a
  carefully quoted command string
- all plugin-local paths use `${CLAUDE_PLUGIN_ROOT}`
- hook scripts must be executable
- Phase 1 hooks are advisory-only and should not block edits
- `scope-guard` parses payloads and reports affected paths; it does not
  enforce scope in Phase 1 because scope records are advisory by default
- `artifact-validator` validates only Fab7 ledger JSONL writes when it can
  identify them; it must not validate legacy BMad/SDLC artifacts
- hook failures should produce warnings/additional context where the host
  supports it and otherwise exit successfully
- hooks provide local feedback, not authoritative merge enforcement
- `Stop` gate and command-run capture are Phase 2 unless explicitly promoted

---

## 8. Skill and Command Copy Rules

Shared skills:

- copied from `plugins/fab7/skills/`
- preserve relative support files
- no host-specific absolute paths

Claude commands:

- copied from `plugins/fab7/surfaces/claude/commands/`
- output to `build/plugins/claude/fab7/commands/`
- Phase 1 commands: `init.md`, `audit.md`, `doctor.md`

Do not generate Denim or adapter commands in the Fab7 plugin.

---

## 9. Vendoring Core

The builder vendors the Python package from `core/fab7/` into:

```text
build/plugins/claude/fab7/lib/fab7/
```

Rules:

- copy only package source needed at runtime
- exclude tests, caches, `__pycache__`, local virtualenvs, and build metadata
- preserve file modes where needed
- generated launcher uses vendored `lib/`
- CI proves the Python package and plugin are built from the same committed
  source by rebuilding and checking for zero diff

Vendoring is acceptable only because it is generated and drift-checked.

---

## 10. Build Script Contract

Command:

```bash
python scripts/build_plugins.py --target claude
python scripts/build_plugins.py --target claude --check
```

Required behavior:

- target support: `claude` only in Phase 1
- fail for `codex` and `cursor` with a clear deferred-target message
- remove and rebuild `build/plugins/claude/fab7/`
- stable file traversal order
- stable JSON/YAML output ordering
- stable newline handling
- no timestamps
- no absolute source paths
- no local user or machine metadata
- set executable bit on `bin/fab7` and hook scripts
- in `--check`, rebuild into a temp directory and compare against committed
  output without mutating it

Exit codes:

| Exit | Meaning |
|---|---|
| `0` | build/check success |
| `1` | drift or validation failure |
| `2` | unsupported target or usage error |
| `3` | unexpected runtime error |

---

## 11. Local Claude Test Procedure

Before PR5/plugin-builder work, re-verify the exact current Claude install
command. Phase 1 must support at least one reliable local test path.

Preferred dev loop:

```bash
python scripts/build_plugins.py --target claude
python scripts/build_plugins.py --target claude --check
```

If local path install is supported by the current Claude CLI:

```bash
claude plugin install ./build/plugins/claude/fab7 --scope local
claude plugin list
claude --debug
```

If local path install is not supported, use Claude's skills-directory plugin
loading for development:

```bash
mkdir -p .claude/skills
cp -R build/plugins/claude/fab7 .claude/skills/fab7-dev
claude --debug
```

Do not commit `.claude/skills/` local test state.

Minimum manual checks:

- plugin appears in Claude plugin list or debug output
- `fab7` is available through plugin `bin/` in Bash tool calls
- `/init`, `/audit`, and `/doctor` command surfaces are visible if commands
  are enabled
- hook sample payload reaches `fab7 hook ...`

---

## 12. Codex Target Deferred

Codex packaging is explicitly out of scope for Phase 1.

When implemented later, expected output is:

```text
build/plugins/codex/fab7/
  .codex-plugin/
    plugin.json
  skills/
  hooks/
    hooks.json
  .mcp.json        # optional
  .app.json        # optional
  assets/          # optional
```

Codex structure rules to preserve later:

- `.codex-plugin/plugin.json` is required
- only `plugin.json` belongs inside `.codex-plugin/`
- `skills/`, `hooks/`, `.app.json`, `.mcp.json`, and `assets/` live at plugin
  root
- manifest paths are relative to plugin root and start with `./`
- repo marketplaces live at `.agents/plugins/marketplace.json`
- plugin hooks use `PLUGIN_ROOT` and `PLUGIN_DATA`; compatibility aliases for
  Claude-style env vars may exist, but the Codex target should emit native
  Codex config
- plugin-bundled hooks require user trust before they run

Do not assume in the future Codex target:

- Claude-style flat commands
- plugin `bin/` being added to PATH
- dependency auto-install behavior
- Claude hook quoting rules
- Claude marketplace format

---

## 13. Drift Check

CI must run:

```bash
python scripts/build_plugins.py --target claude --check
```

Failure cases:

- generated file missing
- generated file differs
- file mode differs for executable files
- unexpected file appears under generated artifact
- stale file remains after source deletion

The drift check is required before Phase 1 is done.

---

## 14. Acceptance Tests

Minimum tests:

- `plugin.yaml` parses and validates
- unsupported target `codex` exits with deferred-target error
- Claude build output includes:
  - `.claude-plugin/plugin.json`
  - `skills/using-fab7/SKILL.md`
  - `commands/init.md`
  - `commands/audit.md`
  - `commands/doctor.md`
  - `hooks/hooks.json`
  - `bin/fab7`
  - `lib/fab7/`
- Claude build output excludes:
  - `.codex-plugin/`
  - `.app.json`
  - Codex marketplace files
  - Denim/Muslin/Spec Kit plugin files
- `bin/fab7` is executable
- `hooks/hooks.json` is valid JSON
- generated manifest paths are relative and start with `./`
- two consecutive builds are byte-identical
- `--check` fails after manual edit to generated output
- `--check` passes after rebuild

---

## 15. Phase 1 Done Criteria

Plugin build is done when:

- Claude artifact is generated, committed, and drift-checked
- `fab7 ci-check` works in CI without the plugin
- Claude plugin can expose `bin/fab7`
- Claude commands and hooks are discoverable in local testing
- no Codex or Cursor build target exists beyond explicit deferred-target
  errors
- generated output contains no fabric package
