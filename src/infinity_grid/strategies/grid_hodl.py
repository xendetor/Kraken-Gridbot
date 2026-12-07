# -*- mode: python; coding: utf-8 -*-
#
# Copyright (C) 2025 Benjamin Thomas Schwertfeger
# All rights reserved.
# https://github.com/btschwertfeger
#

from decimal import Decimal
from logging import getLogger
from time import sleep
from typing import TYPE_CHECKING, Self
import asyncio
from infinity_grid.services.trailing_price_processor import TrailingPriceProcessor
from contextlib import suppress
from os import getenv
from sqlalchemy.exc import SQLAlchemyError
from infinity_grid.infrastructure.trailing_sell_route import TrailingSellRouteStore
from infinity_grid.infrastructure.trailing_buy_eligibility import TrailingBuyEligibility
from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
from infinity_grid.services.atr_service import AtrIntervalRefresh
from infinity_grid.strategies.grid_base import GridStrategyBase
from infinity_grid.services.trailing_take_profit import TrailingPosition

if TYPE_CHECKING:
    from infinity_grid.models.exchange import OrderInfoSchema


LOG = getLogger(__name__)


class GridHODLStrategy(GridStrategyBase):

    _atr_grid_active: bool = False
    _atr_pricing_interval: float | None = None

    def _dynamic_grid_enabled(self) -> bool:
        return self._atr_grid_active

    def _pricing_interval(self) -> float:
        interval = self._atr_pricing_interval
        if self._dynamic_grid_enabled() and interval is not None:
            if 0.015 <= interval <= 0.06:
                return interval
        return super()._pricing_interval()
    
        _trailing_buy_eligibility: TrailingBuyEligibility | None = None

    def __init__(self, config, event_bus, state_machine, db) -> None:
        super().__init__(config, event_bus, state_machine, db)

        self._trailing_sell_routes = None
        self._trailing_positions = None
        self._trailing_buy_eligibility = None
        self._trailing_price_processor = None
        self._trailing_dispatch_callbacks = None
        self._trailing_reconcile_shadow = False
        self._trailing_reconcile_engine = None
        self._trailing_reconcile_last = 0.0        

        if config.dry_run or (
            config.exchange.lower() != "kraken"
            or config.base_currency.upper() not in {"BTC", "XBT", "XXBT"}
            or config.quote_currency.upper() not in {"EUR", "ZEUR"}
        ):
            return

        positions = TrailingPositionStore(db.engine)
        self._trailing_positions = positions
        self._trailing_reconcile_engine = db.engine
        self._trailing_reconcile_shadow = (
            getenv("INFINITY_GRID_TRAILING_RECONCILE_SHADOW", "false").strip().lower() == "true"
        )

        routes = TrailingSellRouteStore(positions)
        routes.init_schema()

        self._trailing_sell_routes = routes

        self._trailing_price_processor = TrailingPriceProcessor(
            positions,
            userref=config.userref,
            symbol="BTC/EUR",
        )

        if (
            getenv("INFINITY_GRID_TRAILING_MARK_NEW_BUYS", "").strip().lower()
            == "true"
        ):
            eligibility = TrailingBuyEligibility(db.engine)
            eligibility.init_schema()
            self._trailing_buy_eligibility = eligibility

    def _observe_pending_trailing_buys(self, *, scanner=None) -> tuple[str, ...]:
        """Read-only inspection; never reserves or submits a Kraken order."""
        positions = getattr(self, "_trailing_positions", None)
        routes = getattr(self, "_trailing_sell_routes", None)
        if positions is None or routes is None:
            return ()
        if scanner is None:
            from infinity_grid.services.trailing_market_dispatch_bridge import pending_trailing_buys
            scanner = pending_trailing_buys
        return scanner(positions, routes, userref=self._config.userref, symbol="BTC/EUR")

    def _reconcile_trailing_pending(self, buy_txids, *, now=None) -> tuple[tuple[str, str], ...]:
        """Read-only, rate-limited Kraken reconciliation of already reserved sales.

        Never creates a reservation, sends an order, or releases a dispatch lock.
        """
        if not getattr(self, "_trailing_reconcile_shadow", False) or not buy_txids:
            return ()
        from time import monotonic
        if now is None:
            now = monotonic()
        last = getattr(self, "_trailing_reconcile_last", 0.0)
        if now - last < 30.0:
            return ()
        self._trailing_reconcile_last = now
        from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
        from infinity_grid.infrastructure.trailing_reconciliation_store import TrailingReconciliationStore
        from infinity_grid.infrastructure.trailing_database import TrailingPositionStore
        from infinity_grid.services.trailing_reconciliation_runner import TrailingReconciliationRunner
        engine = self._trailing_reconcile_engine
        dispatch = TrailingDispatchStore(engine)
        results = TrailingReconciliationStore(engine)
        results.init_schema()
        positions = TrailingPositionStore(engine)
        runner = TrailingReconciliationRunner(
            dispatch=dispatch, results=results, rest_api=self._rest_api,
            userref=self._config.userref, symbol="BTC/EUR",
        )
        observations = []
        for buy_txid in buy_txids:
            if dispatch.get(self._config.userref, "BTC/EUR", buy_txid) is None:
                continue
            row = positions.get(self._config.userref, "BTC/EUR", buy_txid)
            if row is None:
                raise ValueError("Missing trailing position during reconciliation")
            volume = Decimal(row["volume"])
            if not volume.is_finite() or volume <= 0:
                raise ValueError("Invalid trailing position volume")
            result = runner.check_reserved(buy_txid, volume)
            observations.append((buy_txid, result.status))
        return tuple(observations)
    def _attach_trailing_dispatch_for_tests(self, *, pending_buys, dispatch_pending) -> None:
        """Allow mock dispatch only in dry-run test instances, never in live mode."""
        if not self._config.dry_run:
            raise RuntimeError("Trailing dispatch test wiring requires dry-run")
        if not callable(pending_buys) or not callable(dispatch_pending):
            raise ValueError("Provide both callable dispatch callbacks")
        self._trailing_dispatch_callbacks = (pending_buys, dispatch_pending)

    def _trailing_worker_dispatch_kwargs(self) -> dict:
        """Normal startup remains inert; test callbacks are explicit."""
        callbacks = getattr(self, "_trailing_dispatch_callbacks", None)
        if callbacks is None:
            return {}
        if not self._config.dry_run:
            raise RuntimeError("Trailing dispatch test wiring requires dry-run")
        return {"pending_buys": callbacks[0], "dispatch_pending": callbacks[1]}
    def _register_verified_trailing_buy(
        self, *, buy_txid: str, order_response, trades_response,
        ledger_entries, ledger_complete: bool,
        available_unreserved_base: Decimal, minimum_volume: Decimal,
        truncate_volume, target_price: Decimal,
    ) -> str:
        """Register a new trailing buy using existing validated handoff logic.

        Call only after authoritative Kraken execution and fee evidence exists.
        This method does not fetch orders, send orders, or alter GridBase.
        """
        if self._config.dry_run:
            return "LIMIT"
        eligibility = self._trailing_buy_eligibility
        routes = self._trailing_sell_routes
        if eligibility is None or routes is None:
            return "LIMIT"
        if not ledger_complete:
            raise ValueError("Ledger evidence is not confirmed complete")
        if not isinstance(target_price, Decimal) or not target_price.is_finite() or target_price <= 0:
            raise ValueError("Invalid target price")
        from infinity_grid.services.trailing_buy_handoff import TrailingBuyHandoff
        return TrailingBuyHandoff(eligibility=eligibility, routes=routes).preview_and_register(
            enabled=True, userref=self._config.userref, symbol="BTC/EUR",
            buy_txid=buy_txid, order_response=order_response,
            trades_response=trades_response, ledger_entries=ledger_entries,
            ledger_complete=ledger_complete,
            available_unreserved_base=available_unreserved_base,
            minimum_volume=minimum_volume, truncate_volume=truncate_volume,
            target_price=target_price,
        )

    def _configure_simulated_market_dispatch(self, *, submit) -> None:
        """Wire existing dispatch components for explicit dry-run simulation only.

        The caller must inject a fake sender. This method never enables live
        Kraken orders and is never called by the normal GridHODL startup.
        """
        if not self._config.dry_run:
            raise RuntimeError("Market dispatch simulation requires dry-run")
        if not callable(submit):
            raise ValueError("A callable simulated sender is required")
        if self._trailing_positions is None or self._trailing_sell_routes is None:
            raise RuntimeError("Trailing stores are unavailable")
        if self._trailing_dispatch_callbacks is not None:
            raise RuntimeError("Trailing dispatch already configured")
        from infinity_grid.infrastructure.trailing_dispatch import TrailingDispatchStore
        from infinity_grid.services.trailing_order_manager import TrailingOrderManager
        from infinity_grid.services.trailing_market_dispatch_bridge import pending_trailing_buys
        dispatch = TrailingDispatchStore(self._trailing_reconcile_engine)
        dispatch.init_schema()
        manager = TrailingOrderManager(
            self._trailing_positions, self._trailing_sell_routes, dispatch,
            userref=self._config.userref, symbol="BTC/EUR", submit=submit,
        )
        def pending():
            return pending_trailing_buys(
                self._trailing_positions, self._trailing_sell_routes,
                userref=self._config.userref, symbol="BTC/EUR",
            )
        self._attach_trailing_dispatch_for_tests(
            pending_buys=pending, dispatch_pending=manager.dispatch_pending,
        )

    def _complete_simulated_trailing_cycle(self, *, buy_txid, expected_volume,
                                           dispatch, observations, reservations,
                                           followup_callback):
        """Verify filled sell and invoke a mock follow-up once in dry-run only."""
        if not self._config.dry_run:
            raise RuntimeError("Simulation only; live follow-up is disabled")
        if not callable(followup_callback):
            raise ValueError("A simulated follow-up callback is required")
        from infinity_grid.services.trailing_followup_gate import TrailingFollowupGate
        gate = TrailingFollowupGate(dispatch=dispatch, observations=observations,
                                    reservations=reservations)
        fresh, row = gate.reserve_verified(self._config.userref, "BTC/EUR",
                                            buy_txid, expected_volume)
        if not fresh:
            return "ALREADY_RESERVED"
        # A durable reservation is not a live order-send authorization.
        followup_callback(row)
        return "SIMULATED_FOLLOWUP"
    def _after_buy_acknowledged(self, buy_txid: str) -> None:
        store = self._trailing_buy_eligibility
        if store is None or not isinstance(buy_txid, str) or not buy_txid.strip():
            return

        try:
            store.mark_acknowledged_buy(
                self._config.userref,
                "BTC/EUR",
                buy_txid,
                enabled_at_submit=True,
            )
        except SQLAlchemyError:
            LOG.exception(
                "Could not persist trailing eligibility for buy %s; "
                "continuing normal order tracking.",
                buy_txid,
            )
    
    async def run(self) -> None:
        requested = getenv(
            "INFINITY_GRID_ATR_GRID_ENABLED", ""
        ).strip().lower()

        trailing_requested = getenv(
            "INFINITY_GRID_TRAILING_PRICE_SHADOW", ""
        ).strip().lower()

        is_btc_eur = (
            self._config.exchange.lower() == "kraken"
            and self._config.base_currency.upper()
            in {"BTC", "XBT", "XXBT"}
            and self._config.quote_currency.upper()
            in {"EUR", "ZEUR"}
        )

        self._atr_grid_active = requested == "true" and is_btc_eur
        self._atr_pricing_interval = None

        trailing_enabled = (
            trailing_requested == "true" and is_btc_eur
        )

        self._trailing_price_queue = (
            asyncio.Queue(maxsize=1000)
            if trailing_enabled
            else None
        )

        workers = []

        try:
            if self._atr_grid_active:
                workers.append(
                    asyncio.create_task(
                        self._run_atr_refresh()
                    )
                )

            if trailing_enabled:
                workers.append(
                    asyncio.create_task(
                        self._run_trailing_worker(**self._trailing_worker_dispatch_kwargs())
                    )
                )

            main_task = asyncio.create_task(super().run())

            done, pending = await asyncio.wait(
                [main_task, *workers],
                return_when=asyncio.FIRST_COMPLETED,
            )

            for task in done:
                if task is main_task:
                    await task
                else:
                    await task
                    raise RuntimeError(
                        "Trailing or ATR worker stopped unexpectedly"
                    )

        finally:
            for task in workers:
                task.cancel()

            if "main_task" in locals():
                main_task.cancel()

            await asyncio.gather(
                *workers,
                *([main_task] if "main_task" in locals() else []),
                return_exceptions=True,
            )

    async def _run_atr_refresh(self) -> None:
        """Fetch public candles off the event loop; publish only the interval."""
        refresh = AtrIntervalRefresh("XBTEUR")
        previous_error = None

        while True:
            interval = await asyncio.to_thread(refresh.refresh_if_due)
            error = refresh.last_error

            if error is not None and error != previous_error:
                LOG.warning("ATR refresh failed; retaining current interval: %s", error)

            if interval is not None:
                new_interval = float(interval)
                if new_interval != self._atr_pricing_interval or (
                    previous_error is not None and error is None
                ):
                    self._atr_pricing_interval = new_interval
                    LOG.info("ATR grid interval for XBTEUR: %.3f%%", new_interval * 100)

            previous_error = error
            await asyncio.sleep(5)
    
    def _check_extra_sell_order(self: Self) -> None:
        """
        GridHODL does not support extra sell orders, since the base asset is
        accumulated over time.
        """

    def _queue_trailing_price(self, price: float) -> None:
        """Queue BTC prices without silently dropping updates."""

        queue = getattr(self, "_trailing_price_queue", None)

        if queue is None:
            return

        try:
            queue.put_nowait(price)
        except asyncio.QueueFull:
            LOG.error(
                "Trailing price queue overflow. "
                "Stopping strategy to prevent missed price signals."
            )
            raise RuntimeError(
                "Trailing price queue overflow"
            )    
    
    async def _run_trailing_worker(
        self, *, pending_buys=None, dispatch_pending=None,
    ) -> None:
        """Process prices; allow explicit dispatch injection for integration tests."""

        if (pending_buys is None) != (dispatch_pending is None):
            raise ValueError("Both trailing dispatch callbacks must be provided")

        queue = self._trailing_price_queue
        processor = getattr(self, "_trailing_price_processor", None)

        LOG.info("Trailing worker started.")

        try:
            while True:
                price = await queue.get()

                try:
                    if processor is not None:
                        changed = await asyncio.to_thread(
                            processor.on_price,
                            Decimal(str(price)),
                        )

                        if changed:
                            LOG.info(
                                "Trailing positions updated: %s",
                                changed,
                            )

                        observe = getattr(self, "_observe_pending_trailing_buys", None)
                        if callable(observe):
                            pending = await asyncio.to_thread(observe)
                            if pending:
                                LOG.info("Trailing positions pending market dispatch: %s", len(pending))
                                reconcile = getattr(self, "_reconcile_trailing_pending", None)
                                if callable(reconcile):
                                    await asyncio.to_thread(reconcile, pending)

                        # Normal strategy startup never supplies these callbacks.
                        if pending_buys is not None and dispatch_pending is not None:
                            for buy_txid in await asyncio.to_thread(pending_buys):
                                outcome = await asyncio.to_thread(dispatch_pending, buy_txid)
                                if outcome == "UNCERTAIN":
                                    raise RuntimeError(
                                        "Trailing dispatch uncertain; reconcile before continuing"
                                    )
                                if outcome not in ("ACKNOWLEDGED", "BLOCKED", "NOT_READY"):
                                    raise RuntimeError("Unexpected trailing dispatch outcome")
                    else:
                        LOG.debug(
                            "Trailing worker received BTC/EUR price: %s",
                            price,
                        )
                finally:
                    queue.task_done()

        finally:
            LOG.info("Trailing worker stopped.")    
    
    def _on_trailing_price_update(self, price: float) -> None:
        """Observe BTC prices without modifying trailing positions."""

        enabled = (
            getenv("INFINITY_GRID_TRAILING_PRICE_SHADOW", "false")
            .strip()
            .lower()
            == "true"
        )

        if not enabled:
            return

        if (
            self._config.base_currency.upper() not in {"BTC", "XBT", "XXBT"}
            or self._config.quote_currency.upper() not in {"EUR", "ZEUR"}
        ):
            return

        LOG.debug(
            "Trailing price shadow: BTC/EUR=%s",
            price,
        )    
        self._queue_trailing_price(price)
    
    def _log_trailing_candidate(
        self, buy_txid: str | None, target_price: float, volume: float
    ) -> None:
        """Observe a candidate without owning or submitting its sell order."""
        if buy_txid is None:
            return

        if getenv("INFINITY_GRID_TRAILING_SHADOW", "").strip().lower() != "true":
            return

        if (
            self._config.exchange.lower() != "kraken"
            or self._config.base_currency.upper() not in {"BTC", "XBT", "XXBT"}
            or self._config.quote_currency.upper() not in {"EUR", "ZEUR"}
        ):
            return

        store = self._trailing_buy_eligibility
        if store is None:
            return

        try:
            eligible = store.contains(self._config.userref, "BTC/EUR", buy_txid)
        except SQLAlchemyError:
            LOG.exception(
                "Could not read trailing eligibility for buy %s; "
                "skipping shadow observation.",
                buy_txid,
            )
            return

        if not eligible:
            return
        
        target = Decimal(str(target_price))
        quantity = Decimal(str(volume))
        if not target.is_finite() or target <= 0:
            return
        if not quantity.is_finite() or quantity <= 0:
            return

        position = TrailingPosition(target_price=target)
        LOG.info(
            "Trailing shadow: buy_txid=%s target=%s volume=%s distance=%s",
            buy_txid,
            position.target_price,
            quantity,
            position.distance,
        )
    
    _trailing_sell_routes: TrailingSellRouteStore | None = None

    def _preview_sell_route(self, buy_txid: str | None) -> str:
        """Read-only preview of the intended sell route."""

        if buy_txid is None:
            return "LIMIT"

        routes = self._trailing_sell_routes

        if routes is None:
            return "LIMIT"

        existing = routes.get(
            self._config.userref,
            "BTC/EUR",
            buy_txid,
        )

        if existing is not None:
            if existing not in {"LIMIT", "TRAILING"}:
                raise ValueError("Unknown sell route")
            return existing

        eligibility = self._trailing_buy_eligibility

        if eligibility is None:
            return "LIMIT"

        if eligibility.contains(
            self._config.userref,
            "BTC/EUR",
            buy_txid,
        ):
            return "TRAILING"

        return "LIMIT"    
    
    def _limit_sell_allowed(self, buy_txid: str | None) -> bool:
        """
        Decide whether a normal limit sell is allowed.

        Existing trailing routes are protected.
        Eligible buys without a route are blocked until
        their sell route has been registered.
        """

        if buy_txid is None:
            return True

        routes = self._trailing_sell_routes

        if routes is None:
            return True

        try:
            route = routes.get(
                self._config.userref,
                "BTC/EUR",
                buy_txid,
            )

            if route == "TRAILING":
                return False

            if route == "LIMIT":
                return True

            if route is not None:
                LOG.error("Unknown sell route %r for buy %s; blocking limit sell", route, buy_txid)
                return False

            eligibility = self._trailing_buy_eligibility

            if eligibility is None:
                return True

            if eligibility.contains(
                self._config.userref,
                "BTC/EUR",
                buy_txid,
            ):
                LOG.warning(
                    "Buy %s is trailing eligible but has no sell route. "
                    "Blocking limit sell until route is registered.",
                    buy_txid,
                )
                return False

            return True

        except SQLAlchemyError:
            LOG.exception(
                "Cannot verify sell route or eligibility for buy %s. "
                "Blocking limit sell.",
                buy_txid,
            )
            return False
    
    def _new_sell_order(
        self: Self,
        order_price: float,
        txid_to_delete: str | None = None,
    ) -> None:
        """Places a new sell order."""
        if self._config.dry_run:
            LOG.info("Dry run, not placing sell order.")
            return

        
        
        if (
            getenv("INFINITY_GRID_TRAILING_ROUTE_SHADOW", "false").lower()
            == "true"
        ):
            try:
                preview = self._preview_sell_route(txid_to_delete)
                LOG.info(
                    "Trailing route shadow: buy=%s, route=%s",
                    txid_to_delete,
                    preview,
                )
            except (SQLAlchemyError, ValueError):
                LOG.exception(
                    "Trailing route preview failed for buy %s",
                    txid_to_delete,
                )
        if not self._limit_sell_allowed(txid_to_delete):
            return
        LOG.debug("Check conditions for placing a sell order...")

        # ======================================================================
        volume: float | None = None
        if txid_to_delete is not None:  # If corresponding buy order filled

            # Add the txid of the corresponding buy order to the unsold buy
            # order txids in order to ensure that the corresponding sell order
            # will be placed - even if placing now fails.
            if not self._unsold_buy_order_txids_table.get(  # type: ignore[no-untyped-call]
                filters={"txid": txid_to_delete},
            ).first():
                self._unsold_buy_order_txids_table.add(
                    txid=txid_to_delete,
                    price=order_price,
                )

            # ==================================================================
            # Get the corresponding buy order in order to retrieve the volume.
            corresponding_buy_order: OrderInfoSchema = (
                self._rest_api.get_order_with_retry(txid=txid_to_delete)
            )

            # In some cases the corresponding buy order is not closed yet and
            # the vol_exec is missing. In this case, the function will be
            # called again after a short delay.
            if (
                corresponding_buy_order.status != self._exchange_domain.CLOSED
                or corresponding_buy_order.vol_exec == 0
            ):
                LOG.warning(
                    "Can't place sell order, since the corresponding buy order"
                    " is not closed yet. Retry in 1 second. (order: %s)",
                    corresponding_buy_order,
                )
                sleep(1)
                self._new_sell_order(
                    order_price=order_price,
                    txid_to_delete=txid_to_delete,
                )
                return
        order_price = float(
            self._rest_api.truncate(
                amount=order_price,
                amount_type="price",
            ),
        )

        # Respect the fee to not reduce the quote currency over time, while
        # accumulating the base currency.
        volume = float(
            self._rest_api.truncate(
                amount=Decimal(self._config.amount_per_grid)
                / (Decimal(order_price) * (1 - (2 * Decimal(self._config.fee)))),
                amount_type="volume",
            ),
        )

        # ======================================================================
        # Check if there is enough base currency available for selling.
        fetched_balances = self._rest_api.get_pair_balance()

        if fetched_balances.base_available >= volume:
            self._log_trailing_candidate(txid_to_delete, order_price, volume)
            # Place new sell order, append id to pending list, and delete
            # corresponding buy order from local orderbook.
            LOG.info(
                "Placing order to sell %s %s @ %s %s.",
                volume,
                self._config.base_currency,
                order_price,
                self._config.quote_currency,
            )

            placed_order = self._rest_api.create_order(
                ordertype="limit",
                side=self._exchange_domain.SELL,
                volume=volume,
                price=order_price,
                userref=self._config.userref,
                validate=self._config.dry_run,
            )

            self._pending_txids_table.add(placed_order.txid)

            if txid_to_delete is not None:
                # Other than with buy orders, we can only delete the
                # corresponding buy order if the sell order was placed.
                self._orderbook_table.remove(filters={"txid": txid_to_delete})
                self._unsold_buy_order_txids_table.remove(txid=txid_to_delete)

            self._assign_order_by_txid(txid=placed_order.txid)
            return

        # ======================================================================
        # Not enough funds to sell
        message = f"⚠️ {self._config.name} ({self._rest_api.rest_symbol})\n"
        message += f"├ Not enough {self._config.base_currency}\n"
        message += f"├ to sell {volume} {self._config.base_currency}\n"
        message += f"└ for {order_price} {self._config.quote_currency}"

        self._event_bus.publish(
            "notification",
            data={"message": message},
        )
        LOG.warning("Current balances: %s", fetched_balances)

        if txid_to_delete is not None:
            # TODO: Check if this is appropriate or not
            # ... This would only be the case for GridHODL and SWING, while
            # those should always have enough base currency available... but
            # lets check this for a while. The only case I can think of would be
            # in case the user takes money out of the account while processing a
            # filled buy order. But this should not happen in a production
            # environment.
            LOG.warning(
                "Not enough funds to place sell order for txid '%s'",
                txid_to_delete,
            )
            self._orderbook_table.remove(filters={"txid": txid_to_delete})
 
 
