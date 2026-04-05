"""
Watchlist repository for database operations.
"""

import logging
from datetime import datetime
from typing import List, Optional

from ..connection import DatabaseConnection
from ...core.models import WatchlistItem

logger = logging.getLogger(__name__)


class WatchlistRepository:
    """
    Repository for watchlist CRUD operations.

    Handles:
    - Adding/removing tickers
    - Updating notes and settings
    - Signal count tracking
    """

    def __init__(self, db: DatabaseConnection):
        """
        Initialize repository.

        Args:
            db: Database connection instance
        """
        self.db = db

    def add_ticker(
        self,
        ticker: str,
        notes: str = "",
        min_confidence: int = 60
    ) -> int:
        """
        Add ticker to watchlist.

        Args:
            ticker: Ticker symbol
            notes: Optional notes
            min_confidence: Minimum confidence for alerts

        Returns:
            Inserted row ID, or -1 if already exists
        """
        ticker = ticker.upper().strip()

        sql = """
            INSERT OR IGNORE INTO watchlist (
                ticker, added_at, notes, min_confidence, active
            ) VALUES (?, ?, ?, ?, 1)
        """

        cursor = self.db.execute_sync(sql, (
            ticker,
            datetime.now().isoformat(),
            notes,
            min_confidence
        ))

        if cursor.rowcount == 0:
            logger.info(f"Ticker {ticker} already in watchlist")
            return -1

        logger.info(f"Added {ticker} to watchlist")
        return cursor.lastrowid

    def remove_ticker(self, ticker: str) -> bool:
        """
        Remove ticker from watchlist.

        Args:
            ticker: Ticker symbol

        Returns:
            True if removed, False if not found
        """
        ticker = ticker.upper().strip()
        sql = "DELETE FROM watchlist WHERE ticker = ?"
        cursor = self.db.execute_sync(sql, (ticker,))

        if cursor.rowcount > 0:
            logger.info(f"Removed {ticker} from watchlist")
            return True
        return False

    def get_ticker(self, ticker: str) -> Optional[WatchlistItem]:
        """
        Get watchlist item by ticker.

        Args:
            ticker: Ticker symbol

        Returns:
            WatchlistItem if found, None otherwise
        """
        ticker = ticker.upper().strip()
        sql = "SELECT * FROM watchlist WHERE ticker = ?"
        row = self.db.fetch_one_sync(sql, (ticker,))

        if row:
            return WatchlistItem(
                ticker=row['ticker'],
                added_at=datetime.fromisoformat(row['added_at']),
                notes=row['notes'],
                min_confidence=row['min_confidence'],
                active=bool(row['active']),
                total_signals=row['total_signals']
            )
        return None

    def get_all(self, active_only: bool = True) -> List[WatchlistItem]:
        """
        Get all watchlist items.

        Args:
            active_only: Only return active items

        Returns:
            List of WatchlistItem
        """
        if active_only:
            sql = "SELECT * FROM watchlist WHERE active = 1 ORDER BY ticker"
        else:
            sql = "SELECT * FROM watchlist ORDER BY ticker"

        rows = self.db.fetch_all_sync(sql)
        return [
            WatchlistItem(
                ticker=row['ticker'],
                added_at=datetime.fromisoformat(row['added_at']),
                notes=row['notes'],
                min_confidence=row['min_confidence'],
                active=bool(row['active']),
                total_signals=row['total_signals']
            )
            for row in rows
        ]

    def get_tickers(self, active_only: bool = True) -> List[str]:
        """
        Get list of ticker symbols.

        Args:
            active_only: Only return active tickers

        Returns:
            List of ticker strings
        """
        if active_only:
            sql = "SELECT ticker FROM watchlist WHERE active = 1"
        else:
            sql = "SELECT ticker FROM watchlist"

        rows = self.db.fetch_all_sync(sql)
        return [row['ticker'] for row in rows]

    def is_watched(self, ticker: str) -> bool:
        """Check if ticker is in active watchlist"""
        ticker = ticker.upper().strip()
        sql = "SELECT 1 FROM watchlist WHERE ticker = ? AND active = 1"
        return self.db.fetch_one_sync(sql, (ticker,)) is not None

    def update_notes(self, ticker: str, notes: str) -> bool:
        """
        Update notes for a ticker.

        Args:
            ticker: Ticker symbol
            notes: New notes

        Returns:
            True if updated, False if not found
        """
        ticker = ticker.upper().strip()
        sql = "UPDATE watchlist SET notes = ? WHERE ticker = ?"
        cursor = self.db.execute_sync(sql, (notes, ticker))
        return cursor.rowcount > 0

    def update_min_confidence(self, ticker: str, min_confidence: int) -> bool:
        """
        Update minimum confidence for a ticker.

        Args:
            ticker: Ticker symbol
            min_confidence: New minimum confidence (0-100)

        Returns:
            True if updated, False if not found
        """
        ticker = ticker.upper().strip()
        min_confidence = max(0, min(100, min_confidence))

        sql = "UPDATE watchlist SET min_confidence = ? WHERE ticker = ?"
        cursor = self.db.execute_sync(sql, (min_confidence, ticker))
        return cursor.rowcount > 0

    def set_active(self, ticker: str, active: bool) -> bool:
        """
        Enable or disable a watchlist item.

        Args:
            ticker: Ticker symbol
            active: Active status

        Returns:
            True if updated, False if not found
        """
        ticker = ticker.upper().strip()
        sql = "UPDATE watchlist SET active = ? WHERE ticker = ?"
        cursor = self.db.execute_sync(sql, (1 if active else 0, ticker))
        return cursor.rowcount > 0

    def increment_signal_count(self, ticker: str) -> None:
        """Increment total signals count for a ticker"""
        ticker = ticker.upper().strip()
        sql = """
            UPDATE watchlist
            SET total_signals = total_signals + 1
            WHERE ticker = ?
        """
        self.db.execute_sync(sql, (ticker,))

    def get_stats(self) -> dict:
        """
        Get watchlist statistics.

        Returns:
            Dictionary with stats
        """
        sql = """
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN active = 1 THEN 1 ELSE 0 END) as active,
                SUM(total_signals) as total_signals
            FROM watchlist
        """
        row = self.db.fetch_one_sync(sql)

        return {
            'total_tickers': row['total'] if row else 0,
            'active_tickers': row['active'] if row else 0,
            'total_signals': row['total_signals'] if row else 0
        }

    def bulk_add(self, tickers: List[str], notes: str = "") -> int:
        """
        Add multiple tickers to watchlist.

        Args:
            tickers: List of ticker symbols
            notes: Optional shared notes

        Returns:
            Number of tickers added
        """
        added = 0
        for ticker in tickers:
            if self.add_ticker(ticker, notes) > 0:
                added += 1

        logger.info(f"Bulk added {added} tickers to watchlist")
        return added

    def export_list(self) -> List[dict]:
        """
        Export watchlist as list of dicts.

        Returns:
            List of watchlist items as dictionaries
        """
        items = self.get_all(active_only=False)
        return [
            {
                'ticker': item.ticker,
                'notes': item.notes,
                'min_confidence': item.min_confidence,
                'active': item.active,
                'total_signals': item.total_signals,
                'added_at': item.added_at.isoformat()
            }
            for item in items
        ]
