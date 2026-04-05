"""
Backtesting performance metrics.
"""

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class TradeResult:
    """Single trade result"""
    signal_id: int
    ticker: str
    catalyst_type: str
    entry_price: float
    exit_price: float
    return_pct: float
    holding_hours: float
    is_win: bool
    confidence: int


@dataclass
class BacktestMetrics:
    """
    Comprehensive backtesting metrics.

    Tracks:
    - Win/loss statistics
    - Return metrics
    - Risk-adjusted returns
    - Per-catalyst performance
    """

    trades: List[TradeResult] = field(default_factory=list)

    @property
    def total_trades(self) -> int:
        """Total number of trades"""
        return len(self.trades)

    @property
    def wins(self) -> int:
        """Number of winning trades"""
        return sum(1 for t in self.trades if t.is_win)

    @property
    def losses(self) -> int:
        """Number of losing trades"""
        return sum(1 for t in self.trades if not t.is_win)

    @property
    def win_rate(self) -> float:
        """Win rate percentage"""
        if self.total_trades == 0:
            return 0.0
        return (self.wins / self.total_trades) * 100

    @property
    def total_return(self) -> float:
        """Total cumulative return percentage"""
        return sum(t.return_pct for t in self.trades)

    @property
    def avg_return(self) -> float:
        """Average return per trade"""
        if self.total_trades == 0:
            return 0.0
        return self.total_return / self.total_trades

    @property
    def avg_win(self) -> float:
        """Average winning trade return"""
        wins = [t.return_pct for t in self.trades if t.is_win]
        if not wins:
            return 0.0
        return sum(wins) / len(wins)

    @property
    def avg_loss(self) -> float:
        """Average losing trade return"""
        losses = [t.return_pct for t in self.trades if not t.is_win]
        if not losses:
            return 0.0
        return sum(losses) / len(losses)

    @property
    def best_trade(self) -> float:
        """Best single trade return"""
        if not self.trades:
            return 0.0
        return max(t.return_pct for t in self.trades)

    @property
    def worst_trade(self) -> float:
        """Worst single trade return"""
        if not self.trades:
            return 0.0
        return min(t.return_pct for t in self.trades)

    @property
    def profit_factor(self) -> float:
        """
        Profit factor: gross profit / gross loss.
        Values > 1 indicate profitability.
        """
        gross_profit = sum(t.return_pct for t in self.trades if t.is_win)
        gross_loss = abs(sum(t.return_pct for t in self.trades if not t.is_win))

        if gross_loss == 0:
            return float('inf') if gross_profit > 0 else 0.0
        return gross_profit / gross_loss

    @property
    def expectancy(self) -> float:
        """
        Expected value per trade.
        Expectancy = (Win% * Avg Win) - (Loss% * Avg Loss)
        """
        if self.total_trades == 0:
            return 0.0

        win_pct = self.wins / self.total_trades
        loss_pct = self.losses / self.total_trades

        return (win_pct * self.avg_win) - (loss_pct * abs(self.avg_loss))

    @property
    def std_dev(self) -> float:
        """Standard deviation of returns"""
        if self.total_trades < 2:
            return 0.0

        returns = [t.return_pct for t in self.trades]
        mean = self.avg_return
        variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
        return math.sqrt(variance)

    @property
    def sharpe_ratio(self) -> Optional[float]:
        """
        Sharpe ratio (assuming 0% risk-free rate).
        Measures risk-adjusted returns.
        """
        if self.std_dev == 0:
            return None
        return self.avg_return / self.std_dev

    @property
    def max_drawdown(self) -> float:
        """
        Maximum drawdown percentage.
        Largest peak-to-trough decline.
        """
        if not self.trades:
            return 0.0

        cumulative = 0.0
        peak = 0.0
        max_dd = 0.0

        for trade in self.trades:
            cumulative += trade.return_pct
            if cumulative > peak:
                peak = cumulative
            drawdown = peak - cumulative
            if drawdown > max_dd:
                max_dd = drawdown

        return max_dd

    @property
    def consecutive_wins(self) -> int:
        """Maximum consecutive winning trades"""
        max_streak = 0
        current_streak = 0

        for trade in self.trades:
            if trade.is_win:
                current_streak += 1
                max_streak = max(max_streak, current_streak)
            else:
                current_streak = 0

        return max_streak

    @property
    def consecutive_losses(self) -> int:
        """Maximum consecutive losing trades"""
        max_streak = 0
        current_streak = 0

        for trade in self.trades:
            if not trade.is_win:
                current_streak += 1
                max_streak = max(max_streak, current_streak)
            else:
                current_streak = 0

        return max_streak

    def by_catalyst(self) -> Dict[str, Dict]:
        """
        Get metrics grouped by catalyst type.

        Returns:
            Dictionary with catalyst type as key
        """
        catalyst_trades: Dict[str, List[TradeResult]] = {}

        for trade in self.trades:
            if trade.catalyst_type not in catalyst_trades:
                catalyst_trades[trade.catalyst_type] = []
            catalyst_trades[trade.catalyst_type].append(trade)

        results = {}
        for catalyst, trades in catalyst_trades.items():
            wins = sum(1 for t in trades if t.is_win)
            returns = [t.return_pct for t in trades]

            results[catalyst] = {
                'total': len(trades),
                'wins': wins,
                'win_rate': (wins / len(trades) * 100) if trades else 0,
                'avg_return': sum(returns) / len(returns) if returns else 0,
                'best': max(returns) if returns else 0,
                'worst': min(returns) if returns else 0
            }

        return results

    def by_confidence_bucket(self) -> Dict[str, Dict]:
        """
        Get metrics grouped by confidence buckets.

        Returns:
            Dictionary with confidence range as key
        """
        buckets = {
            '90-100': [],
            '80-89': [],
            '70-79': [],
            '60-69': [],
            '0-59': []
        }

        for trade in self.trades:
            if trade.confidence >= 90:
                buckets['90-100'].append(trade)
            elif trade.confidence >= 80:
                buckets['80-89'].append(trade)
            elif trade.confidence >= 70:
                buckets['70-79'].append(trade)
            elif trade.confidence >= 60:
                buckets['60-69'].append(trade)
            else:
                buckets['0-59'].append(trade)

        results = {}
        for bucket, trades in buckets.items():
            if not trades:
                continue
            wins = sum(1 for t in trades if t.is_win)
            returns = [t.return_pct for t in trades]

            results[bucket] = {
                'total': len(trades),
                'wins': wins,
                'win_rate': (wins / len(trades) * 100),
                'avg_return': sum(returns) / len(returns)
            }

        return results

    def add_trade(self, trade: TradeResult) -> None:
        """Add a trade to metrics"""
        self.trades.append(trade)

    def to_dict(self) -> Dict:
        """Export metrics as dictionary"""
        return {
            'total_trades': self.total_trades,
            'wins': self.wins,
            'losses': self.losses,
            'win_rate': round(self.win_rate, 2),
            'total_return': round(self.total_return, 2),
            'avg_return': round(self.avg_return, 2),
            'avg_win': round(self.avg_win, 2),
            'avg_loss': round(self.avg_loss, 2),
            'best_trade': round(self.best_trade, 2),
            'worst_trade': round(self.worst_trade, 2),
            'profit_factor': round(self.profit_factor, 2) if self.profit_factor != float('inf') else 'inf',
            'expectancy': round(self.expectancy, 3),
            'std_dev': round(self.std_dev, 2),
            'sharpe_ratio': round(self.sharpe_ratio, 2) if self.sharpe_ratio else None,
            'max_drawdown': round(self.max_drawdown, 2),
            'consecutive_wins': self.consecutive_wins,
            'consecutive_losses': self.consecutive_losses,
            'by_catalyst': self.by_catalyst(),
            'by_confidence': self.by_confidence_bucket()
        }

    def summary(self) -> str:
        """Generate human-readable summary"""
        lines = [
            "=== Backtest Results ===",
            f"Total Trades: {self.total_trades}",
            f"Win Rate: {self.win_rate:.1f}%",
            f"Avg Return: {self.avg_return:.2f}%",
            f"Total Return: {self.total_return:.2f}%",
            "",
            f"Best Trade: +{self.best_trade:.2f}%",
            f"Worst Trade: {self.worst_trade:.2f}%",
            f"Profit Factor: {self.profit_factor:.2f}",
            "",
            f"Sharpe Ratio: {self.sharpe_ratio:.2f}" if self.sharpe_ratio else "Sharpe Ratio: N/A",
            f"Max Drawdown: {self.max_drawdown:.2f}%",
            f"Expectancy: {self.expectancy:.3f}%",
            "",
            f"Max Consecutive Wins: {self.consecutive_wins}",
            f"Max Consecutive Losses: {self.consecutive_losses}",
        ]
        return "\n".join(lines)
