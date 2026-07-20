"""Human rendering: ``gitnews.cli.format``.

Human output is allowed to be rearranged, so these tests assert *properties* rather than
exact strings -- except where the property is the whole point. The fixture banner is asserted
hard: a public repository that prints synthetic news without saying so is the single failure
mode BUILD_PLAN 2.10 exists to prevent, and a rendering test is where that is cheapest to
catch.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from gitnews.cli import format as fmt
from gitnews.cli.repo import Change, Repository, summarize, symbol_counts

from .test_cli_support import (
    EVT_QUAKE,
    EVT_TRADE,
    bare_ledger,  # noqa: F401 -- imported so pytest sees the fixture
    events,
    ledger,  # noqa: F401
)


# -- the synthetic-data banner --------------------------------------------------------------


def test_fixture_data_always_announces_itself() -> None:
    text = fmt.banner("fixture")
    assert fmt.FIXTURE_MARKER in text
    assert "invented" in text
    assert "STATUS.md" in text


def test_live_data_carries_no_banner() -> None:
    """The banner has to mean something. Printing it over real news would train readers to
    skip it, which is the same failure as not printing it at all."""
    assert fmt.banner("live") == ""


def test_unknown_data_status_carries_no_banner() -> None:
    assert fmt.banner("unknown") == ""


@pytest.mark.parametrize(
    "render",
    ["render_latest", "render_diff", "render_search", "render_corrections", "render_sources"],
)
def test_every_list_renderer_surfaces_fixture_status(render: str) -> None:
    """Not one command remembering to add it -- a property of the renderer, so a command
    added later cannot forget."""
    payload = {
        "data_status": "fixture",
        "events": [],
        "changes": [],
        "updates": [],
        "results": [],
        "corrections": [],
        "publishers": [],
        "range": {},
        "symbols": {},
    }
    assert fmt.FIXTURE_MARKER in getattr(fmt, render)(payload)


def test_event_rendering_surfaces_fixture_status(ledger: Path) -> None:
    repo = Repository(ledger)
    text = fmt.render_event(repo.event(EVT_QUAKE), repo.event_file(EVT_QUAKE))
    assert fmt.FIXTURE_MARKER in text


# -- degrading without rich -----------------------------------------------------------------


def test_output_is_unstyled_when_stdout_is_not_a_terminal() -> None:
    """Redirected output must be byte-stable across machines, so colour is suppressed even
    where Rich is installed. Everything in this suite therefore compares plain text."""
    assert fmt.styled() is False


def test_styling_is_off_when_rich_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fmt, "HAS_RICH", False)
    assert fmt.styled() is False


def test_no_color_is_honoured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    assert fmt.styled() is False


def test_rendering_works_with_rich_uninstalled(
    monkeypatch: pytest.MonkeyPatch, ledger: Path
) -> None:
    """The CLI must be usable from a wheel installed without extras."""
    monkeypatch.setattr(fmt, "HAS_RICH", False)
    monkeypatch.setattr(fmt, "_RichConsole", None)
    monkeypatch.setattr(fmt, "_rich_escape", None)
    repo = Repository(ledger)
    text = fmt.render_event(repo.event(EVT_QUAKE), repo.event_file(EVT_QUAKE))
    assert "Kestrel Islands" in text


def test_markup_characters_in_content_are_never_interpreted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A headline containing ``[UPDATED]`` must survive.

    Rich parses square brackets as markup, so free text is escaped on the way into a styled
    line. With styling off -- as in every redirected run -- it must pass through untouched.
    """
    record = dict(events()[0])
    record["headline"] = "Kestrel [URGENT] advisory withdrawn"
    text = fmt.render_event(record, "events/x.json")
    assert "[URGENT]" in text


# -- content --------------------------------------------------------------------------------


def test_scores_print_the_way_the_ledger_prints_them(ledger: Path) -> None:
    """Three decimals, trailing zeros stripped -- so a number read here and the same number
    read in ``latest.md`` are the same string (DATA_MODEL §19)."""
    repo = Repository(ledger)
    text = fmt.render_event(repo.event(EVT_TRADE), repo.event_file(EVT_TRADE))
    assert "importance 0.454" in text
    assert "confidence 0.934" in text


def test_the_diff_legend_explains_the_commit_symbols() -> None:
    """A consumer meeting ``+14 ~9 !2 -1`` in ``git log`` for the first time should be able
    to learn it here."""
    changes = [Change(EVT_QUAKE, "added", "upd_x", "2026-07-19T15:10:00Z")]
    text = fmt.render_diff(
        {
            "data_status": "live",
            "changes": [
                {
                    "change_type": "added",
                    "event_id": EVT_QUAKE,
                    "published_at": "2026-07-19T15:10:00Z",
                    "symbol": "+",
                }
            ],
            "updates": [],
            "range": {"from": "a", "to": "b"},
            "symbols": symbol_counts(changes),
        }
    )
    assert "+ added" in text
    assert "! corrected/retracted" in text
    assert "- left window" in text


def test_filters_are_echoed_without_python_repr() -> None:
    """A reader never typed a bracket, so they should not have to read one."""
    text = fmt.render_latest(
        {
            "data_status": "live",
            "events": [],
            "filters": {"topic": ["business", "politics"], "limit": None, "status": []},
        }
    )
    assert "topic=business+politics" in text
    assert "[" not in text


def test_an_empty_result_says_so_rather_than_printing_nothing(ledger: Path) -> None:
    text = fmt.render_latest({"data_status": "live", "events": []})
    assert "no events match" in text


def test_evidence_tally_separates_contradictions() -> None:
    """A claim with four sources one of which disagrees is a different object from one with
    three that agree, and the README promises that distinction is visible (line 401)."""
    evidence = [
        {"stance": "supports"},
        {"stance": "supports"},
        {"stance": "contradicts"},
    ]
    assert fmt._evidence_tally(evidence) == "2 supporting, 1 contradicting"
    assert fmt._evidence_tally([{"stance": "supports"}]) == "1 supporting"


# -- output plumbing --------------------------------------------------------------------------


def test_json_output_is_canonical_and_parseable(capsys: pytest.CaptureFixture[str]) -> None:
    fmt.emit_json({"b": 2, "a": 1})
    captured = capsys.readouterr().out
    assert json.loads(captured) == {"a": 1, "b": 2}
    assert captured.index('"a"') < captured.index('"b"')  # sorted keys


def test_errors_go_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    """So a failure never contaminates output a caller is piping into jq."""
    fmt.error("something went wrong")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "gitnews: something went wrong" in captured.err


def test_styled_survives_a_stream_with_no_isatty(monkeypatch: pytest.MonkeyPatch) -> None:
    class Odd(io.StringIO):
        def isatty(self) -> bool:
            raise ValueError("closed")

    monkeypatch.setattr("sys.stdout", Odd())
    assert fmt.styled() is False
