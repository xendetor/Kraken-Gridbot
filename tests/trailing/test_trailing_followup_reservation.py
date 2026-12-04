import pytest
from sqlalchemy import create_engine
from infinity_grid.infrastructure.trailing_followup_reservation import TrailingFollowupReservation

KEY = (123, 'BTC/EUR', 'buy-1')

def test_reservation_is_durable_and_idempotent(tmp_path):
    url = f"sqlite:///{(tmp_path / 'followup.sqlite3').as_posix()}"
    engine = create_engine(url)
    try:
        store = TrailingFollowupReservation(engine)
        store.init_schema()
        created, first = store.reserve_once(*KEY, 'sell-1')
        assert created and first['state'] == 'FOLLOWUP_RESERVED'
        assert store.reserve_once(*KEY, 'sell-1') == (False, first)
        with pytest.raises(ValueError, match='Conflicting'):
            store.reserve_once(*KEY, 'sell-2')
    finally:
        engine.dispose()
    engine = create_engine(url)
    try:
        store = TrailingFollowupReservation(engine)
        assert store.reserve_once(*KEY, 'sell-1') == (False, first)
    finally:
        engine.dispose()

def test_missing_identifiers_rejected(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'followup.sqlite3').as_posix()}")
    try:
        store = TrailingFollowupReservation(engine)
        store.init_schema()
        with pytest.raises(ValueError):
            store.reserve_once(*KEY, '')
        assert store.get(*KEY) is None
    finally:
        engine.dispose()
