"""Read-only exchange reconciliation results persisted separately from dispatch locks.
Never authorizes another order. Does not alter existing tables.
"""
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import Column, Integer, MetaData, Table, Text, select
from infinity_grid.services.trailing_order_reconciliation import Reconciliation

_ALLOWED = {"OPEN", "PARTIAL_OPEN", "FILLED", "TERMINAL_UNFILLED", "NOT_FOUND", "LOOKUP_FAILED", "AMBIGUOUS"}

class TrailingReconciliationStore:
    def __init__(self, engine):
        self.engine = engine
        metadata = MetaData()
        self.table = Table("trailing_reconciliation_results", metadata,
            Column("userref", Integer, primary_key=True, autoincrement=False),
            Column("symbol", Text, primary_key=True),
            Column("buy_txid", Text, primary_key=True),
            Column("status", Text, nullable=False),
            Column("sell_txid", Text),
            Column("filled", Text),
            Column("remaining", Text),
            Column("checked_at", Text, nullable=False))
        self.metadata = metadata

    def init_schema(self):
        self.metadata.create_all(self.engine)

    def get(self, userref, symbol, buy_txid):
        c = self.table.c
        with self.engine.connect() as conn:
            row = conn.execute(select(self.table).where(
                c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid
            )).mappings().one_or_none()
            return dict(row) if row is not None else None

    def record(self, userref, symbol, buy_txid, result: Reconciliation):
        if result.status not in _ALLOWED:
            raise ValueError("Unknown reconciliation status")
        for amount in (result.filled, result.remaining):
            if amount is not None and (not amount.is_finite() or amount < 0):
                raise ValueError("Invalid volume")
        values = dict(userref=userref, symbol=symbol, buy_txid=buy_txid,
            status=result.status, sell_txid=result.txid,
            filled=None if result.filled is None else str(result.filled),
            remaining=None if result.remaining is None else str(result.remaining),
            checked_at=datetime.now(timezone.utc).isoformat())
        with self.engine.begin() as conn:
            c = self.table.c
            existing = conn.execute(select(c.buy_txid).where(
                c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid
            )).scalar_one_or_none()
            if existing is None:
                conn.execute(self.table.insert().values(**values))
            else:
                conn.execute(self.table.update().where(
                    c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid
                ).values(**values))
