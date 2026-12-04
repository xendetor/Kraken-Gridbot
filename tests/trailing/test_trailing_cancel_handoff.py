from decimal import Decimal as D
from infinity_grid.services.trailing_cancel_handoff import assess_maker_cancellation

CID = "da8e4ad59b78481c93e589746b0cf91f"
TXID = "TEST-MAKER-123"


def row(status="canceled", executed="0.0008"):
    return dict(txid=TXID, cl_ord_id=CID, status=status, vol="0.002",
                vol_exec=executed, descr={"pair": "XBTEUR", "type": "sell"})


def check(order):
    return assess_maker_cancellation(order=order, expected_txid=TXID,
        expected_client_id=CID, expected_volume=D("0.002"), pair_aliases={"XBTEUR"})


def test_partial_cancellation_has_exact_remaining():
    result = check(row())
    assert result.status == "CANCEL_CONFIRMED"
    assert result.remaining == D("0.0012")
    assert result.executed == D("0.0008")


def test_full_fill_has_no_remaining():
    result = check(row("closed", "0.002"))
    assert result.status == "MAKER_FILLED" and result.remaining == 0


def test_open_pending_or_expired_are_not_authorized():
    for status in ("open", "pending", "expired", "closed"):
        assert check(row(status)).status == "BLOCKED"


def test_missing_mismatched_and_invalid_records_are_blocked():
    assert check(None).status == "BLOCKED"
    for key, value in (("txid", "wrong"), ("cl_ord_id", "wrong"),
                       ("vol", "0.003"), ("vol_exec", "NaN")):
        record = row()
        record[key] = value
        assert check(record).status == "BLOCKED"
    record = row()
    record["descr"] = {"pair": "XBTEUR", "type": "buy"}
    assert check(record).status == "BLOCKED"
