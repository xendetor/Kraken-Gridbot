"""Persisted dispatch stays locked across uncertain Kraken observations.

Only SQLite and mocked Kraken responses are used. No order is sent to Kraken.
"""
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
from infinity_grid.infrastructure.trailing_followup_reservation import TrailingFollowupReservation
from infinity_grid.infrastructure.trailing_reconciliation_store import TrailingReconciliationStore
from infinity_grid.services.trailing_order_manager import TrailingOrderManager
from infinity_grid.services.trailing_market_sender import make_market_sender
from infinity_grid.services.trailing_reconciliation_runner import TrailingReconciliationRunner
from infinity_grid.services.trailing_followup_gate import TrailingFollowupGate

KEY = (123, 'BTC/EUR', 'buy-recovery')
VOLUME = D('0.002')


def setup_stores(engine):
    stores = [TrailingPositionStore(engine), TrailingDispatchStore(engine),
              TrailingReconciliationStore(engine), TrailingFollowupReservation(engine)]
    for store in stores:
        store.init_schema()
    return stores


@pytest.mark.parametrize('observation', ['LOOKUP_FAILED', 'NOT_FOUND', 'AMBIGUOUS', 'OPEN'])
def test_uncertain_lookup_never_releases_lock_or_reserves_followup(tmp_path, observation):
    url = f"sqlite:///{(tmp_path / 'recovery.sqlite3').as_posix()}"
    api = Mock()
    api.create_order.return_value = SimpleNamespace(txid='')
    api.get_open_orders_by_client_id.return_value = {}
    api.get_closed_orders_by_client_id.return_value = {}
    routes = Mock()
    routes.get.return_value = 'TRAILING'
    submit = make_market_sender(api, enabled=True, dry_run=False, truncate_volume=lambda x: x)
    engine = create_engine(url)
    try:
        positions, dispatch, observations, followups = setup_stores(engine)
        positions.register(*KEY, volume=VOLUME, target_price=D('52000'))
        for price in (D('52000'), D('54000'), D('53460')):
            row = positions.get(*KEY)
            assert positions.record_price(*KEY, price=price, expected_revision=row['revision'])
        manager = TrailingOrderManager(positions, routes, dispatch, userref=KEY[0], symbol=KEY[1], submit=submit)
        assert manager.dispatch_pending(KEY[2]) == 'UNCERTAIN'
        original = dispatch.get(*KEY)
        assert original['state'] == 'MAY_HAVE_SUBMITTED'
    finally:
        engine.dispose()

    engine = create_engine(url)
    try:
        positions, dispatch, observations, followups = setup_stores(engine)
        manager = TrailingOrderManager(positions, routes, dispatch, userref=KEY[0], symbol=KEY[1], submit=submit)
        assert manager.dispatch_pending(KEY[2]) == 'BLOCKED'
        api.create_order.assert_called_once()
        cid = original['client_order_id']
        if observation == 'LOOKUP_FAILED':
            api.get_open_orders_by_client_id.side_effect = RuntimeError('Kraken unavailable')
        elif observation == 'AMBIGUOUS':
            api.get_closed_orders_by_client_id.return_value = {'sell-1': {
                'cl_ord_id': cid, 'descr': {'type': 'buy', 'pair': 'XBTEUR'},
                'status': 'closed', 'vol': '0.002', 'vol_exec': '0.002',
            }}
        elif observation == 'OPEN':
            api.get_open_orders_by_client_id.return_value = {'sell-1': {
                'cl_ord_id': cid, 'descr': {'type': 'sell', 'pair': 'XBTEUR'},
                'status': 'open', 'vol': '0.002', 'vol_exec': '0',
            }}
        runner = TrailingReconciliationRunner(dispatch=dispatch, results=observations,
                                              rest_api=api, userref=KEY[0], symbol=KEY[1])
        result = runner.check_reserved(KEY[2], VOLUME)
        assert result.status == observation
        gate = TrailingFollowupGate(dispatch=dispatch, observations=observations, reservations=followups)
        with pytest.raises(ValueError, match='not confirmed filled'):
            gate.reserve_verified(*KEY, VOLUME)
        assert followups.get(*KEY) is None
        assert dispatch.get(*KEY) == original
        assert manager.dispatch_pending(KEY[2]) == 'BLOCKED'
        api.create_order.assert_called_once()
    finally:
        engine.dispose()
