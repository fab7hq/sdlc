"""STORY-011 — points registry + slot-vocabulary freeze.

`extensions.py points` is the machine-readable socket API (architecture §6/§7).
These tests pin: the registry is generated from the existing sources of truth
(no committed data file), every socket carries the six algebra facets, the
facets match the §7 catalog, the schema version is present (registry-as-API,
NFR-7), and the slot vocabulary froze on the ruled names (`blast-radius`, not
the legacy `risk.fan_in`).
"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402
import validate_artifacts as va  # noqa: E402

FIELDS = {"address", "modes", "exclusivity", "polarity", "min_tier", "arity"}


def _by_addr(reg):
    return {r["address"]: r for r in reg["sockets"]}


class TestPointsRegistryShape(unittest.TestCase):
    def test_schema_version_and_sockets(self):
        reg = ext.points_registry()
        self.assertEqual(reg["schema_version"], ext.POINTS_SCHEMA_VERSION)
        self.assertIsInstance(reg["sockets"], list)
        self.assertTrue(reg["sockets"])

    def test_every_socket_has_all_facets(self):
        for r in ext.points_registry()["sockets"]:
            self.assertEqual(set(r) & FIELDS, FIELDS, f"missing facet on {r}")
            self.assertIsInstance(r["modes"], list)
            self.assertTrue(r["modes"])
            self.assertIn(r["exclusivity"], {"additive", "exclusive"})
            self.assertIn(r["polarity"], {"fail-open", "fail-closed", None})
            self.assertIn(r["arity"], {"one", "many"})

    def test_deterministic(self):
        self.assertEqual(ext.points_rows(), ext.points_rows())

    def test_only_core_kinds_no_member_names(self):
        # Sealed core: addresses are core component kinds, never a member ext.
        # STORY-020 added template/phase/command (closes FOLLOWUP-EXT-8).
        allowed = {"persona", "gate", "checklist", "slot", "evidence",
                   "artifact", "config", "template", "phase", "command"}
        for r in ext.points_registry()["sockets"]:
            kind = r["address"].split(":", 1)[0]
            self.assertIn(kind, allowed, f"unexpected kind in {r['address']}")


class TestPointsMatchesCatalog(unittest.TestCase):
    """Facets match docs/architecture.md §6 sample + §7 catalog (AC3)."""

    def setUp(self):
        self.rows = _by_addr(ext.points_registry())

    def test_evidence_blast_radius_is_single_arity_exclusive(self):
        r = self.rows["evidence:blast-radius"]
        self.assertEqual(r["modes"], ["provide"])
        self.assertEqual(r["exclusivity"], "exclusive")
        self.assertEqual(r["polarity"], "fail-open")
        self.assertEqual(r["arity"], "one")            # AC3: blast-radius = one
        self.assertEqual(r["min_tier"], "1")

    def test_evidence_graph_anchor_is_additive_many(self):
        r = self.rows["evidence:lessons.graph_anchor"]
        self.assertEqual(r["modes"], ["provide"])
        self.assertEqual(r["arity"], "many")
        self.assertEqual(r["exclusivity"], "additive")

    def test_slot_discovery_provider(self):
        r = self.rows["slot:discovery-provider"]
        self.assertEqual(r["modes"], ["fill"])
        self.assertEqual(r["exclusivity"], "exclusive")
        self.assertEqual(r["polarity"], "fail-open")
        self.assertEqual(r["arity"], "one")

    def test_gate_socket_is_strengthen_fail_closed(self):
        r = self.rows["gate:G2_SCOPE"]
        self.assertEqual(r["modes"], ["strengthen"])
        self.assertEqual(r["polarity"], "fail-closed")
        self.assertEqual(r["min_tier"], "1")

    def test_persona_two_modes_two_tiers(self):
        r = self.rows["persona:test_architect"]
        self.assertEqual(r["modes"], ["add-command", "add-knowledge"])
        self.assertEqual(r["min_tier"], "1 / 0")       # §6 sample: persona:quinn
        self.assertIsNone(r["polarity"])

    def test_checklist_socket_is_append_items_t0(self):
        r = self.rows["checklist:story-dod"]
        self.assertEqual(r["modes"], ["append-items"])
        self.assertEqual(r["min_tier"], "0")

    def test_artifact_and_rubric_singleton_sockets(self):
        self.assertEqual(self.rows["artifact:*"]["modes"], ["register-type"])
        self.assertEqual(self.rows["config:risk-rubric"]["modes"], ["contribute-rule"])


class TestPointsGeneratedFromSources(unittest.TestCase):
    """Registry is derived at call time, never a committed data file (invariant)."""

    def test_personas_match_registry(self):
        roles = (va.load_data(va.REGISTRY) or {}).get("roles") or {}
        addrs = {r["address"] for r in ext.points_registry()["sockets"]
                 if r["address"].startswith("persona:")}
        self.assertEqual(addrs, {f"persona:{k}" for k in roles})

    def test_gates_match_skill_md_table(self):
        addrs = {r["address"].split(":", 1)[1] for r in ext.points_registry()["sockets"]
                 if r["address"].startswith("gate:")}
        # every gate the SKILL.md gate table names is a row
        for g in ("G0_PRECHECK", "G2_SCOPE", "G7_RELEASE",
                  "G_SKILLS_TRUST", "G_SKILL_EVOLUTION"):
            self.assertIn(g, addrs)

    def test_checklists_match_dir(self):
        addrs = {r["address"].split(":", 1)[1] for r in ext.points_registry()["sockets"]
                 if r["address"].startswith("checklist:")}
        self.assertEqual(addrs, set(ext._checklist_ids()))  # noqa: SLF001 - derivation is the contract
        self.assertIn("story-draft", addrs)


class TestSlotVocabularyFroze(unittest.TestCase):
    """The rename ruled by brian 2026-07-06: blast-radius, no legacy alias."""

    def test_known_evidence_slots_are_the_ruled_names(self):
        known = ext.known_evidence_slots()
        self.assertIn("blast-radius", known)
        self.assertIn("lessons.graph_anchor", known)
        self.assertNotIn("risk.fan_in", known)         # hard rename, no alias

    def test_legacy_key_reported_as_unknown(self):
        # A manifest still declaring the old key surfaces clearly (AC1).
        legacy = [{"name": "legacy-ext", "manifest": {"contributes": {"strengthens": [
            {"input": "risk.fan_in", "command": "x"}]}}}]
        found = ext.unknown_evidence_inputs(legacy)
        self.assertEqual(found, [("legacy-ext", "risk.fan_in")])

    def test_bundled_manifests_have_no_unknown_inputs(self):
        roots = [("bundled", os.path.join(ROOT, "ext"))]
        enabled = [e for e in ext.apply_enablement(ext.scan(roots), {}, {}) if e["enabled"]]
        self.assertEqual(ext.unknown_evidence_inputs(enabled), [])


class TestPointsCLI(unittest.TestCase):
    def _run(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = ext.main(argv)
        return rc, buf.getvalue()

    def test_json_carries_schema_version(self):
        rc, out = self._run(["points", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["schema_version"], ext.POINTS_SCHEMA_VERSION)
        self.assertTrue(any(r["address"] == "evidence:blast-radius" for r in data["sockets"]))

    def test_text_output_has_header_and_rows(self):
        rc, out = self._run(["points"])
        self.assertEqual(rc, 0)
        self.assertIn("schema v", out)
        self.assertIn("evidence:blast-radius", out)
        self.assertNotIn("risk.fan_in", out)           # vocabulary froze


if __name__ == "__main__":
    unittest.main()
