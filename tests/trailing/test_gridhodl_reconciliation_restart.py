"""GridHODL constructor + persisted dispatch + mocked Kraken restart test.
No live exchange calls, no order submissions, no production database.
"""
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
from infinity_grid.infrastructure.trailing_reconciliation_store import TrailingReconciliationStore
from infinity_grid.services.trailing_reconciliation_runner import TrailingReconciliationRunner
from infinity_grid.strategies.grid_base import GridStrategyBase
from infinity_grid.strategies.grid_hodl import GridHODLStrategy

KEY = (123, 'BTC/EUR', 'test-buy')
VOLUME = D('0.001997')


def fake_base_init(self, config, event_bus, state_machine, db):
    self._config = config


def test_restart_recovers_filled_order_without_resubmission(tmp_path):
    url = f"sqlite:///{(tmp_path / 'restart.sqlite3').as_posix()}"
    config = NS(dry_run=False, exchange='kraken', base_currency='BTC',
                quote_currency='EUR', userref=123)
    with patch.object(GridStrategyBase, '__init__', fake_base_init):
        engine = create_engine(url)
        try:
            first = GridHODLStrategy(config, None, None, NS(engine=engine))
            first._trailing_sell_routes.reserve(*KEY, requested='TRAILING',
                                                 volume=VOLUME, target_price=D('51500'))
            processor = first._trailing_price_processor
            assert processor.on_price(D('52000')) == 1
            assert processor.on_price(D('51740')) == 0
            assert processor.on_price(D('51480')) == 1
            position = TrailingPositionStore(engine).get(*KEY)
            intent = position['sell_intent_id']
            dispatch = TrailingDispatchStore(engine)
            dispatch.init_schema()
            created, reservation = dispatch.reserve_once(*KEY, intent)
            assert created
            client_id = reservation['client_order_id']
        finally:
            engine.dispose()

        engine = create_engine(url)
        try:
            restarted = GridHODLStrategy(config, None, None, NS(engine=engine))
            assert restarted._trailing_price_processor.on_price(D('53000')) == 0
            assert not restarted._limit_sell_allowed(KEY[2])
            api = Mock()
            api.get_open_orders_by_client_id.return_value = {}
            api.get_closed_orders_by_client_id.return_value = {
                'kraken-sell-1': {
                    'cl_ord_id': client_id, 'status': 'closed',
                    'vol': str(VOLUME), 'vol_exec': str(VOLUME),
                    'descr': {'pair': 'XBTEUR', 'type': 'sell'},
                }
            }
            dispatch = TrailingDispatchStore(engine)
            results = TrailingReconciliationStore(engine)
            results.init_schema()
            runner = TrailingReconciliationRunner(
                dispatch=dispatch, results=results, rest_api=api,
                userref=123, symbol='BTC/EUR',
            )
            observed = runner.check_reserved(KEY[2], VOLUME)
            assert observed.status == 'FILLED'
            assert observed.txid == 'kraken-sell-1'
            assert results.get(*KEY)['status'] == 'FILLED'
            assert dispatch.reserve_once(*KEY, intent) == (False, reservation)
            assert TrailingPositionStore(engine).get(*KEY)['status'] == 'SELL_PENDING'
            api.get_open_orders_by_client_id.assert_called_once_with(client_id)
            api.get_closed_orders_by_client_id.assert_called_once_with(client_id)
            api.create_order.assert_not_called()
            api.cancel_order.assert_not_called()
        finally:
            engine.dispose()
