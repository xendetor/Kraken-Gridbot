from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from infinity_grid.services.trailing_market_sender import make_market_sender

CID = 'a' * 32

def sender(api, **kw):
    return make_market_sender(api, truncate_volume=lambda x: x, **kw)

def test_disabled_by_default():
    api = Mock()
    with pytest.raises(RuntimeError, match='disabled'):
        sender(api)(D('0.002'), CID)
    api.create_order.assert_not_called()

def test_dry_run_never_submits():
    api = Mock()
    with pytest.raises(RuntimeError, match='disabled'):
        sender(api, enabled=True)(D('0.002'), CID)
    api.create_order.assert_not_called()

@pytest.mark.parametrize('volume', ['0', '-1', 'NaN', 'Infinity'])
def test_invalid_volume_never_submits(volume):
    api = Mock()
    with pytest.raises(ValueError):
        sender(api, enabled=True, dry_run=False)(D(volume), CID)
    api.create_order.assert_not_called()

def test_market_order_uses_only_client_id():
    api = Mock()
    api.create_order.return_value = SimpleNamespace(txid='kraken-order-1')
    result = sender(api, enabled=True, dry_run=False)(D('0.002'), CID)
    assert result == 'kraken-order-1'
    api.create_order.assert_called_once_with(ordertype='market', side='sell', volume=0.002,
        price=0, cl_ord_id=CID, validate=False)

def test_missing_acknowledgement_never_retries():
    api = Mock()
    api.create_order.return_value = SimpleNamespace(txid='')
    with pytest.raises(RuntimeError, match='Uncertain'):
        sender(api, enabled=True, dry_run=False)(D('0.002'), CID)
    api.create_order.assert_called_once()

def test_timeout_never_retries():
    api = Mock()
    api.create_order.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        sender(api, enabled=True, dry_run=False)(D('0.002'), CID)
    api.create_order.assert_called_once()

def test_invalid_id_never_submits():
    api = Mock()
    with pytest.raises(ValueError):
        sender(api, enabled=True, dry_run=False)(D('0.002'), 'bad')
    api.create_order.assert_not_called()

def test_precision_handler_required():
    api = Mock()
    with pytest.raises(RuntimeError, match='precision'):
        make_market_sender(api, enabled=True, dry_run=False)(D('0.002'), CID)
    api.create_order.assert_not_called()
