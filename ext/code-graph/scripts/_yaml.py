#!/usr/bin/env python3
"""Self-contained YAML/JSON loader for the code-graph extension.

The microkernel rule (docs/extensions.md §1) forbids an extension from importing
core modules. The engine only ever needs to read two simple, documented files —
its own `config/graph-providers.yaml` and the project registry
`~/.fab7/sdlc/registry.yaml` — so it carries this small loader instead of reaching
into core's `validate_artifacts.load_data`.

Prefers PyYAML; falls back to the same indent-based subset parser core uses, so
behaviour matches when PyYAML is absent (core is zero-dep + optional PyYAML, and
so is every bundled extension).
"""
from __future__ import annotations

import json
import os


def load_data(path):
    """Load a YAML or JSON file into Python objects (PyYAML if present)."""
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    if path.endswith(".json"):
        return json.loads(text)
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text)
    except ModuleNotFoundError:
        return _mini_yaml(text)


def _mini_yaml(text):
    """Parse the indent-based YAML subset fab7-sdlc files use: nested mappings,
    sequences of scalars, sequences of mappings, quoted/plain scalars, comments,
    and empty values (-> None). Not a general parser — install PyYAML for full
    coverage."""
    lines = []
    for raw in text.splitlines():
        stripped = raw.split("#", 1)[0].rstrip() if not _in_quotes_hash(raw) else raw.rstrip()
        if stripped.strip() == "":
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        lines.append((indent, stripped.strip()))

    pos = [0]

    def parse_block(min_indent):
        if pos[0] >= len(lines):
            return None
        indent, content = lines[pos[0]]
        if content.startswith("- "):
            return parse_seq(indent)
        return parse_map(indent)

    def parse_map(indent):
        result = {}
        while pos[0] < len(lines):
            cur_indent, content = lines[pos[0]]
            if cur_indent < indent or content.startswith("- "):
                break
            if cur_indent > indent:
                break
            pos[0] += 1
            key, _, val = content.partition(":")
            key = key.strip()
            val = val.strip()
            if val == "":
                if pos[0] < len(lines):
                    nxt_indent, nxt_content = lines[pos[0]]
                    if nxt_indent > indent:
                        result[key] = parse_block(indent + 1)
                    elif nxt_indent == indent and nxt_content.startswith("- "):
                        result[key] = parse_seq(indent)
                    else:
                        result[key] = None
                else:
                    result[key] = None
            else:
                result[key] = _scalar(val)
        return result

    def parse_seq(indent):
        items = []
        while pos[0] < len(lines):
            cur_indent, content = lines[pos[0]]
            if cur_indent != indent or not content.startswith("- "):
                break
            pos[0] += 1
            rest = content[2:].strip()
            if ":" in rest and not _looks_scalar(rest):
                lines.insert(pos[0], (indent + 2, rest))
                items.append(parse_map(indent + 2))
            else:
                items.append(_scalar(rest))
        return items

    return parse_block(0)


def _in_quotes_hash(raw):
    h = raw.find("#")
    if h == -1:
        return False
    seg = raw[:h]
    return seg.count('"') % 2 == 1 or seg.count("'") % 2 == 1


def _looks_scalar(rest):
    key = rest.split(":", 1)[0]
    return " " in key or "/" in key or "." in key


def _scalar(val):
    if val in ("null", "~", ""):
        return None
    if val in ("[]",):
        return []
    if val in ("{}",):
        return {}
    if len(val) >= 2 and val[0] in "\"'" and val[-1] == val[0]:
        return val[1:-1]
    return val
