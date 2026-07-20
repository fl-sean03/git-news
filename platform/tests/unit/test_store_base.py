"""The store seam: what the publisher is allowed to depend on, and nothing more.

The point of a Protocol here is that the publisher cannot learn which store it holds
(guide §2.2). These tests defend that in both directions -- the real store satisfies the
contract, and something that is not the real store satisfies it too.
"""

from __future__ import annotations

import pytest

from gitnews.store import FixtureStore, RecordNotFound, StoreError, StoreProtocol

#: The complete read API. Written out rather than derived from the Protocol so that adding
#: a method to StoreProtocol fails this test: every addition is a new obligation on every
#: future implementation, including the Postgres one, and that should be a deliberate act.
EXPECTED_METHODS = (
    "event_versions",
    "get_event",
    "list_corrections",
    "list_events",
    "list_publishers",
    "list_source_documents",
)


def test_protocol_surface_is_exactly_six_methods() -> None:
    declared = {
        name
        for name in dir(StoreProtocol)
        if not name.startswith("_") and callable(getattr(StoreProtocol, name, None))
    }
    assert declared == set(EXPECTED_METHODS)


def test_fixture_store_satisfies_the_protocol() -> None:
    assert isinstance(FixtureStore(), StoreProtocol)


def test_an_unrelated_object_satisfies_the_protocol() -> None:
    """Structural typing, not inheritance.

    A Postgres store must be able to satisfy this contract without importing anything from
    ``gitnews.store``. If that ever stops being true the seam has become a framework.
    """

    class NotAFixtureStore:
        def list_events(self) -> list[dict[str, object]]:
            return []

        def get_event(self, event_id: str) -> dict[str, object]:
            raise RecordNotFound(event_id)

        def list_publishers(self) -> list[dict[str, object]]:
            return []

        def list_corrections(self) -> list[dict[str, object]]:
            return []

        def list_source_documents(self) -> list[dict[str, object]]:
            return []

        def event_versions(self, event_id: str) -> list[dict[str, object]]:
            raise RecordNotFound(event_id)

    assert isinstance(NotAFixtureStore(), StoreProtocol)


def test_a_partial_implementation_does_not_satisfy_the_protocol() -> None:
    class HalfAStore:
        def list_events(self) -> list[dict[str, object]]:
            return []

    assert not isinstance(HalfAStore(), StoreProtocol)


def test_record_not_found_is_a_store_error_and_a_lookup_error() -> None:
    exc = RecordNotFound("no such event: evt_x")
    assert isinstance(exc, StoreError)
    assert isinstance(exc, LookupError)


def test_record_not_found_message_is_readable() -> None:
    """A ``KeyError`` subclass would print its argument's repr into the build log.

    The message is what a human reads when a publication build fails, so it has to be the
    message and not ``"no such event: evt_x"`` with quotes around it.
    """
    assert str(RecordNotFound("no such event: evt_x")) == "no such event: evt_x"


def test_missing_event_raises_record_not_found() -> None:
    store = FixtureStore()
    with pytest.raises(RecordNotFound, match="evt_missing"):
        store.get_event("evt_missing")
    with pytest.raises(RecordNotFound, match="evt_missing"):
        store.event_versions("evt_missing")


def test_the_protocol_offers_no_way_to_write() -> None:
    """Publication reads; it never writes back. Guide §16.2 depends on that."""
    assert not [name for name in dir(StoreProtocol) if name.startswith(("put", "save", "delete"))]
