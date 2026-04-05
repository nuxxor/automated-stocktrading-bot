#!/usr/bin/env python3
"""
End-to-end paper trading test.

Uses fake news → matches to real Polymarket markets → gets REAL prices → tracks P&L.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from datetime import datetime
from integrations.alphavantage.political_news import SAMPLE_POLITICAL_NEWS
from integrations.polymarket.client import PolymarketClient
from integrations.polymarket.market_detector import NewsToMarketMatcher
from integrations.polymarket.paper_executor import PolymarketPaperExecutor


async def test_paper_trading():
    """Run end-to-end paper trading test."""
    print("=" * 70)
    print("🎲 POLYMARKET PAPER TRADING - END-TO-END TEST")
    print("=" * 70)
    print("Using REAL Polymarket prices with fake news")
    print("Bet size: $100 | Check delay: 10 seconds (for testing)")
    print("=" * 70)

    async with PolymarketClient() as client:
        matcher = NewsToMarketMatcher(min_confidence=50)
        executor = PolymarketPaperExecutor(
            client=client,
            check_delay_seconds=10,  # 10 sec for testing (normally 300 = 5min)
            default_bet_size=100.0,
        )

        # Process each news item
        bets_placed = 0
        for news in SAMPLE_POLITICAL_NEWS[:6]:  # Test with first 6 news
            print(f"\n📰 [{news.category.upper()}] {news.title[:50]}...")

            # Extract entities
            entities = matcher.extract_entities_from_news(news.title)

            # Search for markets
            search_terms = []
            if entities['people']:
                search_terms.extend(entities['people'][:2])
            if entities['topics']:
                search_terms.extend([t.strip() for t in entities['topics'][:2]])

            if not search_terms:
                category_searches = {
                    "politics": ["Trump", "election"],
                    "fed": ["Fed", "interest rate"],
                    "crypto": ["Bitcoin", "BTC"],
                    "tech": ["AI", "OpenAI"],
                    "geopolitics": ["Ukraine", "Russia"],
                    "entertainment": ["Oscar", "Grammy"],
                }
                search_terms = category_searches.get(news.category, ["politics"])

            # Get markets
            markets = []
            for term in search_terms[:3]:
                try:
                    found = await client.search_markets(term, limit=10)
                    markets.extend(found)
                except Exception as e:
                    print(f"   ⚠️ Search error: {e}")

            # Deduplicate
            seen = set()
            unique_markets = []
            for m in markets:
                if m.condition_id not in seen:
                    seen.add(m.condition_id)
                    unique_markets.append(m)

            if not unique_markets:
                print("   ❌ No markets found")
                continue

            # Match news to markets
            matches = matcher.match_news_to_markets(
                headline=news.title,
                body=news.summary,
                markets=unique_markets
            )

            if not matches:
                print("   ❌ No matches")
                continue

            # Place bet on best match
            best_match = matches[0]
            print(f"   ✅ Match: {best_match.market.question[:45]}...")
            print(f"      Confidence: {best_match.confidence}% | Side: {best_match.suggested_outcome.value}")

            bet = await executor.place_bet(
                match=best_match,
                news_headline=news.title,
                news_time=datetime.utcnow(),
                amount_usd=100.0,
            )

            if bet:
                bets_placed += 1
                print(f"   💰 BET PLACED: ${bet.entry_price:.3f} × {bet.shares:.1f} shares")
            else:
                print("   ⚠️ Failed to place bet")

        if bets_placed == 0:
            print("\n❌ No bets were placed!")
            return

        print(f"\n⏳ Waiting for {executor.check_delay}s to check prices...")
        print("=" * 70)

        # Wait for all bets to close
        await asyncio.sleep(executor.check_delay + 5)

        # Print summary
        executor.print_summary()

        # Return stats
        return executor.get_stats()


if __name__ == "__main__":
    stats = asyncio.run(test_paper_trading())
    if stats:
        print(f"\n✅ Test completed: {stats['total_bets']} bets, {stats['winning_bets']} winners")
        print(f"   Win Rate: {stats['win_rate']:.1f}%")
        print(f"   Total P&L: ${stats['total_pnl']:+.2f}")
