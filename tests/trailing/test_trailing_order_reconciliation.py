from decimal import Decimal as D
from unittest.mock import Mock

import pytest
from infinity_grid.services.trailing_order_reconciliation import reconcile

CID = "da8e4ad59b78481c93e589746b0cf91f"
VOLUME = D("0.00195")


def row(status, filled, **overrides):
    return dict({"status": status, "vol": str(VOLUME), "vol_exec": filled,
                 "descr": {"type": "sell", "pair": "XBTEUR"},
                 "cl_ord_id": "da8e4ad5-9b78-481c-93e5-89746b0cf91f"}, **overrides)


def check(open_rows, closed_rows, known_txid=None):
    fetch_open, fetch_closed = Mock(return_value=open_rows), Mock(return_value=closed_rows)
    result = reconcile(client_order_id=CID, expected_volume=VOLUME, pair_aliases={"XBTEUR"},
                       read_open=fetch_open, read_closed=fetch_closed, known_txid=known_txid)
    fetch_open.assert_called_once_with(CID)
    fetch_closed.assert_called_once_with(CID)
    return result


def test_filled_order_found_in_history():
    result = check({}, {"sell-1": row("closed", str(VOLUME))})
    assert (result.status, result.txid, result.remaining) == ("FILLED", "sell-1", D("0"))


@pytest.mark.parametrize("status,label", [("open", "PARTIAL_OPEN"), ("canceled", "TERMINAL_UNFILLED")])
def test_partial_fill_tracks_remaining(status, label):
    active = {"sell-1": row(status, "0.00100")}
    result = check(active, {}) if status == "open" else check({}, active)
    assert (result.status, result.filled, result.remaining) == (label, D("0.00100"), D("0.00095"))


def test_open_to_closed_between_reads():
    result = check({"sell-1": row("open", "0.00100")},
                   {"sell-1": row("closed", str(VOLUME))})
    assert result.status == "FILLED"


def test_missing_order_stays_unresolved():
    assert check({}, {}).status == "NOT_FOUND"


def test_multiple_matches_or_conflicting_txid_stay_unresolved():
    data = {"sell-1": row("closed", str(VOLUME))}
    assert check({"sell-2": row("open", "0")}, data).status == "AMBIGUOUS"
    assert check({}, data, known_txid="sell-2").status == "AMBIGUOUS"


def test_missing_identity_or_wrong_side_stays_unresolved():
    assert check({}, {"sell-1": row("closed", str(VOLUME), cl_ord_id=None)}).status == "AMBIGUOUS"
    assert check({}, {"sell-1": row("closed", str(VOLUME), descr={"pair": "XBTEUR", "type": "buy"})}).status == "AMBIGUOUS"


def test_lookup_failure_stays_unresolved():
    result = reconcile(client_order_id=CID, expected_volume=VOLUME, pair_aliases={"XBTEUR"},
                       read_open=Mock(return_value={}), read_closed=Mock(side_effect=TimeoutError))
    assert result.status == "LOOKUP_FAILED" and result.txid is None
