"""Contract checks for the existing one-shot manager and opt-in market sender.

All exchange calls are mocked. No production order submission is possible.
"""
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from infinity_grid.services.trailing_market_sender import make_market_sender
from infinity_grid.services.trailing_order_manager import TrailingOrderManager

KEY = (123, 'BTC/EUR', 'buy-contract')
CID = 'a' * 32


def setup_manager(*, enabled=True, dry_run=False, reply='sell-123', error=None):
    positions = Mock()
    positions.get.return_value = {'status': 'SELL_PENDING', 'volume': '0.001997', 'sell_intent_id': 'intent-123'}
    routes = Mock()
    routes.get.return_value = 'TRAILING'
    dispatch = Mock()
    dispatch.reserve_once.return_value = (True, {'client_order_id': CID})
    api = Mock()
    api.create_order.return_value = SimpleNamespace(txid=reply)
    if error is not None:
        api.create_order.side_effect = error
    sender = make_market_sender(api, enabled=enabled, dry_run=dry_run, truncate_volume=lambda x: x)
    manager = TrailingOrderManager(positions, routes, dispatch, userref=KEY[0], symbol=KEY[1], submit=sender)
    return manager, positions, routes, dispatch, api


def test_reserved_market_order_acknowledges_once():
    manager, _, _, dispatch, api = setup_manager()
    assert manager.dispatch_pending(KEY[2]) == 'ACKNOWLEDGED'
    dispatch.reserve_once.assert_called_once_with(*KEY, 'intent-123')
    api.create_order.assert_called_once_with(
        ordertype='market', side='sell', volume=0.001997, price=0,
        cl_ord_id=CID, validate=False,
    )
    dispatch.record_acknowledgement.assert_called_once_with(
        *KEY, client_order_id=CID, sell_txid='sell-123',
    )


def test_existing_reservation_never_calls_kraken():
    manager, _, _, dispatch, api = setup_manager()
    dispatch.reserve_once.return_value = (False, {'client_order_id': CID})
    assert manager.dispatch_pending(KEY[2]) == 'BLOCKED'
    api.create_order.assert_not_called()


@pytest.mark.parametrize('route,status', [('LIMIT', 'SELL_PENDING'), ('TRAILING', 'WAITING')])
def test_not_ready_never_reserves_or_submits(route, status):
    manager, positions, routes, dispatch, api = setup_manager()
    routes.get.return_value = route
    positions.get.return_value['status'] = status
    assert manager.dispatch_pending(KEY[2]) == 'NOT_READY'
    dispatch.reserve_once.assert_not_called()
    api.create_order.assert_not_called()


def test_timeout_preserves_lock_without_acknowledgement():
    manager, _, _, dispatch, api = setup_manager(error=TimeoutError('lost response'))
    assert manager.dispatch_pending(KEY[2]) == 'UNCERTAIN'
    dispatch.reserve_once.assert_called_once()
    dispatch.record_acknowledgement.assert_not_called()
    api.create_order.assert_called_once()


def test_missing_acknowledgement_is_uncertain_and_not_retried():
    manager, _, _, dispatch, api = setup_manager(reply='')
    with pytest.raises(RuntimeError, match='Uncertain'):
        manager.dispatch_pending(KEY[2])
    dispatch.record_acknowledgement.assert_not_called()
    api.create_order.assert_called_once()


def test_disabled_sender_never_calls_kraken_after_reservation():
    manager, _, _, dispatch, api = setup_manager(enabled=False)
    with pytest.raises(RuntimeError, match='disabled'):
        manager.dispatch_pending(KEY[2])
    dispatch.reserve_once.assert_called_once()
    api.create_order.assert_not_called()
