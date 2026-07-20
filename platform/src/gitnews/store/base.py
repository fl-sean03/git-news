"""The read seam between the event store and everything that publishes from it.

Dev guide §6.1 puts PostgreSQL behind this boundary in production; this build has a
JSON-backed :class:`~gitnews.store.fixture_store.FixtureStore`. Neither fact may reach the
publisher. Guide §2.2 is the reason: *Git is the publication layer, not the database.* A
publisher that knows it is reading fixtures will grow a fixture-shaped assumption, and the
first Postgres build will discover it in production rather than in a test.

So the contract is a :class:`typing.Protocol` rather than a base class. Nothing has to
inherit from anything, a Postgres implementation can be written without importing this
module at all, and a test double is a plain object with six methods. Structural typing is
what keeps the seam from turning into a framework.

Two properties every implementation owes its callers:

**Deterministic ordering.** Every ``list_*`` method returns a total order, declared in its
docstring here and identical across processes. The publisher sorts again before it writes
(``docs/DATA_MODEL.md`` §20), but a store that returned rows in whatever order the storage
engine felt like would make an unsorted path in the publisher invisible until it corrupted
a golden file. Ordering at both ends means a determinism bug fails loudly at the first one.

**Read-only.** There is no ``put_event``. Ingestion writes to the store through a different
path; publication only reads. Keeping mutation out of the type the publisher holds is how
the publication transaction stays reproducible (guide §16.2).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol, runtime_checkable

__all__ = [
    "CorrectionRecord",
    "EventRecord",
    "PublisherRecord",
    "RecordNotFound",
    "SourceDocumentRecord",
    "StoreError",
    "StoreProtocol",
]

#: Records cross this boundary as plain JSON-shaped mappings, not as typed objects.
#: They arrive validated against the public schema and are handed to renderers that
#: serialize them straight back to JSON; an intermediate dataclass layer would add a
#: second definition of every field to keep in sync with ``schema/`` for no gain.
EventRecord = Mapping[str, Any]
PublisherRecord = Mapping[str, Any]
CorrectionRecord = Mapping[str, Any]
SourceDocumentRecord = Mapping[str, Any]


class StoreError(Exception):
    """Base class for every store failure."""


class RecordNotFound(StoreError, LookupError):
    """Raised when a requested record does not exist.

    Derives from :class:`LookupError` rather than :class:`KeyError` so that ``str(exc)``
    reads as the message instead of its ``repr`` -- a failed publication build prints this
    text into a log a human reads.
    """


@runtime_checkable
class StoreProtocol(Protocol):
    """The read API the publisher is allowed to depend on."""

    def list_events(self) -> Sequence[EventRecord]:
        """Every event at its current version, ordered by ``id`` ascending.

        Current version only. Version history is a separate question with a separate
        method, because the publisher writes one file per event and asking it to pick a
        version out of a history is how the wrong one gets written.

        ``id`` ascending is a total order and, because IDs are ULIDs, it is also discovery
        order (``docs/DATA_MODEL.md`` §20). The publisher re-sorts by rank for the feed
        projections; this order is the stable one that keeps durable files from moving.
        """

    def get_event(self, event_id: str) -> EventRecord:
        """The current version of one event.

        Raises :class:`RecordNotFound` when the event does not exist. Returning ``None``
        would let a missing event become a null in a published artifact instead of a
        failed build.
        """

    def list_publishers(self) -> Sequence[PublisherRecord]:
        """Registry publishers, ordered by ``id`` ascending.

        The registry is authoritative for ``reliability_tier`` and ownership; the copies
        denormalized onto each event's ``sources[]`` are regenerated from here on every
        build rather than edited in place (ADR-0009).
        """

    def list_corrections(self) -> Sequence[CorrectionRecord]:
        """Correction records, ordered by ``published_at`` ascending then ``id`` ascending.

        The append-only order of ``corrections/YYYY-MM.jsonl``. Sorting by publication time
        rather than by event keeps the file append-only in practice as well as in policy: a
        new correction lands at the end, so the diff is one added line rather than an
        insertion into the middle of a rewritten file.
        """

    def list_source_documents(self) -> Sequence[SourceDocumentRecord]:
        """Full source documents, ordered by ``id`` ascending.

        These are the operational records behind the ``EmbeddedSource`` projections carried
        on events -- retrieval, compliance and parse metadata (ADR-0013). The publisher
        does not put them in the ledger; the CLI and the compliance audit read them.
        """

    def event_versions(self, event_id: str) -> Sequence[EventRecord]:
        """Every recorded version of one event, oldest first.

        Oldest-first is the order the versions were produced, which is what a history is.
        It is not a sort: ``metadata_only`` changes deliberately do not increment
        ``version`` (``docs/DATA_MODEL.md`` §9.1), so sorting by that field would not be a
        total order and would silently reorder two states that differ.

        Raises :class:`RecordNotFound` for an unknown event.
        """
