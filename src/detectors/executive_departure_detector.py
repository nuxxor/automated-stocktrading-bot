"""
Executive Departure detector.
Detects CEO, CFO, and other C-suite resignations/departures.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import EXECUTIVE_DEPARTURE_PATTERNS


class ExecutiveDepartureDetector(BaseDetector):
    """
    Detect executive departures and resignations.

    Triggers on:
    - "CEO resigns"
    - "CFO steps down"
    - "Appoints interim CEO"
    - "Abrupt departure of chief executive"
    - "Executive ousted"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.EXECUTIVE_DEPARTURE

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not EXECUTIVE_DEPARTURE_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine which executive
        executives = []
        if 'ceo' in lower_text or 'chief executive' in lower_text:
            executives.append('CEO')
        if 'cfo' in lower_text or 'chief financial' in lower_text:
            executives.append('CFO')
        if 'coo' in lower_text or 'chief operating' in lower_text:
            executives.append('COO')
        if 'cto' in lower_text or 'chief technology' in lower_text:
            executives.append('CTO')
        if 'president' in lower_text:
            executives.append('President')
        if 'chairman' in lower_text:
            executives.append('Chairman')

        if executives:
            details['departing_executives'] = executives
        else:
            details['departing_executives'] = ['Executive']

        # Determine departure type
        if any(word in lower_text for word in ['ousted', 'fired', 'terminated', 'forced out']):
            details['departure_type'] = 'forced_out'
            details['severity'] = 'critical'
        elif any(word in lower_text for word in ['abrupt', 'sudden', 'unexpected', 'immediate']):
            details['departure_type'] = 'abrupt'
            details['severity'] = 'critical'
        elif 'interim' in lower_text:
            details['departure_type'] = 'unplanned_with_interim'
            details['severity'] = 'high'
        elif 'resign' in lower_text:
            details['departure_type'] = 'resignation'
            details['severity'] = 'high'
        elif 'step' in lower_text and 'down' in lower_text:
            details['departure_type'] = 'steps_down'
            details['severity'] = 'high'
        elif 'retire' in lower_text:
            details['departure_type'] = 'retirement'
            details['severity'] = 'medium'  # Retirement is less concerning
        elif 'leave' in lower_text or 'depart' in lower_text:
            details['departure_type'] = 'departure'
            details['severity'] = 'high'
        else:
            details['departure_type'] = 'departure'
            details['severity'] = 'medium'

        # CEO departure is more severe
        if 'CEO' in executives:
            if details.get('severity') != 'critical':
                details['severity'] = 'high'

        # Check if successor named
        if 'successor' in lower_text or 'replacement' in lower_text or 'new ceo' in lower_text:
            details['successor_named'] = True
        elif 'interim' in lower_text:
            details['interim_appointed'] = True

        return details
