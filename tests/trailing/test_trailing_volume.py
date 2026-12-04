from decimal import Decimal as D
import pytest
from infinity_grid.services.trailing_volume import sellable_volume


def calculate(**overrides):
    values = dict(executed_base=D('0.002'), base_fee=D('0'),
                  available_base=D('0.01'), minimum_volume=D('0.0001'),
                  truncate_volume=lambda x: str(x.quantize(D('0.00000001'))))
    values.update(overrides)
    return sellable_volume(**values)


def test_fee_paid_in_quote_does_not_reduce_btc_volume():
    assert calculate() == D('0.00200000')


def test_fee_paid_in_base_reduces_sellable_btc():
    assert calculate(base_fee=D('0.000003')) == D('0.00199700')


def test_insufficient_available_balance_fails_closed():
    with pytest.raises(ValueError, match='below position'):
        calculate(available_base=D('0.001'))


def test_truncation_cannot_increase_volume():
    with pytest.raises(ValueError, match='increased'):
        calculate(truncate_volume=lambda x: '0.003')


def test_exchange_minimum_enforced():
    with pytest.raises(ValueError, match='minimum'):
        calculate(minimum_volume=D('0.01'))


def test_unknown_base_fee_is_not_silently_assumed_zero():
    with pytest.raises(ValueError, match='finite Decimal'):
        calculate(base_fee=None)
