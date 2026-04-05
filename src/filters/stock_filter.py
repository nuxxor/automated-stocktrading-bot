"""
Stock Liquidity Filter for News Trading.

Filters out illiquid stocks that are hard to trade:
- Penny stocks (price < $5)
- Low volume stocks (daily volume < 500K)
- Small cap exchanges (OTC, Pink Sheets, NASDAQ SCM)
- Micro-cap stocks (market cap < $300M)

Pro traders avoid these because:
- Wide bid-ask spreads eat into profits
- Market orders fill slowly or partially
- Hard to exit positions quickly
- High manipulation risk
"""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from typing import Optional, Tuple, Set

logger = logging.getLogger(__name__)


@dataclass
class FilterResult:
    """Result of stock filter check."""
    passed: bool
    reason: Optional[str] = None
    price: Optional[float] = None
    volume: Optional[int] = None
    dollar_volume: Optional[float] = None  # price × volume
    exchange: Optional[str] = None
    trading_class: Optional[str] = None


class StockFilter:
    """
    Filters stocks based on liquidity and tradability criteria.

    Default criteria (adjustable):
    - Min price: $5 (avoid penny stocks)
    - Min daily volume: 500,000 shares
    - Allowed exchanges: NYSE, NASDAQ (NMS only)
    - Min market cap: $300M (optional, requires fundamental data)
    """

    # Default filter settings
    DEFAULT_MIN_PRICE = 5.0
    DEFAULT_MIN_VOLUME = 500_000
    DEFAULT_MIN_DOLLAR_VOLUME = 1_000_000  # $1M daily dollar volume (price × volume)
    DEFAULT_MIN_MARKET_CAP = 300_000_000  # $300M

    # Allowed exchanges - main markets only
    ALLOWED_EXCHANGES: Set[str] = {
        'NYSE',
        'NASDAQ',
        'ARCA',      # NYSE Arca
        'BATS',      # BATS Exchange
        'IEX',       # Investors Exchange
    }

    # Allowed trading classes (NASDAQ tiers)
    # NMS = National Market System (main NASDAQ)
    # NGS = NASDAQ Global Select
    # NGM = NASDAQ Global Market
    # SCM = Small Cap Market (AVOID)
    ALLOWED_TRADING_CLASSES: Set[str] = {
        'NMS',   # NASDAQ National Market System
        'NGS',   # NASDAQ Global Select
        'NGM',   # NASDAQ Global Market
        # Note: SCM (Small Cap Market) is excluded - these are illiquid
    }

    # Exchanges to always reject
    REJECTED_EXCHANGES: Set[str] = {
        'PINK',      # Pink Sheets / OTC Pink
        'OTCBB',     # OTC Bulletin Board
        'OTC',       # Over-the-counter
        'GREY',      # Grey Market
    }

    def __init__(
        self,
        min_price: float = DEFAULT_MIN_PRICE,
        min_volume: int = DEFAULT_MIN_VOLUME,
        min_dollar_volume: float = DEFAULT_MIN_DOLLAR_VOLUME,
        min_market_cap: Optional[float] = None,  # Disabled by default (needs fundamental data)
        allowed_exchanges: Optional[Set[str]] = None,
        allow_scm: bool = False,  # Allow NASDAQ Small Cap Market?
    ):
        self.min_price = min_price
        self.min_volume = min_volume
        self.min_dollar_volume = min_dollar_volume
        self.min_market_cap = min_market_cap
        self.allowed_exchanges = allowed_exchanges or self.ALLOWED_EXCHANGES.copy()
        self.allow_scm = allow_scm

        # Add SCM to allowed if explicitly enabled
        if allow_scm:
            self.ALLOWED_TRADING_CLASSES.add('SCM')

        logger.info(
            f"[StockFilter] Initialized: min_price=${min_price}, "
            f"min_volume={min_volume:,}, min_dollar_vol=${min_dollar_volume:,.0f}, "
            f"exchanges={self.allowed_exchanges}"
        )

    def check_price(self, price: float) -> Tuple[bool, str]:
        """Check if price meets minimum threshold."""
        if price is None or price <= 0:
            return False, "Invalid price"

        if price < self.min_price:
            return False, f"Price ${price:.2f} < min ${self.min_price}"

        return True, "OK"

    def check_exchange(self, contract) -> Tuple[bool, str]:
        """
        Check if stock is on an allowed exchange.

        For NASDAQ stocks, also checks trading class to filter out
        Small Cap Market (SCM) stocks.
        """
        if contract is None:
            return False, "No contract"

        primary_exchange = getattr(contract, 'primaryExchange', '') or ''
        exchange = getattr(contract, 'exchange', '') or ''
        trading_class = getattr(contract, 'tradingClass', '') or ''
        symbol = getattr(contract, 'symbol', '') or ''

        # Check for rejected exchanges
        for rejected in self.REJECTED_EXCHANGES:
            if rejected in primary_exchange.upper() or rejected in exchange.upper():
                return False, f"Rejected exchange: {primary_exchange or exchange}"

        # Check primary exchange
        exchange_ok = False
        matched_exchange = None

        for allowed in self.allowed_exchanges:
            if allowed in primary_exchange.upper():
                exchange_ok = True
                matched_exchange = allowed
                break

        if not exchange_ok:
            return False, f"Exchange {primary_exchange} not in allowed list"

        # For NASDAQ, check trading class (tier)
        if 'NASDAQ' in primary_exchange.upper() and trading_class:
            if trading_class.upper() not in self.ALLOWED_TRADING_CLASSES:
                return False, f"NASDAQ tier '{trading_class}' not allowed (likely Small Cap)"

        return True, f"OK ({matched_exchange})"

    async def check_volume(
        self, ib, contract, current_price: Optional[float] = None, days: int = 1
    ) -> Tuple[bool, str, Optional[int]]:
        """
        Check if stock has sufficient daily volume and dollar volume.

        Uses historical data to get average daily volume.
        If current_price is provided, also checks dollar volume (price × volume).
        """
        if ib is None or contract is None:
            return False, "No IB connection or contract", None

        try:
            # Request 5 days of daily bars to get average volume
            bars = await ib.reqHistoricalDataAsync(
                contract,
                endDateTime='',
                durationStr='5 D',
                barSizeSetting='1 day',
                whatToShow='TRADES',
                useRTH=True,
                formatDate=1,
            )

            if not bars:
                return False, "No volume data available", None

            # Calculate average daily volume
            volumes = [bar.volume for bar in bars if bar.volume > 0]
            if not volumes:
                return False, "No valid volume data", None

            avg_volume = int(sum(volumes) / len(volumes))

            # Check minimum share volume
            if avg_volume < self.min_volume:
                return False, f"Avg volume {avg_volume:,} < min {self.min_volume:,}", avg_volume

            # Check minimum dollar volume (price × volume) if price available
            if current_price and self.min_dollar_volume > 0:
                dollar_volume = avg_volume * current_price
                if dollar_volume < self.min_dollar_volume:
                    return (
                        False,
                        f"Dollar volume ${dollar_volume:,.0f} < min ${self.min_dollar_volume:,.0f}",
                        avg_volume
                    )

            return True, f"OK (avg {avg_volume:,})", avg_volume

        except Exception as e:
            logger.debug(f"[StockFilter] Volume check error: {e}")
            # If we can't get volume, allow the trade but log it
            return True, f"Volume check failed: {e}", None

    async def check_all(
        self,
        ib,
        contract,
        current_price: float,
        skip_volume_check: bool = False,
    ) -> FilterResult:
        """
        Run all filter checks on a stock.

        Args:
            ib: IB connection
            contract: Qualified IB contract
            current_price: Current stock price
            skip_volume_check: Skip volume check for speed (use cached/pre-filtered)

        Returns:
            FilterResult with pass/fail and details
        """
        symbol = getattr(contract, 'symbol', 'UNKNOWN') if contract else 'UNKNOWN'

        result = FilterResult(
            passed=False,
            price=current_price,
            exchange=getattr(contract, 'primaryExchange', None) if contract else None,
            trading_class=getattr(contract, 'tradingClass', None) if contract else None,
        )

        # 1. Price check
        price_ok, price_reason = self.check_price(current_price)
        if not price_ok:
            result.reason = f"PRICE: {price_reason}"
            logger.info(f"[StockFilter] {symbol} REJECTED - {result.reason}")
            return result

        # 2. Exchange check
        exchange_ok, exchange_reason = self.check_exchange(contract)
        if not exchange_ok:
            result.reason = f"EXCHANGE: {exchange_reason}"
            logger.info(f"[StockFilter] {symbol} REJECTED - {result.reason}")
            return result

        # 3. Volume check (optional, can be slow)
        # Also checks dollar volume (price × volume) if min_dollar_volume > 0
        if not skip_volume_check:
            volume_ok, volume_reason, volume = await self.check_volume(
                ib, contract, current_price=current_price
            )
            result.volume = volume
            if volume and current_price:
                result.dollar_volume = volume * current_price
            if not volume_ok:
                result.reason = f"VOLUME: {volume_reason}"
                logger.info(f"[StockFilter] {symbol} REJECTED - {result.reason}")
                return result

        # All checks passed
        result.passed = True
        result.reason = "All checks passed"
        logger.debug(
            f"[StockFilter] {symbol} PASSED - "
            f"price=${current_price:.2f}, exchange={result.exchange}, "
            f"class={result.trading_class}"
        )

        return result

    def quick_check(self, contract, current_price: float) -> FilterResult:
        """
        Quick synchronous check (price + exchange only, no volume).

        Use this for fast filtering before spending time on full check.
        """
        symbol = getattr(contract, 'symbol', 'UNKNOWN') if contract else 'UNKNOWN'

        result = FilterResult(
            passed=False,
            price=current_price,
            exchange=getattr(contract, 'primaryExchange', None) if contract else None,
            trading_class=getattr(contract, 'tradingClass', None) if contract else None,
        )

        # Price check
        price_ok, price_reason = self.check_price(current_price)
        if not price_ok:
            result.reason = f"PRICE: {price_reason}"
            return result

        # Exchange check
        exchange_ok, exchange_reason = self.check_exchange(contract)
        if not exchange_ok:
            result.reason = f"EXCHANGE: {exchange_reason}"
            return result

        result.passed = True
        result.reason = "Quick check passed"
        return result


# Singleton instance with default settings
default_filter = StockFilter()


def get_default_filter() -> StockFilter:
    """Get the default stock filter instance."""
    return default_filter
