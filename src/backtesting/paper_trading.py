"""
Paper Trading Engine.

Simulates trading with fake balance for testing.
Logs all trades and tracks P&L.
"""

import json
import logging
import sqlite3
from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import List, Optional, Dict, Any

logger = logging.getLogger(__name__)


class TradeType(Enum):
    """Type of trade."""
    STOCK_LONG = "stock_long"
    STOCK_SHORT = "stock_short"
    POLYMARKET_YES = "polymarket_yes"
    POLYMARKET_NO = "polymarket_no"


class TradeStatus(Enum):
    """Trade status."""
    OPEN = "open"
    CLOSED = "closed"
    CANCELLED = "cancelled"


@dataclass
class PaperTrade:
    """A paper trade record."""
    id: Optional[int] = None
    trade_type: TradeType = TradeType.STOCK_LONG
    symbol: str = ""  # Ticker or market slug

    # Entry
    entry_price: float = 0.0
    entry_amount_usd: float = 0.0
    quantity: float = 0.0
    entry_time: datetime = field(default_factory=datetime.utcnow)
    entry_reason: str = ""  # News headline that triggered

    # Exit (filled when closed)
    exit_price: Optional[float] = None
    exit_time: Optional[datetime] = None
    exit_reason: str = ""

    # P&L
    realized_pnl: float = 0.0
    realized_pnl_pct: float = 0.0

    # Status
    status: TradeStatus = TradeStatus.OPEN

    # Metadata
    confidence: int = 0
    catalyst_type: str = ""
    news_url: str = ""

    def calculate_pnl(self, current_price: float) -> tuple[float, float]:
        """Calculate unrealized P&L."""
        if self.trade_type in [TradeType.STOCK_LONG, TradeType.POLYMARKET_YES]:
            pnl = (current_price - self.entry_price) * self.quantity
        else:  # SHORT or NO
            pnl = (self.entry_price - current_price) * self.quantity

        pnl_pct = (pnl / self.entry_amount_usd) * 100 if self.entry_amount_usd > 0 else 0
        return pnl, pnl_pct

    def close(self, exit_price: float, exit_reason: str = ""):
        """Close the trade."""
        self.exit_price = exit_price
        self.exit_time = datetime.utcnow()
        self.exit_reason = exit_reason
        self.status = TradeStatus.CLOSED

        self.realized_pnl, self.realized_pnl_pct = self.calculate_pnl(exit_price)


@dataclass
class PaperAccount:
    """Paper trading account state."""
    initial_balance: float = 1000.0
    current_balance: float = 1000.0
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    total_pnl: float = 0.0
    max_drawdown: float = 0.0
    peak_balance: float = 1000.0

    # Settings
    max_position_pct: float = 10.0  # Max 10% per trade
    max_open_positions: int = 10

    @property
    def win_rate(self) -> float:
        """Calculate win rate."""
        if self.total_trades == 0:
            return 0.0
        return (self.winning_trades / self.total_trades) * 100

    @property
    def total_return_pct(self) -> float:
        """Total return percentage."""
        return ((self.current_balance - self.initial_balance) / self.initial_balance) * 100


class PaperTradingEngine:
    """
    Paper trading engine for testing strategies.

    Features:
    - Fake $1000 balance
    - Trade logging
    - P&L tracking per trade
    - SQLite persistence
    """

    def __init__(
        self,
        db_path: str = "data/paper_trading.db",
        initial_balance: float = 1000.0,
    ):
        """
        Initialize paper trading engine.

        Args:
            db_path: Path to SQLite database
            initial_balance: Starting balance (default $1000)
        """
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._init_db()

        # Load or create account
        self.account = self._load_account() or PaperAccount(
            initial_balance=initial_balance,
            current_balance=initial_balance,
            peak_balance=initial_balance,
        )

        # In-memory open positions
        self.open_positions: List[PaperTrade] = self._load_open_positions()

        logger.info(
            f"Paper Trading Engine initialized. "
            f"Balance: ${self.account.current_balance:.2f}"
        )

    def _init_db(self):
        """Initialize database schema."""
        with sqlite3.connect(self.db_path) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS paper_account (
                    id INTEGER PRIMARY KEY,
                    initial_balance REAL NOT NULL,
                    current_balance REAL NOT NULL,
                    total_trades INTEGER DEFAULT 0,
                    winning_trades INTEGER DEFAULT 0,
                    losing_trades INTEGER DEFAULT 0,
                    total_pnl REAL DEFAULT 0.0,
                    max_drawdown REAL DEFAULT 0.0,
                    peak_balance REAL NOT NULL,
                    max_position_pct REAL DEFAULT 10.0,
                    max_open_positions INTEGER DEFAULT 10,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS paper_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trade_type TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    entry_amount_usd REAL NOT NULL,
                    quantity REAL NOT NULL,
                    entry_time TEXT NOT NULL,
                    entry_reason TEXT,
                    exit_price REAL,
                    exit_time TEXT,
                    exit_reason TEXT,
                    realized_pnl REAL DEFAULT 0.0,
                    realized_pnl_pct REAL DEFAULT 0.0,
                    status TEXT NOT NULL,
                    confidence INTEGER DEFAULT 0,
                    catalyst_type TEXT,
                    news_url TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_trades_status ON paper_trades(status);
                CREATE INDEX IF NOT EXISTS idx_trades_symbol ON paper_trades(symbol);
                CREATE INDEX IF NOT EXISTS idx_trades_entry_time ON paper_trades(entry_time);
            """)

    def _load_account(self) -> Optional[PaperAccount]:
        """Load account from database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM paper_account LIMIT 1").fetchone()

            if row:
                return PaperAccount(
                    initial_balance=row["initial_balance"],
                    current_balance=row["current_balance"],
                    total_trades=row["total_trades"],
                    winning_trades=row["winning_trades"],
                    losing_trades=row["losing_trades"],
                    total_pnl=row["total_pnl"],
                    max_drawdown=row["max_drawdown"],
                    peak_balance=row["peak_balance"],
                    max_position_pct=row["max_position_pct"],
                    max_open_positions=row["max_open_positions"],
                )
            return None

    def _save_account(self):
        """Save account to database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM paper_account")
            conn.execute("""
                INSERT INTO paper_account (
                    initial_balance, current_balance, total_trades,
                    winning_trades, losing_trades, total_pnl,
                    max_drawdown, peak_balance, max_position_pct,
                    max_open_positions, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                self.account.initial_balance,
                self.account.current_balance,
                self.account.total_trades,
                self.account.winning_trades,
                self.account.losing_trades,
                self.account.total_pnl,
                self.account.max_drawdown,
                self.account.peak_balance,
                self.account.max_position_pct,
                self.account.max_open_positions,
                datetime.utcnow().isoformat(),
            ))

    def _load_open_positions(self) -> List[PaperTrade]:
        """Load open positions from database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM paper_trades WHERE status = ?",
                (TradeStatus.OPEN.value,)
            ).fetchall()

            positions = []
            for row in rows:
                positions.append(PaperTrade(
                    id=row["id"],
                    trade_type=TradeType(row["trade_type"]),
                    symbol=row["symbol"],
                    entry_price=row["entry_price"],
                    entry_amount_usd=row["entry_amount_usd"],
                    quantity=row["quantity"],
                    entry_time=datetime.fromisoformat(row["entry_time"]),
                    entry_reason=row["entry_reason"] or "",
                    status=TradeStatus(row["status"]),
                    confidence=row["confidence"],
                    catalyst_type=row["catalyst_type"] or "",
                    news_url=row["news_url"] or "",
                ))

            return positions

    def _save_trade(self, trade: PaperTrade) -> int:
        """Save trade to database."""
        with sqlite3.connect(self.db_path) as conn:
            if trade.id:
                # Update existing
                conn.execute("""
                    UPDATE paper_trades SET
                        exit_price = ?,
                        exit_time = ?,
                        exit_reason = ?,
                        realized_pnl = ?,
                        realized_pnl_pct = ?,
                        status = ?
                    WHERE id = ?
                """, (
                    trade.exit_price,
                    trade.exit_time.isoformat() if trade.exit_time else None,
                    trade.exit_reason,
                    trade.realized_pnl,
                    trade.realized_pnl_pct,
                    trade.status.value,
                    trade.id,
                ))
                return trade.id
            else:
                # Insert new
                cursor = conn.execute("""
                    INSERT INTO paper_trades (
                        trade_type, symbol, entry_price, entry_amount_usd,
                        quantity, entry_time, entry_reason, status,
                        confidence, catalyst_type, news_url, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    trade.trade_type.value,
                    trade.symbol,
                    trade.entry_price,
                    trade.entry_amount_usd,
                    trade.quantity,
                    trade.entry_time.isoformat(),
                    trade.entry_reason,
                    trade.status.value,
                    trade.confidence,
                    trade.catalyst_type,
                    trade.news_url,
                    datetime.utcnow().isoformat(),
                ))
                return cursor.lastrowid

    def open_trade(
        self,
        trade_type: TradeType,
        symbol: str,
        price: float,
        amount_usd: Optional[float] = None,
        reason: str = "",
        confidence: int = 0,
        catalyst_type: str = "",
        news_url: str = "",
    ) -> Optional[PaperTrade]:
        """
        Open a new paper trade.

        Args:
            trade_type: Type of trade
            symbol: Ticker or market slug
            price: Entry price
            amount_usd: USD amount (default: 10% of balance)
            reason: Entry reason (headline)
            confidence: Signal confidence
            catalyst_type: Type of catalyst
            news_url: Source URL

        Returns:
            PaperTrade or None if failed
        """
        # Check open position limit
        if len(self.open_positions) >= self.account.max_open_positions:
            logger.warning(f"Max open positions reached ({self.account.max_open_positions})")
            return None

        # Calculate position size
        if amount_usd is None:
            amount_usd = self.account.current_balance * (self.account.max_position_pct / 100)

        # Ensure we have enough balance
        if amount_usd > self.account.current_balance:
            logger.warning(f"Insufficient balance: ${self.account.current_balance:.2f}")
            return None

        # Calculate quantity
        quantity = amount_usd / price if price > 0 else 0

        # Create trade
        trade = PaperTrade(
            trade_type=trade_type,
            symbol=symbol,
            entry_price=price,
            entry_amount_usd=amount_usd,
            quantity=quantity,
            entry_time=datetime.utcnow(),
            entry_reason=reason,
            status=TradeStatus.OPEN,
            confidence=confidence,
            catalyst_type=catalyst_type,
            news_url=news_url,
        )

        # Deduct from balance
        self.account.current_balance -= amount_usd

        # Save
        trade.id = self._save_trade(trade)
        self.open_positions.append(trade)
        self._save_account()

        logger.info(
            f"📈 OPENED: {trade_type.value} {symbol} @ ${price:.2f} "
            f"(${amount_usd:.2f}, qty={quantity:.4f})"
        )
        logger.info(f"   Reason: {reason[:80]}...")
        logger.info(f"   Balance: ${self.account.current_balance:.2f}")

        return trade

    def close_trade(
        self,
        trade: PaperTrade,
        exit_price: float,
        reason: str = "",
    ) -> PaperTrade:
        """
        Close a paper trade.

        Args:
            trade: Trade to close
            exit_price: Exit price
            reason: Exit reason

        Returns:
            Closed trade
        """
        # Calculate P&L
        trade.close(exit_price, reason)

        # Update account
        returned = trade.entry_amount_usd + trade.realized_pnl
        self.account.current_balance += returned
        self.account.total_trades += 1
        self.account.total_pnl += trade.realized_pnl

        if trade.realized_pnl > 0:
            self.account.winning_trades += 1
        else:
            self.account.losing_trades += 1

        # Update peak and drawdown
        if self.account.current_balance > self.account.peak_balance:
            self.account.peak_balance = self.account.current_balance
        else:
            drawdown = (self.account.peak_balance - self.account.current_balance) / self.account.peak_balance
            if drawdown > self.account.max_drawdown:
                self.account.max_drawdown = drawdown

        # Remove from open positions
        self.open_positions = [p for p in self.open_positions if p.id != trade.id]

        # Save
        self._save_trade(trade)
        self._save_account()

        # Log
        pnl_emoji = "✅" if trade.realized_pnl > 0 else "❌"
        logger.info(
            f"{pnl_emoji} CLOSED: {trade.trade_type.value} {trade.symbol} @ ${exit_price:.2f} "
            f"P&L: ${trade.realized_pnl:+.2f} ({trade.realized_pnl_pct:+.1f}%)"
        )
        logger.info(f"   Balance: ${self.account.current_balance:.2f}")

        return trade

    def close_all(self, prices: Dict[str, float], reason: str = "Close all"):
        """Close all open positions."""
        for trade in self.open_positions.copy():
            price = prices.get(trade.symbol, trade.entry_price)
            self.close_trade(trade, price, reason)

    def get_stats(self) -> Dict[str, Any]:
        """Get account statistics."""
        return {
            "initial_balance": self.account.initial_balance,
            "current_balance": self.account.current_balance,
            "total_return_pct": self.account.total_return_pct,
            "total_pnl": self.account.total_pnl,
            "total_trades": self.account.total_trades,
            "winning_trades": self.account.winning_trades,
            "losing_trades": self.account.losing_trades,
            "win_rate": self.account.win_rate,
            "max_drawdown_pct": self.account.max_drawdown * 100,
            "open_positions": len(self.open_positions),
        }

    def get_trade_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Get recent trade history."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT * FROM paper_trades
                ORDER BY entry_time DESC
                LIMIT ?
                """,
                (limit,)
            ).fetchall()

            return [dict(row) for row in rows]

    def reset_account(self, initial_balance: float = 1000.0):
        """Reset account to initial state."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM paper_trades")
            conn.execute("DELETE FROM paper_account")

        self.account = PaperAccount(
            initial_balance=initial_balance,
            current_balance=initial_balance,
            peak_balance=initial_balance,
        )
        self.open_positions = []
        self._save_account()

        logger.info(f"Account reset. New balance: ${initial_balance:.2f}")

    def print_summary(self):
        """Print account summary."""
        stats = self.get_stats()

        print("\n" + "=" * 50)
        print("📊 PAPER TRADING SUMMARY")
        print("=" * 50)
        print(f"Initial Balance:  ${stats['initial_balance']:.2f}")
        print(f"Current Balance:  ${stats['current_balance']:.2f}")
        print(f"Total P&L:        ${stats['total_pnl']:+.2f} ({stats['total_return_pct']:+.1f}%)")
        print(f"Max Drawdown:     {stats['max_drawdown_pct']:.1f}%")
        print("-" * 50)
        print(f"Total Trades:     {stats['total_trades']}")
        print(f"Winning Trades:   {stats['winning_trades']}")
        print(f"Losing Trades:    {stats['losing_trades']}")
        print(f"Win Rate:         {stats['win_rate']:.1f}%")
        print(f"Open Positions:   {stats['open_positions']}")
        print("=" * 50 + "\n")
