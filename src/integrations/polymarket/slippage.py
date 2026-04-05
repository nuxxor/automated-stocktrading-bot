"""
Slippage Calculator and Volume Filter for Polymarket.

Prevents excessive slippage and filters low-liquidity markets.
"""

import logging
from dataclasses import dataclass
from typing import Optional, List

from .models import OrderBook, OrderSide, PolymarketMarket

logger = logging.getLogger(__name__)


@dataclass
class SlippageResult:
    """Result of slippage calculation."""
    avg_price: float  # Average execution price
    slippage_pct: float  # Slippage percentage
    impact_cost_usd: float  # Dollar cost of slippage
    levels_consumed: int  # Number of order book levels consumed
    can_fill: bool  # Whether the size can be filled
    available_liquidity_usd: float  # Available liquidity at acceptable slippage


class SlippageCalculator:
    """
    Calculates expected slippage for order execution.
    """

    def __init__(self, tick_size: float = 0.01):
        """
        Initialize calculator.

        Args:
            tick_size: Minimum price increment
        """
        self.tick_size = tick_size

    def calculate_slippage(
        self,
        order_book: OrderBook,
        side: OrderSide,
        size_usd: float,
    ) -> SlippageResult:
        """
        Calculate expected slippage for an order.

        Args:
            order_book: Current order book
            side: BUY or SELL
            size_usd: Order size in USD

        Returns:
            SlippageResult with execution details
        """
        if side == OrderSide.BUY:
            # Buying = taking from asks
            levels = order_book.asks
            reference_price = order_book.best_ask or 0.5
        else:
            # Selling = taking from bids
            levels = order_book.bids
            reference_price = order_book.best_bid or 0.5

        if not levels or reference_price == 0:
            return SlippageResult(
                avg_price=0.5,
                slippage_pct=100.0,
                impact_cost_usd=size_usd,
                levels_consumed=0,
                can_fill=False,
                available_liquidity_usd=0,
            )

        # Walk through the order book
        remaining_usd = size_usd
        total_shares = 0.0
        total_cost = 0.0
        levels_consumed = 0

        for level in levels:
            if remaining_usd <= 0:
                break

            level_value_usd = level.price * level.size
            take_usd = min(remaining_usd, level_value_usd)
            take_shares = take_usd / level.price

            total_shares += take_shares
            total_cost += take_usd
            remaining_usd -= take_usd
            levels_consumed += 1

        can_fill = remaining_usd <= 0.01  # Small tolerance

        if total_shares == 0:
            return SlippageResult(
                avg_price=reference_price,
                slippage_pct=100.0,
                impact_cost_usd=size_usd,
                levels_consumed=0,
                can_fill=False,
                available_liquidity_usd=0,
            )

        avg_price = total_cost / total_shares

        # Calculate slippage
        if side == OrderSide.BUY:
            slippage_pct = ((avg_price - reference_price) / reference_price) * 100
        else:
            slippage_pct = ((reference_price - avg_price) / reference_price) * 100

        slippage_pct = max(0, slippage_pct)  # Negative slippage = price improvement

        # Impact cost
        fair_cost = size_usd  # What we'd pay at reference price
        impact_cost_usd = total_cost - fair_cost if side == OrderSide.BUY else fair_cost - total_cost
        impact_cost_usd = max(0, impact_cost_usd)

        # Available liquidity
        available_liquidity = sum(level.price * level.size for level in levels)

        return SlippageResult(
            avg_price=avg_price,
            slippage_pct=slippage_pct,
            impact_cost_usd=impact_cost_usd,
            levels_consumed=levels_consumed,
            can_fill=can_fill,
            available_liquidity_usd=available_liquidity,
        )

    def calculate_max_size_for_slippage(
        self,
        order_book: OrderBook,
        side: OrderSide,
        max_slippage_pct: float,
    ) -> float:
        """
        Calculate maximum order size for acceptable slippage.

        Args:
            order_book: Current order book
            side: BUY or SELL
            max_slippage_pct: Maximum acceptable slippage

        Returns:
            Maximum order size in USD
        """
        if side == OrderSide.BUY:
            levels = order_book.asks
            reference_price = order_book.best_ask or 0.5
        else:
            levels = order_book.bids
            reference_price = order_book.best_bid or 0.5

        if not levels or reference_price == 0:
            return 0.0

        # Max price we're willing to pay
        if side == OrderSide.BUY:
            max_price = reference_price * (1 + max_slippage_pct / 100)
        else:
            max_price = reference_price * (1 - max_slippage_pct / 100)

        # Sum liquidity within acceptable price range
        max_size_usd = 0.0

        for level in levels:
            if side == OrderSide.BUY and level.price > max_price:
                break
            if side == OrderSide.SELL and level.price < max_price:
                break

            level_value = level.price * level.size
            max_size_usd += level_value

        return max_size_usd

    def estimate_execution_price(
        self,
        order_book: OrderBook,
        side: OrderSide,
        size_usd: float,
    ) -> Optional[float]:
        """
        Estimate average execution price for a given size.

        Args:
            order_book: Current order book
            side: BUY or SELL
            size_usd: Order size in USD

        Returns:
            Estimated average price or None if can't fill
        """
        result = self.calculate_slippage(order_book, side, size_usd)
        if result.can_fill:
            return result.avg_price
        return None


class VolumeFilter:
    """
    Filters markets by liquidity and volume to avoid slippage.
    """

    def __init__(
        self,
        min_liquidity: float = 5000.0,
        min_volume_24h: float = 1000.0,
        min_spread: Optional[float] = None,
        max_spread: float = 0.10,
    ):
        """
        Initialize filter.

        Args:
            min_liquidity: Minimum liquidity in USD
            min_volume_24h: Minimum 24h volume in USD
            min_spread: Minimum spread (to avoid stale markets)
            max_spread: Maximum spread
        """
        self.min_liquidity = min_liquidity
        self.min_volume_24h = min_volume_24h
        self.min_spread = min_spread
        self.max_spread = max_spread

    def passes_filter(self, market: PolymarketMarket) -> bool:
        """
        Check if market passes volume/liquidity filters.

        Args:
            market: Market to check

        Returns:
            True if market passes all filters
        """
        # Check liquidity
        if market.liquidity < self.min_liquidity:
            logger.debug(
                f"Market {market.slug} failed liquidity filter: "
                f"${market.liquidity:,.0f} < ${self.min_liquidity:,.0f}"
            )
            return False

        # Check volume
        if market.volume_24h < self.min_volume_24h:
            logger.debug(
                f"Market {market.slug} failed volume filter: "
                f"${market.volume_24h:,.0f} < ${self.min_volume_24h:,.0f}"
            )
            return False

        # Check spread
        if market.spread > self.max_spread:
            logger.debug(
                f"Market {market.slug} failed spread filter: "
                f"{market.spread:.2%} > {self.max_spread:.2%}"
            )
            return False

        if self.min_spread and market.spread < self.min_spread:
            logger.debug(
                f"Market {market.slug} failed min spread filter: "
                f"{market.spread:.2%} < {self.min_spread:.2%}"
            )
            return False

        return True

    def filter_markets(
        self,
        markets: List[PolymarketMarket],
    ) -> List[PolymarketMarket]:
        """
        Filter a list of markets.

        Args:
            markets: Markets to filter

        Returns:
            Markets that pass all filters
        """
        return [m for m in markets if self.passes_filter(m)]

    def rank_by_liquidity(
        self,
        markets: List[PolymarketMarket],
        limit: int = 50,
    ) -> List[PolymarketMarket]:
        """
        Rank markets by liquidity.

        Args:
            markets: Markets to rank
            limit: Max results

        Returns:
            Top markets by liquidity
        """
        filtered = self.filter_markets(markets)
        ranked = sorted(filtered, key=lambda m: -m.liquidity)
        return ranked[:limit]


class OrderSizeCalculator:
    """
    Calculates optimal order size based on market conditions.
    """

    def __init__(
        self,
        max_position_pct: float = 2.0,
        max_impact_bps: int = 50,
    ):
        """
        Initialize calculator.

        Args:
            max_position_pct: Max position as % of market liquidity
            max_impact_bps: Max price impact in basis points
        """
        self.max_position_pct = max_position_pct
        self.max_impact_bps = max_impact_bps
        self.slippage_calc = SlippageCalculator()

    def calculate_optimal_size(
        self,
        market: PolymarketMarket,
        order_book: OrderBook,
        side: OrderSide,
        max_size_usd: float,
    ) -> float:
        """
        Calculate optimal order size.

        Balances:
        1. Don't exceed max position size
        2. Don't exceed % of liquidity
        3. Don't exceed max slippage

        Args:
            market: Target market
            order_book: Current order book
            side: Order side
            max_size_usd: Maximum allowed size

        Returns:
            Optimal size in USD
        """
        # Limit 1: Max position size
        size = max_size_usd

        # Limit 2: % of liquidity
        liquidity_limit = market.liquidity * (self.max_position_pct / 100)
        size = min(size, liquidity_limit)

        # Limit 3: Max slippage
        max_slippage = self.max_impact_bps / 100  # Convert bps to %
        slippage_limit = self.slippage_calc.calculate_max_size_for_slippage(
            order_book, side, max_slippage
        )
        size = min(size, slippage_limit)

        return max(0, size)

    def should_split_order(
        self,
        size_usd: float,
        market: PolymarketMarket,
        order_book: OrderBook,
        side: OrderSide,
    ) -> bool:
        """
        Determine if order should be split into smaller chunks.

        Args:
            size_usd: Desired size
            market: Target market
            order_book: Current order book
            side: Order side

        Returns:
            True if order should be split
        """
        result = self.slippage_calc.calculate_slippage(order_book, side, size_usd)

        # Split if:
        # 1. Slippage > 1%
        # 2. Consumes > 5 levels
        # 3. Size > 1% of liquidity

        if result.slippage_pct > 1.0:
            return True

        if result.levels_consumed > 5:
            return True

        if size_usd > market.liquidity * 0.01:
            return True

        return False
