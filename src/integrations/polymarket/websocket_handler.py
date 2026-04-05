"""
Polymarket WebSocket Handler.

Real-time market data streaming via WebSocket.
"""

import asyncio
import json
import logging
from datetime import datetime
from typing import Optional, Callable, Dict, Any, List, Set
from dataclasses import dataclass

import aiohttp

from .models import OrderBook, OrderBookLevel

logger = logging.getLogger(__name__)


@dataclass
class WebSocketMessage:
    """Parsed WebSocket message."""
    channel: str
    event_type: str
    data: Dict[str, Any]
    timestamp: datetime


class PolymarketWebSocket:
    """
    WebSocket client for Polymarket CLOB.

    Supports market channel (order book updates) and user channel (order updates).
    """

    WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    USER_WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/user"

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        api_passphrase: Optional[str] = None,
    ):
        """
        Initialize WebSocket client.

        Args:
            api_key: For user channel authentication
            api_secret: For user channel authentication
            api_passphrase: For user channel authentication
        """
        self.api_key = api_key
        self.api_secret = api_secret
        self.api_passphrase = api_passphrase

        self._ws: Optional[aiohttp.ClientWebSocketResponse] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self._running = False
        self._subscribed_tokens: Set[str] = set()
        self._subscribed_markets: Set[str] = set()

        # Callbacks
        self._on_book_update: Optional[Callable[[str, OrderBook], None]] = None
        self._on_price_change: Optional[Callable[[str, Dict[str, Any]], None]] = None
        self._on_trade: Optional[Callable[[Dict[str, Any]], None]] = None
        self._on_order_update: Optional[Callable[[Dict[str, Any]], None]] = None
        self._on_error: Optional[Callable[[Exception], None]] = None
        self._on_connected: Optional[Callable[[], None]] = None
        self._on_disconnected: Optional[Callable[[], None]] = None

        # Order book cache
        self._order_books: Dict[str, OrderBook] = {}
        self._last_close_code: Optional[int] = None
        self._last_close_reason: Optional[str] = None
        self._last_exception: Optional[str] = None

        # Keepalive task to prevent server idle timeout
        self._keepalive_task: Optional[asyncio.Task] = None
        self._keepalive_interval_s: float = 120.0  # 2 minutes

    @property
    def last_disconnect_info(self) -> Dict[str, Any]:
        """Best-effort info about the most recent disconnect."""
        return {
            "close_code": self._last_close_code,
            "close_reason": self._last_close_reason,
            "exception": self._last_exception,
        }

    def on_book_update(self, callback: Callable[[str, OrderBook], None]):
        """Register callback for order book updates."""
        self._on_book_update = callback
        return self

    def on_price_change(self, callback: Callable[[str, Dict[str, Any]], None]):
        """Register callback for price changes."""
        self._on_price_change = callback
        return self

    def on_trade(self, callback: Callable[[Dict[str, Any]], None]):
        """Register callback for trades."""
        self._on_trade = callback
        return self

    def on_order_update(self, callback: Callable[[Dict[str, Any]], None]):
        """Register callback for order updates (user channel)."""
        self._on_order_update = callback
        return self

    def on_error(self, callback: Callable[[Exception], None]):
        """Register callback for errors."""
        self._on_error = callback
        return self

    def on_connected(self, callback: Callable[[], None]):
        """Register callback for connection established."""
        self._on_connected = callback
        return self

    def on_disconnected(self, callback: Callable[[], None]):
        """Register callback for disconnection."""
        self._on_disconnected = callback
        return self

    async def connect(self):
        """Establish WebSocket connection."""
        if self._running and self._ws and not self._ws.closed:
            return

        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()

        try:
            self._last_close_code = None
            self._last_close_reason = None
            self._last_exception = None

            # Close any previous websocket handle (session is reused across reconnects).
            if self._ws and not self._ws.closed:
                await self._ws.close()

            # Heartbeat pings help keep idle connections alive.
            # Using 15s instead of 30s for more aggressive keepalive.
            self._ws = await self._session.ws_connect(self.WS_URL, heartbeat=15)
            self._running = True
            logger.info("WebSocket connected to Polymarket")

            if self._on_connected:
                self._on_connected()

            # Resubscribe to tokens if any
            for token_id in self._subscribed_tokens:
                await self._send_subscribe(token_id)

            # Start keepalive task to prevent server idle timeout
            if self._keepalive_task:
                self._keepalive_task.cancel()
                try:
                    await self._keepalive_task
                except asyncio.CancelledError:
                    pass
            self._keepalive_task = asyncio.create_task(self._keepalive_loop())

        except Exception as e:
            logger.error(f"WebSocket connection failed: {e}")
            if self._on_error:
                self._on_error(e)
            raise

    async def disconnect(self):
        """Close WebSocket connection."""
        self._running = False

        # Cancel keepalive task
        if self._keepalive_task:
            self._keepalive_task.cancel()
            try:
                await self._keepalive_task
            except asyncio.CancelledError:
                pass
            self._keepalive_task = None

        if self._ws and not self._ws.closed:
            await self._ws.close()
        self._ws = None

        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

        logger.info("WebSocket disconnected")

        if self._on_disconnected:
            self._on_disconnected()

    async def subscribe_token(self, token_id: str):
        """
        Subscribe to order book updates for a token.

        Args:
            token_id: Token ID to subscribe to
        """
        self._subscribed_tokens.add(token_id)

        if self._ws and not self._ws.closed:
            await self._send_subscribe(token_id)

    async def unsubscribe_token(self, token_id: str):
        """
        Unsubscribe from token updates.

        Args:
            token_id: Token ID to unsubscribe from
        """
        self._subscribed_tokens.discard(token_id)

        if self._ws and not self._ws.closed:
            message = {
                "type": "unsubscribe",
                "channel": "market",
                "assets_ids": [token_id],
            }
            await self._ws.send_json(message)
            logger.debug(f"Unsubscribed from token {token_id}")

    async def subscribe_market(self, condition_id: str):
        """
        Subscribe to all updates for a market (both Yes and No tokens).

        Args:
            condition_id: Market condition ID
        """
        self._subscribed_markets.add(condition_id)

        if self._ws and not self._ws.closed:
            message = {
                "type": "subscribe",
                "channel": "market",
                "markets": [condition_id],
            }
            await self._ws.send_json(message)
            logger.debug(f"Subscribed to market {condition_id}")

    async def _send_subscribe(self, token_id: str):
        """Send subscription message."""
        message = {
            "type": "subscribe",
            "channel": "market",
            "assets_ids": [token_id],
        }
        await self._ws.send_json(message)
        logger.debug(f"Subscribed to token {token_id}")

    async def _keepalive_loop(self):
        """
        Send periodic application-level keepalive messages.

        WebSocket-level heartbeat (ping/pong) may not be enough to prevent
        server-side idle timeouts. This loop sends a subscription refresh
        every few minutes to generate actual application-level traffic.
        """
        while self._running:
            try:
                await asyncio.sleep(self._keepalive_interval_s)

                if not self._running:
                    break

                if self._ws and not self._ws.closed and self._subscribed_tokens:
                    # Re-subscribe to first token as keepalive (harmless, generates traffic)
                    token = next(iter(self._subscribed_tokens))
                    message = {
                        "type": "subscribe",
                        "channel": "market",
                        "assets_ids": [token],
                    }
                    await self._ws.send_json(message)
                    logger.debug("[WS] Keepalive: subscription refresh sent")

            except asyncio.CancelledError:
                break
            except Exception as e:
                # Don't crash on keepalive errors, just log and continue
                logger.debug(f"[WS] Keepalive error (non-fatal): {e}")

    async def listen(self):
        """
        Listen for WebSocket messages.

        This is the main event loop - call this after connecting.
        """
        if not self._ws:
            raise RuntimeError("Not connected. Call connect() first.")

        try:
            async for msg in self._ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await self._handle_message(msg.data)

                elif msg.type == aiohttp.WSMsgType.ERROR:
                    exc = self._ws.exception()
                    self._last_exception = str(exc) if exc else None
                    logger.error(f"WebSocket error: {exc}")
                    if self._on_error:
                        self._on_error(exc)
                    break

                elif msg.type == aiohttp.WSMsgType.CLOSE:
                    # CLOSE is a close frame, with a code and optional reason.
                    try:
                        self._last_close_code = int(msg.data) if msg.data is not None else None
                    except Exception:
                        self._last_close_code = None
                    self._last_close_reason = str(getattr(msg, "extra", "") or "") or None
                    break

                elif msg.type == aiohttp.WSMsgType.CLOSED:
                    self._last_close_code = self._ws.close_code
                    break

        except asyncio.CancelledError:
            logger.info("WebSocket listener cancelled")

        except Exception as e:
            logger.error(f"WebSocket listener error: {e}")
            self._last_exception = str(e)
            if self._on_error:
                self._on_error(e)

        finally:
            self._running = False
            if self._ws and self._last_close_code is None:
                try:
                    self._last_close_code = self._ws.close_code
                except Exception:
                    pass
            if self._on_disconnected:
                self._on_disconnected()

    async def _handle_message(self, data: str):
        """Process incoming WebSocket message."""
        if not data or not data.strip():
            return
        try:
            message = json.loads(data)

            # Handle batch messages (list of events)
            if isinstance(message, list):
                for msg in message:
                    if isinstance(msg, dict):
                        await self._process_single_message(msg)
                return

            await self._process_single_message(message)

        except json.JSONDecodeError as e:
            logger.debug(f"Failed to parse WebSocket message: {e}")

        except Exception as e:
            logger.error(f"Error handling WebSocket message: {e}")

    async def _process_single_message(self, message: Dict[str, Any]):
        """Process a single WebSocket message."""
        # Handle different message types
        msg_type = message.get("type")

        if msg_type == "book":
            await self._handle_book_update(message)

        elif msg_type == "price_change":
            await self._handle_price_change(message)

        elif msg_type == "last_trade_price":
            await self._handle_trade(message)

        elif msg_type == "tick_size_change":
            # Tick size changed, update local state if needed
            logger.debug(f"Tick size changed: {message}")

        elif msg_type == "subscribed":
            logger.debug(f"Subscription confirmed: {message}")

        elif msg_type == "error":
            logger.error(f"WebSocket error message: {message}")

    async def _handle_book_update(self, message: Dict[str, Any]):
        """Handle order book update."""
        token_id = message.get("asset_id", "")

        # Parse bids and asks
        bids = [
            OrderBookLevel(price=float(b["price"]), size=float(b["size"]))
            for b in message.get("bids", [])
        ]
        asks = [
            OrderBookLevel(price=float(a["price"]), size=float(a["size"]))
            for a in message.get("asks", [])
        ]

        # Create order book
        book = OrderBook(
            token_id=token_id,
            bids=sorted(bids, key=lambda x: -x.price),
            asks=sorted(asks, key=lambda x: x.price),
            timestamp=datetime.utcnow(),
        )

        # Cache it
        self._order_books[token_id] = book

        # Notify callback
        if self._on_book_update:
            self._on_book_update(token_id, book)

    async def _handle_price_change(self, message: Dict[str, Any]):
        """Handle price change notification."""
        token_id = message.get("asset_id", "")
        price_data = {
            "token_id": token_id,
            "price": float(message.get("price", 0)),
            "timestamp": datetime.utcnow(),
        }

        if self._on_price_change:
            self._on_price_change(token_id, price_data)

    async def _handle_trade(self, message: Dict[str, Any]):
        """Handle trade notification."""
        trade_data = {
            "token_id": message.get("asset_id", ""),
            "price": float(message.get("price", 0)),
            "side": message.get("side", ""),
            "size": float(message.get("size", 0)),
            "timestamp": datetime.utcnow(),
        }

        if self._on_trade:
            self._on_trade(trade_data)

    def get_cached_book(self, token_id: str) -> Optional[OrderBook]:
        """Get cached order book for a token."""
        return self._order_books.get(token_id)

    @property
    def is_connected(self) -> bool:
        """Check if WebSocket is connected."""
        return self._running and self._ws and not self._ws.closed


class PolymarketUserWebSocket:
    """
    WebSocket client for user-specific updates.

    Requires authentication to receive order and trade updates.
    """

    WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/user"

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        api_passphrase: str,
    ):
        """
        Initialize authenticated WebSocket client.

        Args:
            api_key: CLOB API key
            api_secret: CLOB API secret
            api_passphrase: CLOB API passphrase
        """
        self.api_key = api_key
        self.api_secret = api_secret
        self.api_passphrase = api_passphrase

        self._ws: Optional[aiohttp.ClientWebSocketResponse] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self._running = False

        # Callbacks
        self._on_order_matched: Optional[Callable[[Dict[str, Any]], None]] = None
        self._on_order_cancelled: Optional[Callable[[Dict[str, Any]], None]] = None
        self._on_trade: Optional[Callable[[Dict[str, Any]], None]] = None

    def on_order_matched(self, callback: Callable[[Dict[str, Any]], None]):
        """Register callback for order matched events."""
        self._on_order_matched = callback
        return self

    def on_order_cancelled(self, callback: Callable[[Dict[str, Any]], None]):
        """Register callback for order cancelled events."""
        self._on_order_cancelled = callback
        return self

    def on_trade(self, callback: Callable[[Dict[str, Any]], None]):
        """Register callback for trade events."""
        self._on_trade = callback
        return self

    async def connect(self):
        """Establish authenticated WebSocket connection."""
        import time
        import hmac
        import hashlib

        self._session = aiohttp.ClientSession()

        # Create auth headers
        timestamp = str(int(time.time()))
        message = timestamp + "GET" + "/ws/user"

        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            message.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        headers = {
            "POLY_API_KEY": self.api_key,
            "POLY_SIGNATURE": signature,
            "POLY_TIMESTAMP": timestamp,
            "POLY_PASSPHRASE": self.api_passphrase,
        }

        try:
            self._ws = await self._session.ws_connect(self.WS_URL, headers=headers)
            self._running = True
            logger.info("User WebSocket connected")

        except Exception as e:
            logger.error(f"User WebSocket connection failed: {e}")
            raise

    async def disconnect(self):
        """Close WebSocket connection."""
        self._running = False

        if self._ws and not self._ws.closed:
            await self._ws.close()

        if self._session and not self._session.closed:
            await self._session.close()

    async def listen(self):
        """Listen for user-specific WebSocket messages."""
        if not self._ws:
            raise RuntimeError("Not connected")

        try:
            async for msg in self._ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await self._handle_message(msg.data)

                elif msg.type == aiohttp.WSMsgType.CLOSED:
                    break

        except asyncio.CancelledError:
            pass

        finally:
            self._running = False

    async def _handle_message(self, data: str):
        """Process user WebSocket message."""
        try:
            message = json.loads(data)
            msg_type = message.get("type")

            if msg_type == "order_matched":
                if self._on_order_matched:
                    self._on_order_matched(message)

            elif msg_type == "order_cancelled":
                if self._on_order_cancelled:
                    self._on_order_cancelled(message)

            elif msg_type == "trade":
                if self._on_trade:
                    self._on_trade(message)

        except Exception as e:
            logger.error(f"Error handling user message: {e}")
