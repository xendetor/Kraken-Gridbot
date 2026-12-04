"""Persist verified Maker cancellation observations without authorizing Taker orders.

This is a test-only integration building block. An attestation is NOT a
permission to submit, and cannot release any existing dispatch reservation.
"""
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import Column, Integer, MetaData, Table, Text, select
from infinity_grid.services.trailing_cancel_handoff import HandoffAssessment


class TrailingCancelAttestationStore:
    def __init__(self, engine):
        self.engine = engine
        self.metadata = MetaData()
        self.table = Table(
            "trailing_cancel_attestations", self.metadata,
            Column("userref", Integer, primary_key=True, autoincrement=False),
            Column("symbol", Text, primary_key=True),
            Column("buy_txid", Text, primary_key=True),
            Column("maker_txid", Text, nullable=False),
            Column("maker_client_id", Text, nullable=False),
            Column("status", Text, nullable=False),
            Column("executed", Text),
            Column("remaining", Text),
            Column("checked_at", Text, nullable=False),
        )

    def init_schema(self):
        self.metadata.create_all(self.engine)

    def get(self, userref, symbol, buy_txid):
        c = self.table.c
        with self.engine.connect() as conn:
            row = conn.execute(select(self.table).where(
                c.userref == userref, c.symbol == symbol,
                c.buy_txid == buy_txid)).mappings().one_or_none()
            return dict(row) if row is not None else None

    def record(self, userref, symbol, buy_txid, *, maker_txid,
               maker_client_id, assessment: HandoffAssessment):
        if not all(isinstance(x, str) and x.strip() for x in
                   (symbol, buy_txid, maker_txid, maker_client_id)):
            raise ValueError("Missing identifiers")
        if assessment.status not in {"BLOCKED", "MAKER_FILLED", "CANCEL_CONFIRMED"}:
            raise ValueError("Unexpected assessment")
        if assessment.status == "CANCEL_CONFIRMED":
            if (assessment.remaining is None or assessment.executed is None
                or not assessment.remaining.is_finite() or assessment.remaining <= 0
                or not assessment.executed.is_finite() or assessment.executed < 0):
                raise ValueError("Invalid cancellation quantities")
        values = dict(userref=userref, symbol=symbol, buy_txid=buy_txid,
            maker_txid=maker_txid, maker_client_id=maker_client_id,
            status=assessment.status,
            executed=None if assessment.executed is None else str(assessment.executed),
            remaining=None if assessment.remaining is None else str(assessment.remaining),
            checked_at=datetime.now(timezone.utc).isoformat())
        c = self.table.c
        with self.engine.begin() as conn:
            existing = conn.execute(select(self.table).where(
                c.userref == userref, c.symbol == symbol,
                c.buy_txid == buy_txid)).mappings().one_or_none()
            if existing is None:
                conn.execute(self.table.insert().values(**values))
            else:
                if (existing["maker_txid"] != maker_txid or
                    existing["maker_client_id"] != maker_client_id):
                    raise ValueError("Conflicting Maker identity")
                # Never allow a later ambiguous observation to erase a known
                # terminal assessment; equally, never authorize a new order.
                if existing["status"] in {"MAKER_FILLED", "CANCEL_CONFIRMED"}:
                    if (existing["status"] != assessment.status or
                        existing["executed"] != values["executed"] or
                        existing["remaining"] != values["remaining"]):
                        raise ValueError("Conflicting terminal assessment")
                    return False
                conn.execute(self.table.update().where(
                    c.userref == userref, c.symbol == symbol,
                    c.buy_txid == buy_txid).values(**values))
        return True
