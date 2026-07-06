"""STORY-012 — manifest normalization + the generic `decorations --target` query.
STORY-027 — straight to v2: the v1 query forms and their byte-parity machinery are
gone. These tests pin the surviving surface directly on the decoration records.

The ergonomic manifest keys are sugar over two internal record shapes
(docs/extensions.md §3.1, docs/architecture.md §6). These tests pin: every sugar
key normalizes to the right decoration/hook record; the generic
`decorations --target` query composes {ext}-expanded records in extension-name
order with mode/ext filters; every capability the removed v1 forms once answered
(slot fill, gate strengthening, evidence provision) is reachable through
`decorations(...)`; hook records parse + expose while dispatch stays untouched;
and the points registry (STORY-011) is unaffected.
"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402


def fake_ext(name, manifest, path=None):
    """A minimal enabled-extension dict (no files) for record-level tests."""
    return {"name": name, "path": path or f"/abs/{name}", "manifest": manifest}


def bundled_resolver():
    """A Resolver over the two real bundled manifests — the NFR-2 parity set."""
    rs = [("bundled", os.path.join(ROOT, "ext"))]
    enabled = [e for e in ext.apply_enablement(ext.scan(rs), {}, {}) if e["enabled"]]
    slots, _ = ext.resolve_slots(enabled)
    aliases, *_ = ext.resolve_aliases(enabled, {}, ext.core_command_names())
    return ext.Resolver(enabled, aliases, slots), enabled


# --------------------------------------------------------------------------- #
# AC1 — normalization: each sugar key -> the right record
# --------------------------------------------------------------------------- #
class TestNormalization(unittest.TestCase):
    def test_command_normalizes_to_persona_add_command(self):
        e = fake_ext("x", {"name": "x", "contributes": {"commands": [
            {"persona": "quinn", "command": "do-x", "task": "tasks/do-x.md", "alias": "flat"}]}})
        d = ext.normalize_manifest(e)["decorations"]
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["target"], "persona:quinn")
        self.assertEqual(d[0]["mode"], "add-command")
        self.assertEqual(d[0]["payload"]["command"], "do-x")
        self.assertEqual(d[0]["payload"]["task"], "{ext}/tasks/do-x.md")  # raw {ext}, expanded at query
        self.assertEqual(d[0]["payload"]["alias"], "flat")

    def test_command_without_persona_is_skipped(self):
        # No persona -> no persona:<key> target -> cannot normalize (§3.1).
        e = fake_ext("x", {"name": "x", "contributes": {"commands": [{"command": "orphan"}]}})
        self.assertEqual(ext.normalize_manifest(e)["decorations"], [])

    def test_provides_normalizes_to_slot_fill(self):
        e = fake_ext("d", {"name": "d", "provides": ["discovery-provider"]})
        d = ext.normalize_manifest(e)["decorations"]
        self.assertEqual((d[0]["target"], d[0]["mode"]), ("slot:discovery-provider", "fill"))

    def test_non_list_provides_yields_no_fill(self):
        for bad in ("discovery-provider", 5, True, {"a": 1}):
            e = fake_ext("d", {"name": "d", "provides": bad})
            fills = [r for r in ext.normalize_manifest(e)["decorations"] if r["mode"] == "fill"]
            self.assertEqual(fills, [], f"provides={bad!r} must not normalize to a fill")

    def test_strengthens_gate_and_input(self):
        e = fake_ext("g", {"name": "g", "contributes": {"strengthens": [
            {"gate": "G2_SCOPE", "check": "python3 {ext}/c.py", "evidence": "why"},
            {"input": "blast-radius", "command": "python3 {ext}/b.py {paths}"}]}})
        d = {r["target"]: r for r in ext.normalize_manifest(e)["decorations"]}
        self.assertEqual(d["gate:G2_SCOPE"]["mode"], "strengthen")
        self.assertEqual(d["gate:G2_SCOPE"]["payload"]["evidence"], "why")
        self.assertEqual(d["evidence:blast-radius"]["mode"], "provide")

    def test_strengthens_gate_without_check_is_skipped(self):
        e = fake_ext("g", {"name": "g", "contributes": {"strengthens": [{"gate": "G2_SCOPE"}]}})
        self.assertEqual(ext.normalize_manifest(e)["decorations"], [])

    def test_artifacts_normalizes_to_register_type(self):
        e = fake_ext("a", {"name": "a", "contributes": {"artifacts": [
            {"path": ".fab7/sdlc/x/a/f.yaml", "type": "a:thing", "validator": "{ext}/v.py"}]}})
        d = ext.normalize_manifest(e)["decorations"][0]
        self.assertEqual((d["target"], d["mode"]), ("artifact:a:thing", "register-type"))
        self.assertEqual(d["payload"]["validator"], "{ext}/v.py")

    def test_checklists_normalizes_to_append_items(self):
        e = fake_ext("c", {"name": "c", "contributes": {"checklists": [
            {"name": "story-dod", "items": ["one", "two"]}]}})
        d = ext.normalize_manifest(e)["decorations"][0]
        self.assertEqual((d["target"], d["mode"]), ("checklist:story-dod", "append-items"))
        self.assertEqual(d["payload"]["items"], ["one", "two"])

    def test_skill_normalizes_to_add_knowledge(self):
        e = fake_ext("k", {"name": "k", "contributes": {"skill": "skill/"}})
        d = ext.normalize_manifest(e)["decorations"][0]
        self.assertEqual((d["target"], d["mode"]), ("persona:*", "add-knowledge"))
        self.assertEqual(d["payload"]["skill"], "{ext}/skill/")

    def test_hooks_normalize_verbatim(self):
        e = fake_ext("h", {"name": "h", "contributes": {"hooks": [
            {"on": "artifact:written", "filter": {"type": "h:thing"}, "verb": "validate",
             "run": "python3 {ext}/v.py {path}", "budget_ms": 2000}]}})
        n = ext.normalize_manifest(e)
        self.assertEqual(n["decorations"], [])   # a hook is NOT a decoration
        h = n["hooks"][0]
        self.assertEqual((h["on"], h["verb"], h["budget_ms"]), ("artifact:written", "validate", 2000))

    def test_malformed_manifest_never_crashes(self):
        for bad in (None, "scalar", [], {"contributes": "not-a-dict"},
                    {"contributes": {"commands": "nope", "strengthens": [42, None]}}):
            e = fake_ext("bad", bad if isinstance(bad, dict) else {"x": bad})
            n = ext.normalize_manifest(e)  # must not raise
            self.assertEqual(n, {"decorations": [], "hooks": []})

    def test_bundled_manifests_normalize(self):
        _, enabled = bundled_resolver()
        by = {e["name"]: ext.normalize_manifest(e) for e in enabled}
        cg = {r["target"]: r for r in by["code-graph"]["decorations"]}
        self.assertIn("gate:G2_SCOPE", cg)
        self.assertIn("evidence:blast-radius", cg)
        self.assertIn("artifact:code-graph:seams", cg)
        sd = {r["target"]: r for r in by["skills-discover"]["decorations"]}
        self.assertIn("slot:discovery-provider", sd)


# --------------------------------------------------------------------------- #
# AC2 — the generic `decorations` query
# --------------------------------------------------------------------------- #
class TestDecorationsQuery(unittest.TestCase):
    def test_target_filter_and_ext_expansion(self):
        r, enabled = bundled_resolver()
        recs = r.decorations("gate:G2_SCOPE")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["ext"], "code-graph")
        self.assertNotIn("{ext}", recs[0]["payload"]["check"])   # expanded to abs path
        cg_path = next(e for e in enabled if e["name"] == "code-graph")["path"]
        self.assertIn(cg_path, recs[0]["payload"]["check"])

    def test_mode_filter(self):
        r, _ = bundled_resolver()
        self.assertTrue(all(rec["mode"] == "add-command"
                            for rec in r.decorations(mode="add-command")))
        self.assertTrue(r.decorations(mode="add-command"))

    def test_ext_filter(self):
        r, _ = bundled_resolver()
        self.assertTrue(all(rec["ext"] == "skills-discover"
                            for rec in r.decorations(ext="skills-discover")))

    def test_composition_is_extension_name_order(self):
        # Two extensions both decorate persona:capability_scout; records must
        # appear code-graph before skills-discover regardless of scan order.
        a = fake_ext("zeta", {"name": "zeta", "contributes": {"commands": [
            {"persona": "capability_scout", "command": "z"}]}})
        b = fake_ext("alpha", {"name": "alpha", "contributes": {"commands": [
            {"persona": "capability_scout", "command": "a"}]}})
        r = ext.Resolver([a, b], {}, {})   # passed zeta-first on purpose
        got = [rec["ext"] for rec in r.decorations("persona:capability_scout")]
        self.assertEqual(got, ["alpha", "zeta"])

    def test_no_match_returns_empty(self):
        r, _ = bundled_resolver()
        self.assertEqual(r.decorations("gate:G_NOPE"), [])

    def test_cli_json_and_text(self):
        # Drive the CLI end to end against the bundled tree.
        out = io.StringIO()
        with redirect_stdout(out):
            rc = ext.main(["decorations", "--target", "slot:discovery-provider", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data[0]["ext"], "skills-discover")
        self.assertEqual(data[0]["mode"], "fill")


# --------------------------------------------------------------------------- #
# AC1/AC2 (STORY-027) — the v1 CLI forms are removed; every capability they
# answered is reachable via `decorations(...)`. This is the coverage the retired
# byte-parity tests used to give, re-expressed as direct assertions on the records.
# --------------------------------------------------------------------------- #
class TestV1CapabilityViaDecorations(unittest.TestCase):
    def test_slot_fill_reachable_and_expanded(self):
        # was resolve_slot / `resolve --slot`
        r, enabled = bundled_resolver()
        fills = r.decorations("slot:discovery-provider", mode="fill")
        self.assertEqual([d["ext"] for d in fills], ["skills-discover"])  # sole filler
        cmds = r.decorations(mode="add-command", ext="skills-discover")
        self.assertTrue(any(c["payload"]["command"] == "find-skills" for c in cmds))
        self.assertTrue(all("{ext}" not in c["payload"]["task"] for c in cmds))  # expanded

    def test_gate_strengthening_reachable_and_expanded(self):
        # was strengthens_for_gate / `strengthens --gate`
        r, _ = bundled_resolver()
        checks = r.decorations("gate:G2_SCOPE", mode="strengthen")
        self.assertEqual([c["ext"] for c in checks], ["code-graph"])
        self.assertTrue(all("{ext}" not in c["payload"]["check"] for c in checks))
        self.assertEqual(r.decorations("gate:G_NOPE", mode="strengthen"), [])  # empty target

    def test_evidence_provision_reachable_via_arity_chokepoint(self):
        # was strengthens_inputs / `strengthens --input`
        r, _ = bundled_resolver()
        recs, contested = r.resolve_evidence("blast-radius")
        self.assertFalse(contested)
        self.assertEqual([x["ext"] for x in recs], ["code-graph"])
        self.assertTrue(all("{ext}" not in x["payload"]["command"] for x in recs))

    def test_contested_slot_reads_empty(self):
        # Two extensions fill the same slot -> nobody (§4.3). No filler is granted,
        # so the composed fills list both but the slot resolves to no single owner.
        a = fake_ext("a", {"name": "a", "provides": ["p"]})
        z = fake_ext("z", {"name": "z", "provides": ["p"]})
        slots, contested = ext.resolve_slots([a, z])
        self.assertEqual(sorted(s for s, _ in contested), ["p"])
        self.assertNotIn("p", slots)  # granted to nobody

    def test_removed_cli_forms_are_gone(self):
        # `resolve --slot` and the `strengthens` subcommand no longer exist.
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit):
            ext.main(["strengthens", "--gate", "G2_SCOPE"])   # unknown subcommand
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit):
            ext.main(["resolve", "--slot", "discovery-provider"])  # unknown option / bad kind


# --------------------------------------------------------------------------- #
# AC4 — hook records parse + expose; dispatch untouched
# --------------------------------------------------------------------------- #
class TestHooks(unittest.TestCase):
    def test_hooks_parse_and_expand(self):
        h = fake_ext("h", {"name": "h", "contributes": {"hooks": [
            {"on": "artifact:written", "filter": {"type": "h:thing"}, "verb": "validate",
             "run": "python3 {ext}/v.py {path}", "budget_ms": 1500}]}}, path="/abs/h")
        recs = ext.Resolver([h], {}, {}).hooks()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["run"], "python3 /abs/h/v.py {path}")   # {ext} expanded, {path} left
        self.assertEqual(recs[0]["on"], "artifact:written")

    def test_hooks_ext_filter(self):
        h1 = fake_ext("h1", {"name": "h1", "contributes": {"hooks": [{"on": "x", "run": "a"}]}})
        h2 = fake_ext("h2", {"name": "h2", "contributes": {"hooks": [{"on": "y", "run": "b"}]}})
        r = ext.Resolver([h1, h2], {}, {})
        self.assertEqual([h["ext"] for h in r.hooks(ext="h2")], ["h2"])

    def test_bundled_have_no_hooks(self):
        # code-graph/skills-discover ship no hooks block; the CLI reports empty
        # (parse+expose only — this is why FOLLOWUP-EXT-7's gap is pre-existing).
        r, _ = bundled_resolver()
        self.assertEqual(r.hooks(), [])
        err = io.StringIO()
        with redirect_stderr(err):
            rc = ext.main(["hooks"])
        self.assertEqual(rc, 0)
        self.assertIn("no enabled hook records", err.getvalue())


# --------------------------------------------------------------------------- #
# AC5 — points registry (STORY-011) unaffected
# --------------------------------------------------------------------------- #
class TestPointsUnchanged(unittest.TestCase):
    def test_points_registry_intact(self):
        reg = ext.points_registry()
        self.assertEqual(reg["schema_version"], ext.POINTS_SCHEMA_VERSION)
        self.assertTrue(reg["sockets"])
        # normalization did not add or remove any socket rows
        self.assertEqual(len(reg["sockets"]), len(ext.points_rows()))


if __name__ == "__main__":
    unittest.main()
