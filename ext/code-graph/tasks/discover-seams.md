# Task: discover-seams

**Persona:** Scout (Capability Scout)
**Phase:** discover, design (re-run when a new cross-repo connection appears)
**Command:** `discover-seams` (canonical `code-graph:discover-seams`)
**Output:** `.fab7/sdlc/x/code-graph/seams.yaml` (status: proposed); Worker Result Contract

## Purpose

Recover the cross-repo **seams** that live in no AST — the connections between
services written in different languages, joined only by request-path strings,
shared database table names, queue/topic names, or RPC stubs. These are exactly
the invariants that break silently and that no single code graph can show. A
confirmed seam becomes a named invariant John/Sam/Devin must respect.

A two-stage discovery: **deterministic evidence first, then LLM inference that
may use ONLY that evidence and must cite it.**

## Inputs

- The built code graph / normalized index (from `map-code`) and the repo(s)
- For multi-repo, the registered repos in the global workspace
- Any existing `.fab7/sdlc/x/code-graph/seams.yaml` (append; mark superseded entries)

## Preconditions

- `map-code` has run (a graph or scan index exists to derive evidence from)
- The `G_SKILLS_TRUST` decision owner is known (a seam becomes an invariant only
  on human confirmation)

## Procedure (SEQUENTIAL — do not proceed until the current step is complete)

1. **Gather evidence deterministically** (no repo-specific assumptions): per
   repo, its languages, routes, client symbols, protocol-surface hints
   (HTTP/gRPC/WebSocket/pub-sub/GraphQL), and which DB tables it *defines* vs.
   *references*. A shared table = defined in one repo and referenced in another.
   Use `python3 {ext}/scripts/graph.py symbols <path>` and `explore` to ground
   the evidence in the normalized index.
2. **Infer relations with an LLM** from that evidence bundle only. The model
   returns protocol-typed seams (source, target, protocol, relation) and MUST
   cite the specific evidence for each; it may never invent a service, protocol,
   or table not implied by the evidence.
3. Write each seam to `.fab7/sdlc/x/code-graph/seams.yaml` with `status: proposed`,
   non-empty `evidence`, and a null `trust_decision`.
4. Field-check: `python3 {ext}/scripts/validate_seams.py
   .fab7/sdlc/x/code-graph/seams.yaml`. Emit `seam_proposed` telemetry.
5. Return the Worker Result Contract; list proposed seams in `findings` and the
   `G_SKILLS_TRUST` confirmation owner in `open_decisions`. **HALT** — do not
   confirm seams yourself.

## Confirmation (human-gated — NOT part of this task)

A human reviews each proposed seam and records `trust_decision`; only then does
`status` become `confirmed` and the seam's `invariant` get mirrored into
`.fab7/sdlc/memory/invariants.yaml` (`source: seam`). The validator requires a
recorded decider before any seam is `confirmed`.

## HALT / Blocking conditions

- No graph/index exists → `blocked`; run `map-code` first.
- The LLM proposes a seam without citable evidence → drop it; never record an
  uncited seam.
- Confirmation is requested but no human owner is available → leave `proposed`.

## Output contract

- **Writes/updates:** `.fab7/sdlc/x/code-graph/seams.yaml` (proposed seams with
  cited evidence), validator-clean.
- **Returns:** Worker Result Contract with proposed seams, their evidence, and
  the human confirmation owner in `open_decisions`.

## Done when

- Proposed seams are recorded with non-empty cited evidence, the validator
  passes, none are self-confirmed, and the result contract names the
  `G_SKILLS_TRUST` owner for confirmation.
