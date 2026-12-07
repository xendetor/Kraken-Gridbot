"""Regression: unknown persisted sell route must never fall back to LIMIT."""
from unittest.mock import Mock
from infinity_grid.strategies.grid_hodl import GridHODLStrategy


def test_unknown_route_blocks_normal_limit_sell():
    strategy = object.__new__(GridHODLStrategy)
    strategy._config = Mock(userref=123)
    strategy._trailing_sell_routes = Mock()
    strategy._trailing_sell_routes.get.return_value = 'UNKNOWN'
    strategy._trailing_buy_eligibility = Mock()
    strategy._trailing_buy_eligibility.contains.return_value = False
    assert strategy._limit_sell_allowed('buy-1') is False


def test_known_limit_route_remains_allowed():
    strategy = object.__new__(GridHODLStrategy)
    strategy._config = Mock(userref=123)
    strategy._trailing_sell_routes = Mock()
    strategy._trailing_sell_routes.get.return_value = 'LIMIT'
    strategy._trailing_buy_eligibility = None
    assert strategy._limit_sell_allowed('buy-1') is True


def test_known_trailing_route_blocks_limit_sell():
    strategy = object.__new__(GridHODLStrategy)
    strategy._config = Mock(userref=123)
    strategy._trailing_sell_routes = Mock()
    strategy._trailing_sell_routes.get.return_value = 'TRAILING'
    strategy._trailing_buy_eligibility = None
    assert strategy._limit_sell_allowed('buy-1') is False
