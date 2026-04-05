"""
Test the full news-market matching pipeline.

Uses mock market data to demonstrate the system works correctly.
"""

from datetime import datetime
from .schemas import EventKey, MarketIndex, Category, Metric, Predicate
from .news_parser import parse_news_headline, determine_trade_direction
from .market_parser import parse_market_question
from .matcher import NewsMarketMatcher


def create_mock_earnings_market(
    ticker: str,
    quarter: int,
    year: int,
    yes_means: Predicate,
    liquidity: float = 50000,
) -> MarketIndex:
    """Create a mock earnings market for testing."""

    # Generate question based on yes_means
    if yes_means == Predicate.BEAT:
        question = f"Will {ticker} beat Q{quarter} {year} earnings?"
    else:
        question = f"Will {ticker} miss Q{quarter} {year} earnings?"

    event_key = EventKey(
        category=Category.EARNINGS,
        tickers=[ticker],
        period_quarter=quarter,
        period_year=year,
        metric=Metric.OVERALL,
        yes_means=yes_means,
        parse_confidence=0.9,
    )

    return MarketIndex(
        market_id=f"mock_{ticker}_{quarter}_{year}",
        clob_token_id_yes=f"yes_{ticker}_{quarter}_{year}",
        clob_token_id_no=f"no_{ticker}_{quarter}_{year}",
        question=question,
        slug=f"will-{ticker.lower()}-beat-q{quarter}-{year}-earnings",
        event_key=event_key,
        liquidity=liquidity,
        volume_total=100000,
        active=True,
        closed=False,
        yes_price=0.65,
        no_price=0.35,
        indexed_at=datetime.now(),
        parse_success=True,
    )


def test_direction_logic():
    """Test the trade direction determination logic."""
    print("=" * 60)
    print("TRADE DIRECTION LOGIC TEST")
    print("=" * 60)

    test_cases = [
        # (news_headline, market_question, expected_direction)
        (
            "NVIDIA beats Q4 2024 earnings expectations",
            "Will NVIDIA beat Q4 2024 earnings?",
            "YES"  # News=BEAT, Market yes_means=BEAT → BUY YES
        ),
        (
            "Apple misses Q3 2024 revenue estimates",
            "Will Apple beat Q3 2024 earnings?",
            "NO"  # News=MISS, Market yes_means=BEAT → BUY NO
        ),
        (
            "Tesla exceeds Q1 2025 EPS expectations",
            "Will Tesla miss Q1 2025 earnings?",
            "NO"  # News=BEAT, Market yes_means=MISS → BUY NO
        ),
        (
            "Microsoft falls short of Q4 2024 guidance",
            "Will Microsoft miss Q4 2024 earnings?",
            "YES"  # News=MISS, Market yes_means=MISS → BUY YES
        ),
    ]

    all_passed = True
    for news, market_q, expected in test_cases:
        news_key = parse_news_headline(news)
        market_key = parse_market_question(market_q)

        direction = determine_trade_direction(news_key, market_key)

        status = "✓" if direction == expected else "✗"
        if direction != expected:
            all_passed = False

        print(f"\n{status} News: \"{news}\"")
        print(f"  News predicate: {news_key.predicate.value}")
        print(f"  Market: \"{market_q}\"")
        print(f"  Market yes_means: {market_key.yes_means.value}")
        print(f"  Expected: BUY {expected}")
        print(f"  Got: BUY {direction}")

    print("\n" + "=" * 60)
    print(f"Direction logic: {'ALL PASSED' if all_passed else 'SOME FAILED'}")
    print("=" * 60)
    return all_passed


def test_parser_extraction():
    """Test that parsers extract correct information."""
    print("\n" + "=" * 60)
    print("PARSER EXTRACTION TEST")
    print("=" * 60)

    news_tests = [
        ("NVIDIA beats Q4 2024 earnings", "NVDA", 4, 2024, Predicate.BEAT),
        ("Apple reports Q3 earnings miss", "AAPL", 3, None, Predicate.MISS),
        ("Tesla exceeds first quarter 2025 EPS estimates", "TSLA", 1, 2025, Predicate.BEAT),
        ("Microsoft Q4 revenue below expectations", "MSFT", 4, None, Predicate.MISS),
        ("Amazon tops Q2 2024 earnings", "AMZN", 2, 2024, Predicate.BEAT),
    ]

    all_passed = True
    for headline, expected_ticker, expected_q, expected_y, expected_pred in news_tests:
        key = parse_news_headline(headline)

        ticker_match = expected_ticker in key.tickers if key else False
        q_match = key.period_quarter == expected_q if key else False
        y_match = (expected_y is None or key.period_year == expected_y) if key else False
        pred_match = key.predicate == expected_pred if key else False

        passed = ticker_match and q_match and y_match and pred_match
        if not passed:
            all_passed = False

        status = "✓" if passed else "✗"
        print(f"\n{status} \"{headline}\"")
        print(f"  Tickers: {key.tickers if key else 'N/A'} (expected: {expected_ticker})")
        print(f"  Quarter: Q{key.period_quarter if key else '?'} (expected: Q{expected_q})")
        print(f"  Year: {key.period_year if key else 'N/A'} (expected: {expected_y})")
        print(f"  Predicate: {key.predicate.value if key and key.predicate else 'N/A'} (expected: {expected_pred.value})")

    print("\n" + "=" * 60)
    print(f"Parser extraction: {'ALL PASSED' if all_passed else 'SOME FAILED'}")
    print("=" * 60)
    return all_passed


def test_match_scoring():
    """Test EventKey matching and scoring."""
    print("\n" + "=" * 60)
    print("MATCH SCORING TEST")
    print("=" * 60)

    # Create a news EventKey
    news_key = EventKey(
        category=Category.EARNINGS,
        tickers=["NVDA"],
        period_quarter=4,
        period_year=2024,
        predicate=Predicate.BEAT,
        parse_confidence=0.9,
    )

    # Create market EventKeys with varying match quality
    markets = [
        ("NVDA Q4 2024 beat", EventKey(
            category=Category.EARNINGS,
            tickers=["NVDA"],
            period_quarter=4,
            period_year=2024,
            yes_means=Predicate.BEAT,
        ), True, 0.9),
        ("NVDA Q4 2024 miss", EventKey(
            category=Category.EARNINGS,
            tickers=["NVDA"],
            period_quarter=4,
            period_year=2024,
            yes_means=Predicate.MISS,
        ), True, 0.9),  # Still matches (different yes_means doesn't affect matching)
        ("NVDA Q3 2024", EventKey(
            category=Category.EARNINGS,
            tickers=["NVDA"],
            period_quarter=3,  # Different quarter
            period_year=2024,
            yes_means=Predicate.BEAT,
        ), False, 0.0),
        ("AAPL Q4 2024", EventKey(
            category=Category.EARNINGS,
            tickers=["AAPL"],  # Different ticker
            period_quarter=4,
            period_year=2024,
            yes_means=Predicate.BEAT,
        ), False, 0.0),
        ("FDA Approval", EventKey(
            category=Category.FDA,  # Different category
            tickers=["NVDA"],
            yes_means=Predicate.APPROVE,
        ), False, 0.0),
    ]

    all_passed = True
    print(f"\nNews: NVDA beats Q4 2024 earnings\n")

    for desc, market_key, should_match, min_score in markets:
        matches = news_key.matches(market_key)
        score = news_key.get_match_score(market_key)

        passed = (matches == should_match) and (score >= min_score if should_match else score == 0)
        if not passed:
            all_passed = False

        status = "✓" if passed else "✗"
        print(f"{status} Market: {desc}")
        print(f"  matches(): {matches} (expected: {should_match})")
        print(f"  score: {score:.2f} (min: {min_score})")

    print("\n" + "=" * 60)
    print(f"Match scoring: {'ALL PASSED' if all_passed else 'SOME FAILED'}")
    print("=" * 60)
    return all_passed


def test_trade_decision():
    """Test full trade decision creation."""
    print("\n" + "=" * 60)
    print("TRADE DECISION TEST")
    print("=" * 60)

    # Create mock market
    market = create_mock_earnings_market("NVDA", 4, 2024, Predicate.BEAT, liquidity=100000)

    # Simulated news
    news_cases = [
        ("NVIDIA beats Q4 2024 earnings", "YES", 0.65),
        ("NVIDIA misses Q4 2024 expectations", "NO", 0.35),
    ]

    for headline, expected_dir, expected_price in news_cases:
        news_key = parse_news_headline(headline)

        direction = determine_trade_direction(news_key, market.event_key)

        # Determine token and price
        if direction == "YES":
            token_id = market.clob_token_id_yes
            entry_price = market.yes_price
        else:
            token_id = market.clob_token_id_no
            entry_price = market.no_price

        amount_usd = 100
        shares = amount_usd / entry_price

        print(f"\nNews: \"{headline}\"")
        print(f"  News says: {news_key.predicate.value}")
        print(f"  Market yes_means: {market.event_key.yes_means.value}")
        print(f"  → Direction: BUY {direction} (expected: {expected_dir})")
        print(f"  → Token: {token_id}")
        print(f"  → Entry: ${entry_price:.2f} (expected: ${expected_price:.2f})")
        print(f"  → Amount: ${amount_usd} = {shares:.2f} shares")

        status = "✓" if direction == expected_dir else "✗"
        print(f"  {status} {'PASSED' if direction == expected_dir else 'FAILED'}")

    print("\n" + "=" * 60)


def run_all_tests():
    """Run all pipeline tests."""
    print("\n" + "#" * 60)
    print("#  NEWS-MARKET MATCHING PIPELINE TEST")
    print("#" * 60)

    results = []
    results.append(("Direction Logic", test_direction_logic()))
    results.append(("Parser Extraction", test_parser_extraction()))
    results.append(("Match Scoring", test_match_scoring()))
    test_trade_decision()  # This one doesn't return pass/fail

    print("\n" + "#" * 60)
    print("#  SUMMARY")
    print("#" * 60)

    all_passed = all(r[1] for r in results)
    for name, passed in results:
        status = "✓ PASS" if passed else "✗ FAIL"
        print(f"  {status}: {name}")

    print("\n" + "#" * 60)
    print(f"#  OVERALL: {'ALL TESTS PASSED' if all_passed else 'SOME TESTS FAILED'}")
    print("#" * 60)

    return all_passed


if __name__ == "__main__":
    run_all_tests()
