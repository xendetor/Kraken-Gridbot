"""Exercise the injected GridHODL worker with durable SQLite and a fake exchange."""
import asyncio
from contextlib import suppress
from decimal import Decimal as D
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
from infinity_grid.infrastructure.trailing_followup_reservation import TrailingFollowupReservation
from infinity_grid.infrastructure.trailing_reconciliation_store import TrailingReconciliationStore
from infinity_grid.services.trailing_followup_gate import TrailingFollowupGate
from infinity_grid.services.trailing_market_dispatch_bridge import pending_trailing_buys
from infinity_grid.services.trailing_market_sender import make_market_sender
from infinity_grid.services.trailing_order_manager import TrailingOrderManager
from infinity_grid.services.trailing_price_processor import TrailingPriceProcessor
from infinity_grid.services.trailing_reconciliation_runner import TrailingReconciliationRunner
from infinity_grid.strategies.grid_hodl import GridHODLStrategy

KEY = (123, "BTC/EUR", "buy-market-flow")
VOLUME = D("0.002")


async def tick(processor, scan, manager, price):
    queue = asyncio.Queue()
    state = SimpleNamespace(_trailing_price_queue=queue, _trailing_price_processor=processor)
    queue.put_nowait(price)
    task = asyncio.create_task(GridHODLStrategy._run_trailing_worker(
        state, pending_buys=scan, dispatch_pending=manager.dispatch_pending,
    ))
    try:
        await asyncio.wait_for(queue.join(), timeout=5)
        if task.done():
            await task
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@pytest.mark.parametrize("lost_ack", [False, True])
def test_market_flow_recovers_and_reserves_followup_once(tmp_path, lost_ack):
    url = f"sqlite:///{(tmp_path / 'market.sqlite3').as_posix()}"
    routes = Mock()
    routes.get.return_value = "TRAILING"
    api = Mock(spec_set=["create_order", "get_open_orders_by_client_id", "get_closed_orders_by_client_id"])
    api.create_order.return_value = SimpleNamespace(txid="" if lost_ack else "sell-flow")
    api.get_open_orders_by_client_id.return_value = {}
    api.get_closed_orders_by_client_id.return_value = {}
    submit = make_market_sender(api, enabled=True, dry_run=False, truncate_volume=lambda amount: amount)

    def components(engine):
        positions = TrailingPositionStore(engine)
        dispatch = TrailingDispatchStore(engine)
        observations = TrailingReconciliationStore(engine)
        followups = TrailingFollowupReservation(engine)
        for store in (positions, dispatch, observations, followups):
            store.init_schema()
        processor = TrailingPriceProcessor(positions, userref=KEY[0], symbol=KEY[1])
        scan = partial(pending_trailing_buys, positions, routes, userref=KEY[0], symbol=KEY[1])
        manager = TrailingOrderManager(positions, routes, dispatch, userref=KEY[0], symbol=KEY[1], submit=submit)
        return positions, dispatch, observations, followups, processor, scan, manager

    engine = create_engine(url)
    try:
        positions, dispatch, _, followups, processor, scan, manager = components(engine)
        positions.register(*KEY, volume=VOLUME, target_price=D("52000"), distance=D("0.01"))
        for price in (51999, 52000, 54000, 53461):
            asyncio.run(tick(processor, scan, manager, price))
        api.create_order.assert_not_called()
        if lost_ack:
            with pytest.raises(RuntimeError, match="reconcile"):
                asyncio.run(tick(processor, scan, manager, 53460))
        else:
            asyncio.run(tick(processor, scan, manager, 53460))
        assert positions.get(*KEY)["status"] == "SELL_PENDING"
        saved = dispatch.get(*KEY)
        cid = saved["client_order_id"]
        assert saved["state"] == ("MAY_HAVE_SUBMITTED" if lost_ack else "ACKNOWLEDGED")
        api.create_order.assert_called_once_with(ordertype="market", side="sell", volume=0.002,
                                                   price=0, cl_ord_id=cid, validate=False)
        assert followups.get(*KEY) is None
    finally:
        engine.dispose()

    engine = create_engine(url)
    try:
        _, dispatch, observations, followups, processor, scan, manager = components(engine)
        runner = TrailingReconciliationRunner(dispatch=dispatch, results=observations,
                                               rest_api=api, userref=KEY[0], symbol=KEY[1])
        gate = TrailingFollowupGate(dispatch=dispatch, observations=observations, reservations=followups)
        assert runner.check_reserved(KEY[2], VOLUME).status in {"NOT_FOUND", "AMBIGUOUS"}
        with pytest.raises(ValueError, match="not confirmed filled"):
            gate.reserve_verified(*KEY, VOLUME)
        asyncio.run(tick(processor, scan, manager, 53000))
        api.create_order.assert_called_once()
        assert followups.get(*KEY) is None
        api.get_closed_orders_by_client_id.return_value = {"sell-flow": {
            "cl_ord_id": cid, "descr": {"type": "sell", "pair": "XBTEUR"},
            "status": "closed", "vol": "0.002", "vol_exec": "0.001",
        }}
        assert runner.check_reserved(KEY[2], VOLUME).status == "TERMINAL_UNFILLED"
        with pytest.raises(ValueError, match="not confirmed filled"):
            gate.reserve_verified(*KEY, VOLUME)
        api.get_closed_orders_by_client_id.return_value["sell-flow"]["vol_exec"] = "0.002"
        assert runner.check_reserved(KEY[2], VOLUME).status == "FILLED"
        fresh, row = gate.reserve_verified(*KEY, VOLUME)
        assert fresh and row["sell_txid"] == "sell-flow"
        assert gate.reserve_verified(*KEY, VOLUME) == (False, row)
        assert dispatch.get(*KEY) == saved
        api.create_order.assert_called_once()
    finally:
        engine.dispose()
