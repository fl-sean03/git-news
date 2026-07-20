"""The composition layer: store state in, a published Git ledger out.

Three shipped packages have to meet before a ledger exists, and none of them may reach for
another. :class:`~gitnews.store.fixture_store.FixtureStore` speaks ``list_events()`` while
:class:`~gitnews.publisher.build.PublicationSource` wants ``events()``.
:class:`~gitnews.publisher.render.RankingPlan` has to be filled from :mod:`gitnews.ranking`,
because the publisher deliberately refuses to compute weights itself (``render.py``,
``RankingPlan`` docstring) and :mod:`gitnews.publisher` may not import
:mod:`gitnews.ranking` (``ranking/score.py``, ``RANK_CHANGE_THRESHOLD``). Something above
all three has to do the joining, and this is it.

**Why this is a package of its own and not ``publisher/ledger.py``.** The dependency runs
one way: ``store`` and ``ranking`` know nothing of ``publisher``, and ``publisher`` knows
nothing of ``ranking``. A join placed inside ``gitnews.publisher`` would make the publisher
package depend on the ranker and invert that rule for the sake of a filename. This module
sits above all three and imports downward only.

**Why it is here at all, rather than in the test suite.** It used to live in
``tests/integration/ledger.py``: profile membership and per-profile importance re-derivation
-- product decisions, both -- were defined in test glue, so the golden bytes partly asserted
the behaviour of the harness, and the publication prototype could not be run by anything but
pytest. ``platform/scripts/publish_fixtures.py`` now runs it from a command line and the
harness imports it.

**What is deliberately *not* here: a ``gitnews publish`` command.** The CLI is a read-only
consumer of a published repository (guide §35.8). A CLI able to reach the store would make
every reconstruction test circular -- the consumer and the publisher would share a process
and a database, and "the consumer can rebuild the truth from the diff alone" would no longer
be a claim about the diff. Publication is a script; consumption is the CLI; they meet only
through committed bytes.

Everything here is a pure function of ``(store, build_time, build_id)``. No wall clock, no
entropy, no network (BUILD_PLAN 2.3).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gitnews.publisher import (
    ACTIVE_WINDOW,
    ActiveWindow,
    BuildContext,
    PublicationResult,
    RankingPlan,
    publish,
    select_active,
)
from gitnews.ranking import PROFILE_NAMES, explain, select_for_profile, weights_for

__all__ = ["StoreSource", "publish_state", "ranking_plans"]


@dataclass(frozen=True, slots=True)
class StoreSource:
    """Adapter from :class:`~gitnews.store.base.StoreProtocol` to ``PublicationSource``.

    The two protocols describe the same three collections under different names
    (``list_events`` vs ``events``). Rather than teach either side about the other, the seam
    is one adapter -- which is also the honest record of the fact that the two shipped
    protocols do not plug together without one.
    """

    store: Any

    def events(self) -> Sequence[Mapping[str, Any]]:
        return self.store.list_events()

    def corrections(self) -> Sequence[Mapping[str, Any]]:
        return self.store.list_corrections()

    def publishers(self) -> Sequence[Mapping[str, Any]]:
        return self.store.list_publishers()


def ranking_plans(
    events: Iterable[Mapping[str, Any]],
    profiles: Sequence[str] = PROFILE_NAMES,
) -> dict[str, RankingPlan]:
    """A :class:`RankingPlan` per profile, computed by :mod:`gitnews.ranking`.

    Four things per plan, and each exists because the publisher cannot derive it:

    - ``weights`` -- the published methodology (``docs/RANKING.md`` §8).
    - ``components`` -- the thirteen-row breakdown, from :func:`gitnews.ranking.explain`.
    - ``event_ids`` -- membership. ``select_for_profile`` drops ``retracted`` and
      ``dismissed`` events and filters topic profiles by tag; without this the publisher
      would rank every active event into every profile, and a withdrawn story would sit in a
      feed whose whole purpose is what currently matters.
    - ``importances`` -- importance *under this profile's weights*. The event file stores one
      importance computed under ``global``; there are nine weightings, so a topic ranking
      that copied the stored number would publish components and weights that do not multiply
      out to the score printed beside them, which ``ranking.schema.json`` says a consumer can
      check.

    ``events`` is materialized once. It is consumed nine times -- once per profile -- and a
    caller handing in a generator would have every profile after the first rank an empty
    window, which is a silently-wrong ledger rather than an error.
    """
    window = list(events)
    plans: dict[str, RankingPlan] = {}
    for profile in profiles:
        selected = select_for_profile(window, profile)
        explanations = {str(e["id"]): explain(e, profile) for e in selected}
        plans[profile] = RankingPlan(
            weights=weights_for(profile),
            components={k: v.components() for k, v in explanations.items()},
            event_ids=tuple(sorted(explanations)),
            importances={k: v.importance for k, v in explanations.items()},
        )
    return plans


def publish_state(
    store: Any,
    repo: Path,
    *,
    build_time: str,
    build_id: str,
    window: ActiveWindow = ACTIVE_WINDOW,
    profiles: Sequence[str] = PROFILE_NAMES,
    **context_overrides: Any,
) -> PublicationResult:
    """Publish one store state into ``repo``. The canonical build.

    Ranking plans are computed from the *active window* rather than from the whole store,
    because that is the set the publisher will render, and a plan keyed on events the
    publisher never sees would silently contribute nothing while looking complete.
    """
    ctx = BuildContext(build_time=build_time, build_id=build_id, **context_overrides)
    active = select_active(store.list_events(), ctx, window)
    return publish(
        StoreSource(store),
        repo,
        ctx,
        ranking_plans=ranking_plans(active, profiles),
        window=window,
    )
