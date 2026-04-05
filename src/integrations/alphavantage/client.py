"""
Alpha Vantage API client.

TEMPORARY: Using Alpha Vantage until Benzinga API key arrives.
Switch back to Benzinga when API is available.
"""

import asyncio
import aiohttp
import logging
from datetime import datetime, timedelta
from typing import List, Optional, Set, AsyncIterator, Dict, Any

from .models import AlphaVantageNews

logger = logging.getLogger(__name__)


class AlphaVantageClient:
    """
    Async client for Alpha Vantage News Sentiment API.

    NOTE: This is a TEMPORARY replacement for Benzinga.
    Alpha Vantage has rate limits (5 calls/min for free tier).
    """

    BASE_URL = "https://www.alphavantage.co/query"

    def __init__(
        self,
        api_key: str,
        poll_interval: int = 60,  # Longer interval due to rate limits
    ):
        """
        Initialize client.

        Args:
            api_key: Alpha Vantage API key
            poll_interval: Seconds between news polls (min 60 recommended)
        """
        self.api_key = api_key
        self.poll_interval = max(poll_interval, 30)  # At least 30 seconds
        self._session: Optional[aiohttp.ClientSession] = None
        self._seen_urls: Set[str] = set()

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create HTTP session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self):
        """Close HTTP session."""
        if self._session and not self._session.closed:
            await self._session.close()

    async def get_news(
        self,
        tickers: Optional[List[str]] = None,
        topics: Optional[List[str]] = None,
        limit: int = 50,
        time_from: Optional[datetime] = None,
    ) -> List[AlphaVantageNews]:
        """
        Fetch news articles.

        Args:
            tickers: Filter by tickers (e.g., ["AAPL", "MSFT"])
            topics: Filter by topics (e.g., ["technology", "earnings"])
            limit: Max articles to return (max 1000)
            time_from: Only articles after this time

        Returns:
            List of news articles
        """
        session = await self._get_session()

        params = {
            "function": "NEWS_SENTIMENT",
            "apikey": self.api_key,
            "limit": min(limit, 1000),
        }

        if tickers:
            params["tickers"] = ",".join(tickers)

        if topics:
            params["topics"] = ",".join(topics)

        if time_from:
            # Format: YYYYMMDDTHHMM
            params["time_from"] = time_from.strftime("%Y%m%dT%H%M")

        try:
            async with session.get(self.BASE_URL, params=params) as resp:
                if resp.status == 200:
                    data = await resp.json()

                    # Check for error
                    if "Error Message" in data:
                        logger.error(f"API Error: {data['Error Message']}")
                        return []

                    if "Note" in data:
                        logger.warning(f"API Note (rate limit?): {data['Note']}")
                        return []

                    feed = data.get("feed", [])
                    articles = [AlphaVantageNews.from_api(item) for item in feed]

                    logger.info(f"Fetched {len(articles)} articles from Alpha Vantage")
                    return articles
                else:
                    logger.error(f"API request failed: {resp.status}")
                    return []

        except Exception as e:
            logger.error(f"Error fetching news: {e}")
            return []

    async def stream_news(
        self,
        tickers: Optional[List[str]] = None,
        topics: Optional[List[str]] = None,
    ) -> AsyncIterator[AlphaVantageNews]:
        """
        Stream news articles (polls periodically).

        Args:
            tickers: Filter by tickers
            topics: Filter by topics

        Yields:
            New articles as they arrive
        """
        logger.info(
            f"Starting Alpha Vantage news stream "
            f"(poll interval: {self.poll_interval}s)"
        )

        # Track last fetch time for incremental updates
        last_fetch = datetime.utcnow() - timedelta(hours=1)

        while True:
            try:
                articles = await self.get_news(
                    tickers=tickers,
                    topics=topics,
                    limit=50,
                    time_from=last_fetch,
                )

                # Yield only new articles
                new_count = 0
                for article in articles:
                    if article.url not in self._seen_urls:
                        self._seen_urls.add(article.url)
                        new_count += 1
                        yield article

                if new_count > 0:
                    logger.info(f"Found {new_count} new articles")

                last_fetch = datetime.utcnow()

                # Keep seen URLs cache reasonable
                if len(self._seen_urls) > 5000:
                    self._seen_urls = set(list(self._seen_urls)[-2500:])

            except Exception as e:
                logger.error(f"Stream error: {e}")

            await asyncio.sleep(self.poll_interval)

    async def get_market_news(self, limit: int = 50) -> List[AlphaVantageNews]:
        """
        Get general market news (no ticker filter).

        Args:
            limit: Max articles

        Returns:
            List of market news
        """
        return await self.get_news(
            topics=["financial_markets", "economy_macro", "earnings"],
            limit=limit,
        )

    async def __aenter__(self):
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        await self.close()
