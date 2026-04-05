"""
Polymarket Category Classification.

Since Gamma API doesn't provide proper category filtering,
we classify markets locally based on keywords in their questions.
"""

from typing import List, Dict, Set
from .models import PolymarketMarket

# Category keywords for local classification
CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    # User's sections from Polymarket website
    "politics": [
        "trump", "biden", "harris", "president", "congress", "senate", "house",
        "republican", "democrat", "gop", "election", "vote", "cabinet", "governor",
        "mayor", "political", "party", "primary", "nomination", "impeach",
        "vance", "desantis", "haley", "newsom", "whitmer", "aoc", "pelosi",
        "mccarthy", "schumer", "mcconnell", "scotus", "supreme court"
    ],
    "crypto": [
        "bitcoin", "btc", "ethereum", "eth", "crypto", "blockchain", "token",
        "defi", "nft", "solana", "coinbase", "binance", "stablecoin", "usdc",
        "usdt", "altcoin", "memecoin", "dogecoin", "xrp", "cardano"
    ],
    "finance": [
        "fed", "federal reserve", "interest rate", "inflation", "gdp", "economy",
        "recession", "bank", "treasury", "fomc", "powell", "yellen", "ipo",
        "stock market", "dow", "nasdaq", "s&p", "earnings", "revenue"
    ],
    "geopolitics": [
        "russia", "ukraine", "china", "taiwan", "israel", "gaza", "iran", "war",
        "nato", "sanctions", "ceasefire", "military", "invasion", "peace",
        "putin", "zelensky", "xi", "netanyahu", "kim jong", "north korea"
    ],
    "tech": [
        "ai", "openai", "gpt", "claude", "gemini", "anthropic", "google", "apple",
        "microsoft", "meta", "tesla", "spacex", "musk", "bezos", "zuckerberg",
        "nadella", "cook", "nvidia", "amazon", "tiktok", "software", "launch"
    ],
    "culture": [
        "oscar", "grammy", "emmy", "movie", "film", "album", "song", "celebrity",
        "netflix", "spotify", "entertainment", "tv", "streaming", "box office",
        "taylor swift", "beyonce", "drake", "kanye", "kardashian", "rotten tomatoes"
    ],
    "sports": [
        "nfl", "nba", "mlb", "nhl", "soccer", "football", "basketball", "baseball",
        "super bowl", "world series", "championship", "playoffs", "mvp", "coach",
        "lakers", "yankees", "cowboys", "patriots", "uefa", "fifa", "world cup"
    ],
    "science": [
        "climate", "weather", "temperature", "fda", "vaccine", "drug", "health",
        "nasa", "space", "science", "research", "study", "disease", "virus",
        "pandemic", "outbreak", "h5n1", "bird flu", "cancer", "trial"
    ],
    "world": [
        "uk", "europe", "asia", "africa", "latin america", "canada", "mexico",
        "brazil", "india", "japan", "germany", "france", "international",
        "macron", "scholz", "sunak", "trudeau", "modi", "lula", "milei"
    ],
    "elections": [
        "2024 election", "2028 election", "midterm", "ballot", "polling",
        "swing state", "electoral", "caucus", "delegate", "convention",
        "runoff", "recount", "voter", "turnout"
    ],
}


def classify_market(market: PolymarketMarket) -> List[str]:
    """
    Classify a market into categories based on keywords.

    Args:
        market: PolymarketMarket to classify

    Returns:
        List of category names (can be multiple)
    """
    text = f"{market.question} {market.description or ''}".lower()
    categories = []

    for cat, keywords in CATEGORY_KEYWORDS.items():
        for kw in keywords:
            if kw in text:
                categories.append(cat)
                break

    return categories if categories else ["other"]


def classify_markets(markets: List[PolymarketMarket]) -> Dict[str, List[PolymarketMarket]]:
    """
    Classify a list of markets into categories.

    Args:
        markets: List of markets to classify

    Returns:
        Dict mapping category name to list of markets
    """
    result: Dict[str, List[PolymarketMarket]] = {}

    for market in markets:
        categories = classify_market(market)
        for cat in categories:
            if cat not in result:
                result[cat] = []
            result[cat].append(market)

    return result


def get_markets_by_category(
    markets: List[PolymarketMarket],
    category: str,
) -> List[PolymarketMarket]:
    """
    Get markets matching a specific category.

    Args:
        markets: List of markets
        category: Category name to filter

    Returns:
        List of markets in that category
    """
    category_lower = category.lower()

    # Check if it's a known category
    if category_lower in CATEGORY_KEYWORDS:
        keywords = CATEGORY_KEYWORDS[category_lower]
    else:
        # Use category name itself as keyword
        keywords = [category_lower]

    result = []
    for market in markets:
        text = f"{market.question} {market.description or ''}".lower()
        for kw in keywords:
            if kw in text:
                result.append(market)
                break

    return result


def get_category_stats(markets: List[PolymarketMarket]) -> Dict[str, Dict]:
    """
    Get statistics for each category.

    Args:
        markets: List of markets

    Returns:
        Dict with category stats (count, volume, examples)
    """
    stats: Dict[str, Dict] = {}

    for market in markets:
        categories = classify_market(market)
        for cat in categories:
            if cat not in stats:
                stats[cat] = {
                    "count": 0,
                    "volume_24h": 0.0,
                    "total_volume": 0.0,
                    "examples": [],
                }
            stats[cat]["count"] += 1
            stats[cat]["volume_24h"] += market.volume_24h
            stats[cat]["total_volume"] += market.volume
            if len(stats[cat]["examples"]) < 3:
                stats[cat]["examples"].append(market.question[:50])

    return stats


# All supported categories
ALL_CATEGORIES = list(CATEGORY_KEYWORDS.keys())


def print_category_coverage(markets: List[PolymarketMarket]):
    """Print category coverage report."""
    stats = get_category_stats(markets)

    print("=" * 70)
    print("📊 POLYMARKET CATEGORY COVERAGE")
    print("=" * 70)
    print(f"{'Category':<15} | {'Markets':>7} | {'24h Volume':>15} | Example")
    print("-" * 70)

    sorted_stats = sorted(stats.items(), key=lambda x: -x[1]["volume_24h"])

    for cat, s in sorted_stats:
        ex = s["examples"][0][:25] + "..." if s["examples"] else ""
        print(f"{cat:<15} | {s['count']:>7} | ${s['volume_24h']:>14,.0f} | {ex}")

    print("=" * 70)
    covered = len([c for c in ALL_CATEGORIES if c in stats])
    print(f"✅ {covered}/{len(ALL_CATEGORIES)} categories covered")
