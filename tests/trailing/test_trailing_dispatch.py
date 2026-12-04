from sqlalchemy import create_engine
import pytest
from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore

KEY = (123, "BTC/EUR", "buy-1")


def test_reservation_survives_restart_and_never_reissues(tmp_path):
    url = f"sqlite:///{(tmp_path / 'dispatch.sqlite3').as_posix()}"
    engine = create_engine(url)
    try:
        store = TrailingDispatchStore(engine)
        store.init_schema()
        fresh, first = store.reserve_once(*KEY, "intent-1")
        assert fresh and first["state"] == "MAY_HAVE_SUBMITTED"
        assert len(first["client_order_id"]) == 32
        fresh, replay = store.reserve_once(*KEY, "intent-1")
        assert not fresh and replay == first
    finally:
        engine.dispose()
    engine = create_engine(url)
    try:
        store = TrailingDispatchStore(engine)
        fresh, restarted = store.reserve_once(*KEY, "intent-1")
        assert not fresh and restarted == first
        with pytest.raises(ValueError, match="Different sell intent"):
            store.reserve_once(*KEY, "intent-2")
        assert store.record_acknowledgement(*KEY, client_order_id=first["client_order_id"], sell_txid="kraken-sell-1")
        assert not store.record_acknowledgement(*KEY, client_order_id=first["client_order_id"], sell_txid="kraken-sell-1")
        with pytest.raises(ValueError, match="Conflicting"):
            store.record_acknowledgement(*KEY, client_order_id=first["client_order_id"], sell_txid="kraken-sell-2")
        fresh, acknowledged = store.reserve_once(*KEY, "intent-1")
        assert not fresh and acknowledged["state"] == "ACKNOWLEDGED"
    finally:
        engine.dispose()


def test_no_acknowledgement_without_reservation(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'dispatch.sqlite3').as_posix()}")
    try:
        store = TrailingDispatchStore(engine)
        store.init_schema()
        with pytest.raises(ValueError, match="No matching reservation"):
            store.record_acknowledgement(*KEY, client_order_id="missing", sell_txid="txid")
    finally:
        engine.dispose()
