#!/usr/bin/env python3
"""
Polymarket News Trader - Standalone Script

Connects Benzinga news stream to Polymarket trading.

Usage:
    # Paper trading (default, safe)
    python3 run_polymarket_trader.py

    # With confidence threshold
    python3 run_polymarket_trader.py --min-confidence 70

    # Watch specific tickers only
    python3 run_polymarket_trader.py --tickers NVDA,AAPL,TSLA

    # Live trading (real money!) - 10% of balance per trade
    python3 run_polymarket_trader.py --live

    # Live trading with custom bet size (5% of balance)
    python3 run_polymarket_trader.py --live --bet-pct 5

Architecture:
    Benzinga WebSocket → News Parser → Polymarket Matcher → Paper/Live Executor

Latency Tracking:
    - Match latency: news received → market matched
    - Execution latency: order creation → order placed
    - Total latency: news received → order placed
"""

import asyncio
import argparse
import logging
from logging.handlers import RotatingFileHandler
import os
import signal
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv

# Load environment variables
load_dotenv()

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import (
    OrderArgs, OrderType as ClobOrderType, ApiCreds,
    BalanceAllowanceParams, AssetType
)

from src.integrations.benzinga import BenzingaClient
from src.integrations.polymarket.client import PolymarketClient
from src.integrations.polymarket.paper_executor import PolymarketPaperExecutor, BetSide
from src.integrations.polymarket.models import MarketMatchResult, MarketOutcome, OrderSide
from src.matcher.matcher import NewsMarketMatcher
from src.matcher.market_indexer import MarketIndexer


def setup_logging():
    """
    Setup dual logging: INFO to console, DEBUG to file.
    Log file auto-rotates at 10MB, keeps last 5 files.
    """
    # Create logs directory
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    log_file = log_dir / "polymarket_trader.log"

    # Root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)

    # Console handler - INFO only (clean output)
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_format = logging.Formatter(
        '%(asctime)s | %(levelname)s | %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(console_format)

    # File handler - DEBUG (everything, for debugging later)
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=10*1024*1024,  # 10MB
        backupCount=5,
        encoding='utf-8'
    )
    file_handler.setLevel(logging.DEBUG)
    file_format = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(file_format)

    # Add handlers
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    return log_file


# Setup logging immediately
LOG_FILE = setup_logging()
logger = logging.getLogger(__name__)


class PolymarketNewsTrader:
    """
    Connects Benzinga news to Polymarket trading.

    Flow:
    1. Receive news from Benzinga WebSocket
    2. Parse headline → EventKey
    3. Match to Polymarket markets
    4. Execute trade (paper or live)
    """

    # Market index refresh interval (15 minutes)
    INDEX_REFRESH_INTERVAL = 15 * 60
    # Dedup window for article IDs/keys to avoid repeat trades
    MAX_SEEN_ARTICLES = 10000

    def __init__(
        self,
        benzinga_key: str,
        min_confidence: int = 60,
        bet_size_pct: float = 10.0,  # % of balance
        live_mode: bool = False,
        tickers: list = None,
        check_delay: int = 300,  # 5 minutes
    ):
        self.benzinga_key = benzinga_key
        self.min_confidence = min_confidence
        self.bet_size_pct = bet_size_pct
        self.live_mode = live_mode
        self.tickers = tickers
        self.check_delay = check_delay

        # Clients
        self._benzinga: BenzingaClient = None
        self._polymarket: PolymarketClient = None
        self._matcher: NewsMarketMatcher = None
        self._paper_executor: PolymarketPaperExecutor = None
        self._indexer: MarketIndexer = None
        self._clob_client: ClobClient = None

        # Balance tracking
        self.current_balance = 0.0
        self.bet_size_usd = 0.0
        self._balance_ready = False

        # Stats
        self.news_count = 0
        self.match_count = 0
        self.trade_count = 0
        self.start_time = None
        self._last_index_refresh = None

        # Latency tracking
        self.latencies = []

        # Control
        self._running = False
        self._refresh_task = None
        self._seen_article_keys = set()
        self._seen_article_order = deque()

    async def start(self):
        """Initialize all components."""
        logger.info("=" * 60)
        logger.info("🎯 POLYMARKET NEWS TRADER")
        logger.info("=" * 60)
        logger.info(f"Mode: {'🔴 LIVE TRADING' if self.live_mode else '📝 PAPER TRADING'}")
        logger.info(f"Min Confidence: {self.min_confidence}%")
        logger.info(f"Bet Size: {self.bet_size_pct}% of balance")
        logger.info(f"Check Delay: {self.check_delay}s")
        if self.tickers:
            logger.info(f"Watching: {', '.join(self.tickers)}")
        logger.info(f"Logs: {LOG_FILE}")
        logger.info("=" * 60)

        # Initialize CLOB client for live trading
        if self.live_mode:
            logger.info("💰 Initializing Polymarket CLOB client...")
            await self._init_clob_client()

        # Initialize market indexer and refresh
        logger.info("📊 Initializing market index...")
        self._indexer = MarketIndexer()
        await self._refresh_market_index()

        # Initialize Benzinga client
        self._benzinga = BenzingaClient(
            api_key=self.benzinga_key,
            use_websocket=True,
        )

        # Initialize Polymarket client
        self._polymarket = PolymarketClient()

        # Initialize matcher (uses the same indexer DB)
        self._matcher = NewsMarketMatcher(
            min_liquidity=5000,
            require_exact_match=True,
        )

        # Initialize paper executor (for paper mode)
        if not self.live_mode:
            self._paper_executor = PolymarketPaperExecutor(
                client=self._polymarket,
                check_delay_seconds=self.check_delay,
                default_bet_size=self.bet_size_usd or 100.0,
            )

        self.start_time = datetime.now()
        self._running = True

        # Start background index refresh task
        self._refresh_task = asyncio.create_task(self._periodic_index_refresh())

        logger.info("✅ All components initialized")
        logger.info("")

    async def _init_clob_client(self):
        """Initialize Polymarket CLOB client and fetch balance."""
        api_key = os.getenv('POLYMARKET_API_KEY')
        api_secret = os.getenv('POLYMARKET_API_SECRET')
        api_passphrase = os.getenv('POLYMARKET_API_PASSPHRASE')
        private_key = os.getenv('POLYMARKET_PRIVATE_KEY')
        proxy_wallet = os.getenv('POLYMARKET_PROXY_WALLET')

        if not all([api_key, api_secret, api_passphrase, private_key, proxy_wallet]):
            raise RuntimeError("Missing Polymarket credentials in .env")

        # Initialize CLOB client with proxy wallet (same as BTC trader)
        logger.info("   Connecting to Polymarket...")
        self._clob_client = ClobClient(
            host="https://clob.polymarket.com",
            chain_id=137,  # Polygon
            key=private_key,
            creds=ApiCreds(
                api_key=api_key,
                api_secret=api_secret,
                api_passphrase=api_passphrase,
            ),
            signature_type=2,  # GNOSIS_SAFE proxy wallet
            funder=proxy_wallet,
        )

        # Fetch balance
        await self._refresh_balance()

    async def _refresh_balance(self):
        """Fetch current USDC balance from Polymarket."""
        try:
            # Get collateral (USDC) balance
            params = BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
            balance_info = await asyncio.to_thread(
                self._clob_client.get_balance_allowance,
                params
            )
            balance_raw = balance_info.get('balance', '0')
            self.current_balance = float(balance_raw) / 1e6  # USDC has 6 decimals

            # Calculate bet size
            self.bet_size_usd = self.current_balance * (self.bet_size_pct / 100)
            self._balance_ready = True

            logger.info(f"   💰 Balance: ${self.current_balance:.2f} USDC")
            logger.info(f"   📊 Bet Size: ${self.bet_size_usd:.2f} ({self.bet_size_pct}%)")

        except Exception as e:
            logger.error(f"   ❌ Balance fetch failed: {e}")
            logger.debug(f"   Exception: {e}", exc_info=True)
            # Disable trading until balance refresh succeeds
            self.current_balance = 0
            self.bet_size_usd = 0.0
            self._balance_ready = False
            logger.warning("   Live trading paused until balance refresh succeeds")

    def _article_key(self, article) -> str:
        """Create a stable key for deduping news articles."""
        if article.id:
            return f"id:{article.id}"
        if article.url:
            return f"url:{article.url}"
        if article.title:
            created = article.created.isoformat() if article.created else ""
            return f"title:{article.title}|{created}"
        return ""

    def _is_duplicate_article(self, article) -> bool:
        """Return True if we've already processed this article."""
        key = self._article_key(article)
        if not key:
            return False
        if key in self._seen_article_keys:
            return True
        self._seen_article_keys.add(key)
        self._seen_article_order.append(key)
        if len(self._seen_article_order) > self.MAX_SEEN_ARTICLES:
            old_key = self._seen_article_order.popleft()
            self._seen_article_keys.discard(old_key)
        return False

    async def _refresh_market_index(self):
        """Refresh market index from Polymarket."""
        try:
            logger.info("   Fetching markets from Polymarket...")
            stats = await self._indexer.refresh(max_markets=1000)
            self._last_index_refresh = datetime.now()
            logger.info(f"   ✅ Indexed {stats['total']} markets ({stats['parsed']} parsed)")
        except Exception as e:
            logger.error(f"   ❌ Index refresh failed: {e}")
            # Check if we have existing data
            existing_stats = self._indexer.get_stats()
            if existing_stats.get('total_markets', 0) > 0:
                logger.info(f"   Using cached index ({existing_stats['total_markets']} markets)")
            else:
                raise RuntimeError("No market data available. Cannot continue.")

    async def _periodic_index_refresh(self):
        """Background task to refresh market index periodically."""
        while self._running:
            await asyncio.sleep(self.INDEX_REFRESH_INTERVAL)
            if not self._running:
                break
            logger.info("🔄 Refreshing market index (background)...")
            await self._refresh_market_index()

    async def stop(self):
        """Cleanup and show stats."""
        self._running = False

        # Cancel background refresh task
        if self._refresh_task:
            self._refresh_task.cancel()
            try:
                await self._refresh_task
            except asyncio.CancelledError:
                pass

        # Close connections
        if self._benzinga:
            await self._benzinga.close()

        if self._polymarket:
            await self._polymarket.close()

        if self._matcher:
            self._matcher.close()

        if self._indexer:
            self._indexer.close()

        # Print summary
        self._print_summary()

    def _print_summary(self):
        """Print trading summary."""
        runtime = datetime.now() - self.start_time if self.start_time else None

        print("\n" + "=" * 60)
        print("📊 SESSION SUMMARY")
        print("=" * 60)

        if runtime:
            hours, remainder = divmod(runtime.total_seconds(), 3600)
            minutes, seconds = divmod(remainder, 60)
            print(f"Runtime:        {int(hours)}h {int(minutes)}m {int(seconds)}s")

        print(f"Mode:           {'🔴 LIVE' if self.live_mode else '📝 PAPER'}")
        print(f"News Received:  {self.news_count}")
        print(f"Matches Found:  {self.match_count}")
        print(f"Trades Placed:  {self.trade_count}")

        if self.live_mode:
            print(f"Final Balance:  ${self.current_balance:.2f}")

        # Latency stats
        if self.latencies:
            total_latencies = [l['total_latency_ms'] for l in self.latencies]
            avg_latency = sum(total_latencies) / len(total_latencies)
            min_latency = min(total_latencies)
            max_latency = max(total_latencies)

            print(f"\n⏱️  LATENCY STATS:")
            print(f"   Average: {avg_latency:.0f}ms")
            print(f"   Min:     {min_latency:.0f}ms")
            print(f"   Max:     {max_latency:.0f}ms")

        if self._paper_executor:
            self._paper_executor.print_summary()

        print("=" * 60)

        # Log detailed latencies to file (for analysis)
        if self.latencies:
            logger.info("=" * 60)
            logger.info("DETAILED LATENCY DATA:")
            for i, lat in enumerate(self.latencies, 1):
                logger.info(f"  Trade {i}: {lat}")
            logger.info("=" * 60)

    async def run(self):
        """Main trading loop."""
        await self.start()

        logger.info("📡 Connecting to Benzinga WebSocket...")

        try:
            async with self._benzinga:
                logger.info("✅ Connected! Waiting for news...")
                logger.info("Press Ctrl+C to stop\n")

                async for article in self._benzinga.stream_news(tickers=self.tickers):
                    if not self._running:
                        break

                    await self._process_article(article)

        except asyncio.CancelledError:
            logger.info("Shutting down...")
        except Exception as e:
            logger.error(f"Error in main loop: {e}")
        finally:
            await self.stop()

    async def _process_article(self, article):
        """Process a single news article."""
        self.news_count += 1
        news_received_time = time.time()  # Latency tracking

        headline = article.title
        tickers = article.tickers
        created = article.created

        if self._is_duplicate_article(article):
            logger.debug(f"Duplicate article skipped: {article.id or headline[:50]}")
            return

        if self.live_mode and not self._balance_ready:
            await self._refresh_balance()
            if not self._balance_ready:
                logger.warning("Skipping trade; balance unavailable")
                return

        if self.live_mode and self.bet_size_usd <= 0:
            logger.warning("Skipping trade; bet size is zero")
            return

        # Log received news (short)
        logger.info(f"📰 [{article.id}] {headline[:80]}...")

        # Try to match to Polymarket
        try:
            result = self._matcher.match(
                headline=headline,
                news_date=created,
                benzinga_tickers=tickers,
            )

            if result.skip_reason:
                logger.debug(f"   Skip: {result.skip_reason}")
                return

            if not result.best_match:
                return

            self.match_count += 1
            market = result.best_match

            logger.info(f"🎯 MATCH FOUND!")
            logger.info(f"   Market: {market.question[:60]}...")
            logger.info(f"   Score: {result.match_score:.2f}")

            # Create trade decision
            decision = self._matcher.create_trade_decision(
                result,
                amount_usd=self.bet_size_usd,
            )

            if not decision:
                logger.warning("   Could not create trade decision")
                return

            # Check confidence
            if decision.confidence * 100 < self.min_confidence:
                logger.info(f"   Confidence too low: {decision.confidence*100:.0f}%")
                return

            logger.info(f"   Direction: {decision.direction}")
            logger.info(f"   Entry Price: ${decision.entry_price:.3f}")
            logger.info(f"   Amount: ${decision.amount_usd}")

            # Execute trade
            await self._execute_trade(decision, headline, created, market, news_received_time)

        except Exception as e:
            logger.error(f"   Error matching: {e}")

    async def _execute_trade(self, decision, headline, news_time, market, news_received_time):
        """Execute a trade based on decision."""
        self.trade_count += 1

        if self.live_mode:
            # LIVE TRADING with py-clob-client
            try:
                trade_start = time.time()

                # Determine token_id based on direction (YES/NO)
                # Uses clob_token_id_yes or clob_token_id_no from IndexedMarket
                token_id = market.clob_token_id_yes if decision.direction == "YES" else market.clob_token_id_no

                if not token_id:
                    logger.error(f"   ❌ No token_id for {decision.direction}")
                    return

                # Calculate size (shares = amount / price)
                price = decision.entry_price
                size = decision.amount_usd / price if price > 0 else 0

                if size <= 0:
                    logger.error("   ❌ Invalid order size (check price and bet size)")
                    return

                logger.info(f"   🔴 LIVE ORDER: {decision.direction} {size:.2f} shares @ ${price:.3f}")

                # Create order
                order_args = OrderArgs(
                    price=price,
                    size=size,
                    side="BUY",
                    token_id=token_id,
                )

                # Sign and create order
                signed_order = self._clob_client.create_order(order_args)

                # Post order
                response = self._clob_client.post_order(signed_order, ClobOrderType.GTC)

                trade_end = time.time()

                # Calculate latencies
                match_latency = trade_start - news_received_time
                execution_latency = trade_end - trade_start
                total_latency = trade_end - news_received_time

                # Store latency data
                self.latencies.append({
                    'timestamp': datetime.now().isoformat(),
                    'headline': headline[:50],
                    'market': market.question[:50],
                    'match_latency_ms': match_latency * 1000,
                    'execution_latency_ms': execution_latency * 1000,
                    'total_latency_ms': total_latency * 1000,
                    'order_id': response.get('orderID', 'unknown'),
                })

                if response.get('success') or response.get('orderID'):
                    order_id = response.get('orderID', 'unknown')
                    logger.info(f"   ✅ LIVE ORDER PLACED!")
                    logger.info(f"   Order ID: {order_id}")
                    logger.info(f"   ⏱️  Latency: {total_latency*1000:.0f}ms (match: {match_latency*1000:.0f}ms, exec: {execution_latency*1000:.0f}ms)")

                    # Refresh balance after trade
                    await self._refresh_balance()
                else:
                    logger.error(f"   ❌ Order failed: {response}")

            except Exception as e:
                logger.error(f"   ❌ Live trade error: {e}")
                logger.debug(f"   Exception details: {e}", exc_info=True)
        else:
            # Paper trading
            # Convert decision to MarketMatchResult for paper executor
            try:
                trade_start = time.time()

                # Get fresh market from Polymarket
                poly_market = await self._polymarket.get_market_by_slug(market.slug)

                if not poly_market:
                    # Search for it
                    search_term = market.question[:30]
                    results = await self._polymarket.search_markets(search_term, limit=5)
                    for m in results:
                        if m.condition_id == market.market_id:
                            poly_market = m
                            break

                if not poly_market:
                    logger.warning("   Could not find market on Polymarket")
                    return

                # Create match result for paper executor
                match = MarketMatchResult(
                    market=poly_market,
                    confidence=int(decision.confidence * 100),
                    match_reason=f"News: {headline[:50]}...",
                    suggested_outcome=MarketOutcome.YES if decision.direction == "YES" else MarketOutcome.NO,
                    suggested_side=OrderSide.BUY,
                )

                # Place paper bet
                bet = await self._paper_executor.place_bet(
                    match=match,
                    news_headline=headline,
                    news_time=news_time or datetime.utcnow(),
                    amount_usd=decision.amount_usd,
                )

                trade_end = time.time()
                total_latency = trade_end - news_received_time

                if bet:
                    logger.info(f"   ✅ Paper bet placed!")
                    logger.info(f"   ⏱️  Latency: {total_latency*1000:.0f}ms")
                    self.latencies.append({
                        'timestamp': datetime.now().isoformat(),
                        'total_latency_ms': total_latency * 1000,
                    })
                else:
                    logger.warning("   ❌ Paper bet failed")

            except Exception as e:
                logger.error(f"   Trade execution error: {e}")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Polymarket News Trader - Trade Polymarket based on Benzinga news",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 run_polymarket_trader.py                    # Paper trading
  python3 run_polymarket_trader.py --min-confidence 75
  python3 run_polymarket_trader.py --tickers NVDA,AAPL
  python3 run_polymarket_trader.py --live             # REAL MONEY (10% of balance)
  python3 run_polymarket_trader.py --live --bet-pct 5 # 5% of balance

Logs: logs/polymarket_trader.log (auto-rotates at 10MB)
Latency: Tracks news→trade timing for performance analysis
        """
    )

    parser.add_argument(
        '--live',
        action='store_true',
        help='Enable live trading (REAL MONEY!)'
    )

    parser.add_argument(
        '--min-confidence', '-c',
        type=int,
        default=60,
        help='Minimum confidence to trade (0-100, default: 60)'
    )

    parser.add_argument(
        '--bet-pct', '-b',
        type=float,
        default=10.0,
        dest='bet_pct',
        help='Bet size as %% of balance (default: 10%%)'
    )

    parser.add_argument(
        '--tickers', '-t',
        type=str,
        help='Comma-separated tickers to watch (e.g., NVDA,AAPL,TSLA)'
    )

    parser.add_argument(
        '--check-delay',
        type=int,
        default=300,
        help='Seconds to wait before checking P&L (default: 300)'
    )

    args = parser.parse_args()

    # Get API key
    benzinga_key = os.getenv('BENZINGA_API_KEY')
    if not benzinga_key:
        print("❌ BENZINGA_API_KEY not set in environment!")
        print("   Add to .env file: BENZINGA_API_KEY=your_key")
        sys.exit(1)

    # Parse tickers
    tickers = None
    if args.tickers:
        tickers = [t.strip().upper() for t in args.tickers.split(',')]

    # Live mode warning
    if args.live:
        print("\n" + "!" * 60)
        print("⚠️  WARNING: LIVE TRADING MODE")
        print("   This will use REAL MONEY!")
        print("!" * 60)
        response = input("\nType 'yes' to confirm: ")
        if response.lower() != 'yes':
            print("Cancelled.")
            sys.exit(0)

    # Create trader
    trader = PolymarketNewsTrader(
        benzinga_key=benzinga_key,
        min_confidence=args.min_confidence,
        bet_size_pct=args.bet_pct,
        live_mode=args.live,
        tickers=tickers,
        check_delay=args.check_delay,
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
