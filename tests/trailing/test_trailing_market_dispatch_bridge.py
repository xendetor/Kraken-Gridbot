"""Read-only dispatch candidate selection; no Kraken calls."""
from unittest.mock import Mock, MagicMock
import pytest
from sqlalchemy import Column, Integer, MetaData, Table, Text
from infinity_grid.services.trailing_market_dispatch_bridge import pending_trailing_buys


def setup(rows, routes_by_id):
    table = Table('positions', MetaData(), Column('userref', Integer),
                  Column('symbol', Text), Column('buy_txid', Text), Column('status', Text))
    conn = Mock()
    conn.execute.return_value.all.return_value = [(item,) for item in rows]
    context = MagicMock()
    context.__enter__ = Mock(return_value=conn)
    context.__exit__ = Mock(return_value=False)
    positions = Mock(table=table)
    positions.engine.connect.return_value = context
    routes = Mock()
    routes.get.side_effect = lambda userref, symbol, buy: routes_by_id.get(buy)
    return positions, routes


def test_empty_positions():
    positions, routes = setup([], {})
    assert pending_trailing_buys(positions, routes, userref=123, symbol='BTC/EUR') == ()
    routes.get.assert_not_called()


def test_trailing_pending_candidates_are_sorted_by_query():
    positions, routes = setup(['buy-1', 'buy-2'], {'buy-1':'TRAILING', 'buy-2':'TRAILING'})
    assert pending_trailing_buys(positions, routes, userref=123, symbol='BTC/EUR') == ('buy-1', 'buy-2')


@pytest.mark.parametrize('route', [None, 'LIMIT', 'UNKNOWN'])
def test_non_trailing_route_fails_closed(route):
    positions, routes = setup(['buy-1'], {'buy-1':route})
    with pytest.raises(ValueError, match='route'):
        pending_trailing_buys(positions, routes, userref=123, symbol='BTC/EUR')


def test_database_error_propagates_without_dispatch():
    positions, routes = setup([], {})
    positions.engine.connect.side_effect = RuntimeError('DB unavailable')
    with pytest.raises(RuntimeError, match='DB unavailable'):
        pending_trailing_buys(positions, routes, userref=123, symbol='BTC/EUR')
    routes.get.assert_not_called()
