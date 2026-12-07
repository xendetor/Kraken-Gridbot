"""One-percent contract for both buy-to-trailing registration paths."""
from decimal import Decimal as D
from unittest.mock import Mock, patch
import pytest
from infinity_grid.services.trailing_route_selector import TrailingRouteSelector
from infinity_grid.services.trailing_buy_handoff import TrailingBuyHandoff

KEY = (123, 'BTC/EUR', 'buy-1')


def selector(eligible=True, existing=None):
    eligibility, routes = Mock(), Mock()
    eligibility.contains.return_value = eligible
    routes.get.return_value = existing
    routes.reserve.return_value = 'TRAILING' if eligible else 'LIMIT'
    return TrailingRouteSelector(eligibility, routes), eligibility, routes


def test_selector_new_trailing_has_one_percent():
    service, _, routes = selector()
    assert service.select(*KEY, volume=D('0.002'), target_price=D('52000')) == 'TRAILING'
    routes.reserve.assert_called_once_with(*KEY, requested='TRAILING',
                                           volume=D('0.002'), target_price=D('52000'),
                                           distance=D('0.01'))


def test_selector_noneligible_keeps_limit():
    service, _, routes = selector(eligible=False)
    assert service.select(*KEY, volume=D('0.002'), target_price=D('52000')) == 'LIMIT'
    routes.reserve.assert_called_once_with(*KEY, requested='LIMIT')


@pytest.mark.parametrize('route', ['LIMIT', 'TRAILING'])
def test_selector_existing_route_unchanged(route):
    service, eligibility, routes = selector(existing=route)
    assert service.select(*KEY, volume=D('0.002'), target_price=D('52000')) == route
    eligibility.contains.assert_not_called()
    routes.reserve.assert_not_called()


def test_selector_unknown_existing_route_rejected():
    service, _, routes = selector(existing='UNKNOWN')
    with pytest.raises(ValueError, match='Unknown'):
        service.select(*KEY, volume=D('0.002'), target_price=D('52000'))
    routes.reserve.assert_not_called()


def handoff():
    eligibility, routes = Mock(), Mock()
    eligibility.contains.return_value = True
    routes.get.return_value = None
    routes.reserve.return_value = 'TRAILING'
    return TrailingBuyHandoff(eligibility=eligibility, routes=routes), eligibility, routes


def args():
    return dict(enabled=True, userref=123, symbol='BTC/EUR', buy_txid='buy-1',
                order_response={}, trades_response={}, ledger_entries={},
                ledger_complete=True, available_unreserved_base=D('0.002'),
                minimum_volume=D('0.0001'), truncate_volume=lambda x: x,
                target_price=D('52000'))


def test_handoff_new_trailing_uses_one_percent():
    service, _, routes = handoff()
    with patch('infinity_grid.services.trailing_buy_handoff.evaluate_buy_snapshot',
               return_value={'sellable_base': D('0.00199')}) as snapshot:
        assert service.preview_and_register(**args()) == 'TRAILING'
    snapshot.assert_called_once()
    routes.reserve.assert_called_once_with(*KEY, requested='TRAILING',
                                           volume=D('0.00199'), target_price=D('52000'),
                                           distance=D('0.01'))


def test_disabled_handoff_has_no_write():
    service, _, routes = handoff()
    with patch('infinity_grid.services.trailing_buy_handoff.evaluate_buy_snapshot') as snapshot:
        assert service.preview_and_register(**(args() | {'enabled': False})) == 'LIMIT'
    snapshot.assert_not_called()
    routes.reserve.assert_not_called()


def test_handoff_requires_authoritative_snapshot():
    service, _, routes = handoff()
    with patch('infinity_grid.services.trailing_buy_handoff.evaluate_buy_snapshot',
               side_effect=ValueError('Ledger evidence is not confirmed complete')):
        with pytest.raises(ValueError, match='Ledger evidence'):
            service.preview_and_register(**args())
    routes.reserve.assert_not_called()
