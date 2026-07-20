"""The build context -- the only source of time and identity in a publication.

Dev guide §16.2 requires that two builds from one database snapshot produce byte-identical
output. That is unachievable if any module inside the publisher can reach the clock, so the
publisher has no clock: ``build_time`` and ``build_id`` are constructor arguments, threaded
through every renderer, and :mod:`gitnews.publisher` imports neither ``datetime.now`` nor
``time`` nor ``random`` nor ``uuid``. ``tests/adversarial/test_no_wallclock.py`` greps the
AST for exactly that.

The context is frozen because a mutated ``build_time`` halfway through a build would produce
artifacts that disagree about when they were published, and the disagreement would be
invisible -- every file would still validate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from gitnews.core import make_id, parse_ts, validate_id, validate_ts
from gitnews.core.ids import ULID_RE
from gitnews.schemas import SCHEMA_VERSION

__all__ = [
    "DATA_STATUSES",
    "DEFAULT_AUTHOR_EMAIL",
    "DEFAULT_AUTHOR_NAME",
    "BuildContext",
]

#: The two values ``data_status`` may take (``common.defs.json#/$defs/DataStatus``).
DATA_STATUSES: Final = ("live", "fixture")

#: Committer identity. Decided here because a reproducible commit hash requires a fixed
#: author, a fixed committer, and fixed dates, and there is no other pinned home for the
#: first two. ``.invalid`` is the RFC 2606 reserved TLD, so the address can never resolve
#: to a real mailbox.
DEFAULT_AUTHOR_NAME: Final = "GIT News Publisher"
DEFAULT_AUTHOR_EMAIL: Final = "publisher@example.invalid"


@dataclass(frozen=True, slots=True)
class BuildContext:
    """Everything a build knows about itself.

    Validation happens in ``__post_init__`` rather than at the point of use. A malformed
    ``build_time`` discovered while rendering the four-hundredth event file would already
    have written three hundred and ninety-nine artifacts stamped with it.
    """

    build_time: str
    build_id: str
    code_version: str = "0.1.0"
    schema_version: str = SCHEMA_VERSION
    ruleset_version: str = "v1"
    data_status: str = "fixture"
    author_name: str = DEFAULT_AUTHOR_NAME
    author_email: str = DEFAULT_AUTHOR_EMAIL
    model: str | None = None
    prompt_version: str | None = None

    def __post_init__(self) -> None:
        validate_ts(self.build_time)
        validate_id(self.build_id, "bld")
        if self.data_status not in DATA_STATUSES:
            raise ValueError(
                f"data_status must be one of {DATA_STATUSES}, got {self.data_status!r}"
            )
        if self.schema_version != SCHEMA_VERSION:
            # The public contract is frozen at one version (guide §8.6). A context claiming
            # another would stamp records this build cannot actually produce.
            raise ValueError(
                f"schema_version is frozen at {SCHEMA_VERSION!r}, got {self.schema_version!r}"
            )

    @property
    def is_fixture(self) -> bool:
        """True when every artifact of this build must be labelled synthetic."""
        return self.data_status == "fixture"

    @property
    def update_id(self) -> str:
        """Identifier for this build's update manifest.

        Derived from ``build_id`` rather than generated: a build produces at most one
        manifest, so the two are the same event in two namespaces, and deriving it keeps
        entropy -- which is non-reproducible by definition -- out of the publisher
        (BUILD_PLAN 2.3). A reader seeing ``upd_`` and ``bld_`` sharing a ULID body can
        join a manifest to its build by eye.
        """
        return make_id("upd", self.build_id.split("_", 1)[1])

    @property
    def minute_stamp(self) -> str:
        """``build_time`` truncated to the minute, as the commit subject renders it.

        Truncated, never rounded: a commit must not claim to have happened after the
        instant it describes.
        """
        return parse_ts(self.build_time).strftime("%Y-%m-%dT%H:%MZ")

    @property
    def date(self) -> str:
        """``YYYY-MM-DD`` of the build time. Names the daily digest."""
        return self.build_time[:10]

    @property
    def month(self) -> str:
        """``YYYY-MM`` of the build time. Names the corrections partition."""
        return self.build_time[:7]

    @property
    def update_path(self) -> str:
        """Repository-relative path of this build's manifest (``guide §16.5``)."""
        moment = parse_ts(self.build_time)
        return (
            f"updates/{moment.year:04d}/{moment.month:02d}/{moment.day:02d}/"
            f"{moment.hour:02d}{moment.minute:02d}.jsonl"
        )

    def provenance(self, existing: Any = None) -> dict[str, Any]:
        """The provenance block to stamp on a record this build writes (ADR-0012).

        ``model`` and ``prompt_version`` are carried over from ``existing`` when the
        incoming record has them and this build does not. Attribution belongs to whatever
        produced the *content*; a deterministic republish of a model-extracted claim must
        not quietly drop the fact that a model touched it, and must not claim one did when
        none was involved.
        """
        block: dict[str, Any] = {
            "build_id": self.build_id,
            "code_version": self.code_version,
            "ruleset_version": self.ruleset_version,
            "schema_version": self.schema_version,
        }
        prior = existing if isinstance(existing, dict) else {}
        for key, override in (("model", self.model), ("prompt_version", self.prompt_version)):
            value = override if override is not None else prior.get(key)
            if value is not None:
                block[key] = value
        return block


def build_context(
    build_time: str,
    ulid: str,
    **kwargs: Any,
) -> BuildContext:
    """Construct a context from a bare ULID body rather than a full ``bld_`` identifier.

    Convenience for callers that mint the ULID separately (fixture harnesses pin theirs).
    """
    if not ULID_RE.match(ulid):
        raise ValueError(f"not a ULID: {ulid!r}")
    return BuildContext(build_time=build_time, build_id=make_id("bld", ulid), **kwargs)
