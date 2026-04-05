#!/usr/bin/env python3
"""
IB News Trader - Benzinga to Interactive Brokers

Routes stock catalyst signals from Benzinga to Interactive Brokers:
  - FDA approvals, M&A, Earnings beats, Major contracts, etc.

Usage:
    # Paper mode
    python3 run_unified_trader.py

    # Live trading
    python3 run_unified_trader.py --live

Architecture:
    Benzinga WebSocket → Signal Processor → Interactive Brokers
"""

import asyncio
import argparse
import logging
from logging.handlers import RotatingFileHandler
import os
import signal
import sys
import time
import math
from datetime import datetime, time as dt_time, timezone
import html
import pytz
from pathlib import Path
from typing import Optional
import random
import re

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv()

# Fix nested event loop issue for ib_insync
import nest_asyncio
nest_asyncio.apply()

# IB imports
from ib_insync import IB, Stock, MarketOrder, LimitOrder

# ib_insync treats IB code 10349 ("Order TIF was set to DAY based on order preset.")
# as a fatal error and marks the trade Cancelled locally. In practice this is a
# non-fatal preset adjustment notice and can lead to misleading "Canceled order"
# logs (and premature failure handling) even when the order later fills.
#
# Patch the wrapper to treat 10349 as a warning for orders (not for request futures).
import ib_insync.wrapper as _ibw

if not getattr(_ibw.Wrapper.error, "_stocktrading_patched_10349", False):
    _orig_ib_error = _ibw.Wrapper.error

    def _patched_ib_error(self, reqId, errorCode, errorString, advancedOrderRejectJson):
        if errorCode == 10349 and reqId not in self._futures:
            contract = self._reqId2Contract.get(reqId)
            msg = f"Warning {errorCode}, reqId {reqId}: {errorString}"
            if contract:
                msg += f", contract: {contract}"
            self._logger.info(msg)
            self.ib.errorEvent.emit(reqId, errorCode, errorString, contract)
            return
        return _orig_ib_error(self, reqId, errorCode, errorString, advancedOrderRejectJson)

    _patched_ib_error._stocktrading_patched_10349 = True
    _ibw.Wrapper.error = _patched_ib_error

# Local imports
from src.integrations.benzinga import BenzingaClient
from src.processor.signal_processor import StockSignalProcessor
from src.core.enums import CatalystType
from src.core.models import StockSignal
from src.integrations.ib.price_cache import IBPriceCache
from src.integrations.ib.position_manager import PositionManager, ExitResult, Position
from src.filters.stock_filter import StockFilter
from src.notifications import get_notifier, notify_buy, notify_signal
from src.database.connection import init_database
from src.database.repositories import NewsRepository, SignalRepository


def setup_logging():
    """Setup dual logging."""
    # Best-effort: ensure console can render unicode (emojis) instead of showing �.
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    log_file = log_dir / "unified_trader.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)

    console_handler = logging.StreamHandler(stream=sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_format = logging.Formatter(
        '%(asctime)s | %(levelname)s | %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(console_format)

    file_handler = RotatingFileHandler(
        log_file, maxBytes=10*1024*1024, backupCount=5, encoding='utf-8'
    )
    file_handler.setLevel(logging.DEBUG)
    file_format = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(file_format)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    logging.getLogger('ib_insync').setLevel(logging.WARNING)

    return log_file


LOG_FILE = setup_logging()
logger = logging.getLogger(__name__)

NEWS_MAX_AGE_SECONDS = float(os.getenv("NEWS_MAX_AGE_SECONDS", "5"))  # 0 disables age gating
LOG_NEWS_SNIPPET = os.getenv("LOG_NEWS_SNIPPET", "1").lower() in {"1", "true", "yes", "y"}
NEWS_LOG_SENTENCES = int(os.getenv("NEWS_LOG_SENTENCES", "3"))
NEWS_LOG_MAX_CHARS = int(os.getenv("NEWS_LOG_MAX_CHARS", "600"))
ALLOW_EXTENDED_HOURS_ORDERS = os.getenv("ALLOW_EXTENDED_HOURS_ORDERS", "0").lower() in {"1", "true", "yes", "y"}


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_PRESS_RELEASE_CHANNELS = {"press releases", "press release"}
_EXPLICIT_TICKER_HINT_RE = re.compile(
    r"(\$[A-Z]{1,5}\b|"
    r"\b(?:NYSE|NASDAQ|AMEX|NYSEAMERICAN|OTC|TSX|TSXV)\s*:\s*[A-Z]{1,5}\b|"
    r"data-ticker\s*=\s*\"[A-Z]{1,5}\"|"
    r"benzinga\.com/quote/[A-Z]{1,5}\b)",
    re.IGNORECASE,
)


def _clean_text(text: str) -> str:
    text = (text or "").replace("\xa0", " ")
    text = html.unescape(text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _coerce_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if not dt:
        return None
    try:
        if getattr(dt, "tzinfo", None) is None:
            return dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None
    return dt


def _get_article_event_time(article) -> Optional[datetime]:
    """
    Choose a timestamp suitable for freshness gating.

    For Press Releases, `created` can reflect wire publish time (often older than WS delivery).
    Prefer `updated` (WS timestamp-derived) when available.
    """
    updated = _coerce_utc(getattr(article, "updated", None))
    created = _coerce_utc(getattr(article, "created", None))
    return updated or created


def _extract_lead_sentences(text: str, max_sentences: int, max_chars: int) -> str:
    text = _clean_text(text)
    if not text:
        return ""
    # Simple sentence split good enough for logs.
    parts = re.split(r"(?<=[.!?])\s+", text)
    lead = " ".join(parts[: max(1, max_sentences)]).strip()
    if len(lead) > max_chars:
        lead = lead[: max_chars - 1].rstrip() + "…"
    return lead


def _is_press_release(article) -> bool:
    try:
        channels = getattr(article, "channels", None) or []
        for ch in channels:
            if str(ch).strip().lower() in _PRESS_RELEASE_CHANNELS:
                return True
    except Exception:
        pass
    try:
        url = str(getattr(article, "url", "") or "")
        return "/pressreleases/" in url
    except Exception:
        return False


def _has_explicit_ticker_hint(headline: str, body: str) -> bool:
    text = f"{headline or ''} {body or ''}"
    return _EXPLICIT_TICKER_HINT_RE.search(text) is not None


# =============================================================================
# IB TRADER COMPONENT
# =============================================================================

class IBComponent:
    """Interactive Brokers trading component."""

    # Contract cache to avoid repeated qualifyContracts calls
    _contract_cache: dict = {}

    CATALYST_DIRECTION = {
        CatalystType.MA_TARGET: "BUY",
        CatalystType.EARNINGS_BEAT: "BUY",
        CatalystType.FDA_APPROVAL: "BUY",
        CatalystType.MAJOR_CONTRACT: "BUY",
        CatalystType.FUNDING_RAISE: "BUY",
        CatalystType.ANALYST_UPGRADE: "BUY",
        CatalystType.INDEX_ADDITION: "BUY",
        CatalystType.BUYBACK: "BUY",
        CatalystType.ACTIVIST_13D: "BUY",
        CatalystType.DIVIDEND: "BUY",
        CatalystType.PARTNERSHIP: "BUY",
        CatalystType.MA_ACQUIRER: None,
    }

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 7497,
        client_id: Optional[int] = None,
        live_mode: bool = False,
        bet_size_pct: float = 2.0,
        max_position_usd: float = 5000.0,
        min_confidence: int = 70,
    ):
        self.host = host
        self.port = port
        self.client_id = client_id
        self.live_mode = live_mode
        self.bet_size_pct = bet_size_pct
        self.max_position_usd = max_position_usd
        self.min_confidence = min_confidence

        self.ib = IB()
        self._connected = False
        self._last_connect_attempt = 0.0
        self._connect_cooldown_s = 15.0
        self.balance = 0.0
        self.bet_size_usd = 0.0
        self._price_cache = IBPriceCache(self.ib, max_subscriptions=200, stale_after_s=5.0)

        # Position manager for exit strategy
        self._position_manager: Optional[PositionManager] = None

        # Stock filter for liquidity requirements
        self._stock_filter = StockFilter(
            min_price=5.0,           # No penny stocks
            min_volume=500_000,      # Minimum daily volume
            allow_scm=False,         # No NASDAQ Small Cap
        )

        # Stats
        self.trade_count = 0
        self.successful_trades = 0
        self.filtered_trades = 0  # Trades rejected by filter

    def connect(self) -> bool:
        """Connect to IB."""
        self._last_connect_attempt = time.time()
        if self.ib.isConnected():
            self._connected = True
            return True

        logger.info(f"   [IB] Connecting to {self.host}:{self.port}...")

        # If the user didn't specify a client id, pick one dynamically and retry
        # a few times to avoid the common "client id already in use" failure.
        attempts = 1 if self.client_id is not None else 5
        timeout_s = 8 if self.host in {"127.0.0.1", "localhost"} else 20
        last_error: Optional[Exception] = None

        for _ in range(attempts):
            client_id = self.client_id if self.client_id is not None else random.randint(1000, 9999)
            try:
                self.ib.connect(
                    self.host,
                    self.port,
                    clientId=client_id,
                    readonly=False,  # Need write access for orders (paper or live)
                    timeout=timeout_s,
                )
                self._connected = True
                logger.info(f"   [IB] 🔌 Client ID: {client_id}")

                # Market data type:
                # Type 1 = Real-time (requires market data subscription)
                # Type 3 = Delayed (15-20 min delay, free)
                # Type 4 = Frozen (last available)
                if self.live_mode:
                    self.ib.reqMarketDataType(1)  # Real-time for live trading
                    logger.info("   [IB] 📊 Market data: REAL-TIME (Type 1)")
                else:
                    self.ib.reqMarketDataType(3)  # Delayed OK for paper
                    logger.info("   [IB] 📊 Market data: DELAYED (Type 3)")

                # Get balance
                for av in self.ib.accountSummary():
                    if av.tag == 'TotalCashValue' and av.currency == 'USD':
                        self.balance = float(av.value)
                        break

                self.bet_size_usd = min(
                    self.balance * (self.bet_size_pct / 100),
                    self.max_position_usd
                )

                # Initialize position manager for exit strategy
                self._position_manager = PositionManager(
                    ib=self.ib,
                    check_interval_sec=5.0,
                    live_mode=self.live_mode,
                    on_exit_callback=self._on_position_exit,
                )
                self._position_manager.set_price_cache(self._price_cache)

                logger.info(f"   [IB] ✅ Connected! Balance: ${self.balance:,.2f}")
                return True

            except Exception as e:
                last_error = e
                try:
                    if self.ib.isConnected():
                        self.ib.disconnect()
                except Exception:
                    pass
                if self.client_id is not None:
                    break

        logger.error(f"   [IB] ❌ Connection failed: {last_error or ''}")
        return False

    @staticmethod
    def _is_not_connected_error(exc: Exception) -> bool:
        msg = str(exc).lower()
        return (
            "not connected" in msg
            or "disconnected" in msg
            or "connection is closed" in msg
            or "connection reset" in msg
        )

    def _mark_disconnected(self, context: str, exc: Optional[Exception] = None) -> None:
        self._connected = False
        try:
            if self.ib.isConnected():
                self.ib.disconnect()
        except Exception:
            pass
        if exc is not None:
            logger.warning(f"   [IB] Disconnected during {context}: {exc}")
        else:
            logger.warning(f"   [IB] Disconnected during {context}")

    def ensure_connected(self, context: str = "") -> bool:
        """Ensure IB is connected; attempt reconnect with cooldown."""
        if self.ib.isConnected():
            self._connected = True
            return True

        now = time.time()
        if now - self._last_connect_attempt < self._connect_cooldown_s:
            return False

        ctx = f" ({context})" if context else ""
        logger.warning(f"   [IB] Not connected{ctx} - attempting reconnect...")
        return self.connect()

    async def _on_position_exit(self, position: Position, result: ExitResult) -> None:
        """Callback when a position is exited."""
        from src.notifications import get_notifier
        notifier = get_notifier()

        status = "✅" if result.success else "❌"
        mode = "LIVE" if self.live_mode else "PAPER"

        message = (
            f"{status} [{mode}] SELL {result.quantity_sold} {position.ticker}\n"
            f"Exit: {result.reason.value}\n"
            f"Price: ${result.sell_price:.2f}\n"
            f"P&L: {result.pnl_pct:+.2f}%\n"
            f"Remaining: {result.remaining_quantity}"
        )

        try:
            notifier.notify(
                title=f"Exit: {position.ticker}",
                message=message,
            )
        except Exception:
            pass

    async def start_position_monitoring(self) -> None:
        """Start the position monitoring loop."""
        if self._position_manager:
            await self._position_manager.start_monitoring()

    async def stop_position_monitoring(self) -> None:
        """Stop monitoring and force exit all positions."""
        if self._position_manager:
            # Force exit all remaining positions
            if self._position_manager.position_count > 0:
                logger.info(f"[IB] Forcing exit of {self._position_manager.position_count} open positions...")
                await self._position_manager.force_exit_all()

            # Print summary
            summary = self._position_manager.get_summary()
            logger.info(f"[IB] Position Manager Summary: {summary}")

            await self._position_manager.stop_monitoring()

    def disconnect(self):
        try:
            self._price_cache.close()
        except Exception:
            pass
        if self.ib.isConnected():
            self.ib.disconnect()
        self._connected = False

    def is_connected(self) -> bool:
        return self.ib.isConnected()

    def _is_extended_hours(self) -> tuple[bool, str]:
        """
        Check if current time is in extended hours trading session.

        Returns:
            (is_extended, session_name) where session_name is:
            - 'premarket': 4:00 AM - 9:30 AM ET (extended hours)
            - 'regular': 9:30 AM - 4:00 PM ET (normal hours)
            - 'afterhours': 4:00 PM - 8:00 PM ET (extended hours)
            - 'closed': 8:00 PM - 4:00 AM ET or weekends (market closed)

        US Market Hours (Eastern Time):
        - Pre-market: 4:00 AM - 9:30 AM ET
        - Regular: 9:30 AM - 4:00 PM ET
        - After-hours: 4:00 PM - 8:00 PM ET
        - Closed: 8:00 PM - 4:00 AM ET (overnight), Saturday, Sunday
        """
        et_tz = pytz.timezone('US/Eastern')
        now_et = datetime.now(et_tz)
        current_time = now_et.time()
        weekday = now_et.weekday()  # Monday=0, Sunday=6

        # Weekend check - market closed all day
        if weekday >= 5:  # Saturday=5, Sunday=6
            return False, "closed"

        premarket_start = dt_time(4, 0)
        regular_start = dt_time(9, 30)
        regular_end = dt_time(16, 0)
        afterhours_end = dt_time(20, 0)

        if premarket_start <= current_time < regular_start:
            return True, "premarket"
        elif regular_start <= current_time < regular_end:
            return False, "regular"
        elif regular_end <= current_time < afterhours_end:
            return True, "afterhours"
        else:
            # Before 4:00 AM or after 8:00 PM - market closed
            return False, "closed"

    def _valid_price(self, value: Optional[float]) -> bool:
        if value is None:
            return False
        try:
            return math.isfinite(value) and value > 0
        except Exception:
            return False

    def _extract_price(self, ticker) -> Optional[float]:
        candidates = [
            getattr(ticker, "last", None),
            getattr(ticker, "close", None),
            getattr(ticker, "bid", None),
            getattr(ticker, "ask", None),
        ]
        for price in candidates:
            if self._valid_price(price):
                return float(price)
        try:
            price = ticker.marketPrice()
            if self._valid_price(price):
                return float(price)
        except Exception:
            pass
        try:
            price = ticker.midpoint()
            if self._valid_price(price):
                return float(price)
        except Exception:
            pass
        return None

    async def _get_current_price(self, contract) -> tuple[Optional[float], str]:
        """Fetch current price, preferring streaming cache."""
        last_error = None

        # Streaming cache (fast path)
        try:
            price = await self._price_cache.get_price(contract, timeout_s=1.0, allow_stale=True)
            if self._valid_price(price):
                return float(price), "stream"
        except Exception as e:
            if self._is_not_connected_error(e):
                self._mark_disconnected("stream price cache", e)
                return None, "none"
            last_error = e

        # Snapshot fallback
        try:
            tickers = await self.ib.reqTickersAsync(contract)
            if tickers:
                price = self._extract_price(tickers[0])
                if price:
                    return price, "snapshot"
        except Exception as e:
            if self._is_not_connected_error(e):
                self._mark_disconnected("snapshot price", e)
                return None, "none"
            last_error = e

        # Historical fallback (paper only)
        if not self.live_mode:
            try:
                bars = await self.ib.reqHistoricalDataAsync(
                    contract,
                    endDateTime="",
                    durationStr="1 D",
                    barSizeSetting="1 min",
                    whatToShow="TRADES",
                    useRTH=False,
                    formatDate=1,
                )
                if bars:
                    price = float(bars[-1].close)
                    if self._valid_price(price):
                        logger.info("   [IB] Using recent historical price (paper mode)")
                        return price, "historical"
            except Exception as e:
                if self._is_not_connected_error(e):
                    self._mark_disconnected("historical price", e)
                    return None, "none"
                last_error = e

        if last_error:
            logger.debug(f"   [IB] Price fetch error: {last_error}")
        return None, "none"

    async def _get_bid_ask(self, contract) -> tuple[Optional[float], Optional[float]]:
        """
        Fetch current bid/ask prices for limit order pricing.
        Returns (bid, ask) tuple. Either can be None if unavailable.
        """
        try:
            tickers = await self.ib.reqTickersAsync(contract)
            if tickers:
                ticker = tickers[0]
                bid = getattr(ticker, "bid", None)
                ask = getattr(ticker, "ask", None)

                # Validate prices
                if not self._valid_price(bid):
                    bid = None
                if not self._valid_price(ask):
                    ask = None

                return bid, ask
        except Exception as e:
            if self._is_not_connected_error(e):
                self._mark_disconnected("bid/ask fetch", e)
                return None, None
            logger.debug(f"   [IB] Bid/ask fetch error: {e}")

        return None, None

    def _select_best_ticker(self, signal: StockSignal) -> str:
        """
        Select the best ticker to trade from a multi-ticker signal.

        For PARTNERSHIP signals: prefer the "provider" (company whose product is being used)
        over the "consumer" (company buying/using the product).

        Example: "Apple Partners With Google's Gemini" -> prefer GOOGL over AAPL
        """
        tickers = signal.tickers
        if not tickers:
            return ""
        if len(tickers) == 1:
            return tickers[0]

        # Only apply smart selection for partnerships
        if signal.catalyst_type != CatalystType.PARTNERSHIP:
            return tickers[0]

        headline = signal.headline.lower()

        # Provider patterns - company after these phrases is likely the provider
        # "partners with X's [product]", "powered by X", "based on X", "using X's"
        provider_patterns = [
            r"partners?\s+with\s+(\w+)'s",      # "partners with Google's"
            r"powered\s+by\s+(\w+)",             # "powered by Google"
            r"based\s+on\s+(\w+)'s",             # "based on Google's"
            r"using\s+(\w+)'s",                  # "using Google's"
            r"selects?\s+(\w+)'s",               # "selects Google's"
            r"adopts?\s+(\w+)'s",                # "adopts Google's"
            r"to\s+use\s+(\w+)'s",               # "to use Google's"
            r"integrates?\s+(\w+)'s",            # "integrates Google's"
            r"will\s+leverage\s+(\w+)'s",        # "will leverage Google's"
        ]

        for pattern in provider_patterns:
            match = re.search(pattern, headline, re.IGNORECASE)
            if match:
                provider_name = match.group(1).upper()
                # Find matching ticker - flexible matching for abbreviations
                for ticker in tickers:
                    # Various matching strategies
                    t = ticker.upper()
                    p = provider_name.upper()
                    # Exact prefix match (Google -> GOOG, GOOGL)
                    if t.startswith(p[:3]) or p.startswith(t[:3]):
                        logger.info(f"   [IB] 🎯 Smart ticker: {ticker} (provider in partnership)")
                        return ticker
                    # Common abbreviation patterns (NVIDIA -> NVDA, MICROSOFT -> MSFT)
                    # Check if ticker letters appear in order in provider name
                    if len(t) <= 5:
                        idx = 0
                        for char in t:
                            pos = p.find(char, idx)
                            if pos == -1:
                                break
                            idx = pos + 1
                        else:
                            logger.info(f"   [IB] 🎯 Smart ticker: {ticker} (provider in partnership)")
                            return ticker

        # Fallback: prefer smaller market cap (bigger relative impact)
        # For now, just return first ticker
        return tickers[0]

    async def execute_signal(self, signal: StockSignal, news_time: float, execute: bool = True) -> bool:
        """Execute a stock signal via IB (or dry-run when execute=False)."""
        if not self._connected or not self.ib.isConnected():
            if not self.ensure_connected("execute_signal"):
                logger.warning("   [IB] Not connected - skipping execution")
                return False
        if not self._connected:
            return False

        direction = self.CATALYST_DIRECTION.get(signal.catalyst_type)
        if not direction:
            return False

        if signal.confidence < self.min_confidence:
            logger.info(f"   [IB] Confidence too low: {signal.confidence}%")
            return False

        ticker = self._select_best_ticker(signal)
        self.trade_count += 1
        t0 = time.time()

        # Get contract (with cache)
        try:
            if ticker in self._contract_cache:
                contract = self._contract_cache[ticker]
            else:
                contract = Stock(ticker, "SMART", "USD")
                qualified = await self.ib.qualifyContractsAsync(contract)
                if not qualified:
                    logger.warning(f"   [IB] Could not qualify {ticker}")
                    return False
                contract = qualified[0]
                self._contract_cache[ticker] = contract
            t_contract = (time.time() - t0) * 1000
        except Exception as e:
            if self._is_not_connected_error(e):
                self._mark_disconnected("contract qualification", e)
                logger.warning("   [IB] Not connected - skipping execution")
            else:
                logger.error(f"   [IB] Contract error: {e}")
            return False

        # Get price (snapshot) - use shorter timeout + fallback
        t1 = time.time()
        current_price, price_source = await self._get_current_price(contract)
        t_price = (time.time() - t1) * 1000

        if not current_price or current_price <= 0:
            logger.warning(
                f"   [IB] No valid price for {ticker}, skipping "
                f"(market data unavailable?)"
            )
            return False

        # Apply stock filter - reject illiquid/penny stocks
        filter_result = self._stock_filter.quick_check(contract, current_price)
        if not filter_result.passed:
            self.filtered_trades += 1
            logger.warning(
                f"   [IB] ⛔ {ticker} FILTERED OUT - {filter_result.reason}"
            )
            logger.info(
                f"   [IB] Exchange: {filter_result.exchange}, "
                f"Class: {filter_result.trading_class}, "
                f"Price: ${current_price:.2f}"
            )
            return False

        if self.bet_size_usd <= 0:
            logger.warning("   [IB] Bet size unavailable, skipping trade")
            return False

        quantity = max(1, int(self.bet_size_usd / current_price))
        total_latency = (time.time() - news_time) * 1000

        logger.info(f"   [IB] 🎯 {signal.catalyst_type.value}")
        logger.info(f"   [IB] {direction} {quantity} {ticker} @ ${current_price:.2f}")
        logger.info(
            f"   [IB] ⏱️  Contract: {t_contract:.0f}ms | "
            f"Price({price_source}): {t_price:.0f}ms | "
            f"Total: {total_latency:.0f}ms"
        )

        if not execute:
            logger.info("   [IB] 🧪 DRY RUN (no order placed)")
            return True

        # Execute order (both paper and live go to IB)
        try:
            # Check for extended hours - use limit orders to avoid wide spread fills
            is_extended, session = self._is_extended_hours()

            if session == "closed":
                logger.warning(f"   [IB] ❌ Market is CLOSED - skipping order")
                return False

            if is_extended:
                if not ALLOW_EXTENDED_HOURS_ORDERS:
                    logger.warning(f"   [IB] 🌙 Extended hours ({session}) - skipping order (disabled)")
                    return False
                # During extended hours, use limit order based on bid/ask
                # BUY: use ask price + small buffer (pay slightly above ask to ensure fill)
                # SELL: use bid price - small buffer (accept slightly below bid)
                bid, ask = await self._get_bid_ask(contract)
                limit_buffer_pct = 0.003  # 0.3% buffer

                if direction == "BUY":
                    if ask and self._valid_price(ask):
                        # Use ask price with small buffer above
                        limit_price = round(ask * (1 + limit_buffer_pct), 2)
                        price_source = f"ask=${ask:.2f}"
                    else:
                        # Fallback to current_price if no ask available
                        limit_price = round(current_price * (1 + 0.005), 2)
                        price_source = f"last=${current_price:.2f} (no ask)"
                else:  # SELL
                    if bid and self._valid_price(bid):
                        # Use bid price with small buffer below
                        limit_price = round(bid * (1 - limit_buffer_pct), 2)
                        price_source = f"bid=${bid:.2f}"
                    else:
                        # Fallback to current_price if no bid available
                        limit_price = round(current_price * (1 - 0.005), 2)
                        price_source = f"last=${current_price:.2f} (no bid)"

                order = LimitOrder(direction, quantity, limit_price)
                order.outsideRth = True  # Allow extended hours trading
                logger.info(f"   [IB] 🌙 Extended hours ({session}) - LIMIT @ ${limit_price:.2f} ({price_source})")
            else:
                order = MarketOrder(direction, quantity)

            order.tif = "DAY"
            trade = self.ib.placeOrder(contract, order)

            mode_str = "[PAPER]" if not self.live_mode else "[LIVE]"

            # Wait for fill with extended polling for pending orders
            # Initial wait
            initial_wait = 2.0 if not self.live_mode else 3.0
            await asyncio.sleep(initial_wait)

            # If not filled yet, poll a few more times
            max_polls = 5
            poll_interval = 1.0
            for poll in range(max_polls):
                status = trade.orderStatus.status
                filled_qty = trade.orderStatus.filled

                if status == 'Filled':
                    fill_price = trade.orderStatus.avgFillPrice
                    fill_qty = int(trade.orderStatus.filled)
                    logger.info(f"   [IB] ✅ {mode_str} FILLED {fill_qty} @ ${fill_price:.2f}")
                    self.successful_trades += 1
                    notify_buy(ticker, fill_qty, fill_price,
                               signal.catalyst_type.value, paper=not self.live_mode)
                    # Only add position when ACTUALLY filled
                    if self._position_manager:
                        self._position_manager.add_position(
                            ticker=ticker,
                            entry_price=fill_price,
                            quantity=fill_qty,
                            catalyst_type=signal.catalyst_type.value,
                            contract=contract,
                            entry_headline=signal.headline,
                            entry_url=signal.url,
                        )
                    return True

                elif status == 'PartiallyFilled':
                    # Handle partial fill - add what we got, cancel rest
                    fill_price = trade.orderStatus.avgFillPrice
                    fill_qty = int(trade.orderStatus.filled)
                    remaining = int(trade.orderStatus.remaining)
                    logger.warning(
                        f"   [IB] ⚠️ {mode_str} PARTIAL FILL: {fill_qty}/{quantity} @ ${fill_price:.2f} "
                        f"(remaining: {remaining})"
                    )
                    # Cancel the remaining order
                    try:
                        self.ib.cancelOrder(trade.order)
                        logger.info(f"   [IB] Cancelled remaining {remaining} shares")
                    except Exception as e:
                        logger.warning(f"   [IB] Cancel failed: {e}")

                    if fill_qty > 0:
                        self.successful_trades += 1
                        notify_buy(ticker, fill_qty, fill_price,
                                   signal.catalyst_type.value, paper=not self.live_mode)
                        # Add position only for filled quantity
                        if self._position_manager:
                            self._position_manager.add_position(
                                ticker=ticker,
                                entry_price=fill_price,
                                quantity=fill_qty,
                                catalyst_type=signal.catalyst_type.value,
                                contract=contract,
                                entry_headline=signal.headline,
                                entry_url=signal.url,
                            )
                        return True
                    return False

                elif status in ('Cancelled', 'ApiCancelled', 'Inactive'):
                    logger.warning(f"   [IB] ❌ Order {status}")
                    return False

                elif status in ('Submitted', 'PreSubmitted', 'PendingSubmit'):
                    if poll < max_polls - 1:
                        logger.debug(f"   [IB] Order pending, polling... ({poll+1}/{max_polls})")
                        await asyncio.sleep(poll_interval)
                    else:
                        # Timeout - order still pending, do NOT add as position
                        logger.warning(
                            f"   [IB] ⏳ {mode_str} Order still pending after {initial_wait + max_polls * poll_interval:.0f}s - "
                            f"NOT adding to position manager (will fill async or cancel)"
                        )
                        # Return True to indicate order was placed, but no position tracked
                        # The order may fill later - user should monitor IB
                        return True
                else:
                    logger.warning(f"   [IB] Unknown order status: {status}")
                    return False

            return False
        except Exception as e:
            logger.error(f"   [IB] Order error: {e}")
            return False


# =============================================================================
# IB NEWS TRADER
# =============================================================================

class IBNewsTrader:
    """
    IB News Trader - Routes Benzinga signals to Interactive Brokers.
    """

    def __init__(
        self,
        benzinga_key: str,
        ib_port: int = 7497,
        ib_client_id: Optional[int] = None,
        live_mode: bool = False,
        ib_min_confidence: int = 70,
        ib_bet_pct: float = 2.0,
    ):
        self.benzinga_key = benzinga_key
        self.live_mode = live_mode

        # Components
        self._benzinga: BenzingaClient = None
        self._signal_processor: StockSignalProcessor = None
        self._ib: IBComponent = None
        self._db = None
        self._news_repo: Optional[NewsRepository] = None
        self._signal_repo: Optional[SignalRepository] = None

        # IB config
        self.ib_port = ib_port
        self.ib_client_id = ib_client_id
        self.ib_min_confidence = ib_min_confidence
        self.ib_bet_pct = ib_bet_pct

        # Stats
        self.news_count = 0
        self.ib_signals = 0
        self.start_time = None

        # Control
        self._running = False

    async def start(self, connect_benzinga: bool = True):
        """Initialize all components."""
        logger.info("=" * 60)
        logger.info("🔥 IB NEWS TRADER")
        logger.info("=" * 60)
        logger.info(f"Mode: {'🔴 LIVE' if self.live_mode else '📝 PAPER'}")
        logger.info(f"Logs: {LOG_FILE}")
        logger.info("=" * 60)

        # Initialize database for news cache + signals
        db_path = os.getenv("DATABASE_PATH", "data/stocktrading.db")
        try:
            self._db = init_database(db_path)
            self._news_repo = NewsRepository(self._db)
            self._signal_repo = SignalRepository(self._db)
            logger.info(f"🗄️  DB ready: {db_path}")
        except Exception as e:
            logger.warning(f"🗄️  DB disabled: {e}")
            self._db = None
            self._news_repo = None
            self._signal_repo = None

        # Initialize IB
        logger.info("💰 Initializing Interactive Brokers...")
        self._ib = IBComponent(
            port=self.ib_port,
            client_id=self.ib_client_id,
            live_mode=self.live_mode,
            bet_size_pct=self.ib_bet_pct,
            min_confidence=self.ib_min_confidence,
        )
        if not self._ib.connect():
            logger.warning("   [IB] Not connected - stock trades will be skipped (signals still processed)")
            self._ib = None

        # Initialize signal processor for stock detection
        logger.info("📊 Initializing signal processor...")
        self._signal_processor = StockSignalProcessor()
        logger.info(f"   Loaded {len(self._signal_processor.detectors)} detectors")
        if self._signal_repo:
            try:
                recent_hashes = self._signal_repo.get_recent_hashes(hours=24)
                self._signal_processor.set_dedup_cache_from_db(recent_hashes)
                logger.info(f"   Loaded {len(recent_hashes)} recent signal hashes")
            except Exception as e:
                logger.warning(f"   [DB] Dedup cache load failed: {e}")

        # Initialize Benzinga (live stream only)
        self._benzinga = None
        if connect_benzinga:
            if not self.benzinga_key:
                raise RuntimeError("BENZINGA_API_KEY not set")
            self._benzinga = BenzingaClient(
                api_key=self.benzinga_key,
                use_websocket=True,
            )

        self.start_time = datetime.now()
        self._running = True

        # Start position monitoring for exit strategy
        if self._ib:
            await self._ib.start_position_monitoring()
            logger.info("📊 Position monitoring started (exit strategy active)")

        logger.info("✅ All components initialized")
        logger.info("")

    async def stop(self):
        """Cleanup."""
        if hasattr(self, '_stopped') and self._stopped:
            return  # Already stopped
        self._stopped = True
        self._running = False

        logger.info("🛑 Closing connections...")

        try:
            if self._benzinga:
                await asyncio.wait_for(self._benzinga.close(), timeout=3.0)
        except asyncio.TimeoutError:
            logger.warning("Benzinga close timed out")
        except Exception as e:
            logger.debug(f"Benzinga close error: {e}")

        try:
            if self._ib:
                # Stop position monitoring and force exit all positions
                await self._ib.stop_position_monitoring()
                self._ib.disconnect()
        except Exception as e:
            logger.debug(f"IB disconnect error: {e}")

        self._print_summary()

    def _print_summary(self):
        """Print session summary."""
        runtime = datetime.now() - self.start_time if self.start_time else None

        print("\n" + "=" * 60)
        print("📊 IB SESSION SUMMARY")
        print("=" * 60)

        if runtime:
            hours, remainder = divmod(runtime.total_seconds(), 3600)
            minutes, seconds = divmod(remainder, 60)
            print(f"Runtime:          {int(hours)}h {int(minutes)}m {int(seconds)}s")

        print(f"Mode:             {'🔴 LIVE' if self.live_mode else '📝 PAPER'}")
        print(f"News Processed:   {self.news_count}")

        if self._ib:
            print(f"\n📈 INTERACTIVE BROKERS:")
            print(f"   Signals:  {self.ib_signals}")
            print(f"   Trades:   {self._ib.trade_count}")
            print(f"   Success:  {self._ib.successful_trades}")
            print(f"   Filtered: {self._ib.filtered_trades}")
            if self._ib._position_manager:
                pm = self._ib._position_manager
                print(f"\n📊 EXIT STRATEGY:")
                print(f"   Total Exits:     {pm.total_exits}")
                print(f"   Profit Exits:    {pm.profit_exits}")
                print(f"   Breakeven Exits: {pm.breakeven_exits}")
                print(f"   Time Exits:      {pm.time_exits}")
                print(f"   Stop Loss:       {pm.loss_exits}")

        print("=" * 60)

    async def run(self):
        """Main trading loop."""
        await self.start()

        if not self._ib:
            logger.error("IB not connected!")
            return

        logger.info("📡 Connecting to Benzinga WebSocket...")

        try:
            async with self._benzinga:
                logger.info("✅ Connected! Waiting for news...")
                logger.info("Press Ctrl+C to stop\n")

                async for article in self._benzinga.stream_news():
                    if not self._running:
                        break

                    await self._process_article(article)

        except asyncio.CancelledError:
            logger.info("Shutting down...")
        except Exception as e:
            logger.error(f"Error in main loop: {e}")
        finally:
            await self.stop()

    async def _process_article(self, article, execute_trades: bool = True, save_to_db: bool = True) -> dict:
        """Process article and execute IB trades."""
        result = {"signal": False, "ib_executed": False}
        self.news_count += 1
        news_time = time.time()

        headline = article.title
        logger.info(f"📰 [{article.id}] {headline[:80]}...")
        if LOG_NEWS_SNIPPET:
            snippet = _extract_lead_sentences(
                getattr(article, "body", "") or "",
                max_sentences=NEWS_LOG_SENTENCES,
                max_chars=NEWS_LOG_MAX_CHARS,
            )
            if snippet:
                logger.info(f"   ↳ {snippet}")

        # Skip non-new / updated articles to avoid re-trading the same event.
        action = getattr(article, "action", None)
        if action is not None and str(getattr(action, "value", action)) != "Created":
            logger.info(f"↩️  Skipping non-created article action={action}")
            if save_to_db and self._news_repo:
                try:
                    self._news_repo.save_article(article, False)
                except Exception as e:
                    logger.warning(f"   [DB] News save failed: {e}")
            return result

        # Skip stale news (news trading = only actionable when fresh).
        if NEWS_MAX_AGE_SECONDS and NEWS_MAX_AGE_SECONDS > 0:
            event_time = _get_article_event_time(article)
            if event_time:
                try:
                    age_s = (datetime.now(timezone.utc) - event_time).total_seconds()
                    if age_s > NEWS_MAX_AGE_SECONDS:
                        logger.info(f"🕰️  Skipping stale news ({age_s:.0f}s old): {headline[:80]}")
                        if save_to_db and self._news_repo:
                            try:
                                self._news_repo.save_article(article, False)
                            except Exception as e:
                                logger.warning(f"   [DB] News save failed: {e}")
                        return result
                except Exception:
                    pass

        # Press Releases are extremely noisy; require an explicit market ticker hint
        # (exchange tag, $TICKER, or Benzinga quote link) to avoid trading acronyms like (DMO), MD, etc.
        if _is_press_release(article) and not _has_explicit_ticker_hint(headline, getattr(article, "body", "") or ""):
            logger.info(f"🧹 Skipping PR without explicit ticker: {headline[:80]}")
            if save_to_db and self._news_repo:
                try:
                    self._news_repo.save_article(article, False)
                except Exception as e:
                    logger.warning(f"   [DB] News save failed: {e}")
            return result

        signal = None

        # Process for IB stock signals
        if self._signal_processor:
            try:
                signal = self._signal_processor.process_news(
                    headline=headline,
                    body=article.body or "",
                    url=article.url,
                    tickers=article.tickers,
                    source="benzinga",
                    timestamp=_get_article_event_time(article),
                    article_id=str(getattr(article, "id", "")) or None,
                )

                if signal:
                    self.ib_signals += 1
                    result["signal"] = True
                    if save_to_db and self._signal_repo:
                        try:
                            self._signal_repo.save_signal(signal)
                        except Exception as e:
                            logger.warning(f"   [DB] Signal save failed: {e}")
                    if self._ib:
                        ib_executed = await self._ib.execute_signal(signal, news_time, execute=execute_trades)
                        if ib_executed:
                            result["ib_executed"] = True
                    else:
                        logger.warning("   [IB] Not connected - skipping execution")

            except Exception as e:
                logger.error(f"   [IB] Signal processing error: {e}")

        if save_to_db and self._news_repo:
            try:
                self._news_repo.save_article(article, signal is not None)
            except Exception as e:
                logger.warning(f"   [DB] News save failed: {e}")

        return result

    async def replay_from_db(
        self,
        hours: int = 24,
        limit: int = 200,
        ticker: Optional[str] = None,
        only_signal_generated: bool = False,
        execute_trades: bool = False,
        sleep_s: float = 0.0,
    ) -> None:
        """Replay stored Benzinga articles from `news_cache` for testing."""
        await self.start(connect_benzinga=False)

        if not self._news_repo:
            logger.error("🗄️  DB not available; cannot replay")
            await self.stop()
            return

        articles = self._news_repo.get_articles_for_replay(
            hours=hours,
            limit=limit,
            ticker=ticker,
            only_signal_generated=only_signal_generated,
            order="asc",
        )

        logger.info(
            f"🔁 Replaying {len(articles)} DB articles "
            f"(hours={hours}, limit={limit}, ticker={ticker or 'ALL'}, "
            f"execute={'YES' if execute_trades else 'NO'})"
        )

        ib_hits = 0
        signals = 0

        try:
            for article in articles:
                if not self._running:
                    break
                res = await self._process_article(
                    article,
                    execute_trades=execute_trades,
                    save_to_db=False,
                )
                signals += 1 if res.get("signal") else 0
                ib_hits += 1 if res.get("ib_executed") else 0

                if sleep_s and sleep_s > 0:
                    await asyncio.sleep(sleep_s)
        finally:
            logger.info(
                f"🔁 Replay done | processed={len(articles)} "
                f"| signals={signals} | IB_hits={ib_hits}"
            )
            await self.stop()


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="IB News Trader - Benzinga to Interactive Brokers",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 run_unified_trader.py              # Paper mode
  python3 run_unified_trader.py --live       # Live trading

Catalysts:
  FDA approvals, M&A, Earnings beats, Major contracts, etc.
        """
    )

    parser.add_argument('--live', action='store_true', help='Enable live trading')
    parser.add_argument('--ib-port', type=int, default=7497, help='IB port (default: 7497)')
    parser.add_argument('--ib-client-id', type=int, default=None, help='IB clientId override (default: auto)')
    parser.add_argument('--ib-confidence', type=int, default=70, help='IB min confidence')
    parser.add_argument('--ib-bet-pct', type=float, default=2.0, help='IB bet %% of portfolio')
    parser.add_argument('--replay-db', action='store_true', help='Replay cached Benzinga news from DB (no live WebSocket)')
    parser.add_argument('--replay-hours', type=int, default=24, help='DB replay lookback window in hours')
    parser.add_argument('--replay-limit', type=int, default=200, help='Max DB articles to replay')
    parser.add_argument('--replay-ticker', type=str, default=None, help='Only replay articles containing this ticker')
    parser.add_argument('--replay-only-signal-generated', action='store_true', help='Only replay articles previously marked signal_generated=1')
    parser.add_argument('--replay-execute', action='store_true', help='Actually place paper/live orders during replay (default: dry-run)')
    parser.add_argument('--replay-sleep', type=float, default=0.0, help='Seconds to sleep between replayed articles')

    args = parser.parse_args()

    # Get API key
    # Prefer Press Releases key if configured, otherwise fall back to BENZINGA_API_KEY.
    benzinga_key = os.getenv('BENZINGA_PRESS_RELEASES_KEY') or os.getenv('BENZINGA_API_KEY') or None
    if not args.replay_db and not benzinga_key:
        print("❌ BENZINGA_API_KEY not set!")
        sys.exit(1)

    # Live warning
    if args.live:
        print("\n" + "!" * 60)
        print("⚠️  WARNING: LIVE TRADING MODE")
        print("   This will use REAL MONEY on Interactive Brokers!")
        print("!" * 60)
        response = input("\nType 'yes' to confirm: ")
        if response.lower() != 'yes':
            print("Cancelled.")
            sys.exit(0)

    # Create trader
    trader = IBNewsTrader(
        benzinga_key=benzinga_key,
        ib_port=args.ib_port,
        ib_client_id=args.ib_client_id,
        live_mode=args.live,
        ib_min_confidence=args.ib_confidence,
        ib_bet_pct=args.ib_bet_pct,
    )

    # Graceful shutdown handling
    shutdown_event = asyncio.Event()
    shutdown_count = [0]  # Track Ctrl+C presses

    async def run_with_shutdown():
        """Run trader with proper shutdown handling."""
        loop = asyncio.get_event_loop()
        main_task = asyncio.current_task()

        def shutdown_handler(signum, frame):
            shutdown_count[0] += 1
            if shutdown_count[0] == 1:
                print("\n\n⏳ Shutting down gracefully...")
                trader._running = False
                # Schedule task cancellation
                loop.call_soon_threadsafe(lambda: main_task.cancel())
            elif shutdown_count[0] >= 2:
                print("\n💀 Force exit!")
                os._exit(1)

        signal.signal(signal.SIGINT, shutdown_handler)
        signal.signal(signal.SIGTERM, shutdown_handler)

        try:
            if args.replay_db:
                await trader.replay_from_db(
                    hours=args.replay_hours,
                    limit=args.replay_limit,
                    ticker=args.replay_ticker,
                    only_signal_generated=args.replay_only_signal_generated,
                    execute_trades=args.replay_execute,
                    sleep_s=args.replay_sleep,
                )
            else:
                await trader.run()
        except asyncio.CancelledError:
            logger.info("Task cancelled, cleaning up...")
            await trader.stop()

    # Run
    try:
        asyncio.run(run_with_shutdown())
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
