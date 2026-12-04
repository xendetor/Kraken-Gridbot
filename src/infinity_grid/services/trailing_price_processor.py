"""Persist price updates for trailing positions. Never submit an order."""

from decimal import Decimal

from sqlalchemy import select

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore


class TrailingPriceProcessor:
    def __init__(self, store: TrailingPositionStore, *, userref: int, symbol: str):
        self._store = store
        self._userref = userref
        self._symbol = symbol

    def on_price(self, price: Decimal) -> int:
        """Process a price in caller order; return the number of persisted changes.

        Use a single, serialized caller for each bot and pair. A stale revision
        is not retried with the same tick. SELL_PENDING is local state only.
        """
        if not price.is_finite() or price <= 0:
            raise ValueError("price must be finite and positive")
        c = self._store.table.c
        query = select(c.buy_txid, c.revision).where(
            c.userref == self._userref,
            c.symbol == self._symbol,
            c.status.in_(("WAITING", "TRAILING")),
        )
        with self._store.engine.connect() as conn:
            candidates = conn.execute(query).all()

        changed = 0
        for buy_txid, revision in candidates:
            if self._store.record_price(
                self._userref, self._symbol, buy_txid,
                price=price, expected_revision=revision,
            ):
                changed += 1
        return changed
