---
name: fab7-sdlc-x-skills-discover
description: Discovery-provider binding for fab7-sdlc — searches the find-skills marketplace (npx skills / skills.sh) and installs approved skills so Scout can decorate personas. Use when looking for external skills to decorate a persona, running /fab7-sdlc:find-skills, or installing a skill a human approved at G_SKILLS_TRUST. Core keeps the trust gate, the skills manifest, and decoration attachment; this only supplies the provider.
---

# skills-discover (fab7-sdlc extension)

The **discovery provider** for the skill-decoration layer. Core (Scout's
`discover-skills`/`rank-skills`/`decorate-roles`, the `G_SKILLS_TRUST` gate, the
skills manifest, decoration attachment) is provider-neutral; this bundled
extension binds the [find-skills](https://github.com/vercel-labs/skills)
ecosystem — the `npx skills` CLI and the `https://skills.sh/` leaderboard — as
the default source of candidates. Swap or shadow this one extension to point
discovery at a different marketplace or an internal index.

It uses only the public contribution points a third party would, imports no core
module, and keeps any state under `.fab7/sdlc/x/skills-discover/` — never in the
extension folder.

## Commands (Scout)

| Command | Invocation | Does |
|---|---|---|
| `find-skills` | `/fab7-sdlc:find-skills "<query>"` | Search the marketplace + apply the provider quality pre-screen; return a ranked candidate set for `discover-skills` to propose. Proposes only — never installs, never writes the manifest. |
| `install-skill` | `/fab7-sdlc:install-skill <owner/repo@skill>` | Install one skill a human **already approved** at `G_SKILLS_TRUST` (`npx skills add`). Used by `decorate-roles`; refuses an unapproved skill. |

## The bootstrap rule (what stays core)

The trust machinery that vets extensions cannot itself live in an extension
(docs/extensions.md §9). So core keeps:

- **`G_SKILLS_TRUST`** — the human sign-off before any install.
- **The skills manifest** — `.fab7/sdlc/skills/manifest.yaml`, `--type
  skills-manifest`, and its enforced quality bar (`config/policy.yaml`).
- **Decoration attachment** — Ada attaches approved `decorations` to assignment
  packets.

This extension only **searches** and **installs**. Passing its quality pre-screen
makes a candidate *eligible to be proposed*; core re-checks the enforced bar and
a human decides. Enabling it changes no manifest shape and no gate.

## Engine

`{ext}/scripts/find_skills.py` runs the binding:
`search` (shells to `npx skills find`, then the provider quality pre-screen +
rank) and `install` (`npx skills add`). Provider defaults — marketplace,
leaderboard URL, the CLI commands, the default source allowlist and quality-bar
constants — live in `{ext}/config/find-skills.yaml`; env
`FAB7_SDLC_EXT_SKILLS_DISCOVER_INSTALL_MIN` / `_STARS_MIN` override the bar.

## Degraded path

When `npx` is missing (`requires_tools`, optional) the extension is **degraded**
(§7): the `discovery-provider` slot it fills reads empty and its slot-backed
decorations go dormant, so `discover-skills` takes its documented fallback and
records that discovery was done **by inspection only** — never a silent
fabrication of candidates (`find_skills.py search` returns `kept: []` on a
provider-CLI failure, never a masked pass). The same core-only floor applies when
the extension is simply disabled. Either way nothing else changes — the gate,
manifest, and attachment are core and always present.
