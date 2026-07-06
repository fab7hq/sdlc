"""STORY-021 (V2-M3 / FR-11) — `config:risk-rubric` `contribute-rule`.

A domain extension teaches the risk engine its dangers through
`contributes.risk_rules`, and a contributed rule can only ever *raise* risk —
never lower rigor. This proves:

  * AC1 — `contributes.risk_rules` normalizes to `config:risk-rubric /
    contribute-rule` records; `--type extension` accepts a raise-only rule.
  * AC2 — monotone by construction: a rule carrying a gate-set / ceremony /
    threshold / risk-level field (or a non-list matcher, or no matcher) is
    rejected at validation with a named reason.
  * AC3 — `risk.py assess` merges enabled extensions' rules after core rules in
    extension-name order; a match appears in `matched`/`basis` as `<ext>:<name>`.
  * AC4 — a disabled extension's rules never load; a degraded one's still apply.
  * AC5 — parity: `assess` output is byte-identical when nothing contributes.
"""
import copy
import os
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402
import risk  # noqa: E402
import validate_artifacts as va  # noqa: E402


def fake_ext(name, risk_rules, tier=1, degraded=False):
    """A minimal enabled-extension dict carrying a `contributes.risk_rules` block."""
    e = {"name": name, "path": f"/abs/{name}",
         "manifest": {"name": name, "trust_tier": tier,
                      "contributes": {"risk_rules": risk_rules}}}
    if degraded:
        e["degraded"] = True
        e["missing_tools"] = ["some-tool"]
    return e


def _write(text):
    fd, p = tempfile.mkstemp(suffix=".yaml")
    with os.fdopen(fd, "w") as fh:
        fh.write(textwrap.dedent(text))
    return p


def check(text):
    """Validate a whole extension manifest through the real `--type extension`
    seam (the PostToolUse / enable path), returning the list of problems."""
    return va.validate_one(_write(text), "extension")


def _yaml(rules_block, name="payments", tier=1):
    return f"""
    name: {name}
    version: 0.1.0
    description: "d"
    requires_core: ">=0.1"
    trust_tier: {tier}
    source: "o/{name}@sha"
    contributes:
      risk_rules:
    {textwrap.indent(rules_block, '      ')}
    """


# --------------------------------------------------------------------------- #
# AC1 — the sugar key normalizes to a config:risk-rubric / contribute-rule record
# --------------------------------------------------------------------------- #
class TestNormalization(unittest.TestCase):
    def test_rule_normalizes_to_contribute_rule_record(self):
        e = fake_ext("payments", [{"name": "billing", "paths": ["**/billing/**"]}])
        decos = ext.normalize_manifest(e)["decorations"]
        self.assertEqual(len(decos), 1)
        d = decos[0]
        self.assertEqual(d["target"], "config:risk-rubric")
        self.assertEqual(d["mode"], "contribute-rule")
        self.assertEqual(d["ext"], "payments")
        self.assertEqual(d["payload"]["name"], "billing")
        self.assertEqual(d["payload"]["paths"], ["**/billing/**"])

    def test_multiple_rules_each_a_record(self):
        e = fake_ext("payments", [{"name": "billing", "paths": ["**/billing/**"]},
                                  {"name": "refunds", "keywords": ["refund"]}])
        decos = ext.normalize_manifest(e)["decorations"]
        self.assertEqual([d["payload"]["name"] for d in decos], ["billing", "refunds"])
        self.assertTrue(all(d["target"] == "config:risk-rubric" for d in decos))

    def test_nameless_rule_skipped_by_normalize(self):
        e = fake_ext("payments", [{"paths": ["**/billing/**"]}])
        self.assertEqual(ext.normalize_manifest(e)["decorations"], [])

    def test_accept_raise_only_rule_end_to_end(self):
        problems = check(_yaml("- {name: billing, paths: ['**/billing/**'], keywords: [refund]}"))
        self.assertEqual(problems, [])


# --------------------------------------------------------------------------- #
# AC2 — monotone by construction: rigor-lowering fields rejected with a reason
# --------------------------------------------------------------------------- #
class TestRaiseOnlySchema(unittest.TestCase):
    def _reasons(self, payload):
        return ext.check_risk_rules("config:risk-rubric", payload)

    def test_gate_set_override_rejected(self):
        probs = self._reasons({"name": "x", "paths": ["a/**"], "gate_sets": {"full": []}})
        self.assertTrue(probs)
        self.assertIn("gate_sets", probs[0])
        self.assertIn("forbidden", probs[0])

    def test_ceremony_field_rejected(self):
        probs = self._reasons({"name": "x", "keywords": ["k"], "ceremony": "minimal"})
        self.assertTrue(any("ceremony" in p for p in probs))

    def test_threshold_field_rejected(self):
        probs = self._reasons({"name": "x", "paths": ["a/**"], "graph_fan_in_high": 1})
        self.assertTrue(any("graph_fan_in_high" in p for p in probs))

    def test_risk_level_field_rejected(self):
        probs = self._reasons({"name": "x", "paths": ["a/**"], "risk": "normal"})
        self.assertTrue(any("'risk'" in p or "risk" in p for p in probs))

    def test_no_matcher_rejected(self):
        probs = self._reasons({"name": "x"})
        self.assertTrue(any("matcher" in p for p in probs))

    def test_non_list_paths_rejected(self):
        probs = self._reasons({"name": "x", "paths": "a/**"})
        self.assertTrue(any("`paths`" in p for p in probs))

    def test_empty_string_keyword_rejected(self):
        probs = self._reasons({"name": "x", "keywords": [""]})
        self.assertTrue(any("`keywords`" in p for p in probs))

    def test_nameless_rejected(self):
        probs = self._reasons({"paths": ["a/**"]})
        self.assertTrue(any("name" in p for p in probs))

    def test_raise_only_rule_accepted(self):
        self.assertEqual(self._reasons({"name": "x", "paths": ["a/**"], "keywords": ["k"]}), [])

    # The forbidden fields also fail the whole-manifest path (enable time).
    def test_forbidden_field_fails_type_extension(self):
        probs = check(_yaml("- {name: billing, paths: ['a/**'], ceremony: minimal}"))
        self.assertTrue(any("forbidden" in p for p in probs))

    def test_contribute_rule_requires_tier_1(self):
        probs = check(_yaml("- {name: billing, paths: ['a/**']}", tier=0))
        self.assertTrue(any("risk_rules" in p and "trust_tier" in p for p in probs)
                        or any("contribute-rule" in p for p in probs))

    def test_nameless_rule_fails_field_contract(self):
        probs = check(_yaml("- {paths: ['a/**']}"))
        self.assertTrue(any("risk_rules[0].name" in p for p in probs))


# --------------------------------------------------------------------------- #
# AC3 — consumption: assess merges contributed rules with <ext>:<name> provenance
# --------------------------------------------------------------------------- #
class TestConsumption(unittest.TestCase):
    def _rubric(self):
        # A minimal core rubric so the test is independent of config/risk-rubric.yaml.
        return {"rules": [{"name": "auth", "paths": ["src/auth/**"]}]}

    def test_contributed_match_raises_with_provenance(self):
        contributed = [{"ext": "payments", "name": "billing", "paths": ["**/billing/**"]}]
        r = risk.assess(paths=["app/billing/charge.py"], rubric=self._rubric(),
                        contributed=contributed)
        self.assertEqual(r["risk"], "high")
        self.assertIn("payments:billing", r["matched"])
        self.assertIn("payments:billing", r["basis"])

    def test_core_rules_come_first_then_contributed_in_name_order(self):
        contributed = [{"ext": "zeta", "name": "z", "keywords": ["danger"]},
                       {"ext": "alpha", "name": "a", "keywords": ["danger"]}]
        # The resolver hands contributed rules in extension-name order; assess keeps
        # core matches first, then the contributed ones in the order given.
        ordered = sorted(contributed, key=lambda c: c["ext"])
        r = risk.assess(paths=["src/auth/x.py"], text="danger", rubric=self._rubric(),
                        contributed=ordered)
        self.assertEqual(r["matched"], ["auth", "alpha:a", "zeta:z"])

    def test_contributed_keyword_match(self):
        contributed = [{"ext": "payments", "name": "refunds", "keywords": ["refund"]}]
        r = risk.assess(text="add a refund path", rubric=self._rubric(), contributed=contributed)
        self.assertIn("payments:refunds", r["matched"])

    def test_non_matching_contributed_rule_does_not_raise(self):
        contributed = [{"ext": "payments", "name": "billing", "paths": ["**/billing/**"]}]
        r = risk.assess(paths=["src/util/fmt.py"], rubric=self._rubric(), contributed=contributed)
        self.assertEqual(r["risk"], "normal")
        self.assertNotIn("payments:billing", r["matched"])


# --------------------------------------------------------------------------- #
# AC4 — disabled never loads; degraded still applies (static data)
# --------------------------------------------------------------------------- #
class TestEnablementInterplay(unittest.TestCase):
    def test_degraded_extension_rules_still_apply(self):
        rule = [{"name": "billing", "paths": ["**/billing/**"]}]
        r = ext.Resolver([fake_ext("payments", rule, degraded=True)], {}, {},
                         degraded={"payments"})
        out = ext.contributed_risk_rules(resolver=r)
        self.assertEqual([c["name"] for c in out], ["billing"])  # not dormant — static knowledge

    def test_healthy_extension_rules_load(self):
        rule = [{"name": "billing", "paths": ["**/billing/**"]}]
        r = ext.Resolver([fake_ext("payments", rule)], {}, {})
        out = ext.contributed_risk_rules(resolver=r)
        self.assertEqual(out, [{"ext": "payments", "name": "billing",
                                "paths": ["**/billing/**"], "keywords": None}])

    def test_contributed_rules_in_extension_name_order(self):
        # The name-order guarantee is the Resolver's (it sorts enabled_exts at
        # construction), not the caller's — pass an UNSORTED enabled set and assert
        # contributed_risk_rules still emits alpha before zeta (REV-023 nit).
        z = fake_ext("zeta", [{"name": "z", "keywords": ["x"]}])
        a = fake_ext("alpha", [{"name": "a", "keywords": ["x"]}])
        r = ext.Resolver([z, a], {}, {})   # zeta-first on purpose
        self.assertEqual([c["ext"] for c in ext.contributed_risk_rules(resolver=r)],
                         ["alpha", "zeta"])

    def test_disabled_extension_absent_from_resolver(self):
        # A Resolver only ever holds the ENABLED set; a disabled extension is never
        # passed in, so its rules cannot load.
        r = ext.Resolver([], {}, {})
        self.assertEqual(ext.contributed_risk_rules(resolver=r), [])


# --------------------------------------------------------------------------- #
# AC5 — no-extension parity: byte-identical assess output when nothing contributes
# --------------------------------------------------------------------------- #
class TestParity(unittest.TestCase):
    CASES = [
        {"paths": ["src/auth/token.py"]},
        {"text": "add a schema change with backfill"},
        {"paths": ["src/util/format.py"], "ceremony": "minimal"},
        {"paths": ["migrations/003.sql"], "ceremony": "minimal"},
        {"paths": ["src/util/format.py"], "fan_in": 40},
        {"paths": ["src/util/format.py"], "ceremony": "strict"},
    ]

    def test_none_and_empty_contributed_are_identical(self):
        for kw in self.CASES:
            base = risk.assess(**copy.deepcopy(kw))
            empty = risk.assess(contributed=[], **copy.deepcopy(kw))
            none = risk.assess(contributed=None, **copy.deepcopy(kw))
            self.assertEqual(base, empty, kw)
            self.assertEqual(base, none, kw)

    def test_bundled_manifests_contribute_no_rules(self):
        # The two shipped extensions contribute no risk_rules, so a real load must
        # return nothing — the sealed core stays parity-clean.
        self.assertEqual(ext.contributed_risk_rules(project_root=ROOT), [])


if __name__ == "__main__":
    unittest.main()
