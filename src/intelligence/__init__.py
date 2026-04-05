"""
Intelligence Layer.

Provides advanced signal processing and analysis:
- Confidence calibration based on historical performance
- Performance tracking and feedback loop

This layer creates a learning system that improves over time.
"""

from .confidence_calibrator import (
    ConfidenceCalibrator,
    CalibrationResult,
    CalibrationBucket,
    get_confidence_calibrator,
    calibrate_confidence
)

__all__ = [
    'ConfidenceCalibrator',
    'CalibrationResult',
    'CalibrationBucket',
    'get_confidence_calibrator',
    'calibrate_confidence',
]
