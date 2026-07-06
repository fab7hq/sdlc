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
- **`blast-radius`.** `graph.py blast-radius <paths>` fills the dormant
  blast-radius evidence slot: how far a change reaches.

## Degraded path

When the external provider `codegraph` is missing (`requires_tools`, optional)
the extension is **degraded** (§7): its `G2_SCOPE` blast-radius disjointness
check is skipped-with-log (the gate keeps its core floor — path-prefix
disjointness — never a silent pass) and the `blast-radius` evidence slot reads
empty, so consumers take the documented fallback. Commands stay invocable and
report the gap themselves; the built-in `scan` engine still answers
`blast-radius`/`disjoint` locally, so the graph never silently disappears.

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

### Seams Manifest template

Output of `discover-seams`: cross-repo connections that live in no AST (shared
DB tables, request-path strings, queue topics, RPC stubs). A seam becomes a
governing invariant only on human confirmation — `confirmed` requires a recorded
`trust_decision.decided_by` (the `G_SKILLS_TRUST` pattern), enforced by
`{ext}/scripts/validate_seams.py`. Every seam cites the concrete evidence it was
inferred from.

```yaml
version: 1
discovered_at: "YYYY-MM-DDTHH:MM:SSZ"
seams:
  - id: "verdict-enum"
    kind: "shared-db"        # shared-db | http | grpc | pubsub | websocket | other
    endpoints: ["core/Verdict", "backend/VerdictEnum"]
    evidence:                # non-empty; file:line or table/route citations only
      - "core/verdict.go:12 defines Verdict (ALLOW=0..HALT=4)"
      - "backend/verdict.enum.ts:3 defines VerdictEnum with the same integers"
    status: "proposed"       # proposed | confirmed | rejected
    trust_decision:
      decided_by: null       # named human; required before confirmed
      decided_at: null
      rationale: null
    invariant: null          # filled on confirmation; mirrored to memory/invariants.yaml
```
