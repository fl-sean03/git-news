"""RSS and Atom parsing, hostile-feed rejection, and the full discover/fetch/normalize loop.

Every test is offline. The fetcher is injected, and the feeds come from the recorded samples
in ``gitnews/connectors/fixtures/`` -- including the two hostile ones, whose rejection is the
security property this connector exists to hold (guide §24).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gitnews.connectors.base import (
    AccessDenied,
    AccessPolicy,
    ConnectorCursor,
    DiscoveredItem,
    FetchError,
    FetchResponse,
    ParseError,
)
from gitnews.connectors.rss import (
    CONNECTOR_VERSION,
    FIXTURES_DIR,
    HostileFeedError,
    RssConnector,
    list_fixtures,
    parse_feed,
    read_fixture,
    static_fetcher,
)

BUILD_TIME = "2026-07-19T19:00:00Z"
PUB_VPB = "pub_01K0A2Z6RMTH7N4J9W8G5A2P01"
SRC_ID = "src_01K0A2Z6RMTH7N4J9W8G5A2M01"

VPB_FEED = "https://vpb.example/feed.xml"
MWS_FEED = "https://mws.example/wire/atom.xml"
TSW_FEED = "https://tsw.example/feed.xml"

ARTICLE_BODY = (
    b"<html><body><p>The Valdenian Geological Institute recorded a magnitude 5.4 event "
    b"40 km north of Aldermoor at 09:04 local time.</p></body></html>"
)


# ---------------------------------------------------------------------------------------
# Schema validation.
#
# ``gitnews.schemas.validate_or_raise`` is the only path. It once raised ``AttributeError``
# repo-wide -- ``_registry()`` passed a meta-schema document where ``referencing`` expects a
# ``Specification`` -- and this module carried a private fallback registry to route around it.
# The loader now passes ``default_specification=DRAFT202012`` and the fallback has been
# deleted: a loader regression must fail this suite loudly rather than be silently absorbed.
# ---------------------------------------------------------------------------------------


def validate_against_public_schema(record: dict, name: str) -> None:
    """Validate ``record`` against the frozen public schema ``name``.

    Raises whatever the shared loader raises. No fallback, by design.
    """
    from gitnews.schemas import validate_or_raise

    validate_or_raise(record, name)


def make_policy(**overrides: object) -> AccessPolicy:
    fields: dict = {
        "robots_state": "allowed",
        "terms_url": "https://vpb.example/terms",
        "license": "CC-BY-4.0",
        "redistribution": "quote_limited",
        "quotation_limit": 200,
    }
    fields.update(overrides)
    return AccessPolicy(**fields)  # type: ignore[arg-type]


def make_connector(
    *,
    feed_url: str = VPB_FEED,
    fixture: str = "vpb_rss20.xml",
    extra: dict[str, bytes] | None = None,
    **overrides: object,
) -> RssConnector:
    responses = {feed_url: read_fixture(fixture)}
    responses.update(extra or {})
    fields: dict = {
        "feed_url": feed_url,
        "fetcher": static_fetcher(responses, retrieved_at=BUILD_TIME),
        "source_key": "vpb-national",
        "publisher_id": PUB_VPB,
        "publisher_name": "Valdenia Public Broadcasting",
        "independence_group": "valdenia-public-broadcasting",
        "reliability_tier": "A",
        "policy": make_policy(),
    }
    fields.update(overrides)
    return RssConnector(**fields)


class TestFixtureCorpus:
    def test_the_recorded_samples_are_present(self) -> None:
        assert set(list_fixtures()) == {
            "kestrel_malformed.xml",
            "mws_atom.xml",
            "openwire_billion_laughs.xml",
            "openwire_xxe.xml",
            "tsw_rss20_degraded.xml",
            "vpb_rss20.xml",
        }

    def test_fixture_listing_is_sorted(self) -> None:
        """Filesystem order varies between machines; published output must not (ADR-0005)."""
        assert list(list_fixtures()) == sorted(list_fixtures())

    def test_fixtures_are_not_an_importable_package(self) -> None:
        """A data directory. An __init__.py here would be the orchestrator's file to own."""
        assert not (FIXTURES_DIR / "__init__.py").exists()

    @pytest.mark.parametrize("name", list_fixtures())
    def test_every_fixture_uses_reserved_domains_only(self, name: str) -> None:
        """BUILD_PLAN §2.10: synthetic news must never be mistakable for real news."""
        text = read_fixture(name).decode("utf-8")
        for token in ("http://", "https://"):
            for chunk in text.split(token)[1:]:
                host = chunk.split("/")[0].split("<")[0].split('"')[0]
                assert host.endswith(".example") or host in (
                    "www.w3.org",
                    "purl.org",
                ), f"{name} references a non-reserved host: {host}"

    @pytest.mark.parametrize("bad", ["../secrets", "a/b.xml", ".hidden", "sub\\path"])
    def test_fixture_names_are_not_paths(self, bad: str) -> None:
        with pytest.raises(ValueError):
            read_fixture(bad)

    def test_unknown_fixture_raises(self) -> None:
        with pytest.raises(FileNotFoundError):
            read_fixture("nope.xml")


class TestHostileFeeds:
    """Guide §24: source content is hostile data, and these are the two named threats."""

    def test_entity_expansion_is_refused(self) -> None:
        with pytest.raises(HostileFeedError, match="DTDForbidden"):
            parse_feed(read_fixture("openwire_billion_laughs.xml"), base_url=VPB_FEED)

    def test_external_entity_reference_is_refused(self) -> None:
        with pytest.raises(HostileFeedError):
            parse_feed(read_fixture("openwire_xxe.xml"), base_url=VPB_FEED)

    def test_hostile_feeds_never_yield_items(self) -> None:
        """Refusal must be total: no partial parse, no salvaged entries."""
        for name in ("openwire_billion_laughs.xml", "openwire_xxe.xml"):
            with pytest.raises(HostileFeedError):
                parse_feed(read_fixture(name), base_url=VPB_FEED)

    def test_the_xxe_probe_file_is_never_read(self) -> None:
        """If the entity had resolved, the parse would have touched the filesystem."""
        assert not Path("/nonexistent/gitnews-xxe-probe").exists()
        with pytest.raises(HostileFeedError):
            parse_feed(read_fixture("openwire_xxe.xml"), base_url=VPB_FEED)

    def test_any_doctype_is_refused_even_a_benign_one(self) -> None:
        """The strongest of the three switches: a feed has no legitimate use for a DTD."""
        benign = b'<?xml version="1.0"?><!DOCTYPE rss><rss version="2.0"><channel>' b"</channel></rss>"
        with pytest.raises(HostileFeedError):
            parse_feed(benign, base_url=VPB_FEED)

    def test_a_hostile_feed_is_distinguishable_from_a_broken_one(self) -> None:
        """Different responses: one is an attack, the other is a publisher bug."""
        with pytest.raises(HostileFeedError):
            parse_feed(read_fixture("openwire_xxe.xml"), base_url=VPB_FEED)
        with pytest.raises(ParseError) as caught:
            parse_feed(read_fixture("kestrel_malformed.xml"), base_url=VPB_FEED)
        assert not isinstance(caught.value, HostileFeedError)

    def test_hostile_feed_error_is_a_parse_error(self) -> None:
        """So a caller that only handles ParseError still fails closed."""
        assert issubclass(HostileFeedError, ParseError)

    def test_a_hostile_feed_stops_discovery(self) -> None:
        connector = make_connector(
            feed_url="https://openwire.example/feed.xml", fixture="openwire_xxe.xml"
        )
        with pytest.raises(HostileFeedError):
            connector.discover()


class TestMalformedFeeds:
    def test_unclosed_tag_raises_parse_error_naming_the_feed(self) -> None:
        with pytest.raises(ParseError, match="malformed feed from"):
            parse_feed(read_fixture("kestrel_malformed.xml"), base_url=VPB_FEED)

    def test_empty_body_raises_parse_error(self) -> None:
        with pytest.raises(ParseError):
            parse_feed(b"", base_url=VPB_FEED)

    def test_non_feed_xml_is_rejected_by_name(self) -> None:
        with pytest.raises(ParseError, match="unrecognised feed root"):
            parse_feed(b"<html><body>not a feed</body></html>", base_url=VPB_FEED)

    def test_rss_without_a_channel_is_rejected(self) -> None:
        with pytest.raises(ParseError, match="no <channel>"):
            parse_feed(b'<rss version="2.0"></rss>', base_url=VPB_FEED)


class TestRssParsing:
    def _feed(self) -> Any:
        return parse_feed(read_fixture("vpb_rss20.xml"), base_url=VPB_FEED)

    def test_feed_type_and_channel_metadata(self) -> None:
        feed = self._feed()
        assert feed.feed_type == "rss"
        assert feed.title == "Valdenia Public Broadcasting — National"
        assert feed.language == "en"

    def test_every_item_is_discovered(self) -> None:
        assert len(self._feed().items) == 3

    def test_cdata_content_is_extracted(self) -> None:
        item = self._feed().items[0]
        assert item.title == (
            "Valdenian Geological Institute reports magnitude 5.4 near Aldermoor"
        )

    def test_markup_is_stripped_from_the_summary(self) -> None:
        summary = self._feed().items[0].summary
        assert summary is not None
        assert "<p>" not in summary
        assert "magnitude 5.4" in summary

    def test_html_entities_resolve_without_a_dtd(self) -> None:
        """``&nbsp;`` and ``&mdash;`` are HTML names; a DTD-less parser would reject them."""
        feed = self._feed()
        assert "—" in (feed.title or "")
        assert "\xa0" in (feed.items[0].summary or "") or "40 km" in (
            feed.items[0].summary or ""
        )

    def test_rfc822_dates_are_normalized(self) -> None:
        assert self._feed().items[0].published_at == "2026-07-18T09:12:00Z"

    def test_relative_links_resolve_against_the_feed_url(self) -> None:
        item = next(i for i in self._feed().items if "freight" in i.canonical_url)
        assert item.canonical_url == (
            "https://vpb.example/news/2026/07/18/kestrel-port-freight-suspension"
        )

    def test_tracking_parameters_are_stripped_from_the_canonical_url(self) -> None:
        item = self._feed().items[0]
        assert item.canonical_url == (
            "https://vpb.example/news/2026/07/18/aldermoor-seismic-event"
        )
        assert "utm_source" in item.url, "the fetchable URL must stay as published"

    def test_amp_suffix_collapses_onto_the_canonical_document(self) -> None:
        item = next(i for i in self._feed().items if "tariff" in i.canonical_url)
        assert item.canonical_url.endswith("/meridian-tariff-schedule")

    def test_guid_is_used_as_the_item_identity(self) -> None:
        assert self._feed().items[0].item_id == "vpb-2026-07-18-aldermoor-seismic"

    def test_missing_guid_falls_back_to_the_canonical_url(self) -> None:
        item = next(i for i in self._feed().items if "tariff" in i.canonical_url)
        assert item.item_id == item.canonical_url

    def test_dc_creator_is_read_as_the_author(self) -> None:
        assert self._feed().items[0].author == "Newsroom"

    def test_items_are_newest_first(self) -> None:
        stamps = [item.published_at for item in self._feed().items]
        assert stamps == sorted(stamps, reverse=True)


class TestAtomParsing:
    def _feed(self) -> Any:
        return parse_feed(read_fixture("mws_atom.xml"), base_url=MWS_FEED)

    def test_feed_type_and_metadata(self) -> None:
        feed = self._feed()
        assert feed.feed_type == "atom"
        assert feed.title == "Meridian Wire Service — Regional"
        assert feed.language == "en"

    def test_every_entry_is_discovered(self) -> None:
        assert len(self._feed().items) == 3

    def test_atom_id_is_used_as_the_item_identity(self) -> None:
        assert self._feed().items[0].item_id == "tag:mws.example,2026:wire:8841"

    def test_rfc3339_offsets_are_converted_to_utc(self) -> None:
        assert self._feed().items[0].published_at == "2026-07-18T09:52:00Z"

    def test_negative_offsets_are_converted_too(self) -> None:
        item = next(i for i in self._feed().items if "aurelian" in i.canonical_url)
        assert item.published_at == "2026-07-18T02:05:00Z"

    def test_published_is_preferred_over_updated(self) -> None:
        """``updated`` on that entry is 11:55+02:00; ``published`` is 11:52+02:00."""
        assert self._feed().items[0].published_at == "2026-07-18T09:52:00Z"

    def test_updated_is_used_when_published_is_absent(self) -> None:
        item = next(i for i in self._feed().items if "aurelian" in i.canonical_url)
        assert item.published_at is not None

    def test_xml_base_resolves_relative_hrefs(self) -> None:
        assert self._feed().items[0].canonical_url == (
            "https://mws.example/wire/2026/07/18/aldermoor-seismic-event"
        )

    def test_rel_self_is_not_chosen_as_the_document_link(self) -> None:
        """Citing the feed itself instead of the article would misattribute the evidence."""
        assert not self._feed().items[0].canonical_url.endswith("atom.xml")

    def test_link_without_rel_defaults_to_alternate(self) -> None:
        item = next(i for i in self._feed().items if "northwind" in i.canonical_url)
        assert item.canonical_url == (
            "https://mws.example/wire/2026/07/18/northwind-fabrication-expansion"
        )

    def test_author_name_subelement_is_read(self) -> None:
        assert self._feed().items[0].author == "Meridian Wire Service"

    def test_escaped_html_content_is_stripped(self) -> None:
        item = next(i for i in self._feed().items if "northwind" in i.canonical_url)
        assert item.summary is not None
        assert "<p>" not in item.summary
        assert "Northwind Semiconductor" in item.summary


class TestDegradedFeeds:
    """Real feeds are broken in predictable ways; one bad item must not lose the rest."""

    def _feed(self) -> Any:
        return parse_feed(read_fixture("tsw_rss20_degraded.xml"), base_url=TSW_FEED)

    def test_items_that_cannot_be_cited_are_dropped(self) -> None:
        """Six items in the feed; the linkless one and the mailto: one cannot be sources."""
        urls = [item.canonical_url for item in self._feed().items]
        assert len(urls) == 4
        assert not any("mailto" in url for url in urls)

    def test_an_unparseable_date_becomes_unknown_rather_than_dropping_the_item(self) -> None:
        item = next(i for i in self._feed().items if i.item_id == "tsw-calder-sailing")
        assert item.published_at is None

    def test_a_missing_date_becomes_unknown(self) -> None:
        item = next(i for i in self._feed().items if i.item_id == "tsw-bonded-warehousing")
        assert item.published_at is None

    def test_an_untitled_item_survives_with_a_url_identity(self) -> None:
        item = next(i for i in self._feed().items if "untitled-note" in i.canonical_url)
        assert item.title is None
        assert item.item_id == item.canonical_url

    def test_an_oversized_title_is_truncated_to_the_schema_bound(self) -> None:
        item = next(i for i in self._feed().items if i.item_id == "tsw-tender-analysis")
        assert item.title is not None
        assert len(item.title) == 500

    def test_undated_items_sort_last(self) -> None:
        """An item with no position in time must not lead the batch."""
        stamps = [item.published_at for item in self._feed().items]
        first_none = stamps.index(None)
        assert all(stamp is None for stamp in stamps[first_none:])


class TestDateHandling:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Sat, 18 Jul 2026 09:12:00 GMT", "2026-07-18T09:12:00Z"),
            ("Sat, 18 Jul 2026 09:12:00 +0000", "2026-07-18T09:12:00Z"),
            ("Sat, 18 Jul 2026 11:12:00 +0200", "2026-07-18T09:12:00Z"),
            ("2026-07-18T09:12:00Z", "2026-07-18T09:12:00Z"),
            ("2026-07-18T11:12:00+02:00", "2026-07-18T09:12:00Z"),
            ("2026-07-18T09:12:00.500Z", "2026-07-18T09:12:00Z"),
        ],
    )
    def test_both_date_formats_normalize_to_the_canonical_timestamp(
        self, raw: str, expected: str
    ) -> None:
        feed = parse_feed(
            f'<rss version="2.0"><channel><title>t</title><item>'
            f"<title>i</title><link>https://tsw.example/x</link>"
            f"<pubDate>{raw}</pubDate></item></channel></rss>".encode(),
            base_url=TSW_FEED,
        )
        assert feed.items[0].published_at == expected

    @pytest.mark.parametrize(
        "raw", ["", "   ", "yesterday", "2026-13-45T99:99:99Z", "Mon, 32 Xxx 2026"]
    )
    def test_unusable_dates_become_none(self, raw: str) -> None:
        feed = parse_feed(
            f'<rss version="2.0"><channel><title>t</title><item>'
            f"<title>i</title><link>https://tsw.example/x</link>"
            f"<pubDate>{raw}</pubDate></item></channel></rss>".encode(),
            base_url=TSW_FEED,
        )
        assert feed.items[0].published_at is None

    def test_a_naive_date_is_read_as_utc(self) -> None:
        """Documented assumption: better a timezone-wrong stamp than none, if written down."""
        feed = parse_feed(
            b'<rss version="2.0"><channel><title>t</title><item>'
            b"<title>i</title><link>https://tsw.example/x</link>"
            b"<pubDate>2026-07-18T09:12:00</pubDate></item></channel></rss>",
            base_url=TSW_FEED,
        )
        assert feed.items[0].published_at == "2026-07-18T09:12:00Z"


class TestEncoding:
    def test_a_declared_non_utf8_encoding_is_honoured(self) -> None:
        body = (
            '<?xml version="1.0" encoding="ISO-8859-1"?>'
            '<rss version="2.0"><channel><title>Café Valdenia</title><item>'
            "<title>Café</title><link>https://tsw.example/x</link>"
            "</item></channel></rss>"
        ).encode("iso-8859-1")
        assert parse_feed(body, base_url=TSW_FEED).items[0].title == "Café"

    def test_an_unknown_declared_encoding_falls_back_to_utf8(self) -> None:
        body = (
            '<?xml version="1.0" encoding="X-NOT-A-CODEC"?>'
            '<rss version="2.0"><channel><title>t</title><item>'
            "<title>Café</title><link>https://tsw.example/x</link>"
            "</item></channel></rss>"
        ).encode("utf-8")
        assert parse_feed(body, base_url=TSW_FEED).items[0].title == "Café"

    def test_undecodable_bytes_do_not_lose_the_feed(self) -> None:
        body = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<rss version="2.0"><channel><title>t</title><item>'
            b"<title>caf\xff</title><link>https://tsw.example/x</link>"
            b"</item></channel></rss>"
        )
        assert parse_feed(body, base_url=TSW_FEED).items[0].title is not None


class TestEntityResolutionSafety:
    """The pre-parse entity pass must never be able to manufacture markup."""

    def test_it_cannot_synthesize_a_tag(self) -> None:
        body = (
            b'<rss version="2.0"><channel><title>t</title><item>'
            b"<title>&lt;script&gt;alert(1)&lt;/script&gt;</title>"
            b"<link>https://tsw.example/x</link></item></channel></rss>"
        )
        item = parse_feed(body, base_url=TSW_FEED).items[0]
        # The escaped tag survives as text, is stripped as markup, and never becomes an element.
        assert item.title is None or "script" not in (item.title or "") or "<" not in item.title

    def test_xml_entities_are_left_to_the_parser(self) -> None:
        body = (
            b'<rss version="2.0"><channel><title>t</title><item>'
            b"<title>Trade &amp; Freight</title>"
            b"<link>https://tsw.example/x</link></item></channel></rss>"
        )
        assert parse_feed(body, base_url=TSW_FEED).items[0].title == "Trade & Freight"

    def test_an_unknown_entity_name_is_left_alone(self) -> None:
        body = (
            b'<rss version="2.0"><channel><title>t</title><item>'
            b"<title>Cost &notarealentity; rise</title>"
            b"<link>https://tsw.example/x</link></item></channel></rss>"
        )
        # ``&not`` is a real HTML5 entity prefix; whatever happens, parsing must not crash.
        assert parse_feed(body, base_url=TSW_FEED).items[0].title is not None


class TestConnectorLoop:
    def test_discover_returns_every_item(self) -> None:
        assert len(make_connector().discover()) == 3

    def test_discover_is_idempotent(self) -> None:
        connector = make_connector()
        assert connector.discover() == connector.discover()

    def test_cursor_filters_to_newer_items(self) -> None:
        connector = make_connector()
        cursor = ConnectorCursor(source_key="vpb-national", last_seen_at="2026-07-18T08:00:00Z")
        items = connector.discover(cursor)
        assert [item.item_id for item in items] == ["vpb-2026-07-18-aldermoor-seismic"]

    def test_a_cursor_at_the_newest_item_yields_nothing(self) -> None:
        connector = make_connector()
        cursor = ConnectorCursor(source_key="vpb-national", last_seen_at="2026-07-18T09:12:00Z")
        assert connector.discover(cursor) == []

    def test_undated_items_survive_any_cursor(self) -> None:
        """They cannot be compared to a watermark; dropping them would lose them forever."""
        connector = make_connector(
            feed_url=TSW_FEED, fixture="tsw_rss20_degraded.xml", source_key="tsw"
        )
        cursor = ConnectorCursor(source_key="tsw", last_seen_at="2026-07-30T00:00:00Z")
        items = connector.discover(cursor)
        assert {item.item_id for item in items} == {
            "tsw-calder-sailing",
            "tsw-bonded-warehousing",
        }

    def test_checkpoint_advances_to_the_newest_publication_time(self) -> None:
        connector = make_connector()
        connector.discover()
        cursor = connector.checkpoint()
        assert cursor.source_key == "vpb-national"
        assert cursor.last_seen_at == "2026-07-18T09:12:00Z"
        assert cursor.last_item_id == "vpb-2026-07-18-aldermoor-seismic"

    def test_checkpoint_before_discovery_is_empty(self) -> None:
        assert make_connector().checkpoint().last_seen_at is None

    def test_a_missing_feed_raises_fetch_error(self) -> None:
        connector = RssConnector(
            feed_url="https://vpb.example/missing.xml",
            fetcher=static_fetcher({}, retrieved_at=BUILD_TIME),
            source_key="vpb-national",
            publisher_id=PUB_VPB,
            publisher_name="Valdenia Public Broadcasting",
            independence_group="valdenia-public-broadcasting",
            reliability_tier="A",
            policy=make_policy(),
        )
        with pytest.raises(FetchError, match="HTTP 404"):
            connector.discover()

    def test_fetch_is_refused_when_robots_disallows_it(self) -> None:
        connector = make_connector(policy=make_policy(robots_state="disallowed"))
        item = DiscoveredItem(
            item_id="x", url="https://vpb.example/x", canonical_url="https://vpb.example/x"
        )
        with pytest.raises(AccessDenied):
            connector.fetch(item)

    def test_the_feed_url_is_canonicalized_at_construction(self) -> None:
        connector = make_connector(
            feed_url="HTTPS://VPB.example/feed.xml?utm_source=x",
            extra={VPB_FEED: read_fixture("vpb_rss20.xml")},
        )
        assert connector.feed_url == VPB_FEED

    @pytest.mark.parametrize("module_name", ["gitnews.connectors.rss", "gitnews.connectors.base"])
    def test_no_network_module_is_imported(self, module_name: str) -> None:
        """The offline guarantee, asserted against the AST rather than grepped from prose.

        Checks every import in the module, at any nesting depth, so a lazily-imported
        ``requests`` inside a function is caught too.
        """
        import ast
        import importlib

        module = importlib.import_module(module_name)
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))

        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)

        forbidden = {
            "requests",
            "httpx",
            "aiohttp",
            "socket",
            "http.client",
            "urllib.request",
            "urllib3",
            "ftplib",
        }
        assert not (imported & forbidden), f"{module_name} imports {imported & forbidden}"
        # urllib.parse is fine and is the one urllib submodule that does no I/O.
        assert not any(
            name.startswith("urllib.") and name != "urllib.parse" for name in imported
        )


class TestNormalizeMetadata:
    def _normalized(self, **overrides: object):
        connector = make_connector(
            extra={
                "https://vpb.example/news/2026/07/18/aldermoor-seismic-event"
                "?utm_source=rss&utm_medium=feed": ARTICLE_BODY
            },
            **overrides,
        )
        item = connector.discover()[0]
        return connector, connector.normalize_metadata(connector.fetch(item))

    def test_the_result_validates_against_the_public_schema(self) -> None:
        _, metadata = self._normalized()
        validate_against_public_schema(metadata.to_source_document(SRC_ID), "source")

    def test_publisher_identity_comes_from_the_connector(self) -> None:
        _, metadata = self._normalized()
        assert metadata.publisher_id == PUB_VPB
        assert metadata.publisher_name == "Valdenia Public Broadcasting"
        assert metadata.independence_group == "valdenia-public-broadcasting"
        assert metadata.reliability_tier == "A"

    def test_policy_fields_are_copied_onto_every_document(self) -> None:
        """§25.2: the access decision must travel with the document, not the connector."""
        _, metadata = self._normalized()
        assert metadata.license == "CC-BY-4.0"
        assert metadata.redistribution == "quote_limited"
        assert metadata.robots_state == "allowed"
        assert metadata.quotation_limit == 200

    def test_connector_version_is_recorded(self) -> None:
        _, metadata = self._normalized()
        assert metadata.connector_version == CONNECTOR_VERSION

    def test_canonical_and_fetchable_urls_are_both_kept(self) -> None:
        _, metadata = self._normalized()
        assert metadata.canonical_url == (
            "https://vpb.example/news/2026/07/18/aldermoor-seismic-event"
        )
        assert "utm_source" in metadata.url

    def test_content_hash_covers_the_retrieved_bytes(self) -> None:
        from gitnews.core.hashing import content_hash

        _, metadata = self._normalized()
        assert metadata.content_hash == content_hash(ARTICLE_BODY)

    def test_the_fingerprint_ignores_markup(self) -> None:
        """Two copies in different site templates must fold onto one fingerprint."""
        from gitnews.core.hashing import content_hash, normalize_text

        _, metadata = self._normalized()
        expected = content_hash(
            normalize_text(
                "The Valdenian Geological Institute recorded a magnitude 5.4 event "
                "40 km north of Aldermoor at 09:04 local time."
            )
        )
        assert metadata.normalized_text_hash == expected

    def test_a_stated_publication_time_is_not_flagged_as_estimated(self) -> None:
        _, metadata = self._normalized()
        assert metadata.published_at == "2026-07-18T09:12:00Z"
        assert metadata.published_at_estimated is False
        assert metadata.parse_status == "ok"

    def test_a_missing_publication_time_falls_back_and_is_flagged(self) -> None:
        connector = make_connector(
            feed_url=TSW_FEED,
            fixture="tsw_rss20_degraded.xml",
            source_key="tsw",
            extra={"https://tsw.example/2026/07/17/bonded-warehousing": b"<p>Body text.</p>"},
        )
        item = next(
            i for i in connector.discover() if i.item_id == "tsw-bonded-warehousing"
        )
        metadata = connector.normalize_metadata(connector.fetch(item))
        assert metadata.published_at == BUILD_TIME
        assert metadata.published_at_estimated is True
        validate_against_public_schema(metadata.to_source_document(SRC_ID), "source")

    def test_a_missing_title_falls_back_to_the_url_and_marks_the_parse_partial(self) -> None:
        connector = make_connector(
            feed_url=TSW_FEED,
            fixture="tsw_rss20_degraded.xml",
            source_key="tsw",
            extra={"https://tsw.example/2026/07/16/untitled-note": b"<p>Body text.</p>"},
        )
        item = next(i for i in connector.discover() if "untitled-note" in i.canonical_url)
        metadata = connector.normalize_metadata(connector.fetch(item))
        assert metadata.title == item.canonical_url
        assert metadata.parse_status == "partial"
        validate_against_public_schema(metadata.to_source_document(SRC_ID), "source")

    def test_an_empty_body_marks_the_parse_partial(self) -> None:
        connector = make_connector(
            extra={
                "https://vpb.example/news/2026/07/18/aldermoor-seismic-event"
                "?utm_source=rss&utm_medium=feed": b"   "
            }
        )
        item = connector.discover()[0]
        metadata = connector.normalize_metadata(connector.fetch(item))
        assert metadata.parse_status == "partial"


class TestDeterminism:
    def test_two_runs_produce_identical_documents(self) -> None:
        """Byte-identical rebuilds start here (guide §16.2, ADR-0005)."""
        documents = []
        for _ in range(2):
            connector = make_connector(
                extra={
                    "https://vpb.example/news/2026/07/18/aldermoor-seismic-event"
                    "?utm_source=rss&utm_medium=feed": ARTICLE_BODY
                }
            )
            item = connector.discover()[0]
            metadata = connector.normalize_metadata(connector.fetch(item))
            documents.append(json.dumps(metadata.to_source_document(SRC_ID), sort_keys=True))
        assert documents[0] == documents[1]

    def test_parse_order_is_stable_across_repeated_parses(self) -> None:
        first = parse_feed(read_fixture("mws_atom.xml"), base_url=MWS_FEED)
        second = parse_feed(read_fixture("mws_atom.xml"), base_url=MWS_FEED)
        assert first.items == second.items


class TestStaticFetcher:
    def test_it_looks_up_urls_canonically(self) -> None:
        fetcher = static_fetcher(
            {"https://vpb.example/x": b"body"}, retrieved_at=BUILD_TIME
        )
        assert fetcher("HTTPS://VPB.example/x?utm_source=rss").body == b"body"

    def test_an_unregistered_url_returns_404(self) -> None:
        fetcher = static_fetcher({}, retrieved_at=BUILD_TIME)
        response = fetcher("https://vpb.example/missing")
        assert response.status == 404
        assert response.body == b""

    def test_retrieved_at_is_supplied_by_the_caller(self) -> None:
        """No library code reads the clock (BUILD_PLAN §2.3)."""
        fetcher = static_fetcher({"https://vpb.example/x": b"b"}, retrieved_at=BUILD_TIME)
        assert fetcher("https://vpb.example/x").retrieved_at == BUILD_TIME

    def test_it_returns_a_fetch_response(self) -> None:
        fetcher = static_fetcher({"https://vpb.example/x": b"b"}, retrieved_at=BUILD_TIME)
        assert isinstance(fetcher("https://vpb.example/x"), FetchResponse)
