"""Persist a validated buy-to-trailing handoff, without touching Kraken orders.

This is an opt-in building block, NOT wired into GridHODL. A TRAILING route
must not be selected until a separate, durable worker/recovery protocol is
ready to manage it. Caller must supply complete authoritative fee evidence.
"""
from decimal import Decimal

from infinity_grid.services.trailing_execution_snapshot import evaluate_buy_snapshot


class TrailingBuyHandoff:
    def __init__(self, *, eligibility, routes):
        self.eligibility = eligibility
        self.routes = routes

    def preview_and_register(self, *, enabled: bool, userref: int,
                             symbol: str, buy_txid: str,
                             order_response, trades_response, ledger_entries,
                             ledger_complete: bool,
                             available_unreserved_base: Decimal,
                             minimum_volume: Decimal, truncate_volume,
                             target_price: Decimal) -> str:
        """Register only when explicitly enabled and eligibility exists.

        LIMIT is returned without a database write for disabled/unmarked buys.
        An existing route is authoritative. Failures propagate and do not
        silently fall back to LIMIT for an eligible buy.
        """
        if symbol != 'BTC/EUR':
            raise ValueError('Only BTC/EUR supported by this prototype')
        existing = self.routes.get(userref, symbol, buy_txid)
        if existing is not None:
            if existing not in ('LIMIT', 'TRAILING'):
                raise ValueError('Unknown existing route')
            return existing
        if not enabled:
            return 'LIMIT'
        if not self.eligibility.contains(userref, symbol, buy_txid):
            return 'LIMIT'
        if not isinstance(target_price, Decimal) or not target_price.is_finite() or target_price <= 0:
            raise ValueError('Invalid target price')
        snapshot = evaluate_buy_snapshot(
            buy_txid=buy_txid, order_response=order_response,
            trades_response=trades_response, ledger_entries=ledger_entries,
            ledger_complete=ledger_complete,
            available_unreserved_base=available_unreserved_base,
            minimum_volume=minimum_volume, truncate_volume=truncate_volume,
        )
        return self.routes.reserve(userref, symbol, buy_txid,
                                   requested='TRAILING',
                                   volume=snapshot['sellable_base'],
                                   target_price=target_price,
                                   distance=Decimal('0.005'))
