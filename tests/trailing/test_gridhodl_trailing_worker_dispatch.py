"""Exercise the GridHODL worker without production dependencies or credentials."""
import asyncio
from contextlib import suppress
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from infinity_grid.services.trailing_order_manager import TrailingOrderManager
from infinity_grid.strategies.grid_hodl import GridHODLStrategy

KEY = (123, "BTC/EUR", "buy-1")
CID = "a" * 32


def worker_state(process):
    return SimpleNamespace(
        _trailing_price_queue=asyncio.Queue(),
        _trailing_price_processor=SimpleNamespace(on_price=process),
    )


async def run_ticks(state, prices, **callbacks):
    queue = state._trailing_price_queue
    for price in prices:
        queue.put_nowait(price)
    task = asyncio.create_task(GridHODLStrategy._run_trailing_worker(state, **callbacks))
    try:
        await asyncio.wait_for(queue.join(), timeout=3)
        if task.done():
            await task
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


def test_normal_worker_only_updates_prices():
    process = Mock(return_value=1)
    async def scenario():
        await run_ticks(worker_state(process), [52000])
    asyncio.run(scenario())
    process.assert_called_once_with(Decimal("52000"))


def test_worker_scans_after_price_update_even_with_no_new_changes():
    events = []
    def process(price):
        events.append(("price", price))
        return 0
    def pending():
        events.append(("scan",))
        return ("buy-1",)
    def dispatch(buy_txid):
        events.append(("dispatch", buy_txid))
        return "BLOCKED"
    async def scenario():
        await run_ticks(worker_state(process), [51480], pending_buys=pending,
                        dispatch_pending=dispatch)
    asyncio.run(scenario())
    assert events == [("price", Decimal("51480")), ("scan",), ("dispatch", "buy-1")]


def test_existing_reservation_blocks_resend_across_worker_restarts():
    positions = Mock()
    positions.get.return_value = {"status": "SELL_PENDING", "volume": "0.002",
                                  "sell_intent_id": "intent-1"}
    routes = Mock()
    routes.get.return_value = "TRAILING"
    store = Mock()
    # Model the durable store's first acquisition and later read of the same lock.
    store.reserve_once.side_effect = [(True, {"client_order_id": CID}),
                                      (False, {"client_order_id": CID})]
    submit = Mock(side_effect=TimeoutError("response lost"))
    async def scenario():
        for attempt in range(2):
            manager = TrailingOrderManager(positions, routes, store, userref=KEY[0],
                                           symbol=KEY[1], submit=submit)
            options = {"pending_buys": lambda: (KEY[2], "buy-2") if not attempt else (KEY[2],),
                       "dispatch_pending": manager.dispatch_pending}
            state = worker_state(Mock(return_value=0))
            if not attempt:
                with pytest.raises(RuntimeError, match="reconcile"):
                    await run_ticks(state, [51480], **options)
            else:
                await run_ticks(state, [51479], **options)
    asyncio.run(scenario())
    submit.assert_called_once_with(Decimal("0.002"), CID)
    assert [call.args for call in store.reserve_once.call_args_list] == [(*KEY, "intent-1")] * 2
    store.record_acknowledgement.assert_not_called()


def test_scan_error_stops_before_dispatch():
    pending = Mock(side_effect=ValueError("route missing"))
    dispatch = Mock()
    async def scenario():
        with pytest.raises(ValueError, match="route missing"):
            await run_ticks(worker_state(Mock(return_value=1)), [51480],
                            pending_buys=pending, dispatch_pending=dispatch)
    asyncio.run(scenario())
    dispatch.assert_not_called()


def test_incomplete_injection_rejected_before_price_processing():
    process = Mock()
    async def scenario():
        with pytest.raises(ValueError, match="Both"):
            await GridHODLStrategy._run_trailing_worker(worker_state(process), pending_buys=Mock())
    asyncio.run(scenario())
    process.assert_not_called()
