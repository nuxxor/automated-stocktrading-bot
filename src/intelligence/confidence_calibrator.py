"""
Adaptive Confidence Calibrator.

Calibrates confidence scores based on actual backtest performance.
Creates a feedback loop where the system learns from historical outcomes.

Calibration Logic:
1. Group backtest results by catalyst_type + confidence_bucket
2. Calculate actual win rate for each bucket
3. Compare expected vs actual win rate
4. Generate adjustment factor (capped at ±20)

Example:
- MAJOR_CONTRACT @ 70-79 bucket
- 50 signals, 25 wins = 50% actual win rate
- Expected: 75% (based on confidence)
- Adjustment: -20 (overconfident!)
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from collections import defaultdict

from ..core.enums import CatalystType


@dataclass
class CalibrationBucket:
    """Performance data for a confidence bucket"""
    catalyst_type: str
    confidence_bucket: str  # "70-79", "80-89", etc.
    total_signals: int = 0
    winning_signals: int = 0
    total_return_pct: float = 0.0

    @property
    def actual_win_rate(self) -> float:
        """Calculate actual win rate"""
        if self.total_signals == 0:
            return 0.0
        return self.winning_signals / self.total_signals

    @property
    def expected_win_rate(self) -> float:
        """Expected win rate based on bucket midpoint"""
        # Extract midpoint from bucket name
        try:
            parts = self.confidence_bucket.split('-')
            if len(parts) == 2:
                low, high = int(parts[0]), int(parts[1])
                midpoint = (low + high) / 2
            else:
                midpoint = 60  # Default
        except ValueError:
            midpoint = 60

        # Convert confidence to expected win rate
        # 90+ -> 80%, 80-89 -> 70%, 70-79 -> 65%, 60-69 -> 55%, <60 -> 50%
        if midpoint >= 90:
            return 0.80
        elif midpoint >= 80:
            return 0.70
        elif midpoint >= 70:
            return 0.65
        elif midpoint >= 60:
            return 0.55
        else:
            return 0.50

    @property
    def calibration_error(self) -> float:
        """Difference between expected and actual win rate"""
        return self.expected_win_rate - self.actual_win_rate

    def calculate_adjustment(self, max_adjustment: int = 20) -> int:
        """
        Calculate confidence adjustment based on calibration error.

        Positive error (overconfident) -> negative adjustment
        Negative error (underconfident) -> positive adjustment
        """
        if self.total_signals < 10:
            return 0  # Not enough data

        # Each 5% error = 5 point adjustment
        error_pct = self.calibration_error * 100
        adjustment = int(error_pct)

        # Clamp to max
        return max(-max_adjustment, min(max_adjustment, -adjustment))


@dataclass
class CalibrationResult:
    """Result of confidence calibration"""
    original_confidence: int
    adjusted_confidence: int
    adjustment_applied: int
    bucket_used: str
    sample_size: int
    actual_win_rate: float
    is_calibrated: bool  # False if not enough data


class ConfidenceCalibrator:
    """
    Calibrates confidence scores based on historical performance.

    Uses backtest results to learn actual win rates and adjusts
    confidence scores accordingly.
    """

    # Confidence buckets
    BUCKETS = ["90-100", "80-89", "70-79", "60-69", "50-59", "0-49"]

    # Minimum samples before applying calibration
    MIN_SAMPLES_FOR_CALIBRATION = 20

    # Maximum adjustment
    MAX_ADJUSTMENT = 20

    def __init__(self, persistence_path: Optional[Path] = None):
        """
        Initialize confidence calibrator.

        Args:
            persistence_path: Path to save/load calibration data
        """
        self.persistence_path = persistence_path

        # Calibration data: {catalyst_type: {bucket: CalibrationBucket}}
        self._calibration_data: Dict[str, Dict[str, CalibrationBucket]] = defaultdict(dict)

        # Cached adjustments: {catalyst_type: {bucket: adjustment}}
        self._cached_adjustments: Dict[str, Dict[str, int]] = defaultdict(dict)

        # Load existing data
        if persistence_path and persistence_path.exists():
            self._load_data()

    def record_outcome(
        self,
        catalyst_type: CatalystType,
        confidence: int,
        is_winner: bool,
        return_pct: float = 0.0
    ):
        """
        Record a signal outcome for calibration.

        Args:
            catalyst_type: Type of catalyst
            confidence: Original confidence score
            is_winner: Whether the signal was profitable
            return_pct: Return percentage achieved
        """
        bucket = self._get_bucket(confidence)
        key = catalyst_type.value

        if bucket not in self._calibration_data[key]:
            self._calibration_data[key][bucket] = CalibrationBucket(
                catalyst_type=key,
                confidence_bucket=bucket
            )

        data = self._calibration_data[key][bucket]
        data.total_signals += 1
        if is_winner:
            data.winning_signals += 1
        data.total_return_pct += return_pct

        # Update cached adjustments
        self._update_adjustment(key, bucket)

        # Persist
        if self.persistence_path:
            self._save_data()

    def calibrate(
        self,
        catalyst_type: CatalystType,
        confidence: int
    ) -> CalibrationResult:
        """
        Calibrate a confidence score based on historical performance.

        Args:
            catalyst_type: Type of catalyst
            confidence: Original confidence score

        Returns:
            CalibrationResult with adjusted confidence
        """
        bucket = self._get_bucket(confidence)
        key = catalyst_type.value

        # Get calibration data for this bucket
        bucket_data = self._calibration_data.get(key, {}).get(bucket)

        if not bucket_data or bucket_data.total_signals < self.MIN_SAMPLES_FOR_CALIBRATION:
            # Not enough data - return original
            return CalibrationResult(
                original_confidence=confidence,
                adjusted_confidence=confidence,
                adjustment_applied=0,
                bucket_used=bucket,
                sample_size=bucket_data.total_signals if bucket_data else 0,
                actual_win_rate=bucket_data.actual_win_rate if bucket_data else 0.0,
                is_calibrated=False
            )

        # Get adjustment
        adjustment = self._cached_adjustments.get(key, {}).get(bucket, 0)
        adjusted = confidence + adjustment
        adjusted = max(0, min(100, adjusted))

        return CalibrationResult(
            original_confidence=confidence,
            adjusted_confidence=adjusted,
            adjustment_applied=adjustment,
            bucket_used=bucket,
            sample_size=bucket_data.total_signals,
            actual_win_rate=bucket_data.actual_win_rate,
            is_calibrated=True
        )

    def get_adjustment(
        self,
        catalyst_type: CatalystType,
        confidence: int
    ) -> int:
        """
        Get calibration adjustment for a confidence score.

        Args:
            catalyst_type: Type of catalyst
            confidence: Original confidence score

        Returns:
            Adjustment to apply (-20 to +20)
        """
        bucket = self._get_bucket(confidence)
        key = catalyst_type.value
        return self._cached_adjustments.get(key, {}).get(bucket, 0)

    def get_bucket_performance(
        self,
        catalyst_type: CatalystType
    ) -> Dict[str, CalibrationBucket]:
        """Get performance data for all buckets of a catalyst type"""
        return self._calibration_data.get(catalyst_type.value, {})

    def get_all_adjustments(self) -> Dict[str, Dict[str, int]]:
        """Get all cached adjustments"""
        return dict(self._cached_adjustments)

    def get_calibration_summary(self) -> List[Dict]:
        """Get summary of all calibration data"""
        summary = []

        for catalyst_type, buckets in self._calibration_data.items():
            for bucket_name, data in buckets.items():
                adj = self._cached_adjustments.get(catalyst_type, {}).get(bucket_name, 0)
                summary.append({
                    'catalyst_type': catalyst_type,
                    'bucket': bucket_name,
                    'total_signals': data.total_signals,
                    'win_rate': f"{data.actual_win_rate:.1%}",
                    'expected_win_rate': f"{data.expected_win_rate:.1%}",
                    'adjustment': adj,
                    'is_active': data.total_signals >= self.MIN_SAMPLES_FOR_CALIBRATION
                })

        # Sort by catalyst type and bucket
        summary.sort(key=lambda x: (x['catalyst_type'], x['bucket']), reverse=True)

        return summary

    def recalibrate_all(self):
        """Recalculate all adjustments from current data"""
        for catalyst_type, buckets in self._calibration_data.items():
            for bucket_name, data in buckets.items():
                self._update_adjustment(catalyst_type, bucket_name)

    def _get_bucket(self, confidence: int) -> str:
        """Get bucket name for a confidence score"""
        if confidence >= 90:
            return "90-100"
        elif confidence >= 80:
            return "80-89"
        elif confidence >= 70:
            return "70-79"
        elif confidence >= 60:
            return "60-69"
        elif confidence >= 50:
            return "50-59"
        else:
            return "0-49"

    def _update_adjustment(self, catalyst_type: str, bucket: str):
        """Update cached adjustment for a bucket"""
        data = self._calibration_data.get(catalyst_type, {}).get(bucket)
        if not data:
            return

        adjustment = data.calculate_adjustment(self.MAX_ADJUSTMENT)
        self._cached_adjustments[catalyst_type][bucket] = adjustment

    def _save_data(self):
        """Save calibration data to disk"""
        if not self.persistence_path:
            return

        data = {
            'calibration_data': {
                ct: {
                    bucket: {
                        'catalyst_type': d.catalyst_type,
                        'confidence_bucket': d.confidence_bucket,
                        'total_signals': d.total_signals,
                        'winning_signals': d.winning_signals,
                        'total_return_pct': d.total_return_pct
                    }
                    for bucket, d in buckets.items()
                }
                for ct, buckets in self._calibration_data.items()
            },
            'cached_adjustments': dict(self._cached_adjustments),
            'updated_at': datetime.now().isoformat()
        }

        self.persistence_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.persistence_path, 'w') as f:
            json.dump(data, f, indent=2)

    def _load_data(self):
        """Load calibration data from disk"""
        if not self.persistence_path or not self.persistence_path.exists():
            return

        try:
            with open(self.persistence_path) as f:
                data = json.load(f)

            for ct, buckets in data.get('calibration_data', {}).items():
                for bucket, bucket_data in buckets.items():
                    self._calibration_data[ct][bucket] = CalibrationBucket(**bucket_data)

            for ct, adjustments in data.get('cached_adjustments', {}).items():
                self._cached_adjustments[ct] = adjustments

        except (json.JSONDecodeError, TypeError) as e:
            pass  # Start fresh on error


# Global instance
_default_calibrator: Optional[ConfidenceCalibrator] = None


def get_confidence_calibrator(
    persistence_path: Optional[Path] = None
) -> ConfidenceCalibrator:
    """Get or create the default confidence calibrator"""
    global _default_calibrator
    if _default_calibrator is None:
        _default_calibrator = ConfidenceCalibrator(persistence_path)
    return _default_calibrator


def calibrate_confidence(
    catalyst_type: CatalystType,
    confidence: int
) -> int:
    """
    Quick function to get calibrated confidence.

    Args:
        catalyst_type: Type of catalyst
        confidence: Original confidence score

    Returns:
        Calibrated confidence score
    """
    calibrator = get_confidence_calibrator()
    result = calibrator.calibrate(catalyst_type, confidence)
    return result.adjusted_confidence
