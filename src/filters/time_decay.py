"""
Time Decay Adjustment Filter.

Adjusts signal confidence based on news freshness.
Breaking news gets a boost, stale news gets penalized.

Decay Curve:
- 0-15 min:   +10 (breaking news!)
- 15-60 min:  +5  (very fresh)
- 1-2 hours:  +2  (fresh)
- 2-4 hours:  0   (neutral)
- 4-8 hours:  -5  (aging)
- 8+ hours:   -10 (stale)
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Tuple


@dataclass
class TimeDecayResult:
    """Result of time decay calculation"""
    age_minutes: float
    freshness_category: str  # 'breaking', 'very_fresh', 'fresh', 'neutral', 'aging', 'stale'
    confidence_adjustment: int
    is_actionable: bool  # False if too stale to act on


class TimeDecayAdjuster:
    """
    Calculates confidence adjustments based on news age.

    Fresher news gets a boost, older news gets penalized.
    This helps prioritize actionable breaking news.
    """

    # Default decay curve (age_minutes -> adjustment)
    DEFAULT_DECAY_CURVE = [
        (15, 10, 'breaking'),      # 0-15 min: +10
        (60, 5, 'very_fresh'),     # 15-60 min: +5
        (120, 2, 'fresh'),         # 1-2 hours: +2
        (240, 0, 'neutral'),       # 2-4 hours: 0
        (480, -5, 'aging'),        # 4-8 hours: -5
        (float('inf'), -10, 'stale')  # 8+ hours: -10
    ]

    # Maximum age to consider signal actionable (in hours)
    MAX_ACTIONABLE_AGE_HOURS = 12

    def __init__(
        self,
        decay_curve: Optional[list] = None,
        max_actionable_hours: int = 12
    ):
        """
        Initialize time decay adjuster.

        Args:
            decay_curve: Custom decay curve [(max_minutes, adjustment, category), ...]
            max_actionable_hours: Maximum age for actionable signals
        """
        self.decay_curve = decay_curve or self.DEFAULT_DECAY_CURVE
        self.max_actionable_hours = max_actionable_hours

    def calculate_adjustment(
        self,
        signal_time: datetime,
        current_time: Optional[datetime] = None
    ) -> TimeDecayResult:
        """
        Calculate confidence adjustment based on signal age.

        Args:
            signal_time: When the signal/news was published
            current_time: Reference time (defaults to now)

        Returns:
            TimeDecayResult with adjustment and metadata
        """
        if current_time is None:
            current_time = datetime.now()

        # Calculate age in minutes
        age_delta = current_time - signal_time
        age_minutes = age_delta.total_seconds() / 60

        # Handle future timestamps (clock skew)
        if age_minutes < 0:
            age_minutes = 0

        # Find matching decay bracket
        for max_minutes, adjustment, category in self.decay_curve:
            if age_minutes <= max_minutes:
                return TimeDecayResult(
                    age_minutes=age_minutes,
                    freshness_category=category,
                    confidence_adjustment=adjustment,
                    is_actionable=self._is_actionable(age_minutes)
                )

        # Fallback (shouldn't reach here if curve includes inf)
        return TimeDecayResult(
            age_minutes=age_minutes,
            freshness_category='stale',
            confidence_adjustment=-10,
            is_actionable=False
        )

    def _is_actionable(self, age_minutes: float) -> bool:
        """Check if signal is fresh enough to act on"""
        max_age_minutes = self.max_actionable_hours * 60
        return age_minutes <= max_age_minutes

    def get_freshness_description(self, category: str) -> str:
        """Get human-readable description of freshness category"""
        descriptions = {
            'breaking': 'Breaking news (<15 min)',
            'very_fresh': 'Very fresh (15-60 min)',
            'fresh': 'Fresh (1-2 hours)',
            'neutral': 'Neutral (2-4 hours)',
            'aging': 'Aging (4-8 hours)',
            'stale': 'Stale (8+ hours)'
        }
        return descriptions.get(category, 'Unknown')

    def apply_adjustment(
        self,
        base_confidence: int,
        signal_time: datetime,
        current_time: Optional[datetime] = None
    ) -> Tuple[int, TimeDecayResult]:
        """
        Apply time decay adjustment to a confidence score.

        Args:
            base_confidence: Original confidence score
            signal_time: When the signal was generated
            current_time: Reference time (defaults to now)

        Returns:
            Tuple of (adjusted_confidence, decay_result)
        """
        result = self.calculate_adjustment(signal_time, current_time)

        adjusted = base_confidence + result.confidence_adjustment
        adjusted = max(0, min(100, adjusted))  # Clamp to 0-100

        return adjusted, result


# Singleton instance
_default_adjuster: Optional[TimeDecayAdjuster] = None


def get_time_decay_adjuster(
    decay_curve: Optional[list] = None,
    max_actionable_hours: int = 12
) -> TimeDecayAdjuster:
    """Get or create the default time decay adjuster"""
    global _default_adjuster
    if _default_adjuster is None:
        _default_adjuster = TimeDecayAdjuster(decay_curve, max_actionable_hours)
    return _default_adjuster


def calculate_time_decay(
    signal_time: datetime,
    current_time: Optional[datetime] = None
) -> int:
    """
    Quick function to get time decay adjustment.

    Args:
        signal_time: When the signal was created
        current_time: Reference time (defaults to now)

    Returns:
        Confidence adjustment (-10 to +10)
    """
    adjuster = get_time_decay_adjuster()
    result = adjuster.calculate_adjustment(signal_time, current_time)
    return result.confidence_adjustment


def is_signal_fresh(
    signal_time: datetime,
    max_age_minutes: int = 240
) -> bool:
    """
    Quick check if signal is fresh enough.

    Args:
        signal_time: Signal timestamp
        max_age_minutes: Maximum acceptable age

    Returns:
        True if signal is within acceptable age
    """
    age = datetime.now() - signal_time
    return age.total_seconds() / 60 <= max_age_minutes
