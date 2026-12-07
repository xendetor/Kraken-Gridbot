"""Restart and duplicate-reservation behavior without real Kraken or DB."""
from decimal import Decimal as D
from unittest.mock import Mock
from infinity_grid.services.trailing_order_manager import TrailingOrderManager

KEY = (123, 'BTC/EUR', 'buy-1')
CID = 'a' * 32


def manager(store, submit):
    positions = Mock()
    positions.get.return_value = dict(status='SELL_PENDING', volume='0.002', sell_intent_id='intent-1')
    routes = Mock()
    routes.get.return_value = 'TRAILING'
    return TrailingOrderManager(positions, routes, store, userref=123, symbol='BTC/EUR', submit=submit)


def test_restart_after_timeout_never_resends():
    store = Mock()
    store.reserve_once.side_effect = [(True, {'client_order_id': CID}), (False, {'client_order_id': CID})]
    submit = Mock(side_effect=TimeoutError('network timeout'))
    assert manager(store, submit).dispatch_pending(KEY[2]) == 'UNCERTAIN'
    assert manager(store, submit).dispatch_pending(KEY[2]) == 'BLOCKED'
    submit.assert_called_once_with(D('0.002'), CID)
    store.record_acknowledgement.assert_not_called()


def test_acknowledged_is_not_a_fill():
    store = Mock()
    store.reserve_once.return_value = (True, {'client_order_id': CID})
    submit = Mock(return_value='sell-1')
    assert manager(store, submit).dispatch_pending(KEY[2]) == 'ACKNOWLEDGED'
    store.record_acknowledgement.assert_called_once_with(*KEY, client_order_id=CID, sell_txid='sell-1')
    # The order manager has no completion or follow-up order operation.
    assert not hasattr(manager(store, submit), 'submit_followup_buy')
