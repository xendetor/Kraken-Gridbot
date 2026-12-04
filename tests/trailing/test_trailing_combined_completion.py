from decimal import Decimal as D
import pytest
from infinity_grid.services.trailing_combined_completion import SellLeg, verify_combined_completion as verify


def leg(cid, txid, status, filled, remaining='0'):
    return SellLeg(cid, txid, status, D(filled), D(remaining))


def test_full_maker():
    assert verify(D('0.002'), leg('maker', 'tx1', 'FILLED', '0.002'))


def test_partial_maker_and_full_taker():
    assert verify(D('0.002'), leg('maker', 'tx1', 'CANCELLED_CONFIRMED', '0.0008', '0.0012'), leg('taker', 'tx2', 'FILLED', '0.0012'))

@pytest.mark.parametrize('maker,taker', [
    (leg('m','tx1','PARTIAL_OPEN','0.0008','0.0012'), leg('t','tx2','FILLED','0.0012')),
    (leg('m','tx1','CANCELLED_CONFIRMED','0.0008','0.0012'), leg('t','tx2','UNKNOWN','0.0012')),
    (leg('m','tx1','CANCELLED_CONFIRMED','0.0008','0.0012'), leg('t','tx2','FILLED','0.0011')),
    (leg('m','tx1','CANCELLED_CONFIRMED','0.0008','0.0012'), leg('m','tx2','FILLED','0.0012')),
    (leg('m','tx1','CANCELLED_CONFIRMED','0.0008','0.0012'), leg('t','tx1','FILLED','0.0012')),
])
def test_reject_unsafe(maker,taker):
    with pytest.raises(ValueError):
        verify(D('0.002'), maker, taker)


def test_reject_nonfinite():
    with pytest.raises(ValueError):
        verify(D('NaN'), leg('m','tx1','FILLED','0.002'))

