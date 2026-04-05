"""
Credit/Debt Downgrade detector.
Detects credit rating downgrades and negative outlook changes.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import DEBT_DOWNGRADE_PATTERNS


class DebtDowngradeDetector(BaseDetector):
    """
    Detect credit rating downgrades.

    Triggers on:
    - "Moody's downgrades rating"
    - "S&P cuts credit rating"
    - "Downgraded to junk"
    - "Outlook revised to negative"
    - "Loses investment grade status"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.DEBT_DOWNGRADE

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not DEBT_DOWNGRADE_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine rating agency
        rating_agencies = []
        if 'moody' in lower_text:
            rating_agencies.append("Moody's")
        if 's&p' in lower_text or 'standard' in lower_text:
            rating_agencies.append('S&P')
        if 'fitch' in lower_text:
            rating_agencies.append('Fitch')

        if rating_agencies:
            details['rating_agencies'] = rating_agencies

        # Determine downgrade type
        if 'junk' in lower_text or 'speculative' in lower_text or 'non-investment' in lower_text:
            details['downgrade_type'] = 'downgrade_to_junk'
            details['severity'] = 'critical'
        elif 'loses' in lower_text and 'investment grade' in lower_text:
            details['downgrade_type'] = 'lost_investment_grade'
            details['severity'] = 'critical'
        elif 'outlook' in lower_text and 'negative' in lower_text:
            details['downgrade_type'] = 'negative_outlook'
            details['severity'] = 'medium'
        elif 'review' in lower_text and 'downgrade' in lower_text:
            details['downgrade_type'] = 'review_for_downgrade'
            details['severity'] = 'high'
        elif any(word in lower_text for word in ['downgrade', 'cut', 'lower']):
            details['downgrade_type'] = 'rating_downgrade'
            details['severity'] = 'high'
        else:
            details['downgrade_type'] = 'credit_concern'
            details['severity'] = 'medium'

        # Check for credit watch
        if 'watch' in lower_text or 'under review' in lower_text:
            details['on_credit_watch'] = True

        return details
