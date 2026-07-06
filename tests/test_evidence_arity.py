"""STORY-014 — evidence-slot arity: single-arity contest + materialized grant.

A single-arity evidence slot (`blast-radius`: two competing blast-radius numbers
are worse than none) is an EXCLUSIVE socket, so it contests + materializes exactly
like a flat alias (docs/extensions.md §5.6 / §4.3): two enabled providers → the
slot resolves to nobody until a human writes `evidence_grants:` in
`.fab7/sdlc/extensions.yaml`; a sole provider is auto-granted; grants are sticky
(a later provider is denied, never steals). Many-arity evidence
(`lessons.graph_anchor`) keeps name-order composition. Single-provider behavior is
byte-identical to before the arity layer (NFR-4 / AC5 parity).
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402


def br_ext(name, command=None):
    """A minimal enabled-extension dict providing the blast-radius evidence slot."""
    return {"name": name, "path": f"/abs/{name}",
            "manifest": {"name": name, "trust_tier": 1, "contributes": {"strengthens": [
                {"input": "blast-radius", "command": command or f"python3 {{ext}}/{name}.py {{paths}}"}]}}}


def anchor_ext(name):
    """Provider of the many-arity evidence slot lessons.graph_anchor."""
    return {"name": name, "path": f"/abs/{name}",
            "manifest": {"name": name, "trust_tier": 1, "contributes": {"strengthens": [
                {"input": "lessons.graph_anchor", "command": f"python3 {{ext}}/{name}.py"}]}}}


def resolver_for(enabled, config=None):
    """Build a Resolver the way load() does — grants + contest computed from config."""
    g, c, _d, _ch = ext.resolve_evidence_grants(enabled, config or {})
    return ext.Resolver(enabled, {}, {}, g, c), (g, c)


# --------------------------------------------------------------------------- #
# On-disk fixtures (for the load/persist/CLI end-to-end tests)
# --------------------------------------------------------------------------- #
def write_provider(root, name, slot="blast-radius"):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "extension.yaml"), "w", encoding="utf-8") as fh:
        fh.write(f"""
name: "{name}"
version: "0.1.0"
description: "d"
requires_core: ">=0.1"
trust_tier: 1
source: "acme/{name}@sha"
contributes:
  strengthens:
    - {{input: "{slot}", command: "python3 {{ext}}/g.py {{paths}}"}}
""")
    return d


def _roots(bundled):
    return [("bundled", bundled), ("user", "/nope-u"), ("project", "/nope-p")]


# --------------------------------------------------------------------------- #
# AC1 — arity enforcement at resolution
# --------------------------------------------------------------------------- #
class TestArityContest(unittest.TestCase):
    def test_two_providers_no_grant_contest_to_nobody(self):
        exts = [br_ext("code-graph"), br_ext("gitlab-graph")]
        grants, contested, denies, changed = ext.resolve_evidence_grants(exts, {})
        self.assertEqual(grants, {})           # nobody granted
        self.assertFalse(changed)
        self.assertEqual(contested, [("blast-radius", ["code-graph", "gitlab-graph"])])
        r, _ = resolver_for(exts)
        recs, is_contested = r.resolve_evidence("blast-radius")
        self.assertTrue(is_contested)
        self.assertEqual(recs, [])
        self.assertEqual(r.strengthens_inputs("blast-radius"), [])  # empty on contest

    def test_sole_provider_is_granted_and_resolves(self):
        exts = [br_ext("code-graph")]
        grants, contested, _d, changed = ext.resolve_evidence_grants(exts, {})
        self.assertEqual(grants, {"blast-radius": "code-graph"})
        self.assertTrue(changed)
        self.assertEqual(contested, [])
        r, _ = resolver_for(exts)
        recs, is_contested = r.resolve_evidence("blast-radius")
        self.assertFalse(is_contested)
        self.assertEqual([x["ext"] for x in recs], ["code-graph"])

    def test_same_extension_twice_is_not_a_contest(self):
        # One extension with two blast-radius entries is a single distinct provider.
        e = br_ext("code-graph")
        e["manifest"]["contributes"]["strengthens"].append(
            {"input": "blast-radius", "command": "python3 {ext}/other.py"})
        grants, contested, _d, _ch = ext.resolve_evidence_grants([e], {})
        self.assertEqual(grants, {"blast-radius": "code-graph"})
        self.assertEqual(contested, [])


# --------------------------------------------------------------------------- #
# AC3 — materialized grant resolves the contest; grants are sticky
# --------------------------------------------------------------------------- #
class TestMaterializedGrant(unittest.TestCase):
    def test_written_grant_resolves_contest(self):
        exts = [br_ext("code-graph"), br_ext("gitlab-graph")]
        cfg = {"evidence_grants": {"blast-radius": "gitlab-graph"}}
        grants, contested, denies, _ch = ext.resolve_evidence_grants(exts, cfg)
        self.assertEqual(grants["blast-radius"], "gitlab-graph")
        self.assertEqual(contested, [])
        # the losing provider is denied with a report line (like a contested alias)
        self.assertIn(("blast-radius", "code-graph", "already granted to gitlab-graph"), denies)
        r, _ = resolver_for(exts, cfg)
        self.assertEqual([x["ext"] for x in r.strengthens_inputs("blast-radius")], ["gitlab-graph"])

    def test_grant_is_sticky_new_provider_never_steals(self):
        # code-graph already holds the grant; enabling gitlab-graph later must NOT
        # contest it away — the newcomer is denied and the grant stays put.
        exts = [br_ext("code-graph"), br_ext("gitlab-graph")]
        cfg = {"evidence_grants": {"blast-radius": "code-graph"}}
        grants, contested, denies, changed = ext.resolve_evidence_grants(exts, cfg)
        self.assertEqual(grants["blast-radius"], "code-graph")
        self.assertEqual(contested, [])
        self.assertFalse(changed)
        self.assertIn(("blast-radius", "gitlab-graph", "already granted to code-graph"), denies)

    def test_load_materializes_sole_provider_then_stays_sticky(self):
        proj = tempfile.mkdtemp()
        os.makedirs(os.path.join(proj, ".fab7/sdlc"), exist_ok=True)
        bundled = tempfile.mkdtemp()
        write_provider(bundled, "code-graph")
        rs = _roots(bundled)
        # sole provider -> grant materialized into extensions.yaml
        ext.load(project_root=proj, roots=rs, persist=True)
        cfg = ext.load_config(proj)
        self.assertEqual(cfg.get("evidence_grants", {}).get("blast-radius"), "code-graph")
        # now a second provider appears; the materialized grant survives (sticky)
        write_provider(bundled, "gitlab-graph")
        resolver, report = ext.load(project_root=proj, roots=rs, persist=True)
        self.assertEqual(report["contested_evidence"], [])
        self.assertEqual([x["ext"] for x in resolver.strengthens_inputs("blast-radius")],
                         ["code-graph"])


# --------------------------------------------------------------------------- #
# AC4 — many-arity evidence unchanged; points rows show the enforced arity
# --------------------------------------------------------------------------- #
class TestManyArity(unittest.TestCase):
    def test_many_arity_composes_in_name_order(self):
        exts = [anchor_ext("zeta"), anchor_ext("alpha")]  # passed out of order
        grants, contested, _d, _ch = ext.resolve_evidence_grants(exts, {})
        self.assertEqual(grants, {})        # additive slots are not grant-tracked
        self.assertEqual(contested, [])
        r, _ = resolver_for(exts)
        recs, is_contested = r.resolve_evidence("lessons.graph_anchor")
        self.assertFalse(is_contested)
        self.assertEqual([x["ext"] for x in r.strengthens_inputs("lessons.graph_anchor")],
                         ["alpha", "zeta"])  # extension-name order

    def test_points_rows_report_enforced_arity(self):
        rows = {r["address"]: r["arity"] for r in ext.points_rows()}
        self.assertEqual(rows["evidence:blast-radius"], "one")
        self.assertEqual(rows["evidence:lessons.graph_anchor"], "many")
        # the enforcement reads the same CORE_SLOTS the registry publishes
        self.assertEqual(ext.single_arity_evidence_slots(), {"blast-radius"})


# --------------------------------------------------------------------------- #
# AC5 — single-provider parity: byte-identical to the pre-arity behavior
# --------------------------------------------------------------------------- #
class TestParity(unittest.TestCase):
    def _ref_all_providers(self, r, slot):
        """Pre-arity strengthens_inputs: every provider, name order (no arity)."""
        out = []
        for e in sorted(r._enabled, key=lambda x: x["name"]):
            for s in (e["manifest"].get("contributes") or {}).get("strengthens") or []:
                if isinstance(s, dict) and s.get("input") == slot and s.get("command"):
                    out.append({"ext": e["name"], "input": slot,
                                "command": r.expand(e, s["command"])})
        return out

    def test_single_provider_byte_identical(self):
        exts = [br_ext("code-graph")]
        r, _ = resolver_for(exts)
        self.assertEqual(json.dumps(r.strengthens_inputs("blast-radius")),
                         json.dumps(self._ref_all_providers(r, "blast-radius")))

    def test_bundled_resolver_unchanged(self):
        # The real bundled set (code-graph is the sole blast-radius provider).
        rs = [("bundled", os.path.join(ROOT, "ext"))]
        enabled = [e for e in ext.apply_enablement(ext.scan(rs), {}, {}) if e["enabled"]]
        r, _ = resolver_for(enabled)
        got = r.strengthens_inputs("blast-radius")
        self.assertEqual([x["ext"] for x in got], ["code-graph"])
        self.assertEqual(json.dumps(got), json.dumps(self._ref_all_providers(r, "blast-radius")))


# --------------------------------------------------------------------------- #
# FOLLOWUP-EXT-11 (STORY-027 AC6) — a contested single-arity evidence slot where
# one contender is degraded STAYS contested. An outage never picks a winner; the
# materialized grant remains the only resolution. The invariant holds because the
# contest is computed from manifest DECLARATIONS (resolve_evidence_grants), not
# live availability, and resolve_evidence checks the contested set BEFORE it
# filters records — so degrading a contender cannot collapse the contest.
# --------------------------------------------------------------------------- #
class TestContestedTimesDegraded(unittest.TestCase):
    def test_degrading_one_contender_does_not_pick_the_other(self):
        a = br_ext("code-graph")
        z = br_ext("gitlab-graph")
        grants, contested, _d, _ch = ext.resolve_evidence_grants([a, z], {})
        self.assertEqual(contested, [("blast-radius", ["code-graph", "gitlab-graph"])])
        # gitlab-graph goes degraded (its provide decoration is dormant)
        r = ext.Resolver([a, z], {}, {}, grants, contested, degraded={"gitlab-graph"})
        recs, is_contested = r.resolve_evidence("blast-radius")
        self.assertTrue(is_contested, "an outage must not resolve a contested slot")
        self.assertEqual(recs, [], "the healthy contender must NOT win by the other's outage")
        # the healthy contender's provide IS still live as a raw decoration — it is
        # the arity chokepoint (contest), not availability, that withholds it.
        self.assertTrue(r.decorations("evidence:blast-radius", mode="provide", ext="code-graph"))

    def test_materialized_grant_is_the_only_resolution(self):
        a = br_ext("code-graph")
        z = br_ext("gitlab-graph")
        cfg = {"evidence_grants": {"blast-radius": "code-graph"}}
        grants, contested, _d, _ch = ext.resolve_evidence_grants([a, z], cfg)
        self.assertEqual(contested, [])                       # a grant resolves it
        r = ext.Resolver([a, z], {}, {}, grants, contested, degraded={"gitlab-graph"})
        recs, is_contested = r.resolve_evidence("blast-radius")
        self.assertFalse(is_contested)
        self.assertEqual([x["ext"] for x in recs], ["code-graph"])   # the granted winner


# --------------------------------------------------------------------------- #
# AC1/AC2 — the CLI surfaces: contested exit codes + the scan report line
# --------------------------------------------------------------------------- #
class TestCLI(unittest.TestCase):
    def _patched_load(self, exts, config=None):
        """Return a fake load() bound to a two-provider set for main() to call."""
        resolver, (grants, contested) = resolver_for(exts, config)
        report = {"all": [dict(e, enabled=True, root_kind="bundled",
                               reason="x", tier=1) for e in exts],
                  "enabled": exts, "aliases": {}, "contested": [], "denies": [],
                  "slots": {}, "contested_slots": [],
                  "evidence_grants": grants, "contested_evidence": contested,
                  "evidence_denies": [], "unknown_inputs": []}

        def fake_load(*a, **k):
            return resolver, report
        return fake_load

    def _run(self, argv, exts, config=None):
        orig = ext.load
        ext.load = self._patched_load(exts, config)
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                rc = ext.main(argv)
        finally:
            ext.load = orig
        return rc, out.getvalue(), err.getvalue()

    def test_decorations_target_evidence_granted_exits_zero(self):
        # was `strengthens --input` (removed STORY-027) — the granted evidence slot
        # now resolves through `decorations --target evidence:<slot>`.
        exts = [br_ext("code-graph"), br_ext("gitlab-graph")]
        cfg = {"evidence_grants": {"blast-radius": "code-graph"}}
        rc, out, err = self._run(
            ["decorations", "--target", "evidence:blast-radius", "--json"], exts, cfg)
        self.assertEqual(rc, 0)
        self.assertEqual([x["ext"] for x in json.loads(out)], ["code-graph"])

    def test_decorations_target_evidence_contested_exits_nonzero(self):
        exts = [br_ext("code-graph"), br_ext("gitlab-graph")]
        rc, out, err = self._run(
            ["decorations", "--target", "evidence:blast-radius"], exts)
        self.assertEqual(rc, 1)
        self.assertIn("contested", err)

    def test_decorations_target_evidence_json_contested_exits_nonzero(self):
        exts = [br_ext("code-graph"), br_ext("gitlab-graph")]
        rc, out, err = self._run(
            ["decorations", "--target", "evidence:blast-radius", "--json"], exts)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out), [])

    def test_scan_reports_contested_evidence_line(self):
        exts = [br_ext("code-graph"), br_ext("gitlab-graph")]
        rc, out, err = self._run(["scan"], exts)
        self.assertEqual(rc, 0)
        self.assertIn("evidence slot 'blast-radius' contested", err)
        self.assertIn("code-graph", err)
        self.assertIn("gitlab-graph", err)
        self.assertIn("evidence_grants", err)


if __name__ == "__main__":
    unittest.main()
