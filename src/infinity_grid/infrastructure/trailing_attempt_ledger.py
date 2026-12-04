"""Durable one-time Maker/Taker attempt reservations; no exchange calls.

This ledger is independent of the legacy one-shot dispatch table. A Taker
attempt is allowed only after a separate, durable reconciliation attestation
for the Maker order. This is a prototype, NOT authorization for live trading.
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import Column, Integer, MetaData, Table, Text, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError


class TrailingAttemptLedger:
    def __init__(self, engine):
        self.engine = engine
        self.metadata = MetaData()
        self.table = Table(
            "trailing_order_attempts", self.metadata,
            Column("userref", Integer, primary_key=True, autoincrement=False),
            Column("symbol", Text, primary_key=True),
            Column("buy_txid", Text, primary_key=True),
            Column("leg", Text, primary_key=True),
            Column("intent_id", Text, nullable=False),
            Column("client_order_id", Text, nullable=False),
            Column("volume", Text, nullable=False),
            Column("state", Text, nullable=False),
            Column("kraken_txid", Text),
            Column("created_at", Text, nullable=False),
            UniqueConstraint("client_order_id"),
        )

    def init_schema(self):
        self.metadata.create_all(self.engine)

    def get(self, userref, symbol, buy_txid, leg):
        c = self.table.c
        with self.engine.connect() as conn:
            row = conn.execute(select(self.table).where(
                c.userref == userref, c.symbol == symbol,
                c.buy_txid == buy_txid, c.leg == leg,
            )).mappings().one_or_none()
            return dict(row) if row is not None else None

    def reserve_maker(self, userref, symbol, buy_txid, intent_id, volume):
        return self._reserve(userref, symbol, buy_txid, "MAKER", intent_id, volume)

    def reserve_taker(self, userref, symbol, buy_txid, intent_id, volume):
        """Intentionally disabled pending atomic Maker-cancel reconciliation.

        No external boolean such as 'canceled=True' is accepted as proof.
        """
        raise RuntimeError("TAKER_DISABLED: verified remaining-volume handoff not implemented")

    def _reserve(self, userref, symbol, buy_txid, leg, intent_id, volume):
        if not all(isinstance(x, str) and x.strip() for x in (symbol, buy_txid, intent_id)):
            raise ValueError("Missing identifiers")
        quantity = Decimal(str(volume))
        if not quantity.is_finite() or quantity <= 0:
            raise ValueError("Volume must be finite and positive")
        values = dict(userref=userref, symbol=symbol, buy_txid=buy_txid,
            leg=leg, intent_id=intent_id, client_order_id=uuid4().hex,
            volume=str(quantity), state="MAY_HAVE_SUBMITTED", kraken_txid=None,
            created_at=datetime.now(timezone.utc).isoformat())
        try:
            with self.engine.begin() as conn:
                conn.execute(self.table.insert().values(**values))
        except IntegrityError:
            existing = self.get(userref, symbol, buy_txid, leg)
            if existing is None:
                raise
            if existing["intent_id"] != intent_id or Decimal(existing["volume"]) != quantity:
                raise ValueError("Conflicting reservation for existing leg") from None
            return False, existing
        return True, self.get(userref, symbol, buy_txid, leg)
