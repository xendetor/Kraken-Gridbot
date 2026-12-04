"""Persist GridHODL trailing intent. Does not submit or reconcile exchange orders."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import Column, Integer, MetaData, Table, Text, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from infinity_grid.services.trailing_take_profit import TrailingPosition


class TrailingPositionStore:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.metadata = MetaData()
        self.table = Table(
            "trailing_positions", self.metadata,
            Column("userref", Integer, primary_key=True, nullable=False, autoincrement=False),
            Column("symbol", Text, primary_key=True, nullable=False),
            Column("buy_txid", Text, primary_key=True, nullable=False),
            Column("volume", Text, nullable=False),
            Column("target_price", Text, nullable=False),
            Column("distance", Text, nullable=False),
            Column("highest_price", Text),
            Column("status", Text, nullable=False),
            Column("sell_intent_id", Text, unique=True),
            Column("revision", Integer, nullable=False),
            Column("updated_at", Text, nullable=False),
        )

    def init_schema(self) -> None:
        self.metadata.create_all(self.engine)

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _where(self, userref, symbol, buy_txid):
        c = self.table.c
        return (c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid)

    def get(self, userref: int, symbol: str, buy_txid: str) -> dict | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(self.table).where(*self._where(userref, symbol, buy_txid))
            ).mappings().one_or_none()
            return None if row is None else dict(row)

    def register(self, userref: int, symbol: str, buy_txid: str, *,
                 volume: Decimal, target_price: Decimal,
                 distance: Decimal = Decimal("0.005")) -> bool:
        """Return True on insert; an identical replay returns False."""
        if not symbol.strip() or not buy_txid.strip():
            raise ValueError("symbol and buy_txid are required")
        if not volume.is_finite() or volume <= 0:
            raise ValueError("volume must be finite and positive")
        TrailingPosition(target_price=target_price, distance=distance)
        values = dict(
            userref=userref, symbol=symbol, buy_txid=buy_txid,
            volume=str(volume), target_price=str(target_price), distance=str(distance),
            status="WAITING", revision=0, updated_at=self._now(),
        )
        try:
            with self.engine.begin() as conn:
                conn.execute(insert(self.table).values(**values))
        except IntegrityError:
            row = self.get(userref, symbol, buy_txid)
            if row is None:
                raise
            if any(Decimal(row[field]) != Decimal(values[field])
                   for field in ("volume", "target_price", "distance")):
                raise ValueError("Existing trailing position has different parameters") from None
            return False
        return True

    def record_price(self, userref: int, symbol: str, buy_txid: str, *,
                     price: Decimal, expected_revision: int) -> bool:
        """Persist one state change. False means no change; reload on conflict.

        SELL_PENDING is a local intent only, never proof of a Kraken order.
        A pending or otherwise non-observable position is never rearmed here.
        """
        if not price.is_finite() or price <= 0:
            raise ValueError("price must be finite and positive")
        c = self.table.c
        where = self._where(userref, symbol, buy_txid)
        with self.engine.begin() as conn:
            row = conn.execute(select(self.table).where(*where)).mappings().one_or_none()
            if row is None:
                raise KeyError(buy_txid)
            if row["revision"] != expected_revision or row["status"] not in {"WAITING", "TRAILING"}:
                return False
            highest = row["highest_price"]
            previous = TrailingPosition(
                target_price=Decimal(row["target_price"]), distance=Decimal(row["distance"]),
                highest_price=None if highest is None else Decimal(highest),
            )
            following = previous.on_price(price)
            if following == previous:
                return False
            status = "SELL_PENDING" if following.sell_triggered else "TRAILING"
            result = conn.execute(
                update(self.table).where(*where, c.revision == expected_revision,
                                         c.status == row["status"]).values(
                    highest_price=str(following.highest_price), status=status,
                    sell_intent_id=uuid4().hex if following.sell_triggered else None,
                    revision=expected_revision + 1, updated_at=self._now(),
                )
            )
            return result.rowcount == 1
