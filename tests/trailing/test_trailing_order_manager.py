from contextlib import contextmanager
from decimal import Decimal as D
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
from infinity_grid.infrastructure.trailing_sell_route import TrailingSellRouteStore
from infinity_grid.services.trailing_order_manager import TrailingOrderManager

KEY = (123, "BTC/EUR", "buy-1")
VOLUME = D("0.00195")


@contextmanager
def setup(path, sender):
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    try:
        positions = TrailingPositionStore(engine)
        routes = TrailingSellRouteStore(positions)
        routes.init_schema()
        dispatch = TrailingDispatchStore(engine)
        dispatch.init_schema()
        manager = TrailingOrderManager(
            positions, routes, dispatch, userref=123, symbol="BTC/EUR", submit=sender
        )
        yield positions, routes, dispatch, manager
    finally:
        engine.dispose()


def pending(positions, routes):
    routes.reserve(*KEY, requested="TRAILING", volume=VOLUME, target_price=D("51500"))
    assert positions.record_price(*KEY, price=D("52000"), expected_revision=0)
    assert not positions.record_price(*KEY, price=D("51740"), expected_revision=1)
    assert positions.record_price(*KEY, price=D("51480"), expected_revision=1)


def test_limit_route_does_not_dispatch(tmp_path):
    sender = Mock()
    with setup(tmp_path / "limit.sqlite3", sender) as (_, routes, dispatch, manager):
        routes.reserve(*KEY, requested="LIMIT")
        assert manager.dispatch_pending(KEY[2]) == "NOT_READY"
        assert dispatch.get(*KEY) is None
    sender.assert_not_called()


def test_acknowledgement_is_saved_and_not_sent_twice(tmp_path):
    sender = Mock(return_value="kraken-sell-1")
    with setup(tmp_path / "success.sqlite3", sender) as (positions, routes, dispatch, manager):
        pending(positions, routes)
        assert manager.dispatch_pending(KEY[2]) == "ACKNOWLEDGED"
        row = dispatch.get(*KEY)
        assert row["state"] == "ACKNOWLEDGED"
        assert row["sell_txid"] == "kraken-sell-1"
        assert manager.dispatch_pending(KEY[2]) == "BLOCKED"
        sender.assert_called_once_with(VOLUME, row["client_order_id"])


@pytest.mark.parametrize("reply", [TimeoutError("response lost"), ""])
def test_uncertain_reply_never_resends_after_restart(tmp_path, reply):
    path = tmp_path / "uncertain.sqlite3"
    sender = Mock(side_effect=reply) if isinstance(reply, Exception) else Mock(return_value=reply)
    with setup(path, sender) as (positions, routes, dispatch, manager):
        pending(positions, routes)

        def observe_lock(*args):
            row = dispatch.get(*KEY)
            assert row["state"] == "MAY_HAVE_SUBMITTED"
            assert row["client_order_id"] == args[1]
            if isinstance(reply, Exception):
                raise reply
            return reply

        sender.side_effect = observe_lock
        assert manager.dispatch_pending(KEY[2]) == "UNCERTAIN"
        previous = dispatch.get(*KEY)
        assert previous["sell_txid"] is None
        sender.assert_called_once()

    restarted_sender = Mock()
    with setup(path, restarted_sender) as (_, _, dispatch, manager):
        assert manager.dispatch_pending(KEY[2]) == "BLOCKED"
        assert dispatch.get(*KEY) == previous
    restarted_sender.assert_not_called()
