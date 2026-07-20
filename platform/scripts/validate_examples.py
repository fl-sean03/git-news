#!/usr/bin/env python3
"""Validate every file in ``schema/examples/`` against its schema.

This is the CI gate that keeps the published examples honest. An example that has drifted
from its schema is worse than no example: consumers build against examples, not prose.

Naming convention: ``<schema-short-name>.example.json`` validates against
``<schema-short-name>.schema.json``. A file that does not follow it is an error, not a skip --
silently ignoring an unrecognised example is exactly how coverage rots.

Exit status: 0 if everything validates, 1 otherwise.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "platform" / "src"))

from gitnews.schemas import (  # noqa: E402
    SchemaNotFound,
    iter_schema_names,
    validate,
)
from gitnews.core.canonical import canonical_json  # noqa: E402
import json  # noqa: E402


def main() -> int:
    examples_dir = REPO_ROOT / "schema" / "examples"
    if not examples_dir.is_dir():
        print(f"FAIL  no examples directory at {examples_dir}")
        return 1

    known = set(iter_schema_names())
    examples = sorted(examples_dir.glob("*.json"))
    if not examples:
        print(f"FAIL  no examples found in {examples_dir}")
        return 1

    failures = 0
    covered: set[str] = set()

    for path in examples:
        name = path.name.removesuffix(".json").removesuffix(".example")
        if name not in known:
            print(f"FAIL  {path.name}: '{name}' is not a known schema (known: {sorted(known)})")
            failures += 1
            continue

        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"FAIL  {path.name}: not valid JSON -- {exc}")
            failures += 1
            continue

        try:
            errors = validate(record, name)
        except SchemaNotFound as exc:
            print(f"FAIL  {path.name}: {exc}")
            failures += 1
            continue

        if errors:
            print(f"FAIL  {path.name}: {len(errors)} error(s) against {name}.schema.json")
            for err in errors[:5]:
                location = "/".join(str(p) for p in err.absolute_path) or "<root>"
                print(f"        {location}: {err.message}")
            failures += 1
            continue

        # Examples are published documentation. If one is not in canonical form, the
        # formatting consumers copy is not the formatting the publisher emits.
        if path.read_text(encoding="utf-8") != canonical_json(record):
            print(f"FAIL  {path.name}: not in canonical JSON form (sorted keys, 2-space indent)")
            failures += 1
            continue

        covered.add(name)
        print(f"ok    {path.name}")

    missing = sorted(known - covered)
    if missing:
        print(f"FAIL  schemas with no passing example: {missing}")
        failures += len(missing)

    print(f"\n{len(examples) - failures}/{len(examples)} examples valid; {len(covered)}/{len(known)} schemas covered")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
