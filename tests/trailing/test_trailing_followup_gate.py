from decimal import Decimal as D
from unittest.mock import Mock
import pytest
from sqlalchemy import create_engine
from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
from infinity_grid.infrastructure.trailing_reconciliation_store import TrailingReconciliationStore
from infinity_grid.infrastructure.trailing_followup_reservation import TrailingFollowupReservation
from infinity_grid.services.trailing_order_reconciliation import Reconciliation
from infinity_grid.services.trailing_followup_gate import TrailingFollowupGate

KEY = (123, 'BTC/EUR', 'buy-1')

@pytest.fixture
def setup(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'followup.sqlite3').as_posix()}")
    dispatch = TrailingDispatchStore(engine); dispatch.init_schema()
    observations = TrailingReconciliationStore(engine); observations.init_schema()
    reservations = TrailingFollowupReservation(engine); reservations.init_schema()
    dispatch.reserve_once(*KEY, 'intent-1')
    gate = TrailingFollowupGate(dispatch=dispatch, observations=observations, reservations=reservations)
    try:
        yield gate, observations, reservations
    finally:
        engine.dispose()

def test_filled_creates_one_durable_followup(setup):
    gate, observations, reservations = setup
    observations.record(*KEY, Reconciliation('FILLED', 'sell-1', D('0.002'), D('0')))
    first, row = gate.reserve_verified(*KEY, D('0.002'))
    assert first and row['sell_txid'] == 'sell-1'
    assert gate.reserve_verified(*KEY, D('0.002')) == (False, row)

def test_partial_and_lookup_failure_block(setup):
    gate, observations, reservations = setup
    for result in (Reconciliation('PARTIAL_OPEN', 'sell-1', D('0.001'), D('0.001')),
                   Reconciliation('LOOKUP_FAILED')):
        observations.record(*KEY, result)
        with pytest.raises(ValueError, match='not confirmed filled'):
            gate.reserve_verified(*KEY, D('0.002'))
    assert reservations.get(*KEY) is None

def test_wrong_quantity_blocks(setup):
    gate, observations, reservations = setup
    observations.record(*KEY, Reconciliation('FILLED', 'sell-1', D('0.001'), D('0')))
    with pytest.raises(ValueError, match='Unverified'):
        gate.reserve_verified(*KEY, D('0.002'))
    assert reservations.get(*KEY) is None
