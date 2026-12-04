from decimal import Decimal as D
import pytest
from infinity_grid.services.maker_taker_policy import MakerTakerPolicy, Phase, Action

p = MakerTakerPolicy()

def decision(phase, price, **kw):
    return p.decide(phase=phase, highest_price=D('52000'), current_price=D(price), **kw)

def test_trailing_activates_maker_at_half_percent():
    assert decision(Phase.TRAILING, '51740.01') == Action.WAIT
    assert decision(Phase.TRAILING, '51740') == Action.REQUEST_MAKER

def test_maker_open_waits_then_requests_cancel():
    assert decision(Phase.MAKER_OPEN, '51740', maker_confirmed_open=True, maker_age_seconds=29) == Action.WAIT
    assert decision(Phase.MAKER_OPEN, '51740', maker_confirmed_open=True, maker_age_seconds=30) == Action.REQUEST_CANCEL
    assert decision(Phase.MAKER_OPEN, '51480', maker_confirmed_open=True) == Action.REQUEST_CANCEL
    assert decision(Phase.MAKER_OPEN, '51480', maker_confirmed_open=False) == Action.RECONCILE

def test_cancel_does_not_imply_permission_to_sell():
    assert decision(Phase.CANCEL_PENDING, '51000', cancellation_confirmed=True, remaining_volume=D('0.001')) == Action.RECONCILE
    assert decision(Phase.RECONCILING, '51000', cancellation_confirmed=False, reconciliation_complete=True, remaining_volume=D('0.001')) == Action.RECONCILE
    assert decision(Phase.RECONCILING, '51000', cancellation_confirmed=True, reconciliation_complete=False, remaining_volume=D('0.001')) == Action.RECONCILE
    assert decision(Phase.RECONCILING, '51000', cancellation_confirmed=True, reconciliation_complete=True) == Action.RECONCILE

def test_partial_and_complete_fills():
    assert decision(Phase.RECONCILING, '51000', cancellation_confirmed=True, reconciliation_complete=True, remaining_volume=D('0.00095')) == Action.PREPARE_TAKER
    assert decision(Phase.RECONCILING, '51000', cancellation_confirmed=True, reconciliation_complete=True, remaining_volume=D('0')) == Action.DONE
    assert decision(Phase.TAKER_PENDING, '51000') == Action.RECONCILE

@pytest.mark.parametrize('price', ['NaN', '0', '-1'])
def test_invalid_price_fails_closed(price):
    with pytest.raises(ValueError): decision(Phase.TRAILING, price)
