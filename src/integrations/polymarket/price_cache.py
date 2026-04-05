"""
Polymarket Real-time Price Cache via WebSocket.

Maintains WebSocket connection to Polymarket CLOB for real-time price updates.
Reduces latency by ~100-300ms by avoiding REST API calls for prices.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, Optional, Set, List
from dataclasses import dataclass, field
from collections import deque

from .websocket_handler import PolymarketWebSocket, OrderBook

logger = logging.getLogger(__name__)


@dataclass
class CachedPrice:
    """Cached price data for a token."""
    token_id: str
    best_bid: float
    best_ask: float
    mid_price: float
    spread: float
    last_trade_price: Optional[float] = None
    timestamp: datetime = field(default_factory=datetime.utcnow)

    @property
    def age_ms(self) -> float:
        """Age of this price in milliseconds."""
        return (datetime.utcnow() - self.timestamp).total_seconds() * 1000

    @property
    def is_stale(self) -> bool:
        """Price older than 5 seconds is considered stale."""
        return self.age_ms > 5000


class PolymarketPriceCache:
    """
    Real-time price cache using WebSocket.

    Usage:
        cache = PolymarketPriceCache()
        await cache.start()

        # Subscribe to markets you care about
        await cache.subscribe_token("token_id_here")

        # Get cached price (returns None if not subscribed)
        price = cache.get_price("token_id_here")

        # Or get with fallback
        price = cache.get_best_ask("token_id", fallback=0.50)
    """

    # High-volume political/crypto markets to pre-subscribe
    HOT_KEYWORDS = [
        'trump', 'biden', 'bitcoin', 'btc', 'ethereum', 'eth',
        'federal reserve', 'fed', 'interest rate', 'recession',
        'elon', 'musk', 'spacex', 'tesla'
    ]

    def __init__(self, max_subscriptions: int = 100):
        """
        Initialize price cache.

        Args:
            max_subscriptions: Maximum tokens to subscribe to
        """
        self._ws = PolymarketWebSocket()
        self._prices: Dict[str, CachedPrice] = {}
        self._subscribed_tokens: Set[str] = set()
        self._subscription_order = deque()
        self._max_subscriptions = max_subscriptions
        self._running = False
        self._listen_task: Optional[asyncio.Task] = None

        # Stats
        self._updates_received = 0
        self._cache_hits = 0
        self._cache_misses = 0

        # Register callbacks
        self._ws.on_book_update(self._handle_book_update)
        self._ws.on_price_change(self._handle_price_change)
        self._ws.on_connected(self._on_connected)
        self._ws.on_disconnected(self._on_disconnected)

    async def start(self):
        """Start WebSocket connection and listener."""
        if self._running:
            return

        try:
            await self._ws.connect()
            self._running = True
            self._listen_task = asyncio.create_task(self._listen_forever())
            logger.info("[PriceCache] WebSocket started")
        except Exception as e:
            logger.error(f"[PriceCache] Failed to start: {e}")
            raise

    async def stop(self):
        """Stop WebSocket connection."""
        self._running = False

        if self._listen_task:
            self._listen_task.cancel()
            try:
                await self._listen_task
            except asyncio.CancelledError:
                pass

        await self._ws.disconnect()
        logger.info("[PriceCache] WebSocket stopped")

    async def subscribe_token(self, token_id: str):
        """
        Subscribe to real-time updates for a token.

        Args:
            token_id: CLOB token ID (yes or no token)
        """
        if token_id is None:
            return
        token_id = str(token_id).strip()
        if not token_id or len(token_id) < 3:
            return

        if token_id in self._subscribed_tokens:
            return

        if len(self._subscribed_tokens) >= self._max_subscriptions:
            # Remove oldest subscription (FIFO)
            while self._subscription_order and self._subscription_order[0] not in self._subscribed_tokens:
                self._subscription_order.popleft()
            oldest = self._subscription_order.popleft() if self._subscription_order else next(iter(self._subscribed_tokens))
            await self._ws.unsubscribe_token(oldest)
            self._subscribed_tokens.discard(oldest)
            self._prices.pop(oldest, None)

        await self._ws.subscribe_token(token_id)
        self._subscribed_tokens.add(token_id)
        self._subscription_order.append(token_id)
        logger.debug(f"[PriceCache] Subscribed to {token_id[:20]}...")

    async def subscribe_market(self, yes_token: str, no_token: str):
        """
        Subscribe to both tokens of a market.

        Args:
            yes_token: CLOB token ID for YES outcome
            no_token: CLOB token ID for NO outcome
        """
        if yes_token:
            await self.subscribe_token(yes_token)
        if no_token:
            await self.subscribe_token(no_token)

    async def subscribe_hot_markets(self, markets: List[dict]):
        """
        Subscribe to high-volume/relevant markets.

        Args:
            markets: List of market dicts with 'question', 'clob_token_id_yes', 'clob_token_id_no'
        """
        target_new = max(0, self._max_subscriptions // 2)
        new_subscribed = 0
        for market in markets:
            if new_subscribed >= target_new:
                break

            question = (market.get('question') or '').lower()

            # Check if this is a "hot" market
            is_hot = any(kw in question for kw in self.HOT_KEYWORDS)

            if is_hot:
                yes_id = market.get('clob_token_id_yes')
                no_id = market.get('clob_token_id_no')
                yes_id = str(yes_id).strip() if yes_id is not None else ""
                no_id = str(no_id).strip() if no_id is not None else ""

                if yes_id and yes_id not in self._subscribed_tokens:
                    await self.subscribe_token(yes_id)
                    if yes_id in self._subscribed_tokens:
                        new_subscribed += 1
                if no_id and no_id not in self._subscribed_tokens and new_subscribed < target_new:
                    await self.subscribe_token(no_id)
                    if no_id in self._subscribed_tokens:
                        new_subscribed += 1

        logger.info(
            f"[PriceCache] Subscribed to {new_subscribed} hot market tokens "
            f"(total {len(self._subscribed_tokens)})"
        )

    def get_price(self, token_id: str) -> Optional[CachedPrice]:
        """
        Get cached price for a token.

        Args:
            token_id: CLOB token ID

        Returns:
            CachedPrice or None if not cached/stale
        """
        cached = self._prices.get(token_id)

        if cached and not cached.is_stale:
            self._cache_hits += 1
            return cached

        self._cache_misses += 1
        return None

    def get_best_ask(self, token_id: str, fallback: Optional[float] = None) -> Optional[float]:
        """
        Get best ask price (what you pay to buy).

        Args:
            token_id: CLOB token ID
            fallback: Value to return if no cache

        Returns:
            Best ask price or fallback
        """
        cached = self.get_price(token_id)
        if cached:
            return cached.best_ask
        return fallback

    def get_best_bid(self, token_id: str, fallback: Optional[float] = None) -> Optional[float]:
        """
        Get best bid price (what you get to sell).

        Args:
            token_id: CLOB token ID
            fallback: Value to return if no cache

        Returns:
            Best bid price or fallback
        """
        cached = self.get_price(token_id)
        if cached:
            return cached.best_bid
        return fallback

    def get_mid_price(self, token_id: str, fallback: Optional[float] = None) -> Optional[float]:
        """
        Get mid price (average of bid/ask).

        Args:
            token_id: CLOB token ID
            fallback: Value to return if no cache

        Returns:
            Mid price or fallback
        """
        cached = self.get_price(token_id)
        if cached:
            return cached.mid_price
        return fallback

    def _handle_book_update(self, token_id: str, book: OrderBook):
        """Handle orderbook update from WebSocket."""
        self._updates_received += 1

        best_bid = book.bids[0].price if book.bids else 0.0
        best_ask = book.asks[0].price if book.asks else 1.0

        # Sanity check
        if best_ask <= best_bid:
            best_ask = best_bid + 0.01

        mid_price = (best_bid + best_ask) / 2
        spread = best_ask - best_bid

        self._prices[token_id] = CachedPrice(
            token_id=token_id,
            best_bid=best_bid,
            best_ask=best_ask,
            mid_price=mid_price,
            spread=spread,
            timestamp=datetime.utcnow(),
        )

    def _handle_price_change(self, token_id: str, price_data: dict):
        """Handle price change from WebSocket."""
        self._updates_received += 1

        # Update last trade price if we have cached price
        cached = self._prices.get(token_id)
        if cached:
            cached.last_trade_price = price_data.get('price')
            cached.timestamp = datetime.utcnow()

    def _on_connected(self):
        """Handle WebSocket connected."""
        logger.info("[PriceCache] WebSocket connected")

    def _on_disconnected(self):
        """Handle WebSocket disconnected."""
        info = {}
        try:
            info = self._ws.last_disconnect_info or {}
        except Exception:
            info = {}

        close_code = info.get("close_code")
        close_reason = info.get("close_reason")
        exc = info.get("exception")

        normal_codes = {1000, 1001}
        level = logger.info if (isinstance(close_code, int) and close_code in normal_codes and not exc) else logger.warning

        extras = []
        if close_code is not None:
            extras.append(f"code={close_code}")
        if close_reason:
            extras.append(f"reason={close_reason}")
        if exc:
            extras.append(f"err={exc}")

        suffix = f" ({', '.join(extras)})" if extras else ""
        level(f"[PriceCache] WebSocket disconnected{suffix}")

    async def _listen_forever(self):
        """Listen and automatically reconnect on disconnect."""
        backoff_s = 1.0
        max_backoff_s = 30.0

        while self._running:
            try:
                await self._ws.listen()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"[PriceCache] Listener error: {e}")

            if not self._running:
                break

            # Reconnect loop
            while self._running and not self._ws.is_connected:
                try:
                    logger.warning(f"[PriceCache] Reconnecting in {backoff_s:.1f}s...")
                    await asyncio.sleep(backoff_s)
                    await self._ws.connect()
                    backoff_s = 1.0
                except asyncio.CancelledError:
                    return
                except Exception as e:
                    logger.warning(f"[PriceCache] Reconnect failed: {e}")
                    backoff_s = min(backoff_s * 2, max_backoff_s)

    @property
    def is_connected(self) -> bool:
        """Check if WebSocket is connected."""
        return self._ws.is_connected

    @property
    def subscription_count(self) -> int:
        """Number of subscribed tokens."""
        return len(self._subscribed_tokens)

    @property
    def stats(self) -> dict:
        """Get cache statistics."""
        total = self._cache_hits + self._cache_misses
        hit_rate = (self._cache_hits / total * 100) if total > 0 else 0

        return {
            'subscriptions': len(self._subscribed_tokens),
            'cached_prices': len(self._prices),
            'updates_received': self._updates_received,
            'cache_hits': self._cache_hits,
            'cache_misses': self._cache_misses,
            'hit_rate': f"{hit_rate:.1f}%",
        }
