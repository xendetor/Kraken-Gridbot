"""Read-only validation of a completed Kraken buy and supplied fee evidence.

This does NOT fetch or paginate ledger entries. The caller must establish that
all relevant ledger pages are present and the fee entries are authoritative.
No orders or database writes are performed.
"""
from decimal import Decimal
from typing import Mapping

from infinity_grid.services.trailing_fee_allocation import allocate_base_fee
from infinity_grid.services.trailing_volume import sellable_volume


def evaluate_buy_snapshot(*, buy_txid: str, order_response: Mapping,
                          trades_response: Mapping, ledger_entries: Mapping,
                          ledger_complete: bool, available_unreserved_base: Decimal,
                          minimum_volume: Decimal, truncate_volume):
    if not ledger_complete:
        raise ValueError('Ledger evidence is not confirmed complete')
    if not isinstance(buy_txid, str) or not buy_txid.strip():
        raise ValueError('Buy order ID is required')
    if set(order_response) != {buy_txid}:
        raise ValueError('Unexpected or missing order')
    order = order_response[buy_txid]
    desc = order.get('descr')
    if (order.get('status') != 'closed' or not isinstance(desc, Mapping)
        or desc.get('type') != 'buy' or desc.get('pair') not in {'XBTEUR', 'XXBTZEUR'}):
        raise ValueError('Order is not a confirmed BTC/EUR buy')
    ids = order.get('trades')
    if not isinstance(ids, list) or not ids or any(not isinstance(x, str) for x in ids):
        raise ValueError('Missing trade identifiers')
    try:
        executed = Decimal(str(order['vol_exec']))
    except (KeyError, ValueError, ArithmeticError) as exc:
        raise ValueError('Invalid executed volume') from exc
    base_fee = allocate_base_fee(buy_txid=buy_txid, trade_ids=ids,
        trades=trades_response, ledgers=ledger_entries,
        expected_executed=executed)
    volume = sellable_volume(executed_base=executed, base_fee=base_fee,
        available_base=available_unreserved_base,
        minimum_volume=minimum_volume, truncate_volume=truncate_volume)
    return {'buy_txid': buy_txid, 'executed_base': executed,
            'base_fee': base_fee, 'sellable_base': volume}
