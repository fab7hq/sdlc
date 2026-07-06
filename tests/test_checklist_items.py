"""STORY-019 (V2-M3 / FR-9) — checklist `append-items` consumed.

An enabled extension may append items to a content gate's checklist. This proves
the guarantees `tasks/execute-checklist.md` relies on:

  * AC4 — a manifest naming a checklist id that is not a real checklist socket
    fails validation with a named reason (registry lookup, already enforced by
    `check_decoration`; locked in here).
  * AC5 — an `append-items` payload is statically validated: `items` is a
    NON-EMPTY list of strings (or `{item, evidence}` mappings). A fixture manifest
    exercises both the accept and the reject paths through `--type extension`.
  * AC3/AC6 — appended items compose after core items in extension-name order,
    and a DEGRADED extension's checklist items are still resolved (knowledge, not
    execution — `append-items` is not a capability-claiming mode, so it never goes
    dormant), unlike `strengthen`/`fill`/`provide`.

Two seams: whole manifests through `validate_one` (the accept/reject the sugar key
can express) AND the `Resolver.decorations` query the task consumes.
"""
import os
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402
import validate_artifacts as va  # noqa: E402


def _write(text):
    fd, p = tempfile.mkstemp(suffix=".yaml")
    with os.fdopen(fd, "w") as fh:
        fh.write(textwrap.dedent(text))
    return p


def check(text):
    """Validate a whole extension manifest through the real `--type extension`
    seam (the PostToolUse / gate path), returning the list of problems."""
    return va.validate_one(_write(text), "extension")


def _manifest(name, checklists, tier=1):
    """An enabled-extension dict carrying only a `contributes.checklists` block."""
    return {"name": name, "path": f"/abs/{name}", "tier": tier,
            "root_kind": "bundled", "enabled": True, "reason": "x",
            "manifest": {"name": name, "trust_tier": tier,
                         "contributes": {"checklists": checklists}}}


# A real checklist socket id (points registry auto-discovers checklists/*.md).
REAL_ID = "story-dod"


# --------------------------------------------------------------------------- #
# AC4 — a manifest naming an unknown checklist id fails with a named reason
# --------------------------------------------------------------------------- #
class TestUnknownChecklistId(unittest.TestCase):
    def test_unknown_id_rejected_named(self):
        problems = check(f"""
            name: "myext"
            version: "0.1.0"
            description: "d"
            requires_core: ">=0.1"
            trust_tier: 1
            source: "a/myext@sha"
            contributes:
              checklists:
                - {{name: "not-a-real-checklist", items: ["x"]}}
        """)
        hit = [p for p in problems
               if "checklist:not-a-real-checklist" in p and "not a known socket" in p]
        self.assertTrue(hit, problems)

    def test_real_id_is_a_known_socket(self):
        # sanity: the id set is auto-discovered, so a real checklist passes AC4.
        addrs = {r["address"] for r in ext.points_rows()}
        self.assertIn(f"checklist:{REAL_ID}", addrs)


# --------------------------------------------------------------------------- #
# AC5 — item-shape validation (accept + reject), record level and manifest level
# --------------------------------------------------------------------------- #
class TestItemShapeRecordLevel(unittest.TestCase):
    def _problems(self, items):
        return ext.check_manifest(_manifest("myext", [{"name": REAL_ID, "items": items}])["manifest"])

    def test_accept_string_items(self):
        self.assertEqual(self._problems(["Threat model updated", "Rollback tested"]), [])

    def test_accept_mapping_items_with_evidence(self):
        self.assertEqual(
            self._problems([{"item": "Threat model updated", "evidence": "STRIDE table"},
                            {"item": "no-evidence item is fine"}]), [])

    def test_reject_empty_list(self):
        self.assertTrue(any("non-empty list" in p for p in self._problems([])))

    def test_reject_non_list(self):
        # normalize keeps a truthy scalar verbatim; a non-list `items` is rejected.
        self.assertTrue(any("non-empty list" in p for p in self._problems("just a string")))

    def test_reject_non_string_scalar_item(self):
        self.assertTrue(any("item 0 must be a string or a mapping" in p
                            for p in self._problems([123])))

    def test_reject_empty_string_item(self):
        self.assertTrue(any("item 1 is an empty string" in p
                            for p in self._problems(["ok", "   "])))

    def test_reject_mapping_without_item_key(self):
        self.assertTrue(any("requires a non-empty string `item`" in p
                            for p in self._problems([{"evidence": "x"}])))

    def test_reject_non_string_evidence(self):
        self.assertTrue(any("`evidence` hint must be a string" in p
                            for p in self._problems([{"item": "ok", "evidence": 5}])))

    def test_unknown_id_reports_one_line_not_two(self):
        # a bad checklist id short-circuits the payload check: one clear reason.
        problems = ext.check_manifest(
            _manifest("myext", [{"name": "bogus", "items": []}])["manifest"])
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("not a known socket", problems[0])


class TestItemShapeManifestLevel(unittest.TestCase):
    def test_accept_path_through_validate_one(self):
        problems = check(f"""
            name: "myext"
            version: "0.1.0"
            description: "d"
            requires_core: ">=0.1"
            trust_tier: 1
            source: "a/myext@sha"
            contributes:
              checklists:
                - name: "{REAL_ID}"
                  items:
                    - "Threat model updated for the new sink"
                    - {{item: "Rollback rehearsed", evidence: "release record"}}
        """)
        self.assertEqual([p for p in problems if "append-items" in p or "checklist:" in p],
                         [], problems)

    def test_reject_path_through_validate_one(self):
        problems = check(f"""
            name: "myext"
            version: "0.1.0"
            description: "d"
            requires_core: ">=0.1"
            trust_tier: 1
            source: "a/myext@sha"
            contributes:
              checklists:
                - {{name: "{REAL_ID}", items: []}}
        """)
        self.assertTrue(any("non-empty list" in p for p in problems), problems)


# --------------------------------------------------------------------------- #
# AC3 / AC1 — appended items compose in extension-name order (after core items,
# which the runner reads from checklists/<name>.md; the query is the append tail)
# --------------------------------------------------------------------------- #
class TestCompositionOrder(unittest.TestCase):
    def test_extension_name_order(self):
        zeta = _manifest("zeta-ext", [{"name": REAL_ID, "items": ["z-item"]}])
        acme = _manifest("acme-ext", [{"name": REAL_ID, "items": ["a-item"]}])
        # constructed in a deliberately non-sorted order; the Resolver sorts by name
        r = ext.Resolver([zeta, acme], {})
        recs = r.decorations(f"checklist:{REAL_ID}", mode="append-items")
        self.assertEqual([x["ext"] for x in recs], ["acme-ext", "zeta-ext"])
        self.assertEqual(recs[0]["payload"]["items"], ["a-item"])


# --------------------------------------------------------------------------- #
# AC6 — a degraded extension's checklist items are STILL resolved (knowledge,
# not execution): append-items is not a capability-claiming mode
# --------------------------------------------------------------------------- #
class TestDegradedStillAppends(unittest.TestCase):
    def _ext(self, name, degraded):
        e = _manifest(name, [{"name": REAL_ID, "items": [f"{name}-item"]}])
        e["degraded"] = degraded
        return e

    def test_degraded_ext_items_still_live(self):
        healthy = self._ext("healthy-ext", degraded=False)
        broken = self._ext("broken-ext", degraded=True)
        r = ext.Resolver([healthy, broken], {})
        live = {x["ext"] for x in r.decorations(f"checklist:{REAL_ID}", mode="append-items")}
        self.assertEqual(live, {"healthy-ext", "broken-ext"})
        # append-items is never routed to the skip-with-log substrate
        self.assertEqual(r.skipped_decorations(f"checklist:{REAL_ID}"), [])

    def test_append_items_not_in_dormant_set(self):
        self.assertNotIn("append-items", ext._DORMANT_WHEN_DEGRADED)


# --------------------------------------------------------------------------- #
# Regression — both bundled manifests keep validating
# --------------------------------------------------------------------------- #
class TestBundledManifestsStillValid(unittest.TestCase):
    def test_bundled_extensions_validate(self):
        for name in ("code-graph", "skills-discover"):
            path = os.path.join(ROOT, "ext", name, "extension.yaml")
            self.assertEqual(va.validate_one(path, "extension"), [], name)


if __name__ == "__main__":
    unittest.main()
