"""
Polymarket CLOB API Client.

Handles authentication, market data fetching, and order management.
"""

import asyncio
import hashlib
import hmac
import json
import time
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any, Tuple
from urllib.parse import urlencode

import aiohttp

from .models import (
    PolymarketMarket,
    PolymarketOrder,
    PolymarketPosition,
    PolymarketTrade,
    OrderBook,
    OrderBookLevel,
    TokenInfo,
    OrderSide,
    OrderType,
    OrderStatus,
)

logger = logging.getLogger(__name__)


class PolymarketClient:
    """
    Async client for Polymarket CLOB API.

    Supports both public and authenticated endpoints.
    """

    # API endpoints
    CLOB_BASE_URL = "https://clob.polymarket.com"
    GAMMA_BASE_URL = "https://gamma-api.polymarket.com"
    DATA_BASE_URL = "https://data-api.polymarket.com"

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        api_passphrase: Optional[str] = None,
        session: Optional[aiohttp.ClientSession] = None,
    ):
        """
        Initialize Polymarket client.

        Args:
            api_key: CLOB API key (for authenticated requests)
            api_secret: CLOB API secret
            api_passphrase: CLOB API passphrase
            session: Optional aiohttp session to reuse
        """
        self.api_key = api_key
        self.api_secret = api_secret
        self.api_passphrase = api_passphrase
        self._session = session
        self._owns_session = session is None

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create aiohttp session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        return self._session

    async def close(self):
        """Close the session if we own it."""
        if self._owns_session and self._session and not self._session.closed:
            await self._session.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    # =========================================================================
    # L2 Authentication (HMAC-SHA256)
    # =========================================================================

    def _create_l2_headers(
        self,
        method: str,
        request_path: str,
        body: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Create L2 authentication headers.

        Uses HMAC-SHA256 signature over timestamp + method + path + body.
        """
        if not all([self.api_key, self.api_secret, self.api_passphrase]):
            raise ValueError("API credentials required for authenticated requests")

        timestamp = str(int(time.time()))

        # Create message: timestamp + method + path + body
        message = timestamp + method.upper() + request_path
        if body:
            message += body

        # HMAC-SHA256 signature
        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            message.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        return {
            "POLY_API_KEY": self.api_key,
            "POLY_SIGNATURE": signature,
            "POLY_TIMESTAMP": timestamp,
            "POLY_PASSPHRASE": self.api_passphrase,
        }

    # =========================================================================
    # Public Endpoints - No Auth Required
    # =========================================================================

    async def get_markets(
        self,
        active: bool = True,
        closed: bool = False,
        limit: int = 100,
        offset: int = 0,
        order: str = "volume24hr",
        ascending: bool = False,
        tag: Optional[str] = None,
    ) -> List[PolymarketMarket]:
        """
        Fetch markets from Gamma API.

        Args:
            active: Only active markets
            closed: Include closed markets
            limit: Max results (default 100)
            offset: Pagination offset
            order: Sort field (volume24hr, liquidity, etc.)
            ascending: Sort direction
            tag: Filter by tag/category

        Returns:
            List of PolymarketMarket objects
        """
        session = await self._get_session()

        params = {
            "active": str(active).lower(),
            "closed": str(closed).lower(),
            "limit": limit,
            "offset": offset,
            "order": order,
            "ascending": str(ascending).lower(),
        }
        if tag:
            params["tag"] = tag

        url = f"{self.GAMMA_BASE_URL}/markets?{urlencode(params)}"

        try:
            async with session.get(url) as response:
                if response.status != 200:
                    logger.error(f"Failed to fetch markets: {response.status}")
                    return []

                data = await response.json()
                markets = []

                for item in data:
                    market = self._parse_market(item)
                    if market:
                        markets.append(market)

                logger.info(f"Fetched {len(markets)} markets from Gamma API")
                return markets

        except Exception as e:
            logger.error(f"Error fetching markets: {e}")
            return []

    async def get_market(self, condition_id: str) -> Optional[PolymarketMarket]:
        """
        Fetch single market by condition ID.

        Args:
            condition_id: Market condition ID

        Returns:
            PolymarketMarket or None
        """
        session = await self._get_session()
        url = f"{self.GAMMA_BASE_URL}/markets/{condition_id}"

        try:
            async with session.get(url) as response:
                if response.status != 200:
                    return None

                data = await response.json()
                return self._parse_market(data)

        except Exception as e:
            logger.error(f"Error fetching market {condition_id}: {e}")
            return None

    async def get_market_by_slug(self, slug: str) -> Optional[PolymarketMarket]:
        """
        Fetch market by slug.

        Args:
            slug: Market slug (e.g., "will-trump-win-2024")

        Returns:
            PolymarketMarket or None
        """
        session = await self._get_session()
        url = f"{self.GAMMA_BASE_URL}/markets?slug={slug}"

        try:
            async with session.get(url) as response:
                if response.status != 200:
                    return None

                data = await response.json()
                if data and len(data) > 0:
                    return self._parse_market(data[0])
                return None

        except Exception as e:
            logger.error(f"Error fetching market by slug {slug}: {e}")
            return None

    async def search_markets(
        self,
        query: str,
        limit: int = 20,
    ) -> List[PolymarketMarket]:
        """
        Search markets by keyword.

        NOTE: Gamma API doesn't have proper search, so we fetch active markets
        and filter locally by keyword matching.

        Args:
            query: Search query
            limit: Max results

        Returns:
            List of matching markets
        """
        # Fetch active markets (cached if possible)
        all_markets = await self._get_cached_markets()

        if not all_markets:
            return []

        # Local keyword search
        query_lower = query.lower()
        query_words = query_lower.split()

        matches = []
        for market in all_markets:
            question = market.question.lower()
            description = (market.description or "").lower()
            text = f"{question} {description}"

            # Check if query or any query word is in text
            if query_lower in text or any(w in text for w in query_words if len(w) > 2):
                matches.append(market)

        # Sort by relevance (exact match first, then by volume)
        def relevance_score(m):
            q = m.question.lower()
            score = 0
            if query_lower in q:
                score += 100
            for word in query_words:
                if word in q:
                    score += 10
            score += min(50, m.volume_24h / 10000)  # Volume bonus
            return -score

        matches.sort(key=relevance_score)
        return matches[:limit]

    async def _get_cached_markets(self) -> List[PolymarketMarket]:
        """Get markets with caching to avoid repeated API calls."""
        # Check cache
        if hasattr(self, '_market_cache') and self._market_cache:
            cache_time = getattr(self, '_market_cache_time', 0)
            if time.time() - cache_time < 300:  # 5 min cache
                return self._market_cache

        # Fetch fresh data - get 500 markets sorted by volume
        markets = []
        for offset in [0, 100, 200, 300, 400]:
            batch = await self.get_markets(
                active=True,
                closed=False,
                limit=100,
                offset=offset,
                order="volume24hr",
            )
            markets.extend(batch)
            if len(batch) < 100:
                break

        # Cache results
        self._market_cache = markets
        self._market_cache_time = time.time()

        logger.info(f"Cached {len(markets)} markets for search")
        return markets

    async def get_categories(self) -> List[str]:
        """
        Fetch available market categories/tags.

        Returns:
            List of category names
        """
        session = await self._get_session()
        url = f"{self.GAMMA_BASE_URL}/tags"

        try:
            async with session.get(url) as response:
                if response.status != 200:
                    return []

                data = await response.json()
                return [tag.get("label", tag.get("slug", "")) for tag in data]

        except Exception as e:
            logger.error(f"Error fetching categories: {e}")
            return []

    async def get_order_book(self, token_id: str) -> Optional[OrderBook]:
        """
        Fetch order book for a token.

        Args:
            token_id: Token ID (Yes or No outcome)

        Returns:
            OrderBook object
        """
        session = await self._get_session()
        url = f"{self.CLOB_BASE_URL}/book?token_id={token_id}"

        try:
            async with session.get(url) as response:
                if response.status != 200:
                    return None

                data = await response.json()

                bids = [
                    OrderBookLevel(price=float(b["price"]), size=float(b["size"]))
                    for b in data.get("bids", [])
                ]
                asks = [
                    OrderBookLevel(price=float(a["price"]), size=float(a["size"]))
                    for a in data.get("asks", [])
                ]

                return OrderBook(
                    token_id=token_id,
                    bids=sorted(bids, key=lambda x: -x.price),
                    asks=sorted(asks, key=lambda x: x.price),
                    timestamp=datetime.utcnow(),
                )

        except Exception as e:
            logger.error(f"Error fetching order book for {token_id}: {e}")
            return None

    async def get_price(self, token_id: str) -> Optional[Dict[str, float]]:
        """
        Fetch current price for a token.

        Args:
            token_id: Token ID

        Returns:
            Dict with bid, ask, last prices
        """
        session = await self._get_session()
        url = f"{self.CLOB_BASE_URL}/price?token_id={token_id}"

        try:
            async with session.get(url) as response:
                if response.status != 200:
                    return None

                return await response.json()

        except Exception as e:
            logger.error(f"Error fetching price for {token_id}: {e}")
            return None

    async def get_midpoint(self, token_id: str) -> Optional[float]:
        """
        Fetch midpoint price for a token.

        Args:
            token_id: Token ID

        Returns:
            Midpoint price
        """
        session = await self._get_session()
        url = f"{self.CLOB_BASE_URL}/midpoint?token_id={token_id}"

        try:
            async with session.get(url) as response:
                if response.status != 200:
                    return None

                data = await response.json()
                return float(data.get("mid", 0))

        except Exception as e:
            logger.error(f"Error fetching midpoint for {token_id}: {e}")
            return None

    async def get_spread(self, token_id: str) -> Optional[float]:
        """
        Fetch bid-ask spread for a token.

        Args:
            token_id: Token ID

        Returns:
            Spread value
        """
        session = await self._get_session()
        url = f"{self.CLOB_BASE_URL}/spread?token_id={token_id}"

        try:
            async with session.get(url) as response:
                if response.status != 200:
                    return None

                data = await response.json()
                return float(data.get("spread", 0))

        except Exception as e:
            logger.error(f"Error fetching spread for {token_id}: {e}")
            return None

    # =========================================================================
    # Authenticated Endpoints
    # =========================================================================

    async def get_api_keys(self) -> List[Dict[str, Any]]:
        """
        Get user's API keys.

        Returns:
            List of API key info
        """
        if not self.api_key:
            raise ValueError("API credentials required")

        session = await self._get_session()
        request_path = "/auth/api-keys"
        headers = self._create_l2_headers("GET", request_path)

        try:
            async with session.get(
                f"{self.CLOB_BASE_URL}{request_path}",
                headers=headers,
            ) as response:
                if response.status != 200:
                    return []
                return await response.json()

        except Exception as e:
            logger.error(f"Error fetching API keys: {e}")
            return []

    async def get_open_orders(
        self,
        market: Optional[str] = None,
    ) -> List[PolymarketOrder]:
        """
        Get user's open orders.

        Args:
            market: Optional market condition ID to filter

        Returns:
            List of open orders
        """
        if not self.api_key:
            raise ValueError("API credentials required")

        session = await self._get_session()
        request_path = "/orders"
        if market:
            request_path += f"?market={market}"

        headers = self._create_l2_headers("GET", request_path)

        try:
            async with session.get(
                f"{self.CLOB_BASE_URL}{request_path}",
                headers=headers,
            ) as response:
                if response.status != 200:
                    return []

                data = await response.json()
                return [self._parse_order(item) for item in data if item]

        except Exception as e:
            logger.error(f"Error fetching open orders: {e}")
            return []

    async def get_order(self, order_id: str) -> Optional[PolymarketOrder]:
        """
        Get single order by ID.

        Args:
            order_id: Order ID

        Returns:
            Order or None
        """
        if not self.api_key:
            raise ValueError("API credentials required")

        session = await self._get_session()
        request_path = f"/order/{order_id}"
        headers = self._create_l2_headers("GET", request_path)

        try:
            async with session.get(
                f"{self.CLOB_BASE_URL}{request_path}",
                headers=headers,
            ) as response:
                if response.status != 200:
                    return None

                data = await response.json()
                return self._parse_order(data)

        except Exception as e:
            logger.error(f"Error fetching order {order_id}: {e}")
            return None

    async def place_order(self, order: PolymarketOrder) -> Optional[str]:
        """
        Place a signed order.

        Args:
            order: Signed order to place

        Returns:
            Order ID if successful
        """
        if not self.api_key:
            raise ValueError("API credentials required")

        if not order.signature:
            raise ValueError("Order must be signed")

        session = await self._get_session()
        request_path = "/order"

        body = json.dumps({"order": order.to_signed_order_dict(), "orderType": order.order_type.value})
        headers = self._create_l2_headers("POST", request_path, body)
        headers["Content-Type"] = "application/json"

        try:
            async with session.post(
                f"{self.CLOB_BASE_URL}{request_path}",
                headers=headers,
                data=body,
            ) as response:
                data = await response.json()

                if response.status != 200:
                    logger.error(f"Failed to place order: {data}")
                    return None

                order_id = data.get("orderID")
                logger.info(f"Order placed: {order_id}")
                return order_id

        except Exception as e:
            logger.error(f"Error placing order: {e}")
            return None

    async def cancel_order(self, order_id: str) -> bool:
        """
        Cancel an order.

        Args:
            order_id: Order ID to cancel

        Returns:
            True if successful
        """
        if not self.api_key:
            raise ValueError("API credentials required")

        session = await self._get_session()
        request_path = "/order"

        body = json.dumps({"orderID": order_id})
        headers = self._create_l2_headers("DELETE", request_path, body)
        headers["Content-Type"] = "application/json"

        try:
            async with session.delete(
                f"{self.CLOB_BASE_URL}{request_path}",
                headers=headers,
                data=body,
            ) as response:
                if response.status == 200:
                    logger.info(f"Order cancelled: {order_id}")
                    return True

                data = await response.json()
                logger.error(f"Failed to cancel order: {data}")
                return False

        except Exception as e:
            logger.error(f"Error cancelling order: {e}")
            return False

    async def cancel_all_orders(self) -> bool:
        """
        Cancel all open orders.

        Returns:
            True if successful
        """
        if not self.api_key:
            raise ValueError("API credentials required")

        session = await self._get_session()
        request_path = "/cancel-all"
        headers = self._create_l2_headers("DELETE", request_path)

        try:
            async with session.delete(
                f"{self.CLOB_BASE_URL}{request_path}",
                headers=headers,
            ) as response:
                if response.status == 200:
                    logger.info("All orders cancelled")
                    return True

                data = await response.json()
                logger.error(f"Failed to cancel all orders: {data}")
                return False

        except Exception as e:
            logger.error(f"Error cancelling all orders: {e}")
            return False

    async def get_trades(
        self,
        maker_address: Optional[str] = None,
        market: Optional[str] = None,
        limit: int = 100,
    ) -> List[PolymarketTrade]:
        """
        Get user's trade history.

        Args:
            maker_address: Filter by maker address
            market: Filter by market
            limit: Max results

        Returns:
            List of trades
        """
        if not self.api_key:
            raise ValueError("API credentials required")

        session = await self._get_session()

        params = {"limit": limit}
        if maker_address:
            params["maker_address"] = maker_address
        if market:
            params["market"] = market

        request_path = f"/trades?{urlencode(params)}"
        headers = self._create_l2_headers("GET", request_path)

        try:
            async with session.get(
                f"{self.CLOB_BASE_URL}{request_path}",
                headers=headers,
            ) as response:
                if response.status != 200:
                    return []

                data = await response.json()
                return [self._parse_trade(item) for item in data if item]

        except Exception as e:
            logger.error(f"Error fetching trades: {e}")
            return []

    # =========================================================================
    # Data API Endpoints
    # =========================================================================

    async def get_positions(self, address: str) -> List[PolymarketPosition]:
        """
        Get positions for an address.

        Args:
            address: Wallet address

        Returns:
            List of positions
        """
        session = await self._get_session()
        url = f"{self.DATA_BASE_URL}/positions?user={address}"

        try:
            async with session.get(url) as response:
                if response.status != 200:
                    return []

                data = await response.json()
                return [self._parse_position(item) for item in data if item]

        except Exception as e:
            logger.error(f"Error fetching positions: {e}")
            return []

    # =========================================================================
    # Helpers
    # =========================================================================

    def _parse_market(self, data: Dict[str, Any]) -> Optional[PolymarketMarket]:
        """Parse market data from API response."""
        try:
            # Parse tokens - API returns these as JSON strings
            tokens = []
            clob_token_ids_raw = data.get("clobTokenIds", "[]")
            outcomes_raw = data.get("outcomes", "[]")
            outcome_prices_raw = data.get("outcomePrices", "[]")

            # Handle both string and list formats
            if isinstance(clob_token_ids_raw, str):
                clob_token_ids = json.loads(clob_token_ids_raw)
            else:
                clob_token_ids = clob_token_ids_raw or []

            if isinstance(outcomes_raw, str):
                outcomes = json.loads(outcomes_raw)
            else:
                outcomes = outcomes_raw or []

            if isinstance(outcome_prices_raw, str):
                outcome_prices = json.loads(outcome_prices_raw)
            else:
                outcome_prices = outcome_prices_raw or []

            for i, token_id in enumerate(clob_token_ids):
                outcome = outcomes[i] if i < len(outcomes) else f"Outcome {i}"
                price = float(outcome_prices[i]) if i < len(outcome_prices) else 0.0
                tokens.append(TokenInfo(token_id=token_id, outcome=outcome, price=price))

            # Parse outcome prices dict
            prices_dict = {}
            for i, outcome in enumerate(outcomes):
                if i < len(outcome_prices):
                    prices_dict[outcome] = float(outcome_prices[i])

            # Parse timestamps
            end_date = None
            if data.get("endDate"):
                try:
                    end_date = datetime.fromisoformat(data["endDate"].replace("Z", "+00:00"))
                except (ValueError, AttributeError):
                    pass

            created_at = None
            if data.get("createdAt"):
                try:
                    created_at = datetime.fromisoformat(data["createdAt"].replace("Z", "+00:00"))
                except (ValueError, AttributeError):
                    pass

            return PolymarketMarket(
                condition_id=data.get("conditionId", ""),
                question_id=data.get("questionId", ""),
                slug=data.get("slug", ""),
                question=data.get("question", ""),
                description=data.get("description", ""),
                category=data.get("category", data.get("groupSlug", "")),
                tokens=tokens,
                active=data.get("active", True),
                closed=data.get("closed", False),
                accepting_orders=data.get("acceptingOrders", True),
                volume=float(data.get("volume", 0) or 0),
                volume_24h=float(data.get("volume24hr", 0) or 0),
                liquidity=float(data.get("liquidity", 0) or 0),
                outcome_prices=prices_dict,
                best_bid=float(data.get("bestBid", 0) or 0),
                best_ask=float(data.get("bestAsk", 0) or 0),
                spread=float(data.get("spread", 0) or 0),
                end_date=end_date,
                created_at=created_at,
                tags=data.get("tags", []) or [],
                market_maker_address=data.get("marketMakerAddress"),
                raw_data=data,
            )

        except Exception as e:
            logger.error(f"Error parsing market: {e}")
            return None

    def _parse_order(self, data: Dict[str, Any]) -> PolymarketOrder:
        """Parse order data from API response."""
        return PolymarketOrder(
            order_id=data.get("id"),
            token_id=data.get("asset_id", data.get("tokenId", "")),
            side=OrderSide(data.get("side", "BUY")),
            price=float(data.get("price", 0)),
            size=float(data.get("original_size", data.get("size", 0))),
            size_matched=float(data.get("size_matched", 0)),
            status=OrderStatus(data.get("status", "LIVE")),
            order_type=OrderType(data.get("type", "GTC")),
            created_at=datetime.fromisoformat(data["created_at"].replace("Z", "+00:00"))
            if data.get("created_at")
            else None,
        )

    def _parse_trade(self, data: Dict[str, Any]) -> PolymarketTrade:
        """Parse trade data from API response."""
        return PolymarketTrade(
            trade_id=data.get("id", ""),
            token_id=data.get("asset_id", ""),
            side=OrderSide(data.get("side", "BUY")),
            price=float(data.get("price", 0)),
            size=float(data.get("size", 0)),
            fee=float(data.get("fee", 0)),
            fee_rate_bps=int(data.get("fee_rate_bps", 0)),
            timestamp=datetime.fromisoformat(data["match_time"].replace("Z", "+00:00"))
            if data.get("match_time")
            else None,
            order_id=data.get("maker_order_id"),
            transaction_hash=data.get("transaction_hash"),
        )

    def _parse_position(self, data: Dict[str, Any]) -> PolymarketPosition:
        """Parse position data from API response."""
        return PolymarketPosition(
            condition_id=data.get("conditionId", ""),
            market_slug=data.get("slug", ""),
            question=data.get("title", ""),
            outcome=data.get("outcome", ""),
            token_id=data.get("assetId", ""),
            size=float(data.get("size", 0)),
            avg_price=float(data.get("avgPrice", 0)),
            current_price=float(data.get("curPrice", 0)),
            realized_pnl=float(data.get("realizedPnl", 0)),
        )


async def test_client():
    """Test the Polymarket client with public endpoints."""
    async with PolymarketClient() as client:
        print("\n=== Testing Polymarket Client ===\n")

        # Test categories
        print("Fetching categories...")
        categories = await client.get_categories()
        print(f"Found {len(categories)} categories: {categories[:10]}...")

        # Test markets
        print("\nFetching top markets by volume...")
        markets = await client.get_markets(limit=10)

        for market in markets[:5]:
            print(f"\n{market}")
            print(f"  Volume 24h: ${market.volume_24h:,.0f}")
            print(f"  Liquidity: ${market.liquidity:,.0f}")
            print(f"  Category: {market.category}")

            # Get order book for first token
            if market.yes_token_id:
                book = await client.get_order_book(market.yes_token_id)
                if book:
                    print(f"  Order Book - Best Bid: {book.best_bid}, Best Ask: {book.best_ask}")

        # Test search
        print("\n\nSearching for 'Trump'...")
        results = await client.search_markets("Trump", limit=5)
        for r in results:
            print(f"  - {r.question[:60]}... (Yes: {r.yes_price:.2f})")


if __name__ == "__main__":
    asyncio.run(test_client())
