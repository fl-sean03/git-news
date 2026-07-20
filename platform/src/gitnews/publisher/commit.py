"""The commit message -- the smallest complete description of a batch.

::

    news: 2026-07-19T18:40Z +14 ~9 !2 -1

    build: bld_01K0A2Z6RMTH7N4J9W8G5A2M8X
    schema: 0.1.0
    events-added: 14
    events-modified: 9
    events-corrected: 1
    events-retracted: 1

The subject is the product's smallest interface. ``git log --oneline`` on this repository is
a readable history of the world, and it stays readable only if the four symbols mean exactly
what they say -- which is why ``metadata_only`` projects onto nothing at all (BUILD_PLAN 2.5).
A subject claiming material change where a slug was rewritten trains readers to stop trusting
the subject, and once that happens the rest of the ledger is just files.

Minute precision, because a five-minute publication cadence makes seconds noise, and because
``2026-07-19T18:40Z`` is the same string the manifest path ``updates/2026/07/19/1840.jsonl``
is built from -- one glance connects a commit to its manifest.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from gitnews.publisher.context import BuildContext
from gitnews.publisher.manifest import has_changes

__all__ = [
    "BODY_FIELDS",
    "SYMBOLS",
    "SYMBOL_ORDER",
    "body_counts",
    "commit_body",
    "commit_message",
    "commit_subject",
    "should_commit",
    "symbol_counts",
]

#: Symbol projection (BUILD_PLAN 2.5). Ten change types collapse onto four symbols plus
#: silence; ``metadata_only`` appears in no group deliberately.
SYMBOLS: Final[dict[str, tuple[str, ...]]] = {
    "+": ("added",),
    "~": ("modified", "confirmed", "superseded", "merged", "split", "rank_changed"),
    "!": ("corrected", "retracted"),
    "-": ("removed",),
}

#: Emission order in the subject, matching the README's ``+14 ~9 !2 -1``.
SYMBOL_ORDER: Final = ("+", "~", "!", "-")

#: The body's count lines (guide §16.4). ``events-modified`` is the whole ``~`` group, not
#: the ``modified`` array alone -- it is the body's expansion of the subject symbol, and the
#: README's webhook payload (line 543) uses the same four keys with the same meaning:
#: ``corrected: 1`` plus ``retracted: 1`` is the subject's ``!2``.
#:
#: There is no ``events-removed`` line. Guide §16.4 pins six body fields and this is not one
#: of them; ``-`` is visible in the subject and the manifest's ``removed`` array is
#: authoritative for the detail.
BODY_FIELDS: Final = (
    ("events-added", ("added",)),
    ("events-modified", SYMBOLS["~"]),
    ("events-corrected", ("corrected",)),
    ("events-retracted", ("retracted",)),
)


def _total(manifest: Mapping[str, Any], buckets: tuple[str, ...]) -> int:
    return sum(len(manifest.get(bucket, ())) for bucket in buckets)


def symbol_counts(manifest: Mapping[str, Any]) -> dict[str, int]:
    """The four projected counts, in subject order."""
    return {symbol: _total(manifest, SYMBOLS[symbol]) for symbol in SYMBOL_ORDER}


def body_counts(manifest: Mapping[str, Any]) -> dict[str, int]:
    """The four body count lines, in body order."""
    return {label: _total(manifest, buckets) for label, buckets in BODY_FIELDS}


def should_commit(manifest: Mapping[str, Any]) -> bool:
    """Whether this batch may be committed at all.

    A build that changed nothing must not produce a commit. Empty commits would make the
    history a record of how often the publisher ran rather than of what happened, and
    ``git diff HEAD@{1}..HEAD`` -- the consumer's primary interface (README line 129) --
    would routinely return nothing for a commit that claims to be an update.

    The test is on all eleven manifest buckets, not on the four symbol counts. A batch whose
    only change is ``metadata_only`` has zero in every symbol and still rewrote a file; it
    commits, under a subject with no symbols at all. That is the honest rendering: something
    was published, and none of it was material.
    """
    return has_changes(manifest)


def commit_subject(manifest: Mapping[str, Any], ctx: BuildContext) -> str:
    """``news: <YYYY-MM-DDTHH:MMZ> [+A] [~M] [!C] [-R]``.

    A symbol whose count is zero is omitted entirely rather than printed as ``+0``. The
    subject is scanned, not parsed; ``+14 ~9`` reads instantly while ``+14 ~9 !0 -0`` makes a
    reader check two numbers to learn nothing.
    """
    parts = [f"news: {ctx.minute_stamp}"]
    counts = symbol_counts(manifest)
    parts.extend(f"{symbol}{counts[symbol]}" for symbol in SYMBOL_ORDER if counts[symbol])
    return " ".join(parts)


def commit_body(manifest: Mapping[str, Any], ctx: BuildContext) -> str:
    """The six body lines (guide §16.4).

    Unlike the subject, zero counts are printed. The body is parsed by tooling far more often
    than it is read, and a field that vanishes at zero forces every parser to distinguish
    "none" from "not reported" -- the same argument that keeps all eleven manifest arrays
    present even when empty.
    """
    lines = [f"build: {ctx.build_id}", f"schema: {ctx.schema_version}"]
    lines.extend(f"{label}: {count}" for label, count in body_counts(manifest).items())
    return "\n".join(lines)


def commit_message(manifest: Mapping[str, Any], ctx: BuildContext) -> str:
    """Subject, blank line, body, trailing newline.

    Raises when the manifest is empty rather than returning a message nobody should use:
    the "do not commit" decision belongs to :func:`should_commit`, and silently formatting a
    message for a batch that must not be committed is how an empty commit gets made.
    """
    if not should_commit(manifest):
        raise ValueError(
            "refusing to format a commit message for a manifest with no changes; "
            "call should_commit() first"
        )
    return f"{commit_subject(manifest, ctx)}\n\n{commit_body(manifest, ctx)}\n"
