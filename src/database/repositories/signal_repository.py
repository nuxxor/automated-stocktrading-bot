"""
Signal repository for database operations.
"""

import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from ..connection import DatabaseConnection
from ...core.models import StockSignal
from ...core.enums import CatalystType

logger = logging.getLogger(__name__)


class SignalRepository:
    """
    Repository for signal CRUD operations.

    Handles:
    - Signal storage and retrieval
    - Deduplication checks
    - Query by various criteria
    """

    def __init__(self, db: DatabaseConnection):
        """
        Initialize repository.

        Args:
            db: Database connection instance
        """
        self.db = db

    def save_signal(self, signal: StockSignal) -> int:
        """
        Save signal to database.

        Args:
            signal: StockSignal to save

        Returns:
            Inserted row ID
        """
        data = signal.to_db_dict()

        sql = """
            INSERT INTO signals (
                signal_hash, catalyst_type, tickers, headline, confidence,
                priority, price_target, deal_value_millions, earnings_beat_pct,
                contract_value_millions, buyback_value_millions, eps_actual,
                eps_expected, timestamp, url, body_snippet, source, processed_at
            ) VALUES (
                :signal_hash, :catalyst_type, :tickers, :headline, :confidence,
                :priority, :price_target, :deal_value_millions, :earnings_beat_pct,
                :contract_value_millions, :buyback_value_millions, :eps_actual,
                :eps_expected, :timestamp, :url, :body_snippet, :source, :processed_at
            )
        """

        try:
            cursor = self.db.execute_sync(sql, data)
            signal_id = cursor.lastrowid

            # Save ticker associations
            self._save_signal_tickers(signal_id, signal.tickers)

            logger.info(f"Signal saved with ID {signal_id}")
            return signal_id

        except Exception as e:
            if "UNIQUE constraint failed" in str(e):
                logger.debug(f"Duplicate signal: {signal.signal_hash}")
                return -1
            raise

    def _save_signal_tickers(self, signal_id: int, tickers: List[str]) -> None:
        """Save signal-ticker associations"""
        sql = """
            INSERT OR IGNORE INTO signal_tickers (signal_id, ticker)
            VALUES (?, ?)
        """
        for ticker in tickers:
            self.db.execute_sync(sql, (signal_id, ticker))

    def get_signal_by_hash(self, signal_hash: str) -> Optional[StockSignal]:
        """
        Get signal by its hash.

        Args:
            signal_hash: Signal hash to look up

        Returns:
            StockSignal if found, None otherwise
        """
        sql = "SELECT * FROM signals WHERE signal_hash = ?"
        row = self.db.fetch_one_sync(sql, (signal_hash,))

        if row:
            return StockSignal.from_db_row(row)
        return None

    def signal_exists(self, signal_hash: str) -> bool:
        """Check if signal already exists"""
        sql = "SELECT 1 FROM signals WHERE signal_hash = ? LIMIT 1"
        return self.db.fetch_one_sync(sql, (signal_hash,)) is not None

    def get_recent_hashes(self, hours: int = 24) -> List[str]:
        """
        Get recent signal hashes for deduplication.

        Args:
            hours: Hours to look back

        Returns:
            List of signal hashes
        """
        cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
        sql = """
            SELECT signal_hash FROM signals
            WHERE processed_at >= ?
        """
        rows = self.db.fetch_all_sync(sql, (cutoff,))
        return [row['signal_hash'] for row in rows]

    def get_signals_by_ticker(
        self,
        ticker: str,
        limit: int = 50
    ) -> List[StockSignal]:
        """
        Get signals for a specific ticker.

        Args:
            ticker: Ticker symbol
            limit: Maximum signals to return

        Returns:
            List of StockSignal
        """
        sql = """
            SELECT s.* FROM signals s
            JOIN signal_tickers st ON s.id = st.signal_id
            WHERE st.ticker = ?
            ORDER BY s.timestamp DESC
            LIMIT ?
        """
        rows = self.db.fetch_all_sync(sql, (ticker, limit))
        return [StockSignal.from_db_row(row) for row in rows]

    def get_signals_by_catalyst(
        self,
        catalyst_type: CatalystType,
        limit: int = 50
    ) -> List[StockSignal]:
        """
        Get signals by catalyst type.

        Args:
            catalyst_type: Type of catalyst
            limit: Maximum signals to return

        Returns:
            List of StockSignal
        """
        sql = """
            SELECT * FROM signals
            WHERE catalyst_type = ?
            ORDER BY timestamp DESC
            LIMIT ?
        """
        rows = self.db.fetch_all_sync(sql, (catalyst_type.value, limit))
        return [StockSignal.from_db_row(row) for row in rows]

    def get_signals_in_range(
        self,
        start_date: datetime,
        end_date: datetime,
        min_confidence: int = 0
    ) -> List[StockSignal]:
        """
        Get signals within date range.

        Args:
            start_date: Start of range
            end_date: End of range
            min_confidence: Minimum confidence filter

        Returns:
            List of StockSignal
        """
        sql = """
            SELECT * FROM signals
            WHERE timestamp >= ? AND timestamp <= ?
            AND confidence >= ?
            ORDER BY timestamp DESC
        """
        rows = self.db.fetch_all_sync(sql, (
            start_date.isoformat(),
            end_date.isoformat(),
            min_confidence
        ))
        return [StockSignal.from_db_row(row) for row in rows]

    def get_today_signals(self, min_confidence: int = 0) -> List[StockSignal]:
        """Get today's signals"""
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        tomorrow = today + timedelta(days=1)
        return self.get_signals_in_range(today, tomorrow, min_confidence)

    def get_unnotified_signals(self) -> List[StockSignal]:
        """Get signals that haven't been notified"""
        sql = """
            SELECT * FROM signals
            WHERE notified = 0
            ORDER BY timestamp DESC
        """
        rows = self.db.fetch_all_sync(sql)
        return [StockSignal.from_db_row(row) for row in rows]

    def mark_notified(self, signal_id: int) -> None:
        """Mark signal as notified"""
        sql = "UPDATE signals SET notified = 1 WHERE id = ?"
        self.db.execute_sync(sql, (signal_id,))

    def update_backtest_result(
        self,
        signal_id: int,
        price_move: float,
        result: str
    ) -> None:
        """
        Update signal with backtest result.

        Args:
            signal_id: Signal ID
            price_move: Actual price movement percentage
            result: Result classification (win/loss)
        """
        sql = """
            UPDATE signals
            SET actual_price_move_1hr = ?, backtest_result = ?
            WHERE id = ?
        """
        self.db.execute_sync(sql, (price_move, result, signal_id))

    def get_stats_by_catalyst(self) -> Dict[str, int]:
        """Get signal counts by catalyst type"""
        sql = """
            SELECT catalyst_type, COUNT(*) as count
            FROM signals
            GROUP BY catalyst_type
            ORDER BY count DESC
        """
        rows = self.db.fetch_all_sync(sql)
        return {row['catalyst_type']: row['count'] for row in rows}

    def get_daily_stats(self, date: Optional[datetime] = None) -> Dict:
        """
        Get daily statistics.

        Args:
            date: Date to get stats for (default: today)

        Returns:
            Dictionary with daily stats
        """
        if date is None:
            date = datetime.now()

        day_start = date.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)

        sql = """
            SELECT
                COUNT(*) as total,
                AVG(confidence) as avg_confidence,
                COUNT(DISTINCT tickers) as unique_tickers
            FROM signals
            WHERE timestamp >= ? AND timestamp < ?
        """
        row = self.db.fetch_one_sync(sql, (day_start.isoformat(), day_end.isoformat()))

        return {
            'date': day_start.date().isoformat(),
            'total_signals': row['total'] if row else 0,
            'avg_confidence': round(row['avg_confidence'] or 0, 1),
            'unique_tickers': row['unique_tickers'] if row else 0
        }

    def cleanup_old_signals(self, days: int = 90) -> int:
        """
        Delete signals older than specified days.

        Args:
            days: Days to retain

        Returns:
            Number of deleted signals
        """
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()

        # First delete ticker associations
        sql_tickers = """
            DELETE FROM signal_tickers
            WHERE signal_id IN (
                SELECT id FROM signals WHERE timestamp < ?
            )
        """
        self.db.execute_sync(sql_tickers, (cutoff,))

        # Then delete signals
        sql = "DELETE FROM signals WHERE timestamp < ?"
        cursor = self.db.execute_sync(sql, (cutoff,))

        deleted = cursor.rowcount
        logger.info(f"Cleaned up {deleted} old signals")
        return deleted
