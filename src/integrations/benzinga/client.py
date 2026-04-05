"""
Benzinga Pro API client with WebSocket streaming (zero latency).

Primary: WebSocket stream (wss://api.benzinga.com/api/v1/news/stream)
Fallback: REST API polling (https://api.benzinga.com/api/v2/news)
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator, Callable, List, Optional

import aiohttp

from .models import BenzingaNewsArticle, NewsAction

logger = logging.getLogger(__name__)


class BenzingaWebSocket:
    """
    WebSocket client for real-time Benzinga news streaming.

    Features:
    - Zero latency news delivery
    - Auto-reconnection with exponential backoff
    - PING/PONG keepalive handling
    - Graceful shutdown
    """

    WS_URL = "wss://api.benzinga.com/api/v1/news/stream"

    def __init__(
        self,
        api_key: str,
        on_article: Optional[Callable[[BenzingaNewsArticle], None]] = None,
        reconnect_delay: float = 1.0,
        max_reconnect_delay: float = 60.0,
    ):
        self.api_key = api_key
        self.on_article = on_article
        self.reconnect_delay = reconnect_delay
        self.max_reconnect_delay = max_reconnect_delay

        self._ws: Optional[aiohttp.ClientWebSocketResponse] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self._running = False
        self._reconnect_attempts = 0
        self._last_message_time: Optional[datetime] = None
        self._last_connect_error: Optional[str] = None
        self._fatal_error = False

    @property
    def is_connected(self) -> bool:
        return self._ws is not None and not self._ws.closed

    @property
    def url(self) -> str:
        return f"{self.WS_URL}?token={self.api_key}"

    async def connect(self) -> bool:
        """Establish WebSocket connection."""
        self._last_connect_error = None
        self._fatal_error = False
        try:
            if self._session is None:
                self._session = aiohttp.ClientSession()

            logger.info("Connecting to Benzinga WebSocket...")
            self._ws = await self._session.ws_connect(
                self.url,
                heartbeat=30.0,  # Auto PING/PONG
                timeout=aiohttp.ClientTimeout(total=30),
            )

            self._reconnect_attempts = 0
            self._last_message_time = datetime.now()
            logger.info("✅ Benzinga WebSocket connected!")
            return True

        except aiohttp.WSServerHandshakeError as e:
            if e.status == 401:
                self._last_connect_error = "WebSocket auth failed: Invalid API key"
                self._fatal_error = True
                logger.error(f"❌ {self._last_connect_error}")
            elif e.status == 429:
                self._last_connect_error = "WebSocket rate limited: Only 1 connection per API key allowed"
                self._fatal_error = True
                logger.error(f"❌ {self._last_connect_error}")
            else:
                self._last_connect_error = f"WebSocket handshake failed: {e.status}"
                logger.error(f"❌ {self._last_connect_error}")
            return False

        except Exception as e:
            self._last_connect_error = f"WebSocket connection error: {e}"
            logger.error(f"❌ {self._last_connect_error}")
            return False

    async def disconnect(self):
        """Close WebSocket connection."""
        self._running = False

        if self._ws and not self._ws.closed:
            await self._ws.close()
            self._ws = None

        if self._session:
            await self._session.close()
            self._session = None

        logger.info("WebSocket disconnected")

    async def _reconnect(self):
        """Reconnect with exponential backoff."""
        self._reconnect_attempts += 1
        delay = min(
            self.reconnect_delay * (2 ** self._reconnect_attempts),
            self.max_reconnect_delay
        )

        logger.warning(f"Reconnecting in {delay:.1f}s (attempt {self._reconnect_attempts})...")
        await asyncio.sleep(delay)

        return await self.connect()

    async def stream(self) -> AsyncIterator[BenzingaNewsArticle]:
        """
        Stream news articles via WebSocket.

        Yields:
            BenzingaNewsArticle for each new/updated article
        """
        self._running = True

        # Initial connection
        if not await self.connect():
            error = self._last_connect_error or "Failed to establish initial WebSocket connection"
            await self.disconnect()
            raise RuntimeError(error)

        while self._running:
            try:
                if not self.is_connected:
                    if not await self._reconnect():
                        if self._fatal_error:
                            raise RuntimeError(self._last_connect_error or "WebSocket reconnect failed")
                        continue

                # Read message with timeout (5 min for slow news periods)
                msg = await asyncio.wait_for(
                    self._ws.receive(),
                    timeout=300.0  # 5 minutes - news can be slow at night
                )

                if msg.type == aiohttp.WSMsgType.TEXT:
                    self._last_message_time = datetime.now()

                    try:
                        data = json.loads(msg.data)
                        article = BenzingaNewsArticle.from_websocket_message(data)

                        if article:
                            logger.debug(f"📰 Received: {article}")

                            if self.on_article:
                                self.on_article(article)

                            yield article

                    except json.JSONDecodeError:
                        logger.warning(f"Invalid JSON: {msg.data[:100]}")

                elif msg.type == aiohttp.WSMsgType.PING:
                    await self._ws.pong(msg.data)

                elif msg.type == aiohttp.WSMsgType.PONG:
                    pass  # Keepalive response

                elif msg.type == aiohttp.WSMsgType.CLOSED:
                    logger.warning("WebSocket closed by server")
                    self._ws = None

                elif msg.type == aiohttp.WSMsgType.ERROR:
                    logger.error(f"WebSocket error: {self._ws.exception()}")
                    self._ws = None

            except asyncio.TimeoutError:
                # No message in 5 min - silently check connection
                if self._ws:
                    try:
                        await self._ws.ping()
                        logger.debug("WebSocket keepalive ping sent")
                    except:
                        logger.warning("WebSocket connection lost, reconnecting...")
                        self._ws = None

            except asyncio.CancelledError:
                logger.info("WebSocket stream cancelled")
                break

            except Exception as e:
                logger.error(f"WebSocket error: {e}")
                self._ws = None
                await asyncio.sleep(1)

        await self.disconnect()

    def stop(self):
        """Signal the stream to stop."""
        self._running = False


class BenzingaClient:
    """
    Async Benzinga API client with WebSocket + REST fallback.

    Primary: WebSocket streaming (zero latency)
    Fallback: REST API polling (for historical data or if WS fails)
    """

    REST_BASE_URL = "https://api.benzinga.com/api/v2"

    def __init__(
        self,
        api_key: str,
        use_websocket: bool = True,
        poll_interval: int = 30,
    ):
        """
        Initialize Benzinga client.

        Args:
            api_key: Benzinga Pro API key
            use_websocket: Use WebSocket for streaming (default True)
            poll_interval: REST poll interval in seconds (fallback)
        """
        self.api_key = api_key
        self.use_websocket = use_websocket
        self.poll_interval = poll_interval

        self._ws_client: Optional[BenzingaWebSocket] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self._running = False

    async def __aenter__(self):
        headers = {"Accept": "application/json"}
        self._session = aiohttp.ClientSession(headers=headers)
        return self

    async def __aexit__(self, *args):
        await self.close()

    async def close(self):
        """Close all connections."""
        self._running = False

        if self._ws_client:
            await self._ws_client.disconnect()
            self._ws_client = None

        if self._session:
            await self._session.close()
            self._session = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        """Ensure HTTP session exists."""
        if self._session is None:
            # Always request JSON responses
            headers = {"Accept": "application/json"}
            self._session = aiohttp.ClientSession(headers=headers)
        return self._session

    async def stream_news(
        self,
        tickers: Optional[List[str]] = None,
        channels: Optional[List[str]] = None,
        on_article: Optional[Callable[[BenzingaNewsArticle], None]] = None,
    ) -> AsyncIterator[BenzingaNewsArticle]:
        """
        Stream real-time news articles.

        Uses WebSocket by default (zero latency).
        Falls back to REST polling if WebSocket fails.

        Args:
            tickers: Filter by specific tickers (watchlist) - REST only
            channels: News channels filter - REST only
            on_article: Callback for each article

        Yields:
            BenzingaNewsArticle instances
        """
        self._running = True

        if self.use_websocket:
            # Try WebSocket first
            logger.info("🚀 Starting WebSocket stream (zero latency mode)")

            self._ws_client = BenzingaWebSocket(
                api_key=self.api_key,
                on_article=on_article,
            )

            try:
                async for article in self._ws_client.stream():
                    if not self._running:
                        break

                    # Apply ticker filter if specified
                    if tickers:
                        article_tickers = set(t.upper() for t in article.tickers)
                        filter_tickers = set(t.upper() for t in tickers)
                        if not article_tickers & filter_tickers:
                            continue

                    # Apply channel filter if specified
                    if channels:
                        article_channels = set(article.channels)
                        filter_channels = set(channels)
                        if not article_channels & filter_channels:
                            continue

                    yield article

            except Exception as e:
                logger.error(f"WebSocket stream failed: {e}")
                if self._ws_client:
                    await self._ws_client.disconnect()
                    self._ws_client = None
                logger.info("Falling back to REST polling...")
                self.use_websocket = False

        # Fallback: REST polling
        if not self.use_websocket and self._running:
            logger.info(f"📡 Starting REST polling (interval: {self.poll_interval}s)")
            async for article in self._poll_news(tickers, channels):
                if not self._running:
                    break

                if on_article:
                    on_article(article)

                yield article

    async def _poll_news(
        self,
        tickers: Optional[List[str]] = None,
        channels: Optional[List[str]] = None,
    ) -> AsyncIterator[BenzingaNewsArticle]:
        """REST API polling fallback."""
        session = await self._ensure_session()
        channels = channels or ['News', 'Press Releases']

        params = {
            'token': self.api_key,
            'pageSize': 100,  # Max allowed
        }

        if channels:
            params['channels'] = ','.join(channels)
        if tickers:
            params['tickers'] = ','.join(tickers[:50])  # Max 50

        seen_ids = set()
        last_update = datetime.now(timezone.utc) - timedelta(seconds=5)

        while self._running:
            try:
                # Benzinga expects Unix epoch seconds for updatedSince
                params['updatedSince'] = str(int(last_update.timestamp()))

                async with session.get(
                    f"{self.REST_BASE_URL}/news",
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=30)
                ) as response:
                    if response.status == 200:
                        data = await response.json()

                        for article_data in data:
                            article_id = str(article_data.get('id', ''))

                            if article_id not in seen_ids:
                                seen_ids.add(article_id)
                                article = BenzingaNewsArticle.from_api_response(article_data)
                                yield article

                        # Update timestamp for next poll
                        last_update = datetime.now(timezone.utc) - timedelta(seconds=5)

                    elif response.status == 429:
                        logger.warning("REST rate limited, waiting 60s")
                        await asyncio.sleep(60)
                        continue
                    else:
                        logger.error(f"REST API error: {response.status}")

                await asyncio.sleep(self.poll_interval)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"REST polling error: {e}")
                await asyncio.sleep(60)

    async def get_latest_news(
        self,
        tickers: Optional[List[str]] = None,
        limit: int = 100,
    ) -> List[BenzingaNewsArticle]:
        """
        Fetch latest news articles via REST API.

        Args:
            tickers: Filter by tickers
            limit: Maximum articles to fetch (max 100)

        Returns:
            List of BenzingaNewsArticle
        """
        session = await self._ensure_session()

        params = {
            'token': self.api_key,
            'pageSize': min(limit, 100),
        }

        if tickers:
            params['tickers'] = ','.join(tickers[:50])

        try:
            async with session.get(
                f"{self.REST_BASE_URL}/news",
                params=params,
                timeout=aiohttp.ClientTimeout(total=30)
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    return [
                        BenzingaNewsArticle.from_api_response(article)
                        for article in data
                    ]
                else:
                    logger.error(f"REST API error: {response.status}")
                    return []
        except Exception as e:
            logger.error(f"REST API error: {e}")
            return []

    async def get_historical_news(
        self,
        start_date: datetime,
        end_date: datetime,
        tickers: Optional[List[str]] = None,
        page_size: int = 100,
    ) -> List[BenzingaNewsArticle]:
        """
        Fetch historical news for backtesting via REST API.

        Args:
            start_date: Start of date range
            end_date: End of date range
            tickers: Filter by tickers
            page_size: Articles per page (max 100)

        Returns:
            List of BenzingaNewsArticle
        """
        session = await self._ensure_session()
        articles = []

        params = {
            'token': self.api_key,
            'pageSize': min(page_size, 100),
            'dateFrom': start_date.strftime('%Y-%m-%d'),
            'dateTo': end_date.strftime('%Y-%m-%d'),
        }

        if tickers:
            params['tickers'] = ','.join(tickers[:50])

        page = 0
        while True:
            params['page'] = page

            try:
                async with session.get(
                    f"{self.REST_BASE_URL}/news",
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=60)
                ) as response:
                    if response.status == 200:
                        data = await response.json()

                        if not data:
                            break

                        for article_data in data:
                            articles.append(
                                BenzingaNewsArticle.from_api_response(article_data)
                            )

                        page += 1
                        await asyncio.sleep(0.5)  # Rate limiting
                    else:
                        logger.error(f"REST API error: {response.status}")
                        break

            except Exception as e:
                logger.error(f"REST API error: {e}")
                break

        return articles

    def stop(self):
        """Stop streaming."""
        self._running = False
        if self._ws_client:
            self._ws_client.stop()
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            if not loop.is_closed():
                loop.create_task(self._ws_client.disconnect())
