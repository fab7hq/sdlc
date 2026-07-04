# Task: explore

**Persona:** Scout (Capability Scout)
**Phase:** any (cross-cutting query)
**Command:** `explore` (canonical `code-graph:explore`)
**Output:** Cross-repo symbol/usage evidence for the question; Worker Result Contract

## Purpose

Answer a "how/where does X work" question by querying the **cross-repo code
graph** — the global superset built from global memory (every repo that installed
fab7-sdlc). From any registered repo, `/fab7-sdlc:code-graph:explore <question>` enriches
the answer with where symbols are defined and how widely they are used **across
all repos**, not just the current one. Prose drifts; the graph does not.

## Inputs

- The natural-language question (symbol names, feature, or "where/what/how" ask)
- Global memory: the project registry (`~/.fab7/sdlc/registry.yaml`, core-owned,
  read as data) and the global superset DB (`~/.fab7/sdlc/x/code-graph/`)

## Preconditions

- At least one project is registered in global memory (any install registers
  itself). If none, `explore` returns empty and recommends installing/registering.

One query runs against a single graph that spans all repos. The extension
assembles that superset by **symlinking every registered repo into
`~/.fab7/sdlc/x/code-graph/workspace/`** (refreshable with
`python3 {ext}/scripts/graph.py workspace`), so codegraph can index them as one
tree — sibling repos indexed together under one workspace root.

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. **Ensure the workspace and superset are current.** Run
   `python3 {ext}/scripts/graph.py build --global` to (re)symlink all registered
   repos into `~/.fab7/sdlc/x/code-graph/workspace/`, rebuild the portable scan
   superset, and — when codegraph is installed — run `codegraph init` over that
   workspace so its SQLite spans every repo. (Skip the rebuild if the manifest's
   `built_at` is fresh enough.)
2. **Prefer codegraph's MCP** (spectrum's mechanism). If the `codegraph` MCP
   tools are wired (`codegraph install` — see `tasks/map-code.md`), call
   `codegraph_explore` with `query` = the user's question and `projectPath` =
   the workspace root (`~/.fab7/sdlc/x/code-graph/workspace/`). That returns verbatim
   source, call paths, and blast radius across all repos. Treat returned source
   as already read.
3. **Otherwise use the portable superset.** Run
   `python3 {ext}/scripts/graph.py explore "<question>"` (defaults to the global
   superset; auto-builds the scan index if missing). Each hit names the symbol,
   the repo/file(s) that **define** it, and its blast radius (who references it).
4. Synthesize the answer from the returned evidence. Make cross-repo links
   explicit: which repo defines a symbol and which other repos use it. Cite
   `repo/path` for every claim; do not assert what the graph did not show. For
   cross-language relations that share no symbols, rely on confirmed **seams**
   (`discover-seams`), not on AST edges.

## HALT / Blocking conditions

- No repos registered in global memory → return `blocked` with a note to install
  fab7-sdlc in the relevant repos (install registers them).
- The question needs source the graph cannot show (pure runtime/config) → say so;
  do not fabricate.

## Output contract

- **Writes/updates:** none (read-only query).
- **Returns:** Worker Result Contract summarizing the cross-repo findings, with
  `repo/path` citations in `findings` and any rebuild recommendation.

## Done when

- The question is answered from graph evidence with cross-repo `repo/path`
  citations, or `blocked` is returned when global memory is empty.
