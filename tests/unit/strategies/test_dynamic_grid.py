from types import SimpleNamespace

import pytest

from infinity_grid.strategies.grid_hodl import GridHODLStrategy


def make_strategy(atr_interval=None):
    strategy = object.__new__(GridHODLStrategy)

    strategy._config = SimpleNamespace(interval=0.04)
    strategy._ticker = 50000.0
    strategy._atr_pricing_interval = atr_interval
    strategy._atr_grid_active = atr_interval is not None

    return strategy


def test_original_interval():
    strategy = make_strategy()

    assert strategy._pricing_interval() == 0.04


def test_dynamic_interval():
    strategy = make_strategy(0.03197)

    assert strategy._pricing_interval() == pytest.approx(0.03197)


def test_minimum_interval():
    strategy = make_strategy(0.015)

    assert strategy._pricing_interval() == pytest.approx(0.015)


def test_buy_price_uses_dynamic_interval():
    strategy = make_strategy(0.03197)

    price = strategy._get_buy_order_price(50000.0)

    expected = 50000.0 / 1.03197

    assert price == pytest.approx(expected)

def test_buy_price_safe_without_orders():
    strategy = make_strategy(0.03197)
    strategy._get_current_buy_prices = lambda: []

    assert strategy._is_buy_price_safe(48000.0)


def test_buy_price_safe_with_distance():
    strategy = make_strategy(0.03197)
    strategy._get_current_buy_prices = lambda: [
        50000.0,
        47000.0,
    ]

    assert strategy._is_buy_price_safe(45000.0)


def test_buy_price_too_close():
    strategy = make_strategy(0.03197)
    strategy._get_current_buy_prices = lambda: [
        50000.0,
        47000.0,
    ]

    assert not strategy._is_buy_price_safe(49750.0)


def test_buy_price_zero():
    strategy = make_strategy(0.03197)
    strategy._get_current_buy_prices = lambda: []

    assert not strategy._is_buy_price_safe(0.0)

from unittest.mock import MagicMock


def test_buy_order_safety_blocks_close_order():
    strategy = make_strategy(0.03197)

    strategy._get_current_buy_prices = lambda: [50000.0]
    strategy._handle_arbitrage = MagicMock()

    proposed_price = 49750.0

    if strategy._is_buy_price_safe(proposed_price):
        strategy._handle_arbitrage(
            strategy._exchange_domain.BUY,
            proposed_price,
        )

    strategy._handle_arbitrage.assert_not_called()


def test_buy_order_safety_allows_distant_order():
    strategy = make_strategy(0.03197)

    strategy._get_current_buy_prices = lambda: [50000.0]
    strategy._handle_arbitrage = MagicMock()
    strategy._exchange_domain = SimpleNamespace(BUY="buy")

    proposed_price = 48000.0

    if strategy._is_buy_price_safe(proposed_price):
        strategy._handle_arbitrage(
            strategy._exchange_domain.BUY,
            proposed_price,
        )

    strategy._handle_arbitrage.assert_called_once_with(
        "buy",
        proposed_price,
    )

def test_buy_price_safety_after_truncation():
    strategy = make_strategy(0.03197)

    strategy._get_current_buy_prices = lambda: [50000.0]

    proposed_price = 49000.01

    # Simulierte Kraken-Preispräzision
    truncated_price = 49000.00

    assert strategy._is_buy_price_safe(truncated_price)

@pytest.mark.parametrize(
    ("atr_interval", "expect_order"),
    [(0.015, True), (0.03197, True)],
    ids=["1.5-percent-allowed", "3.197-percent-allowed"],
)
def test_gridhodl_refill_checks_buy_distance(
    monkeypatch, atr_interval, expect_order
):
    strategy = make_strategy(atr_interval)
    strategy._config.n_open_buy_orders = 2
    strategy._exchange_domain = SimpleNamespace(BUY="buy")
    strategy._amount_per_grid_plus_fee = 100.0
    strategy._get_current_buy_prices = lambda: [50000.0]
    strategy._GridStrategyBase__check_buy_order_timeout_start = None

    monkeypatch.setattr(
        GridHODLStrategy, "_max_investment_reached", False, raising=False
    )

    strategy._orderbook_table = MagicMock()
    strategy._orderbook_table.count.return_value = 1

    strategy._pending_txids_table = MagicMock()
    strategy._pending_txids_table.count.return_value = 0

    strategy._rest_api = MagicMock()
    # Eine zweite Guthabenabfrage im selben Durchlauf würde den Test fehlschlagen lassen.
    strategy._rest_api.get_pair_balance.side_effect = [
        SimpleNamespace(quote_available=1000.0)
    ]

def mark_order_pending(*args):
    strategy._pending_txids_table.count.return_value = 1

    strategy._handle_arbitrage = MagicMock(side_effect=mark_order_pending)
    strategy._handle_cancel_order = MagicMock()

    strategy._GridStrategyBase__check_n_open_buy_orders()

    if expect_order:
        strategy._handle_arbitrage.assert_called_once_with(
            "buy", pytest.approx(50000.0 / (1 + atr_interval))
        )
    else:
        strategy._handle_arbitrage.assert_not_called()

    strategy._rest_api.get_pair_balance.assert_called_once_with()
    strategy._handle_cancel_order.assert_not_called()
    
def test_gridhodl_new_buy_order_blocks_duplicate_after_truncation(monkeypatch):
    strategy = make_strategy(0.03197)
    strategy._config.dry_run = False
    strategy._config.n_open_buy_orders = 2
    strategy._config.amount_per_grid = 100
    strategy._config.base_currency = "BTC"
    strategy._config.quote_currency = "EUR"
    strategy._config.userref = 123
    strategy._exchange_domain = SimpleNamespace(BUY="buy")
    strategy._amount_per_grid_plus_fee = 101.0
    strategy._get_current_buy_prices = lambda: [50000.0]

    monkeypatch.setattr(
        GridHODLStrategy, "_max_investment_reached", False, raising=False
    )

    strategy._orderbook_table = MagicMock()
    strategy._orderbook_table.count.return_value = 1
    strategy._pending_txids_table = MagicMock()
    strategy._assign_order_by_txid = MagicMock()

    strategy._rest_api = MagicMock()
    strategy._rest_api.truncate.side_effect = lambda *, amount, amount_type: (
        "50000.00" if amount_type == "price" else "0.002"
    )
    strategy._rest_api.get_pair_balance.return_value = SimpleNamespace(
        quote_available=1000.0
    )

    strategy.new_buy_order(order_price=50000.009)

    strategy._rest_api.truncate.assert_any_call(
        amount=50000.009, amount_type="price"
    )
    strategy._rest_api.create_order.assert_not_called()
    strategy._pending_txids_table.add.assert_not_called()
    
def test_gridhodl_refill_stops_when_truncated_price_is_rejected(monkeypatch):
    strategy = make_strategy(0.03197)
    strategy._config.dry_run = False
    strategy._config.n_open_buy_orders = 2
    strategy._config.amount_per_grid = 100
    strategy._config.base_currency = "BTC"
    strategy._config.quote_currency = "EUR"
    strategy._config.userref = 123
    strategy._exchange_domain = SimpleNamespace(BUY="buy")
    strategy._amount_per_grid_plus_fee = 101.0
    strategy._GridStrategyBase__check_buy_order_timeout_start = None

    monkeypatch.setattr(
        GridHODLStrategy, "_max_investment_reached", False, raising=False
    )

    strategy._get_current_buy_prices = lambda: [50000.10]
    strategy._get_buy_order_price = MagicMock(return_value=50375.11)

    strategy._orderbook_table = MagicMock()
    strategy._orderbook_table.count.return_value = 1
    strategy._pending_txids_table = MagicMock()
    strategy._pending_txids_table.count.return_value = 0
    strategy._assign_order_by_txid = MagicMock()
    strategy._handle_cancel_order = MagicMock()

    strategy._rest_api = MagicMock()
    strategy._rest_api.get_pair_balance.side_effect = [
        SimpleNamespace(quote_available=1000.0)
    ]
    strategy._rest_api.truncate.side_effect = ["50375.10"]

    assert strategy._is_buy_price_safe(50375.11)
    assert not strategy._is_buy_price_safe(50375.10)

    strategy._GridStrategyBase__check_n_open_buy_orders()

    strategy._get_buy_order_price.assert_called_once_with(last_price=50000.10)
    strategy._rest_api.truncate.assert_called_once_with(
        amount=50375.11, amount_type="price"
    )
    strategy._rest_api.get_pair_balance.assert_called_once_with()
    strategy._rest_api.create_order.assert_not_called()
    strategy._pending_txids_table.add.assert_not_called()
    strategy._handle_cancel_order.assert_not_called()
    
@pytest.mark.parametrize(
    ("truncated_price", "expect_order"),
    [("48000.00", True), ("50000.00", False)],
    ids=["valid-replacement", "duplicate-replacement"],
)
def test_gridhodl_replacement_buy_after_sell(
    monkeypatch, truncated_price, expect_order
):
    strategy = make_strategy(0.03197)
    strategy._config.dry_run = False
    strategy._config.n_open_buy_orders = 2
    strategy._config.amount_per_grid = 100
    strategy._config.base_currency = "BTC"
    strategy._config.quote_currency = "EUR"
    strategy._config.userref = 123
    strategy._exchange_domain = SimpleNamespace(BUY="buy")
    strategy._amount_per_grid_plus_fee = 101.0
    strategy._get_current_buy_prices = lambda: [50000.0]

    monkeypatch.setattr(
        GridHODLStrategy, "_max_investment_reached", False, raising=False
    )

    strategy._orderbook_table = MagicMock()
    strategy._orderbook_table.count.return_value = 1
    strategy._pending_txids_table = MagicMock()
    strategy._assign_order_by_txid = MagicMock()

    strategy._rest_api = MagicMock()
    strategy._rest_api.truncate.side_effect = lambda *, amount, amount_type: (
        truncated_price if amount_type == "price" else "0.002"
    )
    strategy._rest_api.get_pair_balance.return_value = SimpleNamespace(
        quote_available=1000.0
    )
    strategy._rest_api.create_order.return_value = SimpleNamespace(
        txid="new-buy"
    )

    strategy.new_buy_order(
        order_price=float(truncated_price) + 0.009,
        txid_to_delete="filled-sell",
    )

    strategy._orderbook_table.remove.assert_called_once_with(
        filters={"txid": "filled-sell"}
    )

    if expect_order:
        strategy._rest_api.create_order.assert_called_once()
        assert strategy._rest_api.create_order.call_args.kwargs["price"] == (
            float(truncated_price)
        )
        strategy._pending_txids_table.add.assert_called_once_with("new-buy")
    else:
        strategy._rest_api.create_order.assert_not_called()
        strategy._pending_txids_table.add.assert_not_called()
        
@pytest.mark.parametrize(
    ("atr_interval", "refill_price"),
    [(0.015, "49261.08"), (0.03197, "48451.02")],
    ids=["1.5-percent", "3.197-percent"],
)
def test_gridhodl_refills_after_duplicate_replacement_is_rejected(monkeypatch, atr_interval, refill_price):
    strategy = make_strategy(atr_interval)
    strategy._config.dry_run = False
    strategy._config.n_open_buy_orders = 2
    strategy._config.amount_per_grid = 100
    strategy._config.base_currency = "BTC"
    strategy._config.quote_currency = "EUR"
    strategy._config.userref = 123
    strategy._exchange_domain = SimpleNamespace(BUY="buy")
    strategy._amount_per_grid_plus_fee = 101.0
    strategy._GridStrategyBase__check_buy_order_timeout_start = None
    strategy._get_current_buy_prices = lambda: [50000.0]

    monkeypatch.setattr(
        GridHODLStrategy, "_max_investment_reached", False, raising=False
    )

    strategy._orderbook_table = MagicMock()
    strategy._orderbook_table.count.return_value = 1
    strategy._pending_txids_table = MagicMock()
    strategy._pending_txids_table.count.return_value = 0
    strategy._assign_order_by_txid = MagicMock()
    strategy._handle_cancel_order = MagicMock()

def mark_pending(txid):
    strategy._pending_txids_table.count.return_value = 1

    strategy._pending_txids_table.add.side_effect = mark_pending

    strategy._rest_api = MagicMock()
    strategy._rest_api.truncate.side_effect = [
        "50000.00",  # Doppelter Ersatzkauf
        "48451.02",  # Preis der regulaeren Auffuellorder
        "0.002",     # Volumen der Auffuellorder
    ]
    strategy._rest_api.get_pair_balance.side_effect = [
        SimpleNamespace(quote_available=1000.0),
        SimpleNamespace(quote_available=1000.0),
    ]
    strategy._rest_api.create_order.return_value = SimpleNamespace(
        txid="refill-buy"
    )

    strategy.new_buy_order(
        order_price=50000.009,
        txid_to_delete="filled-sell",
    )
    strategy._rest_api.create_order.assert_not_called()
    strategy._pending_txids_table.add.assert_not_called()

    strategy._GridStrategyBase__check_n_open_buy_orders()

    assert strategy._rest_api.truncate.call_args_list[1].kwargs == {
        "amount": pytest.approx(50000.0 / 1.03197),
        "amount_type": "price",
    }
    strategy._rest_api.create_order.assert_called_once()
    assert strategy._rest_api.create_order.call_args.kwargs["price"] == 48451.02
    strategy._pending_txids_table.add.assert_called_once_with("refill-buy")
    strategy._orderbook_table.remove.assert_called_once_with(
        filters={"txid": "filled-sell"}
    )
    orders = [
        {"txid": "existing-buy", "price": 50000.0},
        {"txid": "refill-buy", "price": float(refill_price)},
    ]
    strategy._get_current_buy_prices = lambda: [order["price"] for order in orders]
    strategy._orderbook_table.get_orders.return_value = orders

    strategy._GridStrategyBase__check_near_buy_orders()
    strategy._handle_cancel_order.assert_not_called()