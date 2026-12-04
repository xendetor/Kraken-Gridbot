"""Read-only Kraken lookup and persistence of the observation.

Never releases a dispatch reservation, submits an order, or marks a position
COMPLETED. Intended for a single serialized worker per bot/pair.
"""
from decimal import Decimal
from infinity_grid.services.trailing_kraken_reconciliation import TrailingKrakenReconciliation


class TrailingReconciliationRunner:
    def __init__(self, *, dispatch, results, rest_api, userref: int, symbol: str):
        self.dispatch = dispatch
        self.results = results
        self.reader = TrailingKrakenReconciliation(rest_api)
        self.userref = userref
        self.symbol = symbol

    def check_reserved(self, buy_txid: str, expected_volume: Decimal):
        key = (self.userref, self.symbol, buy_txid)
        reservation = self.dispatch.get(*key)
        if reservation is None:
            raise ValueError("No dispatch reservation for this buy")
        if reservation["state"] not in ("MAY_HAVE_SUBMITTED", "ACKNOWLEDGED"):
            raise ValueError("Unexpected dispatch state")
        result = self.reader.check_order(
            client_order_id=reservation["client_order_id"],
            expected_volume=expected_volume,
            known_txid=reservation["sell_txid"],
        )
        # Persist the observation, never change the dispatch lock.
        self.results.record(*key, result)
        return result
