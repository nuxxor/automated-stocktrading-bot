"""
Clinical Trial Failure detector.
Detects failed clinical trials, missed endpoints, and discontinued studies.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

import re
from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import CLINICAL_FAILURE_PATTERNS


class ClinicalFailureDetector(BaseDetector):
    """
    Detect clinical trial failures and negative results.

    Triggers on:
    - "Failed to meet primary endpoint"
    - "Trial discontinued"
    - "Negative trial results"
    - "Study halted due to safety concerns"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    # Phase extraction pattern
    PHASE_PATTERN = re.compile(
        r'phase\s+(?P<phase>1|2[ab]?|3[ab]?|i+[ab]?)',
        re.IGNORECASE
    )

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.CLINICAL_FAILURE

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not CLINICAL_FAILURE_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Extract phase
        phase_match = self.PHASE_PATTERN.search(full_text)
        if phase_match:
            phase = phase_match.group('phase').upper()
            # Normalize Roman numerals
            phase = phase.replace('III', '3').replace('II', '2').replace('I', '1')
            details['trial_phase'] = phase

        # Determine failure type
        if 'endpoint' in lower_text and ('failed' in lower_text or 'missed' in lower_text or 'did not meet' in lower_text):
            details['failure_type'] = 'missed_endpoint'
            details['severity'] = 'critical'
        elif any(word in lower_text for word in ['halt', 'stop', 'discontinue', 'terminate', 'suspend']):
            details['failure_type'] = 'trial_halted'
            details['severity'] = 'critical'
        elif 'safety' in lower_text or 'adverse' in lower_text:
            details['failure_type'] = 'safety_concern'
            details['severity'] = 'critical'
        elif 'negative' in lower_text or 'disappointing' in lower_text:
            details['failure_type'] = 'negative_results'
            details['severity'] = 'high'
        else:
            details['failure_type'] = 'trial_failure'
            details['severity'] = 'high'

        # Check for specific endpoint type
        if 'primary' in lower_text:
            details['endpoint_type'] = 'primary'
        elif 'secondary' in lower_text:
            details['endpoint_type'] = 'secondary'

        return details
