"""RSS 2.0 and Atom connector.

Feeds are the access method most publishers actually sanction (``AccessMethod.rss`` /
``AccessMethod.atom`` in ``source-registry.schema.json``), which makes this the first
connector worth building and the one the contract in :mod:`gitnews.connectors.base` was
shaped around.

**Source content is hostile input.** Dev guide §24 and BUILD_PLAN §2.11 name XML parsing
specifically, and the two threats are specific:

- *Entity expansion* ("billion laughs"): a DTD defining nested entities that expand to
  gigabytes, exhausting memory before a single item is read.
- *External entity references* (XXE): an entity pointing at ``file:///etc/passwd`` or an
  internal URL, turning the ingester into a file-read and SSRF primitive.

Both are refused here by parsing exclusively through :mod:`defusedxml` with ``forbid_dtd``,
``forbid_entities`` and ``forbid_external`` all on. ``forbid_dtd`` is the strongest of the
three and rejects any ``DOCTYPE`` at all: a syndication feed has no legitimate need for one,
so refusing the whole construct is cheaper than reasoning about which DTDs are safe.
``tests/unit/test_connectors_rss.py`` asserts the hostile fixture is rejected rather than
parsed.

**Nothing in this module opens a socket.** The fetcher is a callable passed to the
constructor (:data:`gitnews.connectors.base.Fetcher`). ``requests`` and ``urllib.request`` are
not imported here at all -- not at module scope, not lazily. ``urllib.parse`` *is* imported,
and is pure string manipulation with no I/O. That is what makes every connector test in this
repository offline and deterministic.

**Real feeds are broken in predictable ways**, and each is handled rather than raised on:
missing dates, unparseable dates, dates in RFC 822 (RSS) or RFC 3339 (Atom), relative links,
HTML entities a DTD-less parser cannot resolve, CDATA sections, missing GUIDs, and missing
titles. A connector that rejects a feed over one malformed ``pubDate`` loses every other item
in it.

Scope: this is the ingestion *foundation*. Guide §28's Phase 2 gate -- 25 approved sources
ingesting continuously for seven days -- is not met and not claimed.
"""

from __future__ import annotations

import html.entities
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import urljoin  # pure string manipulation; no network

from defusedxml.ElementTree import ParseError as XmlParseError
from defusedxml.ElementTree import fromstring as defused_fromstring
from defusedxml.common import DefusedXmlException

from gitnews.core.canonical import sorted_records
from gitnews.core.hashing import content_hash
from gitnews.core.timefmt import format_ts, to_epoch_ms
from gitnews.connectors.base import (
    AccessPolicy,
    ConnectorCursor,
    DiscoveredItem,
    Fetcher,
    FetchError,
    FetchResponse,
    ParseError,
    RawDocument,
    SourceConnector,
    SourceMetadata,
)
from gitnews.dedup.urls import InvalidUrl, canonical_url

__all__ = [
    "CONNECTOR_VERSION",
    "FIXTURES_DIR",
    "HostileFeedError",
    "ParsedFeed",
    "RssConnector",
    "list_fixtures",
    "parse_feed",
    "read_fixture",
    "static_fetcher",
]

#: Recorded on every document this connector produces, so a parsing regression is traceable
#: to a version rather than inferred from retrieval dates (``SourceDocument.connector_version``).
CONNECTOR_VERSION: Final = "rss-0.1.0"

#: Recorded RSS/Atom samples, including deliberately malformed and deliberately hostile ones.
#: A directory of data, not a package -- nothing imports it, so it carries no ``__init__.py``.
FIXTURES_DIR: Final = Path(__file__).resolve().parent / "fixtures"

_ATOM_NS: Final = "http://www.w3.org/2005/Atom"
_DC_NS: Final = "http://purl.org/dc/elements/1.1/"

#: Bound from ``source.schema.json``: ``title`` is ``maxLength: 500``. Enforced at the parse
#: boundary so an oversized title is truncated where it enters, not rejected at the gate.
_MAX_TITLE: Final = 500
_MAX_SUMMARY: Final = 2000

#: Cap on the body text fed to the near-duplicate fingerprint. Bounds the work an oversized
#: response can cause (guide §24) and, because it is a fixed cap rather than a proportional
#: one, two copies of one story truncate at the same point and still fingerprint alike.
_MAX_BODY_TEXT: Final = 200_000

_XML_DECL: Final = re.compile(rb"^\s*<\?xml[^>]*encoding\s*=\s*[\"']([A-Za-z0-9._-]+)[\"']")
_TAG: Final = re.compile(r"<[^>]*>")
_WS: Final = re.compile(r"\s+")

#: The five entities XML defines itself. Everything else needs a DTD, which is forbidden.
_XML_ENTITIES: Final[frozenset[str]] = frozenset({"amp", "lt", "gt", "quot", "apos"})

#: Matches every ``&`` in the document: as a named reference, as a numeric reference, or bare.
#: Matching all three in one pass is what lets :func:`_repair_entities` be total -- a pattern
#: that only matched well-formed references would leave the bare ones to kill the parse.
_AMPERSAND: Final = re.compile(r"&(?:(?P<name>[A-Za-z][A-Za-z0-9]{0,31});|#[0-9]+;|#[xX][0-9A-Fa-f]+;)?")


class HostileFeedError(ParseError):
    """A feed tried something a feed has no reason to try.

    Separate from :class:`gitnews.connectors.base.ParseError` because the two need different
    responses: malformed XML is a publisher bug worth retrying, while an entity-expansion
    attempt is an attack on the ingester and belongs in a security log.
    """


@dataclass(frozen=True, slots=True)
class ParsedFeed:
    """A parsed feed: what kind it was, its channel-level metadata, and its items."""

    feed_type: str
    title: str | None
    language: str | None
    items: tuple[DiscoveredItem, ...]


def _local(tag: str) -> str:
    """Local name of a possibly namespaced tag. Atom is namespaced, RSS 2.0 is not."""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _decode(data: bytes) -> str:
    """Decode feed bytes, honouring the XML declaration's encoding.

    ``errors="replace"`` rather than strict: one bad byte should cost one character, not the
    whole feed, and replacement is deterministic so the resulting fingerprints stay stable
    across rebuilds.
    """
    encoding = "utf-8"
    match = _XML_DECL.match(data[:200])
    if match:
        declared = match.group(1).decode("ascii", errors="replace")
        try:
            "".encode(declared)  # probe the codec without trusting the payload
            encoding = declared
        except LookupError:
            encoding = "utf-8"
    return data.decode(encoding, errors="replace")


def _repair_entities(text: str) -> str:
    """Make every ``&`` in a feed something a DTD-less XML parser can accept.

    Three cases, and the reason each exists:

    - **A named HTML entity** (``&nbsp;``, ``&mdash;``) becomes its character. Feeds emit these
      constantly. They are HTML names, not XML ones, so without a DTD the parser treats them
      as a well-formedness error and rejects the *entire feed* over one typographic dash.
    - **The five XML entities and numeric references** are left for the parser.
    - **Everything else** -- an unknown name, a typo, a bare ``&`` in ``Trade & Freight`` --
      is escaped to ``&amp;`` and survives as literal text.

    That last case is the difference between losing one character and losing every item in the
    feed: an undefined entity reference is a document-level fatal error in XML, so leaving it
    alone would mean a single malformed ``&`` discards a whole publisher's output.

    **This pass cannot manufacture markup.** It only ever replaces text with a character that
    contains no ``<``, ``>`` or ``&``, or replaces ``&`` with ``&amp;`` -- which strictly
    *reduces* what the parser will interpret. There is no input for which it produces a tag
    that was not already there, which is the only way it could become an injection vector
    (guide §24).
    """

    def replace(match: re.Match[str]) -> str:
        reference = match.group(0)
        name = match.group("name")
        if name is None:  # numeric character reference, always valid XML
            return reference
        if name in _XML_ENTITIES:
            return reference
        character = html.entities.html5.get(name + ";")
        if character is not None and not any(c in character for c in "<>&"):
            return character
        return "&amp;" + reference[1:]

    return _AMPERSAND.sub(replace, text)


def _clean(text: str | None, limit: int) -> str | None:
    """Strip markup, collapse whitespace, truncate.

    Not an HTML sanitizer, and not trying to be. Feed descriptions carry markup; these fields
    are stored as plain text and never rendered as HTML, so tag *removal* is the whole
    requirement. Truncation enforces the public schema's length bounds at the boundary where
    hostile input arrives (guide §24).
    """
    if text is None:
        return None
    stripped = _WS.sub(" ", _TAG.sub(" ", text)).strip()
    if not stripped:
        return None
    return stripped[:limit].strip()


def _parse_date(value: str | None) -> str | None:
    """Normalize a feed date to the canonical timestamp, or ``None`` if unusable.

    RSS 2.0 specifies RFC 822 (``Sat, 18 Jul 2026 09:12:00 GMT``); Atom specifies RFC 3339
    (``2026-07-18T09:12:00+02:00``). Both appear in both kinds of feed in practice, so both
    are attempted regardless of feed type.

    A naive result is read as UTC. That is a documented assumption rather than a correct one
    -- the alternative is discarding a date the publisher did state, and a timestamp wrong by
    a timezone is more useful than no timestamp at all, provided the assumption is written
    down. It is, here.

    Returns ``None`` for anything unparseable. Callers must keep that distinguishable from a
    real time: it is what suppresses origin attribution in independence grouping.
    """
    if not value:
        return None
    candidate = value.strip()
    if not candidate:
        return None

    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        parsed = None
    if parsed is None:
        try:
            parsed = parsedate_to_datetime(candidate)
        except (TypeError, ValueError):
            return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    try:
        return format_ts(parsed)
    except (ValueError, OverflowError):
        return None


def _text_of(element: Any, *names: str) -> str | None:
    """First non-empty text among the named direct children."""
    for name in names:
        for child in element:
            if _local(child.tag) == name and child.text and child.text.strip():
                return child.text
    return None


def _atom_link(entry: Any, base_url: str) -> str | None:
    """The alternate link of an Atom entry, resolved against ``base_url``.

    ``rel="alternate"`` (or an absent ``rel``, which defaults to it) is the human-readable
    document. ``rel="self"`` points back at the feed and ``rel="enclosure"`` at a media file;
    citing either as the source document would be wrong.
    """
    fallback: str | None = None
    for child in entry:
        if _local(child.tag) != "link":
            continue
        rel = child.get("rel", "alternate")
        href = child.get("href")
        if not href:
            continue
        if rel == "alternate":
            return urljoin(base_url, href.strip())
        if fallback is None and rel not in ("self", "enclosure"):
            fallback = urljoin(base_url, href.strip())
    return fallback


def _author_of(element: Any) -> str | None:
    """Author from RSS ``author``/``dc:creator`` or an Atom ``author/name``."""
    for child in element:
        local = _local(child.tag)
        if local in ("author", "creator"):
            if child.text and child.text.strip():
                return child.text
            for grandchild in child:  # Atom: <author><name>...</name></author>
                if _local(grandchild.tag) == "name" and grandchild.text:
                    return grandchild.text
    return None


def _item_identity(
    guid: str | None, url: str | None, title: str | None, published_at: str | None
) -> str:
    """A stable identifier for a feed item.

    Order: the feed's own ``guid``/``id``, then the canonical URL, then a hash of title and
    date. Never random and never clock-derived -- an item identifier that changed between runs
    would make every item look new on every poll, which is the failure that turns an
    incremental feed into a full re-ingest.
    """
    if guid and guid.strip():
        return guid.strip()
    if url:
        return url
    return content_hash(f"{title or ''}\n{published_at or ''}")


def _discovered(
    *,
    guid: str | None,
    link: str | None,
    title: str | None,
    summary: str | None,
    author: str | None,
    published_at: str | None,
    language: str | None,
    base_url: str,
) -> DiscoveredItem | None:
    """Build a :class:`DiscoveredItem`, or ``None`` if the item cannot be cited.

    An item with no resolvable http(s) URL is dropped. Attribution and source-link
    preservation are licence conditions (README "Content policy"), so a document nobody can
    follow back to its publisher cannot serve as evidence, and keeping it would put an
    unciteable record into the evidence graph.
    """
    resolved = urljoin(base_url, link.strip()) if link else None
    if not resolved:
        return None
    try:
        canonical = canonical_url(resolved)
    except InvalidUrl:
        return None
    return DiscoveredItem(
        item_id=_item_identity(guid, canonical, title, published_at),
        url=resolved,
        canonical_url=canonical,
        title=_clean(title, _MAX_TITLE),
        summary=_clean(summary, _MAX_SUMMARY),
        author=_clean(author, 200),
        published_at=published_at,
        language=language,
    )


def _sort_key(item: DiscoveredItem) -> tuple[int, int, str]:
    """Newest first, undated last, ties broken by item id.

    Undated items sort last rather than first: an item with no position in time should not
    lead a batch just because its publisher omitted a field.
    """
    if item.published_at is None:
        return (1, 0, item.item_id)
    return (0, -to_epoch_ms(item.published_at), item.item_id)


def parse_feed(data: bytes | str, *, base_url: str) -> ParsedFeed:
    """Parse RSS 2.0 or Atom into a :class:`ParsedFeed`.

    A module-level function rather than a method, so feed parsing is testable against the
    recorded fixtures without constructing a connector or a policy.

    Raises :class:`HostileFeedError` for DTDs, entity definitions, and external references;
    :class:`gitnews.connectors.base.ParseError` for malformed XML and unrecognised formats.
    """
    text = _repair_entities(_decode(data if isinstance(data, bytes) else data.encode()))
    try:
        root = defused_fromstring(
            text, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except DefusedXmlException as exc:
        raise HostileFeedError(
            f"refused a hostile feed from {base_url}: {type(exc).__name__}. "
            "Feeds have no legitimate use for DTDs, entity definitions or external "
            "references (guide §24)."
        ) from exc
    except XmlParseError as exc:
        raise ParseError(f"malformed feed from {base_url}: {exc}") from exc

    root_name = _local(root.tag)
    if root_name == "rss":
        return _parse_rss(root, base_url)
    if root_name == "feed" and root.tag.startswith(f"{{{_ATOM_NS}}}"):
        return _parse_atom(root, base_url)
    if root_name == "feed":
        return _parse_atom(root, base_url)  # Atom without its namespace declared
    raise ParseError(
        f"unrecognised feed root <{root_name}> from {base_url}; expected RSS 2.0 or Atom"
    )


def _parse_rss(root: Any, base_url: str) -> ParsedFeed:
    channel = next((child for child in root if _local(child.tag) == "channel"), None)
    if channel is None:
        raise ParseError(f"RSS feed from {base_url} has no <channel>")
    language = _clean(_text_of(channel, "language"), 35)
    items: list[DiscoveredItem] = []
    for entry in channel:
        if _local(entry.tag) != "item":
            continue
        item = _discovered(
            guid=_text_of(entry, "guid"),
            link=_text_of(entry, "link"),
            title=_text_of(entry, "title"),
            summary=_text_of(entry, "description", "encoded"),
            author=_author_of(entry),
            published_at=_parse_date(_text_of(entry, "pubDate", "date")),
            language=language,
            base_url=base_url,
        )
        if item is not None:
            items.append(item)
    return ParsedFeed(
        feed_type="rss",
        title=_clean(_text_of(channel, "title"), _MAX_TITLE),
        language=language,
        items=tuple(sorted_records(items, key=_sort_key)),
    )


def _parse_atom(root: Any, base_url: str) -> ParsedFeed:
    feed_base = root.get(f"{{{_DC_NS}}}base") or root.get(
        "{http://www.w3.org/XML/1998/namespace}base"
    )
    resolved_base = urljoin(base_url, feed_base) if feed_base else base_url
    language = root.get("{http://www.w3.org/XML/1998/namespace}lang")
    items: list[DiscoveredItem] = []
    for entry in root:
        if _local(entry.tag) != "entry":
            continue
        entry_base = entry.get("{http://www.w3.org/XML/1998/namespace}base")
        entry_url = urljoin(resolved_base, entry_base) if entry_base else resolved_base
        item = _discovered(
            guid=_text_of(entry, "id"),
            link=_atom_link(entry, entry_url),
            title=_text_of(entry, "title"),
            summary=_text_of(entry, "summary", "content"),
            author=_author_of(entry),
            published_at=_parse_date(_text_of(entry, "published", "updated")),
            language=entry.get("{http://www.w3.org/XML/1998/namespace}lang") or language,
            base_url=entry_url,
        )
        if item is not None:
            items.append(item)
    return ParsedFeed(
        feed_type="atom",
        title=_clean(_text_of(root, "title"), _MAX_TITLE),
        language=_clean(language, 35),
        items=tuple(sorted_records(items, key=_sort_key)),
    )


class RssConnector(SourceConnector):
    """A source connector over one RSS or Atom feed.

    The fetcher is injected. Construction fails without a valid :class:`AccessPolicy`, and
    :meth:`fetch` refuses to retrieve anything the policy disallows.
    """

    def __init__(
        self,
        *,
        feed_url: str,
        fetcher: Fetcher,
        source_key: str,
        publisher_id: str,
        publisher_name: str,
        independence_group: str,
        reliability_tier: str,
        policy: AccessPolicy,
        source_type: str = "primary_reporting",
        language: str = "en",
        ownership_group: str | None = None,
        version: str = CONNECTOR_VERSION,
    ) -> None:
        super().__init__(
            source_key=source_key,
            publisher_id=publisher_id,
            publisher_name=publisher_name,
            independence_group=independence_group,
            reliability_tier=reliability_tier,
            policy=policy,
            version=version,
            source_type=source_type,
            language=language,
            ownership_group=ownership_group,
        )
        self.feed_url = canonical_url(feed_url)
        self._fetcher = fetcher
        self._cursor = ConnectorCursor(source_key=source_key)
        self._last_feed: ParsedFeed | None = None

    def discover(self, cursor: ConnectorCursor | None = None) -> list[DiscoveredItem]:
        """Fetch and parse the feed, returning items newer than ``cursor``.

        ``cursor=None`` means *no watermark* and returns everything the feed offers. It
        deliberately does **not** fall back to this connector's own checkpoint: reading
        internal state here would make two identical calls return different results, breaking
        the idempotence the method promises and making ingestion depend on how many times
        anything had happened to poll. The caller holds the cursor and decides when to apply
        it; :meth:`checkpoint` is how they get it back.

        Items with no publication date are **always** returned, whatever the cursor says.
        They cannot be compared against a watermark, and dropping them would silently discard
        every item from a publisher that omits dates. The cost is that an undated item is
        rediscovered on every poll; that is what the document-level deduplication in
        :mod:`gitnews.dedup` is for, and a duplicate is recoverable where a dropped document
        is not.

        Order: newest first, undated last, ties by item id.
        """
        active = cursor if cursor is not None else ConnectorCursor(source_key=self.source_key)
        response = self._fetcher(self.feed_url)
        if response.status != 200:
            raise FetchError(f"{self.source_key}: feed returned HTTP {response.status}")
        if not response.body:
            raise FetchError(f"{self.source_key}: feed returned an empty body")

        feed = parse_feed(response.body, base_url=self.feed_url)
        self._last_feed = feed

        watermark = active.last_seen_at
        items = [
            item
            for item in feed.items
            if watermark is None
            or item.published_at is None
            or to_epoch_ms(item.published_at) > to_epoch_ms(watermark)
        ]

        dated = [item.published_at for item in feed.items if item.published_at]
        self._cursor = ConnectorCursor(
            source_key=self.source_key,
            last_seen_at=max(dated) if dated else active.last_seen_at,
            last_item_id=feed.items[0].item_id if feed.items else active.last_item_id,
            etag=response.etag or active.etag,
            last_modified=response.last_modified or active.last_modified,
        )
        return items

    def fetch(self, item: DiscoveredItem) -> RawDocument:
        """Retrieve one item's bytes through the injected fetcher."""
        self.guard_access()
        response = self._fetcher(item.url)
        if response.status != 200:
            raise FetchError(f"{item.url}: HTTP {response.status}")
        return RawDocument(
            item=item,
            fetched_url=response.url or item.url,
            body=response.body,
            media_type=response.media_type,
            retrieved_at=response.retrieved_at,
            status=response.status,
        )

    def normalize_metadata(self, raw: RawDocument) -> SourceMetadata:
        """Project a retrieval onto the common source-document model.

        Two fields are filled in rather than failed on, and both are flagged:

        - **No title.** The canonical URL stands in. It is literal and verifiable rather than
          invented, and ``parse_status`` becomes ``partial`` so the record says the parse was
          incomplete.
        - **No publication date.** ``retrieved_at`` stands in, because the public schema
          requires ``published_at``. ``published_at_estimated`` records that it was inferred,
          which is what keeps independence grouping from crediting the document as an origin
          on the strength of a timestamp it never had.

        The near-duplicate fingerprint is taken over the body with markup stripped, so two
        syndicated copies wrapped in different site templates still fold together. This is tag
        removal, **not** article extraction: navigation and boilerplate are still in the text,
        which is why real extraction is a later phase and why this fingerprint is a floor on
        similarity detection rather than a ceiling.
        """
        item = raw.item
        title = item.title or item.canonical_url
        estimated = item.published_at is None
        body_text = _clean(raw.text, _MAX_BODY_TEXT) or ""
        if not body_text or not item.title:
            parse_status = "partial"
        else:
            parse_status = "ok"

        return SourceMetadata(
            title=title[:_MAX_TITLE],
            url=item.url,
            canonical_url=item.canonical_url,
            fetched_url=raw.fetched_url,
            published_at=item.published_at or raw.retrieved_at,
            retrieved_at=raw.retrieved_at,
            publisher_id=self.publisher_id,
            publisher_name=self.publisher_name,
            independence_group=self.independence_group,
            reliability_tier=self.reliability_tier,
            source_type=self.source_type,
            language=item.language or self.language,
            content_hash=raw.content_hash,
            normalized_text_hash=self.normalized_text_hash(body_text),
            license=self.policy.license,
            redistribution=self.policy.redistribution,
            robots_state=self.policy.robots_state,
            quotation_limit=self.policy.quotation_limit,
            connector_version=self.version,
            parse_status=parse_status,
            author=item.author,
            published_at_estimated=estimated,
        )

    def checkpoint(self) -> ConnectorCursor:
        """The cursor to resume from, reflecting the last :meth:`discover`."""
        return self._cursor


def read_fixture(name: str) -> bytes:
    """Read a recorded feed sample by file name.

    Path traversal is refused rather than sanitized: the argument is a file name, and any
    input that is not one is a bug in the caller.
    """
    if "/" in name or "\\" in name or name.startswith("."):
        raise ValueError(f"fixture name must be a bare file name, got {name!r}")
    path = FIXTURES_DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"no recorded feed fixture named {name!r} in {FIXTURES_DIR}")
    return path.read_bytes()


def list_fixtures() -> tuple[str, ...]:
    """Recorded feed sample names, sorted.

    Sorted because ``Path.iterdir`` returns filesystem order, which varies between machines
    and would make any test that enumerated fixtures machine-dependent (ADR-0005).
    """
    return tuple(sorted(path.name for path in FIXTURES_DIR.glob("*.xml")))


def static_fetcher(
    responses: Mapping[str, bytes],
    *,
    retrieved_at: str,
    media_type: str = "application/xml",
    etag: str | None = None,
) -> Fetcher:
    """A :data:`gitnews.connectors.base.Fetcher` backed by an in-memory mapping.

    The offline substitute for a transport. ``retrieved_at`` is supplied by the caller for the
    same reason it is everywhere else in this package: no library code reads the clock
    (BUILD_PLAN §2.3). Keys are canonicalized on the way in and looked up canonically, so a
    test can register a URL in whatever spelling reads best.
    """
    table = {canonical_url(url): body for url, body in responses.items()}

    def fetch(url: str) -> FetchResponse:
        key = canonical_url(url)
        if key not in table:
            return FetchResponse(
                url=key, body=b"", status=404, retrieved_at=retrieved_at, media_type=media_type
            )
        return FetchResponse(
            url=key,
            body=table[key],
            media_type=media_type,
            status=200,
            retrieved_at=retrieved_at,
            etag=etag,
        )

    return fetch
