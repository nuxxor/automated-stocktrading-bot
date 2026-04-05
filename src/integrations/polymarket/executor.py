"""
Polymarket Trading Executor.

Handles order execution with slippage protection and risk management.
"""

import asyncio
import logging
import time
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple

from .models import (
    PolymarketMarket,
    PolymarketOrder,
    PolymarketPosition,
    PolymarketTrade,
    OrderBook,
    OrderSide,
    OrderType,
    MarketOutcome,
    MarketMatchResult,
)
from .client import PolymarketClient
from .slippage import SlippageCalculator, VolumeFilter

logger = logging.getLogger(__name__)


@dataclass
class ExecutionConfig:
    """Configuration for order execution."""
    # Position sizing
    max_position_size_usd: float = 100.0  # Max per position
    max_total_exposure_usd: float = 500.0  # Max total across all positions
    max_positions: int = 10  # Max concurrent positions

    # Risk limits
    min_confidence: int = 60  # Minimum match confidence to trade
    max_price: float = 0.95  # Don't buy above this
    min_price: float = 0.05  # Don't buy below this

    # Slippage protection
    max_slippage_pct: float = 2.0  # Max acceptable slippage
    min_liquidity_usd: float = 5000.0  # Min market liquidity
    min_volume_24h_usd: float = 1000.0  # Min 24h volume

    # Order execution
    order_type: OrderType = OrderType.GTC  # Good Till Cancelled
    price_improvement_bps: int = 10  # Try to get better price (basis points)
    retry_attempts: int = 3  # Number of order retry attempts

    # Timing
    order_timeout_seconds: int = 60  # Cancel unfilled orders after this
    cooldown_seconds: int = 5  # Cooldown between orders


@dataclass
class ExecutionResult:
    """Result of order execution."""
    success: bool
    order_id: Optional[str] = None
    filled_size: float = 0.0
    filled_price: float = 0.0
    slippage_pct: float = 0.0
    error: Optional[str] = None
    market: Optional[PolymarketMarket] = None
    side: Optional[OrderSide] = None


class PolymarketExecutor:
    """
    Executes trades on Polymarket with risk management.
    """

    def __init__(
        self,
        client: PolymarketClient,
        config: Optional[ExecutionConfig] = None,
        wallet_address: Optional[str] = None,
        private_key: Optional[str] = None,
    ):
        """
        Initialize executor.

        Args:
            client: Polymarket API client
            config: Execution configuration
            wallet_address: User's wallet address for positions
            private_key: Private key for signing orders (NOT STORED)
        """
        self.client = client
        self.config = config or ExecutionConfig()
        self.wallet_address = wallet_address
        self._private_key = private_key  # Only used for signing

        self.slippage_calc = SlippageCalculator()
        self.volume_filter = VolumeFilter(
            min_liquidity=self.config.min_liquidity_usd,
            min_volume_24h=self.config.min_volume_24h_usd,
        )

        # State tracking
        self._positions: Dict[str, PolymarketPosition] = {}
        self._pending_orders: Dict[str, PolymarketOrder] = {}
        self._last_order_time: float = 0
        self._total_exposure: float = 0.0

    async def execute_signal(
        self,
        match_result: MarketMatchResult,
        size_usd: Optional[float] = None,
    ) -> ExecutionResult:
        """
        Execute a trade based on news-market match.

        Args:
            match_result: The matched market result
            size_usd: Position size in USD (uses default if None)

        Returns:
            ExecutionResult with trade details
        """
        market = match_result.market

        # Pre-flight checks
        check_result = await self._pre_flight_checks(market, match_result.confidence)
        if not check_result[0]:
            return ExecutionResult(success=False, error=check_result[1], market=market)

        # Determine token and side
        if match_result.suggested_outcome == MarketOutcome.YES:
            token_id = market.yes_token_id
        else:
            token_id = market.no_token_id

        if not token_id:
            return ExecutionResult(success=False, error="Token ID not found", market=market)

        side = match_result.suggested_side

        # Calculate position size
        size_usd = size_usd or self.config.max_position_size_usd
        size_usd = min(size_usd, self.config.max_position_size_usd)

        # Check total exposure
        if self._total_exposure + size_usd > self.config.max_total_exposure_usd:
            size_usd = self.config.max_total_exposure_usd - self._total_exposure
            if size_usd <= 0:
                return ExecutionResult(
                    success=False,
                    error="Max total exposure reached",
                    market=market,
                )

        # Get order book and calculate execution price
        order_book = await self.client.get_order_book(token_id)
        if not order_book:
            return ExecutionResult(success=False, error="Could not fetch order book", market=market)

        # Calculate slippage and execution price
        slippage_result = self.slippage_calc.calculate_slippage(
            order_book, side, size_usd
        )

        if slippage_result.slippage_pct > self.config.max_slippage_pct:
            return ExecutionResult(
                success=False,
                error=f"Slippage too high: {slippage_result.slippage_pct:.2f}%",
                market=market,
                slippage_pct=slippage_result.slippage_pct,
            )

        # Calculate order price with improvement
        if side == OrderSide.BUY:
            # For buys, try to get slightly better price
            order_price = slippage_result.avg_price * (1 - self.config.price_improvement_bps / 10000)
            order_price = max(self.config.min_price, min(self.config.max_price, order_price))
        else:
            # For sells, price slightly higher
            order_price = slippage_result.avg_price * (1 + self.config.price_improvement_bps / 10000)
            order_price = max(self.config.min_price, min(self.config.max_price, order_price))

        # Calculate size in shares
        size_shares = size_usd / order_price

        # Create order
        order = PolymarketOrder(
            token_id=token_id,
            market_slug=market.slug,
            side=side,
            price=order_price,
            size=size_shares,
            order_type=self.config.order_type,
        )

        # Execute order
        logger.info(
            f"Executing {side.value} order for {market.slug}: "
            f"{size_shares:.2f} @ {order_price:.4f} (${size_usd:.2f})"
        )

        # Note: In production, you would sign the order here using the private key
        # and then submit it. For now, we'll simulate the execution.
        result = await self._execute_order(order, market)

        # Update exposure tracking
        if result.success:
            self._total_exposure += size_usd
            logger.info(
                f"Order filled: {result.filled_size:.2f} @ {result.filled_price:.4f}, "
                f"slippage: {result.slippage_pct:.2f}%"
            )

        return result

    async def _pre_flight_checks(
        self,
        market: PolymarketMarket,
        confidence: float,
    ) -> Tuple[bool, str]:
        """Perform pre-flight checks before execution."""
        # Check confidence
        if confidence < self.config.min_confidence:
            return False, f"Confidence too low: {confidence}%"

        # Check market is active
        if not market.active or market.closed or not market.accepting_orders:
            return False, "Market not accepting orders"

        # Check volume filter
        if not self.volume_filter.passes_filter(market):
            return False, f"Market fails volume filter (liq: ${market.liquidity:,.0f}, vol24h: ${market.volume_24h:,.0f})"

        # Check price bounds
        yes_price = market.yes_price
        if yes_price > self.config.max_price or yes_price < self.config.min_price:
            return False, f"Price out of bounds: {yes_price}"

        # Check position count
        if len(self._positions) >= self.config.max_positions:
            return False, "Max positions reached"

        # Check cooldown
        time_since_last = time.time() - self._last_order_time
        if time_since_last < self.config.cooldown_seconds:
            return False, f"Cooldown active: {self.config.cooldown_seconds - time_since_last:.1f}s remaining"

        return True, "OK"

    async def _execute_order(
        self,
        order: PolymarketOrder,
        market: PolymarketMarket,
    ) -> ExecutionResult:
        """
        Execute the order.

        Note: Full implementation requires EIP-712 signing with private key.
        This is a simplified version for demonstration.
        """
        # In production, you would:
        # 1. Sign the order using EIP-712
        # 2. Submit to CLOB API
        # 3. Wait for fill or timeout
        # 4. Handle partial fills

        # For now, simulate execution
        try:
            # Update last order time
            self._last_order_time = time.time()

            # Simulate API call delay
            await asyncio.sleep(0.5)

            # In real implementation:
            # order_id = await self.client.place_order(signed_order)

            # Simulate successful fill
            return ExecutionResult(
                success=True,
                order_id=f"sim_{secrets.token_hex(8)}",
                filled_size=order.size,
                filled_price=order.price,
                slippage_pct=0.5,  # Simulated slippage
                market=market,
                side=order.side,
            )

        except Exception as e:
            logger.error(f"Order execution failed: {e}")
            return ExecutionResult(
                success=False,
                error=str(e),
                market=market,
                side=order.side,
            )

    async def close_position(
        self,
        condition_id: str,
        reason: str = "manual",
    ) -> ExecutionResult:
        """
        Close an existing position.

        Args:
            condition_id: Market condition ID
            reason: Reason for closing

        Returns:
            ExecutionResult
        """
        position = self._positions.get(condition_id)
        if not position:
            return ExecutionResult(success=False, error="Position not found")

        # Determine close side (opposite of position)
        # If we hold Yes tokens, we sell them
        close_side = OrderSide.SELL

        # Get current order book
        order_book = await self.client.get_order_book(position.token_id)
        if not order_book:
            return ExecutionResult(success=False, error="Could not fetch order book")

        # Calculate exit price
        slippage_result = self.slippage_calc.calculate_slippage(
            order_book, close_side, position.size * position.current_price
        )

        order = PolymarketOrder(
            token_id=position.token_id,
            market_slug=position.market_slug,
            side=close_side,
            price=slippage_result.avg_price,
            size=position.size,
            order_type=OrderType.GTC,
        )

        result = await self._execute_order(order, None)

        if result.success:
            # Remove from positions
            del self._positions[condition_id]
            self._total_exposure -= position.cost_basis
            logger.info(f"Closed position in {position.market_slug}: {reason}")

        return result

    async def get_positions(self) -> List[PolymarketPosition]:
        """Get current positions from API."""
        if not self.wallet_address:
            return list(self._positions.values())

        positions = await self.client.get_positions(self.wallet_address)

        # Update local cache
        for pos in positions:
            self._positions[pos.condition_id] = pos

        return positions

    async def cancel_all_pending(self) -> int:
        """Cancel all pending orders."""
        if not self._pending_orders:
            return 0

        cancelled = 0
        for order_id in list(self._pending_orders.keys()):
            try:
                if await self.client.cancel_order(order_id):
                    del self._pending_orders[order_id]
                    cancelled += 1
            except Exception as e:
                logger.error(f"Failed to cancel order {order_id}: {e}")

        return cancelled

    def get_exposure_summary(self) -> Dict[str, Any]:
        """Get current exposure summary."""
        return {
            "total_exposure_usd": self._total_exposure,
            "max_exposure_usd": self.config.max_total_exposure_usd,
            "utilization_pct": (self._total_exposure / self.config.max_total_exposure_usd) * 100,
            "open_positions": len(self._positions),
            "max_positions": self.config.max_positions,
            "pending_orders": len(self._pending_orders),
        }


class SignalProcessor:
    """
    Processes news signals and executes trades.

    Coordinates between news matching and order execution.
    """

    def __init__(
        self,
        client: PolymarketClient,
        executor: PolymarketExecutor,
        min_confidence: int = 60,
        dry_run: bool = True,
    ):
        """
        Initialize processor.

        Args:
            client: Polymarket client
            executor: Trading executor
            min_confidence: Minimum confidence to trade
            dry_run: If True, don't execute real trades
        """
        self.client = client
        self.executor = executor
        self.min_confidence = min_confidence
        self.dry_run = dry_run

        # Import here to avoid circular imports
        from .market_detector import NewsToMarketMatcher
        self.matcher = NewsToMarketMatcher(min_confidence=min_confidence)

        # Cache markets
        self._markets: List[PolymarketMarket] = []
        self._last_market_refresh: float = 0
        self._market_refresh_interval: float = 300  # 5 minutes

    async def refresh_markets(self):
        """Refresh market cache."""
        now = time.time()
        if now - self._last_market_refresh < self._market_refresh_interval:
            return

        self._markets = await self.client.get_markets(limit=500)
        self._last_market_refresh = now
        logger.info(f"Refreshed market cache: {len(self._markets)} markets")

    async def process_news(
        self,
        headline: str,
        body: Optional[str] = None,
    ) -> List[ExecutionResult]:
        """
        Process a news item and execute matching trades.

        Args:
            headline: News headline
            body: Optional news body

        Returns:
            List of execution results
        """
        # Refresh markets if needed
        await self.refresh_markets()

        # Find matching markets
        matches = self.matcher.match_news_to_markets(headline, body, self._markets)

        if not matches:
            logger.debug(f"No market matches for: {headline[:50]}...")
            return []

        results = []
        for match in matches:
            logger.info(
                f"Match found: {match.market.slug} "
                f"(conf={match.confidence}%, {match.suggested_outcome.value})"
            )

            if self.dry_run:
                logger.info(f"DRY RUN: Would execute {match.suggested_side.value} on {match.market.slug}")
                results.append(ExecutionResult(
                    success=True,
                    market=match.market,
                    side=match.suggested_side,
                    error="DRY RUN",
                ))
            else:
                result = await self.executor.execute_signal(match)
                results.append(result)

        return results
