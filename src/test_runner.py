"""
Test Runner for Paper Trading.

TEMPORARY: Uses Alpha Vantage until Benzinga API key arrives.

Features:
- $1000 paper trading balance
- Real-time news from Alpha Vantage
- Stock signal detection
- Polymarket market matching
- Full trade logging and P&L tracking
"""

import asyncio
import logging
import os
import random
from datetime import datetime
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Local imports
from .integrations.alphavantage import AlphaVantageClient, AlphaVantageNews
from .integrations.alphavantage.political_news import (
    PoliticalNewsGenerator,
    PoliticalNews,
    SAMPLE_POLITICAL_NEWS,
)
from .processor.signal_processor import StockSignalProcessor
from .backtesting.paper_trading import (
    PaperTradingEngine,
    TradeType,
    PaperTrade,
)

# Polymarket imports (optional)
try:
    from .integrations.polymarket import (
        PolymarketClient,
        NewsToMarketMatcher,
    )
    from .integrations.polymarket.paper_executor import PolymarketPaperExecutor
    POLYMARKET_AVAILABLE = True
except ImportError:
    POLYMARKET_AVAILABLE = False
    PolymarketPaperExecutor = None

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


class TestRunner:
    """
    Paper trading test runner.

    Uses Alpha Vantage for news, detects signals, and paper trades.
    """

    def __init__(
        self,
        alphavantage_api_key: str,
        initial_balance: float = 1000.0,
        position_size_pct: float = 10.0,
        poll_interval: int = 60,
    ):
        """
        Initialize test runner.

        Args:
            alphavantage_api_key: Alpha Vantage API key
            initial_balance: Starting paper balance (default $1000)
            position_size_pct: Position size as % of balance
            poll_interval: News poll interval in seconds
        """
        # Alpha Vantage client
        self.av_client = AlphaVantageClient(
            api_key=alphavantage_api_key,
            poll_interval=poll_interval,
        )

        # Stock signal processor
        self.signal_processor = StockSignalProcessor()

        # Paper trading engine
        self.paper_engine = PaperTradingEngine(
            db_path="data/paper_trading.db",
            initial_balance=initial_balance,
        )
        self.paper_engine.account.max_position_pct = position_size_pct

        # Political News Generator (for Polymarket matching)
        self.political_news_gen: Optional[PoliticalNewsGenerator] = None

        # Polymarket (optional)
        self.polymarket_client: Optional[PolymarketClient] = None
        self.polymarket_matcher: Optional[NewsToMarketMatcher] = None
        self.polymarket_executor: Optional[PolymarketPaperExecutor] = None
        self._markets_cache = []

        if POLYMARKET_AVAILABLE:
            self.polymarket_client = PolymarketClient()
            self.polymarket_matcher = NewsToMarketMatcher(min_confidence=50)
            self.polymarket_executor = PolymarketPaperExecutor(
                client=self.polymarket_client,
                check_delay_seconds=300,  # 5 minutes
                default_bet_size=100.0,
            )
            # Political news generator with Polymarket client
            self.political_news_gen = PoliticalNewsGenerator(
                polymarket_client=self.polymarket_client
            )
            logger.info("Polymarket integration enabled (5-min price check)")
            logger.info("Political news generator enabled for Polymarket matching")

        # State
        self._running = False
        self._processed_count = 0

    async def _refresh_polymarket_cache(self):
        """Refresh Polymarket markets cache."""
        if not self.polymarket_client:
            return

        try:
            self._markets_cache = await self.polymarket_client.get_markets(limit=500)
            logger.info(f"Refreshed Polymarket cache: {len(self._markets_cache)} markets")
        except Exception as e:
            logger.error(f"Failed to refresh Polymarket: {e}")

    async def _stream_all_news(self, tickers: Optional[list] = None):
        """
        Stream news from multiple topics for both stocks AND Polymarket.

        Combines:
        - Stock news (earnings, M&A, etc.)
        - Political news (for Polymarket bets)
        - Economic news (Fed, macro events)
        - Crypto news (for crypto Polymarket bets)
        """
        seen_urls = set()
        poll_count = 0

        # Topics for Polymarket matching
        polymarket_topics = [
            "economy_monetary",  # Fed decisions
            "economy_macro",     # Economic events
            "finance",           # Financial news
            "technology",        # Tech/AI news
        ]

        while self._running:
            poll_count += 1
            new_articles = []

            # 1. Stock-focused news (with tickers if specified)
            try:
                stock_articles = await self.av_client.get_news(
                    tickers=tickers,
                    topics=["earnings", "mergers_and_acquisitions"],
                    limit=20,
                )
                new_articles.extend(stock_articles)
            except Exception as e:
                logger.error(f"Stock news fetch error: {e}")

            # 2. Political/Economic news for Polymarket (every other poll)
            if poll_count % 2 == 0:
                try:
                    political_articles = await self.av_client.get_news(
                        topics=polymarket_topics,
                        limit=20,
                    )
                    new_articles.extend(political_articles)
                except Exception as e:
                    logger.error(f"Political news fetch error: {e}")

            # Yield only new articles
            for article in new_articles:
                if article.url not in seen_urls:
                    seen_urls.add(article.url)
                    yield article

            # Keep cache reasonable
            if len(seen_urls) > 5000:
                seen_urls = set(list(seen_urls)[-2500:])

            # Wait before next poll
            await asyncio.sleep(self.av_client.poll_interval)

    def _get_mock_price(self, symbol: str) -> float:
        """
        Get mock price for a symbol.

        In real system, this would call a price API.
        For testing, we generate realistic-ish prices.
        """
        # Simulate realistic stock prices
        price_ranges = {
            "AAPL": (240, 280),
            "MSFT": (400, 450),
            "GOOGL": (175, 195),
            "AMZN": (200, 230),
            "NVDA": (130, 150),
            "TSLA": (350, 450),
            "META": (570, 620),
        }

        if symbol in price_ranges:
            low, high = price_ranges[symbol]
            return random.uniform(low, high)
        else:
            # Random price between $10 and $200
            return random.uniform(10, 200)

    def _simulate_price_move(
        self,
        entry_price: float,
        is_bullish: bool,
        confidence: int,
    ) -> float:
        """
        Simulate price movement after signal.

        Higher confidence = higher expected move in signal direction.
        """
        # Base move: -5% to +5%
        base_move = random.gauss(0, 0.02)

        # Signal strength bonus
        signal_bonus = (confidence / 100) * 0.02  # Up to 2% bonus

        if is_bullish:
            total_move = base_move + signal_bonus
        else:
            total_move = base_move - signal_bonus

        return entry_price * (1 + total_move)

    async def process_news(self, article: AlphaVantageNews):
        """
        Process a news article.

        1. Detect stock signals
        2. Match to Polymarket (if available)
        3. Execute paper trades
        """
        headline = article.title
        body = article.summary
        # Use tickers from API (Alpha Vantage provides them)
        api_tickers = article.tickers

        logger.info(f"\n{'='*60}")
        logger.info(f"📰 NEWS: {headline[:80]}...")
        logger.info(f"   Tickers: {', '.join(api_tickers[:5])}")
        logger.info(f"   Sentiment: {article.overall_sentiment_label} ({article.overall_sentiment_score:.2f})")

        # Add $TICKER format to help signal processor detect
        enhanced_headline = headline
        for ticker in api_tickers[:3]:
            if ticker not in headline:
                enhanced_headline = f"${ticker}: {headline}"
                break

        # 1. Stock Signal Detection
        signal = self.signal_processor.process_news(
            headline=enhanced_headline,
            body=body,
            url=article.url,
        )

        if signal and signal.confidence >= 60:
            # Use API tickers if signal didn't extract any
            trade_tickers = signal.tickers if signal.tickers else api_tickers[:2]

            logger.info(f"🎯 STOCK SIGNAL: {signal.catalyst_type.value}")
            logger.info(f"   Tickers: {trade_tickers}")
            logger.info(f"   Confidence: {signal.confidence}")

            # Paper trade for each ticker
            for ticker in trade_tickers[:2]:  # Max 2 tickers per signal
                price = self._get_mock_price(ticker)

                # Determine trade direction
                bullish_catalysts = ["M&A_TARGET", "EARNINGS_BEAT", "FDA_APPROVAL",
                                    "CONTRACT_WIN", "ANALYST_UPGRADE", "ACTIVIST"]
                is_bullish = signal.catalyst_type.value in bullish_catalysts

                trade_type = TradeType.STOCK_LONG if is_bullish else TradeType.STOCK_SHORT

                trade = self.paper_engine.open_trade(
                    trade_type=trade_type,
                    symbol=ticker,
                    price=price,
                    reason=headline,
                    confidence=signal.confidence,
                    catalyst_type=signal.catalyst_type.value,
                    news_url=article.url,
                )

                if trade:
                    # Simulate holding for a bit, then close
                    await asyncio.sleep(2)  # Simulate time passing

                    exit_price = self._simulate_price_move(price, is_bullish, signal.confidence)
                    self.paper_engine.close_trade(trade, exit_price, "Auto-close after signal")

        # 2. Polymarket Matching - REAL PRICES, 5-min check
        if self.polymarket_matcher and self.polymarket_executor and self._markets_cache:
            matches = self.polymarket_matcher.match_news_to_markets(
                headline=headline,
                body=body,
                markets=self._markets_cache,
            )

            for match in matches[:1]:  # Max 1 bet per article (to avoid overexposure)
                logger.info(f"🎲 POLYMARKET MATCH: {match.market.question[:60]}...")
                logger.info(f"   Confidence: {match.confidence}%")
                logger.info(f"   Suggested: {match.suggested_outcome.value}")

                # Place paper bet with REAL price from API
                # Will auto-check price in 5 minutes
                news_time = article.time_published
                await self.polymarket_executor.place_bet(
                    match=match,
                    news_headline=headline,
                    news_time=news_time,
                    amount_usd=100.0,
                )

        self._processed_count += 1

    async def process_political_news(self, news: PoliticalNews):
        """
        Process political news for Polymarket bets only.

        Political news doesn't have stock signals, only Polymarket matches.
        """
        logger.info(f"\n{'='*60}")
        logger.info(f"🌍 POLITICAL: {news.title[:80]}...")
        logger.info(f"   Source: {news.source} | Topics: {', '.join(news.topics)}")
        logger.info(f"   Sentiment: {news.sentiment}")

        # Only Polymarket matching - no stock signals for political news
        if self.polymarket_matcher and self.polymarket_executor and self._markets_cache:
            matches = self.polymarket_matcher.match_news_to_markets(
                headline=news.title,
                body=news.summary,
                markets=self._markets_cache,
            )

            if matches:
                for match in matches[:1]:  # Max 1 bet per article
                    logger.info(f"🎲 POLYMARKET MATCH: {match.market.question[:60]}...")
                    logger.info(f"   Confidence: {match.confidence}%")
                    logger.info(f"   Suggested: {match.suggested_outcome.value}")

                    # Place paper bet with REAL price from API
                    await self.polymarket_executor.place_bet(
                        match=match,
                        news_headline=news.title,
                        news_time=news.published_at,
                        amount_usd=100.0,
                    )
            else:
                logger.debug(f"   No Polymarket matches found")

        self._processed_count += 1

    async def _political_news_worker(self):
        """Background worker to stream political news for Polymarket."""
        if not self.political_news_gen:
            return

        logger.info("Starting political news worker for Polymarket...")

        async for news in self.political_news_gen.stream_news(
            interval_seconds=45,  # Every 45 seconds
            categories=["fed", "trump", "crypto", "geopolitics"],
        ):
            if not self._running:
                break

            await self.process_political_news(news)

    async def run(
        self,
        tickers: Optional[list] = None,
        duration_minutes: int = 30,
    ):
        """
        Run the test session.

        Args:
            tickers: Tickers to filter (None for all)
            duration_minutes: How long to run
        """
        self._running = True

        print("\n" + "=" * 60)
        print("🚀 PAPER TRADING SESSION STARTED")
        print("=" * 60)
        print(f"Initial Balance: ${self.paper_engine.account.initial_balance:.2f}")
        if duration_minutes > 0:
            print(f"Duration: {duration_minutes} minutes")
        else:
            print("Duration: Unlimited (Ctrl+C to stop)")
        print(f"News Source: Alpha Vantage (stocks) + Political Generator (Polymarket)")
        print(f"Polymarket: {'Enabled' if POLYMARKET_AVAILABLE else 'Disabled'}")
        print("=" * 60 + "\n")

        # Refresh Polymarket cache
        await self._refresh_polymarket_cache()

        # Start timer (only if duration specified)
        start_time = asyncio.get_event_loop().time()
        end_time = start_time + (duration_minutes * 60) if duration_minutes > 0 else float('inf')

        # Start political news worker in background
        political_task = None
        if self.political_news_gen and POLYMARKET_AVAILABLE:
            political_task = asyncio.create_task(self._political_news_worker())
            logger.info("Political news worker started")

        try:
            # Stream stock news
            async for article in self._stream_all_news(tickers=tickers):
                if not self._running:
                    break

                # Check time limit only if set
                if duration_minutes > 0:
                    current_time = asyncio.get_event_loop().time()
                    if current_time >= end_time:
                        logger.info("Session time limit reached")
                        break

                await self.process_news(article)

                # Periodic Polymarket refresh
                if self._processed_count % 10 == 0:
                    await self._refresh_polymarket_cache()

        except asyncio.CancelledError:
            logger.info("Session cancelled")
        except KeyboardInterrupt:
            logger.info("Session interrupted by user")
        finally:
            self._running = False
            if political_task:
                political_task.cancel()
                try:
                    await political_task
                except asyncio.CancelledError:
                    pass
            await self.av_client.close()

        # Print final summaries
        self.paper_engine.print_summary()

        # Polymarket summary
        if self.polymarket_executor:
            self.polymarket_executor.print_summary()

        # Save trade history
        self._save_session_report()

    def _save_session_report(self):
        """Save session report to file."""
        report_dir = Path("data/reports")
        report_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_path = report_dir / f"session_{timestamp}.txt"

        stats = self.paper_engine.get_stats()
        trades = self.paper_engine.get_trade_history(limit=100)

        with open(report_path, "w") as f:
            f.write("=" * 60 + "\n")
            f.write("PAPER TRADING SESSION REPORT\n")
            f.write(f"Generated: {datetime.now().isoformat()}\n")
            f.write("=" * 60 + "\n\n")

            f.write("ACCOUNT SUMMARY\n")
            f.write("-" * 40 + "\n")
            f.write(f"Initial Balance:  ${stats['initial_balance']:.2f}\n")
            f.write(f"Final Balance:    ${stats['current_balance']:.2f}\n")
            f.write(f"Total P&L:        ${stats['total_pnl']:+.2f}\n")
            f.write(f"Return:           {stats['total_return_pct']:+.1f}%\n")
            f.write(f"Max Drawdown:     {stats['max_drawdown_pct']:.1f}%\n")
            f.write(f"Total Trades:     {stats['total_trades']}\n")
            f.write(f"Win Rate:         {stats['win_rate']:.1f}%\n\n")

            f.write("TRADE HISTORY\n")
            f.write("-" * 40 + "\n")
            for trade in trades:
                pnl = trade.get('realized_pnl', 0)
                emoji = "✅" if pnl > 0 else "❌" if pnl < 0 else "⏳"
                f.write(
                    f"{emoji} {trade['symbol']:12} | "
                    f"{trade['trade_type']:15} | "
                    f"P&L: ${pnl:+.2f}\n"
                )
                f.write(f"   {trade['entry_reason'][:60]}...\n\n")

        logger.info(f"Session report saved: {report_path}")

    async def run_quick_test(self):
        """Run a quick test with sample headlines."""
        print("\n" + "=" * 60)
        print("🧪 QUICK TEST MODE")
        print("=" * 60)
        print(f"Starting Balance: ${self.paper_engine.account.current_balance:.2f}")
        print("=" * 60 + "\n")

        # Reset for clean test
        self.paper_engine.reset_account(1000.0)

        # Sample headlines for testing - using $TICKER format for detection
        test_headlines = [
            ("AAPL", "$AAPL: Apple beats Q4 earnings expectations, EPS $1.50 vs $1.40 expected"),
            ("MSFT", "$MSFT: Microsoft to acquire AI startup for $2 billion in definitive agreement"),
            ("NVDA", "$NVDA: FDA approves Nvidia's new medical imaging AI platform"),
            ("TSLA", "$TSLA: Tesla wins $500 million government contract for electric fleet"),
            ("GOOGL", "$GOOGL: Goldman Sachs upgrades Google to Buy, raises price target to $200"),
            ("AMD", "$AMD: AMD announces $10 billion stock buyback program"),
            ("AMZN", "$AMZN: Amazon raises quarterly dividend to $0.50 per share"),
            ("META", "$META: Activist investor files 13D, discloses 5.2% stake in Meta"),
            ("JPM", "$JPM: JPMorgan wins multi-billion dollar contract with Treasury"),
            ("XOM", "$XOM: Exxon Mobil added to S&P 500 index effective immediately"),
        ]

        await self._refresh_polymarket_cache()

        print("\n📈 STOCK SIGNALS TEST")
        print("-" * 40)
        for ticker, headline in test_headlines:
            # Create fake article with ticker in ticker_sentiment
            from .integrations.alphavantage.models import TickerSentiment
            article = AlphaVantageNews(
                title=headline,
                url="https://test.example.com",
                time_published=datetime.utcnow(),
                summary=headline,
                source="Test",
                source_domain="test.example.com",
                overall_sentiment_score=0.3,
                overall_sentiment_label="Somewhat-Bullish",
                ticker_sentiment=[TickerSentiment(
                    ticker=ticker,
                    relevance_score=1.0,
                    sentiment_score=0.3,
                    sentiment_label="Bullish",
                )],
            )

            await self.process_news(article)
            await asyncio.sleep(0.5)

        # Test Polymarket matching with sample political news
        print("\n\n🌍 POLITICAL NEWS TEST (Polymarket)")
        print("-" * 40)
        if POLYMARKET_AVAILABLE:
            for news in SAMPLE_POLITICAL_NEWS:
                await self.process_political_news(news)
                await asyncio.sleep(0.5)
        else:
            print("Polymarket not available - skipping political news test")

        # Print summaries
        self.paper_engine.print_summary()

        # Polymarket summary
        if self.polymarket_executor:
            self.polymarket_executor.print_summary()

        # Show trade history
        trades = self.paper_engine.get_trade_history()
        if trades:
            print("\nSTOCK TRADE HISTORY:")
            print("-" * 60)
            for t in trades:
                pnl = t.get('realized_pnl', 0)
                emoji = "✅" if pnl > 0 else "❌" if pnl < 0 else "⏳"
                print(f"{emoji} {t['symbol']:6} | P&L: ${pnl:+.2f} ({t.get('realized_pnl_pct', 0):+.1f}%) | {t['catalyst_type']}")


async def main():
    """Main entry point."""
    load_dotenv()

    api_key = os.getenv("Alphavantage_API_KEY")

    if not api_key:
        print("❌ Alphavantage_API_KEY not found in .env")
        print("Please add your Alpha Vantage API key to .env file")
        return

    print("\n" + "=" * 60)
    print("📈 STOCK TRADING PAPER TEST SYSTEM")
    print("=" * 60)
    print("NOTE: Using Alpha Vantage temporarily until Benzinga API arrives")
    print("=" * 60 + "\n")

    runner = TestRunner(
        alphavantage_api_key=api_key,
        initial_balance=1000.0,
        position_size_pct=10.0,
        poll_interval=60,
    )

    # Ask user what to run
    print("Options:")
    print("  1. Quick test with sample headlines")
    print("  2. Live test with Alpha Vantage news (30 min)")
    print("  3. Reset account and run live test")

    choice = input("\nSelect option (1-3): ").strip()

    if choice == "1":
        await runner.run_quick_test()
    elif choice == "2":
        await runner.run(duration_minutes=30)
    elif choice == "3":
        runner.paper_engine.reset_account(1000.0)
        await runner.run(duration_minutes=30)
    else:
        print("Invalid choice. Running quick test...")
        await runner.run_quick_test()


if __name__ == "__main__":
    asyncio.run(main())
