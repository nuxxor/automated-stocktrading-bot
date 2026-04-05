"""
BTC Daily Trading Bot.

Main bot that orchestrates:
- Market finding (daily BTC price range market)
- Grid buying (main $0.24-$0.29)
- Selling in tiers up to target range
- Time window enforcement (15:50-17:50 TSI)
- Forced exit when the trading window closes
"""

import asyncio
import csv
import logging
import math
import os
import signal
import sys
from datetime import date, datetime, timedelta, timezone, time
from typing import Dict, Optional

from .config import BotConfig
from .market_calendar import USMarketCalendar
from .market_finder import BTCMarketFinder, BTCMarketInfo, BTCOutcomeInfo
from .trader import PolymarketTrader, DryRunTrader, OrderSide, OrderType
from .state_manager import StateManager, PositionState

logger = logging.getLogger(__name__)


class BTCDailyBot:
    """
    BTC Daily Price Range Trading Bot.

    Strategy:
    - Find today's "Bitcoin price on {date}?" market
    - Select the closest range to BTC spot price
    - Buy the selected range between $0.24 - $0.29
    - Grid accumulation with multiple levels
    - Sell in tiers from sell_min_price to sell_max_price
    - Only trade during 15:50 - 17:50 TSI
    - Force exit when the trading window closes
    - Skip weekends and US market holidays/early closes

    NEVER buys above $0.29!
    """

    def __init__(self, config: Optional[BotConfig] = None):
        self.config = config or BotConfig()
        self.config.validate()

        # Components
        self.market_finder = BTCMarketFinder()
        self.market_calendar = USMarketCalendar()
        self.state_manager = StateManager(self.config.state_file)

        # Trader (dry run or live)
        if self.config.dry_run:
            self.trader = DryRunTrader()
            logger.info("Running in DRY RUN mode - no real trades")
        else:
            self.trader = PolymarketTrader(
                api_key=self.config.api_key,
                api_secret=self.config.api_secret,
                api_passphrase=self.config.api_passphrase,
                private_key=self.config.private_key,
                proxy_wallet=self.config.proxy_wallet,
                dry_run=False,
            )
            logger.warning("Running in LIVE mode - real trades will be executed!")

        # Current market
        self.current_market: Optional[BTCMarketInfo] = None
        self.current_outcome: Optional[BTCOutcomeInfo] = None
        self.current_token_id: Optional[str] = None
        self.current_budget_usd: float = 0.0

        # Running flag
        self._running = False
        self._shutdown_event = asyncio.Event()
        self._shutdown_count = 0
        self._last_order_sync = datetime.min
        self._was_in_window = False
        self._pending_exit = False
        self._last_exit_attempt = datetime.min.replace(tzinfo=timezone.utc)
        self._closed_day_exit_day = ""
        self._closed_day_exit_done = False
        self._last_closed_day_attempt = datetime.min.replace(tzinfo=timezone.utc)
        self._metrics_last = datetime.min.replace(tzinfo=timezone.utc)
        self._metrics_path: Optional[str] = None
        self._metrics_header_written = False
        self._delay_buys_until: Optional[time] = None
        self._delay_buy_active = False
        self._delay_window_checked = False
        self._buy_focus_active = False
        self._sell_aggressive_active = False
        self._last_sell_attempt = datetime.min.replace(tzinfo=timezone.utc)
        self._last_rebalance = datetime.min.replace(tzinfo=timezone.utc)
        self._last_position_sync = datetime.min.replace(tzinfo=timezone.utc)

        self._balance_cache_value: Optional[float] = None
        self._balance_cache_time: Optional[datetime] = None

        # BTC price history for volatility calculation
        self._btc_price_history: list[tuple[datetime, float]] = []
        self._btc_history_max_age = timedelta(minutes=15)  # Keep 15 min of data

    async def _interruptible_sleep(self, seconds: float, allow_interrupts: bool = True) -> bool:
        """Sleep that can be interrupted by shutdown. Returns True if interrupted."""
        if not allow_interrupts:
            await asyncio.sleep(seconds)
            return False
        try:
            await asyncio.wait_for(
                self._shutdown_event.wait(),
                timeout=seconds
            )
            return True  # Was interrupted
        except asyncio.TimeoutError:
            return False  # Normal timeout

    def _get_tsi_time(self) -> datetime:
        """Get current time in TSI (Turkey Standard Time, UTC+3)."""
        utc_now = datetime.now(timezone.utc)
        tsi_offset = timezone(timedelta(hours=self.config.timezone_offset_hours))
        return utc_now.astimezone(tsi_offset)

    def _get_noon_et(self) -> datetime:
        """Get today's noon ET (12:00 US Eastern) as UTC datetime."""
        utc_now = datetime.now(timezone.utc)
        # US Eastern: UTC-5 (EST) or UTC-4 (EDT)
        # Approximate: use -5 for winter, -4 for summer
        # DST typically: 2nd Sunday March to 1st Sunday November
        month = utc_now.month
        if 3 <= month <= 10:
            # Rough EDT (summer)
            et_offset = -4
        else:
            # Rough EST (winter)
            et_offset = -5

        # Noon ET in UTC
        noon_et_utc = utc_now.replace(
            hour=12 - et_offset,  # 12:00 ET -> UTC
            minute=0,
            second=0,
            microsecond=0
        )
        # If we're past noon ET today, it's tomorrow's settlement
        if utc_now > noon_et_utc:
            noon_et_utc += timedelta(days=1)
        return noon_et_utc

    def _get_time_to_noon_et_minutes(self) -> float:
        """Get minutes until noon ET settlement."""
        utc_now = datetime.now(timezone.utc)
        noon_et = self._get_noon_et()
        delta = noon_et - utc_now
        return delta.total_seconds() / 60.0

    def _record_btc_price(self, price: float) -> None:
        """Record BTC price for volatility calculation."""
        now = datetime.now(timezone.utc)
        self._btc_price_history.append((now, price))
        # Prune old entries
        cutoff = now - self._btc_history_max_age
        self._btc_price_history = [
            (t, p) for t, p in self._btc_price_history if t > cutoff
        ]

    def _calculate_volatility(self, lookback_minutes: int = 5) -> Optional[float]:
        """
        Calculate realized volatility over the last N minutes.
        Returns annualized volatility as a decimal (e.g., 0.50 = 50%).
        """
        if len(self._btc_price_history) < 2:
            return None

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(minutes=lookback_minutes)
        recent = [(t, p) for t, p in self._btc_price_history if t > cutoff]

        if len(recent) < 2:
            return None

        # Calculate log returns
        returns = []
        for i in range(1, len(recent)):
            prev_price = recent[i-1][1]
            curr_price = recent[i][1]
            if prev_price > 0:
                log_return = math.log(curr_price / prev_price)
                returns.append(log_return)

        if len(returns) < 2:
            return None

        # Standard deviation of returns
        mean_return = sum(returns) / len(returns)
        variance = sum((r - mean_return) ** 2 for r in returns) / len(returns)
        std_dev = math.sqrt(variance)

        # Annualize (assuming ~10 second intervals, ~6 per minute, ~8640 per day)
        # Annualization factor: sqrt(365 * 24 * 60 * 6) ≈ 1870
        annualized = std_dev * 1870
        return annualized

    def _delay_until_time(self) -> time:
        return time(self.config.delay_buys_until_hour, self.config.delay_buys_until_minute)

    @staticmethod
    def _is_time_in_window(current_time: time, start: time, end: time) -> bool:
        if start <= end:
            return start <= current_time <= end
        return current_time >= start or current_time <= end

    def _buy_focus_window(self) -> tuple[time, time]:
        return (
            time(self.config.buy_focus_start_hour, self.config.buy_focus_start_minute),
            time(self.config.buy_focus_end_hour, self.config.buy_focus_end_minute),
        )

    def _sell_aggressive_window(self) -> tuple[time, time]:
        return (
            time(self.config.sell_aggressive_start_hour, self.config.sell_aggressive_start_minute),
            time(self.config.sell_aggressive_end_hour, self.config.sell_aggressive_end_minute),
        )

    def _update_buy_delay_state(self, current_price: Optional[float]) -> bool:
        """Set delay window based on first window price and current time."""
        if not self.config.delay_buys_enabled:
            self._delay_buys_until = None
            self._delay_buy_active = False
            self._delay_window_checked = True
            return False

        tsi_now = self._get_tsi_time().time()
        delay_until = self._delay_until_time()

        if self._delay_buys_until and tsi_now >= self._delay_buys_until:
            self._delay_buys_until = None

        if not self._delay_window_checked:
            if (
                current_price is not None
                and current_price >= self.config.delay_buys_price_threshold
                and tsi_now < delay_until
            ):
                self._delay_buys_until = delay_until
            self._delay_window_checked = True

        active = self._delay_buys_until is not None
        if active and not self._delay_buy_active:
            logger.info(
                "Delaying buys until %02d:%02d TSI (price %.3f >= %.3f)",
                self.config.delay_buys_until_hour,
                self.config.delay_buys_until_minute,
                current_price or 0.0,
                self.config.delay_buys_price_threshold,
            )
        if not active and self._delay_buy_active:
            logger.info("Buy delay lifted; placing grid orders")

        self._delay_buy_active = active
        return active

    def _update_buy_focus_state(self) -> bool:
        """Track whether we should place new buy orders right now."""
        if not self.config.buy_focus_enabled:
            self._buy_focus_active = True
            return True

        tsi_now = self._get_tsi_time().time()
        start, end = self._buy_focus_window()
        active = self._is_time_in_window(tsi_now, start, end)

        if active and not self._buy_focus_active:
            logger.info(
                "Buy focus window active (%02d:%02d-%02d:%02d TSI)",
                self.config.buy_focus_start_hour,
                self.config.buy_focus_start_minute,
                self.config.buy_focus_end_hour,
                self.config.buy_focus_end_minute,
            )
        if not active and self._buy_focus_active:
            logger.info("Buy focus window closed")

        self._buy_focus_active = active
        return active

    def _update_sell_aggressive_state(self) -> bool:
        """Track aggressive sell window state."""
        if not self.config.sell_aggressive_enabled:
            self._sell_aggressive_active = False
            return False

        tsi_now = self._get_tsi_time().time()
        start, end = self._sell_aggressive_window()
        active = self._is_time_in_window(tsi_now, start, end)

        if active and not self._sell_aggressive_active:
            logger.info(
                "Aggressive sell window active (%02d:%02d-%02d:%02d TSI)",
                self.config.sell_aggressive_start_hour,
                self.config.sell_aggressive_start_minute,
                self.config.sell_aggressive_end_hour,
                self.config.sell_aggressive_end_minute,
            )
        if not active and self._sell_aggressive_active:
            logger.info("Aggressive sell window closed")

        self._sell_aggressive_active = active
        return active

    def _is_trading_window(self) -> bool:
        """Check if we're within the trading time window."""
        now = self._get_tsi_time()
        current_time = now.time()

        start = self.config.get_start_time()
        end = self.config.get_end_time()

        in_window = start <= current_time <= end

        if not in_window:
            logger.debug(
                f"Outside trading window. Current: {current_time.strftime('%H:%M')}, "
                f"Window: {start.strftime('%H:%M')} - {end.strftime('%H:%M')} TSI"
            )

        return in_window

    def _get_market_date(self, now_utc: Optional[datetime] = None) -> date:
        """Get the current market date in US/Eastern."""
        utc_now = now_utc or datetime.now(timezone.utc)
        return self.market_calendar.get_market_date(utc_now)

    def _get_closed_reason(self, tsi_now: datetime, market_date: date) -> str:
        """Return a reason string if trading should be closed today."""
        if not self.config.trade_weekends and tsi_now.weekday() >= 5:
            return "Weekend"
        if self.config.skip_us_market_holidays and self.market_calendar.is_holiday(market_date):
            return "Holiday"
        if self.config.skip_us_market_early_closes and self.market_calendar.is_early_close(market_date):
            return "Early close"
        return ""

    def _get_time_until_window(self) -> timedelta:
        """Get time until next trading window opens."""
        now = self._get_tsi_time()
        current_time = now.time()
        start = self.config.get_start_time()

        if current_time < start:
            # Window opens later today
            start_dt = now.replace(
                hour=start.hour,
                minute=start.minute,
                second=0,
                microsecond=0
            )
            return start_dt - now
        else:
            # Window opens tomorrow
            tomorrow = now + timedelta(days=1)
            start_dt = tomorrow.replace(
                hour=start.hour,
                minute=start.minute,
                second=0,
                microsecond=0
            )
            return start_dt - now

    async def _find_market(self) -> Optional[BTCMarketInfo]:
        """Find today's BTC price market."""
        try:
            market = await self.market_finder.find_todays_market()

            if market:
                logger.info(f"Found market: {market.question}")
                return market
            else:
                logger.warning("No BTC market found for today")
                return None

        except Exception as e:
            logger.error(f"Error finding market: {e}")
            return None

    async def _select_target_outcome(self, market: BTCMarketInfo) -> Optional[BTCOutcomeInfo]:
        """Select the closest price band to current BTC spot price."""
        spot_price = await self.market_finder.get_spot_price()
        if spot_price is None:
            logger.warning("Could not fetch BTC spot price")
            return None

        outcome = self.market_finder.select_closest_outcome(market, spot_price)
        if outcome is None:
            logger.warning("Could not select a target outcome")
            return None

        logger.info(
            f"Spot: ${spot_price:,.2f} -> Target: {outcome.name} "
            f"@ ${outcome.price:.3f}"
        )
        return outcome

    async def _compute_daily_budget(self, opening_price: Optional[float] = None) -> Optional[float]:
        """Compute daily budget based on configuration and balance."""
        balance = await self._get_available_balance()

        if self.config.daily_budget_pct is not None:
            if balance is None:
                logger.error("Balance unavailable for budget percentage")
                return None
            budget = balance * self.config.daily_budget_pct
        else:
            budget = self.config.daily_budget_usd
            if balance is not None:
                budget = min(budget, balance)

        planned_levels = self.config.get_grid_levels(budget, opening_price=opening_price)
        min_total = self.config.min_order_size * max(1, len(planned_levels))
        if not planned_levels or budget < min_total:
            # Use warning instead of error since bot can continue in sell-only mode
            position = self.state_manager.get_position_shares()
            if position >= 1.0:
                logger.warning(
                    f"Budget ${budget:.2f} too low for new orders - will continue monitoring sells "
                    f"(position: {position:.0f} shares)"
                )
            else:
                logger.error(
                    f"Budget ${budget:.2f} too low for {len(planned_levels)} levels "
                    f"(min ${min_total:.2f})"
                )
            return None

        self.current_budget_usd = budget
        if balance is not None:
            logger.info(f"Balance: ${balance:.2f} | Budget: ${budget:.2f}")
        else:
            logger.info(f"Budget: ${budget:.2f}")

        return budget

    def _invalidate_balance_cache(self):
        """Clear the balance cache to force a fresh fetch."""
        self._balance_cache_value = None
        self._balance_cache_time = None

    async def _get_available_balance(self) -> Optional[float]:
        """Get available balance minus value reserved by open BUY orders."""
        now = datetime.now(timezone.utc)
        if self._balance_cache_time and self._balance_cache_value is not None:
            if (now - self._balance_cache_time).total_seconds() < 30:
                return self._balance_cache_value

        balance = None
        if self.config.dry_run and self.config.use_live_balance_in_dry_run:
            balance = await self._get_live_balance()
        else:
            balance = await self.trader.get_balance()

        if balance is not None:
            # Subtract value of open BUY orders (they reserve allowance)
            reserved = await self._get_reserved_by_open_orders()
            balance = max(0.0, balance - reserved)
            self._balance_cache_value = balance
            self._balance_cache_time = now

        return balance

    async def _get_reserved_by_open_orders(self) -> float:
        """Calculate total value reserved by open BUY orders."""
        if self.config.dry_run:
            return 0.0

        try:
            open_orders = await self.trader.get_open_orders(self.current_token_id)
            reserved = 0.0
            for order in open_orders:
                side = order.get("side", "").upper()
                if side != "BUY":
                    continue
                price = float(order.get("price", 0))
                # Get original size and matched size
                original_size = float(
                    order.get("original_size")
                    or order.get("originalSize")
                    or order.get("size", 0)
                )
                matched_size = float(
                    order.get("size_matched")
                    or order.get("sizeMatched", 0)
                )
                remaining = original_size - matched_size
                if remaining > 0:
                    reserved += price * remaining
            if reserved > 0:
                logger.info(f"Open BUY orders reserving ${reserved:.2f}")
            return reserved
        except Exception as e:
            logger.warning(f"Could not calculate reserved balance: {e}")
            return 0.0

    async def _get_live_balance(self) -> Optional[float]:
        """Fetch live balance even during dry run (read-only)."""
        if not all([
            self.config.api_key,
            self.config.api_secret,
            self.config.api_passphrase,
            self.config.private_key,
            self.config.proxy_wallet,
        ]):
            logger.warning("Live balance unavailable: API credentials missing")
            return None

        try:
            live_trader = PolymarketTrader(
                api_key=self.config.api_key,
                api_secret=self.config.api_secret,
                api_passphrase=self.config.api_passphrase,
                private_key=self.config.private_key,
                proxy_wallet=self.config.proxy_wallet,
                dry_run=False,
            )
            balance = await live_trader.get_balance()
            await live_trader.close()
            return balance
        except Exception as e:
            logger.warning(f"Live balance fetch failed: {e}")
            return None

    async def _sync_position_from_exchange(self, token_id: str) -> None:
        """
        Sync the bot's persisted position state with the exchange position for `token_id`.

        This is important when you trade manually from the same wallet: the bot should
        know the *real* position size so it can sell/force-exit the full exposure.
        """
        if self.config.dry_run or not token_id:
            return

        try:
            positions = await self.trader.get_positions()
        except Exception as exc:
            logger.warning(f"Position sync failed: {exc}")
            return

        match = next((p for p in positions if p.token_id == token_id and p.size > 0), None)
        state_pos = self.state_manager.state.position

        if match is None:
            if state_pos and state_pos.token_id == token_id and state_pos.total_shares > 0:
                logger.warning(
                    "Clearing stale position from state (token %s had %.2f shares locally, 0 on exchange)",
                    token_id,
                    state_pos.total_shares,
                )
                self.state_manager.state.position = None
                self.state_manager.save()
            return

        total_shares = float(match.size)
        avg_entry = float(match.avg_entry_price or 0.0)
        total_cost = total_shares * avg_entry

        if (
            state_pos is None
            or state_pos.token_id != token_id
            or abs(state_pos.total_shares - total_shares) > 0.01
            or abs(state_pos.avg_entry_price - avg_entry) > 1e-6
        ):
            self.state_manager.state.position = PositionState(
                token_id=token_id,
                total_shares=total_shares,
                avg_entry_price=avg_entry,
                total_cost=total_cost,
            )
            self.state_manager.save()
            logger.info(
                "Synced position from exchange: %.2f shares @ $%.3f (token %s)",
                total_shares,
                avg_entry,
                token_id,
            )

    async def _match_open_orders_to_grid(self):
        """Match existing exchange orders to grid levels by price (on restart)."""
        if not self.current_token_id:
            return

        open_orders = await self.trader.get_open_orders(self.current_token_id)
        if not open_orders:
            return

        # Build a map of price -> order for BUY orders
        buy_orders_by_price = {}
        for order in open_orders:
            side = str(order.get("side", "")).upper()
            if side != "BUY":
                continue
            order_id = (
                order.get("orderID")
                or order.get("order_id")
                or order.get("id")
            )
            price_str = order.get("price") or order.get("original_price")
            if order_id and price_str:
                try:
                    price = float(price_str)
                    buy_orders_by_price[price] = order_id
                except (TypeError, ValueError):
                    pass

        # Match to grid levels
        matched_count = 0
        for idx, level in enumerate(self.state_manager.state.grid_levels):
            if level.filled or level.order_id:
                continue

            # Look for a matching order by price (with small tolerance)
            for order_price, order_id in buy_orders_by_price.items():
                if abs(order_price - level.price) < 0.001:
                    level.order_id = order_id
                    level.placed_time = datetime.now().isoformat()
                    matched_count += 1
                    logger.info(f"Matched existing order {order_id} to grid level ${level.price:.3f}")
                    # Remove from available orders
                    del buy_orders_by_price[order_price]
                    break

        if matched_count > 0:
            self.state_manager.save()
            logger.info(f"Matched {matched_count} existing orders to grid levels")

    async def _sync_open_orders(self, current_price: float):
        """Sync open orders and mark filled grid levels."""
        if not self.current_token_id:
            return

        if self.config.dry_run:
            for idx, level in self.state_manager.get_unfilled_grid_levels():
                if level.order_id and current_price <= level.price:
                    shares = level.amount_usd / level.price
                    self.state_manager.record_buy(
                        price=level.price,
                        shares=shares,
                        amount_usd=level.amount_usd,
                        order_id=level.order_id,
                        grid_level_index=idx,
                    )
            return

        open_orders = await self.trader.get_open_orders(self.current_token_id)
        open_ids = set()
        for order in open_orders:
            order_id = (
                order.get("orderID")
                or order.get("order_id")
                or order.get("id")
            )
            if order_id:
                open_ids.add(order_id)

        for idx, level in self.state_manager.get_unfilled_grid_levels():
            if not level.order_id:
                continue
            if level.order_id in open_ids:
                continue

            order_info = await self.trader.get_order(level.order_id)
            status = ""
            remaining = None
            filled_size = None

            if isinstance(order_info, dict):
                status = str(order_info.get("status", "")).lower()
                remaining = (
                    order_info.get("remainingSize")
                    or order_info.get("remaining_size")
                    or order_info.get("sizeRemaining")
                )
                filled_size = (
                    order_info.get("sizeMatched")
                    or order_info.get("filledSize")
                    or order_info.get("filled_size")
                )

            if status in {"cancelled", "canceled", "expired"}:
                # Mark as skipped so we don't re-place manually cancelled orders
                self.state_manager.clear_buy_order(idx, skip=True)
                continue

            try:
                remaining_val = float(remaining) if remaining is not None else None
            except (TypeError, ValueError):
                remaining_val = None

            try:
                filled_val = float(filled_size) if filled_size is not None else None
            except (TypeError, ValueError):
                filled_val = None

            if status in {"filled", "matched", "executed"} or remaining_val == 0:
                shares = filled_val or (level.amount_usd / level.price)
                self.state_manager.record_buy(
                    price=level.price,
                    shares=shares,
                    amount_usd=level.amount_usd,
                    order_id=level.order_id,
                    grid_level_index=idx,
                )
                # Invalidate balance cache after fill
                self._invalidate_balance_cache()
                continue

            # Order not found and not in a known state - likely manually cancelled
            logger.warning(
                f"Order {level.order_id} no longer open; marking as skipped"
            )
            self.state_manager.clear_buy_order(idx, skip=True)

    async def _place_grid_orders(self, current_price: Optional[float] = None):
        """Place GTC buy orders for unfilled grid levels."""
        if not self.current_token_id:
            return

        price_ceiling = None
        if current_price is not None:
            price_ceiling = min(
                current_price + self.config.slippage_tolerance,
                self.config.max_buy_price,
            )

        # Get available balance and track remaining as we place orders
        available_balance = await self._get_available_balance()
        if available_balance is None or available_balance <= 0:
            logger.warning("No available balance for grid orders")
            return

        remaining_balance = available_balance

        unplaced = list(self.state_manager.get_unplaced_grid_levels())
        if current_price is not None and current_price > self.config.max_buy_price:
            # Prioritize higher prices when spot is above the buy ceiling.
            unplaced.sort(key=lambda item: item[1].price, reverse=True)

        for idx, level in unplaced:
            order_price = level.price
            if price_ceiling is not None and order_price > price_ceiling:
                order_price = price_ceiling
            if order_price > self.config.max_buy_price:
                continue

            # Check if we have enough balance for this order
            order_cost = level.amount_usd
            if order_cost > remaining_balance:
                # Scale down to available balance if possible
                if remaining_balance >= self.config.min_order_size:
                    order_cost = remaining_balance
                    logger.info(f"Scaling order from ${level.amount_usd:.2f} to ${order_cost:.2f} (available balance)")
                else:
                    logger.warning(f"Skipping order: ${order_cost:.2f} exceeds remaining balance ${remaining_balance:.2f}")
                    continue

            shares = order_cost / order_price
            result = await self.trader.place_limit_order(
                token_id=self.current_token_id,
                side=OrderSide.BUY,
                price=order_price,
                size=shares,
                order_type=OrderType.LIMIT,
            )

            if result.success:
                remaining_balance -= order_cost
                if result.order_id:
                    self.state_manager.record_buy_order(idx, result.order_id)
                else:
                    logger.error("Order placement missing order id; will retry")
            else:
                logger.error(f"Buy order failed at ${order_price:.3f}: {result.error}")
                error_text = str(result.error or "").lower()
                if "not enough balance" in error_text or "allowance" in error_text:
                    logger.warning("Stopping grid placement due to balance/allowance limits")
                    break

    async def _update_sell_grid_orders(self):
        """
        Place/update GTC sell orders when buys exceed threshold.

        Called after each buy fill to update sell order quantities.
        """
        if not self.config.preplace_sell_orders:
            return
        if not self.current_token_id:
            return

        # Get current position
        shares = self.state_manager.get_position_shares()
        if shares < 5.0:
            return

        # Check if we've crossed the buy threshold
        daily_stats = self.state_manager.state.daily_stats
        if not daily_stats:
            return

        # Calculate total budget for threshold check
        grid_levels = self.state_manager.state.grid_levels
        total_budget = sum(gl.amount_usd for gl in grid_levels)
        if total_budget <= 0:
            return

        bought_pct = daily_stats.total_bought_usd / total_budget
        if bought_pct < self.config.preplace_sell_threshold_pct:
            logger.debug(
                f"Buys at {bought_pct:.1%}, below {self.config.preplace_sell_threshold_pct:.0%} threshold"
            )
            return

        # Get unfilled sell levels
        unfilled_sells = self.state_manager.get_unfilled_sell_levels()
        if not unfilled_sells:
            return

        # Check if sell orders already exist
        # Track by checking if ANY sell orders exist (not by shares, since some might fail)
        existing_sell_orders = [
            sl.order_id for _, sl in unfilled_sells if sl.order_id
        ]

        # If we have existing sell orders, check if position changed significantly
        if existing_sell_orders:
            # Use a stored value of last position we placed sells for
            if not hasattr(self, '_last_sell_position_size'):
                self._last_sell_position_size = 0

            if self._last_sell_position_size > 0:
                change_pct = abs(shares - self._last_sell_position_size) / self._last_sell_position_size
                if change_pct < 0.10:  # Less than 10% change
                    return  # No need to update

                logger.info(
                    f"Position changed {change_pct:.1%} ({self._last_sell_position_size:.0f} -> {shares:.0f}), "
                    f"updating sell orders"
                )

            await self.trader.cancel_orders(existing_sell_orders)
            self.state_manager.clear_all_sell_orders()

        # Track that we're placing sells for this position size
        self._last_sell_position_size = shares

        # Calculate shares per sell level using weights
        sell_weights = self.config.get_sell_weights()
        total_weight = sum(
            sell_weights[idx] if idx < len(sell_weights) else 1.0
            for idx, _ in unfilled_sells
        )
        if total_weight <= 0:
            total_weight = len(unfilled_sells)

        logger.info(f"Placing sell orders for {shares:.2f} shares across {len(unfilled_sells)} levels")

        # Track remaining shares to avoid exceeding total
        remaining_shares = shares

        for i, (idx, level) in enumerate(unfilled_sells):
            if remaining_shares < 5.0:
                logger.warning(f"Not enough remaining shares ({remaining_shares:.2f}) for level ${level.price:.3f}")
                break

            # For the last level, use ALL remaining shares to avoid dust
            is_last_level = (i == len(unfilled_sells) - 1)
            if is_last_level:
                shares_for_level = remaining_shares
            else:
                weight = sell_weights[idx] if idx < len(sell_weights) else 1.0
                shares_for_level = shares * (weight / total_weight)
                shares_for_level = max(shares_for_level, 5.0)  # Min order size
                shares_for_level = min(shares_for_level, remaining_shares)  # Don't exceed remaining

            # Round DOWN to 2 decimals to avoid floating point rounding issues
            shares_for_level = math.floor(shares_for_level * 100) / 100

            result = await self.trader.place_limit_order(
                token_id=self.current_token_id,
                side=OrderSide.SELL,
                price=level.price,
                size=shares_for_level,
                order_type=OrderType.LIMIT,
            )

            if result.success and result.order_id:
                self.state_manager.record_sell_order(idx, result.order_id, shares_for_level)
                remaining_shares -= shares_for_level
                logger.info(
                    f"Placed sell order: {shares_for_level:.2f} shares @ ${level.price:.3f}"
                )
            else:
                logger.error(f"Sell order failed at ${level.price:.3f}: {result.error}")

    async def _cancel_open_orders(self, token_id: Optional[str], clear_grid_orders: bool = False):
        """Cancel open orders for a token id."""
        if not token_id:
            return

        open_orders = await self.trader.get_open_orders(token_id)
        order_ids = []
        for order in open_orders:
            order_id = (
                order.get("orderID")
                or order.get("order_id")
                or order.get("id")
            )
            if order_id:
                order_ids.append(order_id)

        if order_ids:
            await self.trader.cancel_orders(order_ids)
        if clear_grid_orders:
            self.state_manager.clear_pending_buy_orders()

    def _parse_order_book_side(self, book: Dict, side: str) -> list[tuple[float, float]]:
        """Parse bid/ask levels from a Polymarket order book."""
        key = "bids" if side == "bid" else "asks"
        raw_levels = book.get(key) if isinstance(book, dict) else None
        if not raw_levels:
            return []

        parsed: list[tuple[float, float]] = []
        for level in raw_levels:
            price = None
            size = None
            if isinstance(level, dict):
                price = level.get("price") or level.get("p")
                size = (
                    level.get("size")
                    or level.get("quantity")
                    or level.get("qty")
                    or level.get("amount")
                )
            elif isinstance(level, (list, tuple)) and len(level) >= 2:
                price, size = level[0], level[1]

            try:
                price_val = float(price)
                size_val = float(size)
            except (TypeError, ValueError):
                continue

            if price_val <= 0 or size_val <= 0:
                continue

            parsed.append((price_val, size_val))

        parsed.sort(key=lambda x: x[0], reverse=(side == "bid"))
        return parsed

    def _parse_order_book_bids(self, book: Dict) -> list[tuple[float, float]]:
        """Parse bid levels from a Polymarket order book."""
        return self._parse_order_book_side(book, "bid")

    def _get_order_book_top(self, book: Dict) -> Dict[str, Optional[float]]:
        """Return top-of-book stats for a token."""
        bids = self._parse_order_book_side(book, "bid")
        asks = self._parse_order_book_side(book, "ask")
        bid_price = bids[0][0] if bids else None
        bid_size = bids[0][1] if bids else None
        ask_price = asks[0][0] if asks else None
        ask_size = asks[0][1] if asks else None
        mid = None
        spread = None
        if bid_price is not None and ask_price is not None:
            mid = (bid_price + ask_price) / 2
            spread = ask_price - bid_price

        return {
            "bid": bid_price,
            "bid_size": bid_size,
            "ask": ask_price,
            "ask_size": ask_size,
            "mid": mid,
            "spread": spread,
        }

    def _get_metrics_path(self) -> Optional[str]:
        """Build the metrics CSV path for the current market date."""
        data_dir = os.path.dirname(self.config.state_file)
        if not data_dir:
            return None

        date_str = self.state_manager.state.current_date
        if not date_str and self.current_market:
            date_str = self.current_market.market_date.strftime("%Y-%m-%d")
        if not date_str:
            return None

        filename = f"btc_daily_metrics_{date_str}.csv"
        return os.path.join(data_dir, filename)

    def _ensure_metrics_header(self, path: str, headers: list[str]) -> None:
        """Ensure the metrics CSV has a header row."""
        if not path:
            return

        if path != self._metrics_path:
            self._metrics_path = path
            self._metrics_header_written = False

        if self._metrics_header_written:
            return

        needs_header = not os.path.exists(path) or os.path.getsize(path) == 0
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if needs_header:
            with open(path, "a", newline="") as csvfile:
                writer = csv.writer(csvfile)
                writer.writerow(headers)

        self._metrics_header_written = True

    def _metrics_headers(self) -> list[str]:
        """CSV headers for metrics logging."""
        return [
            "timestamp_utc",
            "timestamp_tsi",
            "market_date",
            "market_slug",
            "outcome_label",
            "range_low",
            "range_high",
            "spot_price",
            "distance_to_spot",
            # New: Settlement & edge metrics
            "time_to_noon_et_min",
            "dist_to_lower_edge",
            "dist_to_upper_edge",
            "btc_in_band",
            "rv_5m",
            "rv_15m",
            # Price data
            "gamma_yes_price",
            "gamma_no_price",
            "yes_bid",
            "yes_bid_size",
            "yes_ask",
            "yes_ask_size",
            "yes_mid",
            "yes_spread",
            "no_bid",
            "no_bid_size",
            "no_ask",
            "no_ask_size",
            "no_mid",
            "no_spread",
            "yes_no_mid_sum",
            "yes_mid_ratio",
            # Position & P&L
            "position_shares",
            "position_avg_entry",
            "position_cost",
            "unrealized_pnl",
            "realized_pnl",
            "total_pnl",
            # Grid status
            "grid_filled_count",
            "grid_total_count",
            "sell_filled_count",
            "sell_total_count",
            # Market info
            "budget_usd",
            "market_liquidity",
            "market_volume_24h",
        ]

    @staticmethod
    def _metrics_value(value: Optional[float], decimals: Optional[int] = None) -> str:
        """Format metric values for CSV."""
        if value is None:
            return ""
        if decimals is not None:
            return f"{value:.{decimals}f}"
        return str(value)

    async def _log_metrics(self, current_price: float) -> None:
        """Log metrics during the trading window."""
        if not self.config.metrics_enabled:
            return

        now = datetime.now(timezone.utc)
        if (now - self._metrics_last).total_seconds() < self.config.metrics_log_interval:
            return
        self._metrics_last = now

        if not self.current_market or not self.current_outcome:
            return

        yes_token_id = self.current_outcome.yes_token_id
        no_token_id = self.current_outcome.no_token_id or self.current_token_id
        if not yes_token_id or not no_token_id:
            return

        try:
            spot_price = await self.market_finder.get_spot_price()
            yes_book = await self.market_finder.get_order_book(yes_token_id)
            no_book = await self.market_finder.get_order_book(no_token_id)

            yes_top = self._get_order_book_top(yes_book)
            no_top = self._get_order_book_top(no_book)

            yes_mid = yes_top["mid"]
            no_mid = no_top["mid"] if no_top["mid"] is not None else current_price

            yes_no_sum = None
            yes_ratio = None
            if yes_mid is not None and no_mid is not None:
                yes_no_sum = yes_mid + no_mid
                if yes_no_sum > 0:
                    yes_ratio = yes_mid / yes_no_sum

            distance = None
            if spot_price is not None:
                distance = self.current_outcome.distance_to(spot_price)

            # Record BTC price for volatility calculation
            if spot_price is not None:
                self._record_btc_price(spot_price)

            # New metrics: time to settlement
            time_to_noon = self._get_time_to_noon_et_minutes()

            # New metrics: distance to band edges
            dist_to_lower = None
            dist_to_upper = None
            btc_in_band = None
            if spot_price is not None:
                low = self.current_outcome.low
                high = self.current_outcome.high
                if low is not None:
                    dist_to_lower = spot_price - low
                if high is not None:
                    dist_to_upper = high - spot_price
                if low is not None and high is not None:
                    btc_in_band = 1 if (low <= spot_price < high) else 0

            # New metrics: realized volatility
            rv_5m = self._calculate_volatility(5)
            rv_15m = self._calculate_volatility(15)

            # Position & P&L metrics
            position = self.state_manager.state.position
            position_shares = self.state_manager.get_position_shares()
            position_avg_entry = position.avg_entry_price if position else None
            position_cost = position.total_cost if position else None
            unrealized_pnl = self.state_manager.get_unrealized_pnl(current_price) if position else None
            realized_pnl = self.state_manager.state.daily_stats.realized_pnl if self.state_manager.state.daily_stats else None
            total_pnl = self.state_manager.get_total_pnl(current_price) if self.state_manager.state.daily_stats else None

            # Grid & Sell status
            grid_levels = self.state_manager.state.grid_levels
            sell_levels = self.state_manager.state.sell_levels
            grid_filled = sum(1 for gl in grid_levels if gl.filled)
            grid_total = len(grid_levels)
            sell_filled = sum(1 for sl in sell_levels if sl.filled)
            sell_total = len(sell_levels)

            headers = self._metrics_headers()
            path = self._get_metrics_path()
            if not path:
                return

            self._ensure_metrics_header(path, headers)

            row = [
                now.isoformat(),
                self._get_tsi_time().isoformat(),
                self.current_market.market_date.strftime("%Y-%m-%d"),
                self.current_market.slug,
                self.current_outcome.name,
                self._metrics_value(self.current_outcome.low, 2),
                self._metrics_value(self.current_outcome.high, 2),
                self._metrics_value(spot_price, 2),
                self._metrics_value(distance, 2),
                # New: Settlement & edge metrics
                self._metrics_value(time_to_noon, 1),
                self._metrics_value(dist_to_lower, 2),
                self._metrics_value(dist_to_upper, 2),
                self._metrics_value(btc_in_band, 0),
                self._metrics_value(rv_5m, 4),
                self._metrics_value(rv_15m, 4),
                # Price data
                self._metrics_value(self.current_outcome.yes_price, 4),
                self._metrics_value(self.current_outcome.no_price, 4),
                self._metrics_value(yes_top["bid"], 4),
                self._metrics_value(yes_top["bid_size"], 2),
                self._metrics_value(yes_top["ask"], 4),
                self._metrics_value(yes_top["ask_size"], 2),
                self._metrics_value(yes_mid, 4),
                self._metrics_value(yes_top["spread"], 4),
                self._metrics_value(no_top["bid"], 4),
                self._metrics_value(no_top["bid_size"], 2),
                self._metrics_value(no_top["ask"], 4),
                self._metrics_value(no_top["ask_size"], 2),
                self._metrics_value(no_mid, 4),
                self._metrics_value(no_top["spread"], 4),
                self._metrics_value(yes_no_sum, 4),
                self._metrics_value(yes_ratio, 4),
                # Position & P&L
                self._metrics_value(position_shares, 2),
                self._metrics_value(position_avg_entry, 4),
                self._metrics_value(position_cost, 2),
                self._metrics_value(unrealized_pnl, 2),
                self._metrics_value(realized_pnl, 2),
                self._metrics_value(total_pnl, 2),
                # Grid status
                self._metrics_value(grid_filled, 0),
                self._metrics_value(grid_total, 0),
                self._metrics_value(sell_filled, 0),
                self._metrics_value(sell_total, 0),
                # Market info
                self._metrics_value(self.current_budget_usd, 2),
                self._metrics_value(self.current_market.liquidity, 2),
                self._metrics_value(self.current_market.volume_24h, 2),
            ]

            with open(path, "a", newline="") as csvfile:
                writer = csv.writer(csvfile)
                writer.writerow(row)
        except Exception as exc:
            logger.debug(f"Metrics logging failed: {exc}")

    async def _liquidate_position(self, reason: str, allow_interrupts: bool = True) -> bool:
        """Aggressively sell all remaining shares using the bid book."""
        token_id = (
            self.current_token_id
            or self.state_manager.state.current_token_id
            or (self.state_manager.state.position.token_id if self.state_manager.state.position else "")
        )
        if not token_id:
            logger.warning("No token id available for forced exit")
            return False

        for attempt in range(1, self.config.exit_retry_attempts + 1):
            remaining = self.state_manager.get_position_shares()
            if remaining < 5.0:
                return True

            book = await self.market_finder.get_order_book(token_id)
            bids = self._parse_order_book_bids(book)
            if not bids:
                logger.warning(
                    f"{reason}: no bids in book, retry {attempt}/{self.config.exit_retry_attempts}"
                )
                if await self._interruptible_sleep(self.config.exit_retry_delay, allow_interrupts=allow_interrupts):
                    return False
                continue

            sold_any = False
            # Get minimum sell price floor from config (default 0.15)
            price_floor = getattr(self.config, 'min_emergency_sell_price', 0.15)

            for price, size in bids:
                remaining = self.state_manager.get_position_shares()
                if remaining < 5.0:
                    break

                # SAFETY: Skip bids below our minimum price floor
                if price < price_floor:
                    logger.warning(
                        f"{reason}: Skipping bid at ${price:.3f} - below safety floor ${price_floor:.3f}"
                    )
                    continue

                chunk = min(remaining, size)
                if chunk < 5.0:
                    continue

                min_price = max(price - self.config.slippage_tolerance, price_floor)
                result = await self.trader.place_limit_order(
                    token_id=token_id,
                    side=OrderSide.SELL,
                    price=min_price,
                    size=chunk,
                    order_type=OrderType.FOK,
                )

                if result.success:
                    sold_any = True
                    filled = result.filled_amount or chunk
                    avg_price = result.avg_price or min_price
                    self.state_manager.record_sell(
                        price=avg_price,
                        shares=filled,
                        amount_usd=filled * avg_price,
                        order_id=result.order_id or "",
                        sell_level_index=None,
                    )
                    logger.info(
                        f"{reason}: SOLD {filled:.2f} shares @ ${avg_price:.3f}"
                    )
                else:
                    logger.warning(
                        f"{reason}: sell failed @ ${min_price:.3f}: {result.error}"
                    )

            if self.state_manager.get_position_shares() < 5.0:
                return True

            if not sold_any:
                if await self._interruptible_sleep(self.config.exit_retry_delay, allow_interrupts=allow_interrupts):
                    return False

        remaining = self.state_manager.get_position_shares()
        logger.error(f"{reason}: exit incomplete, remaining {remaining:.2f} shares")
        return remaining < 5.0

    async def _handle_window_close(self):
        """Cancel buys and force exit when the trading window closes."""
        now = datetime.now(timezone.utc)
        if (now - self._last_exit_attempt).total_seconds() < self.config.exit_retry_delay:
            return
        self._last_exit_attempt = now

        token_id = (
            self.current_token_id
            or self.state_manager.state.current_token_id
            or (self.state_manager.state.position.token_id if self.state_manager.state.position else "")
        )
        if not token_id:
            self._pending_exit = False
            return

        self._pending_exit = True
        logger.warning("Trading window closed; cancelling orders and exiting position")
        await self._cancel_open_orders(token_id, clear_grid_orders=True)

        if self.state_manager.get_position_shares() < 5.0:
            self._pending_exit = False
            return

        success = await self._liquidate_position(reason="Window close")
        if success:
            self._pending_exit = False

    def _reset_closed_day_state(self, day_key: str):
        """Reset closed-day exit tracking."""
        self._closed_day_exit_day = day_key
        self._closed_day_exit_done = False
        self._last_closed_day_attempt = datetime.min.replace(tzinfo=timezone.utc)

    async def _handle_closed_day_exit(self, reason: str):
        """Cancel buys and force exit on closed days."""
        now = datetime.now(timezone.utc)
        if (now - self._last_closed_day_attempt).total_seconds() < self.config.exit_retry_delay:
            return
        self._last_closed_day_attempt = now

        token_id = (
            self.current_token_id
            or self.state_manager.state.current_token_id
            or (self.state_manager.state.position.token_id if self.state_manager.state.position else "")
        )
        if not token_id:
            self._closed_day_exit_done = True
            return

        logger.warning(f"{reason}: cancelling orders and exiting position")
        await self._cancel_open_orders(token_id, clear_grid_orders=True)

        if self.state_manager.get_position_shares() < 5.0:
            self._closed_day_exit_done = True
            return

        success = await self._liquidate_position(reason=f"{reason} exit")
        if success:
            self._closed_day_exit_done = True

    async def _get_current_prices(self) -> tuple[Optional[float], Optional[float]]:
        """Get current ask and bid for the selected outcome."""
        if not self.current_market or not self.current_token_id:
            return None, None

        try:
            book = await self.market_finder.get_order_book(self.current_token_id)
            top = self._get_order_book_top(book)
            ask = top.get("ask")
            bid = top.get("bid")

            if ask is None:
                ask = bid
            if bid is None:
                bid = ask

            if ask is None and self.current_outcome:
                ask = self.current_outcome.price

            return ask, bid

        except Exception as e:
            logger.error(f"Error getting price: {e}")
            return None, None

    async def _get_current_price(self) -> Optional[float]:
        """Get current ask price for the selected outcome."""
        ask, _ = await self._get_current_prices()
        return ask

    async def _check_and_buy(self, current_price: float):
        """
        Check if we should buy at current price.

        Grid buying logic:
        - Only buy if price <= max_buy_price ($0.29)
        - Buy at grid levels that haven't been filled
        - Each level has a specific price and amount
        """
        # SAFETY: Never buy above max price
        if current_price > self.config.max_buy_price:
            logger.debug(f"Price ${current_price:.3f} > max ${self.config.max_buy_price:.3f}, skipping")
            return
        if not self.current_token_id:
            return

        # Get active unfilled grid levels (excludes skipped)
        unfilled = self.state_manager.get_active_unfilled_grid_levels()

        if not unfilled:
            logger.debug("All grid levels filled or skipped, no more buying")
            return

        # Find the highest unfilled level that's at or above current price
        # (we want to buy when price drops TO or BELOW the level)
        for idx, level in sorted(unfilled, key=lambda x: -x[1].price):
            if current_price <= level.price:
                logger.info(
                    f"Price ${current_price:.3f} <= grid level ${level.price:.3f}, buying!"
                )

                # Calculate shares based on limit price
                amount_usd = level.amount_usd
                order_price = min(
                    current_price + self.config.slippage_tolerance,
                    self.config.max_buy_price,
                )
                shares = amount_usd / order_price

                # Place buy order
                result = await self.trader.place_limit_order(
                    token_id=self.current_token_id,
                    side=OrderSide.BUY,
                    price=order_price,  # Allow some slippage, but respect max price
                    size=shares,
                    order_type=OrderType.FOK,
                )

                if result.success:
                    # Record the buy
                    self.state_manager.record_buy(
                        price=result.avg_price or current_price,
                        shares=result.filled_amount or shares,
                        amount_usd=amount_usd,
                        order_id=result.order_id or "",
                        grid_level_index=idx,
                    )
                    # Invalidate balance cache after fill
                    self._invalidate_balance_cache()

                    logger.info(
                        f"BUY executed: {result.filled_amount:.2f} shares @ "
                        f"${result.avg_price:.3f} (Level {idx+1})"
                    )
                else:
                    logger.error(f"BUY failed: {result.error}")

                # Only buy one level per check
                break

    async def _check_and_sell(self, current_price: float, aggressive: bool = False):
        """
        Check if we should sell at current price.

        Sell logic:
        - Sell in tiers when price reaches each sell level
        """
        # Check if we have a position
        shares = self.state_manager.get_position_shares()
        if shares <= 0:
            return
        if not self.current_token_id:
            return

        unfilled = self.state_manager.get_unfilled_sell_levels()
        if not unfilled:
            return

        if shares < 5.0:
            logger.warning("Position too small to sell (min 5 shares)")
            return

        now_utc = datetime.now(timezone.utc)
        cooldown = self.config.sell_attempt_cooldown
        if aggressive and self.config.sell_aggressive_enabled:
            cooldown = self.config.sell_aggressive_cooldown

        if (now_utc - self._last_sell_attempt).total_seconds() < cooldown:
            return
        self._last_sell_attempt = now_utc

        sell_weights = self.config.get_sell_weights()
        remaining_shares = shares
        sorted_levels = sorted(unfilled, key=lambda x: x[1].price)
        for i, (level_index, level) in enumerate(sorted_levels):
            if level_index >= len(sell_weights):
                continue
            if current_price < level.price:
                break

            remaining_levels = len(sorted_levels) - i
            if remaining_levels <= 0 or remaining_shares <= 0:
                break

            remaining_weight = sum(
                sell_weights[idx] for idx, _ in sorted_levels[i:] if idx < len(sell_weights)
            )
            weight = sell_weights[level_index]
            if remaining_weight <= 0:
                break

            shares_to_sell = remaining_shares * (weight / remaining_weight)
            shares_to_sell = max(shares_to_sell, 5.0)
            shares_to_sell = min(remaining_shares, shares_to_sell)

            price_floor = getattr(self.config, 'min_emergency_sell_price', 0.15)
            target_price = max(level.price - self.config.slippage_tolerance, price_floor)
            logger.info(
                f"Price ${current_price:.3f} >= sell level ${level.price:.3f}, "
                f"selling {shares_to_sell:.2f} shares"
            )

            sold, avg_price = await self._sell_against_bids(
                min_price=target_price,
                shares=shares_to_sell,
            )

            if sold <= 0:
                logger.warning("SELL skipped: insufficient bids at/above target")
                break

            remaining_shares -= sold
            mark_level = sold + 1e-6 >= shares_to_sell
            self.state_manager.record_sell(
                price=avg_price,
                shares=sold,
                amount_usd=sold * avg_price,
                order_id="",
                sell_level_index=level_index if mark_level else None,
            )

            logger.info(
                f"SELL executed: {sold:.2f} shares @ ${avg_price:.3f}"
            )

            if self.state_manager.state.daily_stats:
                pnl = self.state_manager.state.daily_stats.realized_pnl
                logger.info(f"Realized P&L: ${pnl:+.2f}")

            if not mark_level:
                break

    async def _rebalance_unfilled_budget(self) -> bool:
        """Rebalance unfilled grid levels to use available balance."""
        if not self.config.rebalance_unfilled_budget:
            return False
        if not self.current_token_id:
            return False

        now = datetime.now(timezone.utc)
        if (now - self._last_rebalance).total_seconds() < self.config.rebalance_cooldown:
            return False

        # Use active unfilled levels (excludes skipped)
        unfilled = self.state_manager.get_active_unfilled_grid_levels()
        if not unfilled:
            return False

        balance = await self._get_available_balance()
        if balance is None or balance <= 0:
            return False

        current_total = sum(level.amount_usd for _, level in unfilled)
        min_total = self.config.min_order_size * len(unfilled)
        if balance < min_total:
            return False

        threshold = max(
            self.config.rebalance_threshold_usd,
            current_total * self.config.rebalance_threshold_pct
        )
        if balance <= current_total + threshold:
            return False

        # Only cancel orders for active (non-skipped) levels
        active_order_ids = [level.order_id for _, level in unfilled if level.order_id]
        if active_order_ids:
            await self.trader.cancel_orders(active_order_ids)
            for idx, level in unfilled:
                if level.order_id:
                    level.order_id = None
                    level.placed_time = None
            self.state_manager.save()

        sorted_unfilled = sorted(unfilled, key=lambda x: x[1].price)
        weights = self.config.get_buy_weights(len(sorted_unfilled))
        weight_sum = sum(weights) or 1.0
        amounts = [balance * w / weight_sum for w in weights]

        amounts = [max(a, self.config.min_order_size) for a in amounts]
        total_amount = sum(amounts)
        if total_amount > balance:
            flexible = [max(0.0, a - self.config.min_order_size) for a in amounts]
            flexible_total = sum(flexible)
            if flexible_total > 0:
                scale = (balance - min_total) / flexible_total
                amounts = [self.config.min_order_size + (f * scale) for f in flexible]

        for (idx, level), amount in zip(sorted_unfilled, amounts):
            level.amount_usd = round(amount, 2)
            level.order_id = None
            level.placed_time = None

        self.state_manager.save()
        self._last_rebalance = now
        logger.info(f"Rebalanced unfilled grid budget to ${balance:.2f}")
        return True

    async def _sell_against_bids(self, min_price: float, shares: float) -> tuple[float, float]:
        """Sell shares using the bid book at or above a minimum price."""
        if not self.current_token_id:
            return 0.0, 0.0

        book = await self.market_finder.get_order_book(self.current_token_id)
        bids = self._parse_order_book_bids(book)
        if not bids:
            return 0.0, 0.0

        sold_total = 0.0
        value_total = 0.0

        for price, size in bids:
            if price < min_price:
                break

            remaining = shares - sold_total
            if remaining < 5.0:
                break

            chunk = min(remaining, size)
            if chunk < 5.0:
                continue

            order_price = max(price - self.config.slippage_tolerance, min_price)
            result = await self.trader.place_limit_order(
                token_id=self.current_token_id,
                side=OrderSide.SELL,
                price=order_price,
                size=chunk,
                order_type=OrderType.FOK,
            )

            if not result.success:
                logger.warning(f"SELL chunk failed @ ${order_price:.3f}: {result.error}")
                continue

            filled = result.filled_amount or chunk
            fill_price = result.avg_price or order_price
            sold_total += filled
            value_total += filled * fill_price

        if sold_total <= 0:
            return 0.0, 0.0

        return sold_total, value_total / sold_total

    def _log_grid_levels(self, grid_levels: list[dict]):
        """Log grid levels with actual budget."""
        logger.info("Grid levels (budgeted):")
        for i, level in enumerate(grid_levels):
            logger.info(
                f"  Level {i + 1}: Buy ${level['amount_usd']:.2f} at ${level['price']:.3f}"
            )

    def _grid_needs_refresh(self, planned_levels: list) -> bool:
        """Check whether current grid levels match the latest config."""
        existing = self.state_manager.state.grid_levels
        if not existing:
            return True

        planned_prices = sorted(round(level.price, 3) for level in planned_levels)
        existing_prices = sorted(round(level.price, 3) for level in existing)
        return planned_prices != existing_prices

    def _merge_grid_levels(self, planned_levels: list) -> list[dict]:
        """Merge planned grid levels with filled/skipped state from the current day."""
        existing = self.state_manager.state.grid_levels
        levels_by_price: dict[float, list] = {}
        for level in existing:
            key = round(level.price, 3)
            levels_by_price.setdefault(key, []).append(level)

        for levels in levels_by_price.values():
            levels.sort(key=lambda item: (not item.filled, item.fill_time or ""))

        merged: list[dict] = []
        for planned in planned_levels:
            key = round(planned.price, 3)
            matched = levels_by_price.get(key, [])
            existing_level = matched.pop(0) if matched else None

            level_data = {
                "price": planned.price,
                "amount_usd": planned.amount_usd,
            }
            if existing_level:
                # Preserve filled state
                if existing_level.filled:
                    level_data.update(
                        {
                            "filled": True,
                            "fill_time": existing_level.fill_time,
                            "order_id": existing_level.order_id,
                            "shares_bought": existing_level.shares_bought,
                            "amount_usd": existing_level.amount_usd,
                        }
                    )
                # Preserve skipped state
                if existing_level.skipped:
                    level_data["skipped"] = True
                # Preserve order_id if it exists (for matching open orders)
                if existing_level.order_id and not existing_level.filled:
                    level_data["order_id"] = existing_level.order_id
            merged.append(level_data)

        return merged

    async def _refresh_grid_levels(self, planned_levels: list, place_orders: bool = True) -> None:
        """Reset grid levels to match the latest config and budget."""
        if not self.current_token_id:
            return

        logger.info("Refreshing grid levels to match current config")
        current_price = await self._get_current_price()

        if self.config.preserve_orders_on_restart:
            # Match existing exchange orders to grid levels without cancelling
            if current_price is not None:
                await self._sync_open_orders(current_price)
            await self._match_open_orders_to_grid()
        else:
            # Original behavior: cancel all and re-place
            if current_price is not None:
                await self._sync_open_orders(current_price)
            await self._cancel_open_orders(self.current_token_id, clear_grid_orders=True)

        refreshed = self._merge_grid_levels(planned_levels)
        self.state_manager.reset_grid_levels(refreshed)
        self._log_grid_levels(refreshed)

        if place_orders and self.config.preplace_buy_orders:
            buy_focus = self._update_buy_focus_state()
            if not self._update_buy_delay_state(current_price) and buy_focus:
                await self._place_grid_orders(current_price=current_price)

    async def _initialize_day(self, place_orders: bool = True):
        """Initialize for a new trading day."""
        # Find today's market
        self.current_market = await self._find_market()

        if not self.current_market:
            logger.warning("Could not find today's market, will retry...")
            return False

        # Get market date string
        market_date = self.current_market.market_date.strftime("%Y-%m-%d")
        market_changed = self.state_manager.state.current_market_slug != self.current_market.slug

        # Check if we need to start a new day
        new_day = self.state_manager.is_new_day(market_date) or market_changed
        if new_day:
            await self._cancel_open_orders(self.state_manager.state.current_token_id)

            outcome = await self._select_target_outcome(self.current_market)
            if not outcome:
                return False

            self.current_outcome = outcome
            self.current_token_id = outcome.token_id

            # Get opening price FIRST for dynamic grid calculation
            opening_price = await self._get_current_price()
            if opening_price is not None:
                logger.info(f"Opening price: ${opening_price:.3f}")

            # Compute budget with opening price for accurate level count
            budget = await self._compute_daily_budget(opening_price=opening_price)
            if budget is None:
                return False

            # Generate grid levels from config (may adjust based on opening price)
            grid_levels = [
                {"price": gl.price, "amount_usd": gl.amount_usd}
                for gl in self.config.get_grid_levels(budget, opening_price=opening_price)
            ]
            sell_levels = [
                {"price": price} for price in self.config.get_sell_levels()
            ]

            self.state_manager.start_new_day(
                market_date=market_date,
                market_slug=self.current_market.slug,
                token_id=self.current_token_id,
                market_question=self.current_market.question,
                outcome_label=outcome.name,
                grid_levels=grid_levels,
                sell_levels=sell_levels,
            )

            logger.info(f"Initialized new trading day: {market_date}")
            logger.info(f"Market: {self.current_market.question}")
            logger.info(f"Target Outcome: {outcome.name}")

            # Log if dynamic grid was used
            is_dynamic = (
                self.config.dynamic_grid_enabled
                and opening_price is not None
                and opening_price < self.config.max_buy_price
            )
            if is_dynamic:
                logger.info(
                    f"Dynamic grid: {len(grid_levels)} levels from ${opening_price:.3f} "
                    f"(price below max ${self.config.max_buy_price:.2f})"
                )
            else:
                logger.info(f"Static grid: {len(grid_levels)} levels")
            self._log_grid_levels(grid_levels)

            if place_orders and self.config.preplace_buy_orders:
                current_price = await self._get_current_price()
                buy_focus = self._update_buy_focus_state()
                if not self._update_buy_delay_state(current_price) and buy_focus:
                    await self._place_grid_orders(current_price=current_price)
        else:
            self.current_token_id = self.state_manager.state.current_token_id
            if self.current_token_id:
                self.current_outcome = self.current_market.get_outcome_by_token_id(
                    self.current_token_id
                )

            if not self.current_outcome:
                if self.state_manager.state.position:
                    logger.error(
                        "Current outcome not found in market while holding a position"
                    )
                    return False

                outcome = await self._select_target_outcome(self.current_market)
                if not outcome:
                    return False

                self.current_outcome = outcome
                self.current_token_id = outcome.token_id
                self.state_manager.set_current_outcome(outcome.name, outcome.token_id)

            # Get current price for dynamic grid (even on existing day)
            current_price = await self._get_current_price()

            budget = await self._compute_daily_budget(opening_price=current_price)
            if budget is None:
                return False

            grid_refreshed = False
            planned_levels = self.config.get_grid_levels(budget, opening_price=current_price)
            if self._grid_needs_refresh(planned_levels):
                await self._refresh_grid_levels(planned_levels, place_orders=place_orders)
                grid_refreshed = True

            if (
                not grid_refreshed
                and self.config.daily_budget_pct is not None
                and not self.state_manager.state.position
                and self.state_manager.state.daily_stats
                and self.state_manager.state.daily_stats.buys == 0
            ):
                current_total = sum(
                    gl.amount_usd for gl in self.state_manager.state.grid_levels
                )
                if budget > 0 and abs(current_total - budget) / budget > 0.05:
                    if self.config.preserve_orders_on_restart:
                        # Match existing orders instead of cancelling
                        await self._match_open_orders_to_grid()
                    else:
                        await self._cancel_open_orders(self.current_token_id)
                    grid_levels = [
                        {"price": gl.price, "amount_usd": gl.amount_usd}
                        for gl in self.config.get_grid_levels(budget, opening_price=current_price)
                    ]
                    self.state_manager.reset_grid_levels(grid_levels)
                    self._log_grid_levels(grid_levels)
                    if place_orders and self.config.preplace_buy_orders:
                        buy_focus = self._update_buy_focus_state()
                        if not self._update_buy_delay_state(current_price) and buy_focus:
                            await self._place_grid_orders(current_price=current_price)

            if not self.state_manager.state.sell_levels:
                sell_levels = [
                    {"price": price} for price in self.config.get_sell_levels()
                ]
                self.state_manager.set_sell_levels(sell_levels)

        return True

    async def _trading_loop(self):
        """Main trading loop."""
        logger.info("Starting trading loop...")

        last_market_check = datetime.min
        market_check_interval = timedelta(seconds=self.config.market_check_interval)

        while self._running and not self._shutdown_event.is_set():
            try:
                now = datetime.now()
                now_utc = datetime.now(timezone.utc)
                tsi_now = self._get_tsi_time()
                market_date = self._get_market_date(now_utc)
                closed_reason = self._get_closed_reason(tsi_now, market_date)

                if closed_reason:
                    day_key = f"{market_date.isoformat()}:{closed_reason}"
                    if self._closed_day_exit_day != day_key:
                        self._reset_closed_day_state(day_key)
                        logger.info(f"Closed day: {closed_reason} ({market_date})")
                    self._delay_window_checked = False
                    self._delay_buys_until = None
                    self._delay_buy_active = False
                    self._buy_focus_active = False
                    self._sell_aggressive_active = False

                    pending_orders = any(
                        gl.order_id for gl in self.state_manager.state.grid_levels if not gl.filled
                    )
                    if (
                        self.config.force_exit_on_closed_day
                        and not self._closed_day_exit_done
                        and (self.state_manager.get_position_shares() >= 5.0 or pending_orders)
                    ):
                        await self._handle_closed_day_exit(closed_reason)

                    if await self._interruptible_sleep(60):
                        break
                    continue

                in_window = self._is_trading_window()

                if not self.config.dry_run:
                    token_id_for_sync = (
                        self.current_token_id
                        or self.state_manager.state.current_token_id
                        or (
                            self.state_manager.state.position.token_id
                            if self.state_manager.state.position
                            else ""
                        )
                    )
                    sync_interval = (
                        self.config.position_sync_interval
                        if in_window
                        else float(self.config.market_check_interval)
                    )
                    if token_id_for_sync and (now_utc - self._last_position_sync).total_seconds() >= sync_interval:
                        await self._sync_position_from_exchange(token_id_for_sync)
                        self._last_position_sync = now_utc

                if not in_window and self.config.force_exit_on_window_close:
                    if (
                        self._was_in_window
                        or self._pending_exit
                        or self.state_manager.get_position_shares() >= 5.0
                    ):
                        await self._handle_window_close()
                    self._was_in_window = False
                elif in_window:
                    if not self._was_in_window:
                        logger.info("Entered trading window")
                    self._was_in_window = True

                # Check if we need to refresh market data
                if now - last_market_check > market_check_interval:
                    initialized = await self._initialize_day(
                        place_orders=in_window
                    )
                    if not initialized:
                        # Even if budget initialization failed, try to continue in sell-only mode
                        # if we have the essential data for monitoring and selling
                        has_market = self.current_market is not None
                        has_token = self.current_token_id or self.state_manager.state.current_token_id
                        has_sells = bool(self.state_manager.state.sell_levels)
                        has_position = self.state_manager.get_position_shares() >= 1.0

                        # Safety check: ensure position token matches current token
                        if has_position and self.state_manager.state.position:
                            position_token = self.state_manager.state.position.token_id
                            current_token = self.current_token_id or self.state_manager.state.current_token_id
                            if position_token and current_token and position_token != current_token:
                                logger.warning(
                                    f"Position token mismatch - position: {position_token[:20]}... "
                                    f"vs current: {current_token[:20]}..."
                                )
                                has_position = False  # Can't sell-only with mismatched tokens

                        if has_market and has_token and has_sells and has_position:
                            # Restore token_id from state if needed
                            if not self.current_token_id:
                                self.current_token_id = self.state_manager.state.current_token_id
                            if not self.current_outcome and self.current_market:
                                self.current_outcome = self.current_market.get_outcome_by_token_id(
                                    self.current_token_id
                                )
                            logger.warning("Budget unavailable - running in SELL-ONLY mode")
                            last_market_check = now  # Don't retry init immediately
                            # Continue to price checks and sells below
                        else:
                            if await self._interruptible_sleep(60):
                                break
                            continue
                    last_market_check = now

                # Check if we're in trading window
                if not in_window:
                    wait_time = self._get_time_until_window()
                    wait_minutes = wait_time.total_seconds() / 60
                    self._delay_window_checked = False
                    self._delay_buys_until = None
                    self._delay_buy_active = False
                    self._buy_focus_active = False
                    self._sell_aggressive_active = False

                    if wait_minutes > 60:
                        logger.info(f"Outside trading window. Next window in {wait_minutes/60:.1f} hours")
                    else:
                        logger.info(f"Outside trading window. Next window in {wait_minutes:.0f} minutes")

                    # Sleep for a bit, but check periodically (interruptible)
                    if await self._interruptible_sleep(min(60, wait_time.total_seconds())):
                        break  # Shutdown requested
                    continue

                # Get current price (ask) + bid
                current_ask, current_bid = await self._get_current_prices()

                if current_ask is None:
                    logger.warning("Could not get current price")
                    if await self._interruptible_sleep(self.config.price_check_interval):
                        break
                    continue

                # Log current state
                tsi_time = self._get_tsi_time().strftime("%H:%M:%S")
                position = self.state_manager.get_position_shares()
                outcome_label = self.current_outcome.name if self.current_outcome else "UNKNOWN"
                ask_text = f"{current_ask:.3f}" if current_ask is not None else "N/A"
                bid_text = f"{current_bid:.3f}" if current_bid is not None else "N/A"
                logger.info(
                    f"[{tsi_time} TSI] Outcome: {outcome_label} | "
                    f"Ask: ${ask_text} | "
                    f"Bid: ${bid_text} | "
                    f"Position: {position:.2f} shares | "
                    f"Unfilled levels: {len(self.state_manager.get_unfilled_grid_levels())}"
                )

                await self._log_metrics(current_ask)

                delay_buys = self._update_buy_delay_state(current_ask)
                buy_focus = self._update_buy_focus_state()
                sell_aggressive = self._update_sell_aggressive_state()

                now = datetime.now()
                if self.config.preplace_buy_orders:
                    if now - self._last_order_sync >= timedelta(seconds=self.config.order_sync_interval):
                        await self._sync_open_orders(current_ask)
                        # Update sell orders if buys crossed threshold
                        await self._update_sell_grid_orders()
                        if not delay_buys and buy_focus:
                            await self._rebalance_unfilled_budget()
                            await self._place_grid_orders(current_price=current_ask)
                        self._last_order_sync = now
                else:
                    # Check buy conditions
                    if not delay_buys and buy_focus:
                        await self._check_and_buy(current_ask)
                        # Update sell orders after buy
                        await self._update_sell_grid_orders()

                # Check sell conditions
                sell_price = current_bid if current_bid is not None else current_ask
                if sell_price is not None:
                    await self._check_and_sell(sell_price, aggressive=sell_aggressive)

                # Wait before next check
                if await self._interruptible_sleep(self.config.price_check_interval):
                    break

            except asyncio.CancelledError:
                logger.info("Trading loop cancelled")
                break
            except Exception as e:
                logger.error(f"Error in trading loop: {e}", exc_info=True)
                if await self._interruptible_sleep(30):
                    break

    async def start(self):
        """Start the bot."""
        logger.info("=" * 60)
        logger.info("BTC DAILY TRADING BOT STARTING")
        logger.info("=" * 60)

        # Clear skipped flags from previous session
        self.state_manager.clear_skipped_flags()

        self.config.print_summary()
        balance = await self._get_available_balance()
        if balance is not None:
            logger.info(f"Available balance: ${balance:.2f}")

        self._running = True

        # Setup signal handlers
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self._handle_shutdown)

        try:
            await self._trading_loop()
        finally:
            await self.stop()

    async def stop(self):
        """Stop the bot."""
        logger.info("Stopping bot...")
        self._running = False
        self._shutdown_event.set()

        try:
            await self._exit_on_shutdown()
        except Exception as exc:
            logger.warning(f"Shutdown exit failed: {exc}")

        # Close connections with timeout
        try:
            await asyncio.wait_for(self.market_finder.close(), timeout=2.0)
        except:
            pass
        try:
            await asyncio.wait_for(self.trader.close(), timeout=2.0)
        except:
            pass

        # Print final status (don't fetch price, just use 0)
        self.state_manager.print_status(0)

        # Print historical summary
        summary = self.state_manager.get_historical_summary()
        if summary["days"] > 0:
            logger.info("=" * 40)
            logger.info("HISTORICAL PERFORMANCE")
            logger.info("=" * 40)
            logger.info(f"Total Days: {summary['days']}")
            logger.info(f"Total P&L: ${summary['total_pnl']:+.2f}")
            logger.info(f"Avg P&L/Day: ${summary['avg_pnl']:+.2f}")
            logger.info(f"Win Rate: {summary['win_rate']:.1f}%")

        logger.info("Bot stopped")

    def _handle_shutdown(self):
        """Handle shutdown signal."""
        self._shutdown_count += 1

        if self._shutdown_count == 1:
            logger.info("Shutdown signal received, stopping gracefully...")
            self._running = False
            self._shutdown_event.set()
        else:
            logger.info("Force shutdown!")
            sys.exit(0)

    async def _exit_on_shutdown(self):
        """Clean exit - does NOTHING. User manages orders/positions manually."""
        shares = self.state_manager.get_position_shares()
        logger.info(f"Shutdown. No actions taken. Position: {shares:.2f} shares, orders untouched.")


async def run_bot(config: Optional[BotConfig] = None):
    """Run the bot with given config."""
    bot = BTCDailyBot(config)
    await bot.start()


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(description="BTC Daily Trading Bot")
    parser.add_argument("--dry-run", action="store_true", default=True,
                        help="Run in dry run mode (no real trades)")
    parser.add_argument("--live", action="store_true",
                        help="Run in live mode (real trades)")
    parser.add_argument("--budget", type=float, default=100.0,
                        help="Daily budget in USD")
    parser.add_argument("--levels", type=int, default=6,
                        help="Number of grid levels")
    parser.add_argument("--min-price", type=float, default=0.24,
                        help="Minimum buy price")
    parser.add_argument("--max-price", type=float, default=0.29,
                        help="Maximum buy price (NEVER buy above)")

    args = parser.parse_args()

    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Create config
    config = BotConfig(
        dry_run=not args.live,
        daily_budget_usd=args.budget,
        grid_levels=args.levels,
        min_buy_price=args.min_price,
        max_buy_price=args.max_price,
    )

    # Run bot
    asyncio.run(run_bot(config))


if __name__ == "__main__":
    main()
