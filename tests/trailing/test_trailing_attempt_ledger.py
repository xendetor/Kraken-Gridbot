from decimal import Decimal as D
import pytest
from sqlalchemy import create_engine
from infinity_grid.infrastructure.trailing_attempt_ledger import TrailingAttemptLedger

KEY = (123, "BTC/EUR", "buy-1")


def test_maker_reservation_persists_across_restart(tmp_path):
    url = f"sqlite:///{(tmp_path / 'attempts.sqlite3').as_posix()}"
    engine = create_engine(url)
    try:
        ledger = TrailingAttemptLedger(engine)
        ledger.init_schema()
        fresh, first = ledger.reserve_maker(*KEY, "intent-1", D("0.00195"))
        assert fresh and first["leg"] == "MAKER" and first["state"] == "MAY_HAVE_SUBMITTED"
        assert len(first["client_order_id"]) == 32
        assert ledger.reserve_maker(*KEY, "intent-1", D("0.00195")) == (False, first)
        with pytest.raises(ValueError, match="Conflicting"):
            ledger.reserve_maker(*KEY, "intent-2", D("0.00195"))
    finally:
        engine.dispose()
    engine = create_engine(url)
    try:
        ledger = TrailingAttemptLedger(engine)
        assert ledger.reserve_maker(*KEY, "intent-1", D("0.00195")) == (False, first)
    finally:
        engine.dispose()


def test_taker_is_fail_closed_even_after_maker_reservation(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'attempts.sqlite3').as_posix()}")
    try:
        ledger = TrailingAttemptLedger(engine)
        ledger.init_schema()
        ledger.reserve_maker(*KEY, "intent-1", D("0.002"))
        with pytest.raises(RuntimeError, match="TAKER_DISABLED"):
            ledger.reserve_taker(*KEY, "intent-2", D("0.001"))
        assert ledger.get(*KEY, "TAKER") is None
    finally:
        engine.dispose()


@pytest.mark.parametrize("quantity", ["0", "-1", "NaN", "Infinity"])
def test_invalid_volume_rejected(tmp_path, quantity):
    engine = create_engine(f"sqlite:///{(tmp_path / 'attempts.sqlite3').as_posix()}")
    try:
        ledger = TrailingAttemptLedger(engine)
        ledger.init_schema()
        with pytest.raises(ValueError):
            ledger.reserve_maker(*KEY, "intent-1", quantity)
    finally:
        engine.dispose()
