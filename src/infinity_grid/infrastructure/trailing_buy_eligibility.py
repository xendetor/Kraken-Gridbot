"""Record eligibility for newly acknowledged buys. Does not route sell orders."""

from sqlalchemy import Column, Integer, MetaData, Table, Text, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError


class TrailingBuyEligibility:
    def __init__(self, engine: Engine):
        self._engine = engine
        self._metadata = MetaData()
        self._table = Table(
            "trailing_eligible_buys", self._metadata,
            Column("userref", Integer, primary_key=True, autoincrement=False),
            Column("symbol", Text, primary_key=True),
            Column("buy_txid", Text, primary_key=True),
        )

    def init_schema(self) -> None:
        self._metadata.create_all(self._engine)

    def contains(self, userref: int, symbol: str, buy_txid: str) -> bool:
        c = self._table.c
        query = select(c.buy_txid).where(
            c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid
        )
        with self._engine.connect() as conn:
            return conn.execute(query).scalar_one_or_none() is not None

    def mark_acknowledged_buy(
        self, userref: int, symbol: str, buy_txid: str, *, enabled_at_submit: bool
    ) -> bool:
        """Record a positive acknowledgement, not an order found during recovery."""
        if not enabled_at_submit:
            return False
        if not isinstance(buy_txid, str) or not buy_txid.strip() or not symbol.strip():
            raise ValueError("symbol and acknowledged buy_txid are required")
        try:
            with self._engine.begin() as conn:
                conn.execute(self._table.insert().values(
                    userref=userref, symbol=symbol, buy_txid=buy_txid
                ))
        except IntegrityError:
            if not self.contains(userref, symbol, buy_txid):
                raise
            return False
        return True
