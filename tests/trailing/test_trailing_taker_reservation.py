from decimal import Decimal as D
import pytest
from sqlalchemy import create_engine
from infinity_grid.infrastructure.trailing_attempt_ledger import TrailingAttemptLedger
from infinity_grid.infrastructure.trailing_cancel_attestation import TrailingCancelAttestationStore
from infinity_grid.services.trailing_cancel_handoff import HandoffAssessment
from infinity_grid.infrastructure.trailing_taker_reservation import TakerReservationGate

KEY = (123, "BTC/EUR", "buy-1")

@pytest.fixture
def setup(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'handoff.sqlite3').as_posix()}")
    maker = TrailingAttemptLedger(engine)
    maker.init_schema()
    attest = TrailingCancelAttestationStore(engine)
    attest.init_schema()
    gate = TakerReservationGate(engine, maker, attest)
    gate.init_schema()
    try:
        yield maker, attest, gate
    finally:
        engine.dispose()

def test_verified_partial_maker_fill_reserves_taker_only_once(setup):
    maker, attest, gate = setup
    _, attempt = maker.reserve_maker(*KEY, "maker-intent", D("0.002"))
    attest.record(*KEY, maker_txid="maker-txid", maker_client_id=attempt["client_order_id"],
        assessment=HandoffAssessment("CANCEL_CONFIRMED", D("0.0012"), D("0.0008")))
    fresh, reservation = gate.reserve_once(*KEY)
    assert fresh and D(reservation["volume"]) == D("0.0012")
    assert reservation["state"] == "MAY_HAVE_SUBMITTED"
    assert gate.reserve_once(*KEY) == (False, reservation)

def test_missing_or_unverified_evidence_blocks_taker(setup):
    maker, attest, gate = setup
    with pytest.raises(ValueError, match="Missing"):
        gate.reserve_once(*KEY)
    _, attempt = maker.reserve_maker(*KEY, "maker-intent", D("0.002"))
    attest.record(*KEY, maker_txid="maker-txid", maker_client_id=attempt["client_order_id"],
        assessment=HandoffAssessment("BLOCKED"))
    with pytest.raises(ValueError, match="not acceptable"):
        gate.reserve_once(*KEY)
    assert gate.get(*KEY) is None

def test_inconsistent_volume_blocks_taker(setup):
    maker, attest, gate = setup
    _, attempt = maker.reserve_maker(*KEY, "maker-intent", D("0.002"))
    attest.record(*KEY, maker_txid="maker-txid", maker_client_id=attempt["client_order_id"],
        assessment=HandoffAssessment("CANCEL_CONFIRMED", D("0.0019"), D("0.0008")))
    with pytest.raises(ValueError, match="Inconsistent"):
        gate.reserve_once(*KEY)

def test_taker_reservation_survives_restart(tmp_path):
    from sqlalchemy import create_engine

    path = tmp_path / "taker_restart.sqlite3"
    url = f"sqlite:///{path.as_posix()}"

    engine = create_engine(url)

    try:
        maker = TrailingAttemptLedger(engine)
        maker.init_schema()

        attest = TrailingCancelAttestationStore(engine)
        attest.init_schema()

        gate = TakerReservationGate(engine, maker, attest)
        gate.init_schema()

        _, attempt = maker.reserve_maker(
            *KEY,
            "maker-intent",
            D("0.002"),
        )

        attest.record(
            *KEY,
            maker_txid="maker-txid",
            maker_client_id=attempt["client_order_id"],
            assessment=HandoffAssessment(
                "CANCEL_CONFIRMED",
                D("0.0012"),
                D("0.0008"),
            ),
        )

        created, first = gate.reserve_once(*KEY)

        assert created is True

    finally:
        engine.dispose()

    engine = create_engine(url)

    try:
        maker = TrailingAttemptLedger(engine)
        attest = TrailingCancelAttestationStore(engine)
        gate = TakerReservationGate(engine, maker, attest)

        created, restored = gate.reserve_once(*KEY)

        assert created is False
        assert restored == first

    finally:
        engine.dispose()

