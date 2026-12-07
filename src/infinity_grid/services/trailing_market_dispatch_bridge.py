"""Read-only bridge from persisted SELL_PENDING positions to dispatch decisions.

This bridge intentionally does not send Kraken orders. It exposes candidates
for a later, separately reviewed activation of the existing order manager.
"""
from sqlalchemy import select


def pending_trailing_buys(positions, routes, *, userref: int, symbol: str) -> tuple[str, ...]:
    """Return only confirmed TRAILING routes with SELL_PENDING status.

    Unknown routes or database errors fail closed; caller must not dispatch.
    """
    c = positions.table.c
    stmt = select(c.buy_txid).where(
        c.userref == userref, c.symbol == symbol, c.status == 'SELL_PENDING'
    ).order_by(c.buy_txid)
    with positions.engine.connect() as conn:
        ids = [row[0] for row in conn.execute(stmt).all()]
    result = []
    for buy_txid in ids:
        if routes.get(userref, symbol, buy_txid) != 'TRAILING':
            raise ValueError('Pending position has missing or unknown trailing route')
        result.append(buy_txid)
    return tuple(result)
