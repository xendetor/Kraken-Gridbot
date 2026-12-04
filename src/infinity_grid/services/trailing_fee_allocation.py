"""Strict fee allocation for simulated Kraken trade and ledger records.

This does not fetch Kraken data. A caller must prove the ledger snapshot is
complete and that each record is the actual fee booking for its trade.
"""
from decimal import Decimal, InvalidOperation
from typing import Mapping

BASE = frozenset({'XXBT', 'XBT', 'BTC'})
QUOTE = frozenset({'ZEUR', 'EUR'})


def allocate_base_fee(*, buy_txid: str, trade_ids: list[str],
                      trades: Mapping, ledgers: Mapping,
                      expected_executed: Decimal) -> Decimal:
    if not trade_ids or len(trade_ids) != len(set(trade_ids)):
        raise ValueError('Trade IDs missing or duplicated')
    if not expected_executed.is_finite() or expected_executed <= 0:
        raise ValueError('Invalid expected volume')
    if set(trades) != set(trade_ids):
        raise ValueError('Trade response incomplete or contains unexpected trades')
    total = Decimal('0')
    for trade_id in trade_ids:
        trade = trades[trade_id]
        if (trade.get('ordertxid') != buy_txid or trade.get('type') != 'buy'
                or trade.get('pair') not in {'XBTEUR', 'XXBTZEUR'}):
            raise ValueError('Trade identity mismatch')
        try:
            volume = Decimal(str(trade['vol']))
        except (KeyError, ValueError, InvalidOperation):
            raise ValueError('Invalid trade volume') from None
        if not volume.is_finite() or volume <= 0:
            raise ValueError('Invalid trade volume')
        total += volume
    if total != expected_executed:
        raise ValueError('Executed volume mismatch')

    # Fail closed: exactly one fee booking per trade in this deliberately
    # restricted adapter. More complex real ledger layouts need a separate
    # verified parser rather than silently summing arbitrary entries.
    matched = {trade_id: [] for trade_id in trade_ids}
    for entry in ledgers.values():
        refid = entry.get('refid')
        if refid in matched:
            matched[refid].append(entry)
    base_fee = Decimal('0')
    for trade_id, entries in matched.items():
        if len(entries) != 1:
            raise ValueError(f'Fee evidence incomplete or ambiguous for {trade_id}')
        entry = entries[0]
        if entry.get('type') != 'trade':
            raise ValueError('Unexpected ledger entry type')
        try:
            fee = Decimal(str(entry['fee']))
        except (KeyError, ValueError, InvalidOperation):
            raise ValueError('Invalid fee amount') from None
        if not fee.is_finite() or fee < 0:
            raise ValueError('Invalid fee amount')
        if entry.get('asset') in BASE:
            base_fee += fee
        elif entry.get('asset') not in QUOTE:
            raise ValueError('Unknown fee currency')
    if base_fee >= total:
        raise ValueError('Base fees consume entire position')
    return base_fee
