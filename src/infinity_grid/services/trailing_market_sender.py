"""Opt-in adapter for TrailingOrderManager; no automatic invocation.

The caller must establish validated volume, ownership, reservation and dry-run
safety before constructing and invoking this sender. Never retries an order.
"""
from decimal import Decimal
from typing import Callable


class UncertainAcknowledgement(TimeoutError, RuntimeError):
    """Unknown Kraken acknowledgement; reconcile before any further action."""



def make_market_sender(rest_api, *, enabled: bool = False, dry_run: bool = True,
                       truncate_volume: Callable[[Decimal], Decimal] | None = None):
    """Build a one-shot market sell callback compatible with TrailingOrderManager."""
    def submit(volume: Decimal, client_order_id: str) -> str:
        if not enabled or dry_run:
            raise RuntimeError('Market trailing submission disabled')
        if not isinstance(client_order_id, str) or len(client_order_id) != 32 or any(
            c not in '0123456789abcdef' for c in client_order_id.lower()
        ):
            raise ValueError('Invalid client order ID')
        amount = Decimal(volume)
        if not amount.is_finite() or amount <= 0:
            raise ValueError('Invalid sell amount')
        if truncate_volume is None:
            raise RuntimeError('Explicit exchange precision handler required')
        truncated = Decimal(truncate_volume(amount))
        if not truncated.is_finite() or truncated <= 0 or truncated > amount:
            raise ValueError('Invalid truncated sell amount')
        if truncated != amount:
            raise ValueError('Sell volume changed by precision handler; reconcile quantity before sending')
        result = rest_api.create_order(
            ordertype='market', side='sell', volume=float(truncated),
            price=0, cl_ord_id=client_order_id, validate=False,
        )
        txid = getattr(result, 'txid', None)
        if not isinstance(txid, str) or not txid.strip():
            raise UncertainAcknowledgement('Uncertain Kraken acknowledgement; reconcile, never retry')
        return txid
    return submit
