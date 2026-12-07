"""Service-level integration scenario with simulated Kraken and temporary SQLite.

NO real Kraken calls. NO GridHODL event-loop integration or real order submission.
This test composes the existing modules and checks their contracts. It does
not certify production trading or authorize a Taker order.
"""
from decimal import Decimal as D
from unittest.mock import Mock

from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_buy_eligibility import TrailingBuyEligibility
from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.infrastructure.trailing_sell_route import TrailingSellRouteStore
from infinity_grid.infrastructure.trailing_attempt_ledger import TrailingAttemptLedger
from infinity_grid.infrastructure.trailing_cancel_attestation import TrailingCancelAttestationStore
from infinity_grid.infrastructure.trailing_taker_reservation import TakerReservationGate
from infinity_grid.services.trailing_route_selector import TrailingRouteSelector
from infinity_grid.services.trailing_price_processor import TrailingPriceProcessor
from infinity_grid.services.maker_taker_policy import MakerTakerPolicy, Phase, Action
from infinity_grid.services.trailing_cancel_handoff import assess_maker_cancellation


KEY1 = (123, "BTC/EUR", "new-buy-1")
KEY2 = (123, "BTC/EUR", "new-buy-2")
OLD = (123, "BTC/EUR", "old-buy")


def test_two_independent_grid_positions_maker_then_taker_handoff(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'grid-flow.sqlite3').as_posix()}")
    kraken = Mock()
    try:
        eligibility = TrailingBuyEligibility(engine)
        eligibility.init_schema()
        positions = TrailingPositionStore(engine)
        routes = TrailingSellRouteStore(positions)
        routes.init_schema()
        attempts = TrailingAttemptLedger(engine)
        attempts.init_schema()
        attestations = TrailingCancelAttestationStore(engine)
        attestations.init_schema()
        taker_gate = TakerReservationGate(engine, attempts, attestations)
        taker_gate.init_schema()
        selector = TrailingRouteSelector(eligibility, routes)
        processor = TrailingPriceProcessor(positions, userref=123, symbol="BTC/EUR")
        policy = MakerTakerPolicy()

        # Existing buys stay LIMIT. Two newly acknowledged buys are eligible.
        assert selector.select(*OLD, D("0.002"), D("51250")) == "LIMIT"
        for key in (KEY1, KEY2):
            assert eligibility.mark_acknowledged_buy(*key, enabled_at_submit=True)
        assert selector.select(*KEY1, D("0.002"), D("51500")) == "TRAILING"
        assert selector.select(*KEY2, D("0.0021"), D("52500")) == "TRAILING"
        assert positions.get(*OLD) is None

        # Both have their own target and peak; only first is activated.
        assert processor.on_price(D("51500")) == 1
        assert processor.on_price(D("52000")) == 1
        assert positions.get(*KEY2)["status"] == "WAITING"
        assert processor.on_price(D("51740")) == 0
        assert processor.on_price(D("51480")) == 1
        first = positions.get(*KEY1)
        assert first["status"] == "SELL_PENDING"
        assert positions.get(*KEY2)["status"] == "WAITING"
        assert policy.decide(phase=Phase.TRAILING, highest_price=D("52000"),
                             current_price=D("51740")) == Action.REQUEST_MAKER

        # Persist Maker intent BEFORE any simulated external submission.
        new, maker = attempts.reserve_maker(*KEY1, first["sell_intent_id"], D(first["volume"]))
        assert new and maker["state"] == "MAY_HAVE_SUBMITTED"
        kraken.create_maker.return_value = "maker-txid-1"
        kraken.create_maker(volume=D(first["volume"]), client_order_id=maker["client_order_id"], post_only=True)
        kraken.create_maker.assert_called_once()
        assert policy.decide(phase=Phase.MAKER_OPEN, highest_price=D("52000"),
                             current_price=D("51480"), maker_confirmed_open=True) == Action.REQUEST_CANCEL
        kraken.cancel_maker.return_value = {"count": 1}
        kraken.cancel_maker(txid="maker-txid-1")
        # A cancellation request alone cannot authorize a Taker reservation.
        assert attestations.get(*KEY1) is None
        assert taker_gate.get(*KEY1) is None

        # Trusted final Maker snapshot: partially filled and canceled.
        snapshot = {
            "txid": "maker-txid-1", "cl_ord_id": maker["client_order_id"],
            "status": "canceled", "vol": "0.002", "vol_exec": "0.0008",
            "descr": {"pair": "XBTEUR", "type": "sell"},
        }
        assessment = assess_maker_cancellation(
            order=snapshot, expected_txid="maker-txid-1",
            expected_client_id=maker["client_order_id"],
            expected_volume=D("0.002"), pair_aliases={"XBTEUR"},
        )
        assert assessment.status == "CANCEL_CONFIRMED"
        assert assessment.remaining == D("0.0012")
        assert policy.decide(phase=Phase.RECONCILING, highest_price=D("52000"),
                             current_price=D("51480"), cancellation_confirmed=True,
                             reconciliation_complete=True,
                             remaining_volume=assessment.remaining) == Action.PREPARE_TAKER
        attestations.record(*KEY1, maker_txid="maker-txid-1",
                            maker_client_id=maker["client_order_id"], assessment=assessment)
        fresh, taker = taker_gate.reserve_once(*KEY1)
        assert fresh and D(taker["volume"]) == D("0.0012")
        assert taker_gate.reserve_once(*KEY1) == (False, taker)
        assert attempts.get(*KEY1, "MAKER")["client_order_id"] == maker["client_order_id"]
        assert positions.get(*KEY2)["status"] == "WAITING"
        assert routes.get(*OLD) == "LIMIT"
        # No real Taker submission or GridHODL completion is implemented here.
        kraken.create_taker.assert_not_called()
    finally:
        engine.dispose()
