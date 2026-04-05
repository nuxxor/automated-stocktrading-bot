"""
BTC Daily Bot Configuration.

All settings for the grid trading strategy.
"""

from dataclasses import dataclass, field
from typing import List, Optional
from datetime import time
import os


@dataclass
class GridLevel:
    """A single grid level for buying."""
    price: float  # Price to buy at
    amount_usd: float  # Amount to buy in USD
    filled: bool = False  # Whether this level has been filled


@dataclass
class BotConfig:
    """
    Configuration for BTC Daily Trading Bot.

    Strategy: Buy between $0.24-$0.29 with 15% step-up sizing
    Time Window: 15:50-17:50 TSI (Turkey Time, UTC+3)
    """

    # === POLYMARKET API CREDENTIALS ===
    # Set these via environment variables or directly
    api_key: str = field(default_factory=lambda: os.getenv("POLYMARKET_API_KEY", ""))
    api_secret: str = field(default_factory=lambda: os.getenv("POLYMARKET_API_SECRET", ""))
    api_passphrase: str = field(default_factory=lambda: os.getenv("POLYMARKET_API_PASSPHRASE", ""))
    private_key: str = field(default_factory=lambda: os.getenv("POLYMARKET_PRIVATE_KEY", ""))
    proxy_wallet: str = field(default_factory=lambda: os.getenv("POLYMARKET_PROXY_WALLET", ""))

    # === MARKET SETTINGS ===
    # Search pattern for daily BTC price markets
    market_search_pattern: str = "Bitcoin price on"
    target_outcome: str = "Closest band"

    # === PRICE SETTINGS ===
    # Maximum price to buy (NEVER buy above this)
    max_buy_price: float = 0.29

    # Minimum price for grid (bottom of accumulation zone)
    min_buy_price: float = 0.24

    # Sell range (tiered exits)
    sell_min_price: float = 0.35
    sell_max_price: float = 0.40
    sell_levels: int = 5

    # === GRID SETTINGS ===
    # Number of grid levels between min and max price
    grid_levels: int = 6

    # Buy weight exponent (higher = more aggressive at lower prices)
    buy_weight_exponent: float = 2.0

    # Buy weight growth per level (e.g., 0.15 = +15% each lower level)
    buy_weight_growth_pct: Optional[float] = 0.15

    # Dynamic grid: adjust grid based on opening price
    # If price opens below max_buy_price, shift grid down
    dynamic_grid_enabled: bool = True
    dynamic_grid_levels: int = 4  # Number of levels when price opens low
    dynamic_grid_step: float = 0.01  # Step between levels (e.g., 0.25, 0.24, 0.23, 0.22)

    # Focus buy placement inside a tighter window (TSI)
    buy_focus_enabled: bool = True
    buy_focus_start_hour: int = 16
    buy_focus_start_minute: int = 0
    buy_focus_end_hour: int = 16
    buy_focus_end_minute: int = 55

    # Aggressive sell window (TSI) - DISABLED: causes rapid selling at bad prices
    sell_aggressive_enabled: bool = False
    sell_aggressive_start_hour: int = 17
    sell_aggressive_start_minute: int = 5
    sell_aggressive_end_hour: int = 17
    sell_aggressive_end_minute: int = 35
    sell_aggressive_cooldown: float = 0.2

    # Sell weight exponent (higher = more aggressive at higher prices)
    sell_weight_exponent: float = 1.3

    # Total budget per day in USD (used only when daily_budget_pct is None)
    daily_budget_usd: float = 100.0

    # Budget percentage of available balance (0-1). Default uses full balance.
    daily_budget_pct: Optional[float] = 1.0

    # Minimum order size (Polymarket minimum is $5)
    min_order_size: float = 5.0

    # === TIME WINDOW (TSI = UTC+3) ===
    # Start time (15:50 TSI)
    start_hour: int = 15
    start_minute: int = 50

    # End time (18:05 TSI)
    end_hour: int = 18
    end_minute: int = 5

    # Timezone offset from UTC (Turkey = +3)
    timezone_offset_hours: int = 3

    # === POLLING SETTINGS ===
    # How often to check prices (seconds)
    # Rate limit: 150 req/s for /price endpoint, so 0.02s is safe
    price_check_interval: float = 0.02  # 20ms

    # How often to sync open orders (seconds)
    order_sync_interval: float = 5.0

    # How often to sync positions from exchange (seconds, live mode only)
    position_sync_interval: float = 30.0

    # How often to check for new markets (seconds)
    market_check_interval: int = 300  # 5 minutes

    # === STATE PERSISTENCE ===
    state_file: str = field(
        default_factory=lambda: os.path.join(
            os.path.dirname(__file__),
            "../../../data/btc_daily_state.json"
        )
    )

    # === SAFETY SETTINGS ===
    # Maximum number of retries for failed orders
    max_retries: int = 3

    # Slippage tolerance (reduced from 0.02 to prevent selling too far below bid)
    slippage_tolerance: float = 0.005

    # SAFETY: Minimum sell price floor - NEVER sell below this price
    # This prevents catastrophic losses during forced liquidation
    min_emergency_sell_price: float = 0.15

    # Dry run mode (no actual trades)
    dry_run: bool = False

    # Moonshot settings (reserve budget below main buy range)
    moonshot_enabled: bool = False
    moonshot_min_price: float = 0.20
    moonshot_max_price: float = 0.22
    moonshot_budget_pct: float = 0.10
    moonshot_levels: int = 3

    # Trading days
    trade_weekends: bool = False
    skip_us_market_holidays: bool = True
    skip_us_market_early_closes: bool = True
    # DISABLED: Do NOT auto-liquidate - causes massive losses at bad prices
    force_exit_on_closed_day: bool = False

    # DISABLED: Do NOT auto-liquidate on window close
    force_exit_on_window_close: bool = False

    # Forced exit retry settings
    exit_retry_attempts: int = 5
    exit_retry_delay: float = 5.0

    # Cooldown between sell attempts (seconds)
    sell_attempt_cooldown: float = 1.0

    # Rebalance unfilled grid levels to use available balance
    rebalance_unfilled_budget: bool = True
    rebalance_threshold_pct: float = 0.10
    rebalance_threshold_usd: float = 25.0
    rebalance_cooldown: float = 30.0

    # Pre-place buy orders at grid levels
    preplace_buy_orders: bool = True

    # Pre-place sell orders when buys exceed threshold
    preplace_sell_orders: bool = True
    preplace_sell_threshold_pct: float = 0.5  # Start placing sells when 50% of buys done

    # Preserve existing open orders on restart (don't cancel them)
    preserve_orders_on_restart: bool = True

    # Delay buys near the top of the range until the volatility window
    delay_buys_enabled: bool = False
    delay_buys_until_hour: int = 16
    delay_buys_until_minute: int = 30
    delay_buys_price_threshold: float = 0.29

    # In dry run, use live balance for sizing/logging
    use_live_balance_in_dry_run: bool = True

    # Metrics logging
    metrics_enabled: bool = True
    metrics_log_interval: float = 10.0  # Log every 10 seconds (was 2.0)

    # === LOGGING ===
    log_level: str = "INFO"
    log_file: str = field(
        default_factory=lambda: os.path.join(
            os.path.dirname(__file__),
            "../../../logs/btc_daily_bot.log"
        )
    )

    def get_buy_weights(self, levels: Optional[int] = None) -> List[float]:
        """Generate weights for buy levels (more weight at lower prices)."""
        levels = max(levels or self.grid_levels, 1)
        if self.buy_weight_growth_pct is not None:
            if self.buy_weight_growth_pct < 0:
                return [1.0 for _ in range(levels)]
            ratio = 1.0 + self.buy_weight_growth_pct
            return [
                float(ratio ** (levels - 1 - i))
                for i in range(levels)
            ]
        return [
            float((levels - i) ** self.buy_weight_exponent)
            for i in range(levels)
        ]

    def get_sell_weights(self, levels: Optional[int] = None) -> List[float]:
        """Generate weights for sell levels (more weight at higher prices)."""
        levels = max(levels or self.sell_levels, 1)
        return [
            float((i + 1) ** self.sell_weight_exponent)
            for i in range(levels)
        ]

    def _build_grid_levels(
        self,
        min_price: float,
        max_price: float,
        levels: int,
        budget: float,
    ) -> List[GridLevel]:
        """Build weighted grid levels for a price range and budget."""
        if levels <= 0 or budget <= 0:
            return []

        if self.min_order_size > 0:
            max_levels = int(budget // self.min_order_size)
            if max_levels <= 0:
                return []
            levels = min(levels, max_levels)

        if levels <= 1:
            price_step = 0.0
        else:
            price_step = (max_price - min_price) / (levels - 1)

        weights = self.get_buy_weights(levels)
        weight_sum = sum(weights) or 1.0
        amounts = [(budget * w / weight_sum) for w in weights]

        min_total = self.min_order_size * levels
        amounts = [max(a, self.min_order_size) for a in amounts]
        total_amount = sum(amounts)
        if total_amount > budget and budget >= min_total:
            flexible = [max(0.0, a - self.min_order_size) for a in amounts]
            flexible_total = sum(flexible)
            if flexible_total > 0:
                scale = (budget - min_total) / flexible_total
                amounts = [self.min_order_size + (f * scale) for f in flexible]

        levels_out: List[GridLevel] = []
        for i in range(levels):
            price = min_price + (i * price_step)
            levels_out.append(GridLevel(
                price=round(price, 3),
                amount_usd=round(amounts[i], 2),
                filled=False,
            ))
        return levels_out

    def get_grid_levels(
        self,
        total_budget_usd: Optional[float] = None,
        opening_price: Optional[float] = None,
    ) -> List[GridLevel]:
        """
        Generate grid levels for accumulation.

        Main grid uses min_buy_price -> max_buy_price.
        Moonshot grid reserves a small budget below min_buy_price.

        If dynamic_grid_enabled and opening_price < max_buy_price:
        - Uses opening_price as the top of the grid
        - Creates dynamic_grid_levels levels stepping down by dynamic_grid_step
        - Example: opening at 0.25 -> grid is 0.25, 0.24, 0.23, 0.22 (4 levels)
        """
        budget = total_budget_usd if total_budget_usd is not None else self.daily_budget_usd
        moon_budget = 0.0
        main_budget = budget

        # Determine grid parameters based on opening price
        use_dynamic_grid = (
            self.dynamic_grid_enabled
            and opening_price is not None
            and opening_price < self.max_buy_price
        )

        if use_dynamic_grid:
            # Dynamic grid: start from opening price and go down
            grid_max = opening_price
            grid_min = opening_price - (self.dynamic_grid_levels - 1) * self.dynamic_grid_step
            grid_min = max(grid_min, 0.01)  # Safety: never go below 0.01
            num_levels = self.dynamic_grid_levels
        else:
            # Normal grid: use configured min/max
            grid_max = self.max_buy_price
            grid_min = self.min_buy_price
            num_levels = self.grid_levels

        if self.moonshot_enabled and self.moonshot_budget_pct > 0 and not use_dynamic_grid:
            moon_budget = budget * self.moonshot_budget_pct
            main_budget = budget - moon_budget

            min_main_total = self.min_order_size * num_levels
            if main_budget < min_main_total:
                main_budget = budget
                moon_budget = 0.0

        main_levels = self._build_grid_levels(
            grid_min,
            grid_max,
            num_levels,
            main_budget,
        )

        moon_levels: List[GridLevel] = []
        if self.moonshot_enabled and moon_budget > 0 and not use_dynamic_grid:
            moon_max = min(self.moonshot_max_price, grid_min - 0.001)
            if moon_max > self.moonshot_min_price:
                moon_levels = self._build_grid_levels(
                    self.moonshot_min_price,
                    moon_max,
                    self.moonshot_levels,
                    moon_budget,
                )

        combined = main_levels + moon_levels
        combined.sort(key=lambda level: level.price)
        return combined

    def get_sell_levels(self) -> List[float]:
        """Generate sell levels from sell_min_price to sell_max_price."""
        if self.sell_levels <= 1:
            return [round(self.sell_min_price, 3)]

        step = (self.sell_max_price - self.sell_min_price) / (self.sell_levels - 1)
        return [
            round(self.sell_min_price + (i * step), 3)
            for i in range(self.sell_levels)
        ]

    def get_start_time(self) -> time:
        """Get trading start time."""
        return time(self.start_hour, self.start_minute)

    def get_end_time(self) -> time:
        """Get trading end time."""
        return time(self.end_hour, self.end_minute)

    def validate(self) -> bool:
        """Validate configuration."""
        errors = []

        if not self.dry_run:
            if not self.api_key:
                errors.append("POLYMARKET_API_KEY not set")
            if not self.api_secret:
                errors.append("POLYMARKET_API_SECRET not set")
            if not self.api_passphrase:
                errors.append("POLYMARKET_API_PASSPHRASE not set")
            if not self.private_key:
                errors.append("POLYMARKET_PRIVATE_KEY not set")
            if not self.proxy_wallet:
                errors.append("POLYMARKET_PROXY_WALLET not set")

        if self.max_buy_price <= self.min_buy_price:
            errors.append("max_buy_price must be > min_buy_price")

        if self.sell_max_price < self.sell_min_price:
            errors.append("sell_max_price must be >= sell_min_price")

        if self.sell_levels < 1:
            errors.append("sell_levels must be >= 1")
        if self.buy_weight_exponent <= 0:
            errors.append("buy_weight_exponent must be > 0")
        if self.sell_weight_exponent <= 0:
            errors.append("sell_weight_exponent must be > 0")
        if self.buy_weight_growth_pct is not None and self.buy_weight_growth_pct < 0:
            errors.append("buy_weight_growth_pct must be >= 0")
        if self.sell_aggressive_cooldown < 0:
            errors.append("sell_aggressive_cooldown must be >= 0")

        if self.daily_budget_pct is None:
            if self.daily_budget_usd < self.min_order_size * self.grid_levels:
                errors.append(f"daily_budget_usd too low for {self.grid_levels} grid levels")
        if self.daily_budget_pct is not None:
            if self.daily_budget_pct <= 0 or self.daily_budget_pct > 1:
                errors.append("daily_budget_pct must be between 0 and 1")
        if self.moonshot_enabled:
            if self.moonshot_budget_pct <= 0 or self.moonshot_budget_pct >= 1:
                errors.append("moonshot_budget_pct must be between 0 and 1")
            if self.moonshot_min_price <= 0 or self.moonshot_min_price >= 1:
                errors.append("moonshot_min_price must be between 0 and 1")
            if self.moonshot_max_price <= 0 or self.moonshot_max_price >= 1:
                errors.append("moonshot_max_price must be between 0 and 1")
            if self.moonshot_max_price > self.min_buy_price:
                errors.append("moonshot_max_price must be <= min_buy_price")
            if self.moonshot_max_price <= self.moonshot_min_price:
                errors.append("moonshot_max_price must be > moonshot_min_price")
            if self.moonshot_levels < 1:
                errors.append("moonshot_levels must be >= 1")
        if self.dynamic_grid_enabled:
            if self.dynamic_grid_levels < 1:
                errors.append("dynamic_grid_levels must be >= 1")
            if self.dynamic_grid_step <= 0:
                errors.append("dynamic_grid_step must be > 0")
        if self.exit_retry_attempts < 1:
            errors.append("exit_retry_attempts must be >= 1")
        if self.exit_retry_delay < 0:
            errors.append("exit_retry_delay must be >= 0")
        if self.sell_attempt_cooldown < 0:
            errors.append("sell_attempt_cooldown must be >= 0")
        if self.rebalance_threshold_pct < 0:
            errors.append("rebalance_threshold_pct must be >= 0")
        if self.rebalance_threshold_usd < 0:
            errors.append("rebalance_threshold_usd must be >= 0")
        if self.rebalance_cooldown < 0:
            errors.append("rebalance_cooldown must be >= 0")
        if self.metrics_log_interval <= 0:
            errors.append("metrics_log_interval must be > 0")
        if self.position_sync_interval <= 0:
            errors.append("position_sync_interval must be > 0")
        if self.delay_buys_enabled:
            if not (0 <= self.delay_buys_until_hour <= 23):
                errors.append("delay_buys_until_hour must be 0-23")
            if not (0 <= self.delay_buys_until_minute <= 59):
                errors.append("delay_buys_until_minute must be 0-59")
            if not (0.0 < self.delay_buys_price_threshold < 1.0):
                errors.append("delay_buys_price_threshold must be between 0 and 1")
        if self.buy_focus_enabled:
            if not (0 <= self.buy_focus_start_hour <= 23):
                errors.append("buy_focus_start_hour must be 0-23")
            if not (0 <= self.buy_focus_start_minute <= 59):
                errors.append("buy_focus_start_minute must be 0-59")
            if not (0 <= self.buy_focus_end_hour <= 23):
                errors.append("buy_focus_end_hour must be 0-23")
            if not (0 <= self.buy_focus_end_minute <= 59):
                errors.append("buy_focus_end_minute must be 0-59")
        if self.sell_aggressive_enabled:
            if not (0 <= self.sell_aggressive_start_hour <= 23):
                errors.append("sell_aggressive_start_hour must be 0-23")
            if not (0 <= self.sell_aggressive_start_minute <= 59):
                errors.append("sell_aggressive_start_minute must be 0-59")
            if not (0 <= self.sell_aggressive_end_hour <= 23):
                errors.append("sell_aggressive_end_hour must be 0-23")
            if not (0 <= self.sell_aggressive_end_minute <= 59):
                errors.append("sell_aggressive_end_minute must be 0-59")

        if errors:
            for e in errors:
                print(f"Config Error: {e}")
            return False

        return True

    def print_summary(self):
        """Print configuration summary."""
        print("=" * 60)
        print("BTC DAILY BOT CONFIGURATION")
        print("=" * 60)
        print(f"Mode:           {'DRY RUN' if self.dry_run else 'LIVE TRADING'}")
        print(f"Target:         {self.target_outcome} to spot price")
        print(f"Buy Range:      ${self.min_buy_price:.2f} - ${self.max_buy_price:.2f}")
        print(f"Sell Range:     ${self.sell_min_price:.2f} - ${self.sell_max_price:.2f}")
        print(f"Sell Levels:    {self.sell_levels}")
        print(f"Grid Levels:    {self.grid_levels}")
        print(f"Moonshot:       {self.moonshot_enabled}")
        if self.moonshot_enabled:
            print(f"Moon Range:     ${self.moonshot_min_price:.2f} - ${self.moonshot_max_price:.2f}")
            print(f"Moon Budget:    {self.moonshot_budget_pct:.0%} of balance")
            print(f"Moon Levels:    {self.moonshot_levels}")
        print(f"Dynamic Grid:   {self.dynamic_grid_enabled}")
        if self.dynamic_grid_enabled:
            print(f"Dyn Levels:     {self.dynamic_grid_levels}")
            print(f"Dyn Step:       ${self.dynamic_grid_step:.2f}")
        print(f"Weekends:       {'ON' if self.trade_weekends else 'OFF'}")
        print(f"Skip Holidays:  {self.skip_us_market_holidays}")
        print(f"Skip EarlyClose:{self.skip_us_market_early_closes}")
        print(f"Closed Exit:    {self.force_exit_on_closed_day}")
        print(f"Force Exit:     {self.force_exit_on_window_close}")
        print(f"Exit Retries:   {self.exit_retry_attempts}")
        print(f"Exit Delay:     {self.exit_retry_delay:.1f}s")
        print(f"Sell Cooldown:  {self.sell_attempt_cooldown:.1f}s")
        print(f"Pos Sync:       {self.position_sync_interval:.0f}s")
        if self.rebalance_unfilled_budget:
            print(
                f"Rebalance:     >{self.rebalance_threshold_pct:.0%} or "
                f"${self.rebalance_threshold_usd:.0f} (cooldown {self.rebalance_cooldown:.0f}s)"
            )
        if self.daily_budget_pct is not None:
            print(f"Budget Mode:    {self.daily_budget_pct:.0%} of balance")
            print("Daily Budget:   computed from balance")
        else:
            print(f"Daily Budget:   ${self.daily_budget_usd:.2f}")
        if self.buy_weight_growth_pct is not None:
            print(f"Buy Weight +:  {self.buy_weight_growth_pct * 100:.0f}% per level")
        else:
            print(f"Buy Weight Exp: {self.buy_weight_exponent:.2f}")
        print(f"Sell Weight Exp:{self.sell_weight_exponent:.2f}")
        print(f"Preplace Buys:  {self.preplace_buy_orders}")
        if self.buy_focus_enabled:
            print(
                f"Buy Focus:     {self.buy_focus_start_hour:02d}:{self.buy_focus_start_minute:02d} - "
                f"{self.buy_focus_end_hour:02d}:{self.buy_focus_end_minute:02d} TSI"
            )
        if self.sell_aggressive_enabled:
            print(
                f"Sell Aggro:    {self.sell_aggressive_start_hour:02d}:{self.sell_aggressive_start_minute:02d} - "
                f"{self.sell_aggressive_end_hour:02d}:{self.sell_aggressive_end_minute:02d} TSI "
                f"(cooldown {self.sell_aggressive_cooldown:.1f}s)"
            )
        if self.delay_buys_enabled:
            print(
                f"Delay Buys:     {self.delay_buys_until_hour:02d}:{self.delay_buys_until_minute:02d} "
                f"if price >= {self.delay_buys_price_threshold:.3f}"
            )
        print(f"Live Bal (DRY): {self.use_live_balance_in_dry_run}")
        print(f"Metrics Log:    {self.metrics_enabled}")
        print(f"Metrics Intvl:  {self.metrics_log_interval:.1f}s")
        print(f"Time Window:    {self.start_hour:02d}:{self.start_minute:02d} - {self.end_hour:02d}:{self.end_minute:02d} TSI")
        print(f"Poll Interval:  {self.price_check_interval}s")
        print("=" * 60)

        if self.daily_budget_pct is None:
            print("\nGrid Levels:")
            for i, level in enumerate(self.get_grid_levels()):
                print(f"  Level {i+1}: Buy ${level.amount_usd:.2f} at ${level.price:.3f}")
        else:
            print("\nGrid Levels:")
            print("  Computed from balance at runtime")

        print("\nSell Levels:")
        for i, price in enumerate(self.get_sell_levels()):
            print(f"  Level {i+1}: Sell at ${price:.3f}")


# Default configuration
DEFAULT_CONFIG = BotConfig()
