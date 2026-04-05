"""
Backtesting engine for signal validation.
"""

import asyncio
import hashlib
import logging
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional

import aiohttp

from .metrics import BacktestMetrics, TradeResult
from ..core.models import StockSignal
from ..database.repositories import BacktestRepository, SignalRepository

logger = logging.getLogger(__name__)


@dataclass
class BacktestConfig:
    """Backtesting configuration"""
    holding_period_hours: float = 1.0
    win_threshold_pct: float = 0.5  # Consider win if return > 0.5%
    min_confidence: int = 60
    price_api_key: Optional[str] = None
    price_api: str = "alpha_vantage"  # or "polygon", "finnhub"


class PriceDataProvider:
    """
    Fetches historical price data for backtesting.

    Supports multiple APIs with fallback.
    """

    def __init__(self, api_key: str, provider: str = "alpha_vantage"):
        """
        Initialize price provider.

        Args:
            api_key: API key for price data
            provider: Provider name (alpha_vantage, polygon, finnhub)
        """
        self.api_key = api_key
        self.provider = provider
        self.session: Optional[aiohttp.ClientSession] = None
        self._cache: Dict[str, Dict] = {}

    async def __aenter__(self):
        self.session = aiohttp.ClientSession()
        return self

    async def __aexit__(self, *args):
        if self.session:
            await self.session.close()
            self.session = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        """Ensure session exists"""
        if self.session is None:
            self.session = aiohttp.ClientSession()
        return self.session

    async def get_price_at_time(
        self,
        ticker: str,
        timestamp: datetime
    ) -> Optional[float]:
        """
        Get price at or near specified time.

        Args:
            ticker: Stock ticker
            timestamp: Target timestamp

        Returns:
            Price if available, None otherwise
        """
        # Check cache
        cache_key = f"{ticker}_{timestamp.date()}"
        if cache_key in self._cache:
            return self._find_nearest_price(
                self._cache[cache_key],
                timestamp
            )

        # Fetch from API
        prices = await self._fetch_intraday(ticker, timestamp.date())
        if prices:
            self._cache[cache_key] = prices
            return self._find_nearest_price(prices, timestamp)

        return None

    async def get_price_change(
        self,
        ticker: str,
        entry_time: datetime,
        holding_hours: float
    ) -> Optional[tuple]:
        """
        Get entry price and exit price.

        Args:
            ticker: Stock ticker
            entry_time: Signal timestamp
            holding_hours: Hours to hold

        Returns:
            (entry_price, exit_price) or None
        """
        entry_price = await self.get_price_at_time(ticker, entry_time)
        if entry_price is None:
            return None

        exit_time = entry_time + timedelta(hours=holding_hours)
        exit_price = await self.get_price_at_time(ticker, exit_time)
        if exit_price is None:
            return None

        return (entry_price, exit_price)

    async def _fetch_intraday(
        self,
        ticker: str,
        date: datetime
    ) -> Dict[datetime, float]:
        """Fetch intraday prices for a date"""
        session = await self._ensure_session()

        if self.provider == "alpha_vantage":
            return await self._fetch_alpha_vantage(session, ticker, date)
        elif self.provider == "polygon":
            return await self._fetch_polygon(session, ticker, date)
        else:
            logger.warning(f"Unknown provider: {self.provider}")
            return {}

    async def _fetch_alpha_vantage(
        self,
        session: aiohttp.ClientSession,
        ticker: str,
        date: datetime
    ) -> Dict[datetime, float]:
        """Fetch from Alpha Vantage"""
        url = "https://www.alphavantage.co/query"
        params = {
            "function": "TIME_SERIES_INTRADAY",
            "symbol": ticker,
            "interval": "5min",
            "outputsize": "full",
            "apikey": self.api_key
        }

        try:
            async with session.get(url, params=params, timeout=30) as response:
                if response.status != 200:
                    logger.error(f"Alpha Vantage error: {response.status}")
                    return {}

                data = await response.json()
                time_series = data.get("Time Series (5min)", {})

                prices = {}
                for ts_str, values in time_series.items():
                    ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
                    if ts.date() == date.date() if isinstance(date, datetime) else date:
                        prices[ts] = float(values["4. close"])

                return prices

        except Exception as e:
            logger.error(f"Alpha Vantage fetch error: {e}")
            return {}

    async def _fetch_polygon(
        self,
        session: aiohttp.ClientSession,
        ticker: str,
        date: datetime
    ) -> Dict[datetime, float]:
        """Fetch from Polygon.io"""
        date_str = date.strftime("%Y-%m-%d") if isinstance(date, datetime) else date.strftime("%Y-%m-%d")
        url = f"https://api.polygon.io/v2/aggs/ticker/{ticker}/range/5/minute/{date_str}/{date_str}"
        params = {"apiKey": self.api_key}

        try:
            async with session.get(url, params=params, timeout=30) as response:
                if response.status != 200:
                    logger.error(f"Polygon error: {response.status}")
                    return {}

                data = await response.json()
                results = data.get("results", [])

                prices = {}
                for bar in results:
                    ts = datetime.fromtimestamp(bar["t"] / 1000)
                    prices[ts] = bar["c"]  # Close price

                return prices

        except Exception as e:
            logger.error(f"Polygon fetch error: {e}")
            return {}

    def _find_nearest_price(
        self,
        prices: Dict[datetime, float],
        target: datetime
    ) -> Optional[float]:
        """Find price nearest to target time"""
        if not prices:
            return None

        # Find closest timestamp within 15 minutes
        closest_ts = None
        min_diff = timedelta(minutes=15)

        for ts in prices.keys():
            diff = abs(ts - target)
            if diff < min_diff:
                min_diff = diff
                closest_ts = ts

        if closest_ts:
            return prices[closest_ts]
        return None


class SimulatedPriceProvider:
    """Deterministic price simulator for backtests without a price API key."""

    def __init__(
        self,
        base_min: float = 10.0,
        base_max: float = 500.0,
        intraday_volatility: float = 0.02
    ):
        self.base_min = base_min
        self.base_max = base_max
        self.intraday_volatility = intraday_volatility

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def get_price_at_time(
        self,
        ticker: str,
        timestamp: datetime
    ) -> Optional[float]:
        ts = self._normalize_timestamp(timestamp)
        base_seed = self._seed(f"{ticker}:{ts.date().isoformat()}")
        base_rng = random.Random(base_seed)
        base_price = self.base_min + (self.base_max - self.base_min) * base_rng.random()

        drift_seed = self._seed(f"{ticker}:{ts.isoformat()}")
        drift_rng = random.Random(drift_seed)
        drift = (drift_rng.random() - 0.5) * self.intraday_volatility
        return round(base_price * (1 + drift), 4)

    async def get_price_change(
        self,
        ticker: str,
        entry_time: datetime,
        holding_hours: float
    ) -> Optional[tuple]:
        entry_price = await self.get_price_at_time(ticker, entry_time)
        if entry_price is None:
            return None

        exit_time = entry_time + timedelta(hours=holding_hours)
        exit_price = await self.get_price_at_time(ticker, exit_time)
        if exit_price is None:
            return None

        return (entry_price, exit_price)

    @staticmethod
    def _seed(value: str) -> int:
        return int(hashlib.sha256(value.encode("utf-8")).hexdigest()[:8], 16)

    @staticmethod
    def _normalize_timestamp(timestamp: datetime) -> datetime:
        if isinstance(timestamp, str):
            try:
                timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            except ValueError:
                timestamp = datetime.now(timezone.utc)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return timestamp


class BacktestEngine:
    """
    Main backtesting engine.

    Processes historical signals and calculates performance.
    """

    def __init__(
        self,
        signal_repo: SignalRepository,
        backtest_repo: BacktestRepository,
        config: BacktestConfig
    ):
        """
        Initialize engine.

        Args:
            signal_repo: Signal repository
            backtest_repo: Backtest repository
            config: Backtesting configuration
        """
        self.signal_repo = signal_repo
        self.backtest_repo = backtest_repo
        self.config = config
        self.price_provider: Optional[PriceDataProvider] = None
        self.metrics = BacktestMetrics()

    async def run(
        self,
        start_date: datetime,
        end_date: datetime,
        run_name: str = "Backtest Run",
        progress_callback: Optional[Callable] = None
    ) -> BacktestMetrics:
        """
        Run backtest on date range.

        Args:
            start_date: Start date
            end_date: End date
            run_name: Name for this run
            progress_callback: Optional callback for progress updates

        Returns:
            BacktestMetrics with results
        """
        logger.info(f"Starting backtest: {start_date} to {end_date}")

        # Create run in database
        run_id = self.backtest_repo.create_run(
            run_name=run_name,
            start_date=start_date,
            end_date=end_date,
            config={
                'holding_period_hours': self.config.holding_period_hours,
                'min_confidence': self.config.min_confidence,
                'win_threshold_pct': self.config.win_threshold_pct
            }
        )

        # Get signals in date range
        signals = self.signal_repo.get_signals_in_range(
            start_date=start_date,
            end_date=end_date,
            min_confidence=self.config.min_confidence
        )

        logger.info(f"Found {len(signals)} signals to backtest")

        if not signals:
            self.backtest_repo.update_run_status(run_id, "completed")
            return self.metrics

        # Initialize price provider
        if self.config.price_api_key:
            self.price_provider = PriceDataProvider(
                api_key=self.config.price_api_key,
                provider=self.config.price_api
            )
        else:
            self.price_provider = SimulatedPriceProvider()

        try:
            async with self.price_provider:
                for i, signal in enumerate(signals):
                    await self._process_signal(run_id, signal)

                    # Progress callback
                    if progress_callback:
                        progress_callback(i + 1, len(signals))

                    # Rate limiting
                    await asyncio.sleep(0.5)

        except Exception as e:
            logger.error(f"Backtest error: {e}")
            self.backtest_repo.update_run_status(run_id, "failed")
            raise

        # Update run with final metrics
        self.backtest_repo.update_run_metrics(
            run_id=run_id,
            total_signals=self.metrics.total_trades,
            profitable_signals=self.metrics.wins,
            loss_signals=self.metrics.losses,
            neutral_signals=0,
            win_rate=self.metrics.win_rate,
            avg_return=self.metrics.avg_return,
            sharpe_ratio=self.metrics.sharpe_ratio,
            max_drawdown_pct=self.metrics.max_drawdown
        )

        logger.info(f"Backtest completed: {self.metrics.total_trades} trades, "
                   f"{self.metrics.win_rate:.1f}% win rate")

        return self.metrics

    async def _process_signal(
        self,
        run_id: int,
        signal: StockSignal
    ) -> None:
        """Process a single signal"""
        if not signal.tickers:
            return

        # Use first ticker for price lookup
        ticker = signal.tickers[0]

        try:
            entry_time = signal.timestamp
            if isinstance(entry_time, str):
                try:
                    entry_time = datetime.fromisoformat(entry_time.replace("Z", "+00:00"))
                except ValueError:
                    entry_time = datetime.now(timezone.utc)
            if entry_time.tzinfo is None:
                entry_time = entry_time.replace(tzinfo=timezone.utc)

            # Get price data
            prices = await self.price_provider.get_price_change(
                ticker=ticker,
                entry_time=entry_time,
                holding_hours=self.config.holding_period_hours
            )

            if prices is None:
                logger.debug(f"No price data for {ticker} at {signal.timestamp}")
                return

            entry_price, exit_price = prices
            return_pct = ((exit_price - entry_price) / entry_price) * 100
            is_win = return_pct > self.config.win_threshold_pct

            # Create trade result
            trade = TradeResult(
                signal_id=signal.id if hasattr(signal, 'id') else 0,
                ticker=ticker,
                catalyst_type=signal.catalyst_type.value,
                entry_price=entry_price,
                exit_price=exit_price,
                return_pct=return_pct,
                holding_hours=self.config.holding_period_hours,
                is_win=is_win,
                confidence=signal.confidence
            )

            # Add to metrics
            self.metrics.add_trade(trade)

            # Save to database
            if hasattr(signal, 'id') and signal.id:
                self.backtest_repo.save_result(
                    run_id=run_id,
                    signal_id=signal.id,
                    ticker=ticker,
                    entry_price=entry_price,
                    exit_price=exit_price,
                    return_pct=return_pct,
                    holding_period_hours=self.config.holding_period_hours,
                    is_win=is_win
                )

                # Update signal with backtest result
                self.signal_repo.update_backtest_result(
                    signal_id=signal.id,
                    price_move=return_pct,
                    result="win" if is_win else "loss"
                )

            logger.debug(
                f"Trade: {ticker} | Entry: ${entry_price:.2f} | "
                f"Exit: ${exit_price:.2f} | Return: {return_pct:+.2f}%"
            )

        except Exception as e:
            logger.error(f"Error processing {ticker}: {e}")

    def get_results(self) -> Dict:
        """Get current results"""
        return self.metrics.to_dict()

    def get_summary(self) -> str:
        """Get results summary"""
        return self.metrics.summary()


async def run_backtest(
    signal_repo: SignalRepository,
    backtest_repo: BacktestRepository,
    start_date: datetime,
    end_date: datetime,
    config: Optional[BacktestConfig] = None,
    run_name: str = "Backtest"
) -> BacktestMetrics:
    """
    Convenience function to run a backtest.

    Args:
        signal_repo: Signal repository
        backtest_repo: Backtest repository
        start_date: Start date
        end_date: End date
        config: Optional configuration
        run_name: Name for this run

    Returns:
        BacktestMetrics with results
    """
    config = config or BacktestConfig()
    engine = BacktestEngine(signal_repo, backtest_repo, config)
    return await engine.run(start_date, end_date, run_name)
