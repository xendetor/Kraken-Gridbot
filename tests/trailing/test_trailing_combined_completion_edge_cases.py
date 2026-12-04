"""Additional fail-closed tests; no Kraken or database access."""
from decimal import Decimal as D
import pytest
from infinity_grid.services.trailing_combined_completion import SellLeg, verify_combined_completion


def leg(cid='maker', tx='tx-maker', status='FILLED', filled='0.002', remaining='0'):
    return SellLeg(cid, tx, status, D(filled), D(remaining))


@pytest.mark.parametrize('volume', ['0', '-0.001', 'NaN', 'Infinity'])
def test_invalid_expected_volume_blocks(volume):
    with pytest.raises(ValueError):
        verify_combined_completion(D(volume), leg())


@pytest.mark.parametrize('filled,remaining', [('-0.001', '0'), ('NaN', '0'), ('Infinity', '0'), ('0.002', '-0.1'), ('0.002', 'NaN')])
def test_invalid_maker_amounts_block(filled, remaining):
    with pytest.raises(ValueError):
        verify_combined_completion(D('0.002'), leg(filled=filled, remaining=remaining))


def test_unconfirmed_maker_cannot_be_combined_with_filled_taker():
    with pytest.raises(ValueError):
        verify_combined_completion(D('0.002'), leg(status='ACKNOWLEDGED', filled='0.0008', remaining='0.0012'), leg('taker', 'tx-taker', 'FILLED', '0.0012'))


def test_cancelled_taker_cannot_complete_sale():
    with pytest.raises(ValueError):
        verify_combined_completion(D('0.002'), leg(status='CANCELLED_CONFIRMED', filled='0.0008', remaining='0.0012'), leg('taker', 'tx-taker', 'CANCELLED_CONFIRMED', '0.0012'))


def test_maker_filled_with_remaining_blocks():
    with pytest.raises(ValueError):
        verify_combined_completion(D('0.002'), leg(remaining='0.0001'))


def test_missing_order_identity_blocks():
    with pytest.raises(ValueError):
        verify_combined_completion(D('0.002'), leg(cid=''))
