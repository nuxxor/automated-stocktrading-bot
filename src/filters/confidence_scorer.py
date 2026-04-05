"""
Confidence scoring for signals.

Enhanced with:
- Source quality scoring (Tier 1-5)
- Time decay adjustment (breaking news bonus, stale penalty)
- Adaptive confidence calibration (learning from backtest results)
- Market context relative impact scoring
"""

import re
from datetime import datetime
from typing import Dict, Optional, Tuple

from ..core.enums import CatalystType, CATALYST_PRIORITY
from ..core.constants import (
    CERTAINTY_PATTERNS,
    VAGUE_PATTERNS,
    PREMARKET_PATTERN,
    AFTERHOURS_PATTERN,
    IDIQ_PATTERN
)
from ..extractors.number_extractor import extract_dollar_amounts, extract_percentages


class ConfidenceScorer:
    """
    Calculate confidence scores for signals.

    Base confidence comes from catalyst type priority.
    Adjustments are made based on:
    - Presence of specific numbers (+10)
    - Certainty language (+10)
    - Vague language (-15)
    - Missing body text (-20)
    - Pre-market/after-hours timing (+5)
    - Catalyst-specific factors
    """

    # Catalyst types where headline alone is sufficient
    HEADLINE_SUFFICIENT_TYPES = {
        CatalystType.MA_TARGET,
        CatalystType.MA_ACQUIRER,
        CatalystType.INDEX_ADDITION,
        CatalystType.ACTIVIST_13D,
        CatalystType.BUYBACK,
        CatalystType.DIVIDEND,
        CatalystType.UPLISTING
    }

    def calculate_confidence(
        self,
        catalyst_type: CatalystType,
        headline: str,
        body: str,
        details: Dict
    ) -> int:
        """
        Calculate confidence score for a signal.

        Args:
            catalyst_type: Type of catalyst detected
            headline: News headline
            body: News body text
            details: Extracted details from detector

        Returns:
            Confidence score (0-100)
        """
        full_text = f"{headline} {body}"

        # Base confidence from catalyst priority
        base_confidence = CATALYST_PRIORITY.get(catalyst_type, 0)
        adjustments = 0

        # +10: Specific numbers
        has_numbers = bool(
            extract_dollar_amounts(full_text) or
            extract_percentages(full_text)
        )
        if has_numbers:
            adjustments += 10

        # +10: Certainty language
        has_certainty = bool(CERTAINTY_PATTERNS.search(full_text))
        if has_certainty:
            adjustments += 10

        # -15: Vague language
        has_vague = bool(VAGUE_PATTERNS.search(full_text))
        if has_vague:
            adjustments -= 15

        # -20: Missing body (for non-headline-sufficient types)
        if catalyst_type not in self.HEADLINE_SUFFICIENT_TYPES:
            if not body or len(body) < 50:
                adjustments -= 20

        # +5: Pre-market/after-hours timing
        is_premarket = bool(PREMARKET_PATTERN.search(full_text))
        is_afterhours = bool(AFTERHOURS_PATTERN.search(full_text))
        if is_premarket or is_afterhours:
            adjustments += 5

        # Catalyst-specific adjustments
        adjustments += self._get_catalyst_adjustments(
            catalyst_type, full_text, details
        )

        # Calculate final confidence (0-100)
        final_confidence = max(0, min(100, base_confidence + adjustments))

        return final_confidence

    def _get_catalyst_adjustments(
        self,
        catalyst_type: CatalystType,
        full_text: str,
        details: Dict
    ) -> int:
        """Get catalyst-specific confidence adjustments"""
        adjustments = 0

        if catalyst_type == CatalystType.MAJOR_CONTRACT:
            # Size-based bonus
            contract_val = details.get('contract_value_millions', 0)
            if contract_val >= 1000:
                adjustments += 10
            elif contract_val >= 300:
                adjustments += 5

            # IDIQ penalty
            if IDIQ_PATTERN.search(full_text):
                adjustments -= 5

        elif catalyst_type == CatalystType.BUYBACK:
            # Large program bonus
            buyback_val = details.get('buyback_value_millions', 0)
            if buyback_val >= 5000:
                adjustments += 5

        elif catalyst_type == CatalystType.ACTIVIST_13D:
            # Stake size bonus
            stake = details.get('stake_percentage', 0.0)
            if stake >= 10:
                adjustments += 8
            elif stake >= 5:
                adjustments += 5

        elif catalyst_type == CatalystType.PARTNERSHIP:
            # Exclusive/warrant bonus
            if details.get('exclusive'):
                adjustments += 5

        elif catalyst_type == CatalystType.ANALYST_UPGRADE:
            # Prestigious firm bonus
            if details.get('analyst_firm'):
                adjustments += 5

        elif catalyst_type == CatalystType.EARNINGS_BEAT:
            # Revenue beat bonus
            if details.get('revenue_beat_pct') is not None:
                adjustments += 5

        return adjustments

    def get_timing_flags(self, full_text: str) -> Dict[str, bool]:
        """Get pre-market/after-hours timing flags"""
        return {
            'is_premarket': bool(PREMARKET_PATTERN.search(full_text)),
            'is_afterhours': bool(AFTERHOURS_PATTERN.search(full_text))
        }

    def get_quality_flags(self, full_text: str) -> Dict[str, bool]:
        """Get signal quality flags"""
        return {
            'has_specific_numbers': bool(
                extract_dollar_amounts(full_text) or
                extract_percentages(full_text)
            ),
            'has_certainty_language': bool(CERTAINTY_PATTERNS.search(full_text)),
            'has_vague_language': bool(VAGUE_PATTERNS.search(full_text))
        }

    def get_source_quality_adjustment(self, source: str) -> Tuple[int, str, int]:
        """
        Get confidence adjustment based on source quality.

        Args:
            source: Source name or URL

        Returns:
            Tuple of (adjustment, tier_name, credibility_score)
        """
        try:
            from ..core.source_quality import get_source_quality
            quality = get_source_quality(source)
            return quality.confidence_adjustment, quality.tier.value, quality.credibility_score
        except Exception:
            return 0, 'unknown', 50

    def get_time_decay_adjustment(
        self,
        timestamp: Optional[datetime] = None
    ) -> Tuple[int, str]:
        """
        Get confidence adjustment based on news age.

        Args:
            timestamp: News timestamp (defaults to now)

        Returns:
            Tuple of (adjustment, freshness_category)
        """
        try:
            from .time_decay import get_time_decay_adjuster
            adjuster = get_time_decay_adjuster()
            result = adjuster.calculate_adjustment(timestamp)
            return result.confidence_adjustment, result.freshness_category
        except Exception:
            return 0, 'unknown'

    def get_calibrated_confidence(
        self,
        catalyst_type: CatalystType,
        confidence: int
    ) -> Tuple[int, int, bool]:
        """
        Get calibrated confidence based on historical performance.

        Args:
            catalyst_type: Type of catalyst
            confidence: Original confidence score

        Returns:
            Tuple of (calibrated_confidence, adjustment, is_calibrated)
        """
        try:
            from ..intelligence.confidence_calibrator import get_confidence_calibrator
            calibrator = get_confidence_calibrator()
            result = calibrator.calibrate(catalyst_type, confidence)
            return result.adjusted_confidence, result.adjustment_applied, result.is_calibrated
        except Exception:
            return confidence, 0, False

    def get_relative_impact_adjustment(
        self,
        ticker: str,
        value_millions: Optional[float]
    ) -> Tuple[int, Optional[int], Optional[str]]:
        """
        Get confidence adjustment based on relative impact.

        Args:
            ticker: Stock ticker
            value_millions: Deal/contract value in millions

        Returns:
            Tuple of (adjustment, impact_score, impact_category)
        """
        if not value_millions or value_millions <= 0:
            return 0, None, None

        try:
            from ..core.market_context import get_market_context_provider
            provider = get_market_context_provider()
            impact = provider.calculate_relative_impact(ticker, value_millions)

            # High impact (>80) gets +15, medium (50-80) gets +10
            if impact.impact_score >= 80:
                adjustment = 15
            elif impact.impact_score >= 50:
                adjustment = 10
            elif impact.impact_score >= 30:
                adjustment = 5
            else:
                adjustment = 0

            return adjustment, impact.impact_score, impact.impact_category
        except Exception:
            return 0, None, None

    def calculate_enhanced_confidence(
        self,
        catalyst_type: CatalystType,
        headline: str,
        body: str,
        details: Dict,
        source: str = '',
        timestamp: Optional[datetime] = None,
        ticker: Optional[str] = None,
        value_millions: Optional[float] = None
    ) -> Dict:
        """
        Calculate enhanced confidence with all adjustments.

        Args:
            catalyst_type: Type of catalyst
            headline: News headline
            body: News body text
            details: Extracted details from detector
            source: News source
            timestamp: News timestamp
            ticker: Primary ticker (for market context)
            value_millions: Deal/contract value

        Returns:
            Dict with confidence breakdown and final score
        """
        # Base confidence calculation
        base_confidence = self.calculate_confidence(catalyst_type, headline, body, details)

        # Source quality adjustment
        source_adj, source_tier, credibility = self.get_source_quality_adjustment(source)

        # Time decay adjustment
        time_adj, freshness = self.get_time_decay_adjustment(timestamp)

        # Relative impact adjustment
        impact_adj, impact_score, impact_category = self.get_relative_impact_adjustment(
            ticker or '', value_millions
        )

        # Calculate pre-calibration total
        pre_calibration = base_confidence + source_adj + time_adj + impact_adj
        pre_calibration = max(0, min(100, pre_calibration))

        # Calibration adjustment (applied last)
        calibrated, calib_adj, is_calibrated = self.get_calibrated_confidence(
            catalyst_type, pre_calibration
        )

        return {
            'base_confidence': base_confidence,
            'source_adjustment': source_adj,
            'source_tier': source_tier,
            'source_credibility': credibility,
            'time_adjustment': time_adj,
            'freshness': freshness,
            'impact_adjustment': impact_adj,
            'impact_score': impact_score,
            'impact_category': impact_category,
            'pre_calibration_confidence': pre_calibration,
            'calibration_adjustment': calib_adj,
            'is_calibrated': is_calibrated,
            'final_confidence': calibrated
        }
