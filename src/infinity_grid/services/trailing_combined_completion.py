"""Pure fail-closed verification of a two-leg trailing sale.

This module NEVER places orders or grants permission to place a follow-up order.
It only verifies a caller-supplied immutable snapshot. Persisted Kraken evidence
and ownership checks must be established upstream before using this result.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class SellLeg:
    client_order_id: str
    sell_txid: str
    status: str
    filled: Decimal
    remaining: Decimal


def _amount(value: Decimal) -> Decimal:
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError('Invalid execution amount') from exc
    if not result.is_finite() or result < 0:
        raise ValueError('Invalid execution amount')
    return result


def verify_combined_completion(expected_volume: Decimal, maker: SellLeg,
                               taker: SellLeg | None = None) -> bool:
    """Return True only for fully evidenced final fills; otherwise raise.

    The caller must first verify order ownership, persistent reservations,
    unique trade IDs, fees, and that these are authoritative Kraken snapshots.
    """
    expected = _amount(expected_volume)
    if expected <= 0:
        raise ValueError('Expected volume must be positive')
    legs = (maker,) if taker is None else (maker, taker)
    if taker is not None and maker.status not in ('FILLED', 'CANCELLED_CONFIRMED'):
        raise ValueError('Maker not in confirmed final state')
    if len({leg.client_order_id for leg in legs}) != len(legs) or len({leg.sell_txid for leg in legs}) != len(legs):
        raise ValueError('Duplicate order identity')
    total = Decimal('0')
    for leg in legs:
        if not leg.client_order_id or not leg.sell_txid:
            raise ValueError('Missing order identity')
        filled, remaining = _amount(leg.filled), _amount(leg.remaining)
        if leg.status not in ('FILLED', 'CANCELLED_CONFIRMED'):
            raise ValueError('Order not confirmed final')
        if leg.status == 'FILLED' and remaining != 0:
            raise ValueError('Filled order has remainder')
        if leg.status == 'CANCELLED_CONFIRMED' and leg is not maker:
            raise ValueError('Cancelled taker is not a complete sale')
        total += filled
    if total != expected:
        raise ValueError('Unverified combined fill quantity')
    return True
