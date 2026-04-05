"""
News-Market Matcher.

Main entry point for matching Benzinga news to Polymarket markets.

Pipeline:
1. Parse news headline → EventKey (predicate = what happened)
2. Query indexed markets by ticker/category/quarter
3. For each candidate, check if EventKey matches
4. Determine trade direction using yes_means polarity
5. Return TradeDecision or skip reason

Key insight: PRECISION FIRST.
Don't trade if:
- Can't parse quarter from news
- Can't determine beat/miss from news
- Multiple markets match (ambiguous)
- Low liquidity
- Wide spread
"""

import logging
from datetime import datetime
from typing import Optional, List, Tuple
from pathlib import Path

from .schemas import (
    EventKey, MarketIndex, MatchResult, TradeDecision,
    Category, Predicate
)
from .news_parser import parse_news_headline, determine_trade_direction
from .market_indexer import MarketIndexer

logger = logging.getLogger(__name__)

# Matching thresholds
MIN_LIQUIDITY = 5000          # Minimum $5k liquidity
MIN_PARSE_CONFIDENCE = 0.6    # Minimum parsing confidence
MAX_CANDIDATES = 1            # For now, require single exact match
MIN_MATCH_SCORE = 0.75        # Minimum match score


class NewsMarketMatcher:
    """
    Match news headlines to Polymarket markets.

    Usage:
        matcher = NewsMarketMatcher()
        result = matcher.match("NVIDIA beats Q4 2024 earnings")
        if result.best_match:
            decision = matcher.create_trade_decision(result, amount_usd=100)
    """

    def __init__(
        self,
        db_path: Optional[Path] = None,
        min_liquidity: float = MIN_LIQUIDITY,
        require_exact_match: bool = True,
    ):
        self.indexer = MarketIndexer(db_path)
        self.min_liquidity = min_liquidity
        self.require_exact_match = require_exact_match

    def close(self):
        """Close resources."""
        self.indexer.close()

    def match(
        self,
        headline: str,
        news_date: Optional[datetime] = None,
        benzinga_tickers: Optional[List[str]] = None,
        benzinga_channels: Optional[List[str]] = None,
    ) -> MatchResult:
        """
        Match a news headline to Polymarket markets.

        Args:
            headline: News headline text
            news_date: Publication timestamp (for quarter inference)
            benzinga_tickers: Tickers from Benzinga API
            benzinga_channels: Categories from Benzinga API

        Returns:
            MatchResult with candidates and best match (or skip reason)
        """
        result = MatchResult(
            news_headline=headline,
            news_event_key=None,
        )

        # Step 1: Parse news headline
        news_key = parse_news_headline(
            headline,
            news_date=news_date,
            benzinga_tickers=benzinga_tickers,
            benzinga_channels=benzinga_channels,
        )

        if not news_key:
            result.skip_reason = "Could not parse news headline"
            return result

        result.news_event_key = news_key

        # Step 2: Validate we have enough info
        if not news_key.tickers:
            result.skip_reason = "No ticker identified"
            return result

        if news_key.category == Category.EARNINGS:
            if not news_key.predicate:
                result.skip_reason = "Can't determine beat/miss from news"
                return result

            if not news_key.period_quarter:
                result.skip_reason = "Can't determine quarter from news"
                return result

        # Step 3: Query indexed markets
        candidates = self.indexer.find_matching_markets(
            news_key,
            active_only=True,
            min_liquidity=self.min_liquidity,
        )

        result.candidates = candidates

        if not candidates:
            result.skip_reason = f"No markets found for {news_key.tickers}"
            return result

        # Step 4: Score and rank candidates
        scored = []
        for market in candidates:
            if market.event_key:
                score = news_key.get_match_score(market.event_key)
                if score >= MIN_MATCH_SCORE:
                    scored.append((market, score))

        if not scored:
            result.skip_reason = "No markets pass match threshold"
            return result

        # Sort by score (descending)
        scored.sort(key=lambda x: (-x[1], -x[0].liquidity))

        # Step 5: Check for ambiguity
        if self.require_exact_match and len(scored) > MAX_CANDIDATES:
            result.skip_reason = f"Ambiguous: {len(scored)} markets match"
            return result

        # Step 6: Select best match
        best_market, best_score = scored[0]
        result.best_match = best_market
        result.match_score = best_score
        result.match_type = "exact"

        # Validate we can determine direction
        if not best_market.event_key or not best_market.event_key.yes_means:
            result.skip_reason = "Market missing yes_means polarity"
            result.best_match = None
            return result

        logger.info(
            f"Matched: '{headline[:50]}...' → '{best_market.question[:50]}...' "
            f"(score={best_score:.2f})"
        )

        return result

    def create_trade_decision(
        self,
        match_result: MatchResult,
        amount_usd: float = 100.0,
        max_spread: float = 0.05,
    ) -> Optional[TradeDecision]:
        """
        Create a trade decision from a match result.

        Args:
            match_result: Result from match()
            amount_usd: Amount to trade in USD
            max_spread: Maximum acceptable spread (default 5%)

        Returns:
            TradeDecision or None if can't trade
        """
        if not match_result.best_match or not match_result.news_event_key:
            return None

        market = match_result.best_match
        news_key = match_result.news_event_key

        # Determine direction
        direction = determine_trade_direction(news_key, market.event_key)
        if not direction:
            logger.warning("Can't determine trade direction")
            return None

        # Get token ID and price
        if direction == "YES":
            token_id = market.clob_token_id_yes
            entry_price = market.yes_price
        else:
            token_id = market.clob_token_id_no
            entry_price = market.no_price

        # Validate price info
        if entry_price is None:
            logger.warning("No price info available")
            return None

        # Calculate spread (rough estimate from indexed prices)
        spread = 0.0
        if market.yes_price and market.no_price:
            spread = 1.0 - (market.yes_price + market.no_price)

        if spread > max_spread:
            logger.warning(f"Spread too wide: {spread:.1%}")
            return None

        # Check if already priced in
        if entry_price > 0.95:
            logger.warning(f"Already priced in: {entry_price:.1%}")
            return None

        # Calculate shares
        shares = amount_usd / entry_price

        return TradeDecision(
            market_id=market.market_id,
            market_question=market.question,
            token_id=token_id,
            direction=direction,
            entry_price=entry_price,
            spread=spread,
            amount_usd=amount_usd,
            shares=shares,
            confidence=match_result.match_score,
            news_headline=match_result.news_headline,
            news_event=news_key.predicate.value if news_key.predicate else "unknown",
            market_yes_means=market.event_key.yes_means.value if market.event_key.yes_means else "unknown",
        )

    def explain_match(self, match_result: MatchResult) -> str:
        """Generate human-readable explanation of match result."""
        lines = [f"News: {match_result.news_headline}"]

        if match_result.news_event_key:
            key = match_result.news_event_key
            lines.append(f"Parsed: category={key.category.value}, "
                        f"tickers={key.tickers}, "
                        f"quarter=Q{key.period_quarter or '?'}, "
                        f"predicate={key.predicate.value if key.predicate else '?'}")

        if match_result.skip_reason:
            lines.append(f"SKIP: {match_result.skip_reason}")
        elif match_result.best_match:
            market = match_result.best_match
            lines.append(f"Match: {market.question}")
            lines.append(f"Score: {match_result.match_score:.2f}")
            if market.event_key:
                lines.append(f"Market yes_means: {market.event_key.yes_means.value if market.event_key.yes_means else '?'}")

            # Direction logic
            if match_result.news_event_key and market.event_key:
                direction = determine_trade_direction(
                    match_result.news_event_key,
                    market.event_key
                )
                if direction:
                    lines.append(f"→ Trade: BUY {direction}")

        lines.append(f"Candidates: {match_result.candidate_count}")

        return "\n".join(lines)


def match_news_to_market(
    headline: str,
    news_date: Optional[datetime] = None,
    benzinga_tickers: Optional[List[str]] = None,
    amount_usd: float = 100.0,
) -> Tuple[Optional[TradeDecision], str]:
    """
    Convenience function: Match news and create trade decision.

    Returns: (TradeDecision or None, explanation string)
    """
    matcher = NewsMarketMatcher()

    try:
        result = matcher.match(
            headline,
            news_date=news_date,
            benzinga_tickers=benzinga_tickers,
        )

        explanation = matcher.explain_match(result)

        if result.best_match:
            decision = matcher.create_trade_decision(result, amount_usd=amount_usd)
            return decision, explanation

        return None, explanation

    finally:
        matcher.close()


# Test
def _test_matcher():
    """Test the matcher with sample headlines."""
    test_cases = [
        "NVIDIA beats Q4 2024 earnings expectations",
        "Apple misses Q3 2024 revenue estimates",
        "Tesla reports EPS $0.85 vs $0.72 expected for Q4 2024",
        "Microsoft exceeds fourth quarter 2024 earnings",
        "FDA approves Pfizer's RSV vaccine",
    ]

    matcher = NewsMarketMatcher()

    # First check if we have indexed markets
    stats = matcher.indexer.get_stats()
    print(f"Index stats: {stats['total_markets']} markets, "
          f"{stats['parsed_markets']} parsed")

    if stats['total_markets'] == 0:
        print("\nNo markets indexed! Run indexer first:")
        print("  python -m src.matcher.market_indexer")
        matcher.close()
        return

    print("\n--- Testing Matcher ---\n")

    for headline in test_cases:
        print(f"Headline: {headline}")
        result = matcher.match(headline)
        print(matcher.explain_match(result))
        print()

    matcher.close()


if __name__ == "__main__":
    _test_matcher()
