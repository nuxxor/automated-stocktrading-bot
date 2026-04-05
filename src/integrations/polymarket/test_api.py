#!/usr/bin/env python3
"""
Test script for Polymarket API integration.

Tests:
1. Fetching markets from Gamma API
2. Fetching categories/tags
3. Fetching order books
4. Searching markets
5. News-to-market matching
"""

import asyncio
import sys
import os

# Add parent to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from src.integrations.polymarket.client import PolymarketClient
from src.integrations.polymarket.market_detector import NewsToMarketMatcher
from src.integrations.polymarket.slippage import SlippageCalculator, VolumeFilter
from src.integrations.polymarket.models import OrderSide


async def test_fetch_markets():
    """Test fetching markets from Gamma API."""
    print("\n" + "="*60)
    print("TEST 1: Fetching Markets")
    print("="*60)

    async with PolymarketClient() as client:
        markets = await client.get_markets(limit=20, order="volume24hr")

        print(f"\nFetched {len(markets)} markets")
        print("-" * 60)

        for i, market in enumerate(markets[:10], 1):
            print(f"\n{i}. {market.question[:70]}...")
            print(f"   Slug: {market.slug}")
            print(f"   Category: {market.category}")
            print(f"   Yes Price: ${market.yes_price:.2f}")
            print(f"   No Price: ${market.no_price:.2f}")
            print(f"   Volume 24h: ${market.volume_24h:,.0f}")
            print(f"   Liquidity: ${market.liquidity:,.0f}")
            print(f"   Active: {market.active}, Accepting Orders: {market.accepting_orders}")

            if market.yes_token_id:
                print(f"   Yes Token ID: {market.yes_token_id[:20]}...")

        return markets


async def test_fetch_categories():
    """Test fetching categories/tags."""
    print("\n" + "="*60)
    print("TEST 2: Fetching Categories")
    print("="*60)

    async with PolymarketClient() as client:
        categories = await client.get_categories()

        print(f"\nFound {len(categories)} categories:")
        for cat in categories[:20]:
            print(f"  - {cat}")

        return categories


async def test_order_book(markets):
    """Test fetching order book for a market."""
    print("\n" + "="*60)
    print("TEST 3: Fetching Order Book")
    print("="*60)

    if not markets:
        print("No markets to test")
        return

    # Get first market with a yes token
    market = None
    for m in markets:
        if m.yes_token_id:
            market = m
            break

    if not market:
        print("No market with token ID found")
        return

    print(f"\nFetching order book for: {market.slug}")

    async with PolymarketClient() as client:
        order_book = await client.get_order_book(market.yes_token_id)

        if order_book:
            print(f"\nOrder Book for YES token:")
            print(f"  Best Bid: {order_book.best_bid}")
            print(f"  Best Ask: {order_book.best_ask}")
            print(f"  Spread: {order_book.spread}")
            print(f"  Mid Price: {order_book.mid_price}")
            print(f"\n  Top 5 Bids:")
            for i, level in enumerate(order_book.bids[:5], 1):
                print(f"    {i}. {level.price:.4f} x {level.size:.2f}")
            print(f"\n  Top 5 Asks:")
            for i, level in enumerate(order_book.asks[:5], 1):
                print(f"    {i}. {level.price:.4f} x {level.size:.2f}")

            # Test slippage calculator
            print("\n  Slippage Analysis (for $100 BUY):")
            calc = SlippageCalculator()
            result = calc.calculate_slippage(order_book, OrderSide.BUY, 100.0)
            print(f"    Avg Price: {result.avg_price:.4f}")
            print(f"    Slippage: {result.slippage_pct:.2f}%")
            print(f"    Impact Cost: ${result.impact_cost_usd:.2f}")
            print(f"    Levels Consumed: {result.levels_consumed}")
            print(f"    Can Fill: {result.can_fill}")

        return order_book


async def test_search_markets():
    """Test searching markets."""
    print("\n" + "="*60)
    print("TEST 4: Searching Markets")
    print("="*60)

    queries = ["Trump", "Bitcoin", "Fed", "AI"]

    async with PolymarketClient() as client:
        for query in queries:
            print(f"\nSearching for '{query}':")
            results = await client.search_markets(query, limit=5)

            # Filter out None results
            results = [r for r in results if r is not None]

            if not results:
                print("  No results found")
                continue

            for r in results:
                print(f"  - {r.question[:60]}...")
                print(f"    Yes: {r.yes_price:.2f}, Vol24h: ${r.volume_24h:,.0f}")


async def test_news_matching(markets):
    """Test news-to-market matching."""
    print("\n" + "="*60)
    print("TEST 5: News-to-Market Matching")
    print("="*60)

    if not markets:
        print("No markets to test")
        return

    # Test headlines
    test_headlines = [
        ("Trump wins Iowa caucuses with record margin", None),
        ("Federal Reserve signals rate cut in March meeting", None),
        ("Bitcoin ETF approved by SEC, BTC surges to $50,000", None),
        ("OpenAI releases GPT-5 with major improvements", None),
        ("FDA approves new Alzheimer's drug from Eli Lilly", None),
        ("Microsoft acquires gaming company for $10 billion", None),
    ]

    matcher = NewsToMarketMatcher(min_confidence=30)

    for headline, body in test_headlines:
        print(f"\nHeadline: {headline[:60]}...")
        matches = matcher.match_news_to_markets(headline, body, markets)

        if matches:
            print(f"  Found {len(matches)} matches:")
            for m in matches[:3]:
                print(f"    - {m.market.question[:50]}...")
                print(f"      Confidence: {m.confidence}%")
                print(f"      Suggested: {m.suggested_outcome.value} ({m.suggested_side.value})")
                print(f"      Keywords: {', '.join(m.matched_keywords[:5])}")
        else:
            print("  No matches found")


async def test_volume_filter(markets):
    """Test volume filter."""
    print("\n" + "="*60)
    print("TEST 6: Volume Filter")
    print("="*60)

    if not markets:
        print("No markets to test")
        return

    # Create filter with different thresholds
    filters = [
        ("Low: $1k liq, $500 vol", VolumeFilter(min_liquidity=1000, min_volume_24h=500)),
        ("Medium: $10k liq, $2k vol", VolumeFilter(min_liquidity=10000, min_volume_24h=2000)),
        ("High: $50k liq, $10k vol", VolumeFilter(min_liquidity=50000, min_volume_24h=10000)),
    ]

    for name, filt in filters:
        filtered = filt.filter_markets(markets)
        print(f"\n{name}: {len(filtered)}/{len(markets)} markets pass")

        if filtered:
            print("  Top 3 by liquidity:")
            top = filt.rank_by_liquidity(filtered, limit=3)
            for m in top:
                print(f"    - {m.slug}: ${m.liquidity:,.0f} liq, ${m.volume_24h:,.0f} vol24h")


async def test_price_and_spread(markets):
    """Test price and spread endpoints."""
    print("\n" + "="*60)
    print("TEST 7: Price and Spread Data")
    print("="*60)

    if not markets:
        print("No markets to test")
        return

    # Find a market with token ID
    market = None
    for m in markets:
        if m.yes_token_id and m.volume_24h > 1000:
            market = m
            break

    if not market:
        print("No suitable market found")
        return

    print(f"\nMarket: {market.slug}")

    async with PolymarketClient() as client:
        # Get price
        price = await client.get_price(market.yes_token_id)
        if price:
            print(f"\nPrice data:")
            print(f"  {price}")

        # Get midpoint
        midpoint = await client.get_midpoint(market.yes_token_id)
        if midpoint:
            print(f"\nMidpoint: {midpoint}")

        # Get spread
        spread = await client.get_spread(market.yes_token_id)
        if spread:
            print(f"Spread: {spread}")


async def main():
    """Run all tests."""
    print("\n" + "#"*60)
    print(" POLYMARKET API INTEGRATION TEST")
    print("#"*60)

    try:
        # Test 1: Fetch markets
        markets = await test_fetch_markets()

        # Test 2: Fetch categories
        await test_fetch_categories()

        # Test 3: Order book
        await test_order_book(markets)

        # Test 4: Search
        await test_search_markets()

        # Test 5: News matching
        await test_news_matching(markets)

        # Test 6: Volume filter
        await test_volume_filter(markets)

        # Test 7: Price and spread
        await test_price_and_spread(markets)

        print("\n" + "#"*60)
        print(" ALL TESTS COMPLETED SUCCESSFULLY!")
        print("#"*60 + "\n")

    except Exception as e:
        print(f"\n\nERROR: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        return 1

    return 0


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
