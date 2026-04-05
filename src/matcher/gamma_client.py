"""
Polymarket Gamma API Client.

Fetches market metadata for indexing.
This is JOB 1: Metadata indexer (runs every 5-15 minutes).

Gamma API provides:
- Market questions
- CLOB token IDs
- Liquidity, volume
- Resolution dates
- Tags (sometimes contains tickers)

Note: Does NOT provide real-time prices.
Use CLOB API or WebSocket for live prices.
"""

import asyncio
import json
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
from dataclasses import dataclass

import httpx

from .schemas import MarketIndex, EventKey, Category
from .market_parser import parse_market_question

logger = logging.getLogger(__name__)

# Gamma API base URL
GAMMA_API_BASE = "https://gamma-api.polymarket.com"

# Rate limiting
MAX_REQUESTS_PER_MINUTE = 60
REQUEST_DELAY = 1.0  # seconds between requests


@dataclass
class GammaMarket:
    """Raw market data from Gamma API."""
    condition_id: str
    question: str
    slug: str
    description: Optional[str]
    outcomes: List[str]
    outcome_prices: List[str]
    clob_token_ids: List[str]
    volume: float
    liquidity: float
    end_date: Optional[datetime]
    active: bool
    closed: bool
    category: Optional[str]
    tags: List[str]


class GammaClient:
    """
    Polymarket Gamma API client for market discovery.

    Usage:
        client = GammaClient()
        markets = await client.get_active_markets()
        earnings_markets = await client.search_markets("earnings")
    """

    def __init__(self, timeout: float = 30.0):
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None
        self._last_request_time: float = 0

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=self.timeout,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "StockTrading-Bot/1.0"
                }
            )
        return self._client

    async def close(self):
        """Close HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None

    async def _rate_limit(self):
        """Enforce rate limiting."""
        now = asyncio.get_event_loop().time()
        elapsed = now - self._last_request_time
        if elapsed < REQUEST_DELAY:
            await asyncio.sleep(REQUEST_DELAY - elapsed)
        self._last_request_time = asyncio.get_event_loop().time()

    async def _request(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict]:
        """Make API request with rate limiting."""
        await self._rate_limit()

        client = await self._get_client()
        url = f"{GAMMA_API_BASE}{endpoint}"

        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            logger.error(f"HTTP error {e.response.status_code} for {url}: {e}")
            return None
        except httpx.RequestError as e:
            logger.error(f"Request error for {url}: {e}")
            return None

    def _parse_market(self, data: Dict) -> Optional[GammaMarket]:
        """Parse raw API response into GammaMarket."""
        try:
            # Parse end date
            end_date = None
            if data.get("endDate"):
                try:
                    end_date = datetime.fromisoformat(
                        data["endDate"].replace("Z", "+00:00")
                    )
                except (ValueError, TypeError):
                    pass

            # Parse CLOB token IDs
            clob_token_ids = []
            if data.get("clobTokenIds"):
                raw_ids = data["clobTokenIds"]
                # Gamma sometimes returns `clobTokenIds` as a JSON-encoded string
                # like '["id1","id2"]'. If we treat it as a list, we'd index
                # single characters ('[', '"', ...) and corrupt the DB.
                if isinstance(raw_ids, str):
                    try:
                        raw_ids = json.loads(raw_ids)
                    except Exception:
                        raw_ids = []

                if isinstance(raw_ids, list):
                    for item in raw_ids:
                        if isinstance(item, str):
                            item = item.strip()
                            if item:
                                clob_token_ids.append(item)
                        elif isinstance(item, (int, float)):
                            clob_token_ids.append(str(item))
                        elif isinstance(item, dict):
                            for key in ("token_id", "id", "asset_id"):
                                value = item.get(key)
                                if value:
                                    clob_token_ids.append(str(value))
                                    break
                elif isinstance(raw_ids, dict):
                    for key in ("yes", "no"):
                        value = raw_ids.get(key)
                        if value:
                            clob_token_ids.append(str(value))
            elif data.get("tokens"):
                # Alternative format
                for token in data["tokens"]:
                    if token.get("token_id"):
                        clob_token_ids.append(token["token_id"])

            return GammaMarket(
                condition_id=data.get("conditionId", data.get("id", "")),
                question=data.get("question", ""),
                slug=data.get("slug", ""),
                description=data.get("description"),
                outcomes=data.get("outcomes", ["Yes", "No"]),
                outcome_prices=data.get("outcomePrices", []),
                clob_token_ids=clob_token_ids,
                volume=float(data.get("volume", 0) or 0),
                liquidity=float(data.get("liquidity", 0) or 0),
                end_date=end_date,
                active=data.get("active", True),
                closed=data.get("closed", False),
                category=data.get("category"),
                tags=data.get("tags", []),
            )
        except Exception as e:
            logger.error(f"Error parsing market: {e}")
            return None

    def _to_market_index(self, gamma: GammaMarket) -> Optional[MarketIndex]:
        """Convert GammaMarket to MarketIndex with parsed EventKey."""
        if not gamma.question or not gamma.condition_id:
            return None

        # Need at least 2 CLOB token IDs (YES and NO)
        clob_yes = gamma.clob_token_ids[0] if len(gamma.clob_token_ids) > 0 else ""
        clob_no = gamma.clob_token_ids[1] if len(gamma.clob_token_ids) > 1 else ""

        # Parse the market question into EventKey
        event_key = parse_market_question(gamma.question)

        # Add tickers from tags if not in event_key
        if event_key and gamma.tags:
            for tag in gamma.tags:
                tag_upper = tag.upper()
                if len(tag_upper) <= 5 and tag_upper.isalpha():
                    if tag_upper not in event_key.tickers:
                        event_key.tickers.append(tag_upper)

        # Parse outcome prices
        yes_price = None
        no_price = None
        if len(gamma.outcome_prices) >= 2:
            try:
                yes_price = float(gamma.outcome_prices[0])
                no_price = float(gamma.outcome_prices[1])
            except (ValueError, TypeError):
                pass

        return MarketIndex(
            market_id=gamma.condition_id,
            clob_token_id_yes=clob_yes,
            clob_token_id_no=clob_no,
            question=gamma.question,
            slug=gamma.slug,
            description=gamma.description,
            event_key=event_key,
            liquidity=gamma.liquidity,
            volume_24h=0.0,  # Not provided by Gamma
            volume_total=gamma.volume,
            resolution_date=gamma.end_date,
            active=gamma.active,
            closed=gamma.closed,
            yes_price=yes_price,
            no_price=no_price,
            indexed_at=datetime.now(),
            parse_success=event_key is not None,
        )

    async def get_market(self, condition_id: str) -> Optional[MarketIndex]:
        """Get a single market by condition ID."""
        data = await self._request(f"/markets/{condition_id}")
        if not data:
            return None

        gamma = self._parse_market(data)
        if not gamma:
            return None

        return self._to_market_index(gamma)

    async def get_markets(
        self,
        active: Optional[bool] = True,
        closed: Optional[bool] = False,
        limit: int = 100,
        offset: int = 0,
    ) -> List[MarketIndex]:
        """
        Get markets with filtering.

        Args:
            active: Filter by active status
            closed: Filter by closed status
            limit: Number of markets to return (max 100)
            offset: Pagination offset

        Returns:
            List of MarketIndex objects
        """
        params = {
            "limit": min(limit, 100),
            "offset": offset,
        }

        if active is not None:
            params["active"] = str(active).lower()
        if closed is not None:
            params["closed"] = str(closed).lower()

        data = await self._request("/markets", params)
        if not data:
            return []

        # API returns list directly or wrapped in "markets"
        markets_data = data if isinstance(data, list) else data.get("markets", [])

        results = []
        for market_data in markets_data:
            gamma = self._parse_market(market_data)
            if gamma:
                market_index = self._to_market_index(gamma)
                if market_index:
                    results.append(market_index)

        return results

    async def get_all_active_markets(self, max_markets: int = 1000) -> List[MarketIndex]:
        """
        Get all active markets with pagination.

        Args:
            max_markets: Maximum number of markets to fetch

        Returns:
            List of all active MarketIndex objects
        """
        all_markets = []
        offset = 0
        batch_size = 100

        while len(all_markets) < max_markets:
            batch = await self.get_markets(
                active=True,
                closed=False,
                limit=batch_size,
                offset=offset,
            )

            if not batch:
                break

            all_markets.extend(batch)
            offset += batch_size

            logger.info(f"Fetched {len(all_markets)} markets...")

            # Check if we got less than requested (end of data)
            if len(batch) < batch_size:
                break

        logger.info(f"Total active markets fetched: {len(all_markets)}")
        return all_markets

    async def search_markets(
        self,
        query: str,
        limit: int = 50
    ) -> List[MarketIndex]:
        """
        Search markets by query string.

        Note: Gamma API search may be limited.
        Consider using get_all_active_markets + local filtering.
        """
        params = {
            "limit": limit,
            "_q": query,  # Search parameter (may vary)
        }

        data = await self._request("/markets", params)
        if not data:
            return []

        markets_data = data if isinstance(data, list) else data.get("markets", [])

        results = []
        for market_data in markets_data:
            gamma = self._parse_market(market_data)
            if gamma:
                market_index = self._to_market_index(gamma)
                if market_index:
                    results.append(market_index)

        return results

    async def get_markets_by_ticker(
        self,
        ticker: str,
        all_markets: Optional[List[MarketIndex]] = None
    ) -> List[MarketIndex]:
        """
        Find markets related to a ticker.

        Args:
            ticker: Stock ticker (e.g., "AAPL", "NVDA")
            all_markets: Pre-fetched markets to search (faster)

        Returns:
            Markets mentioning the ticker
        """
        ticker_upper = ticker.upper()

        if all_markets is None:
            all_markets = await self.get_all_active_markets()

        results = []
        for market in all_markets:
            # Check parsed tickers
            if market.event_key and ticker_upper in market.event_key.tickers:
                results.append(market)
                continue

            # Check question text
            if ticker_upper in market.question.upper():
                results.append(market)
                continue

            # Check description
            if market.description and ticker_upper in market.description.upper():
                results.append(market)

        return results

    async def get_earnings_markets(
        self,
        all_markets: Optional[List[MarketIndex]] = None
    ) -> List[MarketIndex]:
        """
        Get all earnings-related markets.

        Returns markets where event_key.category == EARNINGS
        or question contains earnings keywords.
        """
        if all_markets is None:
            all_markets = await self.get_all_active_markets()

        results = []
        earnings_keywords = ["earnings", "eps", "beat", "miss", "quarterly", "q1", "q2", "q3", "q4"]

        for market in all_markets:
            # Check parsed category
            if market.event_key and market.event_key.category == Category.EARNINGS:
                results.append(market)
                continue

            # Check question text
            question_lower = market.question.lower()
            if any(kw in question_lower for kw in earnings_keywords):
                results.append(market)

        return results

    async def get_market_prices_history(
        self,
        clob_token_id: str,
        start_ts: Optional[int] = None,
        end_ts: Optional[int] = None,
        interval: str = "1h",
    ) -> List[Dict]:
        """
        Get historical prices for a token.

        Args:
            clob_token_id: The CLOB token ID
            start_ts: Start timestamp (Unix seconds)
            end_ts: End timestamp (Unix seconds)
            interval: Candle interval (1m, 5m, 1h, 1d)

        Returns:
            List of price candles
        """
        params = {
            "market": clob_token_id,
            "interval": interval,
        }

        if start_ts:
            params["startTs"] = start_ts
        if end_ts:
            params["endTs"] = end_ts

        data = await self._request("/prices-history", params)
        if not data:
            return []

        return data.get("history", [])


# Convenience functions
async def fetch_all_markets() -> List[MarketIndex]:
    """Fetch all active markets."""
    client = GammaClient()
    try:
        return await client.get_all_active_markets()
    finally:
        await client.close()


async def fetch_earnings_markets() -> List[MarketIndex]:
    """Fetch all earnings-related markets."""
    client = GammaClient()
    try:
        return await client.get_earnings_markets()
    finally:
        await client.close()


async def fetch_markets_for_ticker(ticker: str) -> List[MarketIndex]:
    """Fetch markets for a specific ticker."""
    client = GammaClient()
    try:
        return await client.get_markets_by_ticker(ticker)
    finally:
        await client.close()


# Test
async def _test_gamma_client():
    """Test the Gamma client."""
    client = GammaClient()

    try:
        print("Fetching active markets...")
        markets = await client.get_markets(limit=10)
        print(f"Got {len(markets)} markets")

        for m in markets[:3]:
            print(f"\n{m.question}")
            print(f"  ID: {m.market_id[:20]}...")
            print(f"  Liquidity: ${m.liquidity:,.0f}")
            if m.event_key:
                print(f"  Category: {m.event_key.category}")
                print(f"  Tickers: {m.event_key.tickers}")
                print(f"  yes_means: {m.event_key.yes_means}")

        print("\n--- Searching for earnings markets ---")
        earnings = await client.get_earnings_markets(markets)
        print(f"Found {len(earnings)} earnings markets")

    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(_test_gamma_client())
