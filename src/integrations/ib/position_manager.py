"""
Position Manager for News Trading Exit Strategy.

Manages open positions and executes exit conditions:
- +2% profit → sell 40% (lock in initial gains)
- +4% profit → sell 30% more (50% of remaining)
- +20% profit → sell remaining 30% (let winners run!)
- 5 min + breakeven (price returns to entry) → full exit
- 2 hours → forced exit
- -1.5% loss → stop loss
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional, Callable, Awaitable

from ib_insync import IB, Stock, MarketOrder, LimitOrder

logger = logging.getLogger(__name__)

EXIT_LIMIT_BUFFER_PCT = float(os.getenv("EXIT_LIMIT_BUFFER_PCT", "0.3"))  # 0.3%
ALLOW_EXTENDED_HOURS_ORDERS = os.getenv("ALLOW_EXTENDED_HOURS_ORDERS", "0").lower() in {"1", "true", "yes", "y"}


class ExitReason(str, Enum):
    """Reason for position exit."""
    PROFIT_SCALE_1 = "profit_scale_2pct"    # +2% first scale out (40%)
    PROFIT_SCALE_2 = "profit_scale_4pct"    # +4% second scale out (30%)
    PROFIT_SCALE_3 = "profit_scale_20pct"   # +20% final exit (remaining 30%)
    BREAKEVEN_EXIT = "breakeven_5min"        # 5min + price at entry
    TIME_EXIT = "time_2hr"                   # 2 hour max hold
    STOP_LOSS = "stop_loss_1.5pct"           # -1.5% stop loss
    MANUAL = "manual"                        # Manual exit


@dataclass
class Position:
    """Tracks a single open position."""
    ticker: str
    entry_price: float
    entry_time: float  # time.time()
    initial_quantity: int
    remaining_quantity: int
    catalyst_type: str
    contract: object = None
    entry_headline: Optional[str] = None
    entry_url: Optional[str] = None

    # Exit tracking
    scale_1_done: bool = False  # +2% exit done
    scale_2_done: bool = False  # +4% exit done

    @property
    def entry_datetime(self) -> datetime:
        return datetime.fromtimestamp(self.entry_time)

    @property
    def age_seconds(self) -> float:
        return time.time() - self.entry_time

    @property
    def age_minutes(self) -> float:
        return self.age_seconds / 60

    @property
    def is_closed(self) -> bool:
        return self.remaining_quantity == 0

    @property
    def is_short(self) -> bool:
        return self.initial_quantity < 0 or self.remaining_quantity < 0

    def calculate_pnl_pct(self, current_price: float) -> float:
        """Calculate P&L percentage."""
        if self.entry_price <= 0:
            return 0.0
        if self.is_short:
            return ((self.entry_price - current_price) / self.entry_price) * 100
        return ((current_price - self.entry_price) / self.entry_price) * 100


@dataclass
class ExitResult:
    """Result of an exit attempt."""
    success: bool
    reason: ExitReason
    quantity_sold: int
    sell_price: float
    pnl_pct: float
    remaining_quantity: int
    error: Optional[str] = None


class PositionManager:
    """
    Manages open positions and executes exit strategy.

    Exit Rules:
    - Scale out at +2% (40%), +4% (30%), +20% (remaining 30%)
    - Full exit if price returns to entry after 5 minutes
    - Forced exit after 2 hours
    - Stop loss at -5%
    """

    # Exit thresholds
    PROFIT_SCALE_1_PCT = 2.0    # First scale out
    PROFIT_SCALE_2_PCT = 4.0    # Second scale out
    PROFIT_SCALE_3_PCT = 20.0   # Final exit - let winners run!
    BREAKEVEN_THRESHOLD_PCT = 0.3  # Within 0.3% of entry = breakeven
    BREAKEVEN_MIN_AGE_SEC = 300    # 5 minutes before breakeven exit
    MAX_HOLD_SEC = 7200            # 2 hours max hold
    STOP_LOSS_PCT = -1.5           # Stop loss threshold
    STOP_LOSS_GRACE_SEC = 30       # Grace period before stop loss check (avoid stale price triggers)

    # Scale amounts (percentage of remaining position)
    SCALE_1_SELL_PCT = 40  # Sell 40% at +2%
    SCALE_2_SELL_PCT = 50  # Sell 50% of remaining at +4% (now 30% of original)
    SCALE_3_SELL_PCT = 100 # Sell remaining 30% at +20%

    def __init__(
        self,
        ib: IB,
        check_interval_sec: float = 5.0,
        live_mode: bool = False,
        on_exit_callback: Optional[Callable[[Position, ExitResult], Awaitable[None]]] = None,
    ):
        self._ib = ib
        self._check_interval = check_interval_sec
        self._live_mode = live_mode
        self._on_exit_callback = on_exit_callback

        self._positions: Dict[str, Position] = {}  # ticker -> Position
        self._closed_positions: List[Position] = []
        self._running = False
        self._monitor_task: Optional[asyncio.Task] = None

        # Price cache reference (set externally)
        self._price_cache = None

        # Stats
        self.total_exits = 0
        self.profit_exits = 0
        self.loss_exits = 0
        self.breakeven_exits = 0
        self.time_exits = 0

    def set_price_cache(self, price_cache) -> None:
        """Set price cache for real-time prices."""
        self._price_cache = price_cache

    def add_position(
        self,
        ticker: str,
        entry_price: float,
        quantity: int,
        catalyst_type: str,
        contract: object = None,
        entry_headline: Optional[str] = None,
        entry_url: Optional[str] = None,
    ) -> Position:
        """Add a new position to track."""
        if ticker in self._positions:
            # Update existing position (averaging not implemented - just update)
            existing = self._positions[ticker]
            logger.warning(
                f"[PM] Position for {ticker} already exists "
                f"(entry: ${existing.entry_price:.2f}, qty: {existing.remaining_quantity})"
            )
            return existing

        position = Position(
            ticker=ticker,
            entry_price=entry_price,
            entry_time=time.time(),
            initial_quantity=quantity,
            remaining_quantity=quantity,
            catalyst_type=catalyst_type,
            contract=contract,
            entry_headline=entry_headline,
            entry_url=entry_url,
        )

        self._positions[ticker] = position

        logger.info(
            f"[PM] 📊 Position added: {ticker} | "
            f"Entry: ${entry_price:.2f} | Qty: {quantity} | "
            f"Catalyst: {catalyst_type}"
        )
        if entry_headline:
            short = entry_headline.strip()
            if len(short) > 120:
                short = short[:119].rstrip() + "…"
            logger.info(f"[PM]   ↳ Entry news: {short}")
        if entry_url:
            logger.info(f"[PM]   ↳ {entry_url}")

        return position

    def get_position(self, ticker: str) -> Optional[Position]:
        """Get position by ticker."""
        return self._positions.get(ticker)

    def get_all_positions(self) -> List[Position]:
        """Get all open positions."""
        return list(self._positions.values())

    @property
    def position_count(self) -> int:
        return len(self._positions)

    async def start_monitoring(self) -> None:
        """Start the position monitoring loop."""
        if self._running:
            return

        self._running = True
        self._monitor_task = asyncio.create_task(self._monitor_loop())
        logger.info("[PM] Position monitoring started")

    async def stop_monitoring(self) -> None:
        """Stop the position monitoring loop."""
        self._running = False
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
        logger.info("[PM] Position monitoring stopped")

    async def _monitor_loop(self) -> None:
        """Main monitoring loop - checks positions periodically."""
        while self._running:
            try:
                await self._check_all_positions()
                await asyncio.sleep(self._check_interval)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"[PM] Monitor loop error: {e}")
                await asyncio.sleep(self._check_interval)

    async def _check_all_positions(self) -> None:
        """Check all positions for exit conditions."""
        if not self._positions:
            return

        # Copy keys to avoid modification during iteration
        tickers = list(self._positions.keys())

        for ticker in tickers:
            position = self._positions.get(ticker)
            if not position or position.is_closed:
                continue

            try:
                await self._check_position(position)
            except Exception as e:
                logger.error(f"[PM] Error checking {ticker}: {e}")

    async def _get_current_price(self, position: Position) -> Optional[float]:
        """Get a conservative current price for exit decisions."""
        # Try price cache first
        if self._price_cache:
            try:
                price = await self._price_cache.get_price(
                    position.contract,
                    timeout_s=1.0,
                    allow_stale=True
                )
                if price and price > 0:
                    return price
            except Exception:
                pass

        # Fallback to snapshot
        if position.contract:
            try:
                tickers = await self._ib.reqTickersAsync(position.contract)
                if tickers:
                    ticker = tickers[0]
                    bid = getattr(ticker, 'bid', None)
                    ask = getattr(ticker, 'ask', None)
                    # Use conservative mark:
                    # - long exits use bid
                    # - short exits use ask
                    if bid and ask and bid > 0 and ask > 0:
                        if position.is_short:
                            return float(ask)
                        return float(bid)
                    # Fallback to individual fields
                    for attr in ['last', 'close', 'bid', 'ask']:
                        price = getattr(ticker, attr, None)
                        if price and price > 0:
                            return float(price)
            except Exception:
                pass

        return None

    async def _get_bid_ask(self, position: Position) -> tuple[Optional[float], Optional[float]]:
        """Get bid/ask snapshot for limit exits."""
        if not position.contract:
            return None, None
        try:
            tickers = await self._ib.reqTickersAsync(position.contract)
            if not tickers:
                return None, None
            t = tickers[0]
            bid = getattr(t, "bid", None)
            ask = getattr(t, "ask", None)
            bid = float(bid) if bid and bid > 0 else None
            ask = float(ask) if ask and ask > 0 else None
            return bid, ask
        except Exception:
            return None, None

    async def _check_position(self, position: Position) -> None:
        """Check single position for exit conditions."""
        current_price = await self._get_current_price(position)
        if not current_price:
            logger.debug(f"[PM] No price for {position.ticker}")
            return

        pnl_pct = position.calculate_pnl_pct(current_price)
        age_min = position.age_minutes

        # Log status periodically (every ~1 min based on check interval)
        logger.debug(
            f"[PM] {position.ticker}: ${current_price:.2f} | "
            f"P&L: {pnl_pct:+.2f}% | Age: {age_min:.1f}m | "
            f"Qty: {position.remaining_quantity}"
        )

        # Check exit conditions in priority order
        exit_reason = None
        exit_quantity = 0
        remaining_abs = abs(position.remaining_quantity)

        # 1. Stop loss (-5%) - with grace period to avoid stale price triggers
        if pnl_pct <= self.STOP_LOSS_PCT:
            if position.age_seconds < self.STOP_LOSS_GRACE_SEC:
                # Grace period - skip stop loss check, price may be stale/wide spread
                logger.debug(
                    f"[PM] {position.ticker} in grace period ({position.age_seconds:.0f}s < {self.STOP_LOSS_GRACE_SEC}s), "
                    f"skipping stop loss check (P&L: {pnl_pct:.2f}%)"
                )
            else:
                exit_reason = ExitReason.STOP_LOSS
                exit_quantity = remaining_abs
                logger.warning(f"[PM] 🛑 STOP LOSS triggered for {position.ticker} ({pnl_pct:.2f}%)")

        # 2. Time exit (2 hours)
        elif position.age_seconds >= self.MAX_HOLD_SEC:
            exit_reason = ExitReason.TIME_EXIT
            exit_quantity = remaining_abs
            logger.info(f"[PM] ⏰ TIME EXIT for {position.ticker} (2hr limit)")

        # 3. Breakeven exit (5min + price at entry)
        elif (position.age_seconds >= self.BREAKEVEN_MIN_AGE_SEC and
              abs(pnl_pct) <= self.BREAKEVEN_THRESHOLD_PCT):
            exit_reason = ExitReason.BREAKEVEN_EXIT
            exit_quantity = remaining_abs
            logger.info(f"[PM] ↩️ BREAKEVEN EXIT for {position.ticker} (5min + at entry)")

        # 4. Profit scaling exits
        elif pnl_pct >= self.PROFIT_SCALE_3_PCT:
            # +20% - sell all remaining (the runner!)
            exit_reason = ExitReason.PROFIT_SCALE_3
            exit_quantity = remaining_abs
            logger.info(f"[PM] 🚀 PROFIT +20% FINAL EXIT for {position.ticker} - Great trade!")

        elif pnl_pct >= self.PROFIT_SCALE_2_PCT and not position.scale_2_done:
            # +4% - sell 50% of remaining (30% of original)
            exit_reason = ExitReason.PROFIT_SCALE_2
            exit_quantity = max(1, int(remaining_abs * self.SCALE_2_SELL_PCT / 100))
            logger.info(f"[PM] 💰 PROFIT +4% SCALE OUT for {position.ticker} (selling 50% of remaining)")

        elif pnl_pct >= self.PROFIT_SCALE_1_PCT and not position.scale_1_done:
            # +2% - sell 40% of position
            exit_reason = ExitReason.PROFIT_SCALE_1
            exit_quantity = max(1, int(remaining_abs * self.SCALE_1_SELL_PCT / 100))
            logger.info(f"[PM] 💰 PROFIT +2% SCALE OUT for {position.ticker} (selling 40%)")

        # Execute exit if triggered
        if exit_reason and exit_quantity > 0:
            result = await self._execute_exit(position, exit_reason, exit_quantity, current_price)

            # Update stats
            self.total_exits += 1
            if result.success:
                if exit_reason == ExitReason.STOP_LOSS:
                    self.loss_exits += 1
                elif exit_reason == ExitReason.BREAKEVEN_EXIT:
                    self.breakeven_exits += 1
                elif exit_reason == ExitReason.TIME_EXIT:
                    self.time_exits += 1
                else:
                    self.profit_exits += 1

            # Callback
            if self._on_exit_callback:
                try:
                    await self._on_exit_callback(position, result)
                except Exception as e:
                    logger.error(f"[PM] Exit callback error: {e}")

            # Remove closed positions
            if position.is_closed:
                self._closed_positions.append(position)
                del self._positions[position.ticker]

    async def _execute_exit(
        self,
        position: Position,
        reason: ExitReason,
        quantity: int,
        current_price: float,
    ) -> ExitResult:
        """Execute an exit order for position exit."""
        pnl_pct = position.calculate_pnl_pct(current_price)

        mode_str = "[LIVE]" if self._live_mode else "[PAPER]"
        action = "BUY" if position.is_short else "SELL"

        logger.info(
            f"[PM] {mode_str} {action} {quantity} {position.ticker} @ ${current_price:.2f} | "
            f"Reason: {reason.value} | P&L: {pnl_pct:+.2f}%"
        )
        if position.entry_headline:
            short = position.entry_headline.strip()
            if len(short) > 120:
                short = short[:119].rstrip() + "…"
            logger.info(f"[PM]   ↳ From entry news: {short}")

        try:
            if not position.contract:
                # Qualify contract if not set
                contract = Stock(position.ticker, "SMART", "USD")
                qualified = await self._ib.qualifyContractsAsync(contract)
                if qualified:
                    position.contract = qualified[0]
                else:
                    raise ValueError(f"Could not qualify contract for {position.ticker}")

            # Prefer limit exits to avoid extreme slippage in illiquid names.
            bid, ask = await self._get_bid_ask(position)
            limit_price = None
            buffer = max(0.0, EXIT_LIMIT_BUFFER_PCT) / 100.0
            if action == "SELL" and bid:
                limit_price = round(bid * (1 - buffer), 2)
            elif action == "BUY" and ask:
                limit_price = round(ask * (1 + buffer), 2)

            if limit_price:
                order = LimitOrder(action, quantity, limit_price)
            else:
                order = MarketOrder(action, quantity)

            order.tif = "DAY"
            order.outsideRth = bool(ALLOW_EXTENDED_HOURS_ORDERS)
            trade = self._ib.placeOrder(position.contract, order)

            # Wait for fill
            wait_time = 2.0 if not self._live_mode else 5.0
            await asyncio.sleep(wait_time)

            if trade.orderStatus.status == 'Filled':
                fill_price = trade.orderStatus.avgFillPrice
                actual_pnl = ((fill_price - position.entry_price) / position.entry_price) * 100

                logger.info(
                    f"[PM] ✅ {mode_str} FILLED @ ${fill_price:.2f} | "
                    f"Realized P&L: {actual_pnl:+.2f}%"
                )

                # Update position
                if position.is_short:
                    position.remaining_quantity += quantity
                else:
                    position.remaining_quantity -= quantity
                if reason == ExitReason.PROFIT_SCALE_1:
                    position.scale_1_done = True
                elif reason == ExitReason.PROFIT_SCALE_2:
                    position.scale_2_done = True

                return ExitResult(
                    success=True,
                    reason=reason,
                    quantity_sold=quantity,
                    sell_price=fill_price,
                    pnl_pct=actual_pnl,
                    remaining_quantity=position.remaining_quantity,
                )

            elif trade.orderStatus.status in ('Submitted', 'PreSubmitted', 'PendingSubmit'):
                logger.info(f"[PM] ⏳ {mode_str} Order submitted, awaiting fill (not applied to position yet)")
                return ExitResult(
                    success=False,
                    reason=reason,
                    quantity_sold=0,
                    sell_price=current_price,
                    pnl_pct=pnl_pct,
                    remaining_quantity=position.remaining_quantity,
                    error=f"Order pending: {trade.orderStatus.status}",
                )

            else:
                logger.warning(f"[PM] Order status: {trade.orderStatus.status}")
                return ExitResult(
                    success=False,
                    reason=reason,
                    quantity_sold=0,
                    sell_price=0,
                    pnl_pct=pnl_pct,
                    remaining_quantity=position.remaining_quantity,
                    error=f"Order status: {trade.orderStatus.status}",
                )

        except Exception as e:
            logger.error(f"[PM] Sell order error: {e}")
            return ExitResult(
                success=False,
                reason=reason,
                quantity_sold=0,
                sell_price=0,
                pnl_pct=pnl_pct,
                remaining_quantity=position.remaining_quantity,
                error=str(e),
            )

    async def force_exit_all(self, reason: ExitReason = ExitReason.MANUAL) -> List[ExitResult]:
        """Force exit all open positions."""
        results = []

        for ticker in list(self._positions.keys()):
            position = self._positions.get(ticker)
            if not position or position.is_closed:
                continue

            current_price = await self._get_current_price(position)
            if current_price:
                result = await self._execute_exit(
                    position, reason, position.remaining_quantity, current_price
                )
                results.append(result)

                if position.is_closed:
                    self._closed_positions.append(position)
                    del self._positions[position.ticker]

        return results

    def get_summary(self) -> Dict:
        """Get position manager summary."""
        return {
            "open_positions": len(self._positions),
            "closed_positions": len(self._closed_positions),
            "total_exits": self.total_exits,
            "profit_exits": self.profit_exits,
            "loss_exits": self.loss_exits,
            "breakeven_exits": self.breakeven_exits,
            "time_exits": self.time_exits,
        }
