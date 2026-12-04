from decimal import Decimal as D
import pytest
from infinity_grid.services.trailing_fee_allocation import allocate_base_fee

BUY = 'BUY-123'
IDS = ['TRADE-001', 'TRADE-002']


def sample(asset='ZEUR'):
    trades = {
        'TRADE-001': {'ordertxid': BUY, 'pair': 'XBTEUR', 'type': 'buy', 'vol': '0.0012'},
        'TRADE-002': {'ordertxid': BUY, 'pair': 'XBTEUR', 'type': 'buy', 'vol': '0.0008'},
    }
    fees = ('0.000002', '0.000001') if asset == 'XXBT' else ('0.48', '0.32')
    ledgers = {
        f'L{i}': {'refid': trade_id, 'type': 'trade', 'asset': asset, 'fee': fee}
        for i, (trade_id, fee) in enumerate(zip(IDS, fees))
    }
    return trades, ledgers


def calculate(trades, ledgers, trade_ids=IDS):
    return allocate_base_fee(buy_txid=BUY, trade_ids=trade_ids,
                             trades=trades, ledgers=ledgers,
                             expected_executed=D('0.002'))


def test_quote_fees_leave_base_untouched():
    assert calculate(*sample('ZEUR')) == 0


def test_base_fees_are_subtracted():
    assert calculate(*sample('XXBT')) == D('0.000003')


def test_duplicate_trade_ids_rejected():
    with pytest.raises(ValueError, match='duplicated'):
        calculate(*sample(), trade_ids=['TRADE-001', 'TRADE-001'])


def test_missing_fee_evidence_rejected():
    trades, ledgers = sample()
    del ledgers['L1']
    with pytest.raises(ValueError, match='incomplete'):
        calculate(trades, ledgers)


def test_ambiguous_duplicate_fee_entries_rejected():
    trades, ledgers = sample()
    ledgers['EXTRA'] = dict(ledgers['L0'])
    with pytest.raises(ValueError, match='ambiguous'):
        calculate(trades, ledgers)


def test_unknown_currency_rejected():
    with pytest.raises(ValueError, match='Unknown'):
        calculate(*sample('USD'))


def test_wrong_order_rejected():
    trades, ledgers = sample()
    trades['TRADE-002']['ordertxid'] = 'OTHER'
    with pytest.raises(ValueError, match='identity'):
        calculate(trades, ledgers)


def test_volume_mismatch_rejected():
    trades, ledgers = sample()
    trades['TRADE-002']['vol'] = '0.0007'
    with pytest.raises(ValueError, match='volume mismatch'):
        calculate(trades, ledgers)
