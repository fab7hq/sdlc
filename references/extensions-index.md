# Extensions Index

Machine-generated roster of **bundled, enabled** extensions — the one place Ada
consults at `G0_PRECHECK` to learn which extension commands exist without any
core prose changing. Regenerate with `scripts/gen.py`; CI drift-checks it with
`scripts/gen.py --check`.

This committed roster is a pure function of the repo (the bundled `ext/` root
only) — it is deterministic across clones and carries no absolute paths. At
install/scan time the installed copy is additionally enriched with any
user-installed (`~/.fab7/sdlc/ext/`) and explicitly-enabled project extensions.

<!-- gen:begin extensions-index -->
| Extension | Commands | Purpose |
|---|---|---|
| `code-graph` | `/fab7-sdlc:explore`, `/fab7-sdlc:map-code`, `/fab7-sdlc:discover-seams` | Cross-repo code graph: blast-radius scopes, /fab7-sdlc:explore, seams |
| `skills-discover` | `/fab7-sdlc:find-skills`, `/fab7-sdlc:install-skill` | Discovery provider: binds the find-skills marketplace so Scout can propose decorations |
<!-- gen:end extensions-index -->
