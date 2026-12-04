from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

from sqlalchemy import create_engine

from infinity_grid.infrastructure.trailing_attempt_ledger import (
    TrailingAttemptLedger,
)
from infinity_grid.infrastructure.trailing_cancel_attestation import (
    TrailingCancelAttestationStore,
)
from infinity_grid.infrastructure.trailing_taker_reservation import (
    TakerReservationGate,
)
from infinity_grid.services.trailing_cancel_handoff import (
    HandoffAssessment,
)


def test_parallel_taker_reservation(tmp_path):
    database = tmp_path / "parallel.sqlite3"

    engine = create_engine(
        f"sqlite:///{database.as_posix()}",
        connect_args={"timeout": 10},
    )

    try:
        maker = TrailingAttemptLedger(engine)
        maker.init_schema()

        attestation = TrailingCancelAttestationStore(engine)
        attestation.init_schema()

        gate = TakerReservationGate(engine, maker, attestation)
        gate.init_schema()

        key = (123, "BTC/EUR", "test-buy")

        _, maker_order = maker.reserve_maker(
            *key,
            "maker-intent",
            Decimal("0.002"),
        )

        attestation.record(
            *key,
            maker_txid="maker-order-123",
            maker_client_id=maker_order["client_order_id"],
            assessment=HandoffAssessment(
                "CANCEL_CONFIRMED",
                Decimal("0.0012"),
                Decimal("0.0008"),
            ),
        )

        barrier = Barrier(2)

        def reserve():
            barrier.wait(timeout=5)
            return gate.reserve_once(*key)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(reserve)
                for _ in range(2)
            ]

            results = [
                future.result(timeout=15)
                for future in futures
            ]

        created = [result for result in results if result[0]]
        existing = [result for result in results if not result[0]]

        assert len(created) == 1
        assert len(existing) == 1

        assert (
            created[0][1]["client_order_id"]
            == existing[0][1]["client_order_id"]
        )

        assert gate.get(*key) is not None

    finally:
        engine.dispose()