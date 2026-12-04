"""Trailing take-profit decision for one grid position. No order calls."""

from dataclasses import dataclass, replace
from decimal import Decimal


@dataclass(frozen=True)
class TrailingPosition:
    target_price: Decimal
    distance: Decimal = Decimal("0.005")
    highest_price: Decimal | None = None
    sell_triggered: bool = False

    def __post_init__(self) -> None:
        if not self.target_price.is_finite() or self.target_price <= 0:
            raise ValueError("target_price must be finite and positive")
        if not self.distance.is_finite() or not 0 < self.distance < 1:
            raise ValueError("distance must be between 0 and 1")

    @property
    def stop_price(self) -> Decimal | None:
        if self.highest_price is None:
            return None
        return self.highest_price * (1 - self.distance)

    def on_price(self, price: Decimal) -> "TrailingPosition":
        if not price.is_finite() or price <= 0:
            raise ValueError("price must be finite and positive")

        if self.sell_triggered:
            return self

        if self.highest_price is None:
            if price < self.target_price:
                return self
            return replace(self, highest_price=price)

        if price > self.highest_price:
            return replace(self, highest_price=price)

        stop = self.stop_price
        if stop is not None and price <= stop:
            return replace(self, sell_triggered=True)

        return self