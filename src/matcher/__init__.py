"""
Benzinga News → Polymarket Market Matcher

Deterministic matching for templated markets (earnings, FDA).
Precision-first: Don't trade if uncertain.

Usage:
    from src.matcher import NewsMarketMatcher, match_news_to_market

    # Quick match
    decision, explanation = match_news_to_market("NVIDIA beats Q4 earnings")

    # Full control
    matcher = NewsMarketMatcher()
    result = matcher.match("NVIDIA beats Q4 2024 earnings")
    if result.best_match:
        decision = matcher.create_trade_decision(result, amount_usd=100)
        print(decision.explain())
"""

from .schemas import EventKey, MarketIndex, MatchResult, TradeDecision, Category, Metric, Predicate
from .market_parser import parse_market_question, parse_earnings_market
from .news_parser import parse_news_headline, determine_trade_direction
from .gamma_client import GammaClient, fetch_all_markets, fetch_earnings_markets
from .market_indexer import MarketIndexer, get_indexer
from .matcher import NewsMarketMatcher, match_news_to_market

__all__ = [
    # Schemas
    "EventKey",
    "MarketIndex",
    "MatchResult",
    "TradeDecision",
    "Category",
    "Metric",
    "Predicate",
    # Parsers
    "parse_market_question",
    "parse_earnings_market",
    "parse_news_headline",
    "determine_trade_direction",
    # Gamma API
    "GammaClient",
    "fetch_all_markets",
    "fetch_earnings_markets",
    # Indexer
    "MarketIndexer",
    "get_indexer",
    # Matcher
    "NewsMarketMatcher",
    "match_news_to_market",
]
