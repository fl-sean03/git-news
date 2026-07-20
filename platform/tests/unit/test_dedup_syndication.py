"""Independence grouping.

The scenario every test here is built around is the one METHODOLOGY.md §6 names as the most
consequential failure mode: a wire service files a report, three subscribers run it, and a
naive counter reports four independent confirmations of something one newsroom said once.
"""

from __future__ import annotations

import pytest

from gitnews.core.hashing import content_hash, normalize_text
from gitnews.dedup.simhash import simhash
from gitnews.dedup.syndication import (
    SIGNAL_STRENGTH,
    SYNDICATION_DISTANCE,
    DocumentFingerprint,
    IndependenceGroup,
    Signal,
    duplication_ratio,
    group_documents,
    independence_group_of,
)

WIRE_TEXT = (
    "The Valdenian Geological Institute recorded a magnitude 5.4 event 40 km north of "
    "Aldermoor at 09:04 local time. The institute said no structural damage had been "
    "reported and that aftershocks were possible through the evening."
)
SUBSCRIBER_TEXT = WIRE_TEXT + " Reporting by the Meridian Wire Service."
INDEPENDENT_TEXT = (
    "Kestrel Port Authority suspended overnight freight movements pending a berth "
    "assessment. Calder Freight Group said scheduled sailings would resume once the "
    "assessment concluded and the affected berths reopened to traffic."
)

# Hand-assigned fixture ids, so grouping output is stable across runs (BUILD_PLAN §2.1).
SRC_A = "src_01K0A2Z6RMTH7N4J9W8G5A2M01"
SRC_B = "src_01K0A2Z6RMTH7N4J9W8G5A2M02"
SRC_C = "src_01K0A2Z6RMTH7N4J9W8G5A2M03"
SRC_D = "src_01K0A2Z6RMTH7N4J9W8G5A2M04"

PUB_MWS = "pub_01K0A2Z6RMTH7N4J9W8G5A2P01"
PUB_VPB = "pub_01K0A2Z6RMTH7N4J9W8G5A2P02"
PUB_KESTREL = "pub_01K0A2Z6RMTH7N4J9W8G5A2P03"
PUB_CNS = "pub_01K0A2Z6RMTH7N4J9W8G5A2P04"


def make_doc(
    source_id: str,
    *,
    publisher_id: str = PUB_MWS,
    url: str = "https://mws.example/wire/1",
    text: str = WIRE_TEXT,
    raw_bytes: str | None = None,
    independence_group: str = "meridian-wire-service",
    ownership_group: str = "meridian-wire-service",
    published_at: str | None = "2026-07-18T09:00:00Z",
) -> DocumentFingerprint:
    """Build a fingerprint the way a caller would: text hashed, never carried."""
    return DocumentFingerprint(
        source_id=source_id,
        publisher_id=publisher_id,
        canonical_url=url,
        content_hash=content_hash(raw_bytes if raw_bytes is not None else text),
        normalized_text_hash=content_hash(normalize_text(text)),
        simhash=simhash(text),
        independence_group=independence_group,
        ownership_group=ownership_group,
        published_at=published_at,
    )


class TestDocumentFingerprint:
    def test_rejects_a_non_canonical_url(self) -> None:
        """Accepting a raw URL would silently split one document's group in two."""
        with pytest.raises(ValueError, match="not canonical"):
            make_doc(SRC_A, url="https://mws.example/wire/1?utm_source=rss")

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("source_id", "evt_01K0A2Z6RMTH7N4J9W8G5A2M01"),
            ("source_id", "not-an-id"),
            ("publisher_id", "src_01K0A2Z6RMTH7N4J9W8G5A2M01"),
        ],
    )
    def test_rejects_wrong_identifier_namespaces(self, field: str, value: str) -> None:
        with pytest.raises(Exception):
            make_doc(SRC_A, **{field: value})  # type: ignore[arg-type]

    def test_rejects_a_malformed_timestamp(self) -> None:
        with pytest.raises(Exception):
            make_doc(SRC_A, published_at="2026-07-18 09:00:00")

    def test_rejects_an_out_of_range_simhash(self) -> None:
        with pytest.raises(ValueError, match="64-bit"):
            DocumentFingerprint(
                source_id=SRC_A,
                publisher_id=PUB_MWS,
                canonical_url="https://mws.example/wire/1",
                content_hash="sha256:x",
                normalized_text_hash="sha256:y",
                simhash=1 << 64,
                independence_group="g",
                ownership_group="g",
            )

    def test_published_at_is_optional(self) -> None:
        assert make_doc(SRC_A, published_at=None).published_at is None


class TestGrouping:
    def test_empty_batch_yields_no_groups(self) -> None:
        assert group_documents([]) == ()

    def test_a_single_document_is_its_own_group_and_its_own_origin(self) -> None:
        groups = group_documents([make_doc(SRC_A)])
        assert len(groups) == 1
        assert groups[0].member_ids == (SRC_A,)
        assert groups[0].origin_id == SRC_A
        assert groups[0].group_id == "meridian-wire-service"

    def test_independent_reports_stay_in_separate_groups(self) -> None:
        docs = [
            make_doc(SRC_A, text=WIRE_TEXT),
            make_doc(
                SRC_B,
                publisher_id=PUB_KESTREL,
                url="https://kestrel.example/2026/07/18/berths",
                text=INDEPENDENT_TEXT,
                independence_group="the-kestrel-chronicle",
                ownership_group="kestrel-media",
            ),
        ]
        groups = group_documents(docs)
        assert len(groups) == 2
        # Sorted by group_id: "meridian-wire-service" before "the-kestrel-chronicle".
        assert [g.group_id for g in groups] == [
            "meridian-wire-service",
            "the-kestrel-chronicle",
        ]
        assert [g.member_ids for g in groups] == [(SRC_A,), (SRC_B,)]

    def test_the_syndicated_pair_collapses_into_one_group(self) -> None:
        """One wire report run by a subscriber is one confirmation, not two."""
        docs = [
            make_doc(SRC_A, text=WIRE_TEXT, published_at="2026-07-18T09:00:00Z"),
            make_doc(
                SRC_B,
                publisher_id=PUB_VPB,
                url="https://vpb.example/news/aldermoor",
                text=SUBSCRIBER_TEXT,
                independence_group="valdenia-public-broadcasting",
                ownership_group="valdenia-public-broadcasting",
                published_at="2026-07-18T09:40:00Z",
            ),
        ]
        groups = group_documents(docs)
        assert len(groups) == 1
        assert groups[0].member_ids == (SRC_A, SRC_B)
        assert groups[0].edges[0].signal is Signal.NEAR_DUPLICATE_TEXT

    def test_ten_syndicated_copies_count_once(self) -> None:
        """README: 'Ten syndicated copies of one wire report count as one source group.'"""
        docs = [
            make_doc(
                f"src_01K0A2Z6RMTH7N4J9W8G5A2M{index:02d}",
                publisher_id=f"pub_01K0A2Z6RMTH7N4J9W8G5A2P{index:02d}",
                url=f"https://outlet{index}.example/story",
                text=WIRE_TEXT + f" Filed via outlet {index}.",
                independence_group=f"outlet-{index}",
                ownership_group=f"outlet-{index}-group",
                published_at="2026-07-18T09:00:00Z",
            )
            for index in range(10, 20)
        ]
        groups = group_documents(docs)
        assert len(groups) == 1
        assert len(groups[0].member_ids) == 10


class TestSignals:
    def test_identical_canonical_url_is_the_strongest_signal(self) -> None:
        docs = [
            make_doc(SRC_A, url="https://mws.example/wire/1", text=WIRE_TEXT),
            make_doc(
                SRC_B,
                publisher_id=PUB_VPB,
                url="https://mws.example/wire/1",
                text=INDEPENDENT_TEXT,
                independence_group="valdenia-public-broadcasting",
                ownership_group="valdenia-public-broadcasting",
            ),
        ]
        groups = group_documents(docs)
        assert groups[0].edges[0].signal is Signal.SAME_CANONICAL_URL

    def test_identical_bytes_are_reported_as_identical_content(self) -> None:
        docs = [
            make_doc(SRC_A, url="https://mws.example/a", raw_bytes="same bytes"),
            make_doc(
                SRC_B,
                publisher_id=PUB_VPB,
                url="https://vpb.example/b",
                raw_bytes="same bytes",
                text=INDEPENDENT_TEXT,
                independence_group="valdenia-public-broadcasting",
                ownership_group="valdenia-public-broadcasting",
            ),
        ]
        assert group_documents(docs)[0].edges[0].signal is Signal.IDENTICAL_CONTENT

    def test_text_differing_only_in_punctuation_is_identical_normalized_text(self) -> None:
        docs = [
            make_doc(SRC_A, url="https://mws.example/a", raw_bytes="bytes-1"),
            make_doc(
                SRC_B,
                publisher_id=PUB_VPB,
                url="https://vpb.example/b",
                raw_bytes="bytes-2",
                text=WIRE_TEXT.replace(".", " ."),
                independence_group="valdenia-public-broadcasting",
                ownership_group="valdenia-public-broadcasting",
            ),
        ]
        assert (
            group_documents(docs)[0].edges[0].signal is Signal.IDENTICAL_NORMALIZED_TEXT
        )

    def test_same_publisher_groups_regardless_of_content(self) -> None:
        """Two stories from one outlet are one voice, however different they read."""
        docs = [
            make_doc(SRC_A, url="https://mws.example/a", raw_bytes="a", text=WIRE_TEXT),
            make_doc(SRC_B, url="https://mws.example/b", raw_bytes="b", text=INDEPENDENT_TEXT),
        ]
        groups = group_documents(docs)
        assert len(groups) == 1
        assert groups[0].edges[0].signal is Signal.SHARED_PUBLISHER

    def test_registry_independence_group_groups_distinct_publishers(self) -> None:
        docs = [
            make_doc(SRC_A, url="https://mws.example/a", raw_bytes="a", text=WIRE_TEXT),
            make_doc(
                SRC_B,
                publisher_id=PUB_CNS,
                url="https://cns.example/b",
                raw_bytes="b",
                text=INDEPENDENT_TEXT,
                independence_group="meridian-wire-service",  # declared by the registry
                ownership_group="continental-news-syndicate",
            ),
        ]
        groups = group_documents(docs)
        assert len(groups) == 1
        assert groups[0].edges[0].signal is Signal.REGISTRY_INDEPENDENCE_GROUP

    def test_shared_ownership_groups_separately_branded_outlets(self) -> None:
        docs = [
            make_doc(SRC_A, url="https://mws.example/a", raw_bytes="a", text=WIRE_TEXT),
            make_doc(
                SRC_B,
                publisher_id=PUB_CNS,
                url="https://cns.example/b",
                raw_bytes="b",
                text=INDEPENDENT_TEXT,
                independence_group="continental-news-syndicate",
                ownership_group="meridian-wire-service",  # same parent
            ),
        ]
        groups = group_documents(docs)
        assert len(groups) == 1
        assert groups[0].edges[0].signal is Signal.SHARED_OWNERSHIP

    def test_signal_strength_order_covers_every_signal(self) -> None:
        """A signal missing from the order would never be evaluated."""
        assert set(SIGNAL_STRENGTH) == set(Signal)
        assert len(SIGNAL_STRENGTH) == len(Signal)

    def test_every_edge_records_supporting_detail(self) -> None:
        """A grouping that cannot say why is an unauditable editorial judgement."""
        docs = [
            make_doc(SRC_A, text=WIRE_TEXT, published_at="2026-07-18T09:00:00Z"),
            make_doc(
                SRC_B,
                publisher_id=PUB_VPB,
                url="https://vpb.example/news/aldermoor",
                text=SUBSCRIBER_TEXT,
                independence_group="valdenia-public-broadcasting",
                ownership_group="valdenia-public-broadcasting",
                published_at="2026-07-18T09:40:00Z",
            ),
        ]
        edge = group_documents(docs)[0].edges[0]
        assert edge.detail.startswith("hamming_distance=")
        assert int(edge.detail.split("=")[1]) <= SYNDICATION_DISTANCE
        assert edge.to_dict()["signal"] == "near_duplicate_text"


class TestOriginAttribution:
    """SOURCES.md §5: grouping is directional in time."""

    def _pair(self, first: str | None, second: str | None) -> tuple[IndependenceGroup, ...]:
        return group_documents(
            [
                make_doc(SRC_A, text=WIRE_TEXT, published_at=first),
                make_doc(
                    SRC_B,
                    publisher_id=PUB_VPB,
                    url="https://vpb.example/news/aldermoor",
                    text=SUBSCRIBER_TEXT,
                    independence_group="valdenia-public-broadcasting",
                    ownership_group="valdenia-public-broadcasting",
                    published_at=second,
                ),
            ]
        )

    def test_earlier_document_is_credited_as_the_origin(self) -> None:
        """'If B publishes 40 minutes after A with near-identical text, B derives from A.'"""
        groups = self._pair("2026-07-18T09:00:00Z", "2026-07-18T09:40:00Z")
        assert groups[0].origin_id == SRC_A
        assert groups[0].group_id == "meridian-wire-service"

    def test_reversing_the_times_reverses_the_origin(self) -> None:
        groups = self._pair("2026-07-18T09:40:00Z", "2026-07-18T09:00:00Z")
        assert groups[0].origin_id == SRC_B
        assert groups[0].group_id == "valdenia-public-broadcasting"

    def test_equal_times_credit_nobody(self) -> None:
        """'Neither is credited as the original' -- an unestablishable order is not a claim."""
        groups = self._pair("2026-07-18T09:00:00Z", "2026-07-18T09:00:00Z")
        assert groups[0].origin_id is None

    def test_an_unknown_time_suppresses_the_origin(self) -> None:
        assert self._pair("2026-07-18T09:00:00Z", None)[0].origin_id is None
        assert self._pair(None, "2026-07-18T09:00:00Z")[0].origin_id is None

    def test_group_id_falls_back_to_the_smallest_slug_without_an_origin(self) -> None:
        groups = self._pair(None, None)
        assert groups[0].origin_id is None
        assert groups[0].group_id == "meridian-wire-service"  # < valdenia-...


class TestDeterminism:
    """Same documents in, same bytes out -- whatever order they arrive in (ADR-0005)."""

    def _corpus(self) -> list[DocumentFingerprint]:
        return [
            make_doc(SRC_A, text=WIRE_TEXT, published_at="2026-07-18T09:00:00Z"),
            make_doc(
                SRC_B,
                publisher_id=PUB_VPB,
                url="https://vpb.example/news/aldermoor",
                text=SUBSCRIBER_TEXT,
                independence_group="valdenia-public-broadcasting",
                ownership_group="valdenia-public-broadcasting",
                published_at="2026-07-18T09:40:00Z",
            ),
            make_doc(
                SRC_C,
                publisher_id=PUB_KESTREL,
                url="https://kestrel.example/berths",
                text=INDEPENDENT_TEXT,
                independence_group="the-kestrel-chronicle",
                ownership_group="kestrel-media",
                published_at="2026-07-18T10:00:00Z",
            ),
            make_doc(
                SRC_D,
                publisher_id=PUB_CNS,
                url="https://cns.example/berths",
                raw_bytes="cns-bytes",
                text=INDEPENDENT_TEXT + " Additional reporting by Continental News Syndicate.",
                independence_group="continental-news-syndicate",
                ownership_group="continental-news-syndicate",
                published_at="2026-07-18T11:00:00Z",
            ),
        ]

    def test_input_order_does_not_change_the_output(self) -> None:
        forward = group_documents(self._corpus())
        reverse = group_documents(list(reversed(self._corpus())))
        assert forward == reverse

    def test_repeated_runs_agree(self) -> None:
        assert group_documents(self._corpus()) == group_documents(self._corpus())

    def test_groups_are_sorted_by_group_id(self) -> None:
        groups = group_documents(self._corpus())
        assert [g.group_id for g in groups] == sorted(g.group_id for g in groups)

    def test_group_ids_are_unique(self) -> None:
        """Two groups sharing a slug would corrupt independent_source_count."""
        groups = group_documents(self._corpus())
        assert len({g.group_id for g in groups}) == len(groups)

    def test_members_are_sorted(self) -> None:
        for group in group_documents(self._corpus()):
            assert list(group.member_ids) == sorted(group.member_ids)

    def test_the_corpus_partitions_into_two_voices(self) -> None:
        """Two stories, each carried twice: two independence groups, not four."""
        groups = group_documents(self._corpus())
        assert len(groups) == 2
        assert {len(g.member_ids) for g in groups} == {2}

    def test_grouping_is_transitive(self) -> None:
        """A~B by text and B~C by owner puts all three in one group."""
        docs = [
            make_doc(SRC_A, url="https://mws.example/a", raw_bytes="a", text=WIRE_TEXT),
            make_doc(
                SRC_B,
                publisher_id=PUB_VPB,
                url="https://vpb.example/b",
                raw_bytes="b",
                text=SUBSCRIBER_TEXT,
                independence_group="valdenia-public-broadcasting",
                ownership_group="shared-parent",
            ),
            make_doc(
                SRC_C,
                publisher_id=PUB_KESTREL,
                url="https://kestrel.example/c",
                raw_bytes="c",
                text=INDEPENDENT_TEXT,
                independence_group="the-kestrel-chronicle",
                ownership_group="shared-parent",
            ),
        ]
        groups = group_documents(docs)
        assert len(groups) == 1
        assert groups[0].member_ids == (SRC_A, SRC_B, SRC_C)

    def test_duplicate_source_ids_are_refused(self) -> None:
        with pytest.raises(ValueError, match="duplicate source ids"):
            group_documents([make_doc(SRC_A), make_doc(SRC_A, url="https://mws.example/z")])

    def test_to_dict_is_json_shaped(self) -> None:
        payload = group_documents(self._corpus())[0].to_dict()
        assert set(payload) == {"edges", "group_id", "member_ids", "origin_id"}
        assert isinstance(payload["member_ids"], list)
        assert all(isinstance(edge["signal"], str) for edge in payload["edges"])


class TestIndependenceGroupOf:
    def test_maps_every_document_to_its_group(self) -> None:
        docs = [
            make_doc(SRC_A, text=WIRE_TEXT, published_at="2026-07-18T09:00:00Z"),
            make_doc(
                SRC_B,
                publisher_id=PUB_VPB,
                url="https://vpb.example/news/aldermoor",
                text=SUBSCRIBER_TEXT,
                independence_group="valdenia-public-broadcasting",
                ownership_group="valdenia-public-broadcasting",
                published_at="2026-07-18T09:40:00Z",
            ),
        ]
        mapping = independence_group_of(group_documents(docs))
        assert mapping == {
            SRC_A: "meridian-wire-service",
            SRC_B: "meridian-wire-service",
        }


class TestDuplicationRatio:
    """DATA_MODEL.md §13: by ``normalized_text_hash`` comparison, and nothing else."""

    def test_empty_and_single_sets_are_zero(self) -> None:
        assert duplication_ratio([]) == 0.0
        assert duplication_ratio([make_doc(SRC_A)]) == 0.0

    def test_all_distinct_is_zero(self) -> None:
        docs = [
            make_doc(SRC_A, text=WIRE_TEXT),
            make_doc(SRC_B, url="https://mws.example/2", text=INDEPENDENT_TEXT),
        ]
        assert duplication_ratio(docs) == 0.0

    def test_all_identical_is_one(self) -> None:
        docs = [
            make_doc(SRC_A, text=WIRE_TEXT),
            make_doc(SRC_B, url="https://mws.example/2", text=WIRE_TEXT),
        ]
        assert duplication_ratio(docs) == 1.0

    def test_half_duplicated_is_one_half(self) -> None:
        docs = [
            make_doc(SRC_A, text=WIRE_TEXT),
            make_doc(SRC_B, url="https://mws.example/2", text=WIRE_TEXT),
            make_doc(SRC_C, url="https://mws.example/3", text=INDEPENDENT_TEXT),
            make_doc(SRC_D, url="https://mws.example/4", text="Something else entirely here."),
        ]
        assert duplication_ratio(docs) == 0.5

    def test_near_duplicates_do_not_count(self) -> None:
        """Deliberately narrower than grouping: the published formula says exact-hash only."""
        docs = [
            make_doc(SRC_A, text=WIRE_TEXT),
            make_doc(SRC_B, url="https://mws.example/2", text=SUBSCRIBER_TEXT),
        ]
        assert duplication_ratio(docs) == 0.0
