"""Durable one-shot dispatch reservation. No Kraken calls or automatic retries.

A reservation means an API call MAY have occurred. It is not proof of an order.
Never release/retry a reserved intent without a separate reconciliation protocol.
"""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Column, ForeignKeyConstraint, Integer, MetaData, Table, Text, select
from sqlalchemy.exc import IntegrityError


class TrailingDispatchStore:
    def __init__(self, engine):
        self.engine = engine
        self.metadata = MetaData()
        self.table = Table(
            "trailing_dispatch_reservations", self.metadata,
            Column("userref", Integer, primary_key=True, autoincrement=False),
            Column("symbol", Text, primary_key=True),
            Column("buy_txid", Text, primary_key=True),
            Column("sell_intent_id", Text, nullable=False, unique=True),
            Column("client_order_id", Text, nullable=False, unique=True),
            Column("state", Text, nullable=False),
            Column("sell_txid", Text, unique=True),
            Column("reserved_at", Text, nullable=False),
        )

    def init_schema(self):
        self.metadata.create_all(self.engine)

    def get(self, userref, symbol, buy_txid):
        c = self.table.c
        with self.engine.connect() as conn:
            row = conn.execute(select(self.table).where(
                c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid
            )).mappings().one_or_none()
            return dict(row) if row is not None else None

    def reserve_once(self, userref, symbol, buy_txid, sell_intent_id):
        """Reserve once. Returns (newly_reserved, row). Never resubmits."""
        if not all(isinstance(x, str) and x.strip() for x in (symbol, buy_txid, sell_intent_id)):
            raise ValueError("nonempty symbol, buy_txid and sell_intent_id required")
        # Use a Kraken-compatible UUID (32 hexadecimal characters).
        client_order_id = uuid4().hex
        try:
            with self.engine.begin() as conn:
                conn.execute(self.table.insert().values(
                    userref=userref, symbol=symbol, buy_txid=buy_txid,
                    sell_intent_id=sell_intent_id, client_order_id=client_order_id,
                    state="MAY_HAVE_SUBMITTED", sell_txid=None,
                    reserved_at=datetime.now(timezone.utc).isoformat(),
                ))
        except IntegrityError:
            existing = self.get(userref, symbol, buy_txid)
            if existing is None:
                raise
            if existing["sell_intent_id"] != sell_intent_id:
                raise ValueError("Different sell intent already reserved for buy") from None
            return False, existing
        return True, self.get(userref, symbol, buy_txid)

    def record_acknowledgement(self, userref, symbol, buy_txid, *, client_order_id, sell_txid):
        """Record known txid; never clears the dispatch lock."""
        if not isinstance(sell_txid, str) or not sell_txid.strip():
            raise ValueError("sell_txid required")
        c = self.table.c
        with self.engine.begin() as conn:
            row = conn.execute(select(self.table).where(
                c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid
            )).mappings().one_or_none()
            if row is None or row["client_order_id"] != client_order_id:
                raise ValueError("No matching reservation")
            if row["sell_txid"] is not None:
                if row["sell_txid"] != sell_txid:
                    raise ValueError("Conflicting Kraken acknowledgement")
                return False
            conn.execute(self.table.update().where(
                c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid,
                c.sell_txid.is_(None)
            ).values(state="ACKNOWLEDGED", sell_txid=sell_txid))
            return True
