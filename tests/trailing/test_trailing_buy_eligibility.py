from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_buy_eligibility import TrailingBuyEligibility


def test_eligibility_is_recorded_only_for_new_acknowledged_buys(tmp_path):
    url = f"sqlite:///{(tmp_path / 'eligibility.sqlite3').as_posix()}"
    engine = create_engine(url)
    try:
        store = TrailingBuyEligibility(engine)
        store.init_schema()
        assert not store.mark_acknowledged_buy(123, "BTC/EUR", "before-enable", enabled_at_submit=False)
        assert not store.contains(123, "BTC/EUR", "previously-open")
        assert store.mark_acknowledged_buy(123, "BTC/EUR", "new-buy", enabled_at_submit=True)
        assert not store.mark_acknowledged_buy(123, "BTC/EUR", "new-buy", enabled_at_submit=True)
    finally:
        engine.dispose()

    engine = create_engine(url)
    try:
        store = TrailingBuyEligibility(engine)
        assert store.contains(123, "BTC/EUR", "new-buy")
        assert not store.contains(123, "BTC/EUR", "before-enable")
        assert not store.contains(123, "BTC/EUR", "previously-open")
        assert not store.contains(124, "BTC/EUR", "new-buy")
        assert not store.contains(123, "ZEC/EUR", "new-buy")
    finally:
        engine.dispose()
