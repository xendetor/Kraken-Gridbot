"""Contract: unknown Kraken acknowledgement is uncertain, never a retry."""
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from infinity_grid.services.trailing_market_sender import make_market_sender
from infinity_grid.services.trailing_order_manager import TrailingOrderManager

CID = 'a' * 32
KEY = (123, 'BTC/EUR', 'buy-uncertain')


def test_missing_ack_is_uncertain_and_lock_survives_restart():
    api = Mock()
    api.create_order.return_value = SimpleNamespace(txid='')
    submit = make_market_sender(api, enabled=True, dry_run=False,
                                truncate_volume=lambda amount: amount)
    positions = Mock()
    positions.get.return_value = dict(status='SELL_PENDING', volume='0.002',
                                      sell_intent_id='intent-1')
    routes = Mock()
    routes.get.return_value = 'TRAILING'
    ledger = Mock()
    ledger.reserve_once.side_effect = [(True, {'client_order_id': CID}),
                                       (False, {'client_order_id': CID})]
    first = TrailingOrderManager(positions, routes, ledger, userref=KEY[0],
                                 symbol=KEY[1], submit=submit)
    assert first.dispatch_pending(KEY[2]) == 'UNCERTAIN'
    second = TrailingOrderManager(positions, routes, ledger, userref=KEY[0],
                                  symbol=KEY[1], submit=submit)
    assert second.dispatch_pending(KEY[2]) == 'BLOCKED'
    api.create_order.assert_called_once()
    ledger.record_acknowledgement.assert_not_called()


def test_unknown_ack_exception_is_both_timeout_and_runtime_error():
    api = Mock()
    api.create_order.return_value = SimpleNamespace(txid=None)
    submit = make_market_sender(api, enabled=True, dry_run=False,
                                truncate_volume=lambda amount: amount)
    try:
        submit(Decimal('0.002'), CID)
    except Exception as error:
        assert isinstance(error, TimeoutError)
        assert isinstance(error, RuntimeError)
    else:
        raise AssertionError('Expected uncertain acknowledgement')
    api.create_order.assert_called_once()
