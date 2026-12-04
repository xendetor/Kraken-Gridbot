from decimal import Decimal as D
import pytest
from sqlalchemy import create_engine
from infinity_grid.infrastructure.trailing_cancel_attestation import TrailingCancelAttestationStore
from infinity_grid.infrastructure.trailing_attempt_ledger import TrailingAttemptLedger
from infinity_grid.services.trailing_cancel_handoff import HandoffAssessment

KEY = (123, "BTC/EUR", "buy-1")


def test_cancellation_survives_restart_but_taker_remains_disabled(tmp_path):
    url = f"sqlite:///{(tmp_path / 'cancel.sqlite3').as_posix()}"
    engine = create_engine(url)
    try:
        attempts = TrailingAttemptLedger(engine)
        attempts.init_schema()
        _, maker = attempts.reserve_maker(*KEY, "intent-1", D("0.002"))
        store = TrailingCancelAttestationStore(engine)
        store.init_schema()
        assert store.record(*KEY, maker_txid="maker-txid",
            maker_client_id=maker["client_order_id"],
            assessment=HandoffAssessment("CANCEL_CONFIRMED", D("0.0012"), D("0.0008")))
        assert not store.record(*KEY, maker_txid="maker-txid",
            maker_client_id=maker["client_order_id"],
            assessment=HandoffAssessment("CANCEL_CONFIRMED", D("0.0012"), D("0.0008")))
    finally:
        engine.dispose()
    engine = create_engine(url)
    try:
        store = TrailingCancelAttestationStore(engine)
        assert store.get(*KEY)["remaining"] == "0.0012"
        attempts = TrailingAttemptLedger(engine)
        with pytest.raises(RuntimeError, match="TAKER_DISABLED"):
            attempts.reserve_taker(*KEY, "intent-2", D("0.0012"))
        assert attempts.get(*KEY, "TAKER") is None
    finally:
        engine.dispose()


def test_conflicting_or_invalid_attestation_is_rejected(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'cancel.sqlite3').as_posix()}")
    try:
        store = TrailingCancelAttestationStore(engine)
        store.init_schema()
        store.record(*KEY, maker_txid="maker-1", maker_client_id="client-1",
                     assessment=HandoffAssessment("BLOCKED"))
        with pytest.raises(ValueError, match="Conflicting Maker"):
            store.record(*KEY, maker_txid="maker-2", maker_client_id="client-1",
                         assessment=HandoffAssessment("BLOCKED"))
        with pytest.raises(ValueError, match="Invalid cancellation"):
            store.record(*KEY, maker_txid="maker-1", maker_client_id="client-1",
                         assessment=HandoffAssessment("CANCEL_CONFIRMED", D("NaN"), D("0")))
    finally:
        engine.dispose()
