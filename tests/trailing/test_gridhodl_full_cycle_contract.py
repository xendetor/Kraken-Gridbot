"""Contract tests for the existing GridHODL trailing components; no live orders."""
from decimal import Decimal as D
from unittest.mock import Mock
import pytest
from infinity_grid.services.trailing_followup_gate import TrailingFollowupGate
from infinity_grid.services.trailing_order_manager import TrailingOrderManager

KEY = (123, 'BTC/EUR', 'buy-cycle')
CID = 'a' * 32

def components():
    positions, routes, dispatch, observations, followups = (Mock() for _ in range(5))
    positions.get.return_value = {'status':'SELL_PENDING','volume':'0.002','sell_intent_id':'intent-cycle'}
    routes.get.return_value = 'TRAILING'
    dispatch.reserve_once.return_value = (True, {'client_order_id':CID})
    dispatch.get.return_value = {'state':'ACKNOWLEDGED','sell_txid':'sell-cycle'}
    observations.get.return_value = {'status':'FILLED','sell_txid':'sell-cycle','filled':'0.002','remaining':'0'}
    followups.reserve_once.side_effect = [(True, {'sell_txid':'sell-cycle'}),(False, {'sell_txid':'sell-cycle'})]
    return positions,routes,dispatch,observations,followups

def test_full_fill_reserves_one_followup_without_sending_buy():
    positions,routes,dispatch,observations,followups = components()
    sender = Mock(return_value='sell-cycle')
    manager = TrailingOrderManager(positions,routes,dispatch,userref=123,symbol='BTC/EUR',submit=sender)
    assert manager.dispatch_pending(KEY[2]) == 'ACKNOWLEDGED'
    gate = TrailingFollowupGate(dispatch=dispatch,observations=observations,reservations=followups)
    assert gate.reserve_verified(*KEY,D('0.002'))[0] is True
    assert gate.reserve_verified(*KEY,D('0.002'))[0] is False
    sender.assert_called_once_with(D('0.002'),CID)
    assert followups.reserve_once.call_count == 2

def test_partial_fill_blocks_followup():
    positions,routes,dispatch,observations,followups = components()
    observations.get.return_value['filled']='0.001'
    observations.get.return_value['remaining']='0.001'
    gate=TrailingFollowupGate(dispatch=dispatch,observations=observations,reservations=followups)
    with pytest.raises(ValueError,match='Unverified'):
        gate.reserve_verified(*KEY,D('0.002'))
    followups.reserve_once.assert_not_called()

def test_unconfirmed_order_blocks_followup():
    positions,routes,dispatch,observations,followups = components()
    observations.get.return_value['status']='OPEN'
    gate=TrailingFollowupGate(dispatch=dispatch,observations=observations,reservations=followups)
    with pytest.raises(ValueError,match='not confirmed'):
        gate.reserve_verified(*KEY,D('0.002'))
    followups.reserve_once.assert_not_called()
