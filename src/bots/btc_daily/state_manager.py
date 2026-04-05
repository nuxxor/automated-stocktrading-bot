"""
BTC Daily Bot State Manager.

Persists bot state across restarts:
- Current position
- Filled grid levels
- Daily P&L tracking
- Order history
"""

import json
import os
import logging
from datetime import datetime, date
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field, asdict

logger = logging.getLogger(__name__)


@dataclass
class GridLevelState:
    """State of a single grid level."""
    price: float
    amount_usd: float
    filled: bool = False
    placed_time: Optional[str] = None
    fill_time: Optional[str] = None
    order_id: Optional[str] = None
    shares_bought: float = 0.0
    skipped: bool = False  # True if manually cancelled - won't re-place


@dataclass
class SellLevelState:
    """State of a single sell level."""
    price: float
    filled: bool = False
    fill_time: Optional[str] = None
    order_id: Optional[str] = None
    shares_sold: float = 0.0


@dataclass
class PositionState:
    """Current position state."""
    token_id: str
    total_shares: float
    avg_entry_price: float
    total_cost: float


@dataclass
class DailyStats:
    """Daily trading statistics."""
    date: str
    market_question: str
    buys: int = 0
    sells: int = 0
    total_bought_usd: float = 0.0
    total_sold_usd: float = 0.0
    realized_pnl: float = 0.0
    shares_bought: float = 0.0
    shares_sold: float = 0.0


@dataclass
class BotState:
    """Complete bot state."""
    # Current trading day
    current_date: str = ""
    current_market_slug: str = ""
    current_token_id: str = ""
    current_outcome: str = ""

    # Position
    position: Optional[PositionState] = None

    # Grid levels for today
    grid_levels: List[GridLevelState] = field(default_factory=list)
    sell_levels: List[SellLevelState] = field(default_factory=list)

    # Today's stats
    daily_stats: Optional[DailyStats] = None

    # Historical stats
    history: List[DailyStats] = field(default_factory=list)

    # Last update
    last_updated: str = ""

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "current_date": self.current_date,
            "current_market_slug": self.current_market_slug,
            "current_token_id": self.current_token_id,
            "current_outcome": self.current_outcome,
            "position": asdict(self.position) if self.position else None,
            "grid_levels": [asdict(gl) for gl in self.grid_levels],
            "sell_levels": [asdict(sl) for sl in self.sell_levels],
            "daily_stats": asdict(self.daily_stats) if self.daily_stats else None,
            "history": [asdict(h) for h in self.history],
            "last_updated": self.last_updated,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "BotState":
        """Create from dictionary."""
        state = cls()
        state.current_date = data.get("current_date", "")
        state.current_market_slug = data.get("current_market_slug", "")
        state.current_token_id = data.get("current_token_id", "")
        state.current_outcome = data.get("current_outcome", "")

        if data.get("position"):
            state.position = PositionState(**data["position"])

        state.grid_levels = [
            GridLevelState(**gl) for gl in data.get("grid_levels", [])
        ]
        state.sell_levels = [
            SellLevelState(**sl) for sl in data.get("sell_levels", [])
        ]

        if data.get("daily_stats"):
            state.daily_stats = DailyStats(**data["daily_stats"])

        state.history = [
            DailyStats(**h) for h in data.get("history", [])
        ]

        state.last_updated = data.get("last_updated", "")
        return state


class StateManager:
    """
    Manages bot state persistence.

    Saves state to JSON file and loads on startup.
    """

    def __init__(self, state_file: str):
        self.state_file = state_file
        self.state = BotState()

        # Ensure directory exists
        os.makedirs(os.path.dirname(state_file), exist_ok=True)

        # Load existing state
        self.load()

    def load(self) -> BotState:
        """Load state from file."""
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, 'r') as f:
                    data = json.load(f)
                    self.state = BotState.from_dict(data)
                    logger.info(f"Loaded state from {self.state_file}")
            except Exception as e:
                logger.error(f"Error loading state: {e}")
                self.state = BotState()
        else:
            logger.info("No existing state file, starting fresh")
            self.state = BotState()

        return self.state

    def save(self):
        """Save state to file."""
        self.state.last_updated = datetime.now().isoformat()

        try:
            with open(self.state_file, 'w') as f:
                json.dump(self.state.to_dict(), f, indent=2)
            logger.debug(f"Saved state to {self.state_file}")
        except Exception as e:
            logger.error(f"Error saving state: {e}")

    def is_new_day(self, market_date: str) -> bool:
        """Check if we're starting a new trading day."""
        return self.state.current_date != market_date

    def start_new_day(
        self,
        market_date: str,
        market_slug: str,
        token_id: str,
        market_question: str,
        outcome_label: str,
        grid_levels: List[Dict],
        sell_levels: List[Dict],
    ):
        """
        Initialize state for a new trading day.

        Archives previous day's stats and resets for new day.
        """
        # Archive previous day if exists
        if self.state.daily_stats:
            self.state.history.append(self.state.daily_stats)
            logger.info(f"Archived stats for {self.state.current_date}")

        # Reset for new day
        self.state.current_date = market_date
        self.state.current_market_slug = market_slug
        self.state.current_token_id = token_id
        self.state.current_outcome = outcome_label

        # Reset position (previous day's position is irrelevant)
        self.state.position = None

        # Initialize grid levels
        self.state.grid_levels = [
            GridLevelState(
                price=gl["price"],
                amount_usd=gl["amount_usd"],
                filled=False,
            )
            for gl in grid_levels
        ]
        self.state.sell_levels = [
            SellLevelState(
                price=sl["price"],
                filled=False,
            )
            for sl in sell_levels
        ]

        # Initialize daily stats
        self.state.daily_stats = DailyStats(
            date=market_date,
            market_question=market_question,
        )

        self.save()
        logger.info(f"Started new trading day: {market_date}")

    def set_sell_levels(self, sell_levels: List[Dict]):
        """Initialize sell levels without resetting the rest of the state."""
        self.state.sell_levels = [
            SellLevelState(
                price=sl["price"],
                filled=False,
            )
            for sl in sell_levels
        ]
        self.save()
        logger.info("Initialized sell levels for current day")

    def set_current_outcome(self, outcome_label: str, token_id: str):
        """Update current outcome/token without resetting the day."""
        if self.state.position and self.state.position.token_id != token_id:
            logger.warning(
                "Not updating current outcome because position token id differs"
            )
            return

        self.state.current_outcome = outcome_label
        self.state.current_token_id = token_id

        if self.state.position:
            self.state.position.token_id = token_id

        self.save()
        logger.info(f"Updated current outcome: {outcome_label}")

    def record_buy(
        self,
        price: float,
        shares: float,
        amount_usd: float,
        order_id: str,
        grid_level_index: Optional[int] = None,
    ):
        """Record a buy order."""
        # Update position
        if self.state.position is None:
            self.state.position = PositionState(
                token_id=self.state.current_token_id,
                total_shares=shares,
                avg_entry_price=price,
                total_cost=amount_usd,
            )
        else:
            # Update average entry price
            total_shares = self.state.position.total_shares + shares
            total_cost = self.state.position.total_cost + amount_usd
            self.state.position.total_shares = total_shares
            self.state.position.total_cost = total_cost
            self.state.position.avg_entry_price = total_cost / total_shares

        # Update grid level if specified
        if grid_level_index is not None and grid_level_index < len(self.state.grid_levels):
            gl = self.state.grid_levels[grid_level_index]
            gl.filled = True
            gl.fill_time = datetime.now().isoformat()
            gl.order_id = order_id
            gl.shares_bought = shares

        # Update daily stats
        if self.state.daily_stats:
            self.state.daily_stats.buys += 1
            self.state.daily_stats.total_bought_usd += amount_usd
            self.state.daily_stats.shares_bought += shares

        self.save()
        logger.info(f"Recorded buy: {shares:.2f} shares @ ${price:.3f}")

    def record_buy_order(self, grid_level_index: int, order_id: str):
        """Record a placed buy order without marking it filled."""
        if grid_level_index >= len(self.state.grid_levels):
            return

        gl = self.state.grid_levels[grid_level_index]
        gl.order_id = order_id
        gl.placed_time = datetime.now().isoformat()
        self.save()
        logger.info(f"Recorded buy order for level {grid_level_index + 1}: {order_id}")

    def clear_buy_order(self, grid_level_index: int, skip: bool = False):
        """Clear a pending buy order for a grid level.

        Args:
            grid_level_index: Index of the grid level
            skip: If True, mark as skipped (won't re-place order)
        """
        if grid_level_index >= len(self.state.grid_levels):
            return

        gl = self.state.grid_levels[grid_level_index]
        gl.order_id = None
        gl.placed_time = None
        if skip:
            gl.skipped = True
        self.save()
        if skip:
            logger.info(f"Marked level {grid_level_index + 1} as skipped (manually cancelled)")
        else:
            logger.info(f"Cleared buy order for level {grid_level_index + 1}")

    def clear_pending_buy_orders(self):
        """Clear all pending (unfilled) buy orders."""
        updated = False
        for gl in self.state.grid_levels:
            if gl.filled or not gl.order_id:
                continue
            gl.order_id = None
            gl.placed_time = None
            updated = True

        if updated:
            self.save()
            logger.info("Cleared pending buy orders")

    def clear_skipped_flags(self):
        """Clear all skipped flags (called on bot restart)."""
        updated = False
        for gl in self.state.grid_levels:
            if gl.skipped:
                gl.skipped = False
                updated = True

        if updated:
            self.save()
            logger.info("Cleared skipped flags for new session")

    def record_sell(
        self,
        price: float,
        shares: float,
        amount_usd: float,
        order_id: str,
        sell_level_index: Optional[int] = None,
    ):
        """Record a sell order."""
        # Calculate P&L
        if self.state.position:
            cost_basis = shares * self.state.position.avg_entry_price
            pnl = amount_usd - cost_basis

            # Update position
            self.state.position.total_shares -= shares
            self.state.position.total_cost -= cost_basis

            if self.state.position.total_shares <= 0.01:
                self.state.position = None

            # Update daily stats
            if self.state.daily_stats:
                self.state.daily_stats.sells += 1
                self.state.daily_stats.total_sold_usd += amount_usd
                self.state.daily_stats.shares_sold += shares
                self.state.daily_stats.realized_pnl += pnl

            if (
                sell_level_index is not None
                and sell_level_index < len(self.state.sell_levels)
            ):
                sl = self.state.sell_levels[sell_level_index]
                sl.filled = True
                sl.fill_time = datetime.now().isoformat()
                sl.order_id = order_id
                sl.shares_sold = shares

            self.save()
            logger.info(f"Recorded sell: {shares:.2f} shares @ ${price:.3f}, P&L: ${pnl:+.2f}")

    def get_unfilled_grid_levels(self) -> List[tuple[int, GridLevelState]]:
        """Get grid levels that haven't been filled yet."""
        return [
            (i, gl) for i, gl in enumerate(self.state.grid_levels)
            if not gl.filled
        ]

    def get_active_unfilled_grid_levels(self) -> List[tuple[int, GridLevelState]]:
        """Get unfilled grid levels that are not skipped (for rebalancing)."""
        return [
            (i, gl) for i, gl in enumerate(self.state.grid_levels)
            if not gl.filled and not gl.skipped
        ]

    def get_unplaced_grid_levels(self) -> List[tuple[int, GridLevelState]]:
        """Get grid levels without a pending order (excluding skipped)."""
        return [
            (i, gl) for i, gl in enumerate(self.state.grid_levels)
            if not gl.filled and not gl.order_id and not gl.skipped
        ]

    def reset_grid_levels(self, grid_levels: List[Dict]):
        """Replace grid levels without resetting the day."""
        self.state.grid_levels = [
            GridLevelState(
                price=gl["price"],
                amount_usd=gl["amount_usd"],
                filled=gl.get("filled", False),
                fill_time=gl.get("fill_time"),
                order_id=gl.get("order_id"),
                shares_bought=gl.get("shares_bought", 0.0),
                skipped=gl.get("skipped", False),
            )
            for gl in grid_levels
        ]
        self.save()
        logger.info("Reset grid levels for current day")

    def get_unfilled_sell_levels(self) -> List[tuple[int, SellLevelState]]:
        """Get sell levels that haven't been filled yet."""
        return [
            (i, sl) for i, sl in enumerate(self.state.sell_levels)
            if not sl.filled
        ]

    def get_unplaced_sell_levels(self) -> List[tuple[int, SellLevelState]]:
        """Get sell levels without a pending order."""
        return [
            (i, sl) for i, sl in enumerate(self.state.sell_levels)
            if not sl.filled and not sl.order_id
        ]

    def record_sell_order(self, sell_level_index: int, order_id: str, shares: float = 0.0):
        """Record a placed sell order without marking it filled."""
        if sell_level_index >= len(self.state.sell_levels):
            return

        sl = self.state.sell_levels[sell_level_index]
        sl.order_id = order_id
        sl.shares_sold = shares  # Track pending shares
        self.save()
        logger.info(f"Recorded sell order for level {sell_level_index + 1}: {order_id}")

    def clear_sell_order(self, sell_level_index: int):
        """Clear a pending sell order for a sell level."""
        if sell_level_index >= len(self.state.sell_levels):
            return

        sl = self.state.sell_levels[sell_level_index]
        sl.order_id = None
        sl.shares_sold = 0.0
        self.save()
        logger.info(f"Cleared sell order for level {sell_level_index + 1}")

    def clear_all_sell_orders(self):
        """Clear all pending sell orders."""
        updated = False
        for sl in self.state.sell_levels:
            if sl.filled or not sl.order_id:
                continue
            sl.order_id = None
            sl.shares_sold = 0.0
            updated = True

        if updated:
            self.save()
            logger.info("Cleared all pending sell orders")

    def get_position_shares(self) -> float:
        """Get current position size in shares."""
        if self.state.position:
            return self.state.position.total_shares
        return 0.0

    def get_position_value(self, current_price: float) -> float:
        """Get current position value."""
        return self.get_position_shares() * current_price

    def get_unrealized_pnl(self, current_price: float) -> float:
        """Calculate unrealized P&L."""
        if self.state.position:
            current_value = self.state.position.total_shares * current_price
            return current_value - self.state.position.total_cost
        return 0.0

    def get_total_pnl(self, current_price: float) -> float:
        """Get total P&L (realized + unrealized)."""
        realized = self.state.daily_stats.realized_pnl if self.state.daily_stats else 0
        unrealized = self.get_unrealized_pnl(current_price)
        return realized + unrealized

    def print_status(self, current_price: float):
        """Print current status."""
        print("\n" + "=" * 50)
        print("BTC DAILY BOT STATUS")
        print("=" * 50)
        print(f"Date: {self.state.current_date}")
        print(f"Market: {self.state.current_market_slug}")
        if self.state.current_outcome:
            print(f"Outcome: {self.state.current_outcome}")
        print()

        # Grid levels
        print("Grid Levels:")
        for i, gl in enumerate(self.state.grid_levels):
            status = "FILLED" if gl.filled else "PENDING"
            print(f"  Level {i+1}: ${gl.price:.3f} - {status}")

        # Sell levels
        if self.state.sell_levels:
            print("\nSell Levels:")
            for i, sl in enumerate(self.state.sell_levels):
                status = "FILLED" if sl.filled else "PENDING"
                print(f"  Level {i+1}: ${sl.price:.3f} - {status}")

        # Position
        print()
        if self.state.position:
            print(f"Position: {self.state.position.total_shares:.2f} shares")
            print(f"Avg Entry: ${self.state.position.avg_entry_price:.3f}")
            print(f"Total Cost: ${self.state.position.total_cost:.2f}")
            print(f"Current Value: ${self.get_position_value(current_price):.2f}")
            print(f"Unrealized P&L: ${self.get_unrealized_pnl(current_price):+.2f}")
        else:
            print("Position: None")

        # Daily stats
        if self.state.daily_stats:
            print()
            print(f"Buys Today: {self.state.daily_stats.buys}")
            print(f"Sells Today: {self.state.daily_stats.sells}")
            print(f"Realized P&L: ${self.state.daily_stats.realized_pnl:+.2f}")
            print(f"Total P&L: ${self.get_total_pnl(current_price):+.2f}")

        print("=" * 50)

    def get_historical_summary(self) -> Dict:
        """Get summary of historical performance."""
        if not self.state.history:
            return {"days": 0, "total_pnl": 0, "win_rate": 0}

        total_pnl = sum(h.realized_pnl for h in self.state.history)
        winning_days = sum(1 for h in self.state.history if h.realized_pnl > 0)
        total_days = len(self.state.history)

        return {
            "days": total_days,
            "total_pnl": total_pnl,
            "avg_pnl": total_pnl / total_days if total_days > 0 else 0,
            "winning_days": winning_days,
            "losing_days": total_days - winning_days,
            "win_rate": (winning_days / total_days * 100) if total_days > 0 else 0,
        }
