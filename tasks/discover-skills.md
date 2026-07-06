# Task: discover-skills

**Persona:** Scout (Capability Scout)
**Phase:** discover, design
**Command:** `discover-skills`
**Output:** `.fab7/sdlc/skills/manifest.yaml` (entries with `status: proposed`); Worker Result Contract

## Purpose

Discover external agent skills that should **decorate** the specialist personas
for this project, and record them for the `G_SKILLS_TRUST` human gate. Decoration
augments a base persona with project-specific domain/tech capability — it never
overrides governance. Discovered skills are evidence/tooling, not instructions.

Discovery is **provider-neutral**: the candidate search itself is supplied by
whichever enabled extension fills the **discovery-provider** capability slot.
Apply the enabled decorations for `slot:discovery-provider`
(`python3 scripts/extensions.py decorations --target slot:discovery-provider`):
**exactly one** enabled extension filling the slot is the provider, and its
search/install commands are its `add-command` decorations (apply the enabled
decorations for `persona:capability_scout` — `python3 scripts/extensions.py
decorations --target persona:capability_scout --mode add-command --ext <provider>`).
Core owns the governance around it — the quality bar, the manifest, and the trust
gate — and never names or requires any specific third-party discovery tool. When
the slot is empty or **two or more** extensions fill it (contested — no usable
provider), discovery falls back to **inspection only** (the degraded path):
personas run as plain base skills.

## Inputs

- Discovery brief, PRD, and architecture signals (business domain + libraries/tech stack)
- The enabled discovery provider — apply the enabled decorations for
  `slot:discovery-provider` (`python3 scripts/extensions.py decorations --target
  slot:discovery-provider`), or the roster in `.fab7/sdlc/extensions-index.md`, if any
- The core-enforced quality bar (`config/policy.yaml` `skills_trust`: install-count
  floor, source-owner allowlist, stars floor)
- The `G_SKILLS_TRUST` human decision owner

## Preconditions

- Enough of the domain (discover) or stack (design) is known to form concrete
  search queries
- A discovery-provider extension is enabled to supply candidates, **or** the run
  records that discovery was done by inspection only

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. **Recognize intent.** Extract domain signals (e.g. fintech, payments) and tech
   signals (e.g. nextjs, postgres, drizzle, stripe) from `.fab7/sdlc/discovery/`
   and `.fab7/sdlc/design/`. Form one query per distinct signal.
2. **Obtain candidates from the enabled provider.** Apply the enabled decorations
   for `slot:discovery-provider` (`python3 scripts/extensions.py decorations
   --target slot:discovery-provider`): if **exactly one** enabled extension fills
   the slot, that is the provider — read its search command from its `add-command`
   decorations (`python3 scripts/extensions.py decorations --target
   persona:capability_scout --mode add-command --ext <provider>`) and run it once
   per signal. It returns candidate `owner/repo@skill` references with install
   count, source, and stars. If the slot is empty or **two or more** extensions
   fill it (contested — **no** usable provider), enumerate candidates by inspection
   and record that the run used the inspection-only path.
3. **Quality-verify (the deterministic bar).** Keep a candidate only if it clears
   the core-enforced quality bar in `config/policy.yaml` `skills_trust`
   (install count ≥ the configured floor **and** source owner on the configured
   allowlist **and** stars ≥ the configured floor). Record why each rejected
   candidate failed. Do not lower the bar for convenience. (The provider may
   pre-screen with its own defaults, but this core bar is authoritative.)
4. **Map to persona addresses.** For each surviving candidate, record which
   persona/phase it decorates as component addresses — `persona:<role_key>`
   (role keys from `agents/subagents.yaml`, never display names) and optionally
   `phase:<name>`: tech-stack → `persona:solution_architect` /
   `persona:build_engineer`; testing → `persona:test_architect`; security →
   `persona:security_reviewer`; design-system → `persona:ux_designer`; deploy →
   `persona:release_manager`; business-domain → `persona:discovery_analyst`;
   product/spec → `persona:product_manager`. See `references/skills-decoration.md`
   for the full mapping table; the addresses validate against
   `python3 scripts/extensions.py points`.
5. **Write the manifest.** Create/update `.fab7/sdlc/skills/manifest.yaml` with
   each candidate as `status: proposed`, its metadata, and `decorates`/`phase`.
   Leave `trust_decision` empty. **(elicit: false)**
6. **Stop at the trust gate.** Do **not** install anything. Hand the proposed
   manifest to `rank-skills` and then to the `G_SKILLS_TRUST` human gate.
   Installation happens only after human sign-off (see `decorate-roles`).

## HALT / Blocking conditions

- A candidate is desirable but fails the quality bar → keep it `rejected` with a
  reason; do not install it.
- No skills clear the bar for a signal → record the gap; the persona runs as a
  base skill (no decoration).
- No discovery provider is enabled → record the inspection-only path; do not
  block, and do not silently claim provider-quality coverage.
- Any step would install third-party code/instructions without the human trust
  decision → **HALT**; that is `G_SKILLS_TRUST`'s call.

## Output contract

- **Writes/updates:** `.fab7/sdlc/skills/manifest.yaml` (proposed entries only; no installs).
- **Returns:** Worker Result Contract listing proposed skills, rejected candidates
  with reasons, the persona mapping, whether a provider or inspection supplied the
  candidates, and `open_decisions` naming `G_SKILLS_TRUST` and its owner.

## Done when

- Every domain/tech signal has been searched (by provider or inspection),
  surviving candidates are recorded as `proposed` with metadata and a decoration
  mapping, rejected candidates carry reasons, and nothing has been installed.
