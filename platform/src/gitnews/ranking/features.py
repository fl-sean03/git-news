"""The eleven ranking features, extracted deterministically from an event.

Dev guide §14.3 step 1 requires extraction to be deterministic. That rules out asking a model
"how important is this", and it rules out anything that reads a clock or a network. What is left
is the event's own structure: which topics it carries, what kinds of entity it names, how many
distinct places it touches, what kinds of claim were extracted from it, what kinds of source
document support it, how many revisions it has been through, and how long it has been moving.

Two paths into every feature, in this order:

1. **An explicit hint.** ``event["ranking_hints"]`` caches the vector the event was scored on
   (DATA_MODEL §5.3). When a hint is present it wins outright -- a stored measurement is always
   better than a structural guess, and honouring it is what lets ``explain-rank`` reconstruct a
   published score from the event file alone.
2. **Structural derivation.** Documented per function below, because these derivations are
   published in ``docs/RANKING.md`` and have to be defensible one at a time. They are estimates of
   consequence, not measurements, and are deliberately coarse: a derivation with more precision
   than its inputs justify invites arguments about the third decimal of a guess.

``ranking_hints`` is partial by design. A hint that is absent falls through to derivation rather
than to zero, because a guessed zero is indistinguishable from a measured zero and would silently
depress importance (RANKING.md §3).

Every table in this module is a pinned constant over a closed enum. An unrecognised topic, claim
type or status contributes 0.0 rather than raising: enum conformance is the publication gate's job
(``gitnews.schemas.validate_or_raise``), and a ranking module that crashed on off-contract input
would turn a validation failure into an unrelated stack trace.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from gitnews.core import clamp, hours_between, stable_unique

__all__ = [
    "FEATURE_NAMES",
    "affected_population",
    "duplication_ratio",
    "economic_consequence",
    "escalation_potential",
    "extract",
    "geographic_scope",
    "institutional_consequence",
    "irreversibility",
    "novelty",
    "persistence",
    "policy_significance",
    "scientific_significance",
    "security_consequence",
]

Event = Mapping[str, Any]

#: The eleven features, in the sorted order used by every published weights and components object.
#: Sorted rather than "importance order" so the tuple matches canonical JSON key order and a
#: reviewer can diff it against the schema's ``required`` list line for line.
FEATURE_NAMES: Final[tuple[str, ...]] = (
    "affected_population",
    "economic_consequence",
    "escalation_potential",
    "geographic_scope",
    "institutional_consequence",
    "irreversibility",
    "novelty",
    "persistence",
    "policy_significance",
    "scientific_significance",
    "security_consequence",
)


# --------------------------------------------------------------------------------------
# Structural readers
#
# Each returns a plain value from the event with no side effects. They exist separately from
# the features so that a derivation reads as a sentence about structure rather than as a chain
# of dictionary lookups, and so the "never iterate a set" rule has exactly one place to be
# enforced (stable_unique, below).
# --------------------------------------------------------------------------------------


def _hint(event: Event, name: str) -> float | None:
    """The cached feature value, or None when the extractor did not determine one."""
    hints = event.get("ranking_hints") or {}
    value = hints.get(name)
    if value is None:
        return None
    return clamp(float(value))


def _saturate(count: float, half: float) -> float:
    """``count / (count + half)`` -- 0 at zero, 0.5 at ``half``, asymptotic to 1.

    A hyperbolic ramp rather than a threshold ladder: counts have no natural ceiling, and any
    fixed cap would make the difference between 20 and 200 sources invisible while making the
    difference at the cap discontinuous. Nothing in a ranking should move in steps.
    """
    if count <= 0:
        return 0.0
    return count / (count + half)


def _topics(event: Event) -> tuple[str, ...]:
    return tuple(sorted(str(t) for t in event.get("topics") or ()))


def _salience(event: Event, table: Mapping[str, float]) -> float:
    """The strongest topic signal on this event under ``table``.

    Maximum rather than mean: an event tagged ``science`` and ``politics`` is as economically
    consequential as its economic aspect makes it, and averaging in the inert tag would dilute a
    real signal in proportion to how many topics the event happens to carry.
    """
    return max((table.get(topic, 0.0) for topic in _topics(event)), default=0.0)


def _countries(event: Event) -> tuple[str, ...]:
    """Distinct alpha-2 country codes among ``locations[]``.

    ``locations[]`` mixes country codes (``XA``) and subdivision codes (``XA-01``); the country
    is the first two characters of either (ADR-0004).
    """
    return tuple(stable_unique([str(loc)[:2] for loc in event.get("locations") or ()]))


def _has_subdivision(event: Event) -> bool:
    return any("-" in str(loc) for loc in event.get("locations") or ())


def _entity_type_count(event: Event, *types: str) -> int:
    wanted = tuple(types)
    return sum(1 for e in event.get("entities") or () if str(e.get("type")) in wanted)


def _claim_types(event: Event) -> tuple[str, ...]:
    return tuple(
        sorted(stable_unique([str(c.get("claim_type")) for c in event.get("claims") or ()]))
    )


def _claim_signal(event: Event, table: Mapping[str, float]) -> float:
    """The strongest claim-type signal, by the same argument as :func:`_salience`."""
    return max((table.get(claim_type, 0.0) for claim_type in _claim_types(event)), default=0.0)


def _source_types(event: Event) -> tuple[str, ...]:
    return tuple(
        sorted(stable_unique([str(s.get("source_type")) for s in event.get("sources") or ()]))
    )


def _has_source_type(event: Event, source_type: str) -> bool:
    return source_type in _source_types(event)


def _version(event: Event) -> int:
    try:
        return max(1, int(event.get("version", 1)))
    except (TypeError, ValueError):
        return 1


def _span_hours(event: Event) -> float:
    """Hours from ``first_seen`` to ``last_updated``: how long this event has been moving.

    Clamped at zero. A negative span means the record is inconsistent, and a negative age must
    not be allowed to inflate novelty above what a brand-new event scores.
    """
    first_seen = event.get("first_seen")
    last_updated = event.get("last_updated")
    if not first_seen or not last_updated:
        return 0.0
    return max(0.0, hours_between(str(first_seen), str(last_updated)))


def _status(event: Event) -> str:
    return str(event.get("status") or "")


def _confidence(event: Event) -> float:
    try:
        return clamp(float(event.get("confidence", 0.0)))
    except (TypeError, ValueError):
        return 0.0


# --------------------------------------------------------------------------------------
# Pinned signal tables
# --------------------------------------------------------------------------------------

_POPULATION_SALIENCE: Final[Mapping[str, float]] = {
    "health": 1.0,
    "climate": 0.9,
    "world": 0.8,
    "security": 0.7,
    "politics": 0.6,
    "business": 0.5,
    "technology": 0.4,
    "science": 0.3,
}

_ECONOMIC_SALIENCE: Final[Mapping[str, float]] = {
    "business": 1.0,
    "technology": 0.7,
    "politics": 0.5,
    "climate": 0.5,
    "world": 0.4,
    "security": 0.4,
    "health": 0.3,
    "science": 0.2,
}

_INSTITUTIONAL_SALIENCE: Final[Mapping[str, float]] = {
    "politics": 1.0,
    "security": 0.7,
    "world": 0.6,
    "business": 0.5,
    "health": 0.4,
    "climate": 0.4,
    "technology": 0.3,
    "science": 0.2,
}

_POLICY_SALIENCE: Final[Mapping[str, float]] = {
    "politics": 0.9,
    "climate": 0.6,
    "security": 0.6,
    "health": 0.6,
    "business": 0.5,
    "technology": 0.4,
    "world": 0.4,
    "science": 0.2,
}

_SCIENTIFIC_SALIENCE: Final[Mapping[str, float]] = {
    "science": 1.0,
    "technology": 0.75,
    "health": 0.6,
    "climate": 0.55,
    "world": 0.15,
    "business": 0.15,
    "politics": 0.1,
    "security": 0.1,
}

_SECURITY_SALIENCE: Final[Mapping[str, float]] = {
    "security": 1.0,
    "world": 0.6,
    "politics": 0.4,
    "technology": 0.3,
    "health": 0.3,
    "climate": 0.25,
    "business": 0.15,
    "science": 0.1,
}

_IRREVERSIBILITY_SALIENCE: Final[Mapping[str, float]] = {
    "climate": 0.8,
    "security": 0.6,
    "world": 0.5,
    "health": 0.5,
    "science": 0.4,
    "technology": 0.3,
    "business": 0.3,
    "politics": 0.3,
}

_ESCALATION_SALIENCE: Final[Mapping[str, float]] = {
    "security": 1.0,
    "world": 0.7,
    "politics": 0.55,
    "climate": 0.5,
    "health": 0.5,
    "business": 0.4,
    "technology": 0.3,
    "science": 0.2,
}

_PERSISTENCE_SALIENCE: Final[Mapping[str, float]] = {
    "climate": 0.9,
    "science": 0.7,
    "politics": 0.6,
    "world": 0.5,
    "health": 0.5,
    "security": 0.5,
    "business": 0.45,
    "technology": 0.4,
}

_ECONOMIC_CLAIM: Final[Mapping[str, float]] = {
    "financial_result": 1.0,
    "quantity": 0.6,
    "policy_change": 0.55,
    "organizational_action": 0.5,
    "legal_status": 0.4,
    "causation": 0.3,
    "occurrence": 0.25,
    "location": 0.15,
    "date": 0.1,
    "attribution": 0.1,
}

_INSTITUTIONAL_CLAIM: Final[Mapping[str, float]] = {
    "legal_status": 1.0,
    "organizational_action": 0.9,
    "policy_change": 0.8,
    "attribution": 0.4,
    "financial_result": 0.3,
    "causation": 0.25,
    "occurrence": 0.2,
    "quantity": 0.15,
    "location": 0.1,
    "date": 0.1,
}

_POLICY_CLAIM: Final[Mapping[str, float]] = {
    "policy_change": 1.0,
    "legal_status": 0.85,
    "organizational_action": 0.45,
    "date": 0.25,
    "quantity": 0.15,
    "attribution": 0.15,
    "financial_result": 0.15,
    "occurrence": 0.1,
    "causation": 0.1,
    "location": 0.1,
}

_SCIENTIFIC_CLAIM: Final[Mapping[str, float]] = {
    "causation": 0.9,
    "quantity": 0.55,
    "occurrence": 0.3,
    "location": 0.2,
    "date": 0.15,
    "legal_status": 0.1,
    "policy_change": 0.1,
    "attribution": 0.1,
    "financial_result": 0.1,
    "organizational_action": 0.1,
}

_SECURITY_CLAIM: Final[Mapping[str, float]] = {
    "occurrence": 0.7,
    "quantity": 0.65,
    "causation": 0.45,
    "location": 0.45,
    "legal_status": 0.35,
    "organizational_action": 0.3,
    "policy_change": 0.3,
    "attribution": 0.2,
    "date": 0.15,
    "financial_result": 0.15,
}

_IRREVERSIBILITY_CLAIM: Final[Mapping[str, float]] = {
    "occurrence": 0.8,
    "legal_status": 0.7,
    "causation": 0.6,
    "financial_result": 0.5,
    "organizational_action": 0.5,
    "policy_change": 0.4,
    "location": 0.3,
    "quantity": 0.3,
    "attribution": 0.2,
    "date": 0.2,
}

_ESCALATION_STATUS: Final[Mapping[str, float]] = {
    "developing": 1.0,
    "disputed": 0.8,
    "signal": 0.7,
    "confirmed": 0.4,
    "resolved": 0.05,
    "retracted": 0.0,
    "dismissed": 0.0,
}

_IRREVERSIBILITY_STATUS: Final[Mapping[str, float]] = {
    "resolved": 0.9,
    "confirmed": 0.7,
    "disputed": 0.4,
    "developing": 0.35,
    "signal": 0.2,
    "retracted": 0.0,
    "dismissed": 0.0,
}


# --------------------------------------------------------------------------------------
# The eleven features
# --------------------------------------------------------------------------------------


def affected_population(event: Event) -> float:
    """How many people experience a direct effect. 0 = nobody outside the participants.

    Derivation: no population dataset is available offline, and inventing one would make the
    number look measured when it is inferred. Two structural proxies instead, blended 0.55/0.45:

    - **topic salience** -- how population-facing the event's topics are. ``health`` and
      ``climate`` reach everyone in a jurisdiction by construction; ``science`` reaches a field.
    - **geographic reach** -- distinct countries in ``locations[]``, saturating at 3 (one country
      scores 0.25, three score 0.5). Countries are a coarse population proxy, but they are the
      only population-bearing structure the event actually carries.

    Weighted toward topic because a single-country health measure affects more people than a
    three-country trade footnote, and reach alone cannot see that.
    """
    hinted = _hint(event, "affected_population")
    if hinted is not None:
        return hinted
    reach = _saturate(len(_countries(event)), 3)
    return clamp(0.55 * _salience(event, _POPULATION_SALIENCE) + 0.45 * reach)


def geographic_scope(event: Event) -> float:
    """Spatial reach. 0 = one locality, 1 = global.

    Derivation: distinct country count, saturating at 4 -- one country 0.2, four 0.5, twelve 0.75.
    An event that names a subdivision (``XA-01``) inside a single country is halved, because a
    provincial event is narrower than its country and the code list is the only place that
    distinction is recorded.

    No locations at all yields 0.0. That is not a claim the event is worldwide; it is the honest
    reading of an event whose geography was never determined, and ``geographic_scope`` carries
    only 0.09 of the global profile precisely because it is this easy to under-determine.
    """
    hinted = _hint(event, "geographic_scope")
    if hinted is not None:
        return hinted
    countries = len(_countries(event))
    if countries == 0:
        return 0.0
    scope = _saturate(countries, 4)
    if countries == 1 and _has_subdivision(event):
        scope *= 0.5
    return clamp(scope)


def economic_consequence(event: Event) -> float:
    """Magnitude of economic effect. 0 = no measurable effect.

    Derivation, blended 0.45 topic / 0.30 claim / 0.25 entity:

    - **topic salience** -- ``business`` is economic by definition, ``technology`` usually so.
    - **claim signal** -- a ``financial_result`` claim is a measured economic outcome; a
      ``quantity`` or ``policy_change`` claim is frequently one; a ``date`` claim is not.
    - **commercial entities** -- organizations and products named, saturating at 3. Money moves
      through firms, and the entity list is where firms appear.

    Claim type outranks entity count deliberately: an event can name ten companies and assert
    nothing economic about any of them.
    """
    hinted = _hint(event, "economic_consequence")
    if hinted is not None:
        return hinted
    commercial = _saturate(_entity_type_count(event, "organization", "product"), 3)
    return clamp(
        0.45 * _salience(event, _ECONOMIC_SALIENCE)
        + 0.30 * _claim_signal(event, _ECONOMIC_CLAIM)
        + 0.25 * commercial
    )


def institutional_consequence(event: Event) -> float:
    """Effect on the functioning or authority of institutions. 1 = powers or leadership change.

    Derivation, blended 0.40 topic / 0.40 claim / 0.20 entity:

    - **topic salience** -- ``politics`` is about institutional power; ``science`` rarely is.
    - **claim signal** -- ``legal_status`` and ``organizational_action`` claims *are* institutional
      change; ``policy_change`` is close behind; ``attribution`` matters only because who said a
      thing is sometimes the institutional fact.
    - **institutional entities** -- organizations and countries named, saturating at 3.

    Topic and claim carry equal weight here, unlike in :func:`economic_consequence`, because a
    ``legal_status`` claim is institutional regardless of what the event is tagged.
    """
    hinted = _hint(event, "institutional_consequence")
    if hinted is not None:
        return hinted
    institutions = _saturate(_entity_type_count(event, "organization", "country"), 3)
    return clamp(
        0.40 * _salience(event, _INSTITUTIONAL_SALIENCE)
        + 0.40 * _claim_signal(event, _INSTITUTIONAL_CLAIM)
        + 0.20 * institutions
    )


def policy_significance(event: Event) -> float:
    """Whether binding rules change. 1 = binding rules change for a large jurisdiction.

    Derivation, blended 0.50 claim / 0.30 topic / 0.20 official-source presence:

    - **claim signal dominates** -- this is the one feature with a claim type named after it.
      A ``policy_change`` claim is the fact itself; ``legal_status`` is nearly always one.
      Everything else is at most circumstantial.
    - **topic salience** -- ``politics`` and the regulated domains.
    - **an ``official_primary`` source** -- rules change in documents issued by the body that
      binds them. A gazette or filing in ``sources[]`` is direct structural evidence that
      something binding exists to point at; secondary reporting about a rule is not.
    """
    hinted = _hint(event, "policy_significance")
    if hinted is not None:
        return hinted
    official = 1.0 if _has_source_type(event, "official_primary") else 0.0
    return clamp(
        0.50 * _claim_signal(event, _POLICY_CLAIM)
        + 0.30 * _salience(event, _POLICY_SALIENCE)
        + 0.20 * official
    )


def scientific_significance(event: Event) -> float:
    """Advance in knowledge or technical capability. 1 = a result that changes a field.

    Derivation, blended 0.55 topic / 0.25 claim / 0.20 source:

    - **topic salience dominates** -- scientific significance is very nearly a statement about
      subject matter, and the topic vocabulary is where subject matter lives.
    - **claim signal** -- ``causation`` claims are what results are made of; ``quantity`` claims
      are measurements. Institutional and financial claims carry no scientific content.
    - **source signal** -- an ``expert_analysis`` or ``direct_evidence`` document in ``sources[]``
      is the structural mark of a technical record rather than a report about one.
    """
    hinted = _hint(event, "scientific_significance")
    if hinted is not None:
        return hinted
    technical = max(
        1.0 if _has_source_type(event, "expert_analysis") else 0.0,
        0.8 if _has_source_type(event, "direct_evidence") else 0.0,
    )
    return clamp(
        0.55 * _salience(event, _SCIENTIFIC_SALIENCE)
        + 0.25 * _claim_signal(event, _SCIENTIFIC_CLAIM)
        + 0.20 * technical
    )


def security_consequence(event: Event) -> float:
    """Effect on physical, national, or systemic security. 1 = direct large-scale threat.

    Derivation, blended 0.60 topic / 0.20 claim / 0.20 reach:

    - **topic salience dominates** -- ``security`` and ``world`` are where this lives, and unlike
      policy significance there is no claim type that names it.
    - **claim signal** -- ``occurrence`` and ``quantity`` claims are the shape casualty and
      capability facts take.
    - **geographic reach** -- distinct countries saturating at 3. Security consequence scales with
      how many jurisdictions are exposed, which is the one part of it the record can count.
    """
    hinted = _hint(event, "security_consequence")
    if hinted is not None:
        return hinted
    reach = _saturate(len(_countries(event)), 3)
    return clamp(
        0.60 * _salience(event, _SECURITY_SALIENCE)
        + 0.20 * _claim_signal(event, _SECURITY_CLAIM)
        + 0.20 * reach
    )


def irreversibility(event: Event) -> float:
    """How hard the change is to undo. 0 = trivially reversible, 1 = permanent.

    Derivation, blended 0.45 claim / 0.35 topic / 0.20 status:

    - **claim signal** -- an ``occurrence`` cannot un-happen; a ``legal_status`` change is hard to
      unwind; a ``policy_change`` is a rule, and rules are repealed, so it scores lower than the
      physical facts even though it scores highest for policy significance.
    - **topic salience** -- ``climate`` events are physical and cumulative; ``politics`` is the
      domain that most routinely reverses itself.
    - **status** -- ``resolved`` means the development has settled, which is as close to
      irreversible as the lifecycle gets; ``signal`` and ``developing`` mean nothing has settled
      yet. Terminal ``retracted``/``dismissed`` score 0: a withdrawn record describes no change
      at all, let alone a permanent one.
    """
    hinted = _hint(event, "irreversibility")
    if hinted is not None:
        return hinted
    return clamp(
        0.45 * _claim_signal(event, _IRREVERSIBILITY_CLAIM)
        + 0.35 * _salience(event, _IRREVERSIBILITY_SALIENCE)
        + 0.20 * _IRREVERSIBILITY_STATUS.get(_status(event), 0.0)
    )


def escalation_potential(event: Event) -> float:
    """Probability of significantly larger consequences following. 0 = self-contained.

    Derivation, blended 0.55 status / 0.45 topic:

    - **status dominates** -- this is the one feature the lifecycle measures directly. A
      ``developing`` event is by definition one whose material facts are still unsettled, which is
      exactly the condition under which it can still get much worse. ``resolved`` scores 0.05, not
      0, because resolutions occasionally reopen.
    - **topic salience** -- ``security`` and ``world`` events escalate; ``science`` rarely does.

    No claim-type term: claim types describe what has been asserted, and escalation is a statement
    about what has not been asserted yet.
    """
    hinted = _hint(event, "escalation_potential")
    if hinted is not None:
        return hinted
    return clamp(
        0.55 * _ESCALATION_STATUS.get(_status(event), 0.0)
        + 0.45 * _salience(event, _ESCALATION_SALIENCE)
    )


def novelty(event: Event) -> float:
    """New information rather than continuation. 0 = routine continuation, 1 = unprecedented.

    Derivation, blended 0.55 version / 0.45 elapsed span:

    - **version** -- ``1 / (1 + 0.35 * (version - 1))``. Version 1 is by construction the first
      time this development entered the ledger, so it scores 1.0. Each subsequent revision is
      another increment on a story already told. Hyperbolic rather than exponential so a
      long-running event decays toward a floor instead of vanishing.
    - **elapsed span** -- ``2^(-span_hours / 72)``, where span is ``first_seen`` to
      ``last_updated``. A three-day half-life.

    Both terms measure "how long has this been going", by different clocks, and they disagree
    usefully: seven revisions in an hour is a fast-moving new story, while one revision after four
    days is an old one. Neither reads the wall clock -- both are differences between two
    timestamps the event already carries, which is what keeps this feature time-INDEPENDENT and
    therefore admissible in ``importance`` (ADR-0006).

    :func:`persistence` inverts these same two signals, deliberately. The profiles weight them
    separately because "this is new" and "this will still matter" are different questions with the
    same inputs.
    """
    hinted = _hint(event, "novelty")
    if hinted is not None:
        return hinted
    revisions = 1.0 / (1.0 + 0.35 * (_version(event) - 1))
    elapsed = 2.0 ** (-_span_hours(event) / 72.0)
    return clamp(0.55 * revisions + 0.45 * elapsed)


def persistence(event: Event) -> float:
    """Expected duration of relevance. 0 = irrelevant within a day, 1 = consequential for years.

    Derivation, blended 0.40 span / 0.35 topic / 0.25 revisions:

    - **elapsed span** -- ``first_seen`` to ``last_updated``, saturating at 72 hours. Survival is
      the only evidence of durability the ledger actually holds: a story still moving on day three
      has demonstrated it, and one that appeared an hour ago has not yet.
    - **topic salience** -- ``climate`` and ``science`` operate on multi-year horizons by nature;
      ``technology`` news is mostly superseded within the year.
    - **revision count** -- ``version - 1``, saturating at 4. Repeated material change is
      independent evidence that the development is still consequential.

    A brand-new event therefore scores low here and high in :func:`novelty`, which is correct:
    persistence is a claim about a track record, and a new event has none. The global profile
    weights persistence lowest of the eleven (0.05) for exactly this reason -- it is the feature
    most confounded with age.
    """
    hinted = _hint(event, "persistence")
    if hinted is not None:
        return hinted
    duration = _saturate(_span_hours(event), 72)
    revisions = _saturate(_version(event) - 1, 4)
    return clamp(
        0.40 * duration + 0.35 * _salience(event, _PERSISTENCE_SALIENCE) + 0.25 * revisions
    )


# --------------------------------------------------------------------------------------
# Duplication ratio -- a penalty input, not a feature
# --------------------------------------------------------------------------------------


def duplication_ratio(event: Event) -> float:
    """Fraction of an event's sources that are near-duplicates of another in the same set.

    Not one of the eleven: it enters ``importance`` as a penalty rather than as a weighted
    feature, because syndication inflates the *apparent* weight of coverage rather than changing
    what happened (RANKING.md §5).

    RANKING.md defines this over ``normalized_text_hash``. That field lives on ``SourceDocument``,
    in the private store -- the ``EmbeddedSource`` view published in an event carries only
    ``content_hash``, which differs between two syndicated copies that differ by a byte. So the
    structural fallback here counts collapsed ``independence_group`` values instead:
    ``(sources - distinct groups) / sources``. Independence groups are assigned partly *by*
    near-duplicate text detection upstream, so this approximates the published definition from the
    fields an event actually carries, and it never over-counts: two documents in one group are one
    confirmation whether or not their text matched.

    When the extractor measured the real ratio it is cached in ``ranking_hints`` and wins.
    """
    hinted = _hint(event, "duplication_ratio")
    if hinted is not None:
        return hinted
    sources = list(event.get("sources") or ())
    total = len(sources)
    if total <= 1:
        return 0.0
    groups = stable_unique([str(s.get("independence_group", s.get("id", ""))) for s in sources])
    return clamp((total - len(groups)) / total)


#: Feature name -> extractor. Ordered by :data:`FEATURE_NAMES` so that iteration order is the
#: published order rather than definition order.
_EXTRACTORS: Final[Mapping[str, Any]] = {
    "affected_population": affected_population,
    "economic_consequence": economic_consequence,
    "escalation_potential": escalation_potential,
    "geographic_scope": geographic_scope,
    "institutional_consequence": institutional_consequence,
    "irreversibility": irreversibility,
    "novelty": novelty,
    "persistence": persistence,
    "policy_significance": policy_significance,
    "scientific_significance": scientific_significance,
    "security_consequence": security_consequence,
}


def extract(event: Event) -> dict[str, float]:
    """The full eleven-feature vector, in :data:`FEATURE_NAMES` order.

    Returned as a plain dict rather than a dataclass because it is written straight into
    ``ranking_hints`` and into a ranking entry's ``weights`` companion, both of which are JSON
    objects. Building it in declared order means canonical JSON has nothing left to reorder.
    """
    return {name: _EXTRACTORS[name](event) for name in FEATURE_NAMES}
