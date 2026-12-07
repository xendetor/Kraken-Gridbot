"""Paket 1: no Kraken API, no market submission."""
from decimal import Decimal as D
import pytest
from infinity_grid.services.trailing_take_profit import TrailingPosition

def test_new_default_is_one_percent():
    assert TrailingPosition(D("52000")).distance == D("0.01")

def test_target_and_one_percent_trigger():
    p = TrailingPosition(D("52000"))
    assert p.on_price(D("51999")) == p
    p = p.on_price(D("52000")).on_price(D("54000"))
    assert p.stop_price == D("53460.00")
    assert not p.on_price(D("53730")).sell_triggered
    assert p.on_price(D("53460")).sell_triggered

def test_legacy_distance_remains_explicitly_supported():
    p = TrailingPosition(D("52000"), distance=D("0.005"))
    p = p.on_price(D("52000")).on_price(D("54000"))
    assert p.stop_price == D("53730.000")
    assert p.on_price(D("53730")).sell_triggered

@pytest.mark.parametrize("bad", [D("0"), D("-0.01"), D("1"), D("NaN")])
def test_bad_distance_rejected(bad):
    with pytest.raises(ValueError): TrailingPosition(D("52000"), distance=bad)
