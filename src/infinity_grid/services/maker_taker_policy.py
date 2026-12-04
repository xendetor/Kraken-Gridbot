"""Pure Maker-first / Taker-emergency decision policy.

This module never creates, cancels or retries an exchange order.
It returns intents only; an external, durable order state machine must
verify cancellation and remaining volume before any Taker submission.
"""
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum


class Action(str, Enum):
    WAIT = "WAIT"
    REQUEST_MAKER = "REQUEST_MAKER"
    REQUEST_CANCEL = "REQUEST_CANCEL"
    RECONCILE = "RECONCILE"
    PREPARE_TAKER = "PREPARE_TAKER"
    DONE = "DONE"


class Phase(str, Enum):
    TRAILING = "TRAILING"
    MAKER_OPEN = "MAKER_OPEN"
    CANCEL_PENDING = "CANCEL_PENDING"
    RECONCILING = "RECONCILING"
    TAKER_PENDING = "TAKER_PENDING"
    COMPLETED = "COMPLETED"
    ERROR = "ERROR"


@dataclass(frozen=True)
class MakerTakerPolicy:
    trailing_distance: Decimal = Decimal("0.005")
    emergency_distance: Decimal = Decimal("0.01")
    maker_timeout_seconds: int = 30

    def __post_init__(self):
        if not (Decimal("0") < self.trailing_distance < self.emergency_distance < Decimal("1")):
            raise ValueError("Require 0 < trailing_distance < emergency_distance < 1")
        if self.maker_timeout_seconds <= 0:
            raise ValueError("maker_timeout_seconds must be positive")

    def decide(
        self, *, phase: Phase, highest_price: Decimal, current_price: Decimal,
        maker_age_seconds: int = 0, maker_confirmed_open: bool = False,
        cancellation_confirmed: bool = False, remaining_volume: Decimal | None = None,
        reconciliation_complete: bool = False,
    ) -> Action:
        if not all(x.is_finite() and x > 0 for x in (highest_price, current_price)):
            raise ValueError("Prices must be finite and positive")
        if maker_age_seconds < 0:
            raise ValueError("maker_age_seconds must not be negative")
        if remaining_volume is not None and (not remaining_volume.is_finite() or remaining_volume < 0):
            raise ValueError("remaining_volume must be finite and nonnegative")

        drawdown = (highest_price - current_price) / highest_price
        if phase == Phase.TRAILING:
            return Action.REQUEST_MAKER if drawdown >= self.trailing_distance else Action.WAIT
        if phase == Phase.MAKER_OPEN:
            if not maker_confirmed_open:
                return Action.RECONCILE
            if drawdown >= self.emergency_distance or maker_age_seconds >= self.maker_timeout_seconds:
                return Action.REQUEST_CANCEL
            return Action.WAIT
        if phase == Phase.CANCEL_PENDING:
            return Action.RECONCILE
        if phase == Phase.RECONCILING:
            if not reconciliation_complete or not cancellation_confirmed or remaining_volume is None:
                return Action.RECONCILE
            if remaining_volume == 0:
                return Action.DONE
            return Action.PREPARE_TAKER
        if phase == Phase.TAKER_PENDING:
            return Action.RECONCILE
        if phase == Phase.COMPLETED:
            return Action.DONE
        return Action.WAIT
