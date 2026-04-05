#!/usr/bin/env python3
"""
Interactive Brokers News Trader - Standalone Script (v2)

Uses ib_insync for cleaner IB API interaction.
Connects Benzinga news stream to Interactive Brokers for stock trading.

Usage:
    # Paper trading (default, safe)
    python3 run_ib_trader.py

    # With confidence threshold
    python3 run_ib_trader.py --min-confidence 75

    # Watch specific catalyst types
    python3 run_ib_trader.py --catalysts FDA_APPROVAL,EARNINGS_BEAT,MA_TARGET

    # Live trading (real money!)
    python3 run_ib_trader.py --live --port 7496

    # Using IB Gateway instead of TWS
    python3 run_ib_trader.py --port 4002  # Gateway paper

Architecture:
    Benzinga WebSocket → Signal Processor → Catalyst Detection → IB Order Execution

Supported Catalysts:
    - MA_TARGET: Company being acquired (BUY target)
    - EARNINGS_BEAT: Earnings beat >10% (BUY)
    - FDA_APPROVAL: FDA approval/positive trial (BUY)
    - MAJOR_CONTRACT: Major contract >5% revenue (BUY)
    - FUNDING_RAISE: Series A/B/C, major investment (BUY)
    - ANALYST_UPGRADE: Analyst upgrade/PT raise (BUY)
    - INDEX_ADDITION: Added to S&P/Russell (BUY)
    - BUYBACK: Share repurchase (BUY)

Requirements:
    - IB TWS or IB Gateway running
    - pip install ib_insync

TWS Settings (CRITICAL):
    File → Global Configuration → API → Settings
    ✅ Enable ActiveX and Socket Clients
    ❌ Read-Only API (must be UNCHECKED for trading)

Ports:
    TWS:        7496 (live), 7497 (paper)
    IB Gateway: 4001 (live), 4002 (paper)
"""

import asyncio
import argparse
import logging
from logging.handlers import RotatingFileHandler
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict
from dataclasses import dataclass

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv()

# Fix nested event loop issue
import nest_asyncio
nest_asyncio.apply()

# ib_insync - much cleaner than raw ibapi
from ib_insync import IB, Stock, MarketOrder, LimitOrder, util

# Treat IB preset notice 10349 as warning (ib_insync otherwise marks trade Cancelled locally).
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
from src.core.enums import CatalystType, CATALYST_PRIORITY
from src.core.models import StockSignal


def setup_logging():
    """Setup dual logging: INFO to console, DEBUG to file."""
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    log_file = log_dir / "ib_trader.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)

    # Console: INFO only
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_format = logging.Formatter(
        '%(asctime)s | %(levelname)s | %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(console_format)

    # File: DEBUG (10MB rotate, 5 backups)
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=10*1024*1024,
        backupCount=5,
        encoding='utf-8'
    )
    file_handler.setLevel(logging.DEBUG)
    file_format = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(file_format)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    # Reduce ib_insync noise
    logging.getLogger('ib_insync').setLevel(logging.WARNING)

    return log_file


LOG_FILE = setup_logging()
logger = logging.getLogger(__name__)


@dataclass
class TradeResult:
    """Result of a trade execution."""
    success: bool
    order_id: int = 0
    symbol: str = ""
    action: str = ""
    quantity: int = 0
    avg_price: float = 0.0
    error: Optional[str] = None
    latency_ms: float = 0.0


class IBTrader:
    """
    Interactive Brokers trading interface using ib_insync.

    Much cleaner than raw ibapi.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 7497,
        client_id: int = 1,
        use_delayed_data: bool = True,
        readonly: bool = False
    ):
        self.host = host
        self.port = port
        self.client_id = client_id
        self.use_delayed_data = use_delayed_data
        self.readonly = readonly

        self.ib = IB()
        self._connected = False
        self._reconnect_attempts = 0
        self._max_reconnect_attempts = 5

    def connect(self) -> bool:
        """Connect to IB TWS/Gateway."""
        logger.info(f"   Connecting to IB at {self.host}:{self.port}...")

        try:
            self.ib.connect(
                self.host,
                self.port,
                clientId=self.client_id,
                readonly=self.readonly,
                timeout=20
            )

            self._connected = True
            self._reconnect_attempts = 0

            # Set market data type
            if self.use_delayed_data:
                # 3 = delayed, 4 = delayed-frozen
                self.ib.reqMarketDataType(3)
                logger.info("   📊 Using DELAYED market data (no subscription)")
            else:
                # 1 = live
                self.ib.reqMarketDataType(1)
                logger.info("   📊 Using LIVE market data")

            # Get account info
            accounts = self.ib.managedAccounts()
            logger.info(f"   ✅ Connected! Account(s): {', '.join(accounts)}")

            return True

        except Exception as e:
            logger.error(f"   ❌ Connection failed: {e}")
            self._connected = False
            return False

    def reconnect(self) -> bool:
        """Attempt to reconnect."""
        if self._reconnect_attempts >= self._max_reconnect_attempts:
            logger.error("Max reconnect attempts reached")
            return False

        self._reconnect_attempts += 1
        logger.warning(f"Reconnecting... (attempt {self._reconnect_attempts})")

        try:
            self.disconnect()
            time.sleep(2)
            return self.connect()
        except Exception as e:
            logger.error(f"Reconnect failed: {e}")
            return False

    def disconnect(self):
        """Disconnect from IB."""
        if self.ib.isConnected():
            self.ib.disconnect()
        self._connected = False

    def is_connected(self) -> bool:
        """Check if connected."""
        return self.ib.isConnected()

    def get_balance(self) -> float:
        """Get available cash balance."""
        try:
            account_values = self.ib.accountSummary()
            for av in account_values:
                if av.tag == 'TotalCashValue' and av.currency == 'USD':
                    return float(av.value)
            return 0.0
        except Exception as e:
            logger.error(f"Failed to get balance: {e}")
            return 0.0

    def get_stock_contract(self, symbol: str) -> Optional[Stock]:
        """
        Create and qualify a stock contract.

        qualifyContracts is CRITICAL - it resolves ambiguous symbols.
        """
        try:
            contract = Stock(symbol, "SMART", "USD")
            qualified = self.ib.qualifyContracts(contract)

            if qualified:
                logger.debug(f"Qualified contract: {qualified[0]}")
                return qualified[0]
            else:
                logger.warning(f"Could not qualify contract for {symbol}")
                return None

        except Exception as e:
            logger.error(f"Contract qualification failed for {symbol}: {e}")
            return None

    def get_price(self, contract: Stock, timeout: float = 5.0) -> Optional[float]:
        """
        Get current price for a contract.

        Uses streaming data, waits for valid price.
        """
        try:
            ticker = self.ib.reqMktData(contract, '', False, False)

            # Wait for data
            start = time.time()
            while time.time() - start < timeout:
                self.ib.sleep(0.1)

                # Check for valid price
                if ticker.last and ticker.last > 0:
                    self.ib.cancelMktData(contract)
                    return ticker.last
                elif ticker.close and ticker.close > 0:
                    self.ib.cancelMktData(contract)
                    return ticker.close
                elif ticker.bid and ticker.bid > 0:
                    self.ib.cancelMktData(contract)
                    return ticker.bid

            self.ib.cancelMktData(contract)
            logger.warning(f"No price data received for {contract.symbol}")
            return None

        except Exception as e:
            logger.error(f"Failed to get price: {e}")
            return None

    def place_market_order(
        self,
        contract: Stock,
        action: str,
        quantity: int,
        timeout: float = 30.0
    ) -> TradeResult:
        """
        Place a market order.

        Args:
            contract: Qualified stock contract
            action: "BUY" or "SELL"
            quantity: Number of shares
            timeout: Max wait time for fill

        Returns:
            TradeResult with execution details
        """
        start_time = time.time()

        logger.info(f"   📤 Placing MKT {action} {quantity} {contract.symbol}")

        try:
            order = MarketOrder(action, quantity)
            order.tif = "DAY"
            trade = self.ib.placeOrder(contract, order)

            # Wait for fill
            while not trade.isDone() and time.time() - start_time < timeout:
                self.ib.sleep(0.1)

            latency = (time.time() - start_time) * 1000

            if trade.orderStatus.status == 'Filled':
                return TradeResult(
                    success=True,
                    order_id=trade.order.orderId,
                    symbol=contract.symbol,
                    action=action,
                    quantity=int(trade.orderStatus.filled),
                    avg_price=trade.orderStatus.avgFillPrice,
                    latency_ms=latency
                )
            else:
                return TradeResult(
                    success=False,
                    order_id=trade.order.orderId,
                    symbol=contract.symbol,
                    action=action,
                    error=f"Order status: {trade.orderStatus.status}",
                    latency_ms=latency
                )

        except Exception as e:
            return TradeResult(
                success=False,
                symbol=contract.symbol,
                action=action,
                error=str(e),
                latency_ms=(time.time() - start_time) * 1000
            )

    def place_limit_order(
        self,
        contract: Stock,
        action: str,
        quantity: int,
        limit_price: float,
        timeout: float = 30.0
    ) -> TradeResult:
        """Place a limit order."""
        start_time = time.time()

        logger.info(f"   📤 Placing LMT {action} {quantity} {contract.symbol} @ ${limit_price:.2f}")

        try:
            order = LimitOrder(action, quantity, limit_price)
            order.tif = "DAY"
            trade = self.ib.placeOrder(contract, order)

            # Wait for fill (or partial)
            while not trade.isDone() and time.time() - start_time < timeout:
                self.ib.sleep(0.1)

            latency = (time.time() - start_time) * 1000

            return TradeResult(
                success=trade.orderStatus.status in ['Filled', 'Submitted', 'PreSubmitted'],
                order_id=trade.order.orderId,
                symbol=contract.symbol,
                action=action,
                quantity=int(trade.orderStatus.filled),
                avg_price=trade.orderStatus.avgFillPrice,
                latency_ms=latency
            )

        except Exception as e:
            return TradeResult(
                success=False,
                symbol=contract.symbol,
                action=action,
                error=str(e),
                latency_ms=(time.time() - start_time) * 1000
            )

    def cancel_all_orders(self):
        """Cancel all open orders - emergency stop."""
        try:
            self.ib.reqGlobalCancel()
            logger.warning("🛑 All orders cancelled!")
        except Exception as e:
            logger.error(f"Failed to cancel orders: {e}")


class IBNewsTrader:
    """
    Main trader: connects Benzinga news to IB trading.

    Flow:
    1. Receive news from Benzinga WebSocket
    2. Run through signal processor (detectors, filters)
    3. If signal detected, execute trade via IB
    """

    # Catalyst → Trade direction mapping
    CATALYST_DIRECTION = {
        CatalystType.MA_TARGET: "BUY",       # Target gets acquired at premium
        CatalystType.EARNINGS_BEAT: "BUY",   # Beat = stock goes up
        CatalystType.FDA_APPROVAL: "BUY",    # Approval = biotech moons
        CatalystType.MAJOR_CONTRACT: "BUY",  # Big contract = growth
        CatalystType.FUNDING_RAISE: "BUY",   # Series A/B/C, investment = growth
        CatalystType.ANALYST_UPGRADE: "BUY", # Upgrade = bullish
        CatalystType.INDEX_ADDITION: "BUY",  # Index funds must buy
        CatalystType.BUYBACK: "BUY",         # Company buying = bullish
        CatalystType.ACTIVIST_13D: "BUY",    # Activist usually bullish
        CatalystType.DIVIDEND: "BUY",        # Dividend increase = bullish
        CatalystType.PARTNERSHIP: "BUY",     # Partnership = growth
        CatalystType.MA_ACQUIRER: None,      # Skip - acquirer often drops
    }

    def __init__(
        self,
        benzinga_key: str,
        ib_host: str = "127.0.0.1",
        ib_port: int = 7497,  # 7497=paper TWS, 7496=live TWS, 4002=paper GW, 4001=live GW
        min_confidence: int = 70,
        bet_size_pct: float = 2.0,  # % of portfolio per trade
        max_position_usd: float = 5000.0,
        catalysts: Optional[List[str]] = None,
        live_mode: bool = False,
        use_delayed_data: bool = True,
        order_type: str = "MKT",  # MKT or LMT
    ):
        self.benzinga_key = benzinga_key
        self.ib_host = ib_host
        self.ib_port = ib_port
        self.min_confidence = min_confidence
        self.bet_size_pct = bet_size_pct
        self.max_position_usd = max_position_usd
        self.live_mode = live_mode
        self.use_delayed_data = use_delayed_data
        self.order_type = order_type

        # Parse allowed catalysts
        self.allowed_catalysts = None
        if catalysts:
            self.allowed_catalysts = set()
            for c in catalysts:
                try:
                    self.allowed_catalysts.add(CatalystType(c))
                except ValueError:
                    logger.warning(f"Unknown catalyst: {c}")

        # Components
        self._benzinga: BenzingaClient = None
        self._processor: StockSignalProcessor = None
        self._ib: IBTrader = None

        # State
        self.current_balance = 0.0
        self.bet_size_usd = 0.0

        # Stats
        self.news_count = 0
        self.signal_count = 0
        self.trade_count = 0
        self.successful_trades = 0
        self.failed_trades = 0
        self.start_time = None
        self.latencies: List[Dict] = []

        # Control
        self._running = False

    async def start(self):
        """Initialize all components."""
        logger.info("=" * 60)
        logger.info("🏦 INTERACTIVE BROKERS NEWS TRADER v2")
        logger.info("=" * 60)
        logger.info(f"Mode: {'🔴 LIVE TRADING' if self.live_mode else '📝 PAPER TRADING'}")
        logger.info(f"IB Endpoint: {self.ib_host}:{self.ib_port}")
        logger.info(f"Order Type: {self.order_type}")
        logger.info(f"Market Data: {'DELAYED' if self.use_delayed_data else 'LIVE'}")
        logger.info(f"Min Confidence: {self.min_confidence}%")
        logger.info(f"Bet Size: {self.bet_size_pct}% of portfolio")
        logger.info(f"Max Position: ${self.max_position_usd:.0f}")
        if self.allowed_catalysts:
            logger.info(f"Catalysts: {', '.join(c.value for c in self.allowed_catalysts)}")
        logger.info(f"Logs: {LOG_FILE}")
        logger.info("=" * 60)

        # Connect to IB
        logger.info("💰 Connecting to Interactive Brokers...")
        self._ib = IBTrader(
            host=self.ib_host,
            port=self.ib_port,
            client_id=1,
            use_delayed_data=self.use_delayed_data,
            readonly=not self.live_mode  # Read-only if not live
        )

        if not self._ib.connect():
            raise RuntimeError(
                "Failed to connect to IB.\n"
                "Check:\n"
                "  1. TWS/IB Gateway is running\n"
                "  2. API is enabled (File → Global Configuration → API → Settings)\n"
                "  3. 'Enable ActiveX and Socket Clients' is checked\n"
                "  4. Port matches (TWS: 7496/7497, Gateway: 4001/4002)\n"
                "  5. 'Read-Only API' is UNCHECKED for trading"
            )

        # Get balance
        await self._refresh_balance()

        # Initialize signal processor
        logger.info("📊 Initializing signal processor...")
        self._processor = StockSignalProcessor()
        logger.info(f"   Loaded {len(self._processor.detectors)} detectors")

        # Initialize Benzinga
        self._benzinga = BenzingaClient(
            api_key=self.benzinga_key,
            use_websocket=True,
        )

        self.start_time = datetime.now()
        self._running = True

        logger.info("✅ All components initialized")
        logger.info("")

    async def _refresh_balance(self):
        """Refresh account balance from IB."""
        self.current_balance = self._ib.get_balance()
        self.bet_size_usd = min(
            self.current_balance * (self.bet_size_pct / 100),
            self.max_position_usd
        )

        logger.info(f"   💰 Balance: ${self.current_balance:,.2f}")
        logger.info(f"   📊 Bet Size: ${self.bet_size_usd:.2f} ({self.bet_size_pct}%)")

    async def stop(self):
        """Cleanup and show stats."""
        self._running = False

        if self._benzinga:
            await self._benzinga.close()

        if self._ib:
            self._ib.disconnect()

        self._print_summary()

    def _print_summary(self):
        """Print trading session summary."""
        runtime = datetime.now() - self.start_time if self.start_time else None

        print("\n" + "=" * 60)
        print("📊 SESSION SUMMARY")
        print("=" * 60)

        if runtime:
            hours, remainder = divmod(runtime.total_seconds(), 3600)
            minutes, seconds = divmod(remainder, 60)
            print(f"Runtime:          {int(hours)}h {int(minutes)}m {int(seconds)}s")

        print(f"Mode:             {'🔴 LIVE' if self.live_mode else '📝 PAPER'}")
        print(f"News Processed:   {self.news_count}")
        print(f"Signals Found:    {self.signal_count}")
        print(f"Trades Attempted: {self.trade_count}")
        print(f"Trades Succeeded: {self.successful_trades}")
        print(f"Trades Failed:    {self.failed_trades}")
        print(f"Final Balance:    ${self.current_balance:,.2f}")

        # Latency stats
        if self.latencies:
            total_latencies = [l['total_latency_ms'] for l in self.latencies]
            avg = sum(total_latencies) / len(total_latencies)
            print(f"\n⏱️  LATENCY STATS:")
            print(f"   Average: {avg:.0f}ms")
            print(f"   Min:     {min(total_latencies):.0f}ms")
            print(f"   Max:     {max(total_latencies):.0f}ms")

        print("=" * 60)

    async def run(self):
        """Main trading loop."""
        await self.start()

        logger.info("📡 Connecting to Benzinga WebSocket...")

        try:
            async with self._benzinga:
                logger.info("✅ Connected! Waiting for news...")
                logger.info("Press Ctrl+C to stop\n")

                async for article in self._benzinga.stream_news():
                    if not self._running:
                        break

                    # Check IB connection health
                    if not self._ib.is_connected():
                        logger.warning("IB connection lost, reconnecting...")
                        if not self._ib.reconnect():
                            logger.error("Failed to reconnect to IB")
                            break

                    await self._process_article(article)

        except asyncio.CancelledError:
            logger.info("Shutting down...")
        except Exception as e:
            logger.error(f"Error in main loop: {e}")
        finally:
            await self.stop()

    async def _process_article(self, article):
        """Process a news article for trading signals."""
        self.news_count += 1
        news_received_time = time.time()

        headline = article.title
        body = article.body or ""
        url = article.url

        # Log received news
        logger.info(f"📰 [{article.id}] {headline[:80]}...")

        # Run through signal processor
        try:
            signal = self._processor.process_news(
                headline=headline,
                body=body,
                url=url,
                tickers=getattr(article, "tickers", None),
                source="benzinga",
                timestamp=getattr(article, "created", None),
                article_id=str(getattr(article, "id", "")) or None,
            )

            if signal is None:
                return

            self.signal_count += 1

            # Check catalyst filter
            if self.allowed_catalysts:
                if signal.catalyst_type not in self.allowed_catalysts:
                    logger.debug(f"   Catalyst {signal.catalyst_type.value} not in allowed list")
                    return

            # Check confidence
            if signal.confidence < self.min_confidence:
                logger.info(f"   ⚠️ Confidence too low: {signal.confidence}% < {self.min_confidence}%")
                return

            # Get trade direction
            direction = self.CATALYST_DIRECTION.get(signal.catalyst_type)
            if direction is None:
                logger.info(f"   ⚠️ No trade direction for {signal.catalyst_type.value}")
                return

            logger.info(f"🎯 SIGNAL DETECTED!")
            logger.info(f"   Type: {signal.catalyst_type.value}")
            logger.info(f"   Tickers: {', '.join(signal.tickers)}")
            logger.info(f"   Confidence: {signal.confidence}%")
            logger.info(f"   Direction: {direction}")

            # Execute trade for first ticker
            ticker = signal.tickers[0]
            await self._execute_trade(
                ticker=ticker,
                direction=direction,
                signal=signal,
                news_received_time=news_received_time
            )

        except Exception as e:
            logger.error(f"   Error processing: {e}")
            logger.debug(f"   Exception details:", exc_info=True)

    async def _execute_trade(
        self,
        ticker: str,
        direction: str,
        signal: StockSignal,
        news_received_time: float
    ):
        """Execute a trade via IB."""
        self.trade_count += 1
        trade_start = time.time()

        # Get qualified contract
        contract = self._ib.get_stock_contract(ticker)
        if contract is None:
            logger.error(f"   ❌ Could not qualify contract for {ticker}")
            self.failed_trades += 1
            return

        # Get current price
        current_price = self._ib.get_price(contract)
        if current_price is None:
            logger.warning(f"   ⚠️ No price for {ticker}, using estimate")
            current_price = 100.0  # Fallback estimate

        # Calculate position size
        quantity = max(1, int(self.bet_size_usd / current_price))

        logger.info(f"   💵 Price: ${current_price:.2f}")
        logger.info(f"   📊 Quantity: {quantity} shares (${quantity * current_price:.2f})")

        if not self.live_mode:
            # Paper mode - just log
            trade_end = time.time()
            total_latency = trade_end - news_received_time

            logger.info(f"   📝 [PAPER] Would {direction} {quantity} {ticker} @ ~${current_price:.2f}")
            logger.info(f"   ⏱️  Latency: {total_latency*1000:.0f}ms")

            self.successful_trades += 1
            self.latencies.append({
                'timestamp': datetime.now().isoformat(),
                'ticker': ticker,
                'direction': direction,
                'catalyst': signal.catalyst_type.value,
                'confidence': signal.confidence,
                'price': current_price,
                'quantity': quantity,
                'total_latency_ms': total_latency * 1000,
                'paper': True
            })
            return

        # Live mode - execute via IB
        if self.order_type == "MKT":
            result = self._ib.place_market_order(contract, direction, quantity)
        else:
            # Limit order at current price (aggressive)
            result = self._ib.place_limit_order(contract, direction, quantity, current_price)

        trade_end = time.time()
        total_latency = trade_end - news_received_time

        if result.success:
            logger.info(f"   ✅ ORDER FILLED!")
            logger.info(f"   Order ID: {result.order_id}")
            logger.info(f"   Filled: {result.quantity} @ ${result.avg_price:.2f}")
            logger.info(f"   ⏱️  Latency: {total_latency*1000:.0f}ms")

            self.successful_trades += 1

            # Refresh balance
            await self._refresh_balance()
        else:
            logger.error(f"   ❌ Order failed: {result.error}")
            self.failed_trades += 1

        self.latencies.append({
            'timestamp': datetime.now().isoformat(),
            'ticker': ticker,
            'direction': direction,
            'catalyst': signal.catalyst_type.value,
            'confidence': signal.confidence,
            'order_id': result.order_id,
            'filled_qty': result.quantity,
            'avg_price': result.avg_price,
            'total_latency_ms': total_latency * 1000,
            'success': result.success,
            'error': result.error
        })


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="IB News Trader v2 - Trade stocks based on Benzinga news signals",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 run_ib_trader.py                          # Paper trading (TWS)
  python3 run_ib_trader.py --min-confidence 80
  python3 run_ib_trader.py --catalysts FDA_APPROVAL,EARNINGS_BEAT,FUNDING_RAISE
  python3 run_ib_trader.py --port 4002              # Paper (IB Gateway)
  python3 run_ib_trader.py --live --port 7496       # REAL MONEY! (TWS)
  python3 run_ib_trader.py --live --port 4001       # REAL MONEY! (Gateway)

Ports:
  TWS:        7497 (paper), 7496 (live)
  IB Gateway: 4002 (paper), 4001 (live)

TWS Settings (CRITICAL - without these, trading won't work):
  File → Global Configuration → API → Settings
  ✅ Enable ActiveX and Socket Clients
  ❌ Read-Only API (must be UNCHECKED)

Supported Catalysts:
  MA_TARGET, EARNINGS_BEAT, FDA_APPROVAL, MAJOR_CONTRACT,
  FUNDING_RAISE, ANALYST_UPGRADE, INDEX_ADDITION, BUYBACK,
  ACTIVIST_13D, DIVIDEND, PARTNERSHIP

Logs: logs/ib_trader.log
        """
    )

    parser.add_argument(
        '--live', action='store_true',
        help='Enable live trading (REAL MONEY!)'
    )

    parser.add_argument(
        '--port', '-p', type=int, default=7497,
        help='IB TWS/Gateway port (default: 7497 = TWS paper)'
    )

    parser.add_argument(
        '--host', type=str, default='127.0.0.1',
        help='IB TWS/Gateway host (default: 127.0.0.1)'
    )

    parser.add_argument(
        '--min-confidence', '-c', type=int, default=70,
        help='Minimum signal confidence (default: 70)'
    )

    parser.add_argument(
        '--bet-pct', '-b', type=float, default=2.0,
        help='Bet size as %% of portfolio (default: 2%%)'
    )

    parser.add_argument(
        '--max-position', type=float, default=5000.0,
        help='Maximum position size in USD (default: $5000)'
    )

    parser.add_argument(
        '--catalysts', type=str, default=None,
        help='Comma-separated catalyst types to trade (default: all)'
    )

    parser.add_argument(
        '--order-type', type=str, choices=['MKT', 'LMT'], default='MKT',
        help='Order type: MKT (market) or LMT (limit at current price)'
    )

    parser.add_argument(
        '--delayed-data', action='store_true', default=True,
        help='Use delayed market data (no subscription needed)'
    )

    parser.add_argument(
        '--live-data', action='store_true',
        help='Use live market data (requires subscription)'
    )

    args = parser.parse_args()

    # Get Benzinga key
    benzinga_key = os.getenv('BENZINGA_API_KEY')
    if not benzinga_key:
        print("❌ BENZINGA_API_KEY not set in environment!")
        print("   Add to .env file: BENZINGA_API_KEY=your_key")
        sys.exit(1)

    # Parse catalysts
    catalysts = None
    if args.catalysts:
        catalysts = [c.strip().upper() for c in args.catalysts.split(',')]

    # Determine data type
    use_delayed = not args.live_data

    # Live mode warning
    if args.live:
        print("\n" + "!" * 60)
        print("⚠️  WARNING: LIVE TRADING MODE")
        print("   This will use REAL MONEY!")
        print("   Make sure:")
        print("     - TWS/Gateway is connected to your LIVE account")
        print("     - You have sufficient funds")
        print("     - Trading permissions are enabled")
        print("!" * 60)
        response = input("\nType 'yes' to confirm: ")
        if response.lower() != 'yes':
            print("Cancelled.")
            sys.exit(0)

    # Create trader
    trader = IBNewsTrader(
        benzinga_key=benzinga_key,
        ib_host=args.host,
        ib_port=args.port,
        min_confidence=args.min_confidence,
        bet_size_pct=args.bet_pct,
        max_position_usd=args.max_position,
        catalysts=catalysts,
        live_mode=args.live,
        use_delayed_data=use_delayed,
        order_type=args.order_type,
    )

    # Setup signal handlers
    def shutdown(signum, frame):
        print("\n\nReceived shutdown signal...")
        trader._running = False

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    # Run
    try:
        asyncio.run(trader.run())
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
