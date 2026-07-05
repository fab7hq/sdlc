#!/usr/bin/env bash
# Fab7 SDLC installer — rustup-style bootstrap.
#
#   Interactive:      curl -fsSL https://raw.githubusercontent.com/fab7hq/sdlc/main/install.sh | bash
#   Non-interactive:  curl -fsSL .../install.sh | bash -s -- --all --yes
#   Local checkout:   ./install.sh [flags]
#
# Installs the full skill tree (SKILL.md + agents/ tasks/ checklists/
# references/ scripts/ evals/) into one or both layouts:
#   .claude/skills/fab7-sdlc   — Claude Code (auto-discovered)
#   .agents/skills/fab7-sdlc   — agents-standard tools (Codex, Cursor, ...)
#     + an idempotent, marker-guarded pointer block in AGENTS.md so tools
#       that only read AGENTS.md can find the skill.
#
# For the agents target it ALSO generates each tool's NATIVE integration so
# Codex and Cursor get the same experience as Claude Code — delegatable
# subagents, real slash commands, and blocking enforcement hooks:
#   Codex :  .codex/agents/*.toml, ~/.codex/prompts/fab7-sdlc-*.md, .codex/hooks.json
#   Cursor:  .cursor/agents/*.md, .cursor/commands/fab7-sdlc-*.md, .cursor/rules/*.mdc,
#            .cursor/hooks.json
#
# Safe to re-run: re-running upgrades an existing install in place. A prior
# install is only replaced when it actually looks like fab7-sdlc (its SKILL.md
# carries `name: fab7-sdlc`); anything else at the target path aborts.

set -euo pipefail

REPO_OWNER="fab7hq"
REPO_NAME="sdlc"
REPO_URL="https://github.com/${REPO_OWNER}/${REPO_NAME}"
SKILL_ITEMS=(SKILL.md VERSION LICENSE agents tasks checklists references scripts hooks config evals ext)
AGENTS_MD_BEGIN="<!-- fab7-sdlc:begin (managed by install.sh — do not edit inside markers) -->"
AGENTS_MD_END="<!-- fab7-sdlc:end -->"

REF="main"
TARGET_CLAUDE=0
TARGET_AGENTS=0     # the shared .agents/skills payload + AGENTS.md pointer
EMIT_CODEX=0        # generate Codex native adapters + hooks (implies agents)
EMIT_CURSOR=0       # generate Cursor native adapters + hooks (implies agents)
SCOPE=""            # project | global
BASE_DIR=""         # overrides scope root when set via --dir
ASSUME_YES=0
UNINSTALL=0
INSTALL_HOOKS=-1    # -1 = ask; 0 = no; 1 = yes

# ---------------------------------------------------------------------------
# UI helpers
# ---------------------------------------------------------------------------
if [ -t 1 ] && command -v tput >/dev/null 2>&1 && [ "$(tput colors 2>/dev/null || echo 0)" -ge 8 ]; then
  BOLD="$(tput bold)"; DIM="$(tput dim)"; RED="$(tput setaf 1)"; GREEN="$(tput setaf 2)"; RESET="$(tput sgr0)"
else
  BOLD=""; DIM=""; RED=""; GREEN=""; RESET=""
fi

say()  { printf '%s\n' "$*"; }
ok()   { printf '%s\n' "${GREEN}✓${RESET} $*"; }
err()  { printf '%s\n' "${RED}error:${RESET} $*" >&2; }
die()  { err "$*"; exit 1; }

usage() {
  cat <<EOF
${BOLD}Fab7 SDLC installer${RESET}

Usage: install.sh [options]

Targets (default: asked interactively; --all in CI):
  --claude          install to .claude/skills/fab7-sdlc (Claude Code)
  --agents          install to .agents/skills/fab7-sdlc + native Codex AND Cursor
                    adapters/hooks + AGENTS.md pointer
  --codex           agents payload + Codex-only native adapters/hooks
  --cursor          agents payload + Cursor-only native adapters/hooks
  --all             Claude Code + agents (Codex + Cursor)

Location (default: asked interactively; project in CI):
  --project         install under the current directory
  --global          install under \$HOME (~/.claude/skills, ~/.agents/skills)
  --dir <path>      install under <path> instead (advanced)

Enforcement hooks (Claude Code target; default: asked interactively, off in CI):
  --hooks           install write-scope + artifact-validation hooks
  --no-hooks        skip hook installation

Other:
  --ref <ref>       git branch/tag/sha to install (default: main)
  -y, --yes         no confirmation prompt
  --uninstall       remove fab7-sdlc from the selected targets
  -h, --help        show this help
EOF
}

# When run via `curl | bash`, stdin is the script itself — prompt on /dev/tty.
# Actually try to open /dev/tty for read+write — on some sandboxes/CI the node
# exists and tests r/w but cannot be opened (no controlling terminal).
have_tty() { [ -e /dev/tty ] && ( : >/dev/tty ) 2>/dev/null && ( : </dev/tty ) 2>/dev/null; }
ask() { # ask <prompt> <default> -> REPLY
  local prompt="$1" default="$2"
  printf '%s' "$prompt" > /dev/tty
  IFS= read -r REPLY < /dev/tty || REPLY=""
  [ -n "$REPLY" ] || REPLY="$default"
}

# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
while [ $# -gt 0 ]; do
  case "$1" in
    --claude)    TARGET_CLAUDE=1 ;;
    --agents)    TARGET_AGENTS=1; EMIT_CODEX=1; EMIT_CURSOR=1 ;;
    --codex)     TARGET_AGENTS=1; EMIT_CODEX=1 ;;
    --cursor)    TARGET_AGENTS=1; EMIT_CURSOR=1 ;;
    --all)       TARGET_CLAUDE=1; TARGET_AGENTS=1; EMIT_CODEX=1; EMIT_CURSOR=1 ;;
    --project)   SCOPE="project" ;;
    --global)    SCOPE="global" ;;
    --dir)       shift; [ $# -gt 0 ] || die "--dir needs a path"; BASE_DIR="$1"; SCOPE="dir" ;;
    --ref)       shift; [ $# -gt 0 ] || die "--ref needs a value"; REF="$1" ;;
    -y|--yes)    ASSUME_YES=1 ;;
    --hooks)     INSTALL_HOOKS=1 ;;
    --no-hooks)  INSTALL_HOOKS=0 ;;
    --uninstall) UNINSTALL=1 ;;
    -h|--help)   usage; exit 0 ;;
    *)           die "unknown option: $1 (see --help)" ;;
  esac
  shift
done

# ---------------------------------------------------------------------------
# Interactive selection (rustup-style) when nothing was pinned by flags
# ---------------------------------------------------------------------------
if [ "$TARGET_CLAUDE" -eq 0 ] && [ "$TARGET_AGENTS" -eq 0 ]; then
  if have_tty; then
    say "" > /dev/tty
    say "${BOLD}Welcome to the Fab7 SDLC installer${RESET}" > /dev/tty
    say "" > /dev/tty
    say "Where should the skill be installed?" > /dev/tty
    say "  1) Claude Code        (.claude/ — subagents, /fab7-sdlc: commands, hooks)" > /dev/tty
    say "  2) Agents standard    (.agents/ + native Codex & Cursor adapters/hooks)" > /dev/tty
    say "  3) Both" > /dev/tty
    ask "Select target [3]: " "3"
    case "$REPLY" in
      1) TARGET_CLAUDE=1 ;;
      2) TARGET_AGENTS=1; EMIT_CODEX=1; EMIT_CURSOR=1 ;;
      3) TARGET_CLAUDE=1; TARGET_AGENTS=1; EMIT_CODEX=1; EMIT_CURSOR=1 ;;
      *) die "invalid selection: $REPLY" ;;
    esac
  else
    TARGET_CLAUDE=1; TARGET_AGENTS=1; EMIT_CODEX=1; EMIT_CURSOR=1
    say "${DIM}no TTY: defaulting to --all${RESET}"
  fi
fi

if [ -z "$SCOPE" ]; then
  if have_tty; then
    say "" > /dev/tty
    say "Install scope?" > /dev/tty
    say "  1) This project       ($(pwd))" > /dev/tty
    say "  2) User-global        ($HOME)" > /dev/tty
    ask "Select scope [1]: " "1"
    case "$REPLY" in
      1) SCOPE="project" ;;
      2) SCOPE="global" ;;
      *) die "invalid selection: $REPLY" ;;
    esac
  else
    SCOPE="project"
    say "${DIM}no TTY: defaulting to --project${RESET}"
  fi
fi

case "$SCOPE" in
  project) ROOT="$(pwd)" ;;
  global)  ROOT="$HOME" ;;
  dir)     ROOT="$BASE_DIR" ;;
esac
mkdir -p "$ROOT" 2>/dev/null || die "cannot create install root: $ROOT"
ROOT="$(cd "$ROOT" && pwd)"

# Codex/Cursor emission needs the shared .agents/skills payload (both tools read
# it); selecting either implies the agents target.
[ "$EMIT_CODEX" -eq 1 ] && TARGET_AGENTS=1
[ "$EMIT_CURSOR" -eq 1 ] && TARGET_AGENTS=1

DESTS=()
[ "$TARGET_CLAUDE" -eq 1 ] && DESTS+=("$ROOT/.claude/skills/fab7-sdlc")
[ "$TARGET_AGENTS" -eq 1 ] && DESTS+=("$ROOT/.agents/skills/fab7-sdlc")

CLAUDE_DEST="$ROOT/.claude/skills/fab7-sdlc"
AGENTS_DEST="$ROOT/.agents/skills/fab7-sdlc"
# The skill payload that backs generated adapters/hooks for each family.
HOOKS_CAPABLE=0
{ [ "$TARGET_CLAUDE" -eq 1 ] || [ "$EMIT_CODEX" -eq 1 ] || [ "$EMIT_CURSOR" -eq 1 ]; } && HOOKS_CAPABLE=1
# Hooks carry absolute, machine-specific paths — they belong in the personal,
# gitignored settings.local.json, never the shared/committed settings.json.
CLAUDE_SETTINGS="$ROOT/.claude/settings.local.json"
CLAUDE_SETTINGS_LEGACY="$ROOT/.claude/settings.json"   # pre-fix installs wrote here

# Enforcement hooks apply to every hook-capable target (Claude, Codex, Cursor).
if [ "$UNINSTALL" -ne 1 ] && [ "$HOOKS_CAPABLE" -eq 1 ] && [ "$INSTALL_HOOKS" -eq -1 ]; then
  if have_tty; then
    say "" > /dev/tty
    say "Install enforcement hooks? (write-scope guard + artifact validation)" > /dev/tty
    ask "Recommended. [Y/n] " "y"
    case "$REPLY" in n|N|no|NO) INSTALL_HOOKS=0 ;; *) INSTALL_HOOKS=1 ;; esac
  else
    INSTALL_HOOKS=0
    say "${DIM}no TTY: skipping enforcement hooks (pass --hooks to enable)${RESET}"
  fi
fi

# The installer asks nothing on behalf of extensions — any capability-specific
# setup questions run when the owning extension is enabled (docs/extensions.md
# §5.1), and an extension's setup adopts its own legacy state. The installer
# stops at three questions: targets, scope, hooks.

# ---------------------------------------------------------------------------
# Uninstall path
# ---------------------------------------------------------------------------
is_fab7_sdlc_install() { # <dir>
  [ -f "$1/SKILL.md" ] && grep -q '^name: fab7-sdlc$' "$1/SKILL.md"
}

strip_agents_md_block() { # <agents-md-path>
  local f="$1"
  [ -f "$f" ] || return 0
  grep -qF "$AGENTS_MD_BEGIN" "$f" || return 0
  awk -v b="$AGENTS_MD_BEGIN" -v e="$AGENTS_MD_END" '
    $0 == b {skip=1; next}
    $0 == e {skip=0; next}
    !skip {print}
  ' "$f" > "$f.tmp" && mv "$f.tmp" "$f"
  ok "removed fab7-sdlc block from $f"
}

if [ "$UNINSTALL" -eq 1 ]; then
  # Remove hooks FIRST — before deleting the skill dir that holds manage_hooks.py,
  # so the installed manager is still available. Clean BOTH the current location
  # (settings.local.json) and the legacy one (settings.json, pre-fix installs).
  if command -v python3 >/dev/null 2>&1; then
    HOOKMGR="$CLAUDE_DEST/scripts/manage_hooks.py"
    [ -f "$HOOKMGR" ] || HOOKMGR="$AGENTS_DEST/scripts/manage_hooks.py"
    [ -f "$HOOKMGR" ] || HOOKMGR="$(dirname "${BASH_SOURCE[0]:-.}")/scripts/manage_hooks.py"
    if [ -f "$HOOKMGR" ]; then
      if [ "$TARGET_CLAUDE" -eq 1 ]; then
        for S in "$CLAUDE_SETTINGS" "$CLAUDE_SETTINGS_LEGACY"; do
          [ -f "$S" ] && python3 "$HOOKMGR" remove --settings "$S" --target claude && ok "removed enforcement hooks from $S"
        done
      fi
      if [ "$EMIT_CODEX" -eq 1 ]; then
        [ -f "$ROOT/.codex/hooks.json" ] && python3 "$HOOKMGR" remove --settings "$ROOT/.codex/hooks.json" --target codex && ok "removed Codex hooks from $ROOT/.codex/hooks.json"
        python3 "$HOOKMGR" untrust --home "$HOME" --project "$ROOT" && ok "removed Codex project-trust entry (~/.codex/config.toml)"
      fi
      if [ "$EMIT_CURSOR" -eq 1 ]; then
        [ -f "$ROOT/.cursor/hooks.json" ] && python3 "$HOOKMGR" remove --settings "$ROOT/.cursor/hooks.json" --target cursor && ok "removed Cursor hooks from $ROOT/.cursor/hooks.json"
      fi
    fi
  fi
  # Deregister from global memory — before deleting the skill dir that holds
  # registry.py.
  if [ "$SCOPE" != "global" ] && command -v python3 >/dev/null 2>&1; then
    REG="$CLAUDE_DEST/scripts/registry.py"
    [ -f "$REG" ] || REG="$ROOT/.agents/skills/fab7-sdlc/scripts/registry.py"
    [ -f "$REG" ] || REG="$(dirname "${BASH_SOURCE[0]:-.}")/scripts/registry.py"
    if [ -f "$REG" ]; then
      python3 "$REG" deregister --path "$ROOT" >/dev/null && ok "deregistered project from global memory"
      # Anything an extension built on top of this registry is that extension's
      # state; its teardown prunes it (docs/extensions.md §9). Core only
      # deregisters here.
    fi
  fi
  # Now remove the skill directories.
  for dest in "${DESTS[@]}"; do
    if [ -d "$dest" ]; then
      is_fab7_sdlc_install "$dest" || die "$dest exists but does not look like fab7-sdlc — not removing it"
      rm -rf "$dest"
      ok "removed $dest"
    else
      say "${DIM}not installed: $dest${RESET}"
    fi
  done
  [ "$TARGET_AGENTS" -eq 1 ] && strip_agents_md_block "$ROOT/AGENTS.md"
  # Remove the generated Claude Code adapters (per-install artifacts). Only the
  # fab7-sdlc-* subagents and the dedicated sdlc/ command dir — never a user's own.
  if [ "$TARGET_CLAUDE" -eq 1 ]; then
    rm -f "$ROOT"/.claude/agents/fab7-sdlc-*.md 2>/dev/null && ok "removed generated Claude subagents" || true
    [ -d "$ROOT/.claude/commands/fab7-sdlc" ] && rm -rf "$ROOT/.claude/commands/fab7-sdlc" && ok "removed generated Claude slash commands"
  fi
  # Remove the generated Codex adapters (project TOML subagents + GLOBAL prompts).
  if [ "$EMIT_CODEX" -eq 1 ]; then
    rm -f "$ROOT"/.codex/agents/fab7-sdlc-*.toml 2>/dev/null && ok "removed generated Codex subagents" || true
    rm -f "$HOME"/.codex/prompts/fab7-sdlc-*.md 2>/dev/null && ok "removed Codex global prompts (~/.codex/prompts/fab7-sdlc-*.md)" || true
  fi
  # Remove the generated Cursor adapters (subagents, commands, discovery rule).
  if [ "$EMIT_CURSOR" -eq 1 ]; then
    rm -f "$ROOT"/.cursor/agents/fab7-sdlc-*.md 2>/dev/null && ok "removed generated Cursor subagents" || true
    rm -f "$ROOT"/.cursor/commands/fab7-sdlc-*.md 2>/dev/null && ok "removed generated Cursor slash commands" || true
    rm -f "$ROOT/.cursor/rules/fab7-sdlc.mdc" 2>/dev/null && ok "removed generated Cursor rule" || true
  fi
  # Code-graph state (engine preference, index, workspace) belongs to the bundled
  # extension that owns it; disabling/uninstalling that extension runs its
  # teardown. Core uninstall leaves the rest of .fab7/sdlc/ (ledger, stories,
  # reviews — the user's SDLC work) untouched.
  exit 0
fi

# ---------------------------------------------------------------------------
# Confirm
# ---------------------------------------------------------------------------
say ""
say "${BOLD}fab7-sdlc will be installed:${RESET}"
say "  source : $REPO_URL @ $REF"
for dest in "${DESTS[@]}"; do say "  target : $dest"; done
[ "$TARGET_AGENTS" -eq 1 ] && [ "$SCOPE" != "global" ] && say "  extra  : pointer block in $ROOT/AGENTS.md"
[ "$EMIT_CODEX" -eq 1 ] && say "  codex  : .codex/agents/*.toml, .codex/hooks.json, $HOME/.codex/prompts/fab7-sdlc-*.md"
[ "$EMIT_CURSOR" -eq 1 ] && say "  cursor : .cursor/agents/*, .cursor/commands/fab7-sdlc-*, .cursor/rules/fab7-sdlc.mdc, .cursor/hooks.json"
[ "$HOOKS_CAPABLE" -eq 1 ] && say "  hooks  : $([ "$INSTALL_HOOKS" -eq 1 ] && echo enabled || echo disabled)"
say ""
if [ "$ASSUME_YES" -ne 1 ]; then
  have_tty || die "no TTY for confirmation — pass --yes for non-interactive installs"
  ask "Proceed with installation? [y/N] " "n"
  case "$REPLY" in y|Y|yes|YES) ;; *) say "aborted."; exit 1 ;; esac
fi

# ---------------------------------------------------------------------------
# Resolve the source tree: local checkout if we're inside one, else download
# ---------------------------------------------------------------------------
SRC_DIR=""
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-/dev/null}")" 2>/dev/null && pwd || true)"
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/SKILL.md" ] && grep -q '^name: fab7-sdlc$' "$SCRIPT_DIR/SKILL.md"; then
  SRC_DIR="$SCRIPT_DIR"
  say "${DIM}using local checkout: $SRC_DIR${RESET}"
else
  TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/fab7-sdlc-install.XXXXXX")"
  trap 'rm -rf "$TMP_DIR"' EXIT
  if command -v git >/dev/null 2>&1; then
    say "${DIM}fetching $REPO_URL @ $REF via git...${RESET}"
    git clone --quiet --depth 1 --branch "$REF" "$REPO_URL" "$TMP_DIR/src" \
      || die "git clone failed for ref '$REF'"
  elif command -v curl >/dev/null 2>&1; then
    say "${DIM}fetching $REPO_URL @ $REF via tarball...${RESET}"
    curl -fsSL "https://codeload.github.com/${REPO_OWNER}/${REPO_NAME}/tar.gz/${REF}" \
      | tar -xz -C "$TMP_DIR" || die "tarball download failed for ref '$REF'"
    mv "$TMP_DIR/${REPO_NAME}-"* "$TMP_DIR/src"
  else
    die "need git or curl to download the skill"
  fi
  SRC_DIR="$TMP_DIR/src"
fi
for item in "${SKILL_ITEMS[@]}"; do
  [ -e "$SRC_DIR/$item" ] || die "source tree is missing '$item' — wrong ref or corrupt download"
done

# ---------------------------------------------------------------------------
# Install
# ---------------------------------------------------------------------------
install_into() { # <dest>
  local dest="$1"
  if [ -e "$dest" ]; then
    is_fab7_sdlc_install "$dest" \
      || die "$dest exists but does not look like a fab7-sdlc install — refusing to overwrite"
    rm -rf "$dest"
  fi
  mkdir -p "$dest"
  for item in "${SKILL_ITEMS[@]}"; do
    cp -R "$SRC_DIR/$item" "$dest/"
  done
  {
    printf 'source: %s\n' "$REPO_URL"
    printf 'ref: %s\n' "$REF"
    printf 'installed_at: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  } > "$dest/.install-meta.yaml"
  ok "installed $dest"
}

write_agents_md_pointer() { # <agents-md-path> <skill-rel-path>
  local f="$1" rel="$2"
  strip_agents_md_block "$f"   # replace any prior managed block
  {
    [ -f "$f" ] && [ -s "$f" ] && printf '\n'
    printf '%s\n' "$AGENTS_MD_BEGIN"
    printf '%s\n' "## Fab7 SDLC — SDLC control plane for AI agents"
    printf '%s\n' ""
    printf '%s\n' "A skill is installed at \`$rel\`. Load \`$rel/SKILL.md\` and follow it when asked to create, govern, resume, audit, or improve AI-agent SDLC work: lifecycle phases (discover → design → plan → build → review → validate → release → learn), gates, durable artifacts under \`.fab7/sdlc/\`, write scopes, and multi-agent delegation contracts."
    printf '%s\n' "$AGENTS_MD_END"
  } >> "$f"
  ok "wrote pointer block in $f"
}

for dest in "${DESTS[@]}"; do
  install_into "$dest"
done
if [ "$TARGET_AGENTS" -eq 1 ]; then
  write_agents_md_pointer "$ROOT/AGENTS.md" ".agents/skills/fab7-sdlc"
fi

# Generate the Claude Code environment adapters (subagents + slash commands) for
# this install. These are per-install and per-environment (not committed to the
# skill repo), generated from the canonical registry for the target you picked.
gen_adapters() { # <gen.py path> <gen args...> — abort install on a hard gen failure
  # Exit >= 2 means gen refused to run (e.g. malformed registry) and emitted no
  # adapters: fail the install loud. Exit 1 (a mis-authored extension was
  # skipped) keeps going — core adapters still generated, gen printed why.
  local rc=0
  python3 "$@" || rc=$?
  [ "$rc" -ge 2 ] && die "adapter generation failed — see the error above"
  return "$rc"
}
if [ "$TARGET_CLAUDE" -eq 1 ] && command -v python3 >/dev/null 2>&1; then
  gen_adapters "$CLAUDE_DEST/scripts/gen.py" --target claude --out "$ROOT" \
    && ok "generated Claude Code adapters under $ROOT/.claude/"
fi

# Codex + Cursor native adapters — parity with Claude Code. Both read the shared
# .agents/skills payload, so gen.py runs from $AGENTS_DEST. Codex slash commands
# are global-only (Codex ignores project prompt dirs), so they land in ~/.codex.
if [ "$EMIT_CODEX" -eq 1 ] && command -v python3 >/dev/null 2>&1; then
  gen_adapters "$AGENTS_DEST/scripts/gen.py" --target codex --out "$ROOT" --home "$HOME" \
    && ok "generated Codex adapters ($ROOT/.codex/ + $HOME/.codex/prompts/fab7-sdlc-*.md)"
fi
if [ "$EMIT_CURSOR" -eq 1 ] && command -v python3 >/dev/null 2>&1; then
  gen_adapters "$AGENTS_DEST/scripts/gen.py" --target cursor --out "$ROOT" \
    && ok "generated Cursor adapters under $ROOT/.cursor/"
fi

# Enforcement hooks (Claude Code only). Written to settings.local.json — the
# personal, gitignored file — because hook commands carry absolute machine paths
# that must never land in the shared settings.json.
if [ "$HOOKS_CAPABLE" -eq 1 ] && [ "$INSTALL_HOOKS" -eq 1 ]; then
  if command -v python3 >/dev/null 2>&1; then
    if [ "$TARGET_CLAUDE" -eq 1 ]; then
      # Migrate: strip our entries from the legacy shared settings.json if a
      # pre-fix install put them there.
      [ -f "$CLAUDE_SETTINGS_LEGACY" ] && \
        python3 "$CLAUDE_DEST/scripts/manage_hooks.py" remove --settings "$CLAUDE_SETTINGS_LEGACY" --target claude >/dev/null 2>&1
      python3 "$CLAUDE_DEST/scripts/manage_hooks.py" add \
        --settings "$CLAUDE_SETTINGS" --skill-root "$CLAUDE_DEST" --target claude \
        && ok "installed enforcement hooks into $CLAUDE_SETTINGS"
    fi
    if [ "$EMIT_CODEX" -eq 1 ]; then
      python3 "$AGENTS_DEST/scripts/manage_hooks.py" add \
        --settings "$ROOT/.codex/hooks.json" --skill-root "$AGENTS_DEST" --target codex \
        && ok "installed Codex hooks into $ROOT/.codex/hooks.json"
      # Codex loads project-scoped hooks only for trusted projects.
      python3 "$AGENTS_DEST/scripts/manage_hooks.py" trust --home "$HOME" --project "$ROOT" \
        && ok "trusted project for Codex hooks (~/.codex/config.toml)"
    fi
    if [ "$EMIT_CURSOR" -eq 1 ]; then
      python3 "$AGENTS_DEST/scripts/manage_hooks.py" add \
        --settings "$ROOT/.cursor/hooks.json" --skill-root "$AGENTS_DEST" --target cursor \
        && ok "installed Cursor hooks into $ROOT/.cursor/hooks.json"
    fi
  else
    err "python3 not found — cannot install enforcement hooks"
  fi
fi

# Register this project into GLOBAL memory (~/.fab7/sdlc/registry.yaml) — the
# zero-dep structural-memory infrastructure core keeps (docs/extensions.md §9)
# so an extension can span every repo that uses fab7-sdlc. Skip for --global
# installs (those are the user-level home, not a project). Anything built on
# top of the registry is an extension's job, run when it is enabled/used.
if [ "$SCOPE" != "global" ] && command -v python3 >/dev/null 2>&1; then
  REG="$CLAUDE_DEST/scripts/registry.py"; [ -f "$REG" ] || REG="$ROOT/.agents/skills/fab7-sdlc/scripts/registry.py"
  if [ -f "$REG" ]; then
    TARGS=""; [ "$TARGET_CLAUDE" -eq 1 ] && TARGS="$TARGS --target claude"; [ "$TARGET_AGENTS" -eq 1 ] && TARGS="$TARGS --target agents"
    python3 "$REG" register --path "$ROOT" $TARGS >/dev/null \
      && ok "registered project in global memory (~/.fab7/sdlc/registry.yaml)"
  fi
fi

# ---------------------------------------------------------------------------
# Post-install checks and summary
# ---------------------------------------------------------------------------
if command -v python3 >/dev/null 2>&1; then
  FIRST="${DESTS[0]}"
  if python3 "$FIRST/scripts/validate_artifacts.py" --help >/dev/null 2>&1; then
    ok "validator OK (python3 $FIRST/scripts/validate_artifacts.py)"
  else
    err "validator failed a smoke test — gates will not be enforceable until fixed"
  fi
else
  say "${DIM}note: python3 not found — deterministic gate validation will be unavailable${RESET}"
fi

say ""
say "${BOLD}fab7-sdlc is installed.${RESET}"
[ "$TARGET_CLAUDE" -eq 1 ] && say "  Claude Code discovers it automatically (skills directory)."
[ "$EMIT_CODEX" -eq 1 ] && say "  Codex: delegate to .codex/agents/fab7-sdlc-*, run /fab7-sdlc-* (from ~/.codex/prompts)."
[ "$EMIT_CURSOR" -eq 1 ] && say "  Cursor: delegate to .cursor/agents/fab7-sdlc-*, run /fab7-sdlc-* commands; rule auto-loads."
[ "$HOOKS_CAPABLE" -eq 1 ] && [ "$INSTALL_HOOKS" -eq 1 ] && say "  Enforcement hooks active (write-scope guard + artifact validation)."
[ "$EMIT_CODEX" -eq 1 ] && [ "$INSTALL_HOOKS" -eq 1 ] && say "  Codex hooks need a trusted project — run /hooks in Codex to review & trust them."
# Sealed core: name no specific extension here — report whatever the scan finds
# enabled (extension names belong in runtime output, not core prose).
if command -v python3 >/dev/null 2>&1 && [ -f "${DESTS[0]}/scripts/extensions.py" ]; then
  # `|| EXT_SUMMARY=""`: a corrupt/unscannable extensions.yaml must never fail an
  # otherwise-complete install (set -euo pipefail would abort on a nonzero scan).
  EXT_SUMMARY="$(python3 "${DESTS[0]}/scripts/extensions.py" list 2>/dev/null | awk -F'\t' 'NF{printf "%s%s", (n++?", ":""), $1}')" || EXT_SUMMARY=""
  [ -n "$EXT_SUMMARY" ] && say "  Extensions enabled: $EXT_SUMMARY (docs/extensions.md §9; run /fab7-sdlc:<ext>:<command>)."
fi
[ "$TARGET_AGENTS" -eq 1 ] && say "  Agents-standard tools find it via AGENTS.md → .agents/skills/fab7-sdlc."
say "  Try: ${BOLD}Use fab7-sdlc to run the next lifecycle phase with gates and artifacts.${RESET}"
say "  Re-run this script to upgrade; add --uninstall to remove."
