"""GridHODL integration: existing stores and manager, mock sender only."""
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from infinity_grid.strategies.grid_hodl import GridHODLStrategy


def obj(dry_run=True):
    item = object.__new__(GridHODLStrategy)
    item._config = SimpleNamespace(dry_run=dry_run, userref=123)
    item._trailing_positions = Mock()
    item._trailing_sell_routes = Mock()
    item._trailing_reconcile_engine = Mock()
    item._trailing_dispatch_callbacks = None
    return item


def test_simulation_wires_existing_manager_and_bridge():
    strategy = obj()
    submit = Mock(return_value='simulated-tx')
    with patch('infinity_grid.infrastructure.trailing_dispatch.TrailingDispatchStore') as store_cls, \
         patch('infinity_grid.services.trailing_order_manager.TrailingOrderManager') as manager_cls, \
         patch('infinity_grid.services.trailing_market_dispatch_bridge.pending_trailing_buys') as bridge:
        bridge.return_value = ('buy-1',)
        strategy._configure_simulated_market_dispatch(submit=submit)
        store_cls.return_value.init_schema.assert_called_once_with()
        manager_cls.assert_called_once_with(strategy._trailing_positions,
            strategy._trailing_sell_routes, store_cls.return_value,
            userref=123, symbol='BTC/EUR', submit=submit)
        pending, dispatch = strategy._trailing_dispatch_callbacks
        assert pending() == ('buy-1',)
        bridge.assert_called_once_with(strategy._trailing_positions,
            strategy._trailing_sell_routes, userref=123, symbol='BTC/EUR')
        assert dispatch == manager_cls.return_value.dispatch_pending


def test_simulation_refuses_live_configuration():
    strategy = obj(dry_run=False)
    with patch('infinity_grid.infrastructure.trailing_dispatch.TrailingDispatchStore') as store:
        with pytest.raises(RuntimeError, match='dry-run'):
            strategy._configure_simulated_market_dispatch(submit=Mock())
        store.assert_not_called()


def test_simulation_refuses_missing_sender():
    strategy = obj()
    with pytest.raises(ValueError, match='callable'):
        strategy._configure_simulated_market_dispatch(submit=None)


def test_simulation_refuses_missing_stores():
    strategy = obj()
    strategy._trailing_positions = None
    with pytest.raises(RuntimeError, match='stores'):
        strategy._configure_simulated_market_dispatch(submit=Mock())


def test_simulation_refuses_duplicate_configuration():
    strategy = obj()
    strategy._trailing_dispatch_callbacks = (Mock(), Mock())
    with pytest.raises(RuntimeError, match='already'):
        strategy._configure_simulated_market_dispatch(submit=Mock())
