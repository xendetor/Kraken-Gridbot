from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.infrastructure.trailing_sell_route import TrailingSellRouteStore
from infinity_grid.services.trailing_price_processor import TrailingPriceProcessor


def test_processor_restores_high_and_latches_only_matching_position(tmp_path):
    url = f"sqlite:///{(tmp_path / 'processor.sqlite3').as_posix()}"
    first = (123, "BTC/EUR", "first")
    second = (123, "BTC/EUR", "second")
    other_bot = (124, "BTC/EUR", "other-bot")
    other_pair = (123, "ZEC/EUR", "other-pair")
    limit = (123, "BTC/EUR", "legacy-limit")
    engine = create_engine(url)
    try:
        store = TrailingPositionStore(engine)
        routes = TrailingSellRouteStore(store)
        routes.init_schema()
        for key, target in ((first, "51500"), (second, "52500"),
                            (other_bot, "1"), (other_pair, "1")):
            routes.reserve(*key, requested="TRAILING", volume=D("0.00195"),
                           target_price=D(target))
        routes.reserve(*limit, requested="LIMIT")
        processor = TrailingPriceProcessor(store, userref=123, symbol="BTC/EUR")
        assert processor.on_price(D("51500")) == 1
        assert processor.on_price(D("52000")) == 1
    finally:
        engine.dispose()

    engine = create_engine(url)
    try:
        store = TrailingPositionStore(engine)
        processor = TrailingPriceProcessor(store, userref=123, symbol="BTC/EUR")
        assert D(store.get(*first)["highest_price"]) == D("52000")
        with pytest.raises(ValueError):
            processor.on_price(D("NaN"))
        assert processor.on_price(D("51740.01")) == 0
        assert processor.on_price(D("51740")) == 0
        assert processor.on_price(D("51480.01")) == 0
        assert processor.on_price(D("51480")) == 1
        pending = store.get(*first)
        assert pending["status"] == "SELL_PENDING"
        assert pending["sell_intent_id"]
        assert processor.on_price(D("51700")) == 0
        assert store.get(*first) == pending
        for key in (second, other_bot, other_pair):
            assert store.get(*key)["status"] == "WAITING"
        assert store.get(*limit) is None
    finally:
        engine.dispose()
