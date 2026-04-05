#!/usr/bin/env python3
"""
Test Polymarket category classification.

Verifies ALL user-requested sections can be fetched and filtered.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from integrations.polymarket.client import PolymarketClient
from integrations.polymarket.categories import (
    classify_markets,
    get_markets_by_category,
    get_category_stats,
    print_category_coverage,
    ALL_CATEGORIES,
    CATEGORY_KEYWORDS,
)


async def test_all_categories():
    """Test that ALL user sections can be fetched and filtered."""
    print("=" * 70)
    print("🔍 POLYMARKET CATEGORY VERIFICATION TEST")
    print("=" * 70)

    # User's requested sections
    user_sections = [
        "politics",
        "crypto",
        "finance",
        "geopolitics",
        "tech",
        "culture",
        "world",
        "science",  # climate & science
        "elections",
        "sports",   # bonus - also supported
    ]

    print(f"\n📋 User Sections to Verify: {len(user_sections)}")
    for s in user_sections:
        print(f"   - {s}")

    print(f"\n📋 Supported Categories: {len(ALL_CATEGORIES)}")
    for cat in ALL_CATEGORIES:
        keywords = CATEGORY_KEYWORDS.get(cat, [])[:5]
        print(f"   - {cat}: {keywords}...")

    async with PolymarketClient() as client:
        print("\n⏳ Fetching markets from Polymarket...")

        # Fetch all markets
        markets = await client._get_cached_markets()
        print(f"✅ Fetched {len(markets)} markets")

        # Print category coverage
        print()
        print_category_coverage(markets)

        # Verify each user section
        print("\n" + "=" * 70)
        print("📊 VERIFICATION: Can we get markets for EACH section?")
        print("=" * 70)

        all_verified = True
        for section in user_sections:
            section_markets = get_markets_by_category(markets, section)
            count = len(section_markets)

            if count > 0:
                example = section_markets[0].question[:50] + "..."
                print(f"✅ {section:<12} | {count:>4} markets | Ex: {example}")
            else:
                print(f"❌ {section:<12} | {count:>4} markets | NO MARKETS FOUND!")
                all_verified = False

        # Summary
        print("\n" + "=" * 70)
        if all_verified:
            print("🎉 ALL SECTIONS VERIFIED! Every category has markets.")
        else:
            print("⚠️  Some sections have no markets!")
        print("=" * 70)

        # Show some examples from each category
        print("\n📝 EXAMPLE MARKETS BY CATEGORY:")
        print("-" * 70)

        stats = get_category_stats(markets)
        for section in user_sections:
            if section in stats:
                s = stats[section]
                print(f"\n🏷️  {section.upper()} ({s['count']} markets, ${s['volume_24h']:,.0f} 24h vol)")
                for ex in s['examples'][:3]:
                    print(f"   • {ex}")

        return all_verified


if __name__ == "__main__":
    result = asyncio.run(test_all_categories())
    print(f"\n{'✅ TEST PASSED' if result else '❌ TEST FAILED'}")
