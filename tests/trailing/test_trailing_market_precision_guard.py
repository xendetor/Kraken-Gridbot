"""Fail-closed market quantity checks; exchange is always mocked."""
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from infinity_grid.services.trailing_market_sender import make_market_sender

CID = 'a' * 32


def test_precision_change_blocks_before_kraken():
    api = Mock()
    sender = make_market_sender(api, enabled=True, dry_run=False,
                                truncate_volume=lambda x: x - D('0.00000001'))
    with pytest.raises(ValueError, match='precision'):
        sender(D('0.002'), CID)
    api.create_order.assert_not_called()


def test_exact_volume_preserved():
    api = Mock()
    api.create_order.return_value = SimpleNamespace(txid='tx-1')
    sender = make_market_sender(api, enabled=True, dry_run=False,
                                truncate_volume=lambda x: x)
    assert sender(D('0.002'), CID) == 'tx-1'
    api.create_order.assert_called_once()


def test_precision_rounding_up_blocks():
    api = Mock()
    sender = make_market_sender(api, enabled=True, dry_run=False,
                                truncate_volume=lambda x: x + D('0.00000001'))
    with pytest.raises(ValueError):
        sender(D('0.002'), CID)
    api.create_order.assert_not_called()
