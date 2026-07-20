"""URL canonicalization -- the cheapest deduplication signal there is.

Dev guide §10.1 lists URL canonicalization first among the deduplication signals, before any
text comparison, because it is exact: two URLs that canonicalize identically are the same
retrieval target, and no fingerprint math is needed to say so.

The function is **pure and total-order deterministic**. Same input string, same output
string, in every process and every locale. That is load-bearing twice over: ``canonical_url``
is stored on every source document (``SourceDocument.canonical_url``), and it is the first
signal :mod:`gitnews.dedup.syndication` evaluates. A canonicalizer that reordered query
parameters by dict insertion order would put two spellings of one URL into two independence
groups, which manufactures corroboration out of a single report -- the failure mode
``source.schema.json`` calls "the single most consequential failure mode in the system".

**What is normalized, and why each is safe:**

===========================  ==========================================================
Scheme, host                 Case-insensitive by RFC 3986 §6.2.2.1. Lowercased.
Userinfo                     Dropped. ``https://vpb.example@evil.example/`` reads as
                             vpb.example to a human and resolves to evil.example; a
                             canonical public URL never carries credentials (guide §24).
Default ports                ``:80`` on http and ``:443`` on https are the scheme's
                             default and carry no information. Other ports are kept.
Percent-encoding             Unreserved octets decoded, remaining triplets uppercased
                             (RFC 3986 §6.2.2.2). ``%2F`` stays encoded -- decoding it
                             would change the path's segment structure.
Dot segments                 Removed per RFC 3986 §5.2.4. ``/a/b/../c`` and ``/a/c``
                             are the same resource, and the former is also a common
                             way to disguise a path.
Tracking parameters          Dropped, from the documented list below.
Query order                  Sorted. Servers treat ``?a=1&b=2`` and ``?b=2&a=1`` alike;
                             a deduplicator that does not is broken.
Fragment                     Dropped. Never sent to the server, so it cannot identify a
                             distinct document.
Trailing slash               Removed from non-root paths, kept as ``/`` at the root.
AMP path suffix              ``/amp``, ``/amp/`` and a trailing ``.amp`` are stripped.
===========================  ==========================================================

**What is deliberately *not* normalized**, because each would assert something the input
does not support:

- **A missing scheme is not guessed.** ``vpb.example/x`` raises rather than becoming
  ``http://vpb.example/x``; picking a scheme invents a fact about the origin.
- **``index.html`` is not removed.** Some servers serve it and the directory differently.
- **AMP hosts** (``amp.example`` / ``*.cdn.ampproject.org``) are left alone. Undoing a
  host-level AMP rewrite requires knowing the publisher's original host, which is not
  recoverable from the URL alone, and ``amp.`` is a legitimate host label.
- **Bare ``ref``** is kept. Unlike ``ref_src``, it is used as a real content parameter often
  enough that stripping it would merge distinct documents.

The tracking list is policy, not truth. It is spelled out here as data (:data:`TRACKING_PARAMS`,
:data:`TRACKING_PARAM_PREFIXES`) so an audit can read the policy rather than reverse-engineer it.
"""

from __future__ import annotations

import re
from typing import Final
from urllib.parse import unquote, urlsplit

__all__ = [
    "InvalidUrl",
    "TRACKING_PARAMS",
    "TRACKING_PARAM_PREFIXES",
    "canonical_url",
    "host_of",
    "is_canonical_url",
    "same_document",
]

#: Query parameters that identify a *referral*, not a *document*. Matched case-insensitively
#: on the percent-decoded name. Sorted for readability; membership is what matters.
TRACKING_PARAMS: Final[frozenset[str]] = frozenset(
    {
        "__hsfp",
        "__hssc",
        "__hstc",
        "__s",
        "__twitter_impression",
        "_ga",
        "_gl",
        "_hsenc",
        "_hsmi",
        "at_campaign",
        "at_medium",
        "cmpid",
        "dclid",
        "fbclid",
        "gbraid",
        "gclid",
        "gclsrc",
        "guccounter",
        "guce_referrer",
        "guce_referrer_sig",
        "hsctatracking",
        "igshid",
        "ito",
        "mc_cid",
        "mc_eid",
        "mkt_tok",
        "ml_subscriber",
        "ml_subscriber_hash",
        "msclkid",
        "ns_campaign",
        "ns_mchannel",
        "ns_source",
        "oly_anon_id",
        "oly_enc_id",
        "rb_clickid",
        "ref_src",
        "ref_url",
        "s_cid",
        "spm",
        "sr_share",
        "trk",
        "trkcampaign",
        "twclid",
        "vero_conv",
        "vero_id",
        "wbraid",
        "wickedid",
        "yclid",
    }
)

#: Analytics vendors that namespace their parameters. Prefix matching keeps the list finite:
#: ``utm_source``, ``utm_content``, and next year's ``utm_whatever`` all go.
TRACKING_PARAM_PREFIXES: Final[tuple[str, ...]] = (
    "hsa_",
    "matomo_",
    "mtm_",
    "piwik_",
    "pk_",
    "utm_",
)

_DEFAULT_PORTS: Final[dict[str, int]] = {"http": 80, "https": 443}

#: Removed anywhere in the input before parsing, per the WHATWG URL spec's stripping rules.
#: A tab or newline inside a URL is never meaningful and is a classic way to smuggle one
#: string past a parser that another parser reads differently.
_STRIP_CHARS: Final = re.compile(r"[\x00-\x20\x7f]")

_PCT_TRIPLET: Final = re.compile(r"%([0-9A-Fa-f]{2})")

_UNRESERVED: Final[frozenset[str]] = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)

#: Bound taken from ``common.defs.json#/$defs/Url``. Enforced here as well so an oversized
#: URL is rejected at the point it enters the pipeline rather than at the publication gate.
_MAX_URL_LENGTH: Final = 2048


class InvalidUrl(ValueError):
    """Raised when a string cannot be canonicalized into an absolute http(s) URL.

    Refusing is the right outcome: the alternative is emitting a plausible-looking URL that
    points somewhere the input never named.
    """


def _normalize_percent_encoding(text: str) -> str:
    """Decode unreserved octets, uppercase the rest (RFC 3986 §6.2.2.2).

    Malformed triplets (a lone ``%``, or ``%zz``) are left exactly as found. Repairing them
    would be guessing, and leaving them is at least deterministic and idempotent.
    """

    def replace(match: re.Match[str]) -> str:
        char = chr(int(match.group(1), 16))
        if char in _UNRESERVED:
            return char
        return "%" + match.group(1).upper()

    return _PCT_TRIPLET.sub(replace, text)


def _remove_dot_segments(path: str) -> str:
    """RFC 3986 §5.2.4, implemented literally.

    Kept as its own function because the spec's algorithm is easy to approximate and easy to
    get wrong at the edges (a trailing ``..`` must leave a trailing slash behind).
    """
    output: list[str] = []
    segments = path.split("/")
    for index, segment in enumerate(segments):
        last = index == len(segments) - 1
        if segment == ".":
            if last:
                output.append("")
            continue
        if segment == "..":
            if len(output) > 1:
                output.pop()
            if last:
                output.append("")
            continue
        output.append(segment)
    result = "/".join(output)
    return result if result.startswith("/") else "/" + result


def _strip_amp_suffix(path: str) -> str:
    """Remove a path-level AMP marker.

    Only suffixes, and only one of them: ``/amp``, ``/amp/``, or a trailing ``.amp``. A
    publisher's AMP variant of ``/story/1`` is ``/story/1/amp``, and treating those as two
    documents double-counts one report.
    """
    if path.endswith("/amp/"):
        return path[:-5] or "/"
    if path.endswith("/amp"):
        return path[:-4] or "/"
    if path.endswith(".amp"):
        return path[:-4] or "/"
    return path


def _normalize_host(raw_host: str) -> str:
    """Lower-case, IDNA-encode, and drop the root label's trailing dot."""
    host = raw_host
    if host.endswith("."):
        host = host[:-1]
    if not host:
        raise InvalidUrl("URL has no host")
    if not host.isascii():
        try:
            # IDNA gives one canonical spelling for an internationalized host, so the
            # unicode and punycode forms of one domain do not become two documents.
            host = host.encode("idna").decode("ascii")
        except (UnicodeError, ValueError):
            # Empty or over-long labels. Keep the lower-cased unicode form: it is still
            # deterministic and still compares equal to itself, which is all dedup needs.
            pass
    return host.lower()


def _is_tracking(name: str) -> bool:
    lowered = name.lower()
    if lowered in TRACKING_PARAMS:
        return True
    return lowered.startswith(TRACKING_PARAM_PREFIXES)


def _canonical_query(raw_query: str) -> str:
    """Drop tracking parameters and impose a total order on what remains.

    Parameters are split and re-emitted in their *encoded* form. Round-tripping through
    ``parse_qsl``/``urlencode`` would decode ``+`` to a space and re-encode it as ``%20``,
    silently rewriting values for servers that distinguish them.
    """
    kept: list[tuple[tuple[str, str, str], str]] = []
    for segment in raw_query.split("&"):
        if not segment:
            continue
        raw_name, separator, raw_value = segment.partition("=")
        decoded_name = unquote(raw_name.replace("+", " "))
        if _is_tracking(decoded_name):
            continue
        name = _normalize_percent_encoding(raw_name)
        value = _normalize_percent_encoding(raw_value)
        # Sort key is (decoded name lowered, encoded value, encoded name): case-insensitive
        # on the name so ``A=1&a=2`` has one stable order, with the encoded forms as
        # tiebreakers so the order stays total when two encodings decode alike.
        key = (decoded_name.lower(), value, name)
        kept.append((key, f"{name}={value}" if separator else name))
    kept.sort(key=lambda item: item[0])
    return "&".join(text for _, text in kept)


def canonical_url(url: str) -> str:
    """Reduce a URL to one canonical spelling.

    Idempotent by construction: ``canonical_url(canonical_url(u)) == canonical_url(u)``, which
    is asserted in the unit tests. Without idempotence a document re-ingested from a stored
    canonical URL could canonicalize differently and split its own independence group.

    Raises :class:`InvalidUrl` for anything that is not an absolute http(s) URL with a host.
    """
    if not isinstance(url, str):
        raise InvalidUrl(f"expected a string URL, got {type(url).__name__}")
    cleaned = _STRIP_CHARS.sub("", url).strip()
    if not cleaned:
        raise InvalidUrl("empty URL")
    if len(cleaned) > _MAX_URL_LENGTH:
        raise InvalidUrl(f"URL exceeds {_MAX_URL_LENGTH} characters: {len(cleaned)}")

    try:
        split = urlsplit(cleaned)
    except ValueError as exc:
        raise InvalidUrl(f"unparseable URL: {url!r}") from exc

    scheme = split.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise InvalidUrl(f"expected an http(s) URL, got scheme {split.scheme!r}")

    try:
        raw_host = split.hostname  # already lower-cased; userinfo and port removed
        port = split.port
    except ValueError as exc:
        raise InvalidUrl(f"invalid host or port in {url!r}") from exc
    if not raw_host:
        raise InvalidUrl(f"URL has no host: {url!r}")

    host = _normalize_host(raw_host)
    if ":" in host:  # IPv6 literal; urlsplit strips the brackets, so put them back
        host = f"[{host}]"
    authority = host if port is None or port == _DEFAULT_PORTS[scheme] else f"{host}:{port}"

    path = _normalize_percent_encoding(split.path) or "/"
    path = _remove_dot_segments(path)
    path = _strip_amp_suffix(path)
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"

    query = _canonical_query(split.query)
    return f"{scheme}://{authority}{path}" + (f"?{query}" if query else "")


def is_canonical_url(url: str) -> bool:
    """True when ``url`` is already in canonical form."""
    try:
        return canonical_url(url) == url
    except InvalidUrl:
        return False


def host_of(url: str) -> str:
    """The canonical host of ``url``, without port. Used for host-level grouping signals."""
    canonical = canonical_url(url)
    authority = canonical.split("://", 1)[1].split("/", 1)[0]
    if authority.startswith("["):  # IPv6 literal
        return authority[: authority.index("]") + 1]
    return authority.rsplit(":", 1)[0] if ":" in authority else authority


def same_document(left: str, right: str) -> bool:
    """True when two URLs name the same retrieval target."""
    return canonical_url(left) == canonical_url(right)
