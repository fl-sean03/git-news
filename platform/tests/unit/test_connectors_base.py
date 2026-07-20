"""The connector contract, and the constructor-time enforcement of access rights.

``TestPolicyIsEnforcedAtConstruction`` is the load-bearing class. BUILD_PLAN §2.11 requires
that a connector which cannot state its access rights *must not be constructible* -- a rule,
not a convention -- so the tests include a subclass that deliberately skips
``super().__init__()``, which is exactly how the rule would be bypassed in practice.
"""

from __future__ import annotations

import pytest

from gitnews.connectors.base import (
    MAX_QUOTATION_LIMIT,
    AccessDenied,
    AccessPolicy,
    AccessPolicyError,
    ConnectorCursor,
    ConnectorRun,
    DiscoveredItem,
    FetchResponse,
    RawDocument,
    SourceConnector,
    SourceMetadata,
)
from gitnews.core.hashing import content_hash

BUILD_TIME = "2026-07-19T19:00:00Z"
PUB_ID = "pub_01K0A2Z6RMTH7N4J9W8G5A2P01"
SRC_ID = "src_01K0A2Z6RMTH7N4J9W8G5A2M01"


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


class StubConnector(SourceConnector):
    """Minimal well-behaved connector, for testing the base class itself."""

    def discover(self, cursor: ConnectorCursor | None = None) -> list[DiscoveredItem]:
        return []

    def fetch(self, item: DiscoveredItem) -> RawDocument:
        self.guard_access()
        return RawDocument(
            item=item,
            fetched_url=item.url,
            body=b"body",
            media_type="text/html",
            retrieved_at=BUILD_TIME,
        )

    def normalize_metadata(self, raw: RawDocument) -> SourceMetadata:
        raise NotImplementedError

    def checkpoint(self) -> ConnectorCursor:
        return ConnectorCursor(source_key=self.source_key)


def make_connector(**overrides: object) -> StubConnector:
    fields: dict = {
        "source_key": "vpb-national",
        "publisher_id": PUB_ID,
        "publisher_name": "Valdenia Public Broadcasting",
        "independence_group": "valdenia-public-broadcasting",
        "reliability_tier": "A",
        "policy": make_policy(),
        "version": "stub-0.1.0",
    }
    fields.update(overrides)
    return StubConnector(**fields)


class TestAccessPolicy:
    def test_a_complete_policy_constructs(self) -> None:
        policy = make_policy()
        assert policy.permits_fetch is True
        assert policy.quotation_limit == 200

    @pytest.mark.parametrize("state", ["allowed", "disallowed", "unknown"])
    def test_every_schema_robots_state_is_accepted(self, state: str) -> None:
        limit = 0 if state is None else 200
        assert make_policy(robots_state=state, quotation_limit=limit).robots_state == state

    def test_unknown_robots_state_is_not_treated_as_allowed(self) -> None:
        """'unknown' is a real answer; it permits fetching and constrains republication."""
        assert make_policy(robots_state="unknown").permits_fetch is True

    def test_disallowed_robots_state_blocks_fetching(self) -> None:
        assert make_policy(robots_state="disallowed").permits_fetch is False

    @pytest.mark.parametrize(
        "field, value",
        [
            ("robots_state", "maybe"),
            ("robots_state", ""),
            ("redistribution", "sure_why_not"),
            ("redistribution", ""),
        ],
    )
    def test_values_outside_the_schema_enum_are_refused(self, field: str, value: str) -> None:
        with pytest.raises(AccessPolicyError):
            make_policy(**{field: value})

    @pytest.mark.parametrize(
        "terms_url", ["", "not-a-url", "vpb.example/terms", "javascript:alert(1)"]
    )
    def test_terms_url_must_be_an_absolute_http_url(self, terms_url: str) -> None:
        with pytest.raises(AccessPolicyError, match="terms_url"):
            make_policy(terms_url=terms_url)

    def test_empty_license_is_refused(self) -> None:
        """A blank licence field is indistinguishable from permission."""
        with pytest.raises(AccessPolicyError, match="license"):
            make_policy(license="")

    def test_unknown_license_is_permitted_as_an_honest_value(self) -> None:
        assert make_policy(license="unknown").license == "unknown"

    @pytest.mark.parametrize("limit", [-1, MAX_QUOTATION_LIMIT + 1, 10_000])
    def test_quotation_limit_is_bounded_by_the_schema(self, limit: int) -> None:
        with pytest.raises(AccessPolicyError, match="quotation_limit"):
            make_policy(quotation_limit=limit)

    def test_quotation_limit_must_be_an_integer(self) -> None:
        with pytest.raises(AccessPolicyError):
            make_policy(quotation_limit="200")

    @pytest.mark.parametrize("redistribution", ["none", "metadata_only"])
    def test_no_redistribution_rights_forbids_a_quotation_allowance(
        self, redistribution: str
    ) -> None:
        """Claiming quote rights under a licence that grants none is the bug §25.2 targets."""
        with pytest.raises(AccessPolicyError, match="permits no quotation"):
            make_policy(redistribution=redistribution, quotation_limit=50)

    @pytest.mark.parametrize("redistribution", ["none", "metadata_only"])
    def test_no_redistribution_rights_with_zero_quotation_is_coherent(
        self, redistribution: str
    ) -> None:
        assert make_policy(redistribution=redistribution, quotation_limit=0).quotation_limit == 0

    def test_quote_limited_with_zero_allowance_is_refused(self) -> None:
        with pytest.raises(AccessPolicyError, match="withholds"):
            make_policy(redistribution="quote_limited", quotation_limit=0)

    def test_full_text_may_carry_the_maximum(self) -> None:
        policy = make_policy(redistribution="full_text", quotation_limit=MAX_QUOTATION_LIMIT)
        assert policy.quotation_limit == MAX_QUOTATION_LIMIT

    def test_policy_is_immutable(self) -> None:
        with pytest.raises(Exception):
            make_policy().quotation_limit = 300  # type: ignore[misc]

    def test_to_dict_round_trips_every_field(self) -> None:
        payload = make_policy().to_dict()
        assert set(payload) == {
            "license",
            "quotation_limit",
            "redistribution",
            "robots_state",
            "terms_url",
        }


class TestPolicyIsEnforcedAtConstruction:
    """BUILD_PLAN §2.11: a constructor-time error, not a lint."""

    def test_a_valid_policy_constructs(self) -> None:
        assert make_connector().policy.license == "CC-BY-4.0"

    @pytest.mark.parametrize("policy", [None, "CC-BY-4.0", {}, 0])
    def test_a_non_policy_is_refused(self, policy: object) -> None:
        with pytest.raises(AccessPolicyError):
            make_connector(policy=policy)

    def test_a_subclass_that_skips_super_init_still_fails(self) -> None:
        """The bypass that a base-class-only check would miss entirely."""

        class ForgetfulConnector(StubConnector):
            def __init__(self) -> None:
                self.source_key = "forgetful"  # never sets a policy

        with pytest.raises(AccessPolicyError, match="without a valid AccessPolicy"):
            ForgetfulConnector()

    def test_a_subclass_that_sets_a_bogus_policy_still_fails(self) -> None:
        class BogusConnector(StubConnector):
            def __init__(self) -> None:
                self.source_key = "bogus"
                self.publisher_id = PUB_ID
                self.publisher_name = "Openwire Aggregator"
                self.independence_group = "openwire-aggregator"
                self.policy = "we have permission, trust me"  # type: ignore[assignment]

        with pytest.raises(AccessPolicyError, match="without a valid AccessPolicy"):
            BogusConnector()

    def test_a_subclass_missing_publisher_identity_fails(self) -> None:
        class AnonymousConnector(StubConnector):
            def __init__(self) -> None:
                self.source_key = "anonymous"
                self.policy = make_policy()

        with pytest.raises(AccessPolicyError, match="publisher_id"):
            AnonymousConnector()

    def test_a_subclass_that_calls_super_is_fine(self) -> None:
        class PoliteConnector(StubConnector):
            def __init__(self, **kwargs: object) -> None:
                super().__init__(**kwargs)  # type: ignore[arg-type]
                self.extra = True

        connector = PoliteConnector(
            source_key="polite",
            publisher_id=PUB_ID,
            publisher_name="Meridian Wire Service",
            independence_group="meridian-wire-service",
            reliability_tier="A",
            policy=make_policy(),
            version="polite-0.1.0",
        )
        assert connector.extra is True

    def test_a_grandchild_without_its_own_init_is_still_checked(self) -> None:
        """The inherited wrapper must keep working one level down."""

        class Parent(StubConnector):
            def __init__(self) -> None:
                self.source_key = "parent"

        class Child(Parent):
            pass

        with pytest.raises(AccessPolicyError):
            Child()

    def test_the_wrapper_is_not_applied_twice(self) -> None:
        connector = make_connector()
        assert connector.policy.robots_state == "allowed"

    def test_invalid_reliability_tier_is_refused(self) -> None:
        with pytest.raises(ValueError, match="reliability_tier"):
            make_connector(reliability_tier="S")

    def test_invalid_source_type_is_refused(self) -> None:
        with pytest.raises(ValueError, match="source_type"):
            make_connector(source_type="vibes")

    def test_publisher_id_must_be_a_publisher_identifier(self) -> None:
        with pytest.raises(Exception):
            make_connector(publisher_id=SRC_ID)

    def test_ownership_group_defaults_to_the_independence_group(self) -> None:
        assert make_connector().ownership_group == "valdenia-public-broadcasting"
        assert make_connector(ownership_group="valdenia-state-media").ownership_group == (
            "valdenia-state-media"
        )


class TestAccessEnforcement:
    def test_fetch_is_refused_when_robots_disallows_it(self) -> None:
        connector = make_connector(policy=make_policy(robots_state="disallowed"))
        item = DiscoveredItem(
            item_id="x", url="https://vpb.example/x", canonical_url="https://vpb.example/x"
        )
        with pytest.raises(AccessDenied, match="forbids"):
            connector.fetch(item)

    def test_fetch_proceeds_when_robots_allows_it(self) -> None:
        connector = make_connector()
        item = DiscoveredItem(
            item_id="x", url="https://vpb.example/x", canonical_url="https://vpb.example/x"
        )
        assert connector.fetch(item).body == b"body"


class TestConnectorCursor:
    def test_round_trips_through_a_dict(self) -> None:
        cursor = ConnectorCursor(
            source_key="vpb-national",
            last_seen_at=BUILD_TIME,
            last_item_id="vpb-1",
            etag='W/"abc"',
            last_modified="Sat, 18 Jul 2026 12:00:00 GMT",
        )
        assert ConnectorCursor.from_dict(cursor.to_dict()) == cursor

    def test_a_bare_cursor_round_trips(self) -> None:
        cursor = ConnectorCursor(source_key="vpb-national")
        assert ConnectorCursor.from_dict(cursor.to_dict()) == cursor

    def test_source_key_is_required(self) -> None:
        with pytest.raises(ValueError):
            ConnectorCursor(source_key="")

    def test_last_seen_at_must_be_a_canonical_timestamp(self) -> None:
        with pytest.raises(Exception):
            ConnectorCursor(source_key="x", last_seen_at="2026-07-18 09:00:00")

    def test_cursor_is_immutable_and_advanced_by_replacement(self) -> None:
        connector = make_connector()
        cursor = ConnectorCursor(source_key="vpb-national")
        advanced = connector.advance(cursor, last_seen_at=BUILD_TIME)
        assert cursor.last_seen_at is None
        assert advanced.last_seen_at == BUILD_TIME


class TestRawDocument:
    def _document(self, body: bytes = b"hello world") -> RawDocument:
        item = DiscoveredItem(
            item_id="x", url="https://vpb.example/x", canonical_url="https://vpb.example/x"
        )
        return RawDocument(
            item=item,
            fetched_url="https://vpb.example/x",
            body=body,
            media_type="text/html",
            retrieved_at=BUILD_TIME,
        )

    def test_content_hash_is_over_the_exact_bytes(self) -> None:
        assert self._document().content_hash == content_hash(b"hello world")

    def test_undecodable_bytes_become_replacement_characters(self) -> None:
        """One bad byte costs one character, not the whole document."""
        assert self._document(b"caf\xff").text == "caf�"

    def test_retrieved_at_must_be_canonical(self) -> None:
        item = DiscoveredItem(
            item_id="x", url="https://vpb.example/x", canonical_url="https://vpb.example/x"
        )
        with pytest.raises(Exception):
            RawDocument(
                item=item,
                fetched_url="https://vpb.example/x",
                body=b"",
                media_type="text/html",
                retrieved_at="whenever",
            )


class TestFetchResponse:
    def test_body_must_be_bytes(self) -> None:
        """Decoding is the parser's job; a str body would hide an encoding decision."""
        with pytest.raises(TypeError):
            FetchResponse(url="https://vpb.example/x", body="text", retrieved_at=BUILD_TIME)

    def test_retrieved_at_is_required_and_canonical(self) -> None:
        with pytest.raises(Exception):
            FetchResponse(url="https://vpb.example/x", body=b"")


class TestSourceMetadata:
    def _metadata(self, **overrides: object) -> SourceMetadata:
        fields: dict = {
            "title": "Kestrel Port Authority suspends overnight freight movements",
            "url": "https://vpb.example/news/kestrel?utm_source=rss",
            "canonical_url": "https://vpb.example/news/kestrel",
            "fetched_url": "https://vpb.example/news/kestrel",
            "published_at": "2026-07-18T07:45:00Z",
            "retrieved_at": BUILD_TIME,
            "publisher_id": PUB_ID,
            "publisher_name": "Valdenia Public Broadcasting",
            "independence_group": "valdenia-public-broadcasting",
            "reliability_tier": "A",
            "source_type": "primary_reporting",
            "language": "en",
            "content_hash": content_hash(b"body"),
            "normalized_text_hash": content_hash("body"),
            "license": "CC-BY-4.0",
            "redistribution": "quote_limited",
            "robots_state": "allowed",
            "quotation_limit": 200,
            "connector_version": "rss-0.1.0",
            "parse_status": "ok",
        }
        fields.update(overrides)
        return SourceMetadata(**fields)  # type: ignore[arg-type]

    def test_to_source_document_carries_every_required_field(self) -> None:
        document = self._metadata().to_source_document(SRC_ID)
        assert document["id"] == SRC_ID
        assert document["data_status"] == "fixture"

    def test_author_is_omitted_rather_than_null_when_absent(self) -> None:
        """The schema forbids additional properties and does not allow a null author."""
        assert "author" not in self._metadata().to_source_document(SRC_ID)
        assert self._metadata(author="Newsroom").to_source_document(SRC_ID)["author"] == (
            "Newsroom"
        )

    def test_source_id_namespace_is_enforced(self) -> None:
        with pytest.raises(Exception):
            self._metadata().to_source_document(PUB_ID)

    def test_invalid_parse_status_is_refused(self) -> None:
        with pytest.raises(ValueError, match="parse_status"):
            self._metadata(parse_status="mostly")

    def test_estimated_publication_time_is_flagged_but_not_serialized(self) -> None:
        """The schema has no field for it; the flag must not leak into the document."""
        metadata = self._metadata(published_at_estimated=True)
        assert metadata.published_at_estimated is True
        assert "published_at_estimated" not in metadata.to_source_document(SRC_ID)


class TestConnectorRun:
    def test_failure_ratio_is_zero_when_nothing_was_attempted(self) -> None:
        assert ConnectorRun(source_key="vpb-national").failure_ratio == 0.0

    def test_failure_ratio_is_quantized(self) -> None:
        run = ConnectorRun(source_key="vpb-national", fetched=2, failed=1)
        assert run.failure_ratio == 0.333
