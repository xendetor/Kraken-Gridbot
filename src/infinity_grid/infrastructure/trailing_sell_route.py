"""Persist one sell route per buy, without sending or authorizing orders."""

from decimal import Decimal
from typing import Literal

from sqlalchemy import CheckConstraint, Column, Integer, Table, Text, select
from sqlalchemy.exc import IntegrityError

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.services.trailing_take_profit import TrailingPosition

SellRoute = Literal["LIMIT", "TRAILING"]


class TrailingSellRouteStore:
    def __init__(self, positions: TrailingPositionStore):
        self._positions = positions
        self._engine = positions.engine
        self._table = Table(
            "trailing_sell_routes", positions.metadata,
            Column("userref", Integer, primary_key=True, autoincrement=False),
            Column("symbol", Text, primary_key=True),
            Column("buy_txid", Text, primary_key=True),
            Column("route", Text, nullable=False),
            CheckConstraint("route IN ('LIMIT', 'TRAILING')"),
            extend_existing=True,
        )

    def init_schema(self) -> None:
        self._positions.init_schema()

    @staticmethod
    def _key(table, userref, symbol, buy_txid):
        c = table.c
        return (c.userref == userref, c.symbol == symbol, c.buy_txid == buy_txid)

    def get(self, userref: int, symbol: str, buy_txid: str) -> SellRoute | None:
        query = select(self._table.c.route).where(
            *self._key(self._table, userref, symbol, buy_txid)
        )
        with self._engine.connect() as conn:
            return conn.execute(query).scalar_one_or_none()

    def reserve(
        self, userref: int, symbol: str, buy_txid: str, *,
        requested: SellRoute, volume: Decimal | None = None,
        target_price: Decimal | None = None, distance: Decimal = Decimal("0.005"),
    ) -> SellRoute:
        """Keep the first committed route. A reservation is not a submission permit."""
        if not symbol.strip() or not buy_txid.strip():
            raise ValueError("symbol and buy_txid are required")
        if requested not in ("LIMIT", "TRAILING"):
            raise ValueError("unknown sell route")
        key = (userref, symbol, buy_txid)
        existing = self.get(*key)
        if existing is not None:
            return existing

        position = None
        if requested == "TRAILING":
            if volume is None or not volume.is_finite() or volume <= 0:
                raise ValueError("trailing volume must be finite and positive")
            if target_price is None:
                raise ValueError("trailing target is required")
            TrailingPosition(target_price=target_price, distance=distance)
            position = dict(
                userref=userref, symbol=symbol, buy_txid=buy_txid,
                volume=str(volume), target_price=str(target_price), distance=str(distance),
                status="WAITING", revision=0, updated_at=self._positions._now(),
            )

        table = self._positions.table
        try:
            with self._engine.begin() as conn:
                conn.execute(self._table.insert().values(
                    userref=userref, symbol=symbol, buy_txid=buy_txid, route=requested,
                ))
                if position is not None:
                    conn.execute(table.insert().values(**position))
                elif conn.execute(select(table.c.buy_txid).where(
                    *self._key(table, *key)
                )).scalar_one_or_none() is not None:
                    raise RuntimeError("Existing trailing position has no recorded route")
        except IntegrityError:
            existing = self.get(*key)
            if existing is None:
                raise
            return existing
        return requested
