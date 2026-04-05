#!/usr/bin/env python3
"""
Polymarket BTC Daily Signal Bot for Telegram.

Architecture:
- market_data: Binance price collector (on-demand)
- calendar: Event calendar (FOMC/CPI) with scraping + manual override
- strategy_engine: Rule engine (pure function)
- telegram_bot: /poly commands
- audit_logger: Signal logging to SQLite

Commands:
- /poly: Generate current signal
- /poly status: Day summary
- /poly explain: Decision tree explanation
"""

import os
import json
import sqlite3
import logging
import asyncio
from pathlib import Path
from datetime import datetime, timezone, timedelta

# Load .env from project root
from dotenv import load_dotenv
_project_root = Path(__file__).parent.parent.parent
load_dotenv(_project_root / ".env")
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass, asdict
from enum import Enum
from zoneinfo import ZoneInfo

import httpx
import yaml
import websockets
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

# BTCMarketFinder for Polymarket NO price
try:
    from ..btc_daily.market_finder import BTCMarketFinder
except ImportError:
    # Direct script execution
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
    from src.bots.btc_daily.market_finder import BTCMarketFinder

# =============================================================================
# CONFIGURATION
# =============================================================================

@dataclass
class Config:
    """Bot configuration."""
    # Telegram
    telegram_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    allowed_chat_ids: List[int] = None  # Set via ALLOWED_CHAT_IDS env var

    # Timezone
    timezone_offset: int = 3  # TSI = UTC+3

    # Trading window (TSI hours)
    session_start_hour: int = 16
    session_start_minute: int = 0
    session_end_hour: int = 18
    session_end_minute: int = 0

    # Strateji parametreleri
    symbol: str = "BTCUSDT"
    mid_round: int = 1000  # En yakin $1000'e yuvarla
    band_width: int = 1000  # Bant = [orta-1000, orta+1000]
    entry_center_a: int = 300  # A kalite: orta noktadan ≤$300 (ideal giris)
    entry_center_b: int = 500  # B kalite: orta noktadan $300-$500 (riskli giris)

    # Pin filtresi (ilk 30 dakikadaki volatilite kontrolu)
    pin_window_minutes: int = 30  # Ilk 30 dakika
    pin_threshold_high: float = 0.005   # >%0.5 aralik = YUKSEK risk (islem yok)
    pin_threshold_med: float = 0.0025   # %0.25-0.5 aralik = ORTA risk (%50 pozisyon)
    # <%0.25 aralik = DUSUK risk (normal pozisyon)

    # Database
    db_path: str = "data/poly_signals.db"
    events_override_path: str = "data/events_override.yaml"

    # Calendar scraping (disabled by default - use manual override only)
    # Scrapers have reliability issues (regex parsing, hardcoded years)
    enable_scraping: bool = False

    # Binance
    binance_base_url: str = "https://api.binance.com"
    cache_ttl_seconds: int = 60

    # Early Warning (pencere disinda temkinli erken giris)
    early_enabled: bool = True        # Early warning ozelligini ac/kapat
    early_mid_dist: int = 200         # Maksimum mid distance (orta noktadan $200)
    early_no_max: float = 0.25        # Maksimum NO fiyati (0.25 ve alti)
    early_size_pct: int = 25          # Early giris pozisyon buyuklugu (%25)

    # Auto Signal Monitor (otomatik sinyal gonderimi)
    auto_signal_enabled: bool = True       # Auto signal ozelligini ac/kapat
    auto_signal_no_threshold: float = 0.28 # NO fiyati bu seviyenin altina dusunce sinyal
    auto_signal_interval: int = 30         # Kontrol araligi (saniye)
    auto_signal_cooldown: int = 2700       # Ayni NO fiyati icin cooldown (45 dk)

    def __post_init__(self):
        if self.allowed_chat_ids is None:
            # Try ALLOWED_CHAT_IDS first, then fall back to TELEGRAM_CHAT_ID
            env_ids = os.getenv("ALLOWED_CHAT_IDS", "") or os.getenv("TELEGRAM_CHAT_ID", "")
            if env_ids:
                self.allowed_chat_ids = [int(x.strip()) for x in env_ids.split(",") if x.strip()]
            else:
                self.allowed_chat_ids = []


# =============================================================================
# ENUMS AND DATA CLASSES
# =============================================================================

class PinRisk(Enum):
    HIGH = "HIGH"      # Yuksek risk - islem yapma
    MED = "MED"        # Orta risk - %50 pozisyon
    LOW = "LOW"        # Dusuk risk - tam pozisyon
    WAITING = "WAITING"  # 16:30 oncesi - veri bekleniyor


class Quality(Enum):
    A = "A"           # Ideal giris noktasi (≤$300 orta noktadan)
    B = "B"           # Riskli giris noktasi ($300-$500 orta noktadan)
    NO_TRADE = "NO_TRADE"  # Cok uzak (>$500) - islem yapma


class EventType(Enum):
    FOMC = "FOMC"
    CPI = "CPI"
    FED_SPEECH = "FED_SPEECH"


@dataclass
class OHLCV:
    """Single candlestick data."""
    timestamp: int  # Unix ms
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class MarketData:
    """Market data snapshot."""
    price: float
    candles_30m: List[OHLCV]  # First 30 min candles (16:00-16:30)
    candles_120m: List[OHLCV]  # Full session candles
    fetched_at: datetime


@dataclass
class MacroEvent:
    """Macro event (FOMC/CPI)."""
    event_type: str
    event_date: str  # YYYY-MM-DD (calendar date in event's timezone, typically ET)
    time_utc: Optional[str]  # HH:MM UTC (converted from local time)
    impact: str  # "high"
    source: str  # "fed", "bls", "manual"


@dataclass
class EntryLevel:
    """Single entry level for action plan."""
    price_low: float   # NO token price (e.g., 0.24)
    price_high: float  # NO token price (e.g., 0.27)
    pct: int           # Percentage of position (e.g., 30)


@dataclass
class ExitLevel:
    """Single exit level for action plan."""
    target: float  # NO token price (e.g., 0.35)
    pct: int       # Percentage to exit (e.g., 40)


@dataclass
class ActionPlan:
    """Complete trading action plan."""
    entry_levels: List[EntryLevel]
    exit_levels: List[ExitLevel]
    time_stop: str       # e.g., "18:00 TSI"
    risk_notes: List[str]  # e.g., ["Event mode: smaller size", "MED pin risk"]


@dataclass
class EarlyActionPlan:
    """Early warning action plan (simpler than full ActionPlan)."""
    entry_low: float   # e.g., 0.22
    entry_high: float  # e.g., 0.25
    size_pct: int      # e.g., 25
    exit_levels: List[ExitLevel]  # e.g., [50% @ 0.32, 50% @ 0.35]


@dataclass
class StrategyDecision:
    """Output of strategy engine."""
    should_trade: bool
    market_mid: int
    is_odd_mid: bool
    mid_distance: float
    quality: Quality
    event_mode: bool
    pin_risk: PinRisk
    range30_pct: Optional[float]
    recommended_size_pct: int  # 0-100
    reason_codes: List[str]
    notes: str
    action_plan: Optional[ActionPlan] = None  # Filled only when should_trade=True
    # Early Warning fields
    early_ok: bool = False  # Early kosullari saglandiysa True
    early_action_plan: Optional[EarlyActionPlan] = None  # Early action plan (opsiyonel)


# =============================================================================
# LOGGING
# =============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("poly_telegram")


# =============================================================================
# DATABASE
# =============================================================================

class Database:
    """SQLite database for signals and events."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._ensure_dir()
        self._init_tables()

    def _ensure_dir(self):
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_tables(self):
        with self._get_conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS macro_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    event_date TEXT NOT NULL,
                    time_utc TEXT,
                    impact TEXT DEFAULT 'high',
                    source TEXT NOT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(event_type, event_date)
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT NOT NULL,
                    chat_id INTEGER,
                    price REAL NOT NULL,
                    mid INTEGER NOT NULL,
                    mid_dist REAL NOT NULL,
                    range30_pct REAL,
                    pin_risk TEXT,
                    event_mode INTEGER,
                    quality TEXT,
                    decision INTEGER,
                    reason_codes_json TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_signals_ts ON signals(ts_utc)
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_events_date ON macro_events(event_date)
            """)

            conn.commit()

    def log_signal(self, chat_id: int, decision: StrategyDecision, price: float):
        """Log a signal to database."""
        with self._get_conn() as conn:
            conn.execute("""
                INSERT INTO signals (ts_utc, chat_id, price, mid, mid_dist, range30_pct,
                                    pin_risk, event_mode, quality, decision, reason_codes_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                datetime.now(timezone.utc).isoformat(),
                chat_id,
                price,
                decision.market_mid,
                decision.mid_distance,
                decision.range30_pct,
                decision.pin_risk.value if decision.pin_risk else None,
                1 if decision.event_mode else 0,
                decision.quality.value if decision.quality else None,
                1 if decision.should_trade else 0,
                json.dumps(decision.reason_codes)
            ))
            conn.commit()

    def get_events_for_date(self, date_str: str) -> List[MacroEvent]:
        """Get macro events for a specific date."""
        with self._get_conn() as conn:
            rows = conn.execute("""
                SELECT event_type, event_date, time_utc, impact, source
                FROM macro_events
                WHERE event_date = ?
            """, (date_str,)).fetchall()

            return [
                MacroEvent(
                    event_type=row["event_type"],
                    event_date=row["event_date"],
                    time_utc=row["time_utc"],
                    impact=row["impact"],
                    source=row["source"]
                )
                for row in rows
            ]

    def upsert_event(self, event: MacroEvent):
        """Insert or update a macro event."""
        with self._get_conn() as conn:
            conn.execute("""
                INSERT INTO macro_events (event_type, event_date, time_utc, impact, source, updated_at)
                VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(event_type, event_date) DO UPDATE SET
                    time_utc = excluded.time_utc,
                    impact = excluded.impact,
                    source = excluded.source,
                    updated_at = CURRENT_TIMESTAMP
            """, (
                event.event_type,
                event.event_date,
                event.time_utc,
                event.impact,
                event.source
            ))
            conn.commit()

    def get_recent_signals(self, limit: int = 30) -> List[Dict]:
        """Get recent signals for backtest review."""
        with self._get_conn() as conn:
            rows = conn.execute("""
                SELECT * FROM signals
                ORDER BY ts_utc DESC
                LIMIT ?
            """, (limit,)).fetchall()
            return [dict(row) for row in rows]


# =============================================================================
# MARKET DATA (Binance)
# =============================================================================

class BinanceClient:
    """Binance market data client."""

    def __init__(self, config: Config):
        self.config = config
        self._cache: Optional[MarketData] = None
        self._cache_time: Optional[datetime] = None

    async def get_market_data(self, force_refresh: bool = False) -> MarketData:
        """Fetch market data from Binance."""
        now = datetime.now(timezone.utc)

        # Check cache
        if not force_refresh and self._cache and self._cache_time:
            age = (now - self._cache_time).total_seconds()
            if age < self.config.cache_ttl_seconds:
                return self._cache

        async with httpx.AsyncClient(timeout=10) as client:
            # Get current price
            price_resp = await client.get(
                f"{self.config.binance_base_url}/api/v3/ticker/price",
                params={"symbol": self.config.symbol}
            )
            price_resp.raise_for_status()
            price = float(price_resp.json()["price"])

            # Get klines for last 120 minutes (for general analysis)
            klines_resp = await client.get(
                f"{self.config.binance_base_url}/api/v3/klines",
                params={
                    "symbol": self.config.symbol,
                    "interval": "1m",
                    "limit": 120
                }
            )
            klines_resp.raise_for_status()

            candles = []
            for k in klines_resp.json():
                candles.append(OHLCV(
                    timestamp=k[0],
                    open=float(k[1]),
                    high=float(k[2]),
                    low=float(k[3]),
                    close=float(k[4]),
                    volume=float(k[5])
                ))

            # Fetch 16:00-16:30 TSI window explicitly with startTime/endTime
            # 16:00 TSI = 13:00 UTC, 16:30 TSI = 13:30 UTC
            today_utc = now.replace(hour=0, minute=0, second=0, microsecond=0)
            pin_start_utc = today_utc.replace(hour=13, minute=0)  # 16:00 TSI
            pin_end_utc = today_utc.replace(hour=13, minute=30)    # 16:30 TSI

            # Convert to milliseconds for Binance API
            start_ms = int(pin_start_utc.timestamp() * 1000)
            end_ms = int(pin_end_utc.timestamp() * 1000)

            candles_30m = []

            # Only fetch pin window if we're past 16:00 TSI (13:00 UTC)
            if now >= pin_start_utc:
                try:
                    pin_klines_resp = await client.get(
                        f"{self.config.binance_base_url}/api/v3/klines",
                        params={
                            "symbol": self.config.symbol,
                            "interval": "1m",
                            "startTime": start_ms,
                            "endTime": end_ms,
                            "limit": 30
                        }
                    )
                    pin_klines_resp.raise_for_status()

                    for k in pin_klines_resp.json():
                        candles_30m.append(OHLCV(
                            timestamp=k[0],
                            open=float(k[1]),
                            high=float(k[2]),
                            low=float(k[3]),
                            close=float(k[4]),
                            volume=float(k[5])
                        ))
                    logger.debug(f"Pin window candles fetched: {len(candles_30m)} (13:00-13:30 UTC)")
                except Exception as e:
                    logger.warning(f"Pin window klines fetch failed: {e}")

            self._cache = MarketData(
                price=price,
                candles_30m=candles_30m,
                candles_120m=candles,
                fetched_at=now
            )
            self._cache_time = now

            return self._cache


class BinanceWebSocket:
    """
    Binance WebSocket client for real-time price updates.

    Connects to Binance WebSocket stream and maintains latest price.
    Used for Early Warning feature to check price every second.
    """

    def __init__(self, config: Config):
        self.config = config
        self._price: Optional[float] = None
        self._last_update: Optional[datetime] = None
        self._running: bool = False
        self._ws_task: Optional[asyncio.Task] = None
        self._ws_url = f"wss://stream.binance.com:9443/ws/{config.symbol.lower()}@trade"

    @property
    def price(self) -> Optional[float]:
        """Get latest price from WebSocket."""
        return self._price

    @property
    def is_connected(self) -> bool:
        """Check if WebSocket is connected and receiving data."""
        if not self._running or self._last_update is None:
            return False
        # Consider disconnected if no update in last 10 seconds
        age = (datetime.now(timezone.utc) - self._last_update).total_seconds()
        return age < 10

    async def start(self):
        """Start WebSocket connection in background."""
        if self._running:
            return
        self._running = True
        self._ws_task = asyncio.create_task(self._ws_loop())
        logger.info(f"Binance WebSocket baslatildi: {self.config.symbol}")

    async def stop(self):
        """Stop WebSocket connection."""
        self._running = False
        if self._ws_task:
            self._ws_task.cancel()
            try:
                await self._ws_task
            except asyncio.CancelledError:
                pass
        logger.info("Binance WebSocket durduruldu")

    async def _ws_loop(self):
        """Main WebSocket loop with reconnection logic."""
        retry_delay = 1
        max_retry_delay = 60

        while self._running:
            try:
                async with websockets.connect(self._ws_url) as ws:
                    logger.info("Binance WebSocket baglandi")
                    retry_delay = 1  # Reset on successful connection

                    while self._running:
                        try:
                            msg = await asyncio.wait_for(ws.recv(), timeout=30)
                            data = json.loads(msg)

                            # Trade stream format: {"p": "price", "T": timestamp, ...}
                            if "p" in data:
                                self._price = float(data["p"])
                                self._last_update = datetime.now(timezone.utc)

                        except asyncio.TimeoutError:
                            # Send ping to keep connection alive
                            await ws.ping()

            except websockets.exceptions.ConnectionClosed as e:
                logger.warning(f"WebSocket baglantisi kapandi: {e}")
            except Exception as e:
                logger.error(f"WebSocket hatasi: {e}")

            if self._running:
                logger.info(f"WebSocket yeniden baglaniliyor ({retry_delay}s)...")
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, max_retry_delay)


class AutoSignalMonitor:
    """
    Background monitor for automatic early warning signals.

    Monitors:
    - Binance WebSocket for real-time BTC price
    - Polymarket for NO token price

    When conditions are met (NO <= 0.28, odd_mid, distance <= $200),
    sends automatic signal to Telegram group.

    Includes spam control to avoid duplicate signals.
    """

    def __init__(self, bot: 'PolyBot'):
        self.bot = bot
        self.config = bot.config
        self.market_finder = BTCMarketFinder()
        self._running: bool = False
        self._task: Optional[asyncio.Task] = None
        # Her NO fiyat seviyesi icin ayri cooldown
        # Key: no_bucket (24, 25, 26, 27, 28), Value: last_signal_time
        self._cooldowns: Dict[int, datetime] = {}

    async def start(self):
        """Start the background monitor."""
        if not self.config.auto_signal_enabled:
            logger.info("Auto signal monitor devre disi (config)")
            return

        self._running = True
        self._task = asyncio.create_task(self._monitor_loop())
        logger.info(
            f"Auto signal monitor baslatildi "
            f"(NO threshold: {self.config.auto_signal_no_threshold}, "
            f"interval: {self.config.auto_signal_interval}s)"
        )

    async def stop(self):
        """Stop the background monitor."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        await self.market_finder.close()
        logger.info("Auto signal monitor durduruldu")

    async def _monitor_loop(self):
        """Main monitoring loop."""
        # Wait for WebSocket to connect
        await asyncio.sleep(5)

        while self._running:
            try:
                await self._check_and_signal()
            except Exception as e:
                logger.error(f"Auto signal monitor hatasi: {e}")

            await asyncio.sleep(self.config.auto_signal_interval)

    async def _check_and_signal(self):
        """Check conditions and send signal if appropriate."""
        # 0. Check if we're BEFORE the trading window (Early Warning only works before window)
        tsi = ZoneInfo("Europe/Istanbul")
        now_tsi = datetime.now(tsi)
        session_start = now_tsi.replace(
            hour=self.config.session_start_hour,
            minute=self.config.session_start_minute,
            second=0,
            microsecond=0
        )
        session_end = now_tsi.replace(
            hour=self.config.session_end_hour,
            minute=self.config.session_end_minute,
            second=0,
            microsecond=0
        )

        # Early Warning sadece pencere ONCESINDE calisir (ornegin 14:00-16:00 TSI)
        # Pencere icinde veya sonrasinda calisMAZ
        if now_tsi >= session_start:
            # Pencere basladi veya bitti, Early Warning devre disi
            return

        # 1. Get BTC price from WebSocket
        btc_price = self.bot.binance_ws.price
        if not btc_price:
            logger.debug("BTC fiyati yok (WebSocket baglantisi bekleniyor)")
            return

        # 2. Get today's market and NO price from Polymarket
        market = await self.market_finder.find_todays_market()
        if not market:
            logger.debug("Bugunun Polymarket market'i bulunamadi")
            return

        # Find the closest outcome (price range) to current BTC price
        outcome = self.market_finder.select_closest_outcome(market, btc_price)
        if not outcome or outcome.no_price is None:
            logger.debug("Uygun outcome bulunamadi")
            return

        no_price = outcome.no_price

        # 3. Check NO price threshold
        if no_price > self.config.auto_signal_no_threshold:
            return  # NO fiyati yeterince dusuk degil

        # 4. Check early warning conditions
        mid = round(btc_price / 1000) * 1000
        odd_mid = (mid // 1000) % 2 == 1
        distance = abs(btc_price - mid)

        if not odd_mid:
            logger.debug(f"Cift mid: {mid} (sinyal yok)")
            return

        if distance > self.config.early_mid_dist:
            logger.debug(f"Distance cok uzak: {distance} > {self.config.early_mid_dist}")
            return

        # 5. Spam control - her NO fiyat seviyesi icin ayri cooldown
        # Ornek: 0.28 icin sinyal attiktan sonra 45 dk bekle
        #        Ama 0.27'ye duserse hemen sinyal atabilir
        #        0.27 icin de 45 dk cooldown baslar
        now = datetime.now()
        no_bucket = round(no_price * 100)  # 0.24 -> 24, 0.25 -> 25, 0.28 -> 28

        # Bu NO seviyesi icin cooldown var mi?
        if no_bucket in self._cooldowns:
            last_signal = self._cooldowns[no_bucket]
            elapsed = (now - last_signal).total_seconds()
            if elapsed < self.config.auto_signal_cooldown:
                # Cooldown suruyor, sinyal atma
                remaining = int(self.config.auto_signal_cooldown - elapsed)
                logger.debug(f"NO={no_price:.2f} icin cooldown: {remaining}s kaldi")
                return

        # 6. All conditions met - send signal!
        self._cooldowns[no_bucket] = now  # Bu seviye icin cooldown baslat

        logger.info(
            f"AUTO SIGNAL: NO={no_price:.2f}, BTC=${btc_price:,.0f}, "
            f"Mid={mid}, Distance=${distance:.0f}"
        )

        await self._send_auto_signal(btc_price, no_price, mid, distance, outcome.name)

    async def _send_auto_signal(
        self,
        btc_price: float,
        no_price: float,
        mid: int,
        distance: float,
        range_name: str
    ):
        """Send automatic signal to all allowed chats."""
        # Build message
        lines = [
            "🔔 AUTO EARLY WARNING",
            "─" * 28,
            f"BTC: ${btc_price:,.0f}",
            f"Mid: ${mid:,} (tek)",
            f"Distance: ${distance:.0f}",
            f"Range: {range_name}",
            "",
            f"NO Fiyati: {no_price:.2f}",
            "",
            f"GIRIS: 0.22-{self.config.early_no_max:.2f}",
            f"Size: %{self.config.early_size_pct}",
            "CIKIS:",
            "- %50 @ 0.32",
            "- %50 @ 0.35",
            "",
            "⚠️ Pin verisi yok, temkinli ol!",
        ]
        message = "\n".join(lines)

        # Send to all allowed chats
        if not self.bot.app:
            logger.warning("Telegram app hazir degil")
            return

        for chat_id in self.config.allowed_chat_ids:
            try:
                await self.bot.app.bot.send_message(chat_id=chat_id, text=message)
                logger.info(f"Auto signal gonderildi: chat_id={chat_id}")
            except Exception as e:
                logger.error(f"Mesaj gonderilemedi (chat_id={chat_id}): {e}")


# =============================================================================
# CALENDAR (Event scraping + manual override)
# =============================================================================

class CalendarManager:
    """Manages macro events calendar."""

    def __init__(self, config: Config, db: Database):
        self.config = config
        self.db = db

    def load_manual_overrides(self) -> int:
        """Load events from manual override YAML file.

        Supports two time formats:
        1. New format: time_local + timezone (e.g., "14:00" + "America/New_York")
           - Converts to UTC at runtime, handling EST/EDT automatically
        2. Legacy format: time_utc (fixed UTC time)

        Returns:
            Number of events loaded
        """
        override_path = Path(self.config.events_override_path)
        if not override_path.exists():
            logger.info(f"Override dosyasi yok: {override_path}")
            return 0

        loaded_count = 0

        try:
            with open(override_path, "r") as f:
                data = yaml.safe_load(f)

            if not data or "events" not in data:
                return

            for event_data in data["events"]:
                event_date = event_data["date"]
                event_type = event_data.get("type", "MANUAL")

                # Handle timezone-aware time conversion
                time_utc = None
                if "time_local" in event_data and "timezone" in event_data:
                    # New format: convert local time to UTC
                    time_local = event_data["time_local"]
                    tz_name = event_data["timezone"]
                    try:
                        # Parse the local time
                        local_tz = ZoneInfo(tz_name)
                        local_dt = datetime.strptime(
                            f"{event_date} {time_local}",
                            "%Y-%m-%d %H:%M"
                        ).replace(tzinfo=local_tz)

                        # Convert to UTC
                        utc_dt = local_dt.astimezone(timezone.utc)
                        time_utc = utc_dt.strftime("%H:%M")

                        logger.debug(
                            f"{event_type} {event_date}: {time_local} {tz_name} -> {time_utc} UTC"
                        )
                    except Exception as e:
                        logger.error(f"Error converting time for {event_type} {event_date}: {e}")
                        # Fallback to time_utc if provided
                        time_utc = event_data.get("time_utc")
                elif "time_utc" in event_data:
                    # Legacy format: direct UTC time
                    time_utc = event_data["time_utc"]
                elif "time" in event_data:
                    # Even older format: just "time"
                    time_utc = event_data["time"]

                event = MacroEvent(
                    event_type=event_type,
                    event_date=event_date,
                    time_utc=time_utc,
                    impact=event_data.get("impact", "high"),
                    source="manual"
                )
                self.db.upsert_event(event)
                loaded_count += 1
                logger.debug(f"Yuklendi: {event.event_type} {event.event_date} {time_utc} UTC")

            return loaded_count

        except Exception as e:
            logger.error(f"Override dosyasi yuklenirken hata: {e}")
            return loaded_count

    async def scrape_fomc_calendar(self):
        """
        Scrape FOMC meeting dates from Federal Reserve.

        FOMC meetings are typically 2 days, statement released on day 2 at 2:00 PM ET.
        Source: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
        """
        url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                html = resp.text

            # Parse FOMC dates from HTML
            # Format: "January 28-29" or "March 18-19"
            import re

            year = datetime.now().year

            # Find all meeting date patterns
            # Example: <div class="fomc-meeting__date">January 28-29</div>
            patterns = [
                r"(\w+)\s+(\d{1,2})-(\d{1,2})",  # "January 28-29"
                r"(\w+)\s+(\d{1,2})\*?",  # "March 18*" (single day)
            ]

            months = {
                "january": 1, "february": 2, "march": 3, "april": 4,
                "may": 5, "june": 6, "july": 7, "august": 8,
                "september": 9, "october": 10, "november": 11, "december": 12
            }

            for pattern in patterns:
                for match in re.finditer(pattern, html, re.IGNORECASE):
                    month_name = match.group(1).lower()
                    if month_name not in months:
                        continue

                    month = months[month_name]

                    # Get the last day (statement day)
                    if len(match.groups()) >= 3:
                        day = int(match.group(3))  # Second day of meeting
                    else:
                        day = int(match.group(2))

                    date_str = f"{year}-{month:02d}-{day:02d}"

                    # WARNING: This uses hardcoded UTC time, doesn't handle DST
                    # Prefer manual overrides with timezone-aware times
                    event = MacroEvent(
                        event_type="FOMC",
                        event_date=date_str,
                        time_utc="19:00",  # Approximate: 2 PM ET (doesn't handle DST)
                        impact="high",
                        source="fed"
                    )
                    self.db.upsert_event(event)
                    logger.info(f"Scraped FOMC: {date_str}")

        except Exception as e:
            logger.error(f"Error scraping FOMC calendar: {e}")

    async def scrape_cpi_calendar(self):
        """
        Scrape CPI release dates from Bureau of Labor Statistics.

        CPI released at 8:30 AM ET.
        Source: https://www.bls.gov/schedule/news_release/cpi.htm
        """
        url = "https://www.bls.gov/schedule/news_release/cpi.htm"

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                html = resp.text

            import re

            # BLS format varies; look for date patterns
            # Common: "Tuesday, January 14, 2025"
            pattern = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday),?\s+(\w+)\s+(\d{1,2}),?\s+(\d{4})"

            months = {
                "january": 1, "february": 2, "march": 3, "april": 4,
                "may": 5, "june": 6, "july": 7, "august": 8,
                "september": 9, "october": 10, "november": 11, "december": 12
            }

            for match in re.finditer(pattern, html, re.IGNORECASE):
                month_name = match.group(1).lower()
                if month_name not in months:
                    continue

                month = months[month_name]
                day = int(match.group(2))
                year = int(match.group(3))

                date_str = f"{year}-{month:02d}-{day:02d}"

                # WARNING: This uses hardcoded UTC time, doesn't handle DST
                # Prefer manual overrides with timezone-aware times
                event = MacroEvent(
                    event_type="CPI",
                    event_date=date_str,
                    time_utc="13:30",  # Approximate: 8:30 AM ET (doesn't handle DST)
                    impact="high",
                    source="bls"
                )
                self.db.upsert_event(event)
                logger.info(f"Scraped CPI: {date_str}")

        except Exception as e:
            logger.error(f"Error scraping CPI calendar: {e}")

    async def update_calendars(self):
        """Update all calendars (scrape + load overrides).

        Note: Scraping is disabled by default (config.enable_scraping=False).
        Manual overrides in events_override.yaml are the primary source.
        """
        if self.config.enable_scraping:
            logger.warning("Scraping enabled - this may overwrite manual overrides with incorrect data")
            await self.scrape_fomc_calendar()
            await self.scrape_cpi_calendar()
        else:
            logger.info("Scraping disabled - using manual overrides only")

        # Always load manual overrides (they take precedence via upsert)
        self.load_manual_overrides()

    def is_event_day(self, date_str: str) -> Tuple[bool, List[MacroEvent]]:
        """Check if a date has macro events."""
        events = self.db.get_events_for_date(date_str)
        return len(events) > 0, events


# =============================================================================
# STRATEGY ENGINE (Pure Function)
# =============================================================================

def calculate_mid(price: float, round_to: int = 1000) -> int:
    """Calculate mid price rounded to nearest round_to."""
    return round(price / round_to) * round_to


def is_odd_mid(mid: int, round_to: int = 1000) -> bool:
    """Check if mid is odd (87k, 89k, 91k, etc.)."""
    return (mid // round_to) % 2 == 1


def calculate_quality(distance: float, threshold_a: int, threshold_b: int) -> Quality:
    """Determine entry quality based on distance from mid."""
    if distance <= threshold_a:
        return Quality.A
    elif distance <= threshold_b:
        return Quality.B
    else:
        return Quality.NO_TRADE


def calculate_pin_risk(
    candles_30m: List[OHLCV],
    threshold_high: float,
    threshold_med: float
) -> Tuple[PinRisk, Optional[float]]:
    """
    Calculate pin risk from first 30 minutes of trading.

    Returns: (PinRisk, range30_pct)
    """
    if not candles_30m or len(candles_30m) < 5:
        return PinRisk.WAITING, None

    # Get price at 16:00 (first candle open)
    price_16 = candles_30m[0].open

    # Get max high and min low in the 30 min window
    max_high = max(c.high for c in candles_30m)
    min_low = min(c.low for c in candles_30m)

    # Calculate range percentage
    range30_pct = (max_high - min_low) / price_16

    # Dusuk range = sakin market = LOW risk
    # Yuksek range = volatil market = HIGH risk
    if range30_pct > threshold_high:
        return PinRisk.HIGH, range30_pct
    elif range30_pct > threshold_med:
        return PinRisk.MED, range30_pct
    else:
        return PinRisk.LOW, range30_pct


def build_action_plan(
    quality: Quality,
    event_mode: bool,
    pin_risk: PinRisk,
    avg_entry_estimate: Optional[float] = None
) -> ActionPlan:
    """
    Generate concrete entry/exit plan based on strategy conditions.

    Playbook modes (oncelik sirasi):
    1) Pin MED: pin=MED -> hizli gir/cik (pin riski event'i override eder)
    2) Event:   event_mode=ON -> hizli giris, erken cikis
    3) Normal:  event_mode=OFF, pin=LOW -> tam grid

    avg_entry_estimate: Verilirse TP1 = max(avg+0.06, 0.32)
                        Verilmezse TP1 = 0.32 (guvenli varsayilan)
    """
    notes = []

    # Calculate dynamic TP1 based on avg entry
    if avg_entry_estimate is not None:
        tp1 = max(avg_entry_estimate + 0.06, 0.32)
    else:
        tp1 = 0.32  # Safe default

    # 1) PIN MED MODE: pin=MED -> hizli gir/cik (en yuksek oncelik)
    # Pin riski varsa event olsa bile bu rejimi kullan
    if pin_risk == PinRisk.MED:
        # Quick in, quick out - sabit TP1 kullan (avg bilinmiyor)
        tp1_pin = 0.31 if avg_entry_estimate is None else max(avg_entry_estimate + 0.05, 0.31)
        entry_levels = [
            EntryLevel(price_low=0.26, price_high=0.27, pct=50),
            EntryLevel(price_low=0.24, price_high=0.26, pct=50),
        ]
        exit_levels = [
            ExitLevel(target=round(tp1_pin, 2), pct=60),
            ExitLevel(target=0.35, pct=40),
        ]
        notes.append("Pin riski var, hizli al-hizli sat.")

    # 2) EVENT MODE: event_mode=ON
    elif event_mode:
        # Faster entry (don't chase 0.20), earlier exits
        entry_levels = [
            EntryLevel(price_low=0.26, price_high=0.28, pct=50),
            EntryLevel(price_low=0.24, price_high=0.26, pct=50),
        ]
        exit_levels = [
            ExitLevel(target=0.34, pct=50),  # 0.33-0.35 arasi, 0.34 kullan
            ExitLevel(target=0.39, pct=50),  # 0.38-0.40 arasi, 0.39 kullan
        ]
        notes.append("Satis emirlerini onceden diz (spike kisa surer).")

    # 3) NORMAL MODE: event_mode=OFF, pin=LOW
    elif not event_mode and pin_risk == PinRisk.LOW:
        entry_levels = [
            EntryLevel(price_low=0.27, price_high=0.28, pct=30),
            EntryLevel(price_low=0.24, price_high=0.26, pct=40),
            EntryLevel(price_low=0.00, price_high=0.24, pct=30),  # <0.24 gosterimi icin
        ]
        exit_levels = [
            ExitLevel(target=round(tp1, 2), pct=30),
            ExitLevel(target=0.35, pct=40),
            ExitLevel(target=0.40, pct=30),
        ]
        notes.append("Spike olursa ilk hedefte agresif realizasyon.")

    # Fallback (olmamasi lazim ama guvenlik icin)
    else:
        entry_levels = [
            EntryLevel(price_low=0.27, price_high=0.28, pct=30),
            EntryLevel(price_low=0.24, price_high=0.26, pct=40),
            EntryLevel(price_low=0.00, price_high=0.24, pct=30),
        ]
        exit_levels = [
            ExitLevel(target=0.32, pct=30),
            ExitLevel(target=0.35, pct=40),
            ExitLevel(target=0.40, pct=30),
        ]

    return ActionPlan(
        entry_levels=entry_levels,
        exit_levels=exit_levels,
        time_stop="18:00 TSI",
        risk_notes=notes
    )


def run_strategy(
    price: float,
    candles_30m: List[OHLCV],
    is_event_day: bool,
    events: List[MacroEvent],
    current_time_tsi: datetime,
    config: Config,
    no_price: Optional[float] = None
) -> StrategyDecision:
    """
    Main strategy engine - pure function.

    Args:
        price: BTC fiyati
        candles_30m: Ilk 30 dakika mumlar
        is_event_day: Event gunu mu
        events: Event listesi
        current_time_tsi: TSI zamani
        config: Bot config
        no_price: Manuel girilen NO token fiyati (early warning icin)

    Returns a complete decision with all reasoning.
    """
    reason_codes = []
    notes_parts = []

    # 1. Calculate mid
    mid = calculate_mid(price, config.mid_round)

    # 2. Check odd-mid
    odd_mid = is_odd_mid(mid, config.mid_round)
    if not odd_mid:
        reason_codes.append("EVEN_MID")
        notes_parts.append(f"Mid ${mid:,} is even - no edge")

    # 3. Calculate distance
    distance = abs(price - mid)

    # 4. Determine quality
    quality = calculate_quality(distance, config.entry_center_a, config.entry_center_b)
    if quality == Quality.NO_TRADE:
        reason_codes.append("DISTANCE_TOO_FAR")
        notes_parts.append(f"Mesafe cok uzak: ${distance:.0f} > ${config.entry_center_b} (islem yok)")
    elif quality == Quality.B:
        reason_codes.append("B_QUALITY")
        notes_parts.append(f"B kalite: orta noktadan ${distance:.0f} uzakta (riskli giris)")
    else:
        reason_codes.append("A_QUALITY")
        notes_parts.append(f"A kalite: orta noktadan ${distance:.0f} uzakta (ideal giris)")

    # 5. Check trading window
    session_start = current_time_tsi.replace(
        hour=config.session_start_hour,
        minute=config.session_start_minute,
        second=0,
        microsecond=0
    )
    session_end = current_time_tsi.replace(
        hour=config.session_end_hour,
        minute=config.session_end_minute,
        second=0,
        microsecond=0
    )
    pin_cutoff = session_start + timedelta(minutes=config.pin_window_minutes)

    in_window = session_start <= current_time_tsi <= session_end
    past_pin_window = current_time_tsi >= pin_cutoff

    # 6. Calculate pin risk (only if inside window)
    pin_risk = None
    range30_pct = None

    if not in_window:
        # Outside window - skip pin calculation entirely
        reason_codes.append("OUTSIDE_WINDOW")
        notes_parts.append("Islem penceresi disinda (16:00-18:00 TSI arasi bekleniyor)")
        pin_risk = PinRisk.WAITING  # Doesn't matter, will be hard-stopped anyway
    elif not past_pin_window:
        # Inside window but before 16:30 - waiting for pin data
        pin_risk = PinRisk.WAITING
        reason_codes.append("WAIT_FOR_16_30")
        notes_parts.append("Pin riski hesaplaniyor: 16:30 bekleniyor")
    else:
        # Inside window and past 16:30 - calculate pin risk
        pin_risk, range30_pct = calculate_pin_risk(
            candles_30m,
            config.pin_threshold_high,
            config.pin_threshold_med
        )

        if pin_risk == PinRisk.HIGH:
            reason_codes.append("PIN_RISK_HIGH")
            notes_parts.append(f"YUKSEK pin riski: %{range30_pct*100:.2f} aralik (islem yok)")
        elif pin_risk == PinRisk.MED:
            reason_codes.append("PIN_RISK_MED")
            notes_parts.append(f"ORTA pin riski: %{range30_pct*100:.2f} aralik (pozisyon %50)")
        elif pin_risk == PinRisk.LOW:
            reason_codes.append("PIN_RISK_LOW")
            notes_parts.append("DUSUK pin riski (tam pozisyon)")

    # 7. Event mode
    event_mode = is_event_day
    if event_mode:
        event_types = [e.event_type for e in events]
        reason_codes.append("EVENT_MODE")
        notes_parts.append(f"ETKINLIK GUNU: {', '.join(event_types)} (volatilite bekleniyor)")

    # 8. Determine should_trade
    should_trade = True

    # Hard stops (any of these = NO TRADE)
    if not odd_mid:
        should_trade = False
    if quality == Quality.NO_TRADE:
        should_trade = False
    if not in_window:
        should_trade = False
    if pin_risk == PinRisk.HIGH:
        should_trade = False
    if pin_risk == PinRisk.WAITING:
        should_trade = False  # Can't decide yet
    if quality == Quality.B and not event_mode:
        # B quality on non-event day = HARD STOP (not just size reduction)
        should_trade = False
        reason_codes.append("B_QUALITY_NO_EVENT")
        notes_parts.append("B KALITE + NORMAL GUN: Riskli giris + dusuk volatilite = ISLEM YOK")

    # 9. Calculate recommended size
    if not should_trade:
        recommended_size_pct = 0
    elif pin_risk == PinRisk.MED:
        # MED pin risk: reduce size to 50%
        recommended_size_pct = 50
        reason_codes.append("SIZE_CUT_PIN")
        notes_parts.append("Pin riski nedeniyle pozisyon %50'ye dusuruldu")
    elif quality == Quality.B and event_mode:
        # B quality on event day: 50% size
        recommended_size_pct = 50
        notes_parts.append("B KALITE + ETKINLIK GUNU: Riskli giris ama volatilite var = %50 pozisyon")
    elif event_mode:
        # A quality on event day: conservative 50%
        recommended_size_pct = 50
        notes_parts.append("A KALITE + ETKINLIK GUNU: Ihtiyatli yaklasim = %50 pozisyon")
    else:
        # A quality, normal day, low pin risk: full size
        recommended_size_pct = 100
        notes_parts.append("A KALITE + NORMAL GUN: Ideal kosullar = %100 pozisyon")

    # Build notes
    notes = " | ".join(notes_parts) if notes_parts else "Tum kosullar uygun"

    # 10. Generate action plan (only if should_trade)
    action_plan = None
    if should_trade:
        action_plan = build_action_plan(
            quality=quality,
            event_mode=event_mode,
            pin_risk=pin_risk,
            avg_entry_estimate=None  # Kullanici verirse ortalama giris fiyati
        )

    # 11. Early Warning calculation (pencere disinda temkinli erken giris)
    # Kosullar:
    #   - early_enabled = True (config)
    #   - odd_mid = True (tek orta nokta)
    #   - distance <= early_mid_dist (varsayilan $200)
    #   - no_price verilmis ve <= early_no_max (varsayilan 0.25)
    #   - not in_window (pencere disinda)
    early_ok = False
    early_action_plan = None

    if config.early_enabled and not in_window:
        # Pencere disinda - early kosullarini kontrol et
        early_conditions_met = (
            odd_mid and
            distance <= config.early_mid_dist and
            no_price is not None and
            no_price <= config.early_no_max
        )

        if early_conditions_met:
            early_ok = True
            # Early action plan: %25 pozisyon, tek giris seviyesi, iki cikis
            early_action_plan = EarlyActionPlan(
                entry_low=0.22,
                entry_high=config.early_no_max,  # 0.25
                size_pct=config.early_size_pct,  # 25
                exit_levels=[
                    ExitLevel(target=0.32, pct=50),
                    ExitLevel(target=0.35, pct=50),
                ]
            )

    return StrategyDecision(
        should_trade=should_trade,
        market_mid=mid,
        is_odd_mid=odd_mid,
        mid_distance=distance,
        quality=quality,
        event_mode=event_mode,
        pin_risk=pin_risk,
        range30_pct=range30_pct,
        recommended_size_pct=recommended_size_pct,
        reason_codes=reason_codes,
        notes=notes,
        action_plan=action_plan,
        early_ok=early_ok,
        early_action_plan=early_action_plan
    )


# =============================================================================
# TELEGRAM MESSAGE FORMATTING
# =============================================================================

def format_signal_message(
    decision: StrategyDecision,
    price: float,
    current_time_tsi: datetime,
    events: List[MacroEvent],
    no_price: Optional[float] = None
) -> str:
    """Format strategy decision as Telegram message.

    GİR: Full action plan with entry/exit ladders
    GİRME: Single paragraph with reason and retry hint
    Early Warning: Pencere disinda temkinli erken giris onerisi
    """

    # =========================================================================
    # GİRME - Single compact output
    # =========================================================================
    if not decision.should_trade:
        # Build reason string
        reason_parts = []

        if not decision.is_odd_mid:
            reason_parts.append(f"Cift orta nokta (${decision.market_mid:,}) - tek olmali")
        if decision.quality == Quality.NO_TRADE:
            reason_parts.append(f"Mesafe cok uzak: ${decision.mid_distance:.0f} > $500")
        if decision.quality == Quality.B and not decision.event_mode:
            reason_parts.append("B kalite + normal gun (riskli giris, dusuk volatilite)")
        if decision.pin_risk == PinRisk.HIGH:
            pct = f" (%{decision.range30_pct*100:.2f} aralik)" if decision.range30_pct else ""
            reason_parts.append(f"YUKSEK pin riski{pct}")
        if "OUTSIDE_WINDOW" in decision.reason_codes:
            reason_parts.append("Pencere disinda (16:00-18:00 TSI bekleniyor)")
        elif decision.pin_risk == PinRisk.WAITING:
            # Only show "waiting" if inside window but before 16:30
            reason_parts.append("Pin verisi bekleniyor (16:30)")

        reason = ", ".join(reason_parts) if reason_parts else "Kosullar uygun degil"

        # Retry hint (check window first, then pin waiting)
        retry = ""
        if "OUTSIDE_WINDOW" in decision.reason_codes:
            retry = " | Tekrar: 16:00-18:00 TSI arasi"
        elif decision.pin_risk == PinRisk.WAITING:
            retry = " | Tekrar: 16:30 sonrasi"

        # Build main output
        output = f"KARAR: GIRME | Sebep: {reason}{retry}"

        # =====================================================================
        # EARLY WARNING section (pencere disinda temkinli erken giris)
        # =====================================================================
        if decision.early_ok and decision.early_action_plan:
            early = decision.early_action_plan
            output += "\n\n"
            output += "─" * 30 + "\n"
            output += "EARLY WARNING (temkinli erken alim)\n"
            output += "─" * 30 + "\n"
            output += f"NO fiyati: {no_price:.2f}\n"
            output += f"Distance: ${decision.mid_distance:.0f} (max $200)\n"
            output += f"Size: %{early.size_pct}\n\n"
            output += f"GIRIS: {early.entry_low:.2f}-{early.entry_high:.2f}\n"
            output += "CIKIS:\n"
            for exit_lvl in early.exit_levels:
                output += f"- %{exit_lvl.pct} @ {exit_lvl.target:.2f}\n"
            output += "\n"
            output += "NOT: Pin verisi yok, temkinli ol. 16:30'da yeniden kontrol et."

        return output

    # =========================================================================
    # GİR - Full action plan
    # =========================================================================
    lines = []

    # Header line: Decision + Size + Context
    event_str = "ON" if decision.event_mode else "OFF"
    pin_str = decision.pin_risk.value if decision.pin_risk else "N/A"
    lines.append(f"KARAR: GIR | Size: %{decision.recommended_size_pct}")
    lines.append(f"Mid: {decision.market_mid:,} | Distance: {decision.mid_distance:.0f} | Pin: {pin_str} | Event: {event_str}")
    lines.append("")

    # Action plan
    if decision.action_plan:
        plan = decision.action_plan

        # Entry ladder
        lines.append("GIRIS (NO):")
        for entry in plan.entry_levels:
            if entry.price_low == 0.0:  # "<X" gosterimi (en dusuk seviye)
                lines.append(f"- %{entry.pct} @ <{entry.price_high:.2f}")
            else:
                # Duzgun siralama: dusuk-yuksek (orn: 0.24-0.26)
                lines.append(f"- %{entry.pct} @ {entry.price_low:.2f}-{entry.price_high:.2f}")
        lines.append("")

        # Exit ladder
        lines.append("CIKIS (NO):")
        for exit_lvl in plan.exit_levels:
            lines.append(f"- %{exit_lvl.pct} @ {exit_lvl.target:.2f}")
        lines.append("")

        # Hard exit
        lines.append(f"SERT CIKIS: {plan.time_stop}")

        # Note
        if plan.risk_notes:
            lines.append(f"NOT: {plan.risk_notes[0]}")

    return "\n".join(lines)


def format_status_message(
    price: float,
    current_time_tsi: datetime,
    is_event_day: bool,
    events: List[MacroEvent],
    config: Config
) -> str:
    """Format status message."""

    mid = calculate_mid(price, config.mid_round)
    odd_mid = is_odd_mid(mid, config.mid_round)
    distance = abs(price - mid)

    session_start = current_time_tsi.replace(
        hour=config.session_start_hour,
        minute=config.session_start_minute,
        second=0
    )
    session_end = current_time_tsi.replace(
        hour=config.session_end_hour,
        minute=config.session_end_minute,
        second=0
    )

    in_window = session_start <= current_time_tsi <= session_end

    if current_time_tsi < session_start:
        time_to_start = session_start - current_time_tsi
        window_status = f"Acilisa {time_to_start.seconds // 60} dk"
    elif current_time_tsi > session_end:
        window_status = "Kapandi"
    else:
        time_to_end = session_end - current_time_tsi
        window_status = f"Acik ({time_to_end.seconds // 60} dk kaldi)"

    lines = [
        f"POLY STATUS",
        f"{'=' * 25}",
        f"Zaman: {current_time_tsi.strftime('%H:%M')} TSI",
        f"BTC: ${price:,.0f}",
        f"Mid: ${mid:,} ({'tek' if odd_mid else 'cift'})",
        f"Distance: ${distance:.0f}",
        f"Window: {window_status}",
        f"Event: {'EVET - ' + ', '.join(e.event_type for e in events) if is_event_day else 'Hayir'}",
    ]

    return "\n".join(lines)


def format_explain_message() -> str:
    """Format strategy explanation message."""

    return """POLY STRATEJI ACIKLAMASI
========================

1) MARKET SECIMI
   - Mid = round(fiyat/1000)*1000
   - Odd-mid zorunlu: 87k, 89k, 91k, 93k, 95k...
   - Band: [mid-1000, mid+1000]

2) GIRIS KALITESI
   - A: |fiyat - mid| <= $300 (gir)
   - B: $300-$500 (sadece event gunu)
   - >$500: GIRME

3) PIN FILTRESI (16:00-16:30)
   - HIGH: range < %0.15 → GIRME
   - MED: %0.15-%0.22 → %50 boyut
   - LOW: >= %0.22 → normal

4) EVENT MODU (FOMC/CPI)
   - Daha kucuk pozisyon (%50)
   - Daha disiplinli cikis

5) KARAR SIRASI
   1. Odd-mid mi? (hayir → GIRME)
   2. Distance < $500? (hayir → GIRME)
   3. 16:00-18:00 arasi mi? (hayir → GIRME)
   4. Pin risk HIGH mi? (evet → GIRME)
   5. Hepsi OK → GIR
"""


# =============================================================================
# TELEGRAM BOT HANDLERS
# =============================================================================

class PolyBot:
    """Telegram bot for Polymarket signals."""

    def __init__(self, config: Config):
        self.config = config
        self.db = Database(config.db_path)
        self.binance = BinanceClient(config)
        self.binance_ws = BinanceWebSocket(config)  # Real-time price via WebSocket
        self.calendar = CalendarManager(config, self.db)
        self.app: Optional[Application] = None
        self.auto_monitor: Optional[AutoSignalMonitor] = None  # Auto signal monitor

    def _check_allowed(self, chat_id: int) -> bool:
        """Check if chat is in allowlist."""
        if not self.config.allowed_chat_ids:
            return True  # No allowlist = allow all
        return chat_id in self.config.allowed_chat_ids

    def _get_current_time_tsi(self) -> datetime:
        """Get current time in TSI (UTC+3)."""
        utc_now = datetime.now(timezone.utc)
        tsi_offset = timedelta(hours=self.config.timezone_offset)
        return utc_now + tsi_offset

    def _get_current_date_et(self) -> str:
        """Get current date in ET (America/New_York) for event checking.

        Event dates in DB are stored as ET calendar dates, so we must
        check against ET date, not TSI date.
        """
        utc_now = datetime.now(timezone.utc)
        et_now = utc_now.astimezone(ZoneInfo("America/New_York"))
        return et_now.strftime("%Y-%m-%d")

    async def cmd_poly(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        no_price: Optional[float] = None
    ):
        """Handle /poly command - generate signal.

        Args:
            update: Telegram update
            context: Telegram context
            no_price: Manuel girilmis NO token fiyati (opsiyonel, early warning icin)
        """
        chat_id = update.effective_chat.id

        if not self._check_allowed(chat_id):
            await update.message.reply_text("Bu chat icin yetki yok.")
            return

        try:
            # Fetch market data
            market_data = await self.binance.get_market_data()

            # Get current time in TSI
            current_time_tsi = self._get_current_time_tsi()

            # Check for events (use ET date since event_date is ET calendar date)
            et_date = self._get_current_date_et()
            is_event_day, events = self.calendar.is_event_day(et_date)

            # Run strategy
            decision = run_strategy(
                price=market_data.price,
                candles_30m=market_data.candles_30m,
                is_event_day=is_event_day,
                events=events,
                current_time_tsi=current_time_tsi,
                config=self.config,
                no_price=no_price  # Early warning icin NO fiyati
            )

            # Log to database
            self.db.log_signal(chat_id, decision, market_data.price)

            # Format and send message
            message = format_signal_message(
                decision,
                market_data.price,
                current_time_tsi,
                events,
                no_price=no_price  # NO fiyatini mesaja ekle
            )

            await update.message.reply_text(message)

        except Exception as e:
            logger.error(f"Error in /poly: {e}", exc_info=True)
            await update.message.reply_text(f"Hata: {str(e)}")

    async def cmd_poly_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /poly status command."""
        chat_id = update.effective_chat.id

        if not self._check_allowed(chat_id):
            await update.message.reply_text("Bu chat icin yetki yok.")
            return

        try:
            market_data = await self.binance.get_market_data()
            current_time_tsi = self._get_current_time_tsi()

            # Use ET date for event check (event_date is ET calendar date)
            et_date = self._get_current_date_et()
            is_event_day, events = self.calendar.is_event_day(et_date)

            message = format_status_message(
                market_data.price,
                current_time_tsi,
                is_event_day,
                events,
                self.config
            )

            await update.message.reply_text(message)

        except Exception as e:
            logger.error(f"Error in /poly status: {e}", exc_info=True)
            await update.message.reply_text(f"Hata: {str(e)}")

    async def cmd_poly_explain(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /poly explain command."""
        chat_id = update.effective_chat.id

        if not self._check_allowed(chat_id):
            await update.message.reply_text("Bu chat icin yetki yok.")
            return

        message = format_explain_message()
        await update.message.reply_text(message)

    async def cmd_poly_update_calendar(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /poly calendar command - update event calendar."""
        chat_id = update.effective_chat.id

        if not self._check_allowed(chat_id):
            await update.message.reply_text("Bu chat icin yetki yok.")
            return

        try:
            scraping_status = "ON" if self.config.enable_scraping else "OFF"
            await update.message.reply_text(f"Takvim yenileniyor... (Scraping: {scraping_status})")
            await self.calendar.update_calendars()

            # Show what was loaded
            if self.config.enable_scraping:
                await update.message.reply_text("Takvim guncellendi (scrape + override).")
            else:
                await update.message.reply_text("Takvim yenilendi (sadece override reload).")
        except Exception as e:
            logger.error(f"Error updating calendar: {e}", exc_info=True)
            await update.message.reply_text(f"Hata: {str(e)}")

    async def cmd_poly_backtest(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /poly backtest command - show recent signals."""
        chat_id = update.effective_chat.id

        if not self._check_allowed(chat_id):
            await update.message.reply_text("Bu chat icin yetki yok.")
            return

        try:
            signals = self.db.get_recent_signals(limit=10)

            if not signals:
                await update.message.reply_text("Henuz sinyal kaydi yok.")
                return

            lines = ["SON 10 SINYAL", "=" * 25]

            for s in signals:
                ts = s["ts_utc"][:16] if s["ts_utc"] else "N/A"
                decision = "GIR" if s["decision"] else "GIRME"
                lines.append(f"{ts} | ${s['price']:.0f} | {decision}")

            await update.message.reply_text(chr(10).join(lines))

        except Exception as e:
            logger.error(f"Error in /poly backtest: {e}", exc_info=True)
            await update.message.reply_text(f"Hata: {str(e)}")

    def _parse_no_price(self, args: List[str]) -> Optional[float]:
        """Parse no=X.XX parameter from args.

        Examples:
            /poly no=0.24 -> 0.24
            /poly no=0.22 -> 0.22
            /poly -> None

        Returns:
            NO token fiyati veya None
        """
        import re
        for arg in args:
            # no=0.24 formatini parse et
            match = re.match(r'^no=(\d+\.?\d*)$', arg.lower())
            if match:
                try:
                    return float(match.group(1))
                except ValueError:
                    pass
        return None

    async def handle_poly_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Main handler for /poly command with subcommands.

        Kullanim:
            /poly           - Sinyal uret
            /poly no=0.24   - NO fiyati ile sinyal (early warning icin)
            /poly status    - Gun ozeti
            /poly explain   - Strateji aciklama
            /poly calendar  - Takvim guncelle
            /poly backtest  - Son sinyaller
        """

        # Get subcommand from args
        args = context.args if context.args else []

        # Check for subcommands first
        if args and args[0].lower() in ("status", "explain", "calendar", "backtest"):
            if args[0].lower() == "status":
                await self.cmd_poly_status(update, context)
            elif args[0].lower() == "explain":
                await self.cmd_poly_explain(update, context)
            elif args[0].lower() == "calendar":
                await self.cmd_poly_update_calendar(update, context)
            elif args[0].lower() == "backtest":
                await self.cmd_poly_backtest(update, context)
            return

        # Parse no=X.XX parameter
        no_price = self._parse_no_price(args)

        # If args exist but not a known subcommand or no= parameter, show help
        if args and no_price is None and not args[0].lower().startswith("no="):
            await update.message.reply_text(
                "Bilinmeyen komut. Kullanim:\n"
                "/poly - Sinyal uret\n"
                "/poly no=0.24 - NO fiyati ile sinyal\n"
                "/poly status - Gun ozeti\n"
                "/poly explain - Strateji aciklama\n"
                "/poly calendar - Takvim guncelle\n"
                "/poly backtest - Son sinyaller"
            )
            return

        # Run main signal command with optional NO price
        await self.cmd_poly(update, context, no_price=no_price)

    def setup_handlers(self):
        """Setup command handlers."""
        self.app.add_handler(CommandHandler("poly", self.handle_poly_command))

    async def start(self):
        """Start the bot."""
        if not self.config.telegram_token:
            raise ValueError("TELEGRAM_BOT_TOKEN environment variable not set")

        # Initialize application
        self.app = Application.builder().token(self.config.telegram_token).build()

        # Setup handlers
        self.setup_handlers()

        # Load manual event overrides
        event_count = self.calendar.load_manual_overrides()
        if event_count > 0:
            logger.info(f"Override'dan {event_count} etkinlik yuklendi")
        else:
            logger.info("Override dosyasinda etkinlik yok (data/events_override.yaml)")

        # Start Binance WebSocket for real-time price
        await self.binance_ws.start()

        logger.info("Bot baslatiliyor...")
        logger.info(f"Izin verilen chat ID'leri: {self.config.allowed_chat_ids}")

        # Start polling
        await self.app.initialize()
        await self.app.start()
        await self.app.updater.start_polling()

        # Start auto signal monitor (after app is ready)
        self.auto_monitor = AutoSignalMonitor(self)
        await self.auto_monitor.start()

        logger.info("Bot calisiyor. Durdurmak icin Ctrl+C.")

        # Keep running
        try:
            while True:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            pass
        finally:
            await self.stop()

    async def stop(self):
        """Stop the bot."""
        # Stop auto monitor first
        if self.auto_monitor:
            await self.auto_monitor.stop()

        # Stop WebSocket
        await self.binance_ws.stop()

        if self.app:
            await self.app.updater.stop()
            await self.app.stop()
            await self.app.shutdown()
        logger.info("Bot stopped.")


# =============================================================================
# MAIN
# =============================================================================

def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(description="Polymarket BTC Signal Bot")
    parser.add_argument("--token", type=str, help="Telegram bot token")
    parser.add_argument("--chat-ids", type=str, help="Allowed chat IDs (comma-separated)")
    parser.add_argument("--db", type=str, default="data/poly_signals.db", help="Database path")
    parser.add_argument("--update-calendar", action="store_true", help="Update calendar and exit")

    args = parser.parse_args()

    # Build config
    config = Config(
        telegram_token=args.token or os.getenv("TELEGRAM_BOT_TOKEN", ""),
        db_path=args.db
    )

    if args.chat_ids:
        config.allowed_chat_ids = [int(x.strip()) for x in args.chat_ids.split(",")]

    # Create bot
    bot = PolyBot(config)

    # If just updating calendar
    if args.update_calendar:
        async def update():
            await bot.calendar.update_calendars()
            print("Calendar updated!")
        asyncio.run(update())
        return

    # Run bot
    try:
        asyncio.run(bot.start())
    except KeyboardInterrupt:
        logger.info("Interrupted by user")


if __name__ == "__main__":
    main()
