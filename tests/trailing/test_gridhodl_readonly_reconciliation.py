"""GridHODL read-only reconciliation, no Kraken order placement."""
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from infinity_grid.strategies.grid_hodl import GridHODLStrategy


def instance(*, enabled=True, now=100.0):
    obj = object.__new__(GridHODLStrategy)
    obj._trailing_reconcile_shadow = enabled
    obj._trailing_reconcile_engine = Mock()
    obj._trailing_reconcile_last = 0.0
    obj._config = SimpleNamespace(userref=123)
    obj._rest_api = Mock()
    return obj


def test_disabled_reconciliation_is_inert():
    obj = instance(enabled=False)
    with patch('infinity_grid.infrastructure.trailing_dispatch.TrailingDispatchStore') as store:
        assert obj._reconcile_trailing_pending(('buy-1',), now=100.0) == ()
        store.assert_not_called()


def test_reconciles_only_existing_reservations():
    obj = instance()
    with patch('infinity_grid.infrastructure.trailing_dispatch.TrailingDispatchStore') as dispatch_cls, \
         patch('infinity_grid.infrastructure.trailing_reconciliation_store.TrailingReconciliationStore') as results_cls, \
         patch('infinity_grid.services.trailing_reconciliation_runner.TrailingReconciliationRunner') as runner_cls:
        dispatch_cls.return_value.get.side_effect = [None, {'state':'MAY_HAVE_SUBMITTED'}]
        runner_cls.return_value.check_reserved.return_value = SimpleNamespace(status='OPEN')
        # Stored position volume is obtained through the existing TrailingPositionStore.
        with patch('infinity_grid.infrastructure.trailing_database.TrailingPositionStore') as positions_cls:
            positions_cls.return_value.get.return_value = {'volume':'0.002'}
            assert obj._reconcile_trailing_pending(('buy-1','buy-2'), now=100.0) == (('buy-2','OPEN'),)
        runner_cls.return_value.check_reserved.assert_called_once_with('buy-2', D('0.002'))
        results_cls.return_value.init_schema.assert_called_once()
        obj._rest_api.create_order.assert_not_called()


def test_throttled_scan_does_not_repeat_kraken_lookup():
    obj = instance()
    obj._trailing_reconcile_last = 100.0
    with patch('infinity_grid.infrastructure.trailing_dispatch.TrailingDispatchStore') as store:
        assert obj._reconcile_trailing_pending(('buy-1',), now=110.0) == ()
        store.assert_not_called()


def test_invalid_volume_blocks_before_lookup():
    obj = instance()
    with patch('infinity_grid.infrastructure.trailing_dispatch.TrailingDispatchStore') as dispatch_cls, \
         patch('infinity_grid.infrastructure.trailing_reconciliation_store.TrailingReconciliationStore'), \
         patch('infinity_grid.services.trailing_reconciliation_runner.TrailingReconciliationRunner') as runner_cls, \
         patch('infinity_grid.infrastructure.trailing_database.TrailingPositionStore') as positions_cls:
        dispatch_cls.return_value.get.return_value = {'state':'MAY_HAVE_SUBMITTED'}
        positions_cls.return_value.get.return_value = {'volume':'NaN'}
        with pytest.raises(ValueError, match='volume'):
            obj._reconcile_trailing_pending(('buy-1',), now=100.0)
        runner_cls.return_value.check_reserved.assert_not_called()


def test_lookup_failure_propagates_without_retry():
    obj = instance()
    with patch('infinity_grid.infrastructure.trailing_dispatch.TrailingDispatchStore') as dispatch_cls, \
         patch('infinity_grid.infrastructure.trailing_reconciliation_store.TrailingReconciliationStore'), \
         patch('infinity_grid.services.trailing_reconciliation_runner.TrailingReconciliationRunner') as runner_cls, \
         patch('infinity_grid.infrastructure.trailing_database.TrailingPositionStore') as positions_cls:
        dispatch_cls.return_value.get.return_value = {'state':'MAY_HAVE_SUBMITTED'}
        positions_cls.return_value.get.return_value = {'volume':'0.002'}
        runner_cls.return_value.check_reserved.side_effect = RuntimeError('Kraken unavailable')
        with pytest.raises(RuntimeError, match='Kraken unavailable'):
            obj._reconcile_trailing_pending(('buy-1',), now=100.0)
        runner_cls.return_value.check_reserved.assert_called_once()
        obj._rest_api.create_order.assert_not_called()
