"""Read-only candidate observation, never calls the market sender."""
from unittest.mock import Mock
from infinity_grid.strategies.grid_hodl import GridHODLStrategy


def test_pending_observation_reports_only_candidates():
    obj = object.__new__(GridHODLStrategy)
    obj._trailing_positions = Mock()
    obj._trailing_sell_routes = Mock()
    obj._config = Mock(userref=123)
    candidates = ('buy-1', 'buy-2')
    scanner = Mock(return_value=candidates)
    assert obj._observe_pending_trailing_buys(scanner=scanner) == candidates
    scanner.assert_called_once_with(obj._trailing_positions, obj._trailing_sell_routes,
                                    userref=123, symbol='BTC/EUR')


def test_observation_without_stores_is_inert():
    obj = object.__new__(GridHODLStrategy)
    obj._trailing_positions = None
    obj._trailing_sell_routes = None
    scanner = Mock()
    assert obj._observe_pending_trailing_buys(scanner=scanner) == ()
    scanner.assert_not_called()


def test_database_error_is_not_silently_ignored():
    obj = object.__new__(GridHODLStrategy)
    obj._trailing_positions = Mock()
    obj._trailing_sell_routes = Mock()
    obj._config = Mock(userref=123)
    scanner = Mock(side_effect=RuntimeError('DB unavailable'))
    import pytest
    with pytest.raises(RuntimeError, match='DB unavailable'):
        obj._observe_pending_trailing_buys(scanner=scanner)


def test_worker_observes_pending_without_submitting_orders():
    import asyncio
    from types import SimpleNamespace
    from contextlib import suppress
    obj = SimpleNamespace(_trailing_price_queue=asyncio.Queue(),
                          _trailing_price_processor=SimpleNamespace(on_price=Mock(return_value=0)),
                          _observe_pending_trailing_buys=Mock(return_value=('buy-1',)))
    async def scenario():
        obj._trailing_price_queue.put_nowait(51480)
        task = asyncio.create_task(GridHODLStrategy._run_trailing_worker(obj))
        try:
            await asyncio.wait_for(obj._trailing_price_queue.join(), timeout=3)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
    asyncio.run(scenario())
    obj._observe_pending_trailing_buys.assert_called_once_with()
