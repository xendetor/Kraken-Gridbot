"""Pure sellable-volume calculation for a filled buy.

The caller must supply the ACTUAL fee deducted in base currency, from
exchange trade/ledger details. Never infer fee currency from a fee rate.
No orders or database operations are performed here.
"""
from decimal import Decimal
from typing import Callable


def sellable_volume(*, executed_base: Decimal, base_fee: Decimal,
                    available_base: Decimal,
                    truncate_volume: Callable[[Decimal], str | Decimal],
                    minimum_volume: Decimal) -> Decimal:
    """Return safe, truncated sell quantity; raise if uncertain/too small.

    available_base is an account-level cap, not proof of ownership of a
    position. The caller must also ensure other orders' reserved balances
    are excluded before calling this function.
    """
    values = (executed_base, base_fee, available_base, minimum_volume)
    if not all(isinstance(x, Decimal) and x.is_finite() for x in values):
        raise ValueError('All quantities must be finite Decimal values')
    if executed_base <= 0 or base_fee < 0 or available_base < 0 or minimum_volume <= 0:
        raise ValueError('Invalid quantities')
    net = executed_base - base_fee
    if net <= 0:
        raise ValueError('No net base volume available')
    # Refuse silent under-selling if account balance is insufficient.
    if available_base < net:
        raise ValueError('Available base balance is below position net volume')
    try:
        result = Decimal(str(truncate_volume(net)))
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise ValueError('Invalid exchange truncation result') from exc
    if not result.is_finite() or result <= 0 or result > net:
        raise ValueError('Truncation increased or invalidated the volume')
    if result < minimum_volume:
        raise ValueError('Position below exchange minimum volume')
    return result
