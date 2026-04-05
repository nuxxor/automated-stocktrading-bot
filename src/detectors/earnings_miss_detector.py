"""
Earnings Miss detector.
Detects when companies miss EPS or revenue expectations.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

import re
from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import EARNINGS_MISS_PATTERNS


class EarningsMissDetector(BaseDetector):
    """
    Detect earnings misses (EPS or revenue).

    Triggers on:
    - "EPS misses estimates"
    - "Revenue falls short of expectations"
    - "Reports surprise loss"
    - "Weak quarterly results"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    # EPS extraction pattern
    EPS_PATTERN = re.compile(
        r'eps\s+(?:of\s+)?(?P<sign>[-])?\$?(?P<value>[\d\.]+)',
        re.IGNORECASE
    )

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.EARNINGS_MISS

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not EARNINGS_MISS_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine what was missed
        missed_metrics = []
        if any(word in lower_text for word in ['eps miss', 'earnings miss', 'missed eps', 'missed earnings']):
            missed_metrics.append('EPS')
        if any(word in lower_text for word in ['revenue miss', 'sales miss', 'missed revenue', 'missed sales']):
            missed_metrics.append('revenue')

        if missed_metrics:
            details['missed_metrics'] = missed_metrics
        else:
            # Default based on context
            if 'eps' in lower_text or 'earnings' in lower_text:
                details['missed_metrics'] = ['EPS']
            elif 'revenue' in lower_text or 'sales' in lower_text:
                details['missed_metrics'] = ['revenue']
            else:
                details['missed_metrics'] = ['unknown']

        # Determine severity
        if 'surprise loss' in lower_text or 'unexpected loss' in lower_text:
            details['severity'] = 'critical'
            details['miss_type'] = 'surprise_loss'
        elif 'wider loss' in lower_text or 'larger loss' in lower_text:
            details['severity'] = 'high'
            details['miss_type'] = 'wider_loss'
        elif 'weak' in lower_text or 'disappointing' in lower_text:
            details['severity'] = 'medium'
            details['miss_type'] = 'weak_results'
        else:
            details['severity'] = 'medium'
            details['miss_type'] = 'miss'

        # Try to extract EPS value if available
        eps_match = self.EPS_PATTERN.search(full_text)
        if eps_match:
            sign = eps_match.group('sign') or ''
            value = eps_match.group('value')
            details['reported_eps'] = float(f"{sign}{value}")

        return details
