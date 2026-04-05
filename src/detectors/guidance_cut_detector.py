"""
Guidance Cut detector.
Detects when companies lower their outlook/guidance.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import GUIDANCE_CUT_PATTERNS


class GuidanceCutDetector(BaseDetector):
    """
    Detect guidance cuts and lowered outlook.

    Triggers on:
    - "Cuts full-year guidance"
    - "Lowers outlook"
    - "Withdraws guidance"
    - "Warns of weaker demand"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.GUIDANCE_CUT

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not GUIDANCE_CUT_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine guidance action
        if any(word in lower_text for word in ['withdraw', 'suspend', 'pull']):
            details['guidance_action'] = 'withdrawn'
            details['severity'] = 'critical'
        elif any(word in lower_text for word in ['slash', 'cut']):
            details['guidance_action'] = 'slashed'
            details['severity'] = 'high'
        elif any(word in lower_text for word in ['lower', 'reduce', 'trim']):
            details['guidance_action'] = 'lowered'
            details['severity'] = 'high'
        elif 'warn' in lower_text:
            details['guidance_action'] = 'warned'
            details['severity'] = 'medium'
        else:
            details['guidance_action'] = 'reduced'
            details['severity'] = 'medium'

        # Determine what type of guidance
        if 'full-year' in lower_text or 'annual' in lower_text:
            details['guidance_period'] = 'full_year'
        elif 'quarterly' in lower_text or 'q1' in lower_text or 'q2' in lower_text or 'q3' in lower_text or 'q4' in lower_text:
            details['guidance_period'] = 'quarterly'

        # What metric affected
        if 'revenue' in lower_text:
            details['metric_affected'] = 'revenue'
        elif 'earnings' in lower_text or 'eps' in lower_text:
            details['metric_affected'] = 'earnings'
        elif 'margin' in lower_text:
            details['metric_affected'] = 'margin'

        return details
