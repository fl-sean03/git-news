"""Float noise must never appear in a diff (BUILD_PLAN 2.3, ADR-0005).

``0.9300000000000001`` is what IEEE-754 produces where the pipeline meant ``0.93``. Left
alone it rewrites the event file on a build where nothing about the event changed, the event
appears in the diff, the commit subject counts it, and every consumer downstream is told a
story moved when it did not. At a five-minute cadence that is the whole feed, forever.

The defence is that every score crosses into the public record through
:func:`~gitnews.core.canonical.score`, which quantizes to three decimals with
``ROUND_HALF_EVEN``. This file attacks that from both ends: the arithmetic, and the
repository the arithmetic writes into.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from gitnews.core import score
from gitnews.publisher import classify_event
from gitnews.publisher.manifest import importance_delta
from gitnews.store import FixtureStore

from integration.ledger import (
    GOLDEN_BUILD_ID,
    GOLDEN_BUILD_TIME,
    corpus_store,
    git,
    init_repo,
    publish_state,
    tree_bytes,
)

pytestmark = pytest.mark.adversarial

#: Values a float pipeline actually produces where a human wrote the number on the right.
NOISY = (
    (0.29 + 0.64, 0.93),          # 0.9299999999999999
    (1 - 0.07, 0.93),             # 0.9299999999999999
    (3 * 0.31, 0.93),             # 0.9299999999999999
    (0.86 + 0.07, 0.93),          # 0.9299999999999999
    (sum([0.31] * 3), 0.93),      # 0.9299999999999999
    (0.1 * 3, 0.3),               # 0.30000000000000004
    (0.1 + 0.2, 0.3),             # 0.30000000000000004
)

#: Half-way values, where the choice of rounding mode is visible. ROUND_HALF_EVEN, not
#: half-up: half-up biases a long run of roundings upward, which over a full feed drifts
#: every importance score high (``core/canonical.py``).
HALF_WAY = (
    ("0.0625", 0.062),   # 2 is even -- rounds down
    ("0.0635", 0.064),   # 3 is odd  -- rounds up
    ("0.9305", 0.93),
    ("0.9315", 0.932),
)


def store_of(events: list[dict[str, Any]]) -> FixtureStore:
    base = corpus_store()
    return FixtureStore(
        registry={
            "schema_version": "0.1.0",
            "data_status": "fixture",
            "generated_at": GOLDEN_BUILD_TIME,
            "publishers": list(base.list_publishers()),
        },
        source_documents=base.list_source_documents(),
        event_history={str(e["id"]): [e] for e in events},
        corrections=list(base.list_corrections()),
        validate=False,
    )


def with_scores(importance: float, confidence: float) -> list[dict[str, Any]]:
    events = [json.loads(json.dumps(dict(e))) for e in corpus_store().list_events()]
    events[0]["importance"] = importance
    events[0]["confidence"] = confidence
    return events


@pytest.mark.parametrize("raw,expected", NOISY)
def test_score_erases_the_noise(raw: float, expected: float) -> None:
    assert repr(raw) != repr(expected), "this case carries no float noise to erase"
    assert score(raw) == expected
    # And the serialized form carries no tail either -- a float that compares equal can
    # still serialize long, and it is the serialized form that lands in the repository.
    assert json.dumps(score(raw)) == json.dumps(expected)


@pytest.mark.parametrize("raw,expected", HALF_WAY)
def test_score_rounds_half_to_even(raw: str, expected: float) -> None:
    assert score(Decimal(raw)) == expected


def test_a_noisy_score_produces_no_second_commit(tmp_path: Path) -> None:
    """The property the whole quantization rule exists for.

    Two builds of the same state, where the second holds the float-noisy spelling of the
    same number. The second must find nothing to publish. If it commits, every event in
    the ledger churns on every batch and ``git diff`` stops meaning anything.
    """
    repo = init_repo(tmp_path / "ledger")
    first = publish_state(
        store_of(with_scores(0.93, 0.9)),
        repo,
        build_time=GOLDEN_BUILD_TIME,
        build_id=GOLDEN_BUILD_ID,
    )
    assert first.committed
    head = git(repo, "rev-parse", "HEAD").strip()
    before = tree_bytes(repo)

    second = publish_state(
        store_of(with_scores(0.29 + 0.64, 3 * 0.3)),
        repo,
        build_time="2026-07-19T19:05:00Z",
        build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2J01",
    )
    assert not second.committed, (
        f"float noise produced a commit: {second.manifest.get('modified')}"
    )
    assert git(repo, "rev-parse", "HEAD").strip() == head
    assert tree_bytes(repo) == before


def test_classification_ignores_float_noise() -> None:
    """``classify_event`` normalizes both sides before comparing.

    Tested directly as well as through a build, because the build only proves the two
    happened to agree; this proves the comparison itself is quantized.
    """
    events = corpus_store().list_events()
    clean = json.loads(json.dumps(dict(events[0])))
    clean["importance"] = 0.93
    noisy = json.loads(json.dumps(clean))
    noisy["importance"] = 0.29 + 0.64
    assert noisy["importance"] != clean["importance"]  # the noise is real
    assert classify_event(clean, noisy) is None


def test_the_rank_change_threshold_is_decided_in_exact_arithmetic() -> None:
    """``0.62 - 0.61`` and ``0.71 - 0.70`` must both be a rank change.

    In IEEE-754 the first is ``0.010000000000000009`` and the second is
    ``0.009999999999999898``, so a float comparison against 0.01 accepts one and rejects
    the other for no reason a reader could defend -- and the rejected one is silently
    dropped from the ledger.
    """
    for low, high in ((0.61, 0.62), (0.70, 0.71), (0.29, 0.30), (0.0, 0.01)):
        delta = importance_delta({"importance": low}, {"importance": high})
        assert delta >= Decimal("0.01"), f"{high} - {low} measured {delta}"

    for low, high in ((0.61, 0.619), (0.70, 0.709)):
        delta = importance_delta({"importance": low}, {"importance": high})
        assert delta < Decimal("0.01"), f"{high} - {low} measured {delta}"


def test_sub_threshold_drift_accumulates_against_the_published_value(
    tmp_path: Path,
) -> None:
    """Ten 0.004 nudges are a rank change, not ten non-events.

    Classification compares against what was *published*, not against what was last
    computed. Measuring against the last computed value would let an event slide
    arbitrarily far in 0.009 steps while never once reporting a rank change -- which is a
    silent, unbounded drift in the number the feed is ordered by.
    """
    repo = init_repo(tmp_path / "ledger")
    publish_state(
        store_of(with_scores(0.500, 0.9)),
        repo,
        build_time=GOLDEN_BUILD_TIME,
        build_id=GOLDEN_BUILD_ID,
    )
    head = git(repo, "rev-parse", "HEAD").strip()

    importance = 0.500
    committed = 0
    for step in range(1, 8):
        importance = round(importance + 0.004, 3)
        result = publish_state(
            store_of(with_scores(importance, 0.9)),
            repo,
            build_time=f"2026-07-19T19:{step:02d}:00Z",
            build_id=f"bld_01K0A2Z6RMTH7N4J9W8G5A2J{step:02d}",
        )
        if result.committed:
            committed += 1
            assert result.manifest["rank_changed"], (
                "a commit driven by importance drift must be classified rank_changed, "
                f"got {result.manifest}"
            )

    assert committed >= 1, (
        f"importance drifted 0.500 -> {importance} across seven builds and the ledger "
        f"never once reported a rank change; sub-threshold drift is accumulating silently"
    )
    assert git(repo, "rev-parse", "HEAD").strip() != head


def test_no_published_number_serializes_with_a_float_tail(tmp_path: Path) -> None:
    """A whole-ledger sweep: every number in every artifact has at most three decimals.

    The arithmetic tests above check the functions. This checks the output, which is the
    only thing a consumer sees, and it would catch a renderer that bypassed ``score()``
    on a field nobody thought of.
    """
    repo = init_repo(tmp_path / "ledger")
    publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )

    def check(value: Any, where: str) -> list[str]:
        if isinstance(value, bool):
            return []
        if isinstance(value, float):
            text = repr(value)
            decimals = len(text.split(".")[1]) if "." in text else 0
            return [] if decimals <= 3 else [f"{where} = {text}"]
        if isinstance(value, dict):
            return [m for k, v in value.items() for m in check(v, f"{where}.{k}")]
        if isinstance(value, list):
            return [m for i, v in enumerate(value) for m in check(v, f"{where}[{i}]")]
        return []

    offenders: list[str] = []
    for path, payload in tree_bytes(repo).items():
        text = payload.decode("utf-8")
        if path.endswith(".jsonl"):
            for index, line in enumerate(text.splitlines()):
                if line.strip():
                    offenders += check(json.loads(line), f"{path}:{index + 1}")
        elif path.endswith(".json"):
            offenders += check(json.loads(text), path)
    assert not offenders, "numbers with more than three decimals:\n" + "\n".join(offenders)
