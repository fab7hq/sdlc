# Task: install-skill

**Persona:** Scout (Capability Scout)
**Phase:** discover, design
**Command:** `install-skill` (canonical `skills-discover:install-skill`)
**Output:** Installed skill at a recorded version; Worker Result Contract

## Purpose

The **install half of the provider binding** — wrap `npx skills add` for one
skill a human has already **approved** at `G_SKILLS_TRUST`. Core's
`decorate-roles` owns the decision, the persona mapping, and the manifest write;
this command only executes the marketplace install and reports the resolved
version. It never approves, never maps, never writes the skills manifest.

## Inputs

- One `owner/repo@skill` reference whose `trust_decision` is recorded `approved`
  in `.fab7/sdlc/skills/manifest.yaml` (verified by the caller, `decorate-roles`)
- The provider install command in `{ext}/config/find-skills.yaml` (`install_cmd`,
  default `npx skills add`)

## Preconditions

- A **human** recorded `G_SKILLS_TRUST` for this exact skill (decider + timestamp
  non-empty). Absent that record, this command must not run — installation is
  never inferred (docs/extensions.md §7).
- The `npx skills` CLI is available.

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. **Re-confirm approval.** Refuse to install unless the caller passes a skill
   whose recorded `trust_decision` is `approved` by a named human. This is a
   backstop, not the gate — the gate is `G_SKILLS_TRUST`, owned by core.
2. **Install.** Run the binding:
   `python3 {ext}/scripts/find_skills.py install <owner/repo@skill>`. The engine
   shells out to `npx skills add <owner/repo@skill>`. You may run
   `npx skills add <owner/repo@skill>` directly when you need raw CLI output.
3. **Report the resolved version.** Return the installed version/pin so
   `decorate-roles` can record it in the manifest entry. This command does not
   write the manifest.

## HALT / Blocking conditions

- The skill's `trust_decision` is not `approved` by a named human → **HALT**; do
  not install. That is `G_SKILLS_TRUST`'s call.
- The install fails or resolves an unexpected source → stop, report the
  discrepancy, and leave the skill uninstalled. Never silently retry against a
  different source.

## Output contract

- **Writes/updates:** installs the skill into the runtime via the provider CLI;
  writes nothing under `.fab7/sdlc/` (the manifest and decoration mapping are
  core's, written by `decorate-roles`).
- **Returns:** Worker Result Contract with the installed `ref`, resolved version,
  the command return code, and any discrepancy as an `open_decision`.

## Done when

- The approved skill is installed at a recorded version and the result is handed
  back to `decorate-roles`, or the install is refused/blocked with a reason and
  nothing was installed.
