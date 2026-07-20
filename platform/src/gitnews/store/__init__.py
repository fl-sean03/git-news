"""The event store and the seam that hides which one is in use.

:class:`~gitnews.store.base.StoreProtocol` is the read API the publisher depends on;
:class:`~gitnews.store.fixture_store.FixtureStore` is the JSON-backed implementation this
build runs on. Guide §6.1 puts PostgreSQL behind the same Protocol in production, and guide
§2.2 is why the seam exists at all: Git is the publication layer, not the database.
"""

from __future__ import annotations

from gitnews.store.base import (
    CorrectionRecord,
    EventRecord,
    PublisherRecord,
    RecordNotFound,
    SourceDocumentRecord,
    StoreError,
    StoreProtocol,
)
from gitnews.store.fixture_store import FixtureIntegrityError, FixtureStore
from gitnews.store.scenario import SCENARIO_NAMES, ScenarioStep, ScenarioTimeline

__all__ = [
    "SCENARIO_NAMES",
    "CorrectionRecord",
    "EventRecord",
    "FixtureIntegrityError",
    "FixtureStore",
    "PublisherRecord",
    "RecordNotFound",
    "ScenarioStep",
    "ScenarioTimeline",
    "SourceDocumentRecord",
    "StoreError",
    "StoreProtocol",
]
