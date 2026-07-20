"""The ten-scenario timeline that drives the end-to-end publication proof.

Guide §35.4 names eight changes a news ledger has to be able to express; BUILD_PLAN §2.5
adds the two the eight leave untouched. Together they are the smallest set that exercises
every branch of the change vocabulary a consumer will meet:

``01_added`` ``02_developing`` ``03_confirmed`` ``04_corrected``
``05_retracted`` ``06_merged`` ``07_split`` ``08_rank_changed``
``09_removed`` ``10_metadata_only``

The last two are not decoration. ``removed`` is the only entry that produces a ``-`` in a
commit subject, and ``metadata_only`` is the only one that produces *no* symbol; without
them the diff-reconstruction proof never emits either, and a consumer's ability to
reconstruct a window exit or a no-symbol change is asserted nowhere end to end.

Replaying them produces eleven store states -- the empty ledger, then one per step. The
end-to-end test publishes each state as a real commit and then reconstructs what changed
using nothing but ``git diff`` and the CLI (BUILD_PLAN §1.3 step 5). That is the product's
central claim, so the timeline that tests it has to be data rather than test code: a
scenario written as a Python function is a scenario only this test can run.

**A step carries full event state, not a JSON patch.** A patch is smaller and worse. The
corpus is the ground truth for golden byte comparisons, so what a step means must be
readable without replaying the steps before it, and a mis-specified patch would surface as
an unexplainable golden diff several steps downstream. Full state also makes each scenario
file diffable against the previous one, which is the same property the published ledger
sells.

Nothing here reads a clock. Every step carries its own ``published_at`` and ``build_id``,
so a replay is a pure function of the corpus (guide §16.2).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from gitnews.core import validate_id, validate_ts
from gitnews.schemas import load_schema, validate_or_raise
from gitnews.store.base import CorrectionRecord, EventRecord
from gitnews.store.fixture_store import FixtureIntegrityError, FixtureStore

__all__ = ["SCENARIO_DIR", "SCENARIO_NAMES", "ScenarioStep", "ScenarioTimeline"]

SCENARIO_DIR: Final = Path("scenarios")

#: The ten scenarios in order (guide §35.4, BUILD_PLAN §2.5). Pinned here as well as in the
#: filenames so a renamed, duplicated or missing file fails the load instead of quietly
#: shortening the proof -- a nine-step timeline would still pass every assertion it happened
#: to contain.
SCENARIO_NAMES: Final = (
    "added",
    "developing",
    "confirmed",
    "corrected",
    "retracted",
    "merged",
    "split",
    "rank_changed",
    "removed",
    "metadata_only",
)

_FILENAME_RE: Final = re.compile(r"^(?P<step>\d{2})_(?P<name>[a-z_]+)\.json$")


@dataclass(frozen=True, slots=True)
class ScenarioStep:
    """One published batch: the state it writes, and what that state is expected to mean.

    ``expected_change_types`` is the step's assertion about itself -- the classification the
    publisher should independently derive by comparing this state against the previous one
    (``docs/METHODOLOGY.md`` §10). It is stated in the fixture rather than computed so the
    end-to-end test compares two independently-produced answers. A test that asked the
    publisher for the change type and then asserted it equalled the publisher's change type
    would pass no matter what the publisher did.
    """

    step: int
    name: str
    summary: str
    published_at: str
    build_id: str
    events: tuple[EventRecord, ...]
    corrections: tuple[CorrectionRecord, ...]
    removed: tuple[str, ...]
    expected_change_types: Mapping[str, str]

    @property
    def filename(self) -> str:
        """The corpus filename this step must live in."""
        return f"{self.step:02d}_{self.name}.json"

    @classmethod
    def from_json(cls, data: Mapping[str, Any], *, source: Path | None = None) -> ScenarioStep:
        """Parse and fully validate one scenario file.

        Every record inside is validated against its public schema here, before it can
        reach a store. A scenario step is the one place in the corpus where an event state
        exists outside ``fixtures/events/``, and an unvalidated one would be the single
        path by which a schema-invalid record could enter a published build.
        """
        where = str(source) if source is not None else "<scenario>"
        try:
            step = int(data["step"])
            name = str(data["name"])
            summary = str(data["summary"])
            published_at = validate_ts(str(data["published_at"]))
            build_id = validate_id(str(data["build_id"]), "bld")
            events = tuple(data["events"])
            corrections = tuple(data.get("corrections", ()))
            removed = tuple(str(v) for v in data.get("removed", ()))
            expected = dict(data["expected_change_types"])
        except (KeyError, TypeError, ValueError) as exc:
            raise FixtureIntegrityError(f"{where}: malformed scenario step -- {exc}") from exc

        if data.get("data_status") != "fixture":
            raise FixtureIntegrityError(f'{where}: data_status must be "fixture"')

        for event in events:
            validate_or_raise(event, "event")
        for correction in corrections:
            validate_or_raise(correction, "correction")

        written = {str(e["id"]) for e in events}
        for event_id, change_type in expected.items():
            validate_id(event_id, "evt")
            if change_type not in _change_types():
                raise FixtureIntegrityError(
                    f"{where}: {event_id} declares change type {change_type!r}, which is not "
                    f"in the frozen ChangeType vocabulary"
                )
            if event_id not in written:
                raise FixtureIntegrityError(
                    f"{where}: {event_id} is declared {change_type!r} but the step writes no "
                    f"state for it. A change type without a state is a claim the diff "
                    f"cannot support."
                )
        for event_id in sorted(written - set(expected)):
            raise FixtureIntegrityError(
                f"{where}: the step writes {event_id} but declares no change type for it"
            )
        for event_id in removed:
            validate_id(event_id, "evt")

        return cls(
            step=step,
            name=name,
            summary=summary,
            published_at=published_at,
            build_id=build_id,
            events=events,
            corrections=corrections,
            removed=removed,
            expected_change_types=expected,
        )


class ScenarioTimeline:
    """An ordered replay of the ten scenarios over a fixture corpus."""

    def __init__(self, *, base: FixtureStore, steps: Sequence[ScenarioStep]) -> None:
        self._base = base
        self._steps = tuple(steps)
        self._check_order()

    @classmethod
    def from_directory(cls, root: Path) -> ScenarioTimeline:
        """Load the timeline rooted at a fixture corpus directory."""
        root = Path(root)
        scenario_dir = root / SCENARIO_DIR
        if not scenario_dir.is_dir():
            raise FixtureIntegrityError(f"no scenario directory at {scenario_dir}")

        steps: list[ScenarioStep] = []
        for path in sorted(scenario_dir.glob("*.json")):
            match = _FILENAME_RE.match(path.name)
            if match is None:
                raise FixtureIntegrityError(
                    f"{path}: scenario files are named NN_name.json (e.g. 01_added.json)"
                )
            step = ScenarioStep.from_json(_load(path), source=path)
            if step.filename != path.name:
                raise FixtureIntegrityError(
                    f"{path}: declares step {step.step} named {step.name!r}, which belongs in "
                    f"{step.filename}"
                )
            steps.append(step)

        return cls(base=FixtureStore.reference_data(root), steps=steps)

    @property
    def steps(self) -> tuple[ScenarioStep, ...]:
        return self._steps

    @property
    def base(self) -> FixtureStore:
        """The empty ledger the replay starts from: registry and documents, no events."""
        return self._base

    def replay(self) -> Iterator[tuple[ScenarioStep, FixtureStore]]:
        """Yield each step alongside the store state that step produces.

        A generator rather than a list because the caller is publishing each state into a
        Git repository as it goes, and the interesting property -- that state N+1 differs
        from state N in exactly the declared way -- is a property of the sequence.
        """
        store = self._base
        for step in self._steps:
            store = store.apply(events=step.events, corrections=step.corrections)
            yield step, store

    def state_at(self, step: int) -> FixtureStore:
        """The store state after ``step`` (1-based). ``state_at(0)`` is the empty ledger."""
        if not 0 <= step <= len(self._steps):
            raise FixtureIntegrityError(
                f"step {step} is outside the timeline (0..{len(self._steps)})"
            )
        store = self._base
        for current in self._steps[:step]:
            store = store.apply(events=current.events, corrections=current.corrections)
        return store

    def final_state(self) -> FixtureStore:
        """The store after every step. Should equal the corpus in ``fixtures/events/``."""
        return self.state_at(len(self._steps))

    def _check_order(self) -> None:
        actual = tuple(s.name for s in self._steps)
        if actual != SCENARIO_NAMES:
            raise FixtureIntegrityError(
                f"timeline is {list(actual)}, expected the ten scenarios of guide 35.4 "
                f"and BUILD_PLAN 2.5 in order: {list(SCENARIO_NAMES)}"
            )
        for index, step in enumerate(self._steps, start=1):
            if step.step != index:
                raise FixtureIntegrityError(
                    f"step numbering is not contiguous: expected {index}, got {step.step}"
                )
        published = [s.published_at for s in self._steps]
        if published != sorted(published) or len(set(published)) != len(published):
            raise FixtureIntegrityError(
                "scenario published_at values must strictly increase; a timeline that goes "
                f"backwards cannot be replayed as commits: {published}"
            )


def _change_types() -> frozenset[str]:
    """The frozen ChangeType vocabulary, read from the public schema.

    Read rather than restated: a second copy of an enum is a second thing to update, and
    BUILD_PLAN §2.5 makes adding a member a governance act.
    """
    return frozenset(load_schema("common.defs.json")["$defs"]["ChangeType"]["enum"])


def _load(path: Path) -> Mapping[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FixtureIntegrityError(f"{path}: not valid JSON -- {exc}") from exc
