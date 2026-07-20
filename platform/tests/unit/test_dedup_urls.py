"""URL canonicalization edge cases.

The interesting failures are all one-directional: a canonicalizer that is too aggressive
merges two distinct documents (inventing corroboration), and one that is too timid splits one
document in two (losing it). Both are tested here.
"""

from __future__ import annotations

import pytest

from gitnews.dedup.urls import (
    TRACKING_PARAM_PREFIXES,
    TRACKING_PARAMS,
    InvalidUrl,
    canonical_url,
    host_of,
    is_canonical_url,
    same_document,
)


class TestSchemeAndHost:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("HTTPS://VPB.EXAMPLE/News", "https://vpb.example/News"),
            ("HtTp://VPB.Example/x", "http://vpb.example/x"),
            ("https://vpb.example./news", "https://vpb.example/news"),
            ("https://vpb.example:443/news", "https://vpb.example/news"),
            ("http://vpb.example:80/news", "http://vpb.example/news"),
            ("https://vpb.example:8443/news", "https://vpb.example:8443/news"),
            ("http://vpb.example:8080/news", "http://vpb.example:8080/news"),
        ],
    )
    def test_scheme_host_and_port(self, raw: str, expected: str) -> None:
        assert canonical_url(raw) == expected

    def test_path_case_is_preserved(self) -> None:
        """Hosts are case-insensitive; paths are not. Lowercasing a path merges documents."""
        assert canonical_url("https://VPB.example/News/Story") == "https://vpb.example/News/Story"

    def test_credentials_are_stripped(self) -> None:
        """``https://vpb.example@evil.example/`` reads as one host and resolves to another."""
        assert canonical_url("https://vpb.example@evil.example/x") == "https://evil.example/x"
        assert canonical_url("https://user:secret@vpb.example/x") == "https://vpb.example/x"

    def test_ipv6_literal_keeps_its_brackets(self) -> None:
        assert canonical_url("https://[2001:db8::1]:8443/x") == "https://[2001:db8::1]:8443/x"
        assert canonical_url("https://[2001:DB8::1]/x") == "https://[2001:db8::1]/x"

    def test_internationalized_host_folds_to_punycode(self) -> None:
        """The unicode and punycode spellings of one host must not become two documents."""
        assert canonical_url("https://vàldenia.example/x") == canonical_url(
            "https://xn--vldenia-8va.example/x"
        )
        assert canonical_url("https://vàldenia.example/x") == (
            "https://xn--vldenia-8va.example/x"
        )

    @pytest.mark.parametrize(
        "raw",
        [
            "vpb.example/news",  # no scheme -- guessing one invents a fact about the origin
            "ftp://vpb.example/news",
            "mailto:desk@vpb.example",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "https://",
            "",
            "   ",
        ],
    )
    def test_non_http_input_is_refused(self, raw: str) -> None:
        with pytest.raises(InvalidUrl):
            canonical_url(raw)

    def test_oversized_url_is_refused(self) -> None:
        """``common.defs.json`` bounds a Url at 2048; reject at entry, not at the gate."""
        with pytest.raises(InvalidUrl, match="exceeds"):
            canonical_url("https://vpb.example/" + "a" * 2100)

    def test_non_string_is_refused(self) -> None:
        with pytest.raises(InvalidUrl):
            canonical_url(None)  # type: ignore[arg-type]


class TestPath:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("https://vpb.example", "https://vpb.example/"),
            ("https://vpb.example/", "https://vpb.example/"),
            ("https://vpb.example/news/", "https://vpb.example/news"),
            ("https://vpb.example/news//", "https://vpb.example/news"),
            ("https://vpb.example/a/b/../c", "https://vpb.example/a/c"),
            ("https://vpb.example/a/./b", "https://vpb.example/a/b"),
            ("https://vpb.example/a/../../b", "https://vpb.example/b"),
            # RFC 3986 resolves this to "/a/", then trailing-slash normalization takes the
            # slash off. Both rules applied in order, which is what keeps it idempotent.
            ("https://vpb.example/a/b/..", "https://vpb.example/a"),
        ],
    )
    def test_dot_segments_and_trailing_slash(self, raw: str, expected: str) -> None:
        assert canonical_url(raw) == expected

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("https://vpb.example/story/1/amp", "https://vpb.example/story/1"),
            ("https://vpb.example/story/1/amp/", "https://vpb.example/story/1"),
            ("https://vpb.example/story/1.amp", "https://vpb.example/story/1"),
        ],
    )
    def test_amp_suffixes_collapse_onto_the_canonical_document(
        self, raw: str, expected: str
    ) -> None:
        assert canonical_url(raw) == expected

    def test_amp_is_not_stripped_from_the_middle_of_a_path(self) -> None:
        """Only suffixes. ``/amp/story`` is a section named amp, not an AMP variant."""
        assert canonical_url("https://vpb.example/amp/story") == "https://vpb.example/amp/story"

    def test_percent_encoding_is_normalized(self) -> None:
        # Unreserved octets decode; reserved ones keep their encoding but uppercase the hex.
        assert canonical_url("https://vpb.example/%7Euser") == "https://vpb.example/~user"
        assert canonical_url("https://vpb.example/a%2fb") == "https://vpb.example/a%2Fb"

    def test_encoded_slash_is_not_decoded(self) -> None:
        """Decoding %2F would change the path's segment structure, merging two documents."""
        assert canonical_url("https://vpb.example/a%2Fb") != canonical_url(
            "https://vpb.example/a/b"
        )

    def test_malformed_percent_triplet_is_left_alone(self) -> None:
        """Repairing it would be guessing; leaving it is deterministic and idempotent."""
        result = canonical_url("https://vpb.example/100%off")
        assert result == "https://vpb.example/100%off"
        assert canonical_url(result) == result

    def test_index_html_is_not_removed(self) -> None:
        """Documented non-normalization: some servers serve it and the directory differently."""
        assert canonical_url("https://vpb.example/news/index.html") == (
            "https://vpb.example/news/index.html"
        )


class TestQuery:
    def test_parameters_are_sorted(self) -> None:
        assert canonical_url("https://vpb.example/x?z=1&a=2&m=3") == (
            "https://vpb.example/x?a=2&m=3&z=1"
        )

    def test_query_order_does_not_split_a_document(self) -> None:
        assert same_document(
            "https://vpb.example/x?b=2&a=1", "https://vpb.example/x?a=1&b=2"
        )

    @pytest.mark.parametrize(
        "parameter",
        ["utm_source=rss", "utm_medium=feed", "fbclid=abc", "gclid=xyz", "mc_eid=9", "yclid=3"],
    )
    def test_tracking_parameters_are_dropped(self, parameter: str) -> None:
        assert canonical_url(f"https://vpb.example/x?{parameter}") == "https://vpb.example/x"

    def test_tracking_prefixes_cover_unseen_parameters(self) -> None:
        assert canonical_url("https://vpb.example/x?utm_whatever_is_next=1") == (
            "https://vpb.example/x"
        )
        assert canonical_url("https://vpb.example/x?pk_campaign=q") == "https://vpb.example/x"

    def test_tracking_match_is_case_insensitive(self) -> None:
        assert canonical_url("https://vpb.example/x?UTM_Source=rss&FBCLID=z") == (
            "https://vpb.example/x"
        )

    def test_content_parameters_survive_alongside_tracking_ones(self) -> None:
        assert canonical_url("https://vpb.example/x?page=2&utm_source=rss&id=7") == (
            "https://vpb.example/x?id=7&page=2"
        )

    def test_bare_ref_is_kept(self) -> None:
        """Documented decision: ``ref`` is a real content parameter often enough to keep."""
        assert canonical_url("https://vpb.example/x?ref=archive") == (
            "https://vpb.example/x?ref=archive"
        )
        assert canonical_url("https://vpb.example/x?ref_src=twsrc") == "https://vpb.example/x"

    def test_valueless_parameter_keeps_its_shape(self) -> None:
        assert canonical_url("https://vpb.example/x?flag&a=1") == "https://vpb.example/x?a=1&flag"

    def test_empty_query_drops_the_question_mark(self) -> None:
        assert canonical_url("https://vpb.example/x?") == "https://vpb.example/x"
        assert canonical_url("https://vpb.example/x?utm_source=rss") == "https://vpb.example/x"

    def test_plus_in_a_value_is_not_rewritten(self) -> None:
        """A parse_qsl/urlencode round-trip would turn ``+`` into ``%20``, changing the value."""
        assert canonical_url("https://vpb.example/x?q=a+b") == "https://vpb.example/x?q=a+b"

    def test_repeated_parameters_are_all_kept(self) -> None:
        assert canonical_url("https://vpb.example/x?t=b&t=a") == "https://vpb.example/x?t=a&t=b"

    def test_tracking_list_is_lowercase(self) -> None:
        """Matching lowercases the name, so an uppercase entry could never fire."""
        assert all(name == name.lower() for name in TRACKING_PARAMS)
        assert all(prefix == prefix.lower() for prefix in TRACKING_PARAM_PREFIXES)


class TestFragment:
    def test_fragment_is_dropped(self) -> None:
        assert canonical_url("https://vpb.example/x#section-2") == "https://vpb.example/x"

    def test_hashbang_is_dropped_too(self) -> None:
        assert canonical_url("https://vpb.example/x#!/story/1") == "https://vpb.example/x"


class TestHostileInput:
    def test_embedded_control_characters_are_stripped(self) -> None:
        """A tab or newline inside a URL is how one string gets read two ways."""
        assert canonical_url("https://vpb.ex\tample/x\n") == "https://vpb.example/x"

    def test_whitespace_is_trimmed(self) -> None:
        assert canonical_url("  https://vpb.example/x  ") == "https://vpb.example/x"

    def test_dot_segments_cannot_escape_the_host(self) -> None:
        assert host_of("https://vpb.example/../../evil") == "vpb.example"

    def test_invalid_port_is_refused(self) -> None:
        with pytest.raises(InvalidUrl):
            canonical_url("https://vpb.example:99999/x")
        with pytest.raises(InvalidUrl):
            canonical_url("https://vpb.example:notaport/x")


class TestTotality:
    """Idempotence and determinism -- the properties the rest of the pipeline relies on."""

    ALL_CASES = [
        "https://vpb.example",
        "HTTPS://VPB.EXAMPLE:443/News/?utm_source=rss&b=2&a=1#frag",
        "https://vpb.example/a/b/../c/",
        "https://user:pw@vpb.example/x",
        "https://vpb.example/story/1/amp",
        "https://vpb.example/%7Euser/%2Fpath%2f",
        "http://vpb.example:80/x?fbclid=abc",
        "https://vpb.example/x?flag&z=1&utm_campaign=q",
        "https://[2001:db8::1]:8443/x",
        "https://mws.example/wire/2026/07/18/aldermoor-seismic-event",
    ]

    @pytest.mark.parametrize("raw", ALL_CASES)
    def test_canonicalization_is_idempotent(self, raw: str) -> None:
        once = canonical_url(raw)
        assert canonical_url(once) == once
        assert is_canonical_url(once)

    @pytest.mark.parametrize("raw", ALL_CASES)
    def test_canonicalization_is_stable_across_repeated_calls(self, raw: str) -> None:
        assert len({canonical_url(raw) for _ in range(5)}) == 1

    def test_is_canonical_url_is_false_rather_than_raising(self) -> None:
        assert is_canonical_url("not a url") is False
        assert is_canonical_url("https://vpb.example/x?utm_source=rss") is False


class TestHostOf:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("https://vpb.example/x", "vpb.example"),
            ("https://vpb.example:8443/x", "vpb.example"),
            ("https://[2001:db8::1]:8443/x", "[2001:db8::1]"),
            ("HTTPS://MWS.Example/wire", "mws.example"),
        ],
    )
    def test_host_extraction(self, raw: str, expected: str) -> None:
        assert host_of(raw) == expected
