"""Independence-group accounting -- the arithmetic every confirmation rule rests on.

Ten syndicated copies of one wire report are **one** confirmation, not ten. Counting them
as ten is the single most consequential failure mode in the system (README line 416, dev
guide §12.3): it manufactures corroboration out of a single report, and every rule above
this module then reasons from a fabricated number.

So corroboration is never counted in documents. It is counted in ``independence_group``
values, and this module is the only place that counting happens.

Two deliberate conservatisms:

**A source with no ``independence_group`` counts toward no group.** A blank group is not a
new group -- treating it as one would let a missing field mint an independent confirmation.

**An evidence edge pointing at a source that is not in ``sources[]`` is dropped.** JSON
Schema cannot express that cross-array constraint (claim.schema.json says so explicitly);
the publication gate checks it. Until then, an unresolvable document cannot be credited as
independent evidence. :func:`dangling_evidence_source_ids` exists so the gate can find the
inconsistency rather than inheriting a silently reduced count.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final, Literal, TypeAlias

from gitnews.core import stable_unique

__all__ = [
    "CONTRADICTS",
    "SUPPORTS",
    "STANCES",
    "Record",
    "Stance",
    "dangling_evidence_source_ids",
    "evidence_source_ids",
    "event_independent_source_count",
    "groups_of",
    "independent_source_count",
    "index_sources",
    "resolve_evidence",
]

#: A schema-shaped record. Policy operates on the same mappings the store holds and the
#: publisher writes, so nothing has to be converted into a private object graph and back --
#: a conversion layer is one more place for the public contract and the code to disagree.
Record: TypeAlias = Mapping[str, Any]

Stance = Literal["supports", "contradicts"]

SUPPORTS: Final[Stance] = "supports"
CONTRADICTS: Final[Stance] = "contradicts"

#: The complete stance vocabulary (DATA_MODEL §12.9). "Mentions" is not a stance: a
#: document that neither supports nor contradicts a claim is not evidence for it.
STANCES: Final[tuple[Stance, ...]] = (CONTRADICTS, SUPPORTS)


def index_sources(sources: Iterable[Record] | Mapping[str, Record]) -> dict[str, Record]:
    """Build an ``id -> source document`` index.

    Accepts either an event's ``sources[]`` list or an already-built index, because callers
    upstream hold one or the other and neither should have to know which this module wants.
    """
    if isinstance(sources, Mapping):
        return {str(key): value for key, value in sources.items()}
    return {str(source["id"]): source for source in sources}


def evidence_source_ids(claim: Record, stance: Stance = SUPPORTS) -> tuple[str, ...]:
    """Source IDs cited by ``claim`` with the given stance, deduplicated and sorted.

    Sorted rather than in authored order: these IDs reach published decisions, and a list
    whose order depends on how the extractor happened to walk the document would show up as
    diff noise on an event whose evidence did not change (BUILD_PLAN 2.3).
    """
    ids = [
        str(edge["source_id"])
        for edge in claim.get("evidence", ())
        if edge.get("stance") == stance and "source_id" in edge
    ]
    return tuple(sorted(stable_unique(ids)))


def resolve_evidence(
    claim: Record,
    sources: Iterable[Record] | Mapping[str, Record],
    stance: Stance = SUPPORTS,
) -> tuple[Record, ...]:
    """The source documents cited by ``claim`` with ``stance``, in sorted-ID order.

    Unresolvable IDs are dropped: see the module docstring on why silence here is the
    conservative direction and how the gate still sees the problem.
    """
    index = index_sources(sources)
    return tuple(index[sid] for sid in evidence_source_ids(claim, stance) if sid in index)


def groups_of(sources: Iterable[Record]) -> tuple[str, ...]:
    """Distinct independence groups among ``sources``, sorted.

    ``stable_unique`` then ``sorted`` rather than ``set``: a set's iteration order is not
    guaranteed across processes and this value reaches published output.
    """
    groups = [
        str(source.get("independence_group") or "")
        for source in sources
        if str(source.get("independence_group") or "")
    ]
    return tuple(sorted(stable_unique(groups)))


def independent_source_count(
    sources: Iterable[Record] | Mapping[str, Record],
    claims: Sequence[Record],
) -> int:
    """``|{ s.independence_group : s ∈ sources, ∃ claim c with (s, "supports") ∈ c.evidence }|``

    BUILD_PLAN 2.4, verbatim. Documents that only contradict do not raise the count, and
    documents that support nothing do not raise it -- ``independent_source_count`` answers
    "how many independent parties assert something here", not "how many files do we hold".
    """
    index = index_sources(sources)
    supporting_ids: list[str] = []
    for claim in claims:
        supporting_ids.extend(evidence_source_ids(claim, SUPPORTS))
    documents = [index[sid] for sid in sorted(stable_unique(supporting_ids)) if sid in index]
    return len(groups_of(documents))


def event_independent_source_count(event: Record) -> int:
    """:func:`independent_source_count` applied to a whole event record.

    Recomputed rather than read from the event's own ``independent_source_count`` field:
    that field is derived and never authored (DATA_MODEL §13), so trusting the stored value
    would make a hand-edited number authoritative over the evidence it claims to summarize.
    """
    return independent_source_count(event.get("sources", ()), tuple(event.get("claims", ())))


def dangling_evidence_source_ids(event: Record) -> tuple[str, ...]:
    """Evidence edges whose ``source_id`` is absent from the event's ``sources[]``.

    Empty on a well-formed event. Non-empty means the record is internally inconsistent and
    the publication gate must reject it -- every rule in this package under-counts on such a
    record, and under-counting quietly is worse than failing loudly.
    """
    index = index_sources(event.get("sources", ()))
    missing: list[str] = []
    for claim in event.get("claims", ()):
        for stance in STANCES:
            missing.extend(
                sid for sid in evidence_source_ids(claim, stance) if sid not in index
            )
    return tuple(sorted(stable_unique(missing)))
