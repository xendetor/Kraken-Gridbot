"""GridHODL uses existing buy handoff only with authoritative evidence."""
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from infinity_grid.strategies.grid_hodl import GridHODLStrategy


def instance(*, dry_run=False):
    obj = object.__new__(GridHODLStrategy)
    obj._config = SimpleNamespace(dry_run=dry_run, userref=123)
    obj._trailing_buy_eligibility = Mock()
    obj._trailing_sell_routes = Mock()
    return obj


def evidence():
    return dict(buy_txid='buy-1', order_response={'buy-1': {}},
                trades_response={}, ledger_entries={}, ledger_complete=True,
                available_unreserved_base=D('0.002'), minimum_volume=D('0.0001'),
                truncate_volume=lambda x: x, target_price=D('52000'))


def test_verified_handoff_delegates_to_existing_service():
    obj = instance()
    with patch('infinity_grid.services.trailing_buy_handoff.TrailingBuyHandoff') as cls:
        cls.return_value.preview_and_register.return_value = 'TRAILING'
        assert obj._register_verified_trailing_buy(**evidence()) == 'TRAILING'
        cls.assert_called_once_with(eligibility=obj._trailing_buy_eligibility,
                                    routes=obj._trailing_sell_routes)
        cls.return_value.preview_and_register.assert_called_once()
        kwargs = cls.return_value.preview_and_register.call_args.kwargs
        assert kwargs['enabled'] is True
        assert kwargs['symbol'] == 'BTC/EUR'
        assert kwargs['userref'] == 123
        assert kwargs['ledger_complete'] is True


def test_dry_run_never_registers():
    obj = instance(dry_run=True)
    with patch('infinity_grid.services.trailing_buy_handoff.TrailingBuyHandoff') as cls:
        assert obj._register_verified_trailing_buy(**evidence()) == 'LIMIT'
        cls.assert_not_called()


def test_missing_stores_never_registers():
    obj = instance()
    obj._trailing_sell_routes = None
    with patch('infinity_grid.services.trailing_buy_handoff.TrailingBuyHandoff') as cls:
        assert obj._register_verified_trailing_buy(**evidence()) == 'LIMIT'
        cls.assert_not_called()


def test_incomplete_ledger_fails_closed():
    obj = instance()
    with patch('infinity_grid.services.trailing_buy_handoff.TrailingBuyHandoff') as cls:
        with pytest.raises(ValueError, match='Ledger'):
            obj._register_verified_trailing_buy(**(evidence() | {'ledger_complete': False}))
        cls.assert_not_called()


def test_invalid_target_fails_closed():
    obj = instance()
    with patch('infinity_grid.services.trailing_buy_handoff.TrailingBuyHandoff') as cls:
        with pytest.raises(ValueError, match='target'):
            obj._register_verified_trailing_buy(**(evidence() | {'target_price': D('NaN')}))
        cls.assert_not_called()
