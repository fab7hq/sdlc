# Task: find-skills

**Persona:** Scout (Capability Scout)
**Phase:** discover, design
**Command:** `find-skills` (canonical `skills-discover:find-skills`)
**Output:** Quality-screened, ranked candidate set (proposed skills) for `discover-skills` to record; Worker Result Contract

## Purpose

The **discovery-provider binding**. Search the [find-skills](https://github.com/vercel-labs/skills)
marketplace (the `npx skills` CLI + the `https://skills.sh/` leaderboard) for
external skills that could **decorate** a persona, apply the provider's
deterministic quality pre-screen, and hand a ranked candidate set back to
core's `discover-skills`. This command is the only place the find-skills
ecosystem is named or invoked — core stays provider-neutral (docs/extensions.md
§9 bootstrap rule). It **proposes**; it never installs, never writes the skills
manifest, and never resolves `G_SKILLS_TRUST` — those stay core.

## Inputs

- Domain/tech signals from `discover-skills` (one query per distinct signal)
- The provider defaults in `{ext}/config/find-skills.yaml` (marketplace,
  leaderboard URL, the `npx skills` search/install commands, and the provider's
  default source-reputation allowlist + quality-bar constants)
- The core-enforced quality bar (`config/policy.yaml` `skills_trust`) and the
  `G_SKILLS_TRUST` decision owner — for context only; core re-checks them

## Preconditions

- The `npx skills` CLI is available, or this command records that discovery must
  fall back to inspection only (the core-only degraded path)
- Enough of the domain (discover) or stack (design) is known to form concrete
  queries

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. **Check the leaderboard.** Review the provider leaderboard
   (`{ext}/config/find-skills.yaml` `leaderboard_url`, default
   `https://skills.sh/`) for high-install skills matching each signal before
   searching broadly.
2. **Search + pre-screen.** For each signal run the binding:
   `python3 {ext}/scripts/find_skills.py search "<query>" [--owner <owner>]`.
   The engine shells out to `npx skills find`, then applies the provider quality
   pre-screen (install count, source allowlist, stars from
   `{ext}/config/find-skills.yaml`) and ranks the survivors. You may run the raw
   `npx skills find "<query>"` directly when you need the unfiltered list.
3. **Record why each candidate was kept or rejected.** The engine returns
   `{kept, rejected}` with a `rejected_reason` per drop. Do not lower the bar for
   convenience — passing the provider screen only makes a candidate *eligible to
   be proposed*, not trusted.
4. **Hand back to core.** Return the ranked `kept` set (with `source`,
   `install_count`, `stars`, and the persona each would decorate) to
   `discover-skills`, which writes them to `.fab7/sdlc/skills/manifest.yaml` as
   `status: proposed` and routes them to the `G_SKILLS_TRUST` human gate.

## HALT / Blocking conditions

- The provider CLI is absent → record `provider unavailable`; discovery falls
  back to inspection only. Do not block the lifecycle.
- A candidate is desirable but fails the pre-screen → return it under `rejected`
  with its reason; never propose it as trusted.
- Any step would install a skill or write the manifest → **HALT**; this command
  only searches. Installation is `install-skill` after `G_SKILLS_TRUST`; the
  manifest is core's (`discover-skills`).

## Output contract

- **Writes/updates:** nothing durable — this command only searches and screens.
  State, if cached, would live under `.fab7/sdlc/x/skills-discover/` (§4.5), never
  in the extension folder and never in the core skills manifest.
- **Returns:** Worker Result Contract with the ranked candidate set, the rejected
  candidates with reasons, the provider used, and `open_decisions` naming
  `G_SKILLS_TRUST` and its owner.

## Done when

- Every signal has been searched, survivors are ranked and screened with per-
  candidate reasons, nothing was installed or written to the manifest, and the
  candidate set is returned for `discover-skills` to record as `proposed`.
