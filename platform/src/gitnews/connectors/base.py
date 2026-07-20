"""The source connector contract (dev guide §9.1).

Every source GIT News ingests from arrives through a connector implementing four methods:

===========================  ==========================================================
``discover(cursor)``         What is new since the cursor, without fetching bodies.
``fetch(item)``              Retrieve one discovered item as immutable bytes.
``normalize_metadata(raw)``  Turn a retrieval into the common document model.
``checkpoint()``             The cursor to resume from.
===========================  ==========================================================

Splitting discovery from fetching is what makes incremental ingestion possible: discovery is
cheap and idempotent, fetching is expensive and rate-limited, and a connector that conflated
them would have to re-download the world to find out nothing had changed.

**A connector that cannot state its access rights cannot be constructed.**

BUILD_PLAN §2.11 and guide §25.2 require every source to declare robots state, terms, licence,
redistribution rights, and a quotation ceiling. Those are enforced *here*, in
:class:`AccessPolicy` and :meth:`SourceConnector.__init__`, and not by a linter or a code
review checklist, because of how this particular field fails: an optional licence field is one
that gets left blank, and a blank licence field is indistinguishable from permission. The
enforcement survives a subclass that forgets to call ``super().__init__()`` --
:meth:`SourceConnector.__init_subclass__` wraps subclass constructors and re-checks after they
run. Getting an exception at construction is the point; a connector with no stated rights must
never reach the stage where it fetches something.

Time and entropy are inputs everywhere. ``retrieved_at`` is supplied by the transport that did
the retrieving, never read from the clock inside a connector -- the no-wallclock rule
(BUILD_PLAN §2.3) is AST-enforced, and fetching is exactly where a ``datetime.now()`` would
otherwise look reasonable.

Scope: this is the connector *contract* plus one RSS implementation
(:mod:`gitnews.connectors.rss`). Phase 2's exit gate is 25 approved sources ingesting
continuously for seven days (guide §28). This build does not claim it and cannot: there is no
live network in any of it.
"""

from __future__ import annotations

import functools
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Final

from gitnews.core.canonical import score
from gitnews.core.hashing import content_hash, normalize_text
from gitnews.core.ids import validate_id
from gitnews.core.timefmt import validate_ts
from gitnews.dedup.urls import InvalidUrl, canonical_url
from gitnews.schemas import load_schema

__all__ = [
    "MAX_QUOTATION_LIMIT",
    "AccessDenied",
    "AccessPolicy",
    "AccessPolicyError",
    "ConnectorCursor",
    "ConnectorError",
    "ConnectorRun",
    "DiscoveredItem",
    "FetchError",
    "FetchResponse",
    "Fetcher",
    "ParseError",
    "RawDocument",
    "SourceConnector",
    "SourceMetadata",
]

#: Absolute ceiling on quoted characters, from ``source.schema.json#/$defs/SourceDocument``.
#: A publisher's own limit may be lower; whichever is lower wins.
MAX_QUOTATION_LIMIT: Final = 300


class ConnectorError(Exception):
    """Base class for every failure originating in a connector."""


class FetchError(ConnectorError):
    """Retrieval failed. Transport-level: no response, a bad status, an empty body."""


class ParseError(ConnectorError):
    """A retrieved document could not be parsed into the common model."""


class AccessPolicyError(ConnectorError, ValueError):
    """A connector's declared access rights are missing, malformed, or self-contradictory."""


class AccessDenied(ConnectorError):
    """Refused to retrieve something the declared policy does not permit retrieving."""


@functools.cache
def _enum_values(definition: str) -> tuple[str, ...]:
    """Read an enum straight out of the public schema.

    Restating these vocabularies in Python would let them drift from the frozen contract, and
    the drift would surface as a publication-gate failure long after the connector was
    written -- so the schema is the single source of truth (guide §8.6).

    Searched in two places because the contract splits them deliberately: types shared across
    records (``ReliabilityTier``, ``SourceType``) live in ``common.defs.json``, while types
    only a source document uses (``RobotsState``, ``Redistribution``, ``ParseStatus``) live in
    ``source.schema.json``.
    """
    for schema_name in ("source", "common.defs.json"):
        definitions = load_schema(schema_name).get("$defs", {})
        if definition in definitions:
            return tuple(definitions[definition]["enum"])
    raise KeyError(f"no enum named {definition!r} in source.schema.json or common.defs.json")


@dataclass(frozen=True, slots=True)
class AccessPolicy:
    """What a source's terms permit, recorded per connector.

    Validated on construction against ``source.schema.json``, including the coherence rules
    the schema cannot express: a document that may not be redistributed cannot also carry a
    positive quotation allowance. Those combinations are not typos -- they are a connector
    claiming a right it has not established, which is the whole thing §25.2 exists to prevent.
    """

    robots_state: str
    terms_url: str
    license: str
    redistribution: str
    quotation_limit: int

    def __post_init__(self) -> None:
        allowed_robots = _enum_values("RobotsState")
        if self.robots_state not in allowed_robots:
            raise AccessPolicyError(
                f"robots_state must be one of {allowed_robots}, got {self.robots_state!r}"
            )
        allowed_redistribution = _enum_values("Redistribution")
        if self.redistribution not in allowed_redistribution:
            raise AccessPolicyError(
                f"redistribution must be one of {allowed_redistribution}, "
                f"got {self.redistribution!r}"
            )
        try:
            canonical_url(self.terms_url)
        except InvalidUrl as exc:
            raise AccessPolicyError(
                f"terms_url must be an absolute http(s) URL: {self.terms_url!r}"
            ) from exc
        if not isinstance(self.license, str) or not 1 <= len(self.license) <= 128:
            raise AccessPolicyError(
                "license must be a 1..128 character SPDX identifier or policy label; "
                "'unknown' is permitted and is the honest value where a publisher states "
                "no terms"
            )
        if not isinstance(self.quotation_limit, int) or isinstance(self.quotation_limit, bool):
            raise AccessPolicyError("quotation_limit must be an int")
        if not 0 <= self.quotation_limit <= MAX_QUOTATION_LIMIT:
            raise AccessPolicyError(
                f"quotation_limit must be in 0..{MAX_QUOTATION_LIMIT}, "
                f"got {self.quotation_limit}"
            )
        if self.redistribution in ("none", "metadata_only") and self.quotation_limit != 0:
            raise AccessPolicyError(
                f"redistribution={self.redistribution!r} permits no quotation, but "
                f"quotation_limit is {self.quotation_limit}"
            )
        if self.redistribution == "quote_limited" and self.quotation_limit == 0:
            raise AccessPolicyError(
                "redistribution='quote_limited' with quotation_limit=0 states a right it "
                "then withholds; use 'metadata_only' if no quotation is permitted"
            )

    @property
    def permits_fetch(self) -> bool:
        """False when robots directives disallowed retrieval.

        ``unknown`` permits fetching and is recorded as unknown; it is the honest answer where
        no directive was retrievable, and it constrains what may later be republished rather
        than blocking collection outright.
        """
        return self.robots_state != "disallowed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "license": self.license,
            "quotation_limit": self.quotation_limit,
            "redistribution": self.redistribution,
            "robots_state": self.robots_state,
            "terms_url": self.terms_url,
        }


@dataclass(frozen=True, slots=True)
class ConnectorCursor:
    """Resume position for one source.

    ``etag`` and ``last_modified`` are kept beside the content watermark because they are the
    only polite way to poll a feed: a conditional request that returns 304 costs the publisher
    nothing, and a connector that re-downloads a full feed every five minutes is the kind of
    behaviour that gets an ingester blocked.
    """

    source_key: str
    last_seen_at: str | None = None
    last_item_id: str | None = None
    etag: str | None = None
    last_modified: str | None = None

    def __post_init__(self) -> None:
        if not self.source_key:
            raise ValueError("cursor requires a source_key")
        if self.last_seen_at is not None:
            validate_ts(self.last_seen_at)

    def to_dict(self) -> dict[str, Any]:
        return {
            "etag": self.etag,
            "last_item_id": self.last_item_id,
            "last_modified": self.last_modified,
            "last_seen_at": self.last_seen_at,
            "source_key": self.source_key,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConnectorCursor:
        return cls(
            source_key=data["source_key"],
            last_seen_at=data.get("last_seen_at"),
            last_item_id=data.get("last_item_id"),
            etag=data.get("etag"),
            last_modified=data.get("last_modified"),
        )


@dataclass(frozen=True, slots=True)
class DiscoveredItem:
    """One item a source announced, before anything is fetched.

    ``published_at`` is optional and stays optional all the way through grouping: many feeds
    omit dates or emit unparseable ones, and "unknown" is the answer that suppresses origin
    attribution in :func:`gitnews.dedup.syndication.group_documents`. Filling it in with a
    guess here would destroy that signal silently.
    """

    item_id: str
    url: str
    canonical_url: str
    title: str | None = None
    summary: str | None = None
    author: str | None = None
    published_at: str | None = None
    language: str | None = None

    def __post_init__(self) -> None:
        if not self.item_id:
            raise ValueError("discovered item requires an item_id")
        if self.published_at is not None:
            validate_ts(self.published_at)


@dataclass(frozen=True, slots=True)
class FetchResponse:
    """What an injected fetcher hands back.

    ``retrieved_at`` comes from the transport rather than being read here: connector code may
    not call the clock (BUILD_PLAN §2.3), and the component that made the request is the one
    that actually knows when it happened.
    """

    url: str
    body: bytes
    media_type: str = "application/octet-stream"
    status: int = 200
    retrieved_at: str = ""
    etag: str | None = None
    last_modified: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.body, bytes):
            raise TypeError("fetch response body must be bytes; decoding is the parser's job")
        validate_ts(self.retrieved_at)


#: A fetcher takes a URL and returns a response. Injected rather than imported so the whole
#: connector stack is exercisable offline -- no unit test in this repository opens a socket.
Fetcher = Callable[[str], FetchResponse]


@dataclass(frozen=True, slots=True)
class RawDocument:
    """An immutable retrieval: the bytes, where they came from, and when.

    Carries the :class:`DiscoveredItem` that produced it, because for feed-based sources most
    of the useful metadata is in the feed entry rather than in the fetched body.
    """

    item: DiscoveredItem
    fetched_url: str
    body: bytes
    media_type: str
    retrieved_at: str
    status: int = 200

    def __post_init__(self) -> None:
        validate_ts(self.retrieved_at)

    @property
    def content_hash(self) -> str:
        """Hash of the exact retrieved bytes -- the document's immutable identity (§9.3)."""
        return content_hash(self.body)

    @property
    def text(self) -> str:
        """UTF-8 decoding of the body, undecodable bytes replaced.

        Replacement rather than an exception: a document with one bad byte is still evidence,
        and ``errors="replace"`` is deterministic, so the fingerprint of a mangled document is
        at least stable across builds.
        """
        return self.body.decode("utf-8", errors="replace")


@dataclass(frozen=True, slots=True)
class SourceMetadata:
    """A retrieval normalized into the public source-document model.

    Every field of ``source.schema.json#/$defs/SourceDocument`` except ``id``, which is
    assigned by the store when the document is admitted, not by the connector that found it.
    :meth:`to_source_document` completes the record.

    ``published_at_estimated`` is *not* a schema field and is not serialized. The schema
    requires ``published_at``, but feeds routinely omit it, so a connector must put something
    there; this flag preserves the distinction the schema cannot express, and
    :class:`gitnews.dedup.syndication.DocumentFingerprint` needs it to decide whether a
    publication time may be used to credit an origin.
    """

    title: str
    url: str
    canonical_url: str
    fetched_url: str
    published_at: str
    retrieved_at: str
    publisher_id: str
    publisher_name: str
    independence_group: str
    reliability_tier: str
    source_type: str
    language: str
    content_hash: str
    normalized_text_hash: str
    license: str
    redistribution: str
    robots_state: str
    quotation_limit: int
    connector_version: str
    parse_status: str
    paywalled: bool = False
    author: str | None = None
    data_status: str = "fixture"
    published_at_estimated: bool = False

    def __post_init__(self) -> None:
        validate_id(self.publisher_id, "pub")
        validate_ts(self.published_at)
        validate_ts(self.retrieved_at)
        if self.parse_status not in _enum_values("ParseStatus"):
            raise ValueError(f"invalid parse_status: {self.parse_status!r}")

    def to_source_document(self, source_id: str) -> dict[str, Any]:
        """Complete the record with an assigned id.

        The result validates against ``source.schema.json``; the connector tests assert that
        against the real schema rather than trusting this docstring.
        """
        validate_id(source_id, "src")
        document: dict[str, Any] = {
            "canonical_url": self.canonical_url,
            "connector_version": self.connector_version,
            "content_hash": self.content_hash,
            "data_status": self.data_status,
            "fetched_url": self.fetched_url,
            "id": source_id,
            "independence_group": self.independence_group,
            "language": self.language,
            "license": self.license,
            "normalized_text_hash": self.normalized_text_hash,
            "parse_status": self.parse_status,
            "paywalled": self.paywalled,
            "published_at": self.published_at,
            "publisher_id": self.publisher_id,
            "publisher_name": self.publisher_name,
            "quotation_limit": self.quotation_limit,
            "redistribution": self.redistribution,
            "reliability_tier": self.reliability_tier,
            "retrieved_at": self.retrieved_at,
            "robots_state": self.robots_state,
            "source_type": self.source_type,
            "title": self.title,
            "url": self.url,
        }
        if self.author is not None:
            document["author"] = self.author
        return document


def _require_policy(connector: object) -> None:
    """Post-construction check that a connector declared usable access rights."""
    policy = getattr(connector, "policy", None)
    if not isinstance(policy, AccessPolicy):
        raise AccessPolicyError(
            f"{type(connector).__name__} was constructed without a valid AccessPolicy. "
            "Every source must state robots_state, terms_url, license, redistribution and "
            "quotation_limit before it can be used (guide §25.2, BUILD_PLAN §2.11)."
        )
    for attribute in ("source_key", "publisher_id", "publisher_name", "independence_group"):
        if not getattr(connector, attribute, None):
            raise AccessPolicyError(
                f"{type(connector).__name__} was constructed without {attribute}"
            )


class SourceConnector(ABC):
    """Base class for every source connector (guide §9.1).

    Subclasses implement the four methods below. They do not have to remember to validate
    their access policy: whatever ``__init__`` they define is wrapped so the check runs after
    it, even if they never call ``super().__init__()``.
    """

    def __init__(
        self,
        *,
        source_key: str,
        publisher_id: str,
        publisher_name: str,
        independence_group: str,
        reliability_tier: str,
        policy: AccessPolicy,
        version: str,
        source_type: str = "primary_reporting",
        language: str = "en",
        ownership_group: str | None = None,
    ) -> None:
        if not isinstance(policy, AccessPolicy):
            raise AccessPolicyError(
                "policy must be an AccessPolicy stating this source's access rights"
            )
        if reliability_tier not in _enum_values("ReliabilityTier"):
            raise ValueError(f"invalid reliability_tier: {reliability_tier!r}")
        if source_type not in _enum_values("SourceType"):
            raise ValueError(f"invalid source_type: {source_type!r}")
        validate_id(publisher_id, "pub")
        self.source_key = source_key
        self.publisher_id = publisher_id
        self.publisher_name = publisher_name
        self.independence_group = independence_group
        self.ownership_group = ownership_group or independence_group
        self.reliability_tier = reliability_tier
        self.policy = policy
        self.version = version
        self.source_type = source_type
        self.language = language

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Wrap a subclass ``__init__`` so the policy check cannot be skipped.

        BUILD_PLAN §2.11 requires this to be a constructor-time error rather than a lint. A
        base-class check alone would not be: a subclass that defines its own ``__init__`` and
        omits ``super().__init__()`` would construct happily and fail much later, at the point
        where something asked it for rights it never had.
        """
        super().__init_subclass__(**kwargs)
        own_init = cls.__dict__.get("__init__")
        if own_init is None or getattr(own_init, "_gitnews_policy_checked", False):
            return

        @functools.wraps(own_init)
        def checked_init(self: Any, *args: Any, **init_kwargs: Any) -> None:
            own_init(self, *args, **init_kwargs)
            _require_policy(self)

        checked_init._gitnews_policy_checked = True  # type: ignore[attr-defined]
        cls.__init__ = checked_init  # type: ignore[method-assign]

    @abstractmethod
    def discover(self, cursor: ConnectorCursor | None = None) -> list[DiscoveredItem]:
        """Items available since ``cursor``, in a documented total order.

        Must be idempotent: the same source state and the same cursor produce the same list.
        """

    @abstractmethod
    def fetch(self, item: DiscoveredItem) -> RawDocument:
        """Retrieve one item's bytes. Raises :class:`AccessDenied` if policy forbids it."""

    @abstractmethod
    def normalize_metadata(self, raw: RawDocument) -> SourceMetadata:
        """Project a retrieval onto the common source-document model."""

    @abstractmethod
    def checkpoint(self) -> ConnectorCursor:
        """The cursor to resume from, reflecting everything discovered so far."""

    def guard_access(self) -> None:
        """Raise unless the declared policy permits retrieval. Called by ``fetch``."""
        if not self.policy.permits_fetch:
            raise AccessDenied(
                f"{self.source_key}: robots_state={self.policy.robots_state!r} forbids "
                "retrieval; see " + self.policy.terms_url
            )

    def normalized_text_hash(self, text: str) -> str:
        """The near-duplicate fingerprint for ``text`` (ADR-0013: hash public, text private)."""
        return content_hash(normalize_text(text))

    def advance(self, cursor: ConnectorCursor, **changes: Any) -> ConnectorCursor:
        """Return ``cursor`` with fields replaced. Cursors are immutable by design."""
        return replace(cursor, **changes)


@dataclass(frozen=True, slots=True)
class ConnectorRun:
    """Bookkeeping for one discovery pass. Reported, never inferred from timestamps."""

    source_key: str
    discovered: int = 0
    fetched: int = 0
    failed: int = 0
    skipped: int = 0
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def failure_ratio(self) -> float:
        attempted = self.fetched + self.failed
        return score(self.failed / attempted) if attempted else 0.0
