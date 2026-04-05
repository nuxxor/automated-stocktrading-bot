"""
Pattern Learning Engine.

Tracks performance of detection patterns over time and provides:
- Pattern performance metrics (precision, win rate, avg return)
- Underperforming pattern detection
- Improvement recommendations
- Adaptive scoring adjustments

This creates a feedback loop where the system learns from actual outcomes.
"""

import json
from dataclasses import dataclass, asdict, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from collections import defaultdict
from pathlib import Path

from .enums import CatalystType


@dataclass
class PatternPerformance:
    """Performance metrics for a detection pattern"""
    pattern_name: str
    catalyst_type: str

    # Detection metrics
    total_matches: int = 0
    true_positives: int = 0  # Actually moved as expected
    false_positives: int = 0  # Didn't move or moved opposite

    # Return metrics (when backtested)
    signals_backtested: int = 0
    winning_signals: int = 0
    total_return_pct: float = 0.0
    avg_return_pct: float = 0.0

    # Timestamps
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    last_updated: Optional[str] = None

    @property
    def precision(self) -> float:
        """Precision = TP / (TP + FP)"""
        total = self.true_positives + self.false_positives
        return self.true_positives / total if total > 0 else 0.0

    @property
    def win_rate(self) -> float:
        """Win rate from backtested signals"""
        if self.signals_backtested == 0:
            return 0.0
        return self.winning_signals / self.signals_backtested

    @property
    def is_underperforming(self) -> bool:
        """Check if pattern is underperforming"""
        # Need enough data
        if self.signals_backtested < 10:
            return False

        # Underperforming if win rate < 45% or avg return < -2%
        return self.win_rate < 0.45 or self.avg_return_pct < -2.0

    def to_dict(self) -> Dict:
        """Convert to dictionary"""
        return asdict(self)


@dataclass
class PatternRecommendation:
    """Recommendation for pattern improvement"""
    pattern_name: str
    catalyst_type: str
    issue: str
    severity: str  # 'warning', 'critical'
    recommendation: str
    metrics: Dict


class PatternLearningEngine:
    """
    Learns from pattern performance to improve detection accuracy.

    Features:
    - Tracks performance of each catalyst type and specific patterns
    - Identifies underperforming patterns
    - Provides improvement recommendations
    - Calculates confidence adjustments based on historical performance
    """

    # Thresholds for recommendations
    MIN_WIN_RATE = 0.50  # 50%
    MIN_PRECISION = 0.60  # 60%
    MIN_AVG_RETURN = 0.0  # 0%

    # Minimum samples before making recommendations
    MIN_SAMPLES_FOR_RECOMMENDATION = 20

    def __init__(self, persistence_path: Optional[Path] = None):
        """
        Initialize pattern learning engine.

        Args:
            persistence_path: Optional path to save/load performance data
        """
        self.persistence_path = persistence_path

        # Performance by catalyst type
        self._catalyst_performance: Dict[str, PatternPerformance] = {}

        # Performance by specific pattern within catalyst type
        self._pattern_performance: Dict[str, PatternPerformance] = {}

        # Confidence adjustments (calculated from historical data)
        self._confidence_adjustments: Dict[str, int] = {}

        # Load existing data if available
        if persistence_path and persistence_path.exists():
            self._load_data()

    def record_detection(
        self,
        catalyst_type: CatalystType,
        pattern_name: str = 'default',
        headline: str = ''
    ):
        """
        Record a pattern detection (before we know the outcome).

        Args:
            catalyst_type: Type of catalyst detected
            pattern_name: Specific pattern that matched
            headline: The headline that matched
        """
        now = datetime.now().isoformat()

        # Update catalyst-level performance
        key = catalyst_type.value
        if key not in self._catalyst_performance:
            self._catalyst_performance[key] = PatternPerformance(
                pattern_name=key,
                catalyst_type=key,
                first_seen=now
            )

        perf = self._catalyst_performance[key]
        perf.total_matches += 1
        perf.last_seen = now
        perf.last_updated = now

        # Update pattern-level performance
        pattern_key = f"{key}:{pattern_name}"
        if pattern_key not in self._pattern_performance:
            self._pattern_performance[pattern_key] = PatternPerformance(
                pattern_name=pattern_name,
                catalyst_type=key,
                first_seen=now
            )

        pattern_perf = self._pattern_performance[pattern_key]
        pattern_perf.total_matches += 1
        pattern_perf.last_seen = now
        pattern_perf.last_updated = now

    def record_outcome(
        self,
        catalyst_type: CatalystType,
        pattern_name: str = 'default',
        is_winner: bool = True,
        return_pct: float = 0.0
    ):
        """
        Record the outcome of a previously detected signal.

        Args:
            catalyst_type: Type of catalyst
            pattern_name: Specific pattern
            is_winner: Whether the signal resulted in a profitable trade
            return_pct: The return percentage achieved
        """
        now = datetime.now().isoformat()

        # Update catalyst-level
        key = catalyst_type.value
        if key in self._catalyst_performance:
            perf = self._catalyst_performance[key]
            perf.signals_backtested += 1
            if is_winner:
                perf.winning_signals += 1
                perf.true_positives += 1
            else:
                perf.false_positives += 1

            perf.total_return_pct += return_pct
            perf.avg_return_pct = perf.total_return_pct / perf.signals_backtested
            perf.last_updated = now

        # Update pattern-level
        pattern_key = f"{key}:{pattern_name}"
        if pattern_key in self._pattern_performance:
            pattern_perf = self._pattern_performance[pattern_key]
            pattern_perf.signals_backtested += 1
            if is_winner:
                pattern_perf.winning_signals += 1
                pattern_perf.true_positives += 1
            else:
                pattern_perf.false_positives += 1

            pattern_perf.total_return_pct += return_pct
            pattern_perf.avg_return_pct = (
                pattern_perf.total_return_pct / pattern_perf.signals_backtested
            )
            pattern_perf.last_updated = now

        # Recalculate confidence adjustments
        self._update_confidence_adjustments()

        # Persist if enabled
        if self.persistence_path:
            self._save_data()

    def get_catalyst_performance(
        self,
        catalyst_type: CatalystType
    ) -> Optional[PatternPerformance]:
        """Get performance metrics for a catalyst type"""
        return self._catalyst_performance.get(catalyst_type.value)

    def get_pattern_performance(
        self,
        catalyst_type: CatalystType,
        pattern_name: str
    ) -> Optional[PatternPerformance]:
        """Get performance metrics for a specific pattern"""
        key = f"{catalyst_type.value}:{pattern_name}"
        return self._pattern_performance.get(key)

    def get_confidence_adjustment(self, catalyst_type: CatalystType) -> int:
        """
        Get learned confidence adjustment for a catalyst type.

        Returns:
            Integer adjustment (-20 to +20) based on historical performance
        """
        return self._confidence_adjustments.get(catalyst_type.value, 0)

    def get_recommendations(self) -> List[PatternRecommendation]:
        """
        Get improvement recommendations for underperforming patterns.

        Returns:
            List of recommendations sorted by severity
        """
        recommendations = []

        # Check catalyst-level performance
        for key, perf in self._catalyst_performance.items():
            if perf.signals_backtested < self.MIN_SAMPLES_FOR_RECOMMENDATION:
                continue

            if perf.win_rate < self.MIN_WIN_RATE:
                severity = 'critical' if perf.win_rate < 0.40 else 'warning'
                recommendations.append(PatternRecommendation(
                    pattern_name=perf.pattern_name,
                    catalyst_type=perf.catalyst_type,
                    issue=f"Low win rate: {perf.win_rate:.1%}",
                    severity=severity,
                    recommendation=(
                        f"Consider tightening detection criteria for {key}. "
                        f"Current win rate {perf.win_rate:.1%} is below {self.MIN_WIN_RATE:.0%} threshold."
                    ),
                    metrics={
                        'win_rate': perf.win_rate,
                        'precision': perf.precision,
                        'avg_return': perf.avg_return_pct,
                        'sample_size': perf.signals_backtested
                    }
                ))

            if perf.avg_return_pct < self.MIN_AVG_RETURN:
                severity = 'critical' if perf.avg_return_pct < -3.0 else 'warning'
                recommendations.append(PatternRecommendation(
                    pattern_name=perf.pattern_name,
                    catalyst_type=perf.catalyst_type,
                    issue=f"Negative avg return: {perf.avg_return_pct:.2f}%",
                    severity=severity,
                    recommendation=(
                        f"Pattern {key} has negative expected returns. "
                        f"Review entry criteria or consider disabling."
                    ),
                    metrics={
                        'win_rate': perf.win_rate,
                        'avg_return': perf.avg_return_pct,
                        'sample_size': perf.signals_backtested
                    }
                ))

        # Sort by severity (critical first)
        recommendations.sort(key=lambda r: (r.severity != 'critical', r.metrics.get('win_rate', 0)))

        return recommendations

    def get_underperforming_patterns(self) -> List[PatternPerformance]:
        """Get list of underperforming patterns"""
        return [
            perf for perf in self._catalyst_performance.values()
            if perf.is_underperforming
        ]

    def get_all_performance(self) -> Dict[str, PatternPerformance]:
        """Get all catalyst performance data"""
        return self._catalyst_performance.copy()

    def _update_confidence_adjustments(self):
        """Recalculate confidence adjustments based on performance"""
        for key, perf in self._catalyst_performance.items():
            if perf.signals_backtested < 10:
                # Not enough data
                self._confidence_adjustments[key] = 0
                continue

            # Calculate adjustment based on deviation from expected
            # Expected win rate based on catalyst priority (e.g., 95% -> 0.75 expected)

            actual_win_rate = perf.win_rate
            expected_win_rate = 0.60  # Baseline expectation

            # Deviation
            deviation = actual_win_rate - expected_win_rate

            # Convert to adjustment (-20 to +20)
            # Each 5% deviation = ±5 adjustment
            adjustment = int(deviation * 100)
            adjustment = max(-20, min(20, adjustment))

            self._confidence_adjustments[key] = adjustment

    def _save_data(self):
        """Save performance data to file"""
        if not self.persistence_path:
            return

        data = {
            'catalyst_performance': {
                k: v.to_dict() for k, v in self._catalyst_performance.items()
            },
            'pattern_performance': {
                k: v.to_dict() for k, v in self._pattern_performance.items()
            },
            'confidence_adjustments': self._confidence_adjustments,
            'updated_at': datetime.now().isoformat()
        }

        self.persistence_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.persistence_path, 'w') as f:
            json.dump(data, f, indent=2)

    def _load_data(self):
        """Load performance data from file"""
        if not self.persistence_path or not self.persistence_path.exists():
            return

        try:
            with open(self.persistence_path) as f:
                data = json.load(f)

            for key, perf_dict in data.get('catalyst_performance', {}).items():
                self._catalyst_performance[key] = PatternPerformance(**perf_dict)

            for key, perf_dict in data.get('pattern_performance', {}).items():
                self._pattern_performance[key] = PatternPerformance(**perf_dict)

            self._confidence_adjustments = data.get('confidence_adjustments', {})

        except (json.JSONDecodeError, TypeError) as e:
            # Invalid data, start fresh
            pass

    def generate_report(self) -> str:
        """Generate a text report of pattern performance"""
        lines = ["=" * 60]
        lines.append("PATTERN PERFORMANCE REPORT")
        lines.append("=" * 60)
        lines.append("")

        # Sort by signals_backtested descending
        sorted_perfs = sorted(
            self._catalyst_performance.values(),
            key=lambda p: p.signals_backtested,
            reverse=True
        )

        for perf in sorted_perfs:
            if perf.signals_backtested == 0:
                continue

            lines.append(f"[{perf.catalyst_type}]")
            lines.append(f"  Matches: {perf.total_matches}")
            lines.append(f"  Backtested: {perf.signals_backtested}")
            lines.append(f"  Win Rate: {perf.win_rate:.1%}")
            lines.append(f"  Avg Return: {perf.avg_return_pct:.2f}%")
            lines.append(f"  Precision: {perf.precision:.1%}")

            adj = self._confidence_adjustments.get(perf.catalyst_type, 0)
            adj_str = f"+{adj}" if adj >= 0 else str(adj)
            lines.append(f"  Confidence Adj: {adj_str}")

            if perf.is_underperforming:
                lines.append(f"  ⚠️ UNDERPERFORMING")

            lines.append("")

        # Recommendations
        recommendations = self.get_recommendations()
        if recommendations:
            lines.append("-" * 60)
            lines.append("RECOMMENDATIONS")
            lines.append("-" * 60)
            for rec in recommendations:
                severity_icon = "🚨" if rec.severity == 'critical' else "⚠️"
                lines.append(f"{severity_icon} [{rec.catalyst_type}] {rec.issue}")
                lines.append(f"   {rec.recommendation}")
                lines.append("")

        return "\n".join(lines)


# Global instance
_default_engine: Optional[PatternLearningEngine] = None


def get_pattern_learning_engine(
    persistence_path: Optional[Path] = None
) -> PatternLearningEngine:
    """Get or create the default pattern learning engine"""
    global _default_engine
    if _default_engine is None:
        _default_engine = PatternLearningEngine(persistence_path)
    return _default_engine
