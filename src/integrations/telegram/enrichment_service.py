"""
Signal Enrichment Service.

Adds context and metadata to signals before delivery:
- Historical catalyst performance (win rate, avg return)
- Market status (pre-market, regular, after-hours)
- Similar signals count
- Relative impact information
- Time freshness indicator
"""

from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Dict, Optional, List
from enum import Enum

from ...core.enums import CatalystType, CATALYST_PRIORITY
from ...core.market_context import get_market_context_provider, MarketContext
from ...core.pattern_learning import get_pattern_learning_engine
from ...filters.time_decay import get_time_decay_adjuster


class MarketStatus(Enum):
    """Current market status"""
    PRE_MARKET = "pre_market"      # 4:00 AM - 9:30 AM ET
    REGULAR = "regular"            # 9:30 AM - 4:00 PM ET
    AFTER_HOURS = "after_hours"    # 4:00 PM - 8:00 PM ET
    CLOSED = "closed"              # Weekend or overnight


@dataclass
class EnrichedSignal:
    """Signal with enriched context"""
    # Original signal data
    ticker: str
    catalyst_type: str
    confidence: int
    headline: str
    source: str
    timestamp: datetime

    # Market context
    market_cap_millions: Optional[float] = None
    market_cap_category: Optional[str] = None
    liquidity_score: Optional[int] = None
    sector: Optional[str] = None

    # Historical performance
    historical_win_rate: Optional[float] = None
    historical_avg_return: Optional[float] = None
    catalyst_reliability: Optional[int] = None  # From CATALYST_PRIORITY

    # Timing context
    market_status: Optional[MarketStatus] = None
    freshness: Optional[str] = None  # 'breaking', 'fresh', 'stale'
    time_decay_adjustment: int = 0

    # Aggregation context
    similar_signals_today: int = 0
    is_cluster_member: bool = False
    cluster_size: int = 1

    # Relative impact (if value available)
    relative_impact_score: Optional[int] = None
    relative_impact_category: Optional[str] = None

    # Signal direction
    is_negative: bool = False
    signal_direction: str = "bullish"

    def to_dict(self) -> Dict:
        """Convert to dictionary"""
        return {
            'ticker': self.ticker,
            'catalyst_type': self.catalyst_type,
            'confidence': self.confidence,
            'headline': self.headline,
            'source': self.source,
            'timestamp': self.timestamp.isoformat(),
            'market_cap_millions': self.market_cap_millions,
            'market_cap_category': self.market_cap_category,
            'liquidity_score': self.liquidity_score,
            'sector': self.sector,
            'historical_win_rate': self.historical_win_rate,
            'historical_avg_return': self.historical_avg_return,
            'catalyst_reliability': self.catalyst_reliability,
            'market_status': self.market_status.value if self.market_status else None,
            'freshness': self.freshness,
            'time_decay_adjustment': self.time_decay_adjustment,
            'similar_signals_today': self.similar_signals_today,
            'is_cluster_member': self.is_cluster_member,
            'cluster_size': self.cluster_size,
            'relative_impact_score': self.relative_impact_score,
            'relative_impact_category': self.relative_impact_category,
            'is_negative': self.is_negative,
            'signal_direction': self.signal_direction
        }


class SignalEnrichmentService:
    """
    Enriches signals with context for better decision making.

    Adds:
    - Market context (cap, liquidity, sector)
    - Historical performance data
    - Market timing information
    - Signal clustering context
    """

    # Market hours (US Eastern Time - simplified)
    PRE_MARKET_START = time(4, 0)
    MARKET_OPEN = time(9, 30)
    MARKET_CLOSE = time(16, 0)
    AFTER_HOURS_END = time(20, 0)

    def __init__(self):
        """Initialize enrichment service"""
        self._daily_signal_counts: Dict[str, int] = {}
        self._last_reset_date: Optional[datetime] = None

    def enrich(
        self,
        ticker: str,
        catalyst_type: str,
        confidence: int,
        headline: str,
        source: str = '',
        timestamp: Optional[datetime] = None,
        value_millions: Optional[float] = None,
        is_negative: bool = False,
        cluster_size: int = 1
    ) -> EnrichedSignal:
        """
        Enrich a signal with context.

        Args:
            ticker: Stock ticker
            catalyst_type: Catalyst type string
            confidence: Confidence score
            headline: Signal headline
            source: News source
            timestamp: Signal timestamp
            value_millions: Deal/contract value (if available)
            is_negative: Whether this is a negative/warning signal
            cluster_size: Number of signals in cluster

        Returns:
            EnrichedSignal with added context
        """
        if timestamp is None:
            timestamp = datetime.now()

        # Reset daily counts if new day
        self._check_daily_reset(timestamp)

        # Create enriched signal
        enriched = EnrichedSignal(
            ticker=ticker,
            catalyst_type=catalyst_type,
            confidence=confidence,
            headline=headline,
            source=source,
            timestamp=timestamp,
            is_negative=is_negative,
            signal_direction='bearish' if is_negative else 'bullish',
            cluster_size=cluster_size,
            is_cluster_member=cluster_size > 1
        )

        # Add market context
        self._add_market_context(enriched, value_millions)

        # Add historical performance
        self._add_historical_performance(enriched)

        # Add timing context
        self._add_timing_context(enriched, timestamp)

        # Update and add signal count
        self._update_signal_count(ticker)
        enriched.similar_signals_today = self._daily_signal_counts.get(ticker, 0)

        return enriched

    def _add_market_context(
        self,
        signal: EnrichedSignal,
        value_millions: Optional[float]
    ):
        """Add market cap, liquidity, and relative impact"""
        try:
            provider = get_market_context_provider()
            context = provider.get_context(signal.ticker)

            signal.market_cap_millions = context.market_cap_millions
            signal.market_cap_category = context.market_cap_category
            signal.liquidity_score = context.liquidity_score
            signal.sector = context.sector

            # Calculate relative impact if value provided
            if value_millions and value_millions > 0:
                impact = provider.calculate_relative_impact(
                    signal.ticker, value_millions
                )
                signal.relative_impact_score = impact.impact_score
                signal.relative_impact_category = impact.impact_category

        except Exception:
            pass  # Keep defaults on error

    def _add_historical_performance(self, signal: EnrichedSignal):
        """Add historical win rate and reliability"""
        try:
            # Get catalyst reliability from priority
            try:
                catalyst = CatalystType(signal.catalyst_type)
                signal.catalyst_reliability = abs(
                    CATALYST_PRIORITY.get(catalyst, 0)
                )
            except ValueError:
                pass

            # Get learned performance
            engine = get_pattern_learning_engine()
            try:
                catalyst = CatalystType(signal.catalyst_type)
                perf = engine.get_catalyst_performance(catalyst)
                if perf and perf.signals_backtested > 0:
                    signal.historical_win_rate = perf.win_rate
                    signal.historical_avg_return = perf.avg_return_pct
            except (ValueError, AttributeError):
                pass

        except Exception:
            pass

    def _add_timing_context(self, signal: EnrichedSignal, timestamp: datetime):
        """Add market status and freshness"""
        # Market status
        signal.market_status = self._get_market_status(timestamp)

        # Time freshness
        try:
            adjuster = get_time_decay_adjuster()
            result = adjuster.calculate_adjustment(timestamp)
            signal.freshness = result.freshness_category
            signal.time_decay_adjustment = result.confidence_adjustment
        except Exception:
            signal.freshness = 'unknown'

    def _get_market_status(self, timestamp: datetime) -> MarketStatus:
        """Determine market status based on time"""
        # Check if weekend
        if timestamp.weekday() >= 5:
            return MarketStatus.CLOSED

        current_time = timestamp.time()

        if current_time < self.PRE_MARKET_START:
            return MarketStatus.CLOSED
        elif current_time < self.MARKET_OPEN:
            return MarketStatus.PRE_MARKET
        elif current_time < self.MARKET_CLOSE:
            return MarketStatus.REGULAR
        elif current_time < self.AFTER_HOURS_END:
            return MarketStatus.AFTER_HOURS
        else:
            return MarketStatus.CLOSED

    def _check_daily_reset(self, timestamp: datetime):
        """Reset daily counts if new day"""
        today = timestamp.date()

        if self._last_reset_date != today:
            self._daily_signal_counts.clear()
            self._last_reset_date = today

    def _update_signal_count(self, ticker: str):
        """Increment daily signal count for ticker"""
        ticker = ticker.upper()
        self._daily_signal_counts[ticker] = (
            self._daily_signal_counts.get(ticker, 0) + 1
        )

    def get_signal_counts(self) -> Dict[str, int]:
        """Get daily signal counts by ticker"""
        return self._daily_signal_counts.copy()


# Global instance
_default_service: Optional[SignalEnrichmentService] = None


def get_enrichment_service() -> SignalEnrichmentService:
    """Get or create the default enrichment service"""
    global _default_service
    if _default_service is None:
        _default_service = SignalEnrichmentService()
    return _default_service


def enrich_signal(
    ticker: str,
    catalyst_type: str,
    confidence: int,
    headline: str,
    **kwargs
) -> EnrichedSignal:
    """Quick function to enrich a signal"""
    service = get_enrichment_service()
    return service.enrich(
        ticker=ticker,
        catalyst_type=catalyst_type,
        confidence=confidence,
        headline=headline,
        **kwargs
    )
