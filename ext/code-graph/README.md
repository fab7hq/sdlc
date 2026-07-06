# code-graph (fab7-sdlc extension)

Cross-repo code graph for fab7-sdlc: blast-radius write-scope checks, fan-in risk
evidence, cross-repo symbol search (`/fab7-sdlc:explore`), and cross-language
seam discovery. Bundled and default-enabled. Agent-facing knowledge lives in
[`skill/SKILL.md`](skill/SKILL.md); this file is the human walkthrough.

## Exploring across repositories

Every repository that installs `fab7-sdlc` registers itself in global memory
(`~/.fab7/sdlc/registry.yaml` — the zero-dep registry core keeps). This extension
links those repos into a unified workspace, so you can ask questions from any one
of them:

> /fab7-sdlc:explore how does token refresh work across our services

```mermaid
flowchart TD
    A[repoA] -->|install: register + symlink| W
    B[repoB] -->|install: register + symlink| W
    C[repoC] -->|install: register + symlink| W
    W["~/.fab7/sdlc/x/code-graph/workspace/"] -->|codegraph init · or built-in scan| G[("cross-repo superset<br/>~/.fab7/sdlc/x/code-graph")]
    Q["/fab7-sdlc:explore  &lt;question&gt;"] --> G
    G --> ANS["answer citing repo/path,<br/>defined-in vs used-by, across all repos"]
```

Under the hood the extension searches the index (which symbols are defined where,
and who uses them), preferring MCP servers and falling back to a portable scan.

Rebuild or explore the graph directly (the extension's engine, resolved at
`<skill>/ext/code-graph/scripts/graph.py`):

```bash
python3 <skill>/ext/code-graph/scripts/graph.py build --global
python3 <skill>/ext/code-graph/scripts/graph.py explore "how does X work"
```

## Strengthening single-repo governance

When enabled, the extension also strengthens core gates from its manifest
(`extension.yaml` `strengthens:`), so core consults it without naming it:

- **`G2_SCOPE`** — verifies write scopes by **blast radius**, catching
  overlapping modifications that path prefixes miss
  (`scripts/extensions.py decorations --target gate:G2_SCOPE --mode strengthen`).
- **`blast-radius`** — supplies a blast-radius command as impact/ripple evidence
  for risk scoring, scope derivation, and review
  (`scripts/extensions.py decorations --target evidence:blast-radius`).

See [`docs/extensions.md`](../../docs/extensions.md) §5.6 for the slot/strengthening
mechanism and §9 for the reference-extension roadmap.
