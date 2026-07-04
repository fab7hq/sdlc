# Task: map-code

**Persona:** Scout (Capability Scout)
**Phase:** discover, design (re-run at plan/build when scope reveals new code)
**Command:** `map-code` (canonical `code-graph:map-code`)
**Output:** `.fab7/sdlc/x/code-graph/manifest.yaml` + ledger `graph` block; Worker Result Contract

## Purpose

Build or refresh the project's **code graph** — structural memory that later
phases query for blast radius (write scopes), fan-in (risk), and sink flows
(security). The graph is a **reference, not a single tool**: `map-code` uses the
engine chosen at enable (the extension's `engine` setup answer; env
`FAB7_SDLC_EXT_CODE_GRAPH_ENGINE` overrides), falls through to the next available
provider, and always lands on the built-in `scan` provider so the graph works
with no external CLI. It never hard-fails.

## Inputs

- The project root (and, for multi-repo, the registered repos in global memory)
- The preferred engine (`.fab7/sdlc/x/code-graph/engine`; env
  `FAB7_SDLC_EXT_CODE_GRAPH_ENGINE` overrides) and the provider registry
  `{ext}/config/graph-providers.yaml`
- Any existing `.fab7/sdlc/x/code-graph/manifest.yaml` (this may be a refresh)

## Preconditions

- None hard. If the preferred engine is `none`, the graph is **disabled** —
  record that and skip; downstream personas fall back to path-prefix behavior.
- Installing an external provider's CLI is a third-party install → gated by
  `G_SKILLS_TRUST`, like any decoration. Never auto-install.

### codegraph provider — setup responsibilities (Linux/macOS)

codegraph has three steps; the extension runs only the last one, because the
first two are system-level / supply-chain actions the human must approve
(`G_SKILLS_TRUST`):

1. **Install the CLI** (human) and 2. **wire the agent** (human) — follow the
   official installation guide at <https://github.com/colbymchenry/codegraph>.
   Wiring the agent connects the CodeGraph **MCP server** (its `codegraph_explore`
   query tools); installing the CLI alone does not. The extension points the user
   to the guide and never runs these itself.
3. **Build the project graph** (extension): `map-code` runs `codegraph init` over
   the global workspace; on failure it falls back to the built-in `scan`.

Note the two query paths: once step 2 is done the **agent** queries codegraph
directly via its MCP tools; graph.py's portable `blast-radius`/`disjoint` always
use the normalized `scan` index, so structural gates work even before/without
codegraph.

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. Resolve the preferred engine. If `none`, write `graph.status: disabled` to
   the ledger and return — do not build.
2. Build via `python3 {ext}/scripts/graph.py build [--provider <name>] --root <root>`.
   graph.py tries the preferred/available provider and falls back to `scan`;
   it always also writes the normalized `.fab7/sdlc/x/code-graph/index.json` so
   queries are portable regardless of which provider indexed.
3. Read back `.fab7/sdlc/x/code-graph/manifest.yaml` (provider, built_at, status,
   symbols/files indexed).
4. Record the graph state in the ledger's top-level `graph` block: `db_path`,
   `built_at`, `provider`, `status` (`fresh | stale | unavailable | disabled`).
   Ada owns the ledger write.
5. Emit telemetry and return. Freshness is optional `G0_PRECHECK` evidence — a
   stale or unavailable graph is flagged, never silently trusted.

## HALT / Blocking conditions

- The chosen external provider's CLI is absent and the user asked specifically
  for it (not `scan`) → record `unavailable`, note the install command, and fall
  back to `scan` for queries; do not block the lifecycle on it.
- A registered repo is not present on disk → note it; the workspace assembly
  skips missing repos rather than blocking.

## Output contract

- **Writes/updates:** `.fab7/sdlc/x/code-graph/manifest.yaml`,
  `.fab7/sdlc/x/code-graph/index.json`, and the ledger `graph` block (via Ada).
- **Returns:** Worker Result Contract with the provider used, counts, graph
  status, and whether a fallback occurred.

## Done when

- The graph manifest and normalized index exist (or the graph is recorded
  `disabled`/`unavailable` with a reason), the ledger `graph` block reflects it,
  and the result contract names the provider actually used.
