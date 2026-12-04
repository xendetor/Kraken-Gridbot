import os
import pytest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4
from sqlalchemy import create_engine, text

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


def test_postgresql_parallel_taker_reservation():
    url = os.environ.get("GRID_TEST_DATABASE_URL")

    if not url:
        pytest.skip(
            "PostgreSQL integration test requires GRID_TEST_DATABASE_URL"
        )

    engine = create_engine(url, pool_size=5)

    try:
        maker = TrailingAttemptLedger(engine)
        maker.init_schema()

        attestation = TrailingCancelAttestationStore(engine)
        attestation.init_schema()

        gate = TakerReservationGate(engine, maker, attestation)
        gate.init_schema()

        key = (999001, "BTC/EUR", f"postgres-test-{uuid4().hex}")

        # Testposition vorbereiten
        _, maker_order = maker.reserve_maker(
            *key,
            "postgres-maker-intent",
            Decimal("0.002"),
        )

        attestation.record(
            *key,
            maker_txid="postgres-maker-order",
            maker_client_id=maker_order["client_order_id"],
            assessment=HandoffAssessment(
                "CANCEL_CONFIRMED",
                Decimal("0.0012"),
                Decimal("0.0008"),
            ),
        )

        barrier = Barrier(2)

        def reserve():
            barrier.wait(timeout=10)
            return gate.reserve_once(*key)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(reserve)
                for _ in range(2)
            ]

            results = [
                future.result(timeout=20)
                for future in futures
            ]

        created = [result for result in results if result[0]]
        existing = [result for result in results if not result[0]]
        print("\n=== PARALLELE RESERVIERUNGEN ===")

        for index, result in enumerate(results, start=1):
            print(f"Aufruf {index}:")
            print(f"  Neu erstellt: {result[0]}")
            print(f"  Reservierung: {result[1]}")

        assert len(created) == 1
        assert len(existing) == 1

        assert (
            created[0][1]["client_order_id"]
            == existing[0][1]["client_order_id"]
        )

        with engine.connect() as conn:
            count = conn.execute(
                text(
                    "SELECT COUNT(*) FROM trailing_taker_reservations "
                    "WHERE userref = :userref "
                    "AND symbol = :symbol "
                    "AND buy_txid = :buy_txid"
                ),
                {
                    "userref": key[0],
                    "symbol": key[1],
                    "buy_txid": key[2],
                },
            ).scalar_one()

        assert count == 1

    finally:
        engine.dispose()
