"""Independence grouping -- collapsing syndicated copies into one corroboration unit.

METHODOLOGY.md §6: *"Ten syndicated copies of one wire report are one source group, not ten
independent confirmations. Counting them as ten is the single most common way an automated
news system convinces itself of something false."* This module is where that collapse happens
for the signals that can be computed from the documents in hand.

**Two kinds of signal, and this module only computes one kind.** SOURCES.md §5 splits them:
ownership, syndication contracts, and shared reporting chains are *registry* facts, decided as
a governance act and reviewed by humans. Direct citation, common press releases, and
near-duplicate language are *per-batch* facts, computed deterministically from the documents.
Registry facts arrive here already decided, on
:attr:`DocumentFingerprint.independence_group` and :attr:`DocumentFingerprint.ownership_group`;
this module combines them with the per-batch fingerprint comparison and returns the union.

**Every grouping carries the signal that produced it.** :class:`GroupingEdge` records which
pair of documents was joined, by which signal, with what supporting detail. A grouping that
cannot say *why* two outlets were treated as one voice is an unauditable editorial judgement
wearing an algorithm's clothes, and independence is the judgement in this system with the most
riding on it.

**Grouping is directional in time** (SOURCES.md §5, METHODOLOGY.md §6). The earliest-published
member of a group is its :attr:`IndependenceGroup.origin_id`. Where the earliest time is tied,
or any member's publication time is unknown, there is **no** origin: an ordering the system
cannot establish must not become an independence claim it cannot support.

**Text stays out of this module.** It consumes fingerprints, never document bodies (ADR-0013).
The caller computes :func:`gitnews.dedup.simhash.simhash` against the private text store and
passes the 64-bit result.

Scope: this is document-level deduplication (guide §10.1). It is **not** story clustering
(guide §10.2) -- two independent reports of one earthquake belong to one event but two
independence groups, and nothing here tries to decide the former.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Final

from gitnews.core.canonical import clamp, sorted_records
from gitnews.core.ids import validate_id
from gitnews.core.timefmt import to_epoch_ms, validate_ts
from gitnews.dedup.simhash import hamming_distance
from gitnews.dedup.urls import canonical_url

__all__ = [
    "SYNDICATION_DISTANCE",
    "DocumentFingerprint",
    "GroupingEdge",
    "IndependenceGroup",
    "SIGNAL_STRENGTH",
    "Signal",
    "duplication_ratio",
    "group_documents",
    "independence_group_of",
]

#: Hamming distance at or below which two documents are treated as the same wire text.
#:
#: **Decided here** -- BUILD_PLAN §2 pins no dedup threshold -- and set from measurement, in
#: ``test_dedup_syndication.py`` and ``test_dedup_simhash.py``.
#:
#: Deliberately looser than :data:`gitnews.dedup.simhash.NEAR_DUPLICATE_DISTANCE` (8): that
#: constant answers "is this the same document", while this one has to survive everything a
#: subscriber does to a wire story. Measured on the fixture corpus, against a 33-shingle
#: report: byline appended 7 bits, lede localized 7, house headline added 5, one word
#: substituted 12, a copyright footer appended 14. Unrelated reports of different events
#: measure 33-35 bits apart -- essentially the 32 that two random fingerprints would give.
#: So the two populations are cleanly separated, and 14 sits inside the gap with 19 bits of
#: headroom below the nearest unrelated pair.
#:
#: Why 14 and not 16: a random pair falls within 14 bits with probability 3.5e-6, about 0.07
#: expected false pairs in a 200-document batch. At 16 that becomes 0.77 -- roughly one
#: fabricated grouping per batch, which is too many.
#:
#: **The error directions are not symmetric, and this threshold is biased accordingly.**
#: Grouping two independent reports together understates corroboration: the event looks less
#: confirmed than it is, and a human reviewing it sees a conservative number. Failing to group
#: two syndicated copies overstates corroboration: one wire report is counted twice and the
#: system convinces itself something is confirmed when a single newsroom said it once.
#: METHODOLOGY.md §6 names that second failure "the single most common way an automated news
#: system convinces itself of something false". When the evidence is ambiguous, group.
#:
#: Not calibrated against a labelled corpus. Guide §29's Phase 3 gate requires exactly that,
#: at scale, and this build neither has it nor claims it. In particular the threshold is
#: length-dependent in a way a single constant cannot express -- the same byline moves 7 bits
#: on a 33-shingle document and 5 on an 80-shingle one -- so short documents are where this
#: value is weakest.
SYNDICATION_DISTANCE: Final = 14


class Signal(str, Enum):
    """Why two documents were placed in one independence group.

    Ordered by the strength of the non-independence claim, strongest first: identity of the
    artifact, then identity of the outlet, then a governance declaration, then an inference
    from fingerprints. When several signals fire on one pair, the strongest is recorded --
    "these are the same bytes" is a more useful audit line than "these look similar".

    ``str`` mixin so the value serializes directly into a JSON audit record.
    """

    SAME_CANONICAL_URL = "same_canonical_url"
    IDENTICAL_CONTENT = "identical_content"
    IDENTICAL_NORMALIZED_TEXT = "identical_normalized_text"
    SHARED_PUBLISHER = "shared_publisher"
    REGISTRY_INDEPENDENCE_GROUP = "registry_independence_group"
    SHARED_OWNERSHIP = "shared_ownership"
    NEAR_DUPLICATE_TEXT = "near_duplicate_text"


#: Evaluation order, which is also the strength order documented on :class:`Signal`.
SIGNAL_STRENGTH: Final[tuple[Signal, ...]] = (
    Signal.SAME_CANONICAL_URL,
    Signal.IDENTICAL_CONTENT,
    Signal.IDENTICAL_NORMALIZED_TEXT,
    Signal.SHARED_PUBLISHER,
    Signal.REGISTRY_INDEPENDENCE_GROUP,
    Signal.SHARED_OWNERSHIP,
    Signal.NEAR_DUPLICATE_TEXT,
)


@dataclass(frozen=True, slots=True)
class DocumentFingerprint:
    """Everything grouping needs about one source document, and nothing more.

    A deliberately narrow projection of ``SourceDocument`` rather than the record itself. Two
    reasons: it keeps the private document text on the far side of the ADR-0013 boundary, and
    it lets this module be tested without depending on the store's row shape.

    ``published_at`` is optional because "unknown" is a real and consequential answer here --
    it is what suppresses the origin attribution. Note that ``SourceDocument.published_at`` is
    *required* by the public schema, so a caller building one of these from a stored document
    must track separately whether that value was stated by the publisher or filled in at
    retrieval. :class:`gitnews.connectors.base.SourceMetadata` carries that flag.
    """

    source_id: str
    publisher_id: str
    canonical_url: str
    content_hash: str
    normalized_text_hash: str
    simhash: int
    independence_group: str
    ownership_group: str
    published_at: str | None = None

    def __post_init__(self) -> None:
        validate_id(self.source_id, "src")
        validate_id(self.publisher_id, "pub")
        if canonical_url(self.canonical_url) != self.canonical_url:
            # Accepting a raw URL here would silently split one document's group in two, so
            # this fails loudly instead of canonicalizing on the caller's behalf.
            raise ValueError(
                f"canonical_url is not canonical: {self.canonical_url!r}; "
                "call gitnews.dedup.urls.canonical_url first"
            )
        for name in ("content_hash", "normalized_text_hash"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(self.simhash, int) or not 0 <= self.simhash < (1 << 64):
            raise ValueError(f"simhash must be a 64-bit int, got {self.simhash!r}")
        for name in ("independence_group", "ownership_group"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} must be a non-empty slug")
        if self.published_at is not None:
            validate_ts(self.published_at)


@dataclass(frozen=True, slots=True)
class GroupingEdge:
    """One pairwise grouping decision, with the evidence for it.

    ``left_id`` sorts before ``right_id`` so an edge has one spelling, not two.
    """

    left_id: str
    right_id: str
    signal: Signal
    detail: str

    def to_dict(self) -> dict[str, Any]:
        """Audit-record form. Keys sort into canonical order on serialization."""
        return {
            "detail": self.detail,
            "left_id": self.left_id,
            "right_id": self.right_id,
            "signal": self.signal.value,
        }


@dataclass(frozen=True, slots=True)
class IndependenceGroup:
    """A set of documents that corroborate each other zero times.

    ``group_id`` is a slug drawn from the registry independence groups of its members -- the
    origin's, or the lexicographically smallest when there is no origin. It is unique across
    the returned groups: any two documents declaring the same registry group are joined by
    :attr:`Signal.REGISTRY_INDEPENDENCE_GROUP`, so distinct output groups always draw their
    slugs from disjoint sets.
    """

    group_id: str
    member_ids: tuple[str, ...]
    origin_id: str | None
    edges: tuple[GroupingEdge, ...] = field(default_factory=tuple)

    @property
    def size(self) -> int:
        return len(self.member_ids)

    def to_dict(self) -> dict[str, Any]:
        """Audit-record form."""
        return {
            "edges": [edge.to_dict() for edge in self.edges],
            "group_id": self.group_id,
            "member_ids": list(self.member_ids),
            "origin_id": self.origin_id,
        }


def _classify(
    left: DocumentFingerprint, right: DocumentFingerprint, distance: int
) -> tuple[Signal, str] | None:
    """The strongest signal joining two documents, or ``None`` if they stay independent.

    Evaluated in :data:`SIGNAL_STRENGTH` order and returns on the first hit, so the recorded
    reason is always the most conclusive one available.
    """
    if left.canonical_url == right.canonical_url:
        return Signal.SAME_CANONICAL_URL, left.canonical_url
    if left.content_hash == right.content_hash:
        return Signal.IDENTICAL_CONTENT, left.content_hash
    if left.normalized_text_hash == right.normalized_text_hash:
        return Signal.IDENTICAL_NORMALIZED_TEXT, left.normalized_text_hash
    if left.publisher_id == right.publisher_id:
        return Signal.SHARED_PUBLISHER, left.publisher_id
    if left.independence_group == right.independence_group:
        return Signal.REGISTRY_INDEPENDENCE_GROUP, left.independence_group
    if left.ownership_group == right.ownership_group:
        return Signal.SHARED_OWNERSHIP, left.ownership_group
    # Empty fingerprints are excluded here rather than in hamming_distance: two documents that
    # yielded no text are not evidence of each other. Same rule as simhash.near_duplicate.
    if left.simhash and right.simhash:
        bits = hamming_distance(left.simhash, right.simhash)
        if bits <= distance:
            return Signal.NEAR_DUPLICATE_TEXT, f"hamming_distance={bits}"
    return None


def _origin_of(members: Sequence[DocumentFingerprint]) -> str | None:
    """The earliest-published member, or ``None`` when the order is not establishable.

    Returns ``None`` if any member's publication time is unknown or if the earliest time is
    shared. SOURCES.md §5: *"Where publication times are equal or unreliable, both collapse
    into a single group and neither is credited as the original."*
    """
    if len(members) == 1:
        return members[0].source_id
    if any(member.published_at is None for member in members):
        return None
    stamped = [(to_epoch_ms(m.published_at), m.source_id) for m in members]  # type: ignore[arg-type]
    earliest = min(epoch for epoch, _ in stamped)
    tied = [source_id for epoch, source_id in stamped if epoch == earliest]
    return tied[0] if len(tied) == 1 else None


class _DisjointSet:
    """Union-find keyed by source id. Union by lexicographically smaller root.

    Rank or size heuristics would make the representative depend on insertion order; the
    smaller id is a property of the data, so the same documents always produce the same roots
    regardless of the order they were handed in.
    """

    def __init__(self, keys: Iterable[str]) -> None:
        self._parent: dict[str, str] = {key: key for key in keys}

    def find(self, key: str) -> str:
        root = key
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[key] != root:  # path compression
            self._parent[key], key = root, self._parent[key]
        return root

    def union(self, left: str, right: str) -> None:
        left_root, right_root = self.find(left), self.find(right)
        if left_root == right_root:
            return
        if right_root < left_root:
            left_root, right_root = right_root, left_root
        self._parent[right_root] = left_root


def group_documents(
    documents: Iterable[DocumentFingerprint],
    *,
    distance: int = SYNDICATION_DISTANCE,
) -> tuple[IndependenceGroup, ...]:
    """Partition documents into independence groups, with the reasoning attached.

    Grouping is transitive by construction (union-find): if A and B share a wire text and B
    and C share an owner, all three are one voice. That is the conservative direction -- it
    can only ever *reduce* ``independent_source_count``, never inflate it.

    Comparison is the O(n²) pairwise scan, evaluated in sorted-id order. An LSH index would
    be the answer at ingest scale; a publication batch is tens to hundreds of documents, and
    an exact scan has no candidate-generation threshold to get subtly wrong.

    Returns groups sorted by ``group_id``, members and edges each in their own total order.
    Nothing here iterates a ``set`` (ADR-0005).
    """
    ordered = sorted_records(documents, key=lambda doc: doc.source_id)
    by_id = {doc.source_id: doc for doc in ordered}
    if len(by_id) != len(ordered):
        duplicates = [
            source_id for source_id, count in Counter(d.source_id for d in ordered).items() if count > 1
        ]
        raise ValueError(f"duplicate source ids in batch: {sorted(duplicates)}")
    if not ordered:
        return ()

    forest = _DisjointSet(by_id)
    edges: list[GroupingEdge] = []
    for index, left in enumerate(ordered):
        for right in ordered[index + 1 :]:
            classified = _classify(left, right, distance)
            if classified is None:
                continue
            signal, detail = classified
            forest.union(left.source_id, right.source_id)
            edges.append(GroupingEdge(left.source_id, right.source_id, signal, detail))

    clusters: dict[str, list[DocumentFingerprint]] = {}
    for doc in ordered:
        clusters.setdefault(forest.find(doc.source_id), []).append(doc)

    edges_by_root: dict[str, list[GroupingEdge]] = {}
    for edge in edges:
        edges_by_root.setdefault(forest.find(edge.left_id), []).append(edge)

    groups: list[IndependenceGroup] = []
    for root, members in clusters.items():
        origin_id = _origin_of(members)
        if origin_id is not None:
            group_id = by_id[origin_id].independence_group
        else:
            group_id = min(member.independence_group for member in members)
        groups.append(
            IndependenceGroup(
                group_id=group_id,
                member_ids=tuple(member.source_id for member in members),
                origin_id=origin_id,
                edges=tuple(
                    sorted_records(
                        edges_by_root.get(root, ()),
                        key=lambda e: (e.left_id, e.right_id),
                    )
                ),
            )
        )
    return tuple(sorted_records(groups, key=lambda g: (g.group_id, g.member_ids)))


def duplication_ratio(documents: Iterable[DocumentFingerprint]) -> float:
    """Fraction of documents that are near-duplicates of another in the same set.

    DATA_MODEL.md §13 defines this exactly: *"Fraction of ``sources[]`` that are
    near-duplicates of another document in the same set, by ``normalized_text_hash``
    comparison."* Implemented on that hash and nothing else -- widening it to SimHash
    proximity would give a different number under the same published name, and this value
    feeds the ranking duplication penalty (BUILD_PLAN §2.8), so the two must not drift.

    Returns 0.0 for an empty or single-document set.
    """
    hashes = [doc.normalized_text_hash for doc in documents]
    if len(hashes) < 2:
        return 0.0
    counts = Counter(hashes)
    duplicated = sum(count for count in counts.values() if count > 1)
    return clamp(duplicated / len(hashes))


def independence_group_of(
    groups: Sequence[IndependenceGroup],
) -> Mapping[str, str]:
    """Map each source id to the id of the group it landed in.

    The form the store wants when it writes ``independence_group`` back onto documents.
    """
    return {
        member_id: group.group_id for group in groups for member_id in group.member_ids
    }
