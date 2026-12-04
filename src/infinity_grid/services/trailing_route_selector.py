"""Select and persist the sell route for a completed buy."""

from decimal import Decimal


class TrailingRouteSelector:

    def __init__(self, eligibility_store, route_store):
        self._eligibility = eligibility_store
        self._routes = route_store

    def select(
        self,
        userref: int,
        symbol: str,
        buy_txid: str,
        volume: Decimal,
        target_price: Decimal,
    ) -> str:

        existing = self._routes.get(
            userref,
            symbol,
            buy_txid,
        )

        if existing is not None:
            if existing not in {"LIMIT", "TRAILING"}:
                raise ValueError("Unknown existing sell route")
            return existing

        eligible = self._eligibility.contains(
            userref,
            symbol,
            buy_txid,
        )

        if eligible:
            return self._routes.reserve(
                userref,
                symbol,
                buy_txid,
                requested="TRAILING",
                volume=volume,
                target_price=target_price,
                distance=Decimal("0.005"),
            )

        return self._routes.reserve(
            userref,
            symbol,
            buy_txid,
            requested="LIMIT",
        )