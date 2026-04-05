"""
Main signal processor - orchestrates detection and filtering.

Enhanced with:
- Cross-source deduplication (exact, fuzzy, semantic)
- Signal clustering (same ticker + time window)
- Market context enrichment
- Source quality scoring
- Time decay adjustment
- Confidence calibration
"""

import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

from ..core.enums import CatalystType, CATALYST_PRIORITY
from ..core.models import StockSignal, ProcessingStats
from ..detectors import get_all_detectors, BaseDetector
from ..extractors.ticker_extractor import extract_tickers
from ..filters.false_positive_filter import FalsePositiveFilter
from ..filters.confidence_scorer import ConfidenceScorer

logger = logging.getLogger(__name__)


class StockSignalProcessor:
    """
    Main signal detection and filtering engine.

    Coordinates:
    - Ticker extraction
    - False positive filtering
    - Catalyst detection (via detector modules)
    - Confidence scoring
    - Signal deduplication (exact + fuzzy + semantic)
    - Signal clustering
    - Market context enrichment
    """

    def __init__(self, enable_intelligence: bool = True):
        """
        Initialize signal processor.

        Args:
            enable_intelligence: Enable intelligence layer (clustering, calibration, etc.)
        """
        self.detectors: List[BaseDetector] = get_all_detectors()
        self.fp_filter = FalsePositiveFilter()
        self.scorer = ConfidenceScorer()
        self.processed_signals: Set[str] = set()
        self.stats = ProcessingStats()
        self.enable_intelligence = enable_intelligence

        # Intelligence layer components (lazy loaded)
        self._deduplicator = None
        self._clustering_manager = None
        self._market_context_provider = None

    def process_news(
        self,
        headline: str,
        body: str = "",
        url: Optional[str] = None,
        tickers: Optional[List[str]] = None,
        source: str = '',
        timestamp: Optional[datetime] = None,
        article_id: Optional[str] = None,
    ) -> Optional[StockSignal]:
        """
        Main entry point: analyze news and return signal if valid.

        Args:
            headline: News headline
            body: News body text
            url: Source URL (optional)
            tickers: Pre-extracted tickers from API (optional, e.g. from Benzinga)
            source: News source name (for quality scoring)
            timestamp: News timestamp (for time decay)

        Returns:
            StockSignal if valid catalyst detected, None otherwise
        """
        self.stats.increment('total_processed')
        full_text = f"{headline} {body}"
        if timestamp is None:
            timestamp = datetime.now(timezone.utc)
        elif timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)

        # Step 1: Extract tickers (use pre-extracted if provided)
        if tickers:
            # Use pre-extracted tickers from API (e.g., Benzinga)
            seen = set()
            final_tickers = []
            for t in tickers:
                symbol = str(t or "").strip().upper()
                if not symbol or symbol in seen:
                    continue
                seen.add(symbol)
                final_tickers.append(symbol)
        else:
            # Fallback: extract from text
            final_tickers = extract_tickers(full_text)

        if not final_tickers:
            logger.debug("No tickers found, skipping")
            return None

        # Step 1.5: Max ticker limit (>3 tickers = likely general market news)
        MAX_TICKERS_FOR_SPECIFIC_CATALYST = 3
        if len(final_tickers) > MAX_TICKERS_FOR_SPECIFIC_CATALYST:
            self.stats.increment('too_many_tickers_filtered')
            logger.info(
                f"Too many tickers ({len(final_tickers)}) - likely general news: {headline[:60]}"
            )
            return None

        # Step 2: False positive filter
        if self.fp_filter.is_false_positive(headline, body):
            self.stats.increment('false_positives_filtered')
            logger.info(f"False positive filtered: {headline[:80]}")
            return None

        # Step 3: Cross-source deduplication (fuzzy matching)
        if self.enable_intelligence:
            is_dup, dup_type = self._check_fuzzy_duplicate(
                article_id=article_id or url or headline,
                headline=headline,
                body=body,
                ticker=final_tickers[0],
                timestamp=timestamp,
                source=source,
            )
            if is_dup:
                self.stats.increment('fuzzy_duplicates_filtered')
                logger.info(f"Fuzzy duplicate ({dup_type}) blocked: {headline[:80]}")
                return None

        # Step 4: Detect catalyst type
        detector, catalyst_type, details = self._detect_catalyst(headline, body)

        if catalyst_type == CatalystType.UNKNOWN:
            logger.debug(f"No catalyst detected: {headline[:80]}")
            return None

        # Step 4.25: For multi-ticker headlines, try to infer the "subject" ticker.
        # If we can't disambiguate for single-subject catalysts, skip the signal to avoid trading the wrong ticker.
        if len(final_tickers) > 1 and 'preferred_ticker' not in details and detector:
            try:
                preferred = detector.select_preferred_ticker(
                    headline=headline,
                    body=body,
                    tickers=final_tickers,
                    details=details,
                )
            except Exception:
                preferred = None

            if preferred and preferred in final_tickers:
                details['preferred_ticker'] = preferred
            else:
                single_subject_types = {
                    CatalystType.EARNINGS_BEAT,
                    CatalystType.ANALYST_UPGRADE,
                    CatalystType.MA_TARGET,
                    CatalystType.FDA_APPROVAL,
                    CatalystType.FDA_DESIGNATION,
                    CatalystType.CLINICAL_POSITIVE,
                    CatalystType.MAJOR_CONTRACT,
                    CatalystType.BUYBACK,
                    CatalystType.DIVIDEND,
                    CatalystType.INDEX_ADDITION,
                    CatalystType.UPLISTING,
                    CatalystType.ACTIVIST_13D,
                    CatalystType.FUNDING_RAISE,
                }
                if catalyst_type in single_subject_types:
                    self.stats.increment('ambiguous_multi_ticker_filtered')
                    logger.info(f"Ambiguous multi-ticker {catalyst_type.value} blocked: {headline[:80]}")
                    return None

        # Step 4.5: Reorder tickers if detector identified a preferred ticker
        # This ensures the correct company is traded (e.g., contractor vs customer)
        preferred_ticker = details.get('preferred_ticker')
        if preferred_ticker and preferred_ticker in final_tickers:
            # Move preferred ticker to front
            final_tickers = [preferred_ticker] + [t for t in final_tickers if t != preferred_ticker]
            logger.debug(f"Reordered tickers, preferred: {preferred_ticker}")

        # Step 5: Build signal with enhanced scoring
        signal = self._build_signal(
            catalyst_type=catalyst_type,
            tickers=final_tickers,
            headline=headline,
            body=body,
            url=url,
            details=details,
            source=source,
            timestamp=timestamp,
        )

        # Step 6: Exact hash deduplication
        signal_hash = signal.create_hash()
        if signal_hash in self.processed_signals:
            logger.info(f"Duplicate signal blocked: {headline[:80]}")
            return None

        self.processed_signals.add(signal_hash)
        signal.signal_hash = signal_hash

        # Step 7: Signal clustering (enhance confidence if multiple signals)
        if self.enable_intelligence:
            cluster_info = self._add_to_cluster(signal, final_tickers[0], catalyst_type)
            if cluster_info:
                signal.cluster_id = cluster_info.get('cluster_id')
                cluster_boost = cluster_info.get('confidence_boost', 0)
                if cluster_boost > 0:
                    signal.confidence = min(100, signal.confidence + cluster_boost)
                    logger.info(f"Cluster boost +{cluster_boost} applied: {headline[:50]}")

        # Step 8: Market context enrichment
        if self.enable_intelligence:
            self._enrich_market_context(signal, final_tickers[0], details)

        # Update stats
        self.stats.increment('signals_generated')
        self.stats.record_catalyst(catalyst_type)

        logger.info(
            f"SIGNAL: {catalyst_type.value} | "
            f"{', '.join(final_tickers)} | Conf: {signal.confidence}"
        )

        return signal

    async def process_news_async(
        self,
        headline: str,
        body: str = "",
        url: Optional[str] = None,
        tickers: Optional[List[str]] = None,
        source: str = '',
        timestamp: Optional[datetime] = None,
        article_id: Optional[str] = None,
    ) -> Optional[StockSignal]:
        """
        Async version of process_news.

        For now, just wraps the sync version.
        Can be enhanced later for async database operations.
        """
        return self.process_news(headline, body, url, tickers, source, timestamp, article_id)

    def _detect_catalyst(
        self,
        headline: str,
        body: str
    ) -> tuple[Optional[BaseDetector], CatalystType, Dict]:
        """
        Run all detectors and return the first match.

        Detectors are checked in priority order.
        """
        for detector in self.detectors:
            try:
                is_match, details = detector.detect(headline, body)
                if is_match:
                    return detector, detector.catalyst_type, details
            except Exception as e:
                logger.error(f"Detector {detector} error: {e}")
                continue

        return None, CatalystType.UNKNOWN, {}

    def _build_signal(
        self,
        catalyst_type: CatalystType,
        tickers: List[str],
        headline: str,
        body: str,
        url: Optional[str],
        details: Dict,
        source: str = '',
        timestamp: Optional[datetime] = None
    ) -> StockSignal:
        """Build signal with confidence scoring"""
        full_text = f"{headline} {body}"

        # Get value for impact calculation
        value_millions = (
            details.get('deal_value_millions') or
            details.get('contract_value_millions') or
            details.get('buyback_value_millions')
        )

        # Calculate enhanced confidence (includes source quality, time decay, calibration)
        if self.enable_intelligence and (source or timestamp or value_millions):
            conf_result = self.scorer.calculate_enhanced_confidence(
                catalyst_type=catalyst_type,
                headline=headline,
                body=body,
                details=details,
                source=source,
                timestamp=timestamp,
                ticker=tickers[0] if tickers else None,
                value_millions=value_millions
            )
            confidence = conf_result['final_confidence']
            source_tier = conf_result.get('source_tier')
            source_credibility = conf_result.get('source_credibility')
            time_decay_adjustment = conf_result.get('time_adjustment', 0)
            calibration_adjustment = conf_result.get('calibration_adjustment', 0)
        else:
            # Basic confidence calculation
            confidence = self.scorer.calculate_confidence(
                catalyst_type, headline, body, details
            )
            source_tier = None
            source_credibility = None
            time_decay_adjustment = 0
            calibration_adjustment = 0

        # Get timing flags
        timing_flags = self.scorer.get_timing_flags(full_text)

        # Get quality flags
        quality_flags = self.scorer.get_quality_flags(full_text)

        # Determine signal direction (bullish/bearish)
        priority = CATALYST_PRIORITY.get(catalyst_type, 0)
        signal_direction = 'bearish' if priority < 0 else 'bullish'

        # Build signal
        signal = StockSignal(
            catalyst_type=catalyst_type,
            tickers=tickers,
            headline=headline,
            confidence=confidence,
            priority=abs(priority),  # Store absolute priority
            timestamp=timestamp,
            url=url,
            body_snippet=body[:200] if body else None,
            source=source,
            has_specific_numbers=quality_flags['has_specific_numbers'],
            has_certainty_language=quality_flags['has_certainty_language'],
            has_vague_language=quality_flags['has_vague_language'],
            is_premarket=timing_flags['is_premarket'],
            is_afterhours=timing_flags['is_afterhours'],
            signal_direction=signal_direction,
            source_tier=source_tier,
            source_credibility=source_credibility,
            time_decay_adjustment=time_decay_adjustment,
            calibration_adjustment=calibration_adjustment
        )

        # Copy detail fields to signal
        self._apply_details(signal, details)

        return signal

    def _apply_details(self, signal: StockSignal, details: Dict) -> None:
        """Apply extracted details to signal"""
        detail_mappings = {
            'deal_value_millions': 'deal_value_millions',
            'earnings_beat_pct': 'earnings_beat_pct',
            'contract_value_millions': 'contract_value_millions',
            'buyback_value_millions': 'buyback_value_millions',
            'analyst_firm': 'analyst_firm',
            'price_target': 'price_target',
            'eps_actual': 'eps_actual',
            'eps_expected': 'eps_expected',
            'revenue_beat_pct': 'revenue_beat_pct',
            'index': 'index_name',
            'index_name': 'index_name',
            'dividend_per_share': 'dividend_per_share',
            'stake_percentage': 'stake_percentage',
            'fda_event': 'fda_event',
            'is_earnings_beat': 'is_earnings_beat'
        }

        for detail_key, signal_attr in detail_mappings.items():
            if detail_key in details:
                setattr(signal, signal_attr, details[detail_key])

    def get_stats(self) -> Dict:
        """Return processing statistics"""
        return self.stats.to_dict()

    def reset_stats(self) -> None:
        """Reset processing statistics"""
        self.stats = ProcessingStats()

    def clear_dedup_cache(self) -> None:
        """Clear deduplication cache"""
        self.processed_signals.clear()

    def set_dedup_cache_from_db(self, hashes: List[str]) -> None:
        """Populate dedup cache from database"""
        self.processed_signals = set(hashes)

    # ========================================
    # Intelligence Layer Helper Methods
    # ========================================

    def _get_deduplicator(self):
        """Lazy load deduplicator"""
        if self._deduplicator is None:
            try:
                from ..core.deduplication import get_deduplication_engine
                self._deduplicator = get_deduplication_engine()
            except ImportError:
                logger.warning("Deduplication module not available")
        return self._deduplicator

    def _get_clustering_manager(self):
        """Lazy load clustering manager"""
        if self._clustering_manager is None:
            try:
                from .signal_clustering import get_clustering_manager
                self._clustering_manager = get_clustering_manager()
            except ImportError:
                logger.warning("Signal clustering module not available")
        return self._clustering_manager

    def _get_market_context_provider(self):
        """Lazy load market context provider"""
        if self._market_context_provider is None:
            try:
                from ..core.market_context import get_market_context_provider
                self._market_context_provider = get_market_context_provider()
            except ImportError:
                logger.warning("Market context module not available")
        return self._market_context_provider

    def _check_fuzzy_duplicate(
        self,
        article_id: str,
        headline: str,
        body: str,
        ticker: str,
        timestamp: datetime,
        source: str = '',
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if headline is a fuzzy duplicate.

        Args:
            article_id: Unique identifier for this article
            headline: News headline
            body: News body
            ticker: Primary ticker
            timestamp: Article publication time
            source: News source name

        Returns:
            Tuple of (is_duplicate, match_type)
        """
        deduplicator = self._get_deduplicator()
        if not deduplicator:
            return False, None

        try:
            result = deduplicator.check_duplicate(
                article_id=str(article_id),
                headline=headline,
                body=body or "",
                ticker=ticker,
                timestamp=timestamp,
                source=source or "",
            )
            return result.is_duplicate, result.duplicate_type if result.is_duplicate else None
        except Exception as e:
            logger.debug(f"Deduplication check failed: {e}")
            return False, None

    def _add_to_cluster(
        self,
        signal: StockSignal,
        ticker: str,
        catalyst_type: CatalystType
    ) -> Optional[Dict]:
        """
        Add signal to cluster and get boost info.

        Args:
            signal: The signal to add
            ticker: Primary ticker
            catalyst_type: Catalyst type

        Returns:
            Dict with cluster_id and confidence_boost, or None
        """
        manager = self._get_clustering_manager()
        if not manager:
            return None

        try:
            cluster, is_new = manager.add_signal(
                signal_id=signal.signal_hash or signal.create_hash(),
                ticker=ticker,
                catalyst_type=catalyst_type.value,
                confidence=signal.confidence,
                headline=signal.headline,
                source=signal.source,
                timestamp=signal.timestamp,
            )

            if cluster:
                combined_conf = getattr(cluster, "combined_confidence", None)
                confidence_boost = 0
                if not is_new and isinstance(combined_conf, int):
                    confidence_boost = max(0, combined_conf - signal.confidence)
                return {
                    'cluster_id': getattr(cluster, "cluster_id", None),
                    'confidence_boost': confidence_boost,
                    'signal_count': cluster.signal_count,
                }
        except Exception as e:
            logger.debug(f"Clustering failed: {e}")

        return None

    def _enrich_market_context(
        self,
        signal: StockSignal,
        ticker: str,
        details: Dict
    ) -> None:
        """
        Enrich signal with market context.

        Args:
            signal: Signal to enrich
            ticker: Primary ticker
            details: Extracted details
        """
        provider = self._get_market_context_provider()
        if not provider:
            return

        try:
            context = provider.get_context(ticker)

            # Add market context to signal
            signal.market_cap_millions = context.market_cap_millions

            # Calculate relative impact if value available
            value_millions = (
                details.get('deal_value_millions') or
                details.get('contract_value_millions') or
                details.get('buyback_value_millions')
            )

            if value_millions and value_millions > 0:
                impact = provider.calculate_relative_impact(ticker, value_millions)
                signal.relative_impact_score = impact.impact_score

        except Exception as e:
            logger.debug(f"Market context enrichment failed: {e}")
