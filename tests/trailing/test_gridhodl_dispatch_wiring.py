"""Safe opt-in wiring of the existing worker to an injected dispatch manager.

No real Kraken sender or credentials are used in these tests.
"""
import asyncio
from contextlib import suppress
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from infinity_grid.strategies.grid_hodl import GridHODLStrategy


def strategy():
    obj = object.__new__(GridHODLStrategy)
    obj._config = SimpleNamespace(dry_run=True)
    obj._trailing_price_queue = asyncio.Queue()
    obj._trailing_price_processor = SimpleNamespace(on_price=Mock(return_value=1))
    obj._trailing_dispatch_callbacks = None
    return obj


async def drive(obj, value):
    obj._trailing_price_queue.put_nowait(value)
    task = asyncio.create_task(obj._run_trailing_worker(**obj._trailing_worker_dispatch_kwargs()))
    try:
        await asyncio.wait_for(obj._trailing_price_queue.join(), timeout=3)
        if task.done():
            await task
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


def test_normal_startup_does_not_dispatch():
    obj = strategy()
    assert obj._trailing_worker_dispatch_kwargs() == {}
    asyncio.run(drive(obj, 54000))
    obj._trailing_price_processor.on_price.assert_called_once_with(Decimal('54000'))


def test_mock_dispatch_can_be_attached_and_invoked():
    obj = strategy()
    scan = Mock(return_value=('buy-1',))
    dispatch = Mock(return_value='ACKNOWLEDGED')
    obj._attach_trailing_dispatch_for_tests(pending_buys=scan, dispatch_pending=dispatch)
    asyncio.run(drive(obj, 53460))
    scan.assert_called_once()
    dispatch.assert_called_once_with('buy-1')


def test_unsafe_live_attachment_rejected():
    obj = strategy()
    obj._config.dry_run = False
    with pytest.raises(RuntimeError, match='dry-run'):
        obj._attach_trailing_dispatch_for_tests(pending_buys=Mock(), dispatch_pending=Mock())
    assert obj._trailing_worker_dispatch_kwargs() == {}


def test_missing_callback_rejected():
    obj = strategy()
    with pytest.raises(ValueError, match='both'):
        obj._attach_trailing_dispatch_for_tests(pending_buys=Mock(), dispatch_pending=None)
    assert obj._trailing_worker_dispatch_kwargs() == {}


def test_unknown_outcome_stops_worker():
    obj = strategy()
    obj._attach_trailing_dispatch_for_tests(pending_buys=lambda: ('buy-1',),
                                            dispatch_pending=lambda _: 'UNKNOWN')
    async def scenario():
        with pytest.raises(RuntimeError, match='Unexpected'):
            await drive(obj, 53460)
    asyncio.run(scenario())
