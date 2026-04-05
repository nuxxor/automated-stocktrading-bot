"""
Watchlist management with alert filtering.
"""

import logging
from typing import Callable, Dict, List, Optional, Set

from ..core.models import StockSignal, WatchlistItem
from ..database.repositories import WatchlistRepository
from ..integrations.telegram.bot import TelegramNotifier

logger = logging.getLogger(__name__)


class WatchlistManager:
    """
    Manages watchlist tickers and alert filtering.

    Features:
    - Add/remove tickers
    - Per-ticker confidence thresholds
    - Alert notifications
    - Signal history tracking
    """

    def __init__(
        self,
        repo: WatchlistRepository,
        notifier: Optional[TelegramNotifier] = None
    ):
        """
        Initialize manager.

        Args:
            repo: Watchlist repository
            notifier: Optional Telegram notifier for alerts
        """
        self.repo = repo
        self.notifier = notifier
        self._cache: Set[str] = set()
        self._refresh_cache()

    def _refresh_cache(self) -> None:
        """Refresh in-memory cache of active tickers"""
        self._cache = set(self.repo.get_tickers(active_only=True))

    def add(
        self,
        ticker: str,
        notes: str = "",
        min_confidence: int = 60
    ) -> bool:
        """
        Add ticker to watchlist.

        Args:
            ticker: Ticker symbol
            notes: Optional notes
            min_confidence: Minimum confidence for alerts

        Returns:
            True if added, False if already exists
        """
        ticker = ticker.upper().strip()
        result = self.repo.add_ticker(ticker, notes, min_confidence)

        if result > 0:
            self._cache.add(ticker)
            logger.info(f"Added {ticker} to watchlist")
            return True

        return False

    def remove(self, ticker: str) -> bool:
        """
        Remove ticker from watchlist.

        Args:
            ticker: Ticker symbol

        Returns:
            True if removed, False if not found
        """
        ticker = ticker.upper().strip()
        result = self.repo.remove_ticker(ticker)

        if result:
            self._cache.discard(ticker)
            logger.info(f"Removed {ticker} from watchlist")
            return True

        return False

    def is_watched(self, ticker: str) -> bool:
        """Check if ticker is on watchlist (uses cache)"""
        return ticker.upper().strip() in self._cache

    def get_all(self) -> List[WatchlistItem]:
        """Get all watchlist items"""
        return self.repo.get_all()

    def get_tickers(self) -> List[str]:
        """Get list of watched tickers"""
        return list(self._cache)

    def get_item(self, ticker: str) -> Optional[WatchlistItem]:
        """Get specific watchlist item"""
        return self.repo.get_ticker(ticker.upper())

    def update_notes(self, ticker: str, notes: str) -> bool:
        """Update notes for a ticker"""
        return self.repo.update_notes(ticker, notes)

    def update_confidence(self, ticker: str, min_confidence: int) -> bool:
        """Update minimum confidence for a ticker"""
        return self.repo.update_min_confidence(ticker, min_confidence)

    def enable(self, ticker: str) -> bool:
        """Enable a disabled ticker"""
        result = self.repo.set_active(ticker, True)
        if result:
            self._cache.add(ticker.upper())
        return result

    def disable(self, ticker: str) -> bool:
        """Disable a ticker without removing"""
        result = self.repo.set_active(ticker, False)
        if result:
            self._cache.discard(ticker.upper())
        return result

    def matches_signal(self, signal: StockSignal) -> Optional[WatchlistItem]:
        """
        Check if signal matches any watchlist ticker.

        Args:
            signal: Signal to check

        Returns:
            WatchlistItem if matched, None otherwise
        """
        for ticker in signal.tickers:
            if self.is_watched(ticker):
                item = self.get_item(ticker)
                if item and signal.confidence >= item.min_confidence:
                    return item
        return None

    async def process_signal(self, signal: StockSignal) -> bool:
        """
        Process signal and send alert if it matches watchlist.

        Args:
            signal: Signal to process

        Returns:
            True if alert was sent
        """
        match = self.matches_signal(signal)

        if not match:
            return False

        # Increment signal count
        self.repo.increment_signal_count(match.ticker)

        # Send alert if notifier is available
        if self.notifier:
            try:
                await self.notifier.send_watchlist_alert(signal, match.notes)
                logger.info(f"Watchlist alert sent for {match.ticker}")
                return True
            except Exception as e:
                logger.error(f"Failed to send watchlist alert: {e}")

        return False

    def check_signals(self, signals: List[StockSignal]) -> List[StockSignal]:
        """
        Filter signals that match watchlist.

        Args:
            signals: List of signals to check

        Returns:
            List of matching signals
        """
        matched = []

        for signal in signals:
            if self.matches_signal(signal):
                matched.append(signal)

        return matched

    def bulk_add(self, tickers: List[str], notes: str = "") -> int:
        """
        Add multiple tickers.

        Args:
            tickers: List of ticker symbols
            notes: Shared notes

        Returns:
            Number of tickers added
        """
        added = 0
        for ticker in tickers:
            if self.add(ticker, notes):
                added += 1

        return added

    def bulk_remove(self, tickers: List[str]) -> int:
        """
        Remove multiple tickers.

        Args:
            tickers: List of ticker symbols

        Returns:
            Number of tickers removed
        """
        removed = 0
        for ticker in tickers:
            if self.remove(ticker):
                removed += 1

        return removed

    def get_stats(self) -> Dict:
        """Get watchlist statistics"""
        return self.repo.get_stats()

    def export(self) -> List[Dict]:
        """Export watchlist as list of dicts"""
        return self.repo.export_list()

    def import_tickers(
        self,
        tickers: List[str],
        clear_existing: bool = False
    ) -> int:
        """
        Import tickers from list.

        Args:
            tickers: List of ticker symbols
            clear_existing: If True, clear existing watchlist first

        Returns:
            Number of tickers imported
        """
        if clear_existing:
            for ticker in self.get_tickers():
                self.remove(ticker)

        return self.bulk_add(tickers)

    def clear(self) -> int:
        """
        Clear all tickers from watchlist.

        Returns:
            Number of tickers removed
        """
        tickers = self.get_tickers()
        return self.bulk_remove(tickers)


class WatchlistAlertFilter:
    """
    Filters signals based on watchlist rules.

    Can be used as a processing pipeline step.
    """

    def __init__(self, manager: WatchlistManager):
        """
        Initialize filter.

        Args:
            manager: Watchlist manager
        """
        self.manager = manager

    def filter(self, signals: List[StockSignal]) -> List[StockSignal]:
        """
        Filter signals to only those matching watchlist.

        Args:
            signals: Input signals

        Returns:
            Signals matching watchlist
        """
        return self.manager.check_signals(signals)

    def should_alert(self, signal: StockSignal) -> bool:
        """Check if signal should trigger alert"""
        return self.manager.matches_signal(signal) is not None

    def set_callback(
        self,
        callback: Callable[[StockSignal, WatchlistItem], None]
    ) -> None:
        """
        Set callback for matched signals.

        Args:
            callback: Function called with (signal, watchlist_item)
        """
        self._callback = callback

    def process(self, signal: StockSignal) -> None:
        """Process signal and call callback if matched"""
        match = self.manager.matches_signal(signal)
        if match and hasattr(self, '_callback'):
            self._callback(signal, match)
