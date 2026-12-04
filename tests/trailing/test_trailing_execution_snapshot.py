from decimal import Decimal as D
import pytest
from infinity_grid.services.trailing_execution_snapshot import evaluate_buy_snapshot


def evidence():
    buy = 'BUY-123'
    order = {buy: {'status': 'closed', 'vol_exec': '0.002',
                   'descr': {'type': 'buy', 'pair': 'XBTEUR'},
                   'trades': ['T1', 'T2']}}
    trades = {'T1': {'ordertxid': buy, 'pair': 'XBTEUR', 'type': 'buy', 'vol': '0.0012'},
              'T2': {'ordertxid': buy, 'pair': 'XBTEUR', 'type': 'buy', 'vol': '0.0008'}}
    ledgers = {'L1': {'refid': 'T1', 'type': 'trade', 'asset': 'XXBT', 'fee': '0.000002'},
               'L2': {'refid': 'T2', 'type': 'trade', 'asset': 'XXBT', 'fee': '0.000001'}}
    return dict(buy_txid=buy, order_response=order, trades_response=trades,
                ledger_entries=ledgers, ledger_complete=True,
                available_unreserved_base=D('0.01'), minimum_volume=D('0.0001'),
                truncate_volume=lambda x: str(x.quantize(D('0.00000001'))))


def test_complete_buy_snapshot():
    result = evaluate_buy_snapshot(**evidence())
    assert result['sellable_base'] == D('0.00199700')
    assert result['base_fee'] == D('0.000003')


def test_incomplete_ledger_blocks():
    data = evidence(); data['ledger_complete'] = False
    with pytest.raises(ValueError, match='not confirmed complete'):
        evaluate_buy_snapshot(**data)


def test_mismatched_trade_blocks():
    data = evidence(); data['trades_response']['T2']['ordertxid'] = 'OTHER'
    with pytest.raises(ValueError, match='identity mismatch'):
        evaluate_buy_snapshot(**data)


def test_balance_shortfall_blocks():
    data = evidence(); data['available_unreserved_base'] = D('0.001')
    with pytest.raises(ValueError, match='below position'):
        evaluate_buy_snapshot(**data)
