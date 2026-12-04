"""Fail-closed, atomic Taker reservation from persisted Maker evidence.

Prototype only: no Kraken API calls, no order execution. The cancellation
attestation must be written by a trusted reconciler, never by user input.
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4
from sqlalchemy import Column, Integer, MetaData, Table, Text, select


class TakerReservationGate:
    def __init__(self, engine, maker_attempts, cancel_attestations):
        self.engine = engine
        self.maker = maker_attempts.table
        self.attestation = cancel_attestations.table
        self.metadata = MetaData()
        self.table = Table(
            "trailing_taker_reservations", self.metadata,
            Column("userref", Integer, primary_key=True, autoincrement=False),
            Column("symbol", Text, primary_key=True),
            Column("buy_txid", Text, primary_key=True),
            Column("maker_client_id", Text, nullable=False),
            Column("maker_txid", Text, nullable=False),
            Column("client_order_id", Text, nullable=False, unique=True),
            Column("volume", Text, nullable=False),
            Column("state", Text, nullable=False),
            Column("created_at", Text, nullable=False),
        )

    def init_schema(self):
        self.metadata.create_all(self.engine)

    @staticmethod
    def _key(table, userref, symbol, buy_txid):
        c = table.c
        return (c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid)

    def get(self, userref, symbol, buy_txid):
        with self.engine.connect() as conn:
            row = conn.execute(select(self.table).where(
                *self._key(self.table, userref, symbol, buy_txid)
            )).mappings().one_or_none()
            return None if row is None else dict(row)

    def reserve_once(self, userref, symbol, buy_txid):
        """Return (newly_reserved, row). Never submits/retries an order.

        Call from a single serialized worker per bot. PostgreSQL concurrency
        and transaction-isolation behavior require separate integration tests.
        """
        key = (userref, symbol, buy_txid)
        with self.engine.begin() as conn:
            existing = conn.execute(select(self.table).where(
                *self._key(self.table, *key)
            )).mappings().one_or_none()
            if existing is not None:
                return False, dict(existing)
            maker = conn.execute(select(self.maker).where(
                *self._key(self.maker, *key), self.maker.c.leg == "MAKER"
            )).mappings().one_or_none()
            proof = conn.execute(select(self.attestation).where(
                *self._key(self.attestation, *key)
            )).mappings().one_or_none()
            if maker is None or proof is None:
                raise ValueError("Missing Maker reservation or cancellation evidence")
            if (proof["status"] != "CANCEL_CONFIRMED" or
                maker["client_order_id"] != proof["maker_client_id"] or
                not proof["maker_txid"] or maker["state"] != "MAY_HAVE_SUBMITTED"):
                raise ValueError("Maker identity or cancellation evidence is not acceptable")
            try:
                volume = Decimal(proof["remaining"])
                filled = Decimal(proof["executed"])
                maker_volume = Decimal(maker["volume"])
            except (ValueError, TypeError, ArithmeticError):
                raise ValueError("Invalid volume evidence") from None
            if not all(x.is_finite() for x in (volume, filled, maker_volume)) or not (
                maker_volume > 0 and volume > 0 and filled >= 0 and
                volume + filled == maker_volume
            ):
                raise ValueError("Inconsistent Maker fill quantities")
            values = dict(userref=userref, symbol=symbol, buy_txid=buy_txid,
                maker_client_id=proof["maker_client_id"], maker_txid=proof["maker_txid"],
                client_order_id=uuid4().hex, volume=str(volume),
                state="MAY_HAVE_SUBMITTED", created_at=datetime.now(timezone.utc).isoformat())
            dialect = conn.dialect.name
            if dialect == "postgresql":
                from sqlalchemy.dialects.postgresql import insert
            elif dialect == "sqlite":
                from sqlalchemy.dialects.sqlite import insert
            else:
                raise RuntimeError(f"Unsupported database dialect: {dialect}")
            statement = insert(self.table).values(**values).on_conflict_do_nothing(
                index_elements=["userref", "symbol", "buy_txid"],
            )
            created = (
                conn.execute(
                    statement.returning(self.table.c.client_order_id)
                ).scalar_one_or_none()
                is not None
            )
        saved = self.get(*key)
        if saved is None:
            raise RuntimeError("Reservation state unknown: no dispatch permitted")
        if not created and (
            saved["maker_client_id"] != values["maker_client_id"]
            or saved["maker_txid"] != values["maker_txid"]
            or saved["volume"] != values["volume"]
        ):
            raise ValueError("Conflicting existing Taker reservation")
        return created, saved
