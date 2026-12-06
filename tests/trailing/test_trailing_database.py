from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, inspect

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore


KEY = (123, "BTC/EUR", "test-buy")


@pytest.fixture
def store(tmp_path):
    url = f"sqlite:///{(tmp_path / 'trailing.sqlite3').as_posix()}"
    engine = create_engine(url)
    store = TrailingPositionStore(engine)
    store.init_schema()
    try:
        yield store, url
    finally:
        engine.dispose()


def register(store):
    return store.register(*KEY, volume=D("0.001950000000000001"), target_price=D("51500"))


def test_register_is_idempotent_and_rejects_conflict(store):
    db, _ = store
    assert inspect(db.engine).get_table_names() == ["trailing_positions"]
    assert register(db) is True
    assert register(db) is False
    with pytest.raises(ValueError, match="different parameters"):
        db.register(*KEY, volume=D("0.003"), target_price=D("51500"))
    assert D(db.get(*KEY)["volume"]) == D("0.001950000000000001")
    assert db.get(*KEY)["status"] == "WAITING"


def test_stale_revision_cannot_overwrite_higher_price(store):
    db, _ = store
    register(db)
    assert not db.record_price(*KEY, price=D("51499"), expected_revision=0)
    assert db.record_price(*KEY, price=D("51500"), expected_revision=0)
    assert db.record_price(*KEY, price=D("52000"), expected_revision=1)
    assert not db.record_price(*KEY, price=D("53000"), expected_revision=1)
    assert D(db.get(*KEY)["highest_price"]) == D("52000")
    assert db.get(*KEY)["revision"] == 2


def test_restart_restores_high_and_latches_pending_intent(store):
    db, url = store
    register(db)
    assert db.record_price(*KEY, price=D("51500"), expected_revision=0)
    assert db.record_price(*KEY, price=D("52000"), expected_revision=1)
    db.engine.dispose()
    engine = create_engine(url)
    try:
        reopened = TrailingPositionStore(engine)
        assert D(reopened.get(*KEY)["highest_price"]) == D("52000")
        assert not reopened.record_price(*KEY, price=D("51480.01"), expected_revision=2)
        assert reopened.record_price(*KEY, price=D("51480"), expected_revision=2)
        pending = reopened.get(*KEY)
        assert pending["status"] == "SELL_PENDING"
        assert pending["sell_intent_id"]
    finally:
        engine.dispose()

    engine = create_engine(url)
    try:
        reopened = TrailingPositionStore(engine)
        assert register(reopened) is False
        assert not reopened.record_price(*KEY, price=D("53000"), expected_revision=3)
        assert reopened.get(*KEY) == pending
    finally:
        engine.dispose()
