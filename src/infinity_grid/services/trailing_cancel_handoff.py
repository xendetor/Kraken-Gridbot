"""Pure, fail-closed Maker cancellation reconciliation for a possible Taker handoff.

This does not cancel orders, reserve Taker attempts, or submit orders.
It only evaluates a single authoritative final Maker order record.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Mapping
from uuid import UUID


@dataclass(frozen=True)
class HandoffAssessment:
    status: str
    remaining: Decimal | None = None
    executed: Decimal | None = None


def assess_maker_cancellation(*, order: Mapping | None, expected_txid: str,
                              expected_client_id: str, expected_volume: Decimal,
                              pair_aliases: set[str]) -> HandoffAssessment:
    blocked = HandoffAssessment("BLOCKED")
    if not order or not expected_txid or not pair_aliases:
        return blocked
    if not expected_volume.is_finite() or expected_volume <= 0:
        return blocked
    try:
        if UUID(str(order.get("cl_ord_id"))) != UUID(expected_client_id):
            return blocked
        desc = order["descr"]
        if not isinstance(desc, Mapping) or desc.get("pair") not in pair_aliases or desc.get("type") != "sell":
            return blocked
        if order.get("txid") != expected_txid:
            return blocked
        volume = Decimal(str(order["vol"]))
        executed = Decimal(str(order["vol_exec"]))
    except (ValueError, TypeError, KeyError, InvalidOperation):
        return blocked
    if not all(x.is_finite() for x in (volume, executed)):
        return blocked
    if volume != expected_volume or not (0 <= executed <= volume):
        return blocked
    status = order.get("status")
    if status == "closed" and executed == volume:
        return HandoffAssessment("MAKER_FILLED", Decimal("0"), executed)
    # A 'cancel requested' response or a merely missing open order is NOT enough.
    if status != "canceled":
        return blocked
    remaining = volume - executed
    if remaining == 0:
        return HandoffAssessment("MAKER_FILLED", remaining, executed)
    return HandoffAssessment("CANCEL_CONFIRMED", remaining, executed)
