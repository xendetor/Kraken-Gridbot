from decimal import Decimal as D
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_buy_eligibility import TrailingBuyEligibility
from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.infrastructure.trailing_sell_route import TrailingSellRouteStore
from infinity_grid.services.trailing_buy_handoff import TrailingBuyHandoff

KEY = (123, 'BTC/EUR', 'new-buy')


def evidence():
    return dict(order_response={'new-buy': {'status': 'closed', 'vol_exec': '0.002',
                'descr': {'type': 'buy', 'pair': 'XBTEUR'}, 'trades': ['T1', 'T2']}},
        trades_response={'T1': {'ordertxid': 'new-buy', 'pair': 'XBTEUR', 'type': 'buy', 'vol': '0.0012'},
                         'T2': {'ordertxid': 'new-buy', 'pair': 'XBTEUR', 'type': 'buy', 'vol': '0.0008'}},
        ledger_entries={'L1': {'refid': 'T1', 'type': 'trade', 'asset': 'XXBT', 'fee': '0.000002'},
                        'L2': {'refid': 'T2', 'type': 'trade', 'asset': 'XXBT', 'fee': '0.000001'}},
        ledger_complete=True, available_unreserved_base=D('0.01'),
        minimum_volume=D('0.0001'),
        truncate_volume=lambda x: str(x.quantize(D('0.00000001'))),
        target_price=D('51500'))


def test_handoff_is_persistent_and_idempotent(tmp_path):
    url = f"sqlite:///{(tmp_path / 'handoff.sqlite3').as_posix()}"
    engine = create_engine(url)
    try:
        eligibility = TrailingBuyEligibility(engine); eligibility.init_schema()
        positions = TrailingPositionStore(engine)
        routes = TrailingSellRouteStore(positions); routes.init_schema()
        handoff = TrailingBuyHandoff(eligibility=eligibility, routes=routes)
        assert handoff.preview_and_register(enabled=False, userref=KEY[0], symbol=KEY[1],
                   buy_txid=KEY[2], **evidence()) == 'LIMIT'
        assert routes.get(*KEY) is None
        eligibility.mark_acknowledged_buy(*KEY, enabled_at_submit=True)
        assert handoff.preview_and_register(enabled=True, userref=KEY[0], symbol=KEY[1],
                   buy_txid=KEY[2], **evidence()) == 'TRAILING'
        row = positions.get(*KEY)
        assert row['status'] == 'WAITING' and D(row['volume']) == D('0.00199700')
        assert handoff.preview_and_register(enabled=True, userref=KEY[0], symbol=KEY[1],
                   buy_txid=KEY[2], **evidence()) == 'TRAILING'
    finally:
        engine.dispose()
    engine = create_engine(url)
    try:
        positions = TrailingPositionStore(engine)
        assert D(positions.get(*KEY)['volume']) == D('0.00199700')
    finally:
        engine.dispose()


def test_incomplete_evidence_never_registers(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'bad.sqlite3').as_posix()}")
    try:
        eligibility = TrailingBuyEligibility(engine); eligibility.init_schema()
        positions = TrailingPositionStore(engine)
        routes = TrailingSellRouteStore(positions); routes.init_schema()
        eligibility.mark_acknowledged_buy(*KEY, enabled_at_submit=True)
        handoff = TrailingBuyHandoff(eligibility=eligibility, routes=routes)
        data = evidence(); data['ledger_complete'] = False
        with pytest.raises(ValueError, match='not confirmed complete'):
            handoff.preview_and_register(enabled=True, userref=KEY[0],
                                         symbol=KEY[1], buy_txid=KEY[2], **data)
        assert routes.get(*KEY) is None
        assert positions.get(*KEY) is None
    finally:
        engine.dispose()
