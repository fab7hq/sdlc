---
name: fab7-sdlc-x-code-graph
description: Cross-repo code graph for fab7-sdlc — blast-radius write-scope checks, fan-in risk, cross-repo symbol search (/fab7-sdlc:code-graph:explore), and cross-language seam discovery. Use when reasoning about what a change impacts, whether two write scopes collide, where a symbol is defined/used across repos, or which invariants connect services that share no code.
---

# code-graph (fab7-sdlc extension)

Structural memory for the SDLC. The graph is a **reference, not a single tool**:
build is pluggable (codegraph / scip / ctags / built-in `scan`), query is
normalized and always available. It is a bundled extension — it uses only the
public contribution points a third party would, imports no core module, and
keeps all state under `.fab7/sdlc/x/code-graph/` (project) and
`~/.fab7/sdlc/x/code-graph/` (cross-repo superset).

## Commands (Scout)

| Command | Invocation | Does |
|---|---|---|
| `map-code` | `/fab7-sdlc:code-graph:map-code` | Build/refresh the project graph; record it in the ledger `graph` block. |
| `explore` | `/fab7-sdlc:code-graph:explore <question>` | Cross-repo symbol search over the global superset: where a symbol is defined and how widely it is used. |
| `discover-seams` | `/fab7-sdlc:code-graph:discover-seams` | Recover cross-language seams (shared tables, request paths, RPC) that live in no AST; proposed, human-confirmed. |

(While core still ships these commands, the short `/fab7-sdlc:explore` alias stays
core's; the canonical `code-graph:` forms above always work.)

## What it strengthens

- **`G2_SCOPE` blast-radius disjointness.** Two stories editing different
  directories still collide if one defines a symbol the other calls —
  `graph.py disjoint --a … --b …` sees what path prefixes cannot.
- **`risk.fan_in`.** `graph.py blast-radius <paths>` fills the dormant fan-in
  evidence slot: how far a change reaches.

## Engine

`{ext}/scripts/graph.py` runs the queries. The engine is chosen at enable
(`engine` setup question; env `FAB7_SDLC_EXT_CODE_GRAPH_ENGINE` overrides) and
recorded in `.fab7/sdlc/x/code-graph/engine`; `none` disables the graph and
downstream personas fall back to path-prefix behavior. External providers
(codegraph) run only at the global level over the symlink workspace, never
per-repo.

## Artifacts

- `.fab7/sdlc/x/code-graph/index.json` / `manifest.yaml` — the normalized index.
- `.fab7/sdlc/x/code-graph/seams.yaml` — proposed/confirmed seams
  (`code-graph:seams`, validated by `{ext}/scripts/validate_seams.py`).
