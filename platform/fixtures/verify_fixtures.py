"""Load the whole fixture corpus through :class:`FixtureStore` and report per file.

    python platform/fixtures/verify_fixtures.py

Every file is checked twice over: once against its public JSON Schema, and once against the
invariants JSON Schema cannot state -- evidence edges resolving inside their own event,
denormalized publisher fields agreeing with the registry, derived scores agreeing with
their own formulas, arrays already in their declared sort order, and every record labelled
``"data_status": "fixture"``.

The table is per file rather than a single pass/fail because a corpus is the one artifact
where a partial failure is worth localizing: knowing that the corpus is broken is much less
useful than knowing which of twenty-five files broke it.

Exit status is 0 only if every file passes and the timeline reproduces the base corpus.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from gitnews.core import canonical_json
from gitnews.schemas import validate_or_raise
from gitnews.store import FixtureStore, ScenarioTimeline
from gitnews.store.scenario import ScenarioStep

FIXTURE_ROOT = Path(__file__).resolve().parent

#: Which public schema validates a file, by corpus directory. ``scenarios/`` is absent on
#: purpose: a scenario step is a test-harness object, not a published artifact, so it has
#: no public schema. Its *contents* do, and ScenarioStep.from_json validates each of them.
_SCHEMA_BY_DIR = {
    "registry": "source-registry",
    "source_documents": "source",
    "events": "event",
    "corrections": "correction",
}


def _check_file(path: Path) -> None:
    record: Any = json.loads(path.read_text(encoding="utf-8"))
    directory = path.parent.name
    schema = _SCHEMA_BY_DIR.get(directory)
    if schema is not None:
        validate_or_raise(record, schema)
        if directory == "registry":
            for publisher in record["publishers"]:
                if publisher["id"] in {"", None}:
                    raise ValueError("publisher with no id")
    else:
        ScenarioStep.from_json(record, source=path)

    if record.get("data_status") != "fixture":
        raise ValueError('data_status is not "fixture"')
    if canonical_json(record) != path.read_text(encoding="utf-8"):
        raise ValueError("file is not in canonical JSON form (sorted keys, 2-space indent)")


def main(root: Path = FIXTURE_ROOT) -> int:
    paths = sorted(p for p in root.rglob("*.json"))
    if not paths:
        print(f"no fixture files under {root}", file=sys.stderr)
        return 1

    width = max(len(str(p.relative_to(root))) for p in paths)
    failures: list[str] = []

    print(f"{'FILE'.ljust(width)}  RESULT")
    print(f"{'-' * width}  ------")
    for path in paths:
        relative = str(path.relative_to(root))
        try:
            _check_file(path)
        except Exception as exc:  # noqa: BLE001 -- the report is the point
            failures.append(f"{relative}: {exc}")
            print(f"{relative.ljust(width)}  FAIL")
        else:
            print(f"{relative.ljust(width)}  PASS")

    print()
    checks: list[tuple[str, str | None]] = []

    try:
        store = FixtureStore.from_directory(root)
        checks.append(
            (
                f"FixtureStore loads the corpus "
                f"({len(store.list_events())} events, "
                f"{len(store.list_publishers())} publishers, "
                f"{len(store.list_source_documents())} source documents, "
                f"{len(store.list_corrections())} corrections)",
                None,
            )
        )
    except Exception as exc:  # noqa: BLE001
        store = None
        checks.append(("FixtureStore loads the corpus", str(exc)))

    try:
        timeline = ScenarioTimeline.from_directory(root)
        replayed = list(timeline.replay())
        checks.append((f"ScenarioTimeline replays {len(replayed)} steps in order", None))
    except Exception as exc:  # noqa: BLE001
        timeline = None
        checks.append(("ScenarioTimeline replays 8 steps in order", str(exc)))

    if store is not None and timeline is not None:
        final = timeline.final_state()
        expected = {e["id"]: e for e in store.list_events()}
        actual = {e["id"]: e for e in final.list_events()}
        if expected == actual:
            checks.append(("timeline end state equals the base corpus in events/", None))
        else:
            differing = sorted(
                set(expected) ^ set(actual)
                | {k for k in set(expected) & set(actual) if expected[k] != actual[k]}
            )
            checks.append(
                (
                    "timeline end state equals the base corpus in events/",
                    f"differs for {differing}",
                )
            )

    for label, error in checks:
        if error is None:
            print(f"PASS  {label}")
        else:
            print(f"FAIL  {label} -- {error}")
            failures.append(f"{label}: {error}")

    print()
    if failures:
        print(f"{len(failures)} failure(s):")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print(f"all {len(paths)} fixture files pass, corpus is internally consistent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
