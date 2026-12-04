from decimal import Decimal as D
from sqlalchemy import create_engine
from infinity_grid.infrastructure.trailing_reconciliation_store import TrailingReconciliationStore
from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
from infinity_grid.services.trailing_order_reconciliation import Reconciliation


def test_reconciliation_persists_without_releasing_dispatch(tmp_path):
    url = f"sqlite:///{(tmp_path / 'reconcile.sqlite3').as_posix()}"
    key = (123, "BTC/EUR", "buy-1")
    engine = create_engine(url)
    try:
        dispatch = TrailingDispatchStore(engine)
        dispatch.init_schema()
        _, reserved = dispatch.reserve_once(*key, "intent-1")
        store = TrailingReconciliationStore(engine)
        store.init_schema()
        store.record(*key, Reconciliation("NOT_FOUND"))
        store.record(*key, Reconciliation("PARTIAL_OPEN", "sell-1", D("0.001"), D("0.00095")))
        assert store.get(*key)["remaining"] == "0.00095"
        assert dispatch.get(*key) == reserved
    finally:
        engine.dispose()
    engine = create_engine(url)
    try:
        store = TrailingReconciliationStore(engine)
        assert store.get(*key)["status"] == "PARTIAL_OPEN"
        dispatch = TrailingDispatchStore(engine)
        fresh, replay = dispatch.reserve_once(*key, "intent-1")
        assert not fresh and replay == reserved
    finally:
        engine.dispose()
