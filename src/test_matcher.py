#!/usr/bin/env python3
"""
Test matcher with sample political news against real Polymarket markets.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from integrations.alphavantage.political_news import SAMPLE_POLITICAL_NEWS
from integrations.polymarket.client import PolymarketClient
from integrations.polymarket.market_detector import NewsToMarketMatcher


async def test_matcher():
    """Test matcher with sample news."""
    client = PolymarketClient()
    matcher = NewsToMarketMatcher(min_confidence=50)

    print("=" * 70)
    print("🧪 MATCHER TEST - 14 SAMPLE NEWS vs REAL POLYMARKET MARKETS")
    print("=" * 70)

    # Stats
    total_news = len(SAMPLE_POLITICAL_NEWS)
    matched_news = 0
    total_matches = 0

    for news in SAMPLE_POLITICAL_NEWS:
        print(f"\n📰 [{news.category.upper()}] {news.title[:60]}...")

        # Extract entities for debugging
        entities = matcher.extract_entities_from_news(news.title)
        print(f"   Entities: people={entities['people']}, topics={entities['topics']}")

        # Search for relevant markets
        search_terms = []
        if entities['people']:
            search_terms.extend(entities['people'][:2])
        if entities['topics']:
            search_terms.extend([t.strip() for t in entities['topics'][:2]])

        # Fallback to category-specific search
        category_searches = {
            "politics": ["Trump", "election", "president"],
            "fed": ["Fed", "interest rate", "FOMC"],
            "crypto": ["Bitcoin", "BTC", "Ethereum"],
            "tech": ["AI", "OpenAI", "GPT"],
            "geopolitics": ["Ukraine", "Russia", "China"],
            "entertainment": ["Grammy", "Oscar", "Emmy"],
        }

        if not search_terms:
            search_terms = category_searches.get(news.category, ["politics"])

        # Get markets
        markets = []
        for term in search_terms[:3]:
            try:
                found = await client.search_markets(term, limit=10)
                markets.extend(found)
            except Exception as e:
                print(f"   ⚠️ Search error for '{term}': {e}")

        # Deduplicate
        seen = set()
        unique_markets = []
        for m in markets:
            if m.condition_id not in seen:
                seen.add(m.condition_id)
                unique_markets.append(m)

        print(f"   Found {len(unique_markets)} unique markets to match against")

        if not unique_markets:
            print("   ❌ No markets found to match")
            continue

        # Try matching
        matches = matcher.match_news_to_markets(
            headline=news.title,
            body=news.summary,
            markets=unique_markets
        )

        if matches:
            matched_news += 1
            total_matches += len(matches)
            print(f"   ✅ {len(matches)} MATCHES FOUND:")
            for m in matches[:3]:  # Show top 3
                print(f"      • [{m.confidence}%] {m.market.question[:50]}...")
                print(f"        Side: {m.suggested_outcome.value} | Keywords: {m.matched_keywords[:3]}")
        else:
            print("   ❌ No matches found")
            # Debug: show some market questions
            print("   Sample markets searched:")
            for m in unique_markets[:3]:
                print(f"      • {m.question[:60]}...")

    # Summary
    print("\n" + "=" * 70)
    print("📊 SUMMARY")
    print("=" * 70)
    print(f"Total news tested:    {total_news}")
    print(f"News with matches:    {matched_news} ({matched_news/total_news*100:.1f}%)")
    print(f"Total matches found:  {total_matches}")
    print(f"Avg matches/news:     {total_matches/total_news:.1f}")
    print("=" * 70)

    return matched_news, total_news


if __name__ == "__main__":
    asyncio.run(test_matcher())
