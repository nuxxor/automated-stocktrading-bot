"""
Unified News Signal Processor.

Processes news from Benzinga and routes to both:
1. Stock Signal Detection (existing catalyst system)
2. Polymarket Prediction Market Trading

Both systems run in parallel, fed by the same news stream.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Dict, Any, Callable
from enum import Enum

from ..core.models import StockSignal
from ..core.enums import CatalystType
from ..integrations.benzinga.client import BenzingaClient
from ..integrations.benzinga.models import BenzingaNewsArticle

# Telegram imports (optional)
try:
    from ..integrations.telegram.bot import TelegramNotifier
    from ..integrations.telegram.formatter import SignalFormatter
except ImportError:
    TelegramNotifier = None
    SignalFormatter = None

# Polymarket imports
from ..integrations.polymarket.client import PolymarketClient
from ..integrations.polymarket.market_detector import NewsToMarketMatcher
from ..integrations.polymarket.executor import (
    PolymarketExecutor,
    ExecutionConfig,
    ExecutionResult,
)
from ..integrations.polymarket.models import MarketMatchResult

# Stock processor
from .signal_processor import StockSignalProcessor

logger = logging.getLogger(__name__)


class ProcessingMode(Enum):
    """Processing mode for news."""
    STOCK_ONLY = "stock_only"
    POLYMARKET_ONLY = "polymarket_only"
    BOTH = "both"


@dataclass
class UnifiedConfig:
    """Configuration for unified processor."""
    # General settings
    mode: ProcessingMode = ProcessingMode.BOTH
    dry_run: bool = True

    # Stock settings
    stock_min_confidence: int = 60
    stock_notify: bool = True

    # Polymarket settings
    polymarket_min_confidence: int = 50
    polymarket_auto_trade: bool = False
    polymarket_max_position_usd: float = 100.0

    # Benzinga polling
    poll_interval_seconds: int = 30


@dataclass
class UnifiedResult:
    """Result of processing a news article."""
    article: BenzingaNewsArticle
    processed_at: datetime = field(default_factory=datetime.utcnow)

    # Stock results
    stock_signals: List[StockSignal] = field(default_factory=list)
    stock_notified: bool = False

    # Polymarket results
    polymarket_matches: List[MarketMatchResult] = field(default_factory=list)
    polymarket_executions: List[ExecutionResult] = field(default_factory=list)


class UnifiedNewsProcessor:
    """
    Unified processor for news-driven trading.

    Combines stock signal detection with Polymarket prediction trading.
    Both systems are fed by the same Benzinga news stream.
    """

    def __init__(
        self,
        benzinga_api_key: str,
        telegram_token: Optional[str] = None,
        telegram_chat_id: Optional[str] = None,
        polymarket_api_key: Optional[str] = None,
        polymarket_api_secret: Optional[str] = None,
        polymarket_api_passphrase: Optional[str] = None,
        config: Optional[UnifiedConfig] = None,
        db_path: Optional[str] = None,
    ):
        """
        Initialize unified processor.

        Args:
            benzinga_api_key: Benzinga API key
            telegram_token: Telegram bot token
            telegram_chat_id: Telegram chat ID
            polymarket_api_key: Polymarket CLOB API key
            polymarket_api_secret: Polymarket API secret
            polymarket_api_passphrase: Polymarket API passphrase
            config: Unified configuration
            db_path: Database path for stock signals
        """
        self.config = config or UnifiedConfig()

        # Initialize Benzinga client
        self.benzinga = BenzingaClient(
            api_key=benzinga_api_key,
            poll_interval=self.config.poll_interval_seconds,
        )

        # Initialize Stock processor
        self.stock_processor = StockSignalProcessor()

        # Initialize Telegram notifier
        self.telegram: Optional[TelegramNotifier] = None
        if telegram_token and telegram_chat_id:
            self.telegram = TelegramNotifier(
                token=telegram_token,
                chat_id=telegram_chat_id,
            )
            self.formatter = SignalFormatter()

        # Initialize Polymarket components
        self.polymarket_client: Optional[PolymarketClient] = None
        self.polymarket_matcher: Optional[NewsToMarketMatcher] = None
        self.polymarket_executor: Optional[PolymarketExecutor] = None

        if self.config.mode in [ProcessingMode.POLYMARKET_ONLY, ProcessingMode.BOTH]:
            self.polymarket_client = PolymarketClient(
                api_key=polymarket_api_key,
                api_secret=polymarket_api_secret,
                api_passphrase=polymarket_api_passphrase,
            )

            self.polymarket_matcher = NewsToMarketMatcher(
                min_confidence=self.config.polymarket_min_confidence,
            )

            if polymarket_api_key and self.config.polymarket_auto_trade:
                exec_config = ExecutionConfig(
                    max_position_size_usd=self.config.polymarket_max_position_usd,
                    min_confidence=self.config.polymarket_min_confidence,
                )
                self.polymarket_executor = PolymarketExecutor(
                    client=self.polymarket_client,
                    config=exec_config,
                )

        # Market cache for Polymarket
        self._markets_cache: List[Any] = []
        self._markets_last_refresh: float = 0

        # Callbacks
        self._on_stock_signal: Optional[Callable[[StockSignal], None]] = None
        self._on_polymarket_match: Optional[Callable[[MarketMatchResult], None]] = None
        self._on_execution: Optional[Callable[[ExecutionResult], None]] = None

        # State
        self._running = False
        self._processed_count = 0

    def on_stock_signal(self, callback: Callable[[StockSignal], None]):
        """Register callback for stock signals."""
        self._on_stock_signal = callback
        return self

    def on_polymarket_match(self, callback: Callable[[MarketMatchResult], None]):
        """Register callback for Polymarket matches."""
        self._on_polymarket_match = callback
        return self

    def on_execution(self, callback: Callable[[ExecutionResult], None]):
        """Register callback for trade executions."""
        self._on_execution = callback
        return self

    async def _refresh_markets(self):
        """Refresh Polymarket market cache."""
        import time

        if not self.polymarket_client:
            return

        now = time.time()
        if now - self._markets_last_refresh < 300:  # 5 minutes
            return

        try:
            self._markets_cache = await self.polymarket_client.get_markets(limit=500)
            self._markets_last_refresh = now
            logger.info(f"Refreshed Polymarket cache: {len(self._markets_cache)} markets")
        except Exception as e:
            logger.error(f"Failed to refresh markets: {e}")

    async def process_article(self, article: BenzingaNewsArticle) -> UnifiedResult:
        """
        Process a single news article through both systems.

        Args:
            article: News article to process

        Returns:
            UnifiedResult with signals and matches
        """
        result = UnifiedResult(article=article)
        headline = article.title
        body = article.body

        # Process through Stock system
        if self.config.mode in [ProcessingMode.STOCK_ONLY, ProcessingMode.BOTH]:
            try:
                stock_signals = await self._process_stock(headline, body, article)
                result.stock_signals = stock_signals

                # Notify via Telegram
                if stock_signals and self.telegram and self.config.stock_notify:
                    for signal in stock_signals:
                        message = self.formatter.format_signal(signal)
                        await self.telegram.send_message(message)
                        result.stock_notified = True

                        if self._on_stock_signal:
                            self._on_stock_signal(signal)

            except Exception as e:
                logger.error(f"Stock processing error: {e}")

        # Process through Polymarket system
        if self.config.mode in [ProcessingMode.POLYMARKET_ONLY, ProcessingMode.BOTH]:
            try:
                await self._refresh_markets()
                matches = await self._process_polymarket(headline, body)
                result.polymarket_matches = matches

                for match in matches:
                    if self._on_polymarket_match:
                        self._on_polymarket_match(match)

                    # Execute trades if enabled
                    if self.polymarket_executor and self.config.polymarket_auto_trade:
                        if not self.config.dry_run:
                            exec_result = await self.polymarket_executor.execute_signal(match)
                            result.polymarket_executions.append(exec_result)

                            if self._on_execution:
                                self._on_execution(exec_result)
                        else:
                            logger.info(
                                f"DRY RUN: Would trade {match.market.slug} "
                                f"({match.suggested_side.value} {match.suggested_outcome.value})"
                            )

            except Exception as e:
                logger.error(f"Polymarket processing error: {e}")

        self._processed_count += 1
        return result

    async def _process_stock(
        self,
        headline: str,
        body: Optional[str],
        article: BenzingaNewsArticle,
    ) -> List[StockSignal]:
        """Process news for stock signals."""
        # Use existing stock processor
        signal = self.stock_processor.process_news(
            headline=headline,
            body=body or "",
            url=article.url,
            tickers=getattr(article, "tickers", None),
            source="benzinga",
            timestamp=getattr(article, "created", None),
            article_id=str(getattr(article, "id", "")) or None,
        )
        # Return as list for consistency
        return [signal] if signal else []

    async def _process_polymarket(
        self,
        headline: str,
        body: Optional[str],
    ) -> List[MarketMatchResult]:
        """Process news for Polymarket matches."""
        if not self.polymarket_matcher or not self._markets_cache:
            return []

        matches = self.polymarket_matcher.match_news_to_markets(
            headline=headline,
            body=body,
            markets=self._markets_cache,
        )

        return matches

    async def start_streaming(self, tickers: Optional[List[str]] = None):
        """
        Start streaming and processing news.

        Args:
            tickers: Optional list of tickers to filter
        """
        self._running = True
        logger.info(f"Starting unified processor in {self.config.mode.value} mode")

        # Initial market refresh
        await self._refresh_markets()

        try:
            async for article in self.benzinga.stream_news(tickers=tickers):
                if not self._running:
                    break

                logger.info(f"Processing: {article.title[:50]}...")
                result = await self.process_article(article)

                # Log results
                if result.stock_signals:
                    for sig in result.stock_signals:
                        logger.info(
                            f"  Stock Signal: {sig.catalyst_type.value} "
                            f"[{', '.join(sig.tickers)}] conf={sig.confidence}"
                        )

                if result.polymarket_matches:
                    for match in result.polymarket_matches:
                        logger.info(
                            f"  Polymarket Match: {match.market.slug} "
                            f"conf={match.confidence}% {match.suggested_outcome.value}"
                        )

        except asyncio.CancelledError:
            logger.info("Streaming cancelled")
        except Exception as e:
            logger.error(f"Streaming error: {e}")
        finally:
            self._running = False

    async def stop(self):
        """Stop the processor."""
        self._running = False
        logger.info(f"Processor stopped. Processed {self._processed_count} articles.")

    async def test_headline(
        self,
        headline: str,
        body: Optional[str] = None,
    ) -> UnifiedResult:
        """
        Test processing a headline without streaming.

        Args:
            headline: Test headline
            body: Optional body text

        Returns:
            UnifiedResult
        """
        # Create fake article
        from datetime import datetime

        article = BenzingaNewsArticle(
            id="test",
            title=headline,
            body=body or "",
            url="",
            created=datetime.utcnow(),
            updated=datetime.utcnow(),
            tickers=[],
            channels=[],
        )

        # Refresh markets for Polymarket
        await self._refresh_markets()

        return await self.process_article(article)

    def get_stats(self) -> Dict[str, Any]:
        """Get processing statistics."""
        stats = {
            "mode": self.config.mode.value,
            "dry_run": self.config.dry_run,
            "processed_count": self._processed_count,
            "running": self._running,
            "polymarket_markets_cached": len(self._markets_cache),
        }

        if self.polymarket_executor:
            stats["polymarket_exposure"] = self.polymarket_executor.get_exposure_summary()

        return stats


async def demo():
    """Demo the unified processor."""
    import os
    from dotenv import load_dotenv

    load_dotenv()

    # Get API keys from environment
    benzinga_key = os.getenv("BENZINGA_API_KEY", "")
    telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")
    telegram_chat = os.getenv("TELEGRAM_CHAT_ID")

    if not benzinga_key:
        print("BENZINGA_API_KEY not found in environment")
        print("\nRunning in test mode with sample headlines...\n")

        # Create processor with minimal config
        config = UnifiedConfig(
            mode=ProcessingMode.POLYMARKET_ONLY,
            dry_run=True,
        )

        processor = UnifiedNewsProcessor(
            benzinga_api_key="test",
            config=config,
        )

        # Test headlines
        test_headlines = [
            "Trump announces victory in Iowa caucuses",
            "Federal Reserve signals rate cut may come in March",
            "Bitcoin ETF finally approved by SEC after years of waiting",
            "Microsoft acquires Activision Blizzard for $69 billion",
            "FDA approves Eli Lilly's new Alzheimer's drug",
        ]

        print("Testing headlines against Polymarket:\n")
        for headline in test_headlines:
            result = await processor.test_headline(headline)

            print(f"Headline: {headline}")
            if result.polymarket_matches:
                print(f"  Matches found: {len(result.polymarket_matches)}")
                for m in result.polymarket_matches[:2]:
                    print(f"    - {m.market.question[:50]}...")
                    print(f"      Confidence: {m.confidence}%, {m.suggested_outcome.value}")
            else:
                print("  No matches")
            print()

        print(f"\nStats: {processor.get_stats()}")

    else:
        # Real API key available - run actual demo
        config = UnifiedConfig(
            mode=ProcessingMode.BOTH,
            dry_run=True,
            stock_min_confidence=60,
            polymarket_min_confidence=50,
        )

        processor = UnifiedNewsProcessor(
            benzinga_api_key=benzinga_key,
            telegram_token=telegram_token,
            telegram_chat_id=telegram_chat,
            config=config,
        )

        print("Starting unified processor...")
        print("Press Ctrl+C to stop\n")

        try:
            await processor.start_streaming()
        except KeyboardInterrupt:
            await processor.stop()


if __name__ == "__main__":
    asyncio.run(demo())
