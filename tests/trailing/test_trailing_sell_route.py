from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.infrastructure.trailing_sell_route import TrailingSellRouteStore


KEY = (123, "BTC/EUR", "test-buy")
TERMS = dict(volume=D("0.00195"), target_price=D("51500"))


@pytest.fixture
def stores(tmp_path):
    url = f"sqlite:///{(tmp_path / 'routes.sqlite3').as_posix()}"
    engine = create_engine(url)
    positions = TrailingPositionStore(engine)
    routes = TrailingSellRouteStore(positions)
    routes.init_schema()
    try:
        yield positions, routes, url
    finally:
        engine.dispose()


def test_limit_route_does_not_convert_to_trailing(stores):
    positions, routes, _ = stores
    assert routes.reserve(*KEY, requested="LIMIT") == "LIMIT"
    assert routes.reserve(*KEY, requested="TRAILING", **TERMS) == "LIMIT"
    assert positions.get(*KEY) is None


def test_trailing_route_and_position_survive_reopen(stores):
    positions, routes, url = stores
    assert routes.reserve(*KEY, requested="TRAILING", **TERMS) == "TRAILING"
    positions.engine.dispose()
    engine = create_engine(url)
    try:
        reopened = TrailingPositionStore(engine)
        reopened_routes = TrailingSellRouteStore(reopened)
        assert reopened_routes.get(*KEY) == "TRAILING"
        assert reopened_routes.reserve(*KEY, requested="LIMIT") == "TRAILING"
        row = reopened.get(*KEY)
        assert row["status"] == "WAITING"
        assert D(row["volume"]) == TERMS["volume"]
        assert D(row["target_price"]) == TERMS["target_price"]
    finally:
        engine.dispose()


def test_existing_position_without_route_blocks_both_reservations(stores):
    positions, routes, _ = stores
    positions.register(*KEY, **TERMS)
    with pytest.raises(IntegrityError):
        routes.reserve(*KEY, requested="TRAILING", **TERMS)
    assert routes.get(*KEY) is None
    with pytest.raises(RuntimeError, match="no recorded route"):
        routes.reserve(*KEY, requested="LIMIT")
    assert routes.get(*KEY) is None
    assert positions.get(*KEY)["status"] == "WAITING"
