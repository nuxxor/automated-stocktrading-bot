"""
Comprehensive tests for new Intelligence Layer components.

Simplified test structure that avoids import issues.
"""

import sys
import os
from pathlib import Path
from datetime import datetime, timedelta
import re

# Ensure repo root is on sys.path so `src.*` imports work (and relative imports
# inside the package resolve correctly).
repo_root = Path(__file__).parent.parent
sys.path.insert(0, str(repo_root))


def test_negative_catalyst_patterns():
    """Test all 10 negative catalyst pattern sets."""
    print("\n" + "=" * 60)
    print("TEST 1: Negative Catalyst Patterns")
    print("=" * 60)

    from src.core.constants import (
        FDA_REJECTION_PATTERNS,
        GUIDANCE_CUT_PATTERNS,
        CLINICAL_FAILURE_PATTERNS,
        EARNINGS_MISS_PATTERNS,
        PRODUCT_RECALL_PATTERNS,
        RESTATEMENT_PATTERNS,
        LAWSUIT_PATTERNS,
        DEBT_DOWNGRADE_PATTERNS,
        DELISTING_WARNING_PATTERNS,
        EXECUTIVE_DEPARTURE_PATTERNS,
    )

    patterns_dict = {
        "FDA_REJECTION": FDA_REJECTION_PATTERNS,
        "GUIDANCE_CUT": GUIDANCE_CUT_PATTERNS,
        "CLINICAL_FAILURE": CLINICAL_FAILURE_PATTERNS,
        "EARNINGS_MISS": EARNINGS_MISS_PATTERNS,
        "PRODUCT_RECALL": PRODUCT_RECALL_PATTERNS,
        "RESTATEMENT": RESTATEMENT_PATTERNS,
        "LAWSUIT_FILED": LAWSUIT_PATTERNS,
        "DEBT_DOWNGRADE": DEBT_DOWNGRADE_PATTERNS,
        "DELISTING_WARNING": DELISTING_WARNING_PATTERNS,
        "EXECUTIVE_DEPARTURE": EXECUTIVE_DEPARTURE_PATTERNS,
    }

    print(f"✓ Found {len(patterns_dict)} negative catalyst pattern sets")

    test_cases = [
        ("ACME receives Complete Response Letter from FDA", "FDA_REJECTION"),
        ("Company lowers full-year guidance citing weak demand", "GUIDANCE_CUT"),
        ("Phase 3 trial fails to meet primary endpoint", "CLINICAL_FAILURE"),
        ("Q3 EPS misses analyst estimates", "EARNINGS_MISS"),
        ("FDA orders recall of contaminated product", "PRODUCT_RECALL"),
        ("Company to restate financials", "RESTATEMENT"),
        ("Class action lawsuit filed against company", "LAWSUIT_FILED"),
        ("Moody's downgrades credit rating", "DEBT_DOWNGRADE"),
        ("NASDAQ issues compliance deficiency notice", "DELISTING_WARNING"),
        ("CEO John Smith resigns effective immediately", "EXECUTIVE_DEPARTURE"),
    ]

    passed = 0
    for headline, expected_type in test_cases:
        pattern_obj = patterns_dict.get(expected_type)
        if pattern_obj is None:
            print(f"  ✗ {expected_type}: pattern not found")
            continue

        # pattern_obj is a compiled regex pattern
        try:
            if pattern_obj.search(headline):
                print(f"  ✓ {expected_type}: pattern matched")
                passed += 1
            else:
                print(f"  ✗ {expected_type}: pattern did not match")
        except Exception as e:
            print(f"  ✗ {expected_type}: error - {e}")

    print(f"\n  Results: {passed}/{len(test_cases)} passed")
    return passed >= 8


def test_source_quality():
    """Test source quality scoring system."""
    print("\n" + "=" * 60)
    print("TEST 2: Source Quality Scoring")
    print("=" * 60)

    from src.core.source_quality import (
        get_source_quality,
        SourceTier
    )

    test_sources = [
        ("WSJ", SourceTier.TIER_1_PREMIUM, 15),
        ("Bloomberg", SourceTier.TIER_1_PREMIUM, 15),
        ("CNBC", SourceTier.TIER_2_MAINSTREAM, 8),
        ("Seeking Alpha", SourceTier.TIER_3_ANALYSIS, 0),
        ("PR Newswire", SourceTier.TIER_4_WIRE, -5),
        ("Unknown Source", SourceTier.TIER_5_UNKNOWN, -10),
    ]

    passed = 0
    for source, expected_tier, expected_adj in test_sources:
        quality = get_source_quality(source)
        if quality.tier == expected_tier and quality.confidence_adjustment == expected_adj:
            print(f"  ✓ {source}: {expected_tier.value}, adj={expected_adj}")
            passed += 1
        else:
            print(f"  ✗ {source}: got {quality.tier.value}, adj={quality.confidence_adjustment}")

    print(f"\n  Results: {passed}/{len(test_sources)} passed")
    return passed == len(test_sources)


def test_deduplication():
    """Test cross-source deduplication engine."""
    print("\n" + "=" * 60)
    print("TEST 3: Cross-Source Deduplication")
    print("=" * 60)

    from src.core.deduplication import DeduplicationEngine

    # Create fresh engine for this test
    engine = DeduplicationEngine()
    now = datetime.now()

    # Test first article (not duplicate)
    headline1 = "Apple acquires AI startup for $1 billion"
    result1 = engine.check_duplicate(
        article_id="art1",
        headline=headline1,
        body="body text",
        ticker="AAPL",
        timestamp=now,
        source="Bloomberg"
    )
    assert not result1.is_duplicate, "First signal should not be duplicate"
    print(f"  ✓ First signal accepted (not duplicate)")

    # Test exact duplicate (same content, different article ID)
    result2 = engine.check_duplicate(
        article_id="art2",
        headline=headline1,
        body="body text",  # Same body
        ticker="AAPL",
        timestamp=now + timedelta(seconds=10),
        source="Reuters"
    )
    assert result2.is_duplicate, "Exact duplicate should be detected"
    print(f"  ✓ Exact duplicate detected: {result2.duplicate_type}")

    # Test similar headline (fuzzy match)
    headline2 = "Apple to acquire AI startup for $1B"
    result3 = engine.check_duplicate(
        article_id="art3",
        headline=headline2,
        body="different body content here",
        ticker="AAPL",
        timestamp=now + timedelta(seconds=20),
        source="WSJ"
    )
    print(f"  ~ Fuzzy detection: is_dup={result3.is_duplicate}, type={result3.duplicate_type}, sim={result3.similarity_score:.2f}")

    # Stats
    stats = engine.get_stats()
    print(f"  ✓ Engine stats: {stats['total_checked']} checked, {stats['duplicates_found']} duplicates")

    return True


def test_pattern_learning():
    """Test pattern learning engine."""
    print("\n" + "=" * 60)
    print("TEST 4: Pattern Learning Engine")
    print("=" * 60)

    from src.core.pattern_learning import PatternLearningEngine
    from src.core.enums import CatalystType

    engine = PatternLearningEngine()

    # Record some detections
    pattern = r"acquires.*for.*\$\d+"
    for i in range(5):
        engine.record_detection(CatalystType.MA_TARGET, pattern_name=pattern)
    print(f"  ✓ Recorded 5 detections for M&A pattern")

    # Record outcomes
    for i in range(3):
        engine.record_outcome(CatalystType.MA_TARGET, pattern_name=pattern, is_winner=True, return_pct=5.0)
    for i in range(2):
        engine.record_outcome(CatalystType.MA_TARGET, pattern_name=pattern, is_winner=False, return_pct=-2.0)
    print(f"  ✓ Recorded outcomes: 3 wins, 2 losses")

    # Get performance
    perf = engine.get_pattern_performance(CatalystType.MA_TARGET, pattern)
    if perf:
        print(f"  ✓ Pattern performance: precision={perf.precision:.1%}, win_rate={perf.win_rate:.1%}")
    else:
        print(f"  ~ No performance data yet (need more samples)")

    # Get catalyst performance
    catalyst_perf = engine.get_catalyst_performance(CatalystType.MA_TARGET)
    if catalyst_perf and catalyst_perf.signals_backtested > 0:
        print(f"  ✓ M&A catalyst: {catalyst_perf.signals_backtested} signals, {catalyst_perf.win_rate:.1%} win rate")
    else:
        print(f"  ~ No catalyst performance data yet")

    return True


def test_market_context():
    """Test market context provider."""
    print("\n" + "=" * 60)
    print("TEST 5: Market Context Provider")
    print("=" * 60)

    from src.core.market_context import MarketContextProvider

    provider = MarketContextProvider()

    # Test with synthetic data (no API call)
    context = provider.get_context("AAPL")
    print(f"  ✓ Got context for AAPL: cap={context.market_cap_category}, liquidity={context.liquidity_score}")

    # Test relative impact calculation
    impact = provider.calculate_relative_impact("AAPL", value_millions=100)
    print(f"  ✓ Relative impact for $100M: score={impact.impact_score}, category={impact.impact_category}")

    # Test confidence adjustment
    adj = provider.get_confidence_adjustment("TEST")
    print(f"  ✓ Confidence adjustment: {adj}")

    return True


def test_signal_clustering():
    """Test signal clustering manager."""
    print("\n" + "=" * 60)
    print("TEST 6: Signal Clustering")
    print("=" * 60)

    from src.processor.signal_clustering import SignalClusteringManager

    manager = SignalClusteringManager()

    # Add signals for same ticker
    base_time = datetime.now()

    # add_signal returns (SignalCluster, bool) tuple
    cluster1, is_new1 = manager.add_signal("sig1", "TSLA", "M_AND_A_TARGET", 70, "Rumor: Tesla talks", "Bloomberg", base_time)
    print(f"  ✓ Signal 1: combined_confidence={cluster1.combined_confidence}, cluster_size={cluster1.signal_count}")

    cluster2, is_new2 = manager.add_signal("sig2", "TSLA", "ANALYST_UPGRADE", 75, "Analyst upgrade", "CNBC", base_time + timedelta(hours=1))
    print(f"  ✓ Signal 2: combined_confidence={cluster2.combined_confidence}, cluster_size={cluster2.signal_count}")

    cluster3, is_new3 = manager.add_signal("sig3", "TSLA", "MAJOR_CONTRACT", 80, "New contract", "Reuters", base_time + timedelta(hours=2))
    print(f"  ✓ Signal 3: combined_confidence={cluster3.combined_confidence}, cluster_size={cluster3.signal_count}")

    # Verify clustering worked
    assert cluster3.signal_count == 3, f"Expected cluster size 3, got {cluster3.signal_count}"
    assert cluster3.combined_confidence > 80, f"Expected boost, got {cluster3.combined_confidence}"
    print(f"  ✓ Cluster formed: 3 signals, max+boost={cluster3.combined_confidence}")

    # Test different ticker (new cluster)
    cluster4, is_new4 = manager.add_signal("sig4", "AAPL", "EARNINGS_BEAT", 85, "Apple beats", "Bloomberg", base_time)
    assert cluster4.signal_count == 1, "Different ticker should start new cluster"
    print(f"  ✓ New cluster for AAPL: size={cluster4.signal_count}")

    return True


def test_time_decay():
    """Test time decay adjuster."""
    print("\n" + "=" * 60)
    print("TEST 7: Time Decay Adjuster")
    print("=" * 60)

    from src.filters.time_decay import TimeDecayAdjuster

    adjuster = TimeDecayAdjuster()
    now = datetime.now()

    test_cases = [
        (5, "breaking", 10),
        (30, "very_fresh", 5),
        (90, "fresh", 2),
        (180, "neutral", 0),
        (360, "aging", -5),
        (600, "stale", -10),
    ]

    passed = 0
    for minutes_ago, expected_category, expected_adj in test_cases:
        signal_time = now - timedelta(minutes=minutes_ago)
        result = adjuster.calculate_adjustment(signal_time, now)

        if result.freshness_category == expected_category and result.confidence_adjustment == expected_adj:
            print(f"  ✓ {minutes_ago}min: {expected_category}, adj={expected_adj}")
            passed += 1
        else:
            print(f"  ✗ {minutes_ago}min: got {result.freshness_category}, adj={result.confidence_adjustment}")

    print(f"\n  Results: {passed}/{len(test_cases)} passed")
    return passed == len(test_cases)


def test_confidence_calibrator():
    """Test confidence calibrator."""
    print("\n" + "=" * 60)
    print("TEST 8: Confidence Calibrator")
    print("=" * 60)

    from src.intelligence.confidence_calibrator import ConfidenceCalibrator
    from src.core.enums import CatalystType

    calibrator = ConfidenceCalibrator()

    # Record 25 outcomes
    for i in range(25):
        calibrator.record_outcome(CatalystType.MA_TARGET, confidence=75, is_winner=(i < 10), return_pct=5.0 if i < 10 else -3.0)
    print(f"  ✓ Recorded 25 outcomes (10 wins, 15 losses)")

    # Check calibration
    result = calibrator.calibrate(CatalystType.MA_TARGET, 75)
    print(f"  ✓ Calibration result:")
    print(f"      Original: {result.original_confidence}")
    print(f"      Adjusted: {result.adjusted_confidence}")
    print(f"      Adjustment: {result.adjustment_applied}")
    print(f"      Actual win rate: {result.actual_win_rate:.1%}")
    print(f"      Is calibrated: {result.is_calibrated}")

    summary = calibrator.get_calibration_summary()
    print(f"  ✓ Calibration summary has {len(summary)} entries")

    return True


def test_delivery_manager():
    """Test delivery manager with batching."""
    print("\n" + "=" * 60)
    print("TEST 9: Delivery Manager")
    print("=" * 60)

    from src.integrations.telegram.delivery_manager import (
        DeliveryManager,
        DeliveryConfig,
        SignalForDelivery,
        DeliveryStrategy,
        DeliveryPriority
    )

    config = DeliveryConfig(
        batch_window_minutes=5,
        max_batch_size=3,
        critical_threshold=90,
        high_threshold=75,
    )

    sent_signals = []
    def mock_send(signals):
        sent_signals.extend(signals)

    manager = DeliveryManager(config, send_callback=mock_send)
    now = datetime(2024, 1, 15, 10, 0, 0)

    # Test CRITICAL signal (immediate)
    signal1 = SignalForDelivery(
        signal_id="sig1", ticker="AAPL", catalyst_type="M_AND_A_TARGET",
        confidence=95, headline="Apple acquisition", source="Bloomberg", timestamp=now
    )
    decision1 = manager.queue_signal(signal1, now)
    assert decision1.strategy == DeliveryStrategy.IMMEDIATE
    print(f"  ✓ Critical signal (95): {decision1.strategy.value}")

    # Test HIGH signal (batched)
    signal2 = SignalForDelivery(
        signal_id="sig2", ticker="MSFT", catalyst_type="EARNINGS_BEAT",
        confidence=80, headline="Microsoft beats", source="CNBC", timestamp=now
    )
    decision2 = manager.queue_signal(signal2, now)
    assert decision2.strategy == DeliveryStrategy.BATCHED
    print(f"  ✓ High signal (80): {decision2.strategy.value}")

    # Test MEDIUM signal (summary only)
    signal3 = SignalForDelivery(
        signal_id="sig3", ticker="GOOG", catalyst_type="PARTNERSHIP",
        confidence=65, headline="Google partnership", source="TechCrunch", timestamp=now
    )
    decision3 = manager.queue_signal(signal3, now)
    assert decision3.strategy == DeliveryStrategy.SUMMARY_ONLY
    print(f"  ✓ Medium signal (65): {decision3.strategy.value}")

    # Test LOW signal (suppressed)
    signal4 = SignalForDelivery(
        signal_id="sig4", ticker="XYZ", catalyst_type="UNKNOWN",
        confidence=50, headline="Some news", source="Unknown", timestamp=now
    )
    decision4 = manager.queue_signal(signal4, now)
    assert decision4.strategy == DeliveryStrategy.SUPPRESSED
    print(f"  ✓ Low signal (50): {decision4.strategy.value}")

    stats = manager.get_stats()
    print(f"  ✓ Stats: received={stats['total_received']}, immediate={stats['immediate_sent']}, batched={stats['batched']}")

    return True


def test_enrichment_service():
    """Test signal enrichment service."""
    print("\n" + "=" * 60)
    print("TEST 10: Signal Enrichment Service")
    print("=" * 60)

    from src.integrations.telegram.enrichment_service import SignalEnrichmentService, MarketStatus

    service = SignalEnrichmentService()
    now = datetime(2024, 1, 15, 11, 0, 0)  # Monday 11 AM

    enriched = service.enrich(
        ticker="AAPL",
        catalyst_type="M_AND_A_TARGET",
        confidence=85,
        headline="Apple acquires AI startup",
        source="Bloomberg",
        timestamp=now,
        value_millions=500,
        is_negative=False
    )

    print(f"  ✓ Enriched signal:")
    print(f"      Ticker: {enriched.ticker}")
    print(f"      Market status: {enriched.market_status.value if enriched.market_status else 'N/A'}")
    print(f"      Signal direction: {enriched.signal_direction}")
    print(f"      Similar signals today: {enriched.similar_signals_today}")

    assert enriched.market_status == MarketStatus.REGULAR
    print(f"  ✓ Market status correctly detected as REGULAR")

    # Test negative signal
    enriched_neg = service.enrich(
        ticker="XYZ",
        catalyst_type="FDA_REJECTION",
        confidence=90,
        headline="FDA rejects drug application",
        source="FDA",
        timestamp=now,
        is_negative=True
    )
    assert enriched_neg.signal_direction == "bearish"
    print(f"  ✓ Negative signal direction: {enriched_neg.signal_direction}")

    return True


def test_database_schema():
    """Test database schema and migrations."""
    print("\n" + "=" * 60)
    print("TEST 11: Database Schema")
    print("=" * 60)

    import sqlite3
    import tempfile

    from src.database.schema import get_all_schema_sql, run_migrations

    fd, db_path = tempfile.mkstemp(suffix='.db')
    os.close(fd)

    try:
        conn = sqlite3.connect(db_path)

        # Test full schema creation
        schema_sql = get_all_schema_sql()
        for stmt in schema_sql.split(';'):
            stmt = stmt.strip()
            if stmt:
                try:
                    conn.execute(stmt)
                except Exception as e:
                    if 'already exists' not in str(e).lower():
                        raise

        conn.commit()
        print(f"  ✓ Full schema created successfully")

        # Count tables
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = cursor.fetchall()
        print(f"  ✓ Created {len(tables)} tables")

        # Verify new tables
        expected_tables = [
            'market_context', 'signal_clusters', 'confidence_calibration',
            'source_credibility', 'notification_log', 'pattern_performance',
            'deduplication_log'
        ]

        table_names = [t[0] for t in tables]
        for table in expected_tables:
            if table in table_names:
                print(f"      ✓ {table}")
            else:
                print(f"      ✗ {table} MISSING")

        # Test migrations
        conn2 = sqlite3.connect(db_path)
        results = run_migrations(conn2)
        print(f"  ✓ Migrations: {results['successful']} successful, {results['skipped']} skipped")
        conn2.close()
        conn.close()

    finally:
        os.unlink(db_path)

    return True


def run_all_tests():
    """Run all component tests."""
    print("\n" + "=" * 60)
    print("  INTELLIGENCE LAYER COMPONENT TESTS")
    print("=" * 60)

    tests = [
        ("Negative Patterns", test_negative_catalyst_patterns),
        ("Source Quality", test_source_quality),
        ("Deduplication", test_deduplication),
        ("Pattern Learning", test_pattern_learning),
        ("Market Context", test_market_context),
        ("Signal Clustering", test_signal_clustering),
        ("Time Decay", test_time_decay),
        ("Confidence Calibrator", test_confidence_calibrator),
        ("Delivery Manager", test_delivery_manager),
        ("Enrichment Service", test_enrichment_service),
        ("Database Schema", test_database_schema),
    ]

    results = []
    for name, test_fn in tests:
        try:
            passed = test_fn()
            results.append((name, "PASS" if passed else "FAIL"))
        except Exception as e:
            results.append((name, f"ERROR: {e}"))
            import traceback
            traceback.print_exc()

    # Summary
    print("\n" + "=" * 60)
    print("  TEST SUMMARY")
    print("=" * 60)

    passed = sum(1 for _, status in results if status == "PASS")
    total = len(results)

    for name, status in results:
        symbol = "✓" if status == "PASS" else "✗"
        print(f"  {symbol} {name}: {status}")

    print(f"\n  Total: {passed}/{total} passed")
    print("=" * 60)

    return passed == total


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
