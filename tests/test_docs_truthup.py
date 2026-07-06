"""STORY-029 — final docs truth-up: the two design docs stop saying "not yet
implemented", provably, and every CLI example they show is one the shipped
`extensions.py` actually serves.

PRD Goal acceptance ("the (v2 — not yet implemented) markers can be removed
truthfully") made a CI signal:

Guards:
  * TestNoBlanketMarkers (AC1) — neither design doc carries a blanket status
    marker: no bare `(v2)`, no "design draft", no "not yet implemented". A
    marker may only be REMOVED when the thing shipped, or REWRITTEN to name
    precisely what remains unshipped (which uses none of these blanket forms) —
    so a blanket marker reappearing means the docs drifted back to aspiration.
  * TestDocCliInvocationsValid (AC4) — every `extensions.py <subcommand>`
    invocation shown in either doc resolves to a live argparse subcommand (read
    from the CLI itself, so the check can't drift from the shipped surface),
    and the removed v1 query forms (STORY-027) appear in no doc example. A
    snake_case code reference like `extensions.py check_manifest` is a function
    name, not an invocation, and is deliberately not matched.
"""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = [os.path.join(ROOT, "docs", "architecture.md"),
        os.path.join(ROOT, "docs", "extensions.md")]
EXT_CLI = os.path.join(ROOT, "scripts", "extensions.py")

# Blanket "still aspirational" markers. Truthful prose names the unshipped thing
# ("annotate/propose execution deferred with plan-sync") without any of these.
BLANKET_MARKERS = ["(v2)", "design draft", "not yet implemented"]

# The v1 per-capability query spellings removed outright in STORY-027 — no doc
# example may show them (they no longer exist to invoke).
REMOVED_QUERY_FORMS = ["resolve --slot", "strengthens --gate", "strengthens --input"]

# A CLI invocation in the docs: `extensions.py <subcommand>` where <subcommand>
# is a lowercase, hyphenated word. The negative lookahead `(?![\w-])` stops it
# from matching a snake_case function reference (`extensions.py check_manifest`
# -> "check" followed by "_" is excluded), which is code, not an invocation.
_INVOCATION_RE = re.compile(r"extensions\.py\s+([a-z][a-z-]+)(?![\w-])")


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _live_subcommands():
    """The argparse subcommand set, read from the shipped CLI so this guard can
    never assert against a stale hardcoded list."""
    out = subprocess.run(
        [sys.executable, EXT_CLI, "--help"],
        capture_output=True, text=True, check=True,
    ).stdout
    m = re.search(r"\{([a-z0-9,\-]+)\}", out)
    assert m, "could not parse subcommand choices from extensions.py --help"
    return set(m.group(1).split(","))


class TestNoBlanketMarkers(unittest.TestCase):
    def test_docs_carry_no_blanket_v2_marker(self):
        offenders = []
        for path in DOCS:
            for lineno, line in enumerate(_read(path).splitlines(), 1):
                low = line.lower()
                for marker in BLANKET_MARKERS:
                    if marker in low:
                        rel = os.path.relpath(path, ROOT)
                        offenders.append(f"{rel}:{lineno}: {marker!r}: {line.strip()}")
        self.assertEqual(
            offenders, [],
            "a blanket 'not-yet-implemented' marker survives in a design doc "
            "(STORY-029 AC1 — remove it if the thing shipped, or rewrite to name "
            "precisely what remains unshipped):\n" + "\n".join(offenders),
        )


class TestDocCliInvocationsValid(unittest.TestCase):
    def test_every_shown_invocation_is_a_live_subcommand(self):
        valid = _live_subcommands()
        # sanity: discovery actually read the real surface
        self.assertIn("decorations", valid)
        self.assertIn("points", valid)
        # 'strengthens'/'resolve --slot' are gone; make sure they aren't valid
        self.assertNotIn("strengthens", valid)
        offenders = []
        for path in DOCS:
            text = _read(path)
            for lineno, line in enumerate(text.splitlines(), 1):
                for sub in _INVOCATION_RE.findall(line):
                    if sub not in valid:
                        rel = os.path.relpath(path, ROOT)
                        offenders.append(
                            f"{rel}:{lineno}: `extensions.py {sub}` is not a live "
                            f"subcommand ({sorted(valid)}): {line.strip()}")
        self.assertEqual(
            offenders, [],
            "a doc shows a CLI invocation the shipped extensions.py doesn't serve "
            "(STORY-029 AC4 — a doc error or a real CLI gap, route to Ada):\n"
            + "\n".join(offenders),
        )

    def test_removed_v1_query_forms_absent_from_docs(self):
        offenders = []
        for path in DOCS:
            for lineno, line in enumerate(_read(path).splitlines(), 1):
                for form in REMOVED_QUERY_FORMS:
                    if form in line:
                        rel = os.path.relpath(path, ROOT)
                        offenders.append(f"{rel}:{lineno}: {form!r}: {line.strip()}")
        self.assertEqual(
            offenders, [],
            "a doc example uses a v1 query form removed in STORY-027 (use "
            "`decorations --target <kind>:<id>`):\n" + "\n".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()
