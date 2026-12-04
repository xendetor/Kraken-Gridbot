"""Read-only reconciliation of trailing orders with Kraken."""

from decimal import Decimal

from infinity_grid.services.trailing_order_reconciliation import reconcile


class TrailingKrakenReconciliation:

    def __init__(self, rest_api):
        self._rest_api = rest_api

    def check_order(
        self,
        client_order_id: str,
        expected_volume: Decimal,
        known_txid: str | None = None,
    ):
        return reconcile(
            client_order_id=client_order_id,
            expected_volume=expected_volume,
            pair_aliases={"XBTEUR", "XXBTZEUR"},
            read_open=self._rest_api.get_open_orders_by_client_id,
            read_closed=self._rest_api.get_closed_orders_by_client_id,
            known_txid=known_txid,
        )