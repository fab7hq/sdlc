"""STORY-028 — the extensions index has an enforced context budget (§5.4).

The index line cap is a declared constant (`ext.INDEX_LINE_CAP`): over-long
purposes truncate with an ellipsis, but an extension's name and canonical
invocation always survive so the roster stays routable. These tests pin the
boundary, exercise a fat roster (AC2), and keep the eval golden fresh so the
CI index_budget signal (AC3) can never check a stale file.
"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import extensions as ext  # noqa: E402

GOLDEN_INDEX = os.path.join(
    ROOT, "evals", "golden", "14", ".fab7", "sdlc", "extensions-index.md")

FAT_N = 24  # AC2: N >= 20


def synthetic_exts(n):
    """N synthetic enabled-extension records for the index model. Descriptions
    run well past the cap so truncation is exercised; names and commands are
    distinct so every row must remain distinguishable after truncation. Pure
    function of `n`: the eval golden regenerates from it byte-for-byte."""
    blurb = ("orchestrates a very long-winded capability whose one-line "
             "description deliberately overruns the roster cap several times "
             "over so the truncation path is exercised ")
    exts = []
    for i in range(n):
        name = f"synth-ext-{i:02d}"
        cmd = f"do-thing-{i:02d}"
        exts.append({
            "name": name,
            "manifest": {
                "description": f"{blurb}(#{i:02d})",
                "contributes": {"commands": [{"command": cmd}]},
            },
        })
    return exts


class TestIndexLineCap(unittest.TestCase):
    """AC1 — the declared cap, tested at the boundary (fits / at cap / over)."""

    def _row(self, description):
        e = {"name": "demo", "manifest": {
            "description": description,
            "contributes": {"commands": [{"command": "run"}]}}}
        body = ext.extensions_index_body([e], {})
        return body.splitlines()[-1]  # the single content row

    def test_short_purpose_survives_verbatim(self):
        row = self._row("small purpose")
        self.assertIn("small purpose", row)
        self.assertNotIn(ext._ELLIPSIS, row)
        self.assertLessEqual(len(row), ext.INDEX_LINE_CAP)

    def test_row_exactly_at_cap_is_not_truncated(self):
        # Grow the purpose until the row hits the cap exactly, then assert it is
        # kept whole (truncation only kicks in strictly OVER the cap).
        for pad in range(0, 400):
            purpose = "x" * pad
            row = self._row(purpose)
            if len(row) == ext.INDEX_LINE_CAP and ext._ELLIPSIS not in row:
                self.assertIn(purpose, row)
                break
        else:
            self.fail("no purpose length landed the row exactly at the cap")

    def test_over_cap_truncates_with_ellipsis_within_cap(self):
        row = self._row("y" * 1000)
        self.assertLessEqual(len(row), ext.INDEX_LINE_CAP)
        self.assertTrue(row.rstrip(" |").endswith(ext._ELLIPSIS))
        # Name + invocation (routing identity) always survive.
        self.assertIn("`demo`", row)
        self.assertIn("`/fab7-sdlc:demo:run`", row)

    def test_identity_survives_even_when_it_alone_fills_the_line(self):
        # A pathological long command name: purpose drops to empty, but the row
        # is still one line and still names the extension + invocation.
        e = {"name": "demo", "manifest": {
            "description": "z" * 200,
            "contributes": {"commands": [{"command": "c" * 200}]}}}
        row = ext.extensions_index_body([e], {}).splitlines()[-1]
        self.assertIn("`demo`", row)
        self.assertIn("/fab7-sdlc:demo:" + "c" * 200, row)
        self.assertNotIn(ext._ELLIPSIS, row)  # nothing to ellipsize; purpose gone


class TestFatRoster(unittest.TestCase):
    """AC2 — a fat roster stays within budget and fully distinguishable."""

    def test_fat_roster_within_budget_and_distinguishable(self):
        exts = synthetic_exts(FAT_N)
        body = ext.extensions_index_body(exts, {})
        content = [ln for ln in body.splitlines()
                   if ln.startswith("|") and not ln.startswith("| Extension ")
                   and set(ln) - set("|- ")]
        self.assertEqual(len(content), FAT_N)                 # one line per ext
        cap = ext.INDEX_LINE_CAP
        for ln in content:
            self.assertLessEqual(len(ln), cap)                # per-line cap
        total = sum(len(ln) for ln in content)
        self.assertLessEqual(total, len(content) * cap)       # declared total budget
        for e in exts:                                        # every entry survives
            name, cmd = e["name"], e["manifest"]["contributes"]["commands"][0]["command"]
            self.assertEqual(body.count(f"`{name}`"), 1)       # name unique
            self.assertIn(f"/fab7-sdlc:{name}:{cmd}", body)    # invocation survives


class TestEvalGoldenFresh(unittest.TestCase):
    """AC3 — the committed fat-roster golden the eval checks in CI is a pure
    function of live code. If truncation/cap logic changes and the golden is not
    regenerated, this fails — so the index_budget eval can never pass on stale
    text."""

    def test_golden_index_matches_live_generation(self):
        expected = (ext._INDEX_HEADER
                    + ext.extensions_index_body(synthetic_exts(FAT_N), {}) + "\n")
        self.assertTrue(os.path.isfile(GOLDEN_INDEX),
                        f"missing eval golden {GOLDEN_INDEX} — regenerate it")
        actual = open(GOLDEN_INDEX, encoding="utf-8").read()
        self.assertEqual(
            actual, expected,
            "eval golden index is stale — regenerate evals/golden/14 from "
            "synthetic_exts(FAT_N)")


if __name__ == "__main__":
    unittest.main()
