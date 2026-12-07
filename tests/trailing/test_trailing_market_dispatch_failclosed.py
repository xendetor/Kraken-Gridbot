"""A reserved order is not a fill and must not trigger a second submission."""
from unittest.mock import Mock
from infinity_grid.services.trailing_order_manager import TrailingOrderManager


def test_acknowledged_order_is_not_reissued_on_recovery():
    positions = Mock()
    positions.get.return_value = {'status':'SELL_PENDING','volume':'0.002',
                                  'sell_intent_id':'intent-1'}
    routes = Mock()
    routes.get.return_value = 'TRAILING'
    ledger = Mock()
    ledger.reserve_once.side_effect = [(True, {'client_order_id':'a'*32}),
                                       (False, {'client_order_id':'a'*32})]
    submit = Mock(return_value='tx-1')
    for expected in ('ACKNOWLEDGED', 'BLOCKED'):
        manager = TrailingOrderManager(positions, routes, ledger,
                                       userref=123, symbol='BTC/EUR', submit=submit)
        assert manager.dispatch_pending('buy-1') == expected
    submit.assert_called_once()
    ledger.record_acknowledgement.assert_called_once()
