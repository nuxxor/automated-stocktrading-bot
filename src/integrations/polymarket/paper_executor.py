"""
Polymarket Paper Trading Executor.

Simulates trading with REAL Polymarket prices.
- Fetches real YES/NO prices from API
- Tracks entry time
- Checks price after 5 minutes
- Calculates real P&L based on price movement
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Dict, Any
from enum import Enum

from .client import PolymarketClient
from .models import PolymarketMarket, MarketMatchResult

logger = logging.getLogger(__name__)


class BetSide(Enum):
    YES = "yes"
    NO = "no"


@dataclass
class PolymarketPaperBet:
    """A paper bet on Polymarket."""
    id: Optional[int] = None

    # Market info
    market_id: str = ""
    market_slug: str = ""
    market_question: str = ""
    condition_id: str = ""
    token_id: str = ""  # Token ID for price lookups

    # Bet details
    side: BetSide = BetSide.YES
    entry_price: float = 0.0  # Real price from API (0.0 - 1.0)
    amount_usd: float = 0.0
    shares: float = 0.0  # amount_usd / entry_price

    # Timing
    entry_time: datetime = field(default_factory=datetime.utcnow)
    news_headline: str = ""
    news_received_at: datetime = field(default_factory=datetime.utcnow)

    # Exit (filled after 5 min check)
    exit_price: Optional[float] = None
    exit_time: Optional[datetime] = None

    # P&L
    pnl_usd: float = 0.0
    pnl_pct: float = 0.0
    is_winner: bool = False

    # Status
    is_closed: bool = False

    def calculate_pnl(self, current_price: float) -> tuple[float, float]:
        """Calculate P&L based on price movement."""
        # Shares * (exit_price - entry_price)
        price_diff = current_price - self.entry_price
        pnl_usd = self.shares * price_diff
        pnl_pct = (price_diff / self.entry_price) * 100 if self.entry_price > 0 else 0
        return pnl_usd, pnl_pct


class PolymarketPaperExecutor:
    """
    Paper trading executor for Polymarket.

    Uses REAL prices from Polymarket API.
    Checks price after 5 minutes to calculate P&L.
    """

    def __init__(
        self,
        client: PolymarketClient,
        check_delay_seconds: int = 300,  # 5 minutes
        default_bet_size: float = 100.0,
    ):
        self.client = client
        self.check_delay = check_delay_seconds
        self.default_bet_size = default_bet_size

        # Track open bets
        self.open_bets: List[PolymarketPaperBet] = []
        self.closed_bets: List[PolymarketPaperBet] = []

        # Stats
        self.total_bets = 0
        self.winning_bets = 0
        self.total_pnl = 0.0

        # Background task for checking prices
        self._check_task: Optional[asyncio.Task] = None
        self._running = False

    async def place_bet(
        self,
        match: MarketMatchResult,
        news_headline: str,
        news_time: datetime,
        amount_usd: Optional[float] = None,
    ) -> Optional[PolymarketPaperBet]:
        """
        Place a paper bet based on news match.

        Args:
            match: Market match result from detector
            news_headline: The news that triggered this
            news_time: When we received the news
            amount_usd: Bet size (default: $100)

        Returns:
            PolymarketPaperBet or None if failed
        """
        amount = amount_usd or self.default_bet_size

        # Get current real price from API
        market = match.market
        side = BetSide.YES if match.suggested_outcome.value == "YES" else BetSide.NO

        # Get real price
        try:
            current_price = await self._get_current_price(market, side)
            if current_price is None:
                logger.error(f"Could not get price for {market.slug}")
                return None
        except Exception as e:
            logger.error(f"Price fetch error: {e}")
            return None

        # Calculate shares
        shares = amount / current_price if current_price > 0 else 0

        # Get token ID for future price lookups
        token_id = market.yes_token_id if side == BetSide.YES else market.no_token_id

        # Create bet
        bet = PolymarketPaperBet(
            market_id=market.condition_id,  # Use condition_id as market ID
            market_slug=market.slug,
            market_question=market.question,
            condition_id=market.condition_id,
            token_id=token_id or "",  # Store token ID for exit price lookup
            side=side,
            entry_price=current_price,
            amount_usd=amount,
            shares=shares,
            entry_time=datetime.utcnow(),
            news_headline=news_headline,
            news_received_at=news_time,
        )

        self.open_bets.append(bet)
        self.total_bets += 1

        logger.info(
            f"🎲 BET PLACED: {side.value.upper()} on '{market.question[:50]}...'"
        )
        logger.info(
            f"   Price: ${current_price:.3f} | Amount: ${amount:.2f} | Shares: {shares:.2f}"
        )
        logger.info(f"   News: {news_headline[:60]}...")
        logger.info(f"   Will check price in {self.check_delay}s")

        # Schedule price check
        asyncio.create_task(self._check_bet_after_delay(bet))

        return bet

    async def _get_current_price(
        self,
        market: PolymarketMarket,
        side: BetSide,
    ) -> Optional[float]:
        """Get current price for a side from API."""
        # Try to get from market's cached prices first
        if market.outcome_prices:
            # Try different key formats
            price = market.outcome_prices.get(side.value.capitalize())  # "Yes" or "No"
            if price is None:
                price = market.outcome_prices.get(side.value.upper())  # "YES" or "NO"
            if price:
                return float(price)

        # Use token properties to get token ID
        try:
            token_id = None
            if side == BetSide.YES:
                token_id = market.yes_token_id
            elif side == BetSide.NO:
                token_id = market.no_token_id

            if token_id:
                book = await self.client.get_order_book(token_id)
                if book and book.asks:
                    # Best ask price (what we'd pay to buy)
                    return float(book.asks[0].price)

            # Fallback to market's stored price (try different formats)
            if market.outcome_prices:
                for key in [side.value.capitalize(), side.value.upper(), side.value.lower()]:
                    if key in market.outcome_prices:
                        return float(market.outcome_prices[key])

            # Use property shortcuts
            if side == BetSide.YES and market.yes_price > 0:
                return market.yes_price
            if side == BetSide.NO and market.no_price > 0:
                return market.no_price

            # Return None instead of default 0.5
            # Let caller decide fallback (usually entry_price)
            return None

        except Exception as e:
            logger.error(f"Error fetching price: {e}")
            return None

    async def _check_bet_after_delay(self, bet: PolymarketPaperBet):
        """Wait and check the price after delay."""
        await asyncio.sleep(self.check_delay)
        await self._close_bet(bet)

    async def _close_bet(self, bet: PolymarketPaperBet):
        """Close a bet and calculate P&L."""
        if bet.is_closed:
            return

        exit_price = None

        try:
            # Method 1: Use stored token_id to get price from order book
            if bet.token_id:
                book = await self.client.get_order_book(bet.token_id)
                if book and book.asks:
                    exit_price = float(book.asks[0].price)
                elif book and book.bids:
                    exit_price = float(book.bids[0].price)

            # Method 2: Search for market and get price
            if exit_price is None:
                search_term = bet.market_slug.split("-")[0] if "-" in bet.market_slug else bet.market_slug[:20]
                for m in await self.client.search_markets(search_term, limit=20):
                    if m.condition_id == bet.condition_id or m.slug == bet.market_slug:
                        exit_price = await self._get_current_price(m, bet.side)
                        break

            # Fallback to entry price (no price change)
            if exit_price is None:
                exit_price = bet.entry_price

        except Exception as e:
            logger.error(f"Error getting exit price: {e}")
            exit_price = bet.entry_price

        # Calculate P&L
        bet.exit_price = exit_price
        bet.exit_time = datetime.utcnow()
        bet.pnl_usd, bet.pnl_pct = bet.calculate_pnl(exit_price)
        bet.is_winner = bet.pnl_usd > 0
        bet.is_closed = True

        # Update stats
        if bet.is_winner:
            self.winning_bets += 1
        self.total_pnl += bet.pnl_usd

        # Move to closed
        self.open_bets = [b for b in self.open_bets if b != bet]
        self.closed_bets.append(bet)

        # Log result
        emoji = "✅" if bet.is_winner else "❌"
        logger.info(
            f"{emoji} BET CLOSED: {bet.side.value.upper()} on '{bet.market_question[:40]}...'"
        )
        logger.info(
            f"   Entry: ${bet.entry_price:.3f} → Exit: ${exit_price:.3f}"
        )
        logger.info(
            f"   P&L: ${bet.pnl_usd:+.2f} ({bet.pnl_pct:+.1f}%)"
        )
        logger.info(
            f"   Time held: {(bet.exit_time - bet.entry_time).total_seconds():.0f}s"
        )

    def get_stats(self) -> Dict[str, Any]:
        """Get trading statistics."""
        win_rate = (self.winning_bets / self.total_bets * 100) if self.total_bets > 0 else 0

        return {
            "total_bets": self.total_bets,
            "open_bets": len(self.open_bets),
            "closed_bets": len(self.closed_bets),
            "winning_bets": self.winning_bets,
            "losing_bets": self.total_bets - self.winning_bets - len(self.open_bets),
            "win_rate": win_rate,
            "total_pnl": self.total_pnl,
        }

    def print_summary(self):
        """Print trading summary."""
        stats = self.get_stats()

        print("\n" + "=" * 50)
        print("🎲 POLYMARKET PAPER TRADING SUMMARY")
        print("=" * 50)
        print(f"Total Bets:     {stats['total_bets']}")
        print(f"Open Bets:      {stats['open_bets']}")
        print(f"Closed Bets:    {stats['closed_bets']}")
        print(f"Winning:        {stats['winning_bets']}")
        print(f"Losing:         {stats['losing_bets']}")
        print(f"Win Rate:       {stats['win_rate']:.1f}%")
        print(f"Total P&L:      ${stats['total_pnl']:+.2f}")
        print("=" * 50)

        if self.closed_bets:
            print("\nRecent Bets:")
            print("-" * 50)
            for bet in self.closed_bets[-10:]:
                emoji = "✅" if bet.is_winner else "❌"
                print(
                    f"{emoji} {bet.side.value.upper():3} | "
                    f"${bet.entry_price:.2f}→${bet.exit_price:.2f} | "
                    f"P&L: ${bet.pnl_usd:+.2f}"
                )
                print(f"   {bet.market_question[:50]}...")
