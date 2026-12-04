from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
from infinity_grid.infrastructure.trailing_reconciliation_store import TrailingReconciliationStore
from infinity_grid.services.trailing_reconciliation_runner import TrailingReconciliationRunner

KEY = (123, "BTC/EUR", "buy-1")
VOLUME = D("0.002")


def test_runner_persists_observation_and_never_unlocks(tmp_path):
    path = tmp_path / "restart.sqlite3"
    url = f"sqlite:///{path.as_posix()}"
    engine = create_engine(url)
    try:
        dispatch = TrailingDispatchStore(engine)
        dispatch.init_schema()
        _, reservation = dispatch.reserve_once(*KEY, "intent-1")
        results = TrailingReconciliationStore(engine)
        results.init_schema()
        cid = reservation["client_order_id"]
        rest = Mock()
        rest.get_open_orders_by_client_id.return_value = {}
        rest.get_closed_orders_by_client_id.return_value = {
            "sell-1": {"cl_ord_id": cid, "status": "closed", "vol": "0.002",
                       "vol_exec": "0.002", "descr": {"pair": "XBTEUR", "type": "sell"}}
        }
        runner = TrailingReconciliationRunner(
            dispatch=dispatch, results=results, rest_api=rest,
            userref=123, symbol="BTC/EUR")
        observed = runner.check_reserved(KEY[2], VOLUME)
        assert observed.status == "FILLED"
        assert results.get(*KEY)["status"] == "FILLED"
        assert dispatch.get(*KEY) == reservation
        rest.get_open_orders_by_client_id.assert_called_once_with(cid)
        rest.get_closed_orders_by_client_id.assert_called_once_with(cid)
    finally:
        engine.dispose()

    engine = create_engine(url)
    try:
        dispatch = TrailingDispatchStore(engine)
        results = TrailingReconciliationStore(engine)
        assert results.get(*KEY)["status"] == "FILLED"
        assert dispatch.reserve_once(*KEY, "intent-1") == (False, reservation)
    finally:
        engine.dispose()


def test_lookup_failure_is_recorded_without_unlocking(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'fail.sqlite3').as_posix()}")
    try:
        dispatch = TrailingDispatchStore(engine)
        dispatch.init_schema()
        _, reservation = dispatch.reserve_once(*KEY, "intent-1")
        results = TrailingReconciliationStore(engine)
        results.init_schema()
        rest = Mock()
        rest.get_open_orders_by_client_id.side_effect = TimeoutError("offline")
        runner = TrailingReconciliationRunner(
            dispatch=dispatch, results=results, rest_api=rest,
            userref=123, symbol="BTC/EUR")
        assert runner.check_reserved(KEY[2], VOLUME).status == "LOOKUP_FAILED"
        assert results.get(*KEY)["status"] == "LOOKUP_FAILED"
        assert dispatch.get(*KEY) == reservation
    finally:
        engine.dispose()


def test_no_reservation_means_no_api_calls(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'empty.sqlite3').as_posix()}")
    try:
        dispatch = TrailingDispatchStore(engine)
        dispatch.init_schema()
        results = TrailingReconciliationStore(engine)
        results.init_schema()
        rest = Mock()
        runner = TrailingReconciliationRunner(
            dispatch=dispatch, results=results, rest_api=rest,
            userref=123, symbol="BTC/EUR")
        with pytest.raises(ValueError, match="No dispatch reservation"):
            runner.check_reserved(KEY[2], VOLUME)
        rest.assert_not_called()
    finally:
        engine.dispose()
