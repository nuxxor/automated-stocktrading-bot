"""
Backtest repository for database operations.
"""

import json
import logging
from datetime import datetime
from typing import Dict, List, Optional

from ..connection import DatabaseConnection
from ...core.models import BacktestRun

logger = logging.getLogger(__name__)


class BacktestRepository:
    """
    Repository for backtesting data.

    Handles:
    - Backtest run tracking
    - Result storage
    - Performance metrics
    """

    def __init__(self, db: DatabaseConnection):
        """
        Initialize repository.

        Args:
            db: Database connection instance
        """
        self.db = db

    @staticmethod
    def _parse_json_list(value: Optional[str]) -> Optional[List[str]]:
        if not value:
            return None
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, list) else None

    def create_run(
        self,
        run_name: str,
        start_date: datetime,
        end_date: datetime,
        config: Optional[Dict] = None
    ) -> int:
        """
        Create a new backtest run.

        Args:
            run_name: Name/description of run
            start_date: Backtest start date
            end_date: Backtest end date
            config: Run configuration

        Returns:
            Run ID
        """
        min_confidence = None
        catalyst_types = None
        tickers = None
        if config:
            min_confidence = config.get("min_confidence")
            catalyst_types = config.get("catalyst_types")
            tickers = config.get("tickers")

        sql = """
            INSERT INTO backtesting_runs (
                run_name, start_date, end_date, created_at, status,
                min_confidence, catalyst_types, tickers
            ) VALUES (?, ?, ?, ?, 'running', ?, ?, ?)
        """

        cursor = self.db.execute_sync(sql, (
            run_name,
            start_date.isoformat(),
            end_date.isoformat(),
            datetime.now().isoformat(),
            min_confidence,
            json.dumps(catalyst_types) if catalyst_types else None,
            json.dumps(tickers) if tickers else None
        ))

        run_id = cursor.lastrowid
        logger.info(f"Created backtest run {run_id}: {run_name}")
        return run_id

    def update_run_status(self, run_id: int, status: str) -> None:
        """
        Update run status.

        Args:
            run_id: Run ID
            status: New status (running, completed, failed)
        """
        sql = "UPDATE backtesting_runs SET status = ? WHERE id = ?"
        self.db.execute_sync(sql, (status, run_id))

    def update_run_metrics(
        self,
        run_id: int,
        total_signals: int,
        profitable_signals: int,
        loss_signals: int,
        neutral_signals: int,
        win_rate: float,
        avg_return: float,
        sharpe_ratio: Optional[float] = None,
        max_drawdown_pct: Optional[float] = None
    ) -> None:
        """
        Update run with final metrics.

        Args:
            run_id: Run ID
            total_signals: Total signals tested
            profitable_signals: Number of winning trades
            loss_signals: Number of losing trades
            neutral_signals: Number of neutral trades
            win_rate: Win rate percentage
            avg_return: Average return percentage
            sharpe_ratio: Sharpe ratio (optional)
            max_drawdown_pct: Maximum drawdown percentage (optional)
        """
        sql = """
            UPDATE backtesting_runs SET
                total_signals = ?,
                profitable_signals = ?,
                loss_signals = ?,
                neutral_signals = ?,
                win_rate = ?,
                avg_return_pct = ?,
                sharpe_ratio = ?,
                max_drawdown_pct = ?,
                status = 'completed',
                completed_at = ?
            WHERE id = ?
        """
        self.db.execute_sync(sql, (
            total_signals,
            profitable_signals,
            loss_signals,
            neutral_signals,
            win_rate,
            avg_return,
            sharpe_ratio,
            max_drawdown_pct,
            datetime.now().isoformat(),
            run_id
        ))
        logger.info(f"Updated backtest run {run_id} with metrics")

    def save_result(
        self,
        run_id: int,
        signal_id: int,
        ticker: str,
        entry_price: float,
        exit_price: float,
        return_pct: float,
        holding_period_hours: float,
        is_win: bool
    ) -> int:
        """
        Save individual backtest result.

        Args:
            run_id: Backtest run ID
            signal_id: Original signal ID
            ticker: Stock ticker
            entry_price: Entry price
            exit_price: Exit price
            return_pct: Return percentage
            holding_period_hours: Hours held
            is_win: Whether trade was profitable

        Returns:
            Result ID
        """
        sql = """
            INSERT INTO backtesting_results (
                run_id, signal_id, ticker, entry_price, exit_price,
                return_pct, holding_period_minutes, result
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """

        holding_period_minutes = int(round(holding_period_hours * 60))
        result = "win" if is_win else "loss"

        cursor = self.db.execute_sync(sql, (
            run_id,
            signal_id,
            ticker,
            entry_price,
            exit_price,
            return_pct,
            holding_period_minutes,
            result
        ))

        return cursor.lastrowid

    def get_run(self, run_id: int) -> Optional[BacktestRun]:
        """
        Get backtest run by ID.

        Args:
            run_id: Run ID

        Returns:
            BacktestRun if found, None otherwise
        """
        sql = "SELECT * FROM backtesting_runs WHERE id = ?"
        row = self.db.fetch_one_sync(sql, (run_id,))

        if row:
            return BacktestRun(
                id=row['id'],
                run_name=row['run_name'],
                start_date=datetime.fromisoformat(row['start_date']),
                end_date=datetime.fromisoformat(row['end_date']),
                catalyst_types=self._parse_json_list(row.get('catalyst_types')),
                min_confidence=row.get('min_confidence', 60),
                tickers=self._parse_json_list(row.get('tickers')),
                total_signals=row['total_signals'],
                profitable_signals=row.get('profitable_signals', 0),
                loss_signals=row.get('loss_signals', 0),
                neutral_signals=row.get('neutral_signals', 0),
                win_rate=row['win_rate'],
                avg_return_pct=row['avg_return_pct'],
                sharpe_ratio=row['sharpe_ratio'],
                max_drawdown_pct=row.get('max_drawdown_pct'),
                created_at=datetime.fromisoformat(row['created_at']),
                completed_at=row.get('completed_at'),
                status=row['status']
            )
        return None

    def get_all_runs(self, limit: int = 50) -> List[BacktestRun]:
        """
        Get all backtest runs.

        Args:
            limit: Maximum runs to return

        Returns:
            List of BacktestRun
        """
        sql = """
            SELECT * FROM backtesting_runs
            ORDER BY created_at DESC
            LIMIT ?
        """
        rows = self.db.fetch_all_sync(sql, (limit,))

        return [
            BacktestRun(
                id=row['id'],
                run_name=row['run_name'],
                start_date=datetime.fromisoformat(row['start_date']),
                end_date=datetime.fromisoformat(row['end_date']),
                catalyst_types=self._parse_json_list(row.get('catalyst_types')),
                min_confidence=row.get('min_confidence', 60),
                tickers=self._parse_json_list(row.get('tickers')),
                total_signals=row['total_signals'],
                profitable_signals=row.get('profitable_signals', 0),
                loss_signals=row.get('loss_signals', 0),
                neutral_signals=row.get('neutral_signals', 0),
                win_rate=row['win_rate'],
                avg_return_pct=row['avg_return_pct'],
                sharpe_ratio=row['sharpe_ratio'],
                max_drawdown_pct=row.get('max_drawdown_pct'),
                created_at=datetime.fromisoformat(row['created_at']),
                completed_at=row.get('completed_at'),
                status=row['status']
            )
            for row in rows
        ]

    def get_run_results(self, run_id: int) -> List[Dict]:
        """
        Get all results for a run.

        Args:
            run_id: Run ID

        Returns:
            List of result dictionaries
        """
        sql = """
            SELECT br.*, s.catalyst_type, s.tickers, s.headline, s.confidence
            FROM backtesting_results br
            JOIN signals s ON br.signal_id = s.id
            WHERE br.run_id = ?
            ORDER BY s.timestamp
        """
        rows = self.db.fetch_all_sync(sql, (run_id,))

        return [
            {
                'id': row['id'],
                'signal_id': row['signal_id'],
                'ticker': row['ticker'],
                'entry_price': row['entry_price'],
                'exit_price': row['exit_price'],
                'return_pct': row['return_pct'],
                'holding_period_hours': (row['holding_period_minutes'] or 0) / 60,
                'result': row.get('result'),
                'is_win': row.get('result') == 'win',
                'catalyst_type': row['catalyst_type'],
                'tickers': json.loads(row['tickers']),
                'headline': row['headline'],
                'confidence': row['confidence']
            }
            for row in rows
        ]

    def get_results_by_catalyst(self, run_id: int) -> Dict[str, Dict]:
        """
        Get results grouped by catalyst type.

        Args:
            run_id: Run ID

        Returns:
            Dictionary with catalyst type as key
        """
        sql = """
            SELECT
                s.catalyst_type,
                COUNT(*) as total,
                SUM(CASE WHEN br.result = 'win' THEN 1 ELSE 0 END) as wins,
                AVG(br.return_pct) as avg_return
            FROM backtesting_results br
            JOIN signals s ON br.signal_id = s.id
            WHERE br.run_id = ?
            GROUP BY s.catalyst_type
        """
        rows = self.db.fetch_all_sync(sql, (run_id,))

        return {
            row['catalyst_type']: {
                'total': row['total'],
                'wins': row['wins'],
                'win_rate': (row['wins'] / row['total'] * 100) if row['total'] > 0 else 0,
                'avg_return': row['avg_return']
            }
            for row in rows
        }

    def delete_run(self, run_id: int) -> bool:
        """
        Delete a backtest run and its results.

        Args:
            run_id: Run ID

        Returns:
            True if deleted, False if not found
        """
        # Delete results first
        sql_results = "DELETE FROM backtesting_results WHERE run_id = ?"
        self.db.execute_sync(sql_results, (run_id,))

        # Delete run
        sql_run = "DELETE FROM backtesting_runs WHERE id = ?"
        cursor = self.db.execute_sync(sql_run, (run_id,))

        if cursor.rowcount > 0:
            logger.info(f"Deleted backtest run {run_id}")
            return True
        return False

    def get_best_performing_catalysts(self) -> List[Dict]:
        """
        Get catalyst types ranked by performance.

        Returns:
            List of catalyst performance stats
        """
        sql = """
            SELECT
                s.catalyst_type,
                COUNT(*) as total_trades,
                SUM(CASE WHEN br.result = 'win' THEN 1 ELSE 0 END) as wins,
                AVG(br.return_pct) as avg_return,
                MAX(br.return_pct) as best_trade,
                MIN(br.return_pct) as worst_trade
            FROM backtesting_results br
            JOIN signals s ON br.signal_id = s.id
            GROUP BY s.catalyst_type
            ORDER BY avg_return DESC
        """
        rows = self.db.fetch_all_sync(sql)

        return [
            {
                'catalyst_type': row['catalyst_type'],
                'total_trades': row['total_trades'],
                'win_rate': (row['wins'] / row['total_trades'] * 100) if row['total_trades'] > 0 else 0,
                'avg_return': row['avg_return'],
                'best_trade': row['best_trade'],
                'worst_trade': row['worst_trade']
            }
            for row in rows
        ]

    def get_summary_stats(self) -> Dict:
        """
        Get overall backtesting summary stats.

        Returns:
            Dictionary with summary statistics
        """
        sql = """
            SELECT
                COUNT(DISTINCT run_id) as total_runs,
                COUNT(*) as total_trades,
                AVG(return_pct) as avg_return,
                SUM(CASE WHEN result = 'win' THEN 1 ELSE 0 END) as total_wins
            FROM backtesting_results
        """
        row = self.db.fetch_one_sync(sql)

        if row and row['total_trades'] > 0:
            return {
                'total_runs': row['total_runs'],
                'total_trades': row['total_trades'],
                'overall_win_rate': (row['total_wins'] / row['total_trades'] * 100),
                'overall_avg_return': row['avg_return']
            }

        return {
            'total_runs': 0,
            'total_trades': 0,
            'overall_win_rate': 0,
            'overall_avg_return': 0
        }
