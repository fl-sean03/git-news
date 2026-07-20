"""A JSON-backed :class:`~gitnews.store.base.StoreProtocol` over the fixture corpus.

This is the store the whole Phase 1 proof runs on (guide §35.2). It exists so the
publication loop can be exercised end to end with no database, no network, and no clock --
the three things that would otherwise make the byte-identical rebuild gate untestable
(guide §16.2).

**Every record is validated against the public schema at load time, and a bad fixture is a
hard failure.** That ordering is deliberate. A fixture corpus is the ground truth every
golden test is measured against; if it can drift out of contract, every downstream test is
measuring against something the schema does not describe, and the first sign of trouble is
a golden diff nobody can explain. Loading loudly turns a corrupt corpus into a stack trace
at the point of corruption.

Schema validation is necessary and not sufficient, so the loader also checks what JSON
Schema structurally cannot express (see :func:`_check_event_integrity`): cross-array
references, denormalized copies agreeing with the registry, derived fields agreeing with
their own definitions, and the declared sort order of every array. Those are exactly the
invariants the publication gate enforces on generated output; enforcing them on input as
well means a fixture cannot hand the publisher a problem the publisher would be blamed for.

The store is immutable. :meth:`FixtureStore.apply` returns a *new* store rather than
mutating in place, so a scenario replay can hold on to every intermediate state at once --
which is what lets an end-to-end test diff step N against step N-1 without re-reading the
repository.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from gitnews.core import score, sorted_records
from gitnews.schemas import validate_or_raise
from gitnews.store.base import (
    CorrectionRecord,
    EventRecord,
    PublisherRecord,
    RecordNotFound,
    SourceDocumentRecord,
    StoreError,
)

__all__ = [
    "EVENTS_DIR",
    "CORRECTIONS_DIR",
    "REGISTRY_FILE",
    "SOURCE_DOCUMENTS_DIR",
    "FixtureIntegrityError",
    "FixtureStore",
]

#: Corpus layout. Fixed rather than configurable: the corpus is a single hand-built
#: artifact, and a search path would let a partially-populated directory load as a
#: silently smaller corpus.
REGISTRY_FILE: Final = Path("registry") / "publishers.json"
SOURCE_DOCUMENTS_DIR: Final = Path("source_documents")
EVENTS_DIR: Final = Path("events")
CORRECTIONS_DIR: Final = Path("corrections")

#: Fields a source record denormalizes from the registry, as ``source field -> registry
#: field``. These are regenerated on every build, so a fixture where they disagree with the
#: registry is describing a build that could not have produced it (ADR-0009). The two
#: vocabularies differ deliberately: a publisher has a ``name``, a document records the
#: ``publisher_name`` it was published under.
_DENORMALIZED_PUBLISHER_FIELDS: Final = {
    "publisher_name": "name",
    "reliability_tier": "reliability_tier",
}

#: Fields an event's ``sources[]`` entry projects from the full source document. Deliberately
#: excludes ``independence_group``: that value is per *document*, not per publisher -- a
#: syndicated copy carries the originating wire's group even though its publisher has its
#: own (see ``schema/source.schema.json``). It is compared against the document, which is
#: authoritative, and never against the registry.
_PROJECTED_DOCUMENT_FIELDS: Final = (
    "content_hash",
    "independence_group",
    "language",
    "published_at",
    "publisher_id",
    "publisher_name",
    "reliability_tier",
    "retrieved_at",
    "source_type",
    "title",
    "url",
)


class FixtureIntegrityError(StoreError, ValueError):
    """Raised when the fixture corpus is internally inconsistent.

    Distinct from :class:`gitnews.schemas.SchemaValidationError`: that one means a record
    is not shaped like the contract, this one means a set of individually-valid records
    disagrees with itself. The second is the more dangerous failure, because nothing in
    the published artifact looks wrong.
    """


class FixtureStore:
    """An immutable, fully-validated store over hand-authored JSON fixtures."""

    def __init__(
        self,
        *,
        registry: Mapping[str, Any] | None = None,
        source_documents: Iterable[SourceDocumentRecord] = (),
        event_history: Mapping[str, Sequence[EventRecord]] | None = None,
        corrections: Iterable[CorrectionRecord] = (),
        validate: bool = True,
    ) -> None:
        """Build a store from in-memory records.

        ``registry`` is the whole ``sources/registry.json`` document, not a bare list of
        publishers. The registry has its own published schema and its own ``generated_at``
        and ``data_status``; holding the envelope means the store validates the artifact
        that actually exists rather than a reassembled approximation of it.

        ``event_history`` maps an event id to every recorded version of it, oldest first.
        A store holding one version per event -- the ordinary case when loading a directory
        -- is just a history of length one, so there is no second code path for the case
        with history and the case without.
        """
        self._registry: Mapping[str, Any] | None = registry
        self._publishers: tuple[PublisherRecord, ...] = tuple(
            sorted_records(
                (registry or {}).get("publishers", ()), key=lambda p: str(p["id"])
            )
        )
        self._source_documents: tuple[SourceDocumentRecord, ...] = tuple(
            sorted_records(source_documents, key=lambda s: str(s["id"]))
        )
        self._corrections: tuple[CorrectionRecord, ...] = tuple(
            sorted_records(
                corrections, key=lambda c: (str(c["published_at"]), str(c["id"]))
            )
        )
        history = dict(event_history or {})
        # dict preserves insertion order; sorting the keys here means every traversal of
        # the mapping -- not only the ones that go through list_events -- is ordered.
        self._event_history: dict[str, tuple[EventRecord, ...]] = {
            event_id: tuple(history[event_id]) for event_id in sorted(history)
        }
        if validate:
            self._validate()

    # -- construction ----------------------------------------------------------------

    @classmethod
    def from_directory(cls, root: Path) -> FixtureStore:
        """Load the corpus rooted at ``root``.

        Files are read in sorted filename order so that a corpus split across differently
        named files loads identically on every filesystem. Filesystem enumeration order is
        not stable and must never reach a published artifact.
        """
        root = Path(root)
        if not root.is_dir():
            raise FixtureIntegrityError(f"fixture root is not a directory: {root}")

        registry_path = root / REGISTRY_FILE
        registry = _read_json(registry_path) if registry_path.is_file() else None

        source_documents = [_read_json(p) for p in _sorted_json(root / SOURCE_DOCUMENTS_DIR)]
        events = [_read_json(p) for p in _sorted_json(root / EVENTS_DIR)]
        corrections = [_read_json(p) for p in _sorted_json(root / CORRECTIONS_DIR)]

        history: dict[str, list[EventRecord]] = {}
        for event in events:
            event_id = str(event["id"])
            if event_id in history:
                raise FixtureIntegrityError(
                    f"event {event_id} appears in more than one file under {root / EVENTS_DIR}"
                )
            history[event_id] = [event]

        return cls(
            registry=registry,
            source_documents=source_documents,
            event_history=history,
            corrections=corrections,
        )

    @classmethod
    def reference_data(cls, root: Path) -> FixtureStore:
        """Load only the registry and the source documents -- no events, no corrections.

        This is the store as it exists before anything has been published: the publisher
        registry and the retrieved-document corpus are *inputs* to the ledger, not entries
        in it. A scenario replay starts here, so that step 01 genuinely adds an event to an
        empty feed rather than to a feed that already contains the answer.
        """
        root = Path(root)
        registry_path = root / REGISTRY_FILE
        return cls(
            registry=_read_json(registry_path) if registry_path.is_file() else None,
            source_documents=[
                _read_json(p) for p in _sorted_json(root / SOURCE_DOCUMENTS_DIR)
            ],
        )

    def apply(
        self,
        events: Iterable[EventRecord] = (),
        corrections: Iterable[CorrectionRecord] = (),
    ) -> FixtureStore:
        """Return a new store with ``events`` upserted and ``corrections`` appended.

        Upsert semantics: an event already present gains a version at the end of its
        history, an event not present starts one. The previous store is untouched, so a
        caller replaying a timeline ends up holding every state it passed through.
        """
        history = {k: list(v) for k, v in self._event_history.items()}
        for event in events:
            history.setdefault(str(event["id"]), []).append(event)
        return FixtureStore(
            registry=self._registry,
            source_documents=self._source_documents,
            event_history=history,
            corrections=[*self._corrections, *corrections],
        )

    # -- StoreProtocol ---------------------------------------------------------------

    def list_events(self) -> list[EventRecord]:
        """Current version of every event, ``id`` ascending."""
        return [self._copy(versions[-1]) for versions in self._event_history.values()]

    def get_event(self, event_id: str) -> EventRecord:
        """Current version of one event."""
        return self._copy(self._versions(event_id)[-1])

    def list_publishers(self) -> list[PublisherRecord]:
        """Registry publishers, ``id`` ascending."""
        return [self._copy(p) for p in self._publishers]

    def list_corrections(self) -> list[CorrectionRecord]:
        """Corrections, ``published_at`` then ``id`` ascending."""
        return [self._copy(c) for c in self._corrections]

    def list_source_documents(self) -> list[SourceDocumentRecord]:
        """Full source documents, ``id`` ascending."""
        return [self._copy(s) for s in self._source_documents]

    def event_versions(self, event_id: str) -> list[EventRecord]:
        """Every version of one event, oldest first."""
        return [self._copy(v) for v in self._versions(event_id)]

    # -- helpers ---------------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._event_history)

    def __repr__(self) -> str:
        return (
            f"FixtureStore(events={len(self._event_history)}, "
            f"publishers={len(self._publishers)}, "
            f"source_documents={len(self._source_documents)}, "
            f"corrections={len(self._corrections)})"
        )

    def _versions(self, event_id: str) -> tuple[EventRecord, ...]:
        try:
            return self._event_history[event_id]
        except KeyError:
            raise RecordNotFound(f"no such event: {event_id}") from None

    @staticmethod
    def _copy(record: Mapping[str, Any]) -> dict[str, Any]:
        """Hand out a deep copy.

        The store is a source of truth for a build that must be reproducible. A caller that
        mutated a returned record in place would change what the *next* caller reads, and
        the resulting nondeterminism would surface as a golden-file diff with no cause
        anywhere near it. The corpus is small; the copy is not worth arguing about.
        """
        return copy.deepcopy(dict(record))

    # -- validation ------------------------------------------------------------------

    def _validate(self) -> None:
        if self._registry is not None:
            validate_or_raise(self._registry, "source-registry")
            _check_fixture_label(self._registry, "registry", str(REGISTRY_FILE))
        for document in self._source_documents:
            validate_or_raise(document, "source")
        for correction in self._corrections:
            validate_or_raise(correction, "correction")
        for versions in self._event_history.values():
            for event in versions:
                validate_or_raise(event, "event")

        publishers_by_id = {str(p["id"]): p for p in self._publishers}
        documents_by_id = {str(s["id"]): s for s in self._source_documents}

        _check_unique_ids("publisher", (str(p["id"]) for p in self._publishers))
        _check_unique_ids("source document", (str(s["id"]) for s in self._source_documents))
        _check_unique_ids("correction", (str(c["id"]) for c in self._corrections))

        for document in self._source_documents:
            _check_document_integrity(document, publishers_by_id)
        for event_id, versions in self._event_history.items():
            for event in versions:
                _check_event_integrity(event, publishers_by_id, documents_by_id)
            _check_version_history(event_id, versions)
        for correction in self._corrections:
            _check_correction_integrity(correction, self._event_history)


# -- module-level checks -------------------------------------------------------------
# Free functions rather than methods: each one states a single invariant, and a reader
# auditing "what does this store actually guarantee" can read the list without reading
# the class.


def _check_unique_ids(kind: str, ids: Iterable[str]) -> None:
    seen: set[str] = set()
    for value in ids:
        if value in seen:
            raise FixtureIntegrityError(f"duplicate {kind} id: {value}")
        seen.add(value)


def _check_fixture_label(record: Mapping[str, Any], kind: str, identifier: str) -> None:
    """Every record in this corpus must be labelled synthetic.

    BUILD_PLAN §2.10: this repository is public, and synthetic events that read like real
    news must never be mistakable for real news. The label is the machine-checkable half of
    that promise, so an unlabelled fixture is a corpus defect and not a stylistic one.
    """
    if record.get("data_status") != "fixture":
        raise FixtureIntegrityError(
            f'{kind} {identifier}: data_status must be "fixture", '
            f"got {record.get('data_status')!r}"
        )


def _check_document_integrity(
    document: Mapping[str, Any], publishers_by_id: Mapping[str, Mapping[str, Any]]
) -> None:
    document_id = str(document["id"])
    _check_fixture_label(document, "source document", document_id)

    publisher_id = str(document["publisher_id"])
    publisher = publishers_by_id.get(publisher_id)
    if publisher is None:
        raise FixtureIntegrityError(
            f"source document {document_id}: publisher_id {publisher_id} is not in the registry"
        )
    for field, registry_field in _DENORMALIZED_PUBLISHER_FIELDS.items():
        if document[field] != publisher[registry_field]:
            raise FixtureIntegrityError(
                f"source document {document_id}: {field}={document[field]!r} disagrees with "
                f"registry publisher {publisher_id} ({publisher[registry_field]!r}). "
                f"Denormalized copies are regenerated from the registry on every build "
                f"(ADR-0009)."
            )


def _check_event_integrity(
    event: Mapping[str, Any],
    publishers_by_id: Mapping[str, Mapping[str, Any]],
    documents_by_id: Mapping[str, Mapping[str, Any]],
) -> None:
    event_id = str(event["id"])
    _check_fixture_label(event, "event", event_id)

    sources: Sequence[Mapping[str, Any]] = event["sources"]
    claims: Sequence[Mapping[str, Any]] = event["claims"]
    source_ids = [str(s["id"]) for s in sources]

    _check_sorted(event_id, "sources[]", source_ids)
    _check_sorted(event_id, "claims[]", [str(c["id"]) for c in claims])
    _check_sorted(event_id, "topics[]", list(event["topics"]))
    _check_sorted(event_id, "locations[]", list(event["locations"]))
    _check_sorted(event_id, "entities[]", [str(e["id"]) for e in event["entities"]])
    for field in ("merged_from", "split_into"):
        if field in event:
            _check_sorted(event_id, f"{field}[]", [str(v) for v in event[field]])

    known_sources = set(source_ids)
    for claim in claims:
        claim_id = str(claim["id"])
        edges = [(str(e["source_id"]), str(e["stance"])) for e in claim["evidence"]]
        _check_sorted(event_id, f"claims[{claim_id}].evidence[]", edges)
        for source_id, _stance in edges:
            # schema/claim.schema.json states this constraint and notes that JSON Schema
            # cannot express it. This is where it gets expressed.
            if source_id not in known_sources:
                raise FixtureIntegrityError(
                    f"event {event_id}, claim {claim_id}: evidence cites {source_id}, "
                    f"which is not in the event's sources[]"
                )

    for source in sources:
        source_id = str(source["id"])
        publisher_id = str(source["publisher_id"])
        publisher = publishers_by_id.get(publisher_id)
        if publisher is None:
            raise FixtureIntegrityError(
                f"event {event_id}, source {source_id}: publisher_id {publisher_id} "
                f"is not in the registry"
            )
        for field, registry_field in _DENORMALIZED_PUBLISHER_FIELDS.items():
            if source[field] != publisher[registry_field]:
                raise FixtureIntegrityError(
                    f"event {event_id}, source {source_id}: {field}={source[field]!r} "
                    f"disagrees with registry publisher {publisher_id} "
                    f"({publisher[registry_field]!r})"
                )
        document = documents_by_id.get(source_id)
        if document is not None:
            for field in _PROJECTED_DOCUMENT_FIELDS:
                if source[field] != document[field]:
                    raise FixtureIntegrityError(
                        f"event {event_id}, source {source_id}: {field}={source[field]!r} "
                        f"disagrees with the source document ({document[field]!r})"
                    )

    _check_derived_confidence(event)
    _check_derived_independence(event)
    _check_derived_duplication(event, documents_by_id)


def _check_derived_confidence(event: Mapping[str, Any]) -> None:
    """``confidence`` must equal its own definition.

    BUILD_PLAN §2.7. A hand-authored derived field is a value that silently stops matching
    its definition, and this one is printed next to every headline in the feed.
    """
    core = [c["confidence"] for c in event["claims"] if c["core"]]
    expected = (
        score(0.7 * (sum(core) / len(core)) + 0.3 * min(core)) if core else score(0.0)
    )
    if score(event["confidence"]) != expected:
        raise FixtureIntegrityError(
            f"event {event['id']}: confidence={event['confidence']} but the "
            f"0.7*mean + 0.3*min rule over {len(core)} core claim(s) gives {expected}"
        )


def _check_derived_independence(event: Mapping[str, Any]) -> None:
    """``independent_source_count`` must equal its own definition.

    ``|{ s.independence_group : s in sources, exists claim c with (s, "supports") in
    c.evidence }|``. This is the number the README puts its trust argument on (line 416),
    and getting it wrong manufactures independent confirmation out of a single report.
    """
    supporting = {
        str(edge["source_id"])
        for claim in event["claims"]
        for edge in claim["evidence"]
        if edge["stance"] == "supports"
    }
    groups = {
        str(s["independence_group"])
        for s in event["sources"]
        if str(s["id"]) in supporting
    }
    if event["independent_source_count"] != len(groups):
        raise FixtureIntegrityError(
            f"event {event['id']}: independent_source_count="
            f"{event['independent_source_count']} but {len(groups)} distinct independence "
            f"group(s) support at least one claim"
        )


def _check_derived_duplication(
    event: Mapping[str, Any], documents_by_id: Mapping[str, Mapping[str, Any]]
) -> None:
    """``ranking_hints.duplication_ratio`` must equal its own definition.

    Fraction of ``sources[]`` that share a ``normalized_text_hash`` with another document
    in the same set (``docs/DATA_MODEL.md`` §13). Checked only when every source in the
    event resolves to a full document, since the hash lives there and not on the embedded
    projection.
    """
    hints = event.get("ranking_hints")
    if not hints or "duplication_ratio" not in hints:
        return
    sources = event["sources"]
    documents = [documents_by_id.get(str(s["id"])) for s in sources]
    if any(d is None for d in documents):
        return
    hashes = [str(d["normalized_text_hash"]) for d in documents if d is not None]
    duplicated = sum(1 for h in hashes if hashes.count(h) > 1)
    expected = score(duplicated / len(hashes)) if hashes else score(0.0)
    if score(hints["duplication_ratio"]) != expected:
        raise FixtureIntegrityError(
            f"event {event['id']}: ranking_hints.duplication_ratio="
            f"{hints['duplication_ratio']} but {duplicated} of {len(hashes)} sources share a "
            f"normalized_text_hash, giving {expected}"
        )


def _check_version_history(event_id: str, versions: Sequence[Mapping[str, Any]]) -> None:
    """A history must be non-empty, monotonic in ``version``, and fixed in ``first_seen``.

    ``version`` may repeat -- a ``metadata_only`` change does not bump it -- but it may
    never go backwards. ``first_seen`` may never move at all: it determines the event's
    file path, and a moved file appears in a diff as a delete plus an add, which reports an
    updated event as a removed one (guide §17.2).
    """
    if not versions:
        raise FixtureIntegrityError(f"event {event_id}: empty version history")
    first_seen = versions[0]["first_seen"]
    previous = 0
    for state in versions:
        if str(state["id"]) != event_id:
            raise FixtureIntegrityError(
                f"event {event_id}: history contains a state for {state['id']}"
            )
        if state["version"] < previous:
            raise FixtureIntegrityError(
                f"event {event_id}: version went backwards ({previous} -> {state['version']})"
            )
        if state["first_seen"] != first_seen:
            raise FixtureIntegrityError(
                f"event {event_id}: first_seen moved ({first_seen} -> {state['first_seen']}); "
                f"it determines the file path and must never change"
            )
        previous = state["version"]


def _check_correction_integrity(
    correction: Mapping[str, Any], event_history: Mapping[str, Sequence[Mapping[str, Any]]]
) -> None:
    correction_id = str(correction["id"])
    _check_fixture_label(correction, "correction", correction_id)

    event_id = str(correction["event_id"])
    versions = event_history.get(event_id)
    if versions is None:
        raise FixtureIntegrityError(
            f"correction {correction_id}: event_id {event_id} is not in the store"
        )
    claim_id = correction.get("claim_id")
    if claim_id is not None:
        known = {str(c["id"]) for state in versions for c in state["claims"]}
        if str(claim_id) not in known:
            raise FixtureIntegrityError(
                f"correction {correction_id}: claim_id {claim_id} does not appear in any "
                f"version of event {event_id}"
            )


def _check_sorted(event_id: str, where: str, values: Sequence[Any]) -> None:
    """Arrays arrive already in their declared order.

    ``docs/DATA_MODEL.md`` §20 gives every published array a total order. The publisher
    sorts before writing, so an unsorted fixture would still produce correct output -- and
    that is the problem: the fixture would then be the one artifact in the system exempt
    from the rule, and the exemption would be invisible until someone diffed it by hand.
    """
    if list(values) != sorted(values):
        raise FixtureIntegrityError(
            f"event {event_id}: {where} is not in its declared sort order (see "
            f"docs/DATA_MODEL.md 20): {values!r}"
        )


def _sorted_json(directory: Path) -> list[Path]:
    return sorted(directory.glob("*.json")) if directory.is_dir() else []


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FixtureIntegrityError(f"{path}: not valid JSON -- {exc}") from exc
