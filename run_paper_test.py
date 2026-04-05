#!/usr/bin/env python3
"""
Paper Trading Test Runner.

TEMPORARY: Uses Alpha Vantage until Benzinga API key arrives.

Usage:
    python run_paper_test.py                  # Interactive menu
    python run_paper_test.py --quick          # Quick test with samples
    python run_paper_test.py --live           # Live news test (30 min)
    python run_paper_test.py --live --minutes 60  # Live test for 60 minutes
    python run_paper_test.py --reset          # Reset account and run live
"""

import asyncio
import argparse
import os
import sys

# Add src to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv

load_dotenv()


async def main():
    parser = argparse.ArgumentParser(description='Paper Trading Test Runner')
    parser.add_argument('--quick', action='store_true', help='Quick test with sample headlines')
    parser.add_argument('--live', action='store_true', help='Live test with Alpha Vantage news')
    parser.add_argument('--reset', action='store_true', help='Reset account before running')
    parser.add_argument('--minutes', type=int, default=0, help='Duration in minutes (0 = unlimited, run until Ctrl+C)')
    parser.add_argument('--balance', type=float, default=1000.0, help='Initial balance (default: $1000)')

    args = parser.parse_args()

    api_key = os.getenv("Alphavantage_API_KEY")
    if not api_key:
        print("❌ Alphavantage_API_KEY not found in .env")
        print("Please add your Alpha Vantage API key to .env file")
        sys.exit(1)

    from src.test_runner import TestRunner

    runner = TestRunner(
        alphavantage_api_key=api_key,
        initial_balance=args.balance,
        position_size_pct=10.0,
        poll_interval=60,
    )

    print("\n" + "=" * 60)
    print("📈 STOCK TRADING PAPER TEST SYSTEM")
    print("=" * 60)
    print("NOTE: Using Alpha Vantage temporarily until Benzinga API arrives")
    print(f"Initial Balance: ${runner.paper_engine.account.current_balance:.2f}")
    print("=" * 60 + "\n")

    if args.reset:
        runner.paper_engine.reset_account(args.balance)
        print(f"Account reset to ${args.balance:.2f}")

    if args.quick:
        await runner.run_quick_test()
    elif args.live:
        await runner.run(duration_minutes=args.minutes)
    else:
        # Interactive menu
        print("Options:")
        print("  1. Quick test with sample headlines")
        print("  2. Live trading (runs until Ctrl+C)")
        print("  3. Reset account + live trading")
        print("  4. View current stats")
        print("  5. View trade history")
        print("")

        choice = input("Select option (1-5): ").strip()

        if choice == "1":
            await runner.run_quick_test()
        elif choice == "2":
            await runner.run(duration_minutes=0)  # 0 = unlimited
        elif choice == "3":
            runner.paper_engine.reset_account(args.balance)
            await runner.run(duration_minutes=0)
        elif choice == "4":
            runner.paper_engine.print_summary()
        elif choice == "5":
            trades = runner.paper_engine.get_trade_history(limit=50)
            print("\nTRADE HISTORY:")
            print("-" * 60)
            for t in trades:
                pnl = t.get('realized_pnl', 0)
                emoji = "✅" if pnl > 0 else "❌" if pnl < 0 else "⏳"
                print(f"{emoji} {t['symbol']:8} | P&L: ${pnl:+.2f} | {t['catalyst_type']}")
                print(f"   {t['entry_reason'][:60]}...")
        else:
            print("Invalid choice")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n\nSession interrupted by user")
