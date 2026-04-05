#!/usr/bin/env python3
"""
BTC Daily Bot Runner.

Usage:
    # Dry run (default - no real trades)
    python run_bot.py

    # Live trading (requires API keys in .env)
    python run_bot.py --live

    # Custom settings
    python run_bot.py --budget 50 --levels 3 --min-price 0.24 --max-price 0.29
"""

import asyncio
import logging
import os
import sys

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from dotenv import load_dotenv

from bots.btc_daily.config import BotConfig
from bots.btc_daily.bot import BTCDailyBot


def setup_logging(log_file: str = None, level: str = "INFO"):
    """Setup logging configuration."""
    handlers = [logging.StreamHandler()]

    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        handlers.append(logging.FileHandler(log_file))

    logging.basicConfig(
        level=getattr(logging, level.upper()),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
    )


def load_config_from_env() -> BotConfig:
    """Load configuration from environment variables."""
    load_dotenv()

    sell_price_env = os.getenv("BTC_BOT_SELL_PRICE")
    sell_min_env = os.getenv("BTC_BOT_SELL_MIN_PRICE")
    sell_max_env = os.getenv("BTC_BOT_SELL_MAX_PRICE")
    sell_levels_env = os.getenv("BTC_BOT_SELL_LEVELS")
    budget_pct_env = os.getenv("BTC_BOT_DAILY_BUDGET_PCT")
    buy_weight_env = os.getenv("BTC_BOT_BUY_WEIGHT_EXP")
    sell_weight_env = os.getenv("BTC_BOT_SELL_WEIGHT_EXP")
    live_balance_env = os.getenv("BTC_BOT_LIVE_BALANCE_IN_DRY_RUN")
    delay_buys_env = os.getenv("BTC_BOT_DELAY_BUYS")
    delay_buys_hour_env = os.getenv("BTC_BOT_DELAY_BUYS_HOUR")
    delay_buys_minute_env = os.getenv("BTC_BOT_DELAY_BUYS_MINUTE")
    delay_buys_price_env = os.getenv("BTC_BOT_DELAY_BUYS_PRICE")

    if sell_min_env is None and sell_max_env is None and sell_price_env:
        sell_min_price = float(sell_price_env)
        sell_max_price = float(sell_price_env)
    else:
        sell_min_price = float(sell_min_env) if sell_min_env else 0.35
        sell_max_price = float(sell_max_env) if sell_max_env else 0.45

    sell_levels = int(sell_levels_env) if sell_levels_env else 5

    config_kwargs = {
        # API credentials from env
        "api_key": os.getenv("POLYMARKET_API_KEY", ""),
        "api_secret": os.getenv("POLYMARKET_API_SECRET", ""),
        "api_passphrase": os.getenv("POLYMARKET_API_PASSPHRASE", ""),
        "private_key": os.getenv("POLYMARKET_PRIVATE_KEY", ""),

        # Trading settings (can override with args)
        "max_buy_price": float(os.getenv("BTC_BOT_MAX_BUY_PRICE", "0.29")),
        "min_buy_price": float(os.getenv("BTC_BOT_MIN_BUY_PRICE", "0.24")),
        "sell_min_price": sell_min_price,
        "sell_max_price": sell_max_price,
        "sell_levels": sell_levels,
        "daily_budget_usd": float(os.getenv("BTC_BOT_DAILY_BUDGET", "100")),
        "grid_levels": int(os.getenv("BTC_BOT_GRID_LEVELS", "6")),
        "buy_weight_exponent": float(buy_weight_env) if buy_weight_env else 2.0,
        "sell_weight_exponent": float(sell_weight_env) if sell_weight_env else 1.3,

        # Time settings
        "start_hour": int(os.getenv("BTC_BOT_START_HOUR", "15")),
        "start_minute": int(os.getenv("BTC_BOT_START_MINUTE", "50")),
        "end_hour": int(os.getenv("BTC_BOT_END_HOUR", "17")),
        "end_minute": int(os.getenv("BTC_BOT_END_MINUTE", "50")),

        # Safety: default to DRY RUN unless --live is explicitly passed
        "dry_run": True,
    }

    if budget_pct_env:
        config_kwargs["daily_budget_pct"] = float(budget_pct_env)
    if live_balance_env is not None:
        config_kwargs["use_live_balance_in_dry_run"] = live_balance_env.lower() == "true"
    if delay_buys_env is not None:
        config_kwargs["delay_buys_enabled"] = delay_buys_env.lower() == "true"
    if delay_buys_hour_env:
        config_kwargs["delay_buys_until_hour"] = int(delay_buys_hour_env)
    if delay_buys_minute_env:
        config_kwargs["delay_buys_until_minute"] = int(delay_buys_minute_env)
    if delay_buys_price_env:
        config_kwargs["delay_buys_price_threshold"] = float(delay_buys_price_env)

    return BotConfig(**config_kwargs)


async def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="BTC Daily Price Range Trading Bot for Polymarket",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Test with dry run (no real trades)
  python run_bot.py

  # Live trading
  python run_bot.py --live

  # Custom grid settings
  python run_bot.py --budget 200 --levels 8 --min-price 0.18 --max-price 0.28

Environment Variables:
  POLYMARKET_API_KEY       - Your Polymarket API key
  POLYMARKET_API_SECRET    - Your Polymarket API secret
  POLYMARKET_API_PASSPHRASE - Your Polymarket API passphrase
  POLYMARKET_PRIVATE_KEY   - Your wallet private key for signing
  BTC_BOT_SELL_MIN_PRICE   - Sell range minimum (default: 0.35)
  BTC_BOT_SELL_MAX_PRICE   - Sell range maximum (default: 0.45)
  BTC_BOT_SELL_LEVELS      - Number of sell levels (default: 5)
  BTC_BOT_DAILY_BUDGET_PCT - Budget as % of balance (e.g. 0.5)
  BTC_BOT_BUY_WEIGHT_EXP   - Buy weight exponent (default: 1.5)
  BTC_BOT_SELL_WEIGHT_EXP  - Sell weight exponent (default: 1.3)
        """
    )

    parser.add_argument(
        "--live", action="store_true",
        help="Enable live trading (default: dry run)"
    )
    parser.add_argument(
        "--budget", type=float, default=None,
        help="Daily budget in USD (disables --budget-pct)"
    )
    parser.add_argument(
        "--budget-pct", type=float, default=None,
        help="Daily budget as % of balance (default: 1.0)"
    )
    parser.add_argument(
        "--levels", type=int, default=None,
        help="Number of grid levels (default: 6)"
    )
    parser.add_argument(
        "--min-price", type=float, default=None,
        help="Minimum buy price (default: $0.24)"
    )
    parser.add_argument(
        "--max-price", type=float, default=None,
        help="Maximum buy price - NEVER buy above this (default: $0.29)"
    )
    parser.add_argument(
        "--sell-price", type=float, default=None,
        help="Legacy: set a single sell price (overrides sell min/max)"
    )
    parser.add_argument(
        "--sell-min", type=float, default=None,
        help="Sell range minimum (default: $0.35)"
    )
    parser.add_argument(
        "--sell-max", type=float, default=None,
        help="Sell range maximum (default: $0.45)"
    )
    parser.add_argument(
        "--sell-levels", type=int, default=None,
        help="Number of sell levels (default: 5)"
    )
    parser.add_argument(
        "--buy-exp", type=float, default=None,
        help="Buy weight exponent (default: 1.5)"
    )
    parser.add_argument(
        "--sell-exp", type=float, default=None,
        help="Sell weight exponent (default: 1.3)"
    )
    parser.add_argument(
        "--log-level", default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)"
    )

    args = parser.parse_args()

    # Load base config from env
    config = load_config_from_env()

    # Override with command line args
    config.dry_run = not args.live
    if args.budget is not None:
        config.daily_budget_usd = args.budget
        if args.budget_pct is None:
            config.daily_budget_pct = None
    if args.budget_pct is not None:
        config.daily_budget_pct = args.budget_pct
    if args.levels is not None:
        config.grid_levels = args.levels
    if args.min_price is not None:
        config.min_buy_price = args.min_price
    if args.max_price is not None:
        config.max_buy_price = args.max_price
    if args.sell_price is not None:
        config.sell_min_price = args.sell_price
        config.sell_max_price = args.sell_price
    if args.sell_min is not None:
        config.sell_min_price = args.sell_min
    if args.sell_max is not None:
        config.sell_max_price = args.sell_max
    if args.sell_levels is not None:
        config.sell_levels = args.sell_levels
    if args.buy_exp is not None:
        config.buy_weight_exponent = args.buy_exp
    if args.sell_exp is not None:
        config.sell_weight_exponent = args.sell_exp

    # Setup logging
    setup_logging(config.log_file, args.log_level)

    # Validate config
    if not config.validate():
        print("\nConfiguration validation failed!")
        if not config.dry_run:
            print("For live trading, set these environment variables:")
            print("  POLYMARKET_API_KEY")
            print("  POLYMARKET_API_SECRET")
            print("  POLYMARKET_API_PASSPHRASE")
            print("  POLYMARKET_PRIVATE_KEY")
        sys.exit(1)

    # Print banner
    print("""
╔═══════════════════════════════════════════════════════════════╗
║          BTC DAILY PRICE RANGE TRADING BOT                    ║
║                                                               ║
║  Strategy: Grid $0.24-$0.29 (buy focus 16:10-16:55), sell $0.45║
║  Time Window: 15:50 - 17:50 TSI                               ║
║                                                               ║
║  Press Ctrl+C to stop                                         ║
╚═══════════════════════════════════════════════════════════════╝
    """)

    # Create and run bot
    bot = BTCDailyBot(config)

    try:
        await bot.start()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        await bot.stop()


if __name__ == "__main__":
    asyncio.run(main())
