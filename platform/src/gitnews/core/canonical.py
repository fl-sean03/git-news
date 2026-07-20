"""Canonical serialization -- the byte-level basis of the Phase 1 exit gate.

Dev guide §16.2: *"Given the same database snapshot ... the publisher must produce
byte-identical output."* Everything published goes through this module.

Three decisions carry that guarantee:

**Keys are sorted, output is indented.** Compact JSON would be smaller, but the product is
a Git diff a human can read (§1.3). Two spaces, sorted keys, one field per line: a changed
confidence score shows up as a one-line diff instead of a rewritten blob.

**Scores are quantized before they are ever compared.** IEEE-754 arithmetic produces
``0.9300000000000001`` where the pipeline meant ``0.93``. Left alone, that rewrites files
whose meaning never changed. Every score crosses into the public record through
:func:`score`, which rounds half-to-even at three decimals.

**Arrays are never emitted in insertion order.** :func:`sorted_records` gives every list a
declared total order, so a set iteration or a dict rehash upstream cannot reorder output.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any, TypeVar

__all__ = [
    "SCORE_PLACES",
    "RANK_CHANGE_THRESHOLD",
    "score",
    "clamp",
    "canonical_json",
    "canonical_jsonl",
    "write_json",
    "write_jsonl",
    "write_text",
    "sorted_records",
    "stable_unique",
]

#: Decimal places retained for every public score. Three is enough to express the 0.01
#: rank-change threshold with a margin, and few enough to keep diffs quiet.
SCORE_PLACES = 3

_QUANTUM = Decimal(1).scaleb(-SCORE_PLACES)

#: Stored ``importance`` must move by at least this much before the event file is rewritten and a
#: ``rank_changed`` entry appears in the manifest (BUILD_PLAN 2.8). Comfortably above the 0.001
#: quantization step above, so the threshold is about materiality and not floating-point noise.
#:
#: Defined *here*, in the leaf layer, because two layers need it and neither may import the other:
#: :func:`gitnews.ranking.score.rank_changed` is the predicate, and
#: :func:`gitnews.publisher.manifest.change_type` is the caller that emits the entry. The
#: publisher deliberately does not import ranking (see ``publisher/render.py::rank_score_for``),
#: so a shared constant has to live below both or be copied into each -- and it was copied, which
#: let the two drift silently.
RANK_CHANGE_THRESHOLD: Decimal = Decimal("0.01")

T = TypeVar("T")


def score(value: float | int | Decimal) -> float:
    """Quantize a score to the published precision.

    Half-to-even rather than half-up: half-up biases a long run of roundings upward, which
    over a full feed would drift importance scores high.
    """
    quantized = Decimal(str(value)).quantize(_QUANTUM, rounding=ROUND_HALF_EVEN)
    # Normalizing through float keeps json.dumps emitting `0.93`, not `0.930`.
    return float(quantized)


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    """Constrain to a range and quantize. Scores are defined on [0, 1]."""
    return score(min(max(value, low), high))


def _default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    raise TypeError(f"{type(obj).__name__} is not JSON-serializable in a public artifact")


def canonical_json(obj: Any) -> str:
    """Serialize to canonical JSON text, newline-terminated."""
    return (
        json.dumps(
            obj,
            sort_keys=True,
            indent=2,
            ensure_ascii=False,
            separators=(",", ": "),
            default=_default,
            allow_nan=False,
        )
        + "\n"
    )


def canonical_jsonl(rows: Iterable[Mapping[str, Any]]) -> str:
    """Serialize rows to JSONL: one compact object per line, keys sorted.

    JSONL is compact per line by design -- it is a stream format read a record at a time,
    where the readable-diff argument for indentation does not apply.
    """
    lines = [
        json.dumps(
            row,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            default=_default,
            allow_nan=False,
        )
        for row in rows
    ]
    return "".join(line + "\n" for line in lines)


def write_text(path: Path, text: str) -> Path:
    """Write text with LF endings, creating parents. Returns the path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def write_json(path: Path, obj: Any) -> Path:
    """Write a canonical JSON artifact."""
    return write_text(path, canonical_json(obj))


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> Path:
    """Write a canonical JSONL artifact."""
    return write_text(path, canonical_jsonl(rows))


def sorted_records(
    records: Iterable[T], key: Callable[[T], Any], *, reverse: bool = False
) -> list[T]:
    """Sort with an explicit key.

    A thin wrapper, kept because it makes ``sorted_records(...)`` greppable: an audit can
    confirm that every published array passed through a declared ordering.
    """
    return sorted(records, key=key, reverse=reverse)


def stable_unique(values: Sequence[T]) -> list[T]:
    """Deduplicate while preserving first-seen order.

    Used where a ``set`` would be the obvious choice and the wrong one -- set iteration
    order is not guaranteed across processes, so it cannot touch published output.
    """
    seen: dict[T, None] = {}
    for value in values:
        seen.setdefault(value, None)
    return list(seen)
