"""One-shot dispatch orchestration. No Kraken adapter is wired here."""

from decimal import Decimal
from typing import Callable, Literal

from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
from infinity_grid.infrastructure.trailing_sell_route import TrailingSellRouteStore


class TrailingOrderManager:
    def __init__(
        self, positions: TrailingPositionStore, routes: TrailingSellRouteStore,
        dispatch: TrailingDispatchStore, *, userref: int, symbol: str,
        submit: Callable[[Decimal, str], str],
    ) -> None:
        self._positions = positions
        self._routes = routes
        self._dispatch = dispatch
        self._userref = userref
        self._symbol = symbol
        self._submit = submit

    def dispatch_pending(self, buy_txid: str) -> Literal[
        "NOT_READY", "BLOCKED", "UNCERTAIN", "ACKNOWLEDGED"
    ]:
        """Call the injected sender once; never retry a reserved intent.

        An acknowledged ID does not imply a fill. A crash before submission
        can also leave a reservation, which requires reconciliation.
        """
        key = (self._userref, self._symbol, buy_txid)
        if self._routes.get(*key) != "TRAILING":
            return "NOT_READY"
        row = self._positions.get(*key)
        if row is None or row["status"] != "SELL_PENDING":
            return "NOT_READY"
        volume = Decimal(row["volume"])
        if not volume.is_finite() or volume <= 0:
            raise ValueError("Invalid pending sell volume")
        fresh, reservation = self._dispatch.reserve_once(*key, row["sell_intent_id"])
        if not fresh:
            return "BLOCKED"

        client_id = reservation["client_order_id"]
        try:
            txid = self._submit(volume, client_id)
        except TimeoutError:
            return "UNCERTAIN"
        if not isinstance(txid, str) or not txid.strip():
            return "UNCERTAIN"
        self._dispatch.record_acknowledgement(
            *key, client_order_id=client_id, sell_txid=txid
        )
        return "ACKNOWLEDGED"
