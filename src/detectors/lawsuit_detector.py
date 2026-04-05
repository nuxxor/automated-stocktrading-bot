"""
Lawsuit / Investigation detector.
Detects class action lawsuits, SEC investigations, and legal actions.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import LAWSUIT_PATTERNS


class LawsuitDetector(BaseDetector):
    """
    Detect lawsuits and regulatory investigations.

    Triggers on:
    - "Class action lawsuit filed"
    - "SEC investigation"
    - "DOJ probe"
    - "Shareholder litigation"
    - "Fraud allegations"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.LAWSUIT_FILED

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not LAWSUIT_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine lawsuit/investigation type
        if 'class action' in lower_text:
            details['legal_type'] = 'class_action'
            details['severity'] = 'high'
        elif 'sec' in lower_text and any(word in lower_text for word in ['investigation', 'inquiry', 'probe', 'subpoena']):
            details['legal_type'] = 'sec_investigation'
            details['severity'] = 'critical'
        elif 'doj' in lower_text or 'justice department' in lower_text:
            details['legal_type'] = 'doj_investigation'
            details['severity'] = 'critical'
        elif 'shareholder' in lower_text and any(word in lower_text for word in ['lawsuit', 'suit', 'litigation']):
            details['legal_type'] = 'shareholder_lawsuit'
            details['severity'] = 'high'
        elif 'fraud' in lower_text:
            details['legal_type'] = 'fraud_allegation'
            details['severity'] = 'critical'
        elif 'patent' in lower_text:
            details['legal_type'] = 'patent_litigation'
            details['severity'] = 'medium'
        elif 'antitrust' in lower_text:
            details['legal_type'] = 'antitrust'
            details['severity'] = 'high'
        else:
            details['legal_type'] = 'lawsuit'
            details['severity'] = 'medium'

        # Check for regulatory involvement
        regulatory_bodies = []
        if 'sec' in lower_text:
            regulatory_bodies.append('SEC')
        if 'doj' in lower_text or 'justice department' in lower_text:
            regulatory_bodies.append('DOJ')
        if 'ftc' in lower_text or 'federal trade' in lower_text:
            regulatory_bodies.append('FTC')

        if regulatory_bodies:
            details['regulatory_bodies'] = regulatory_bodies

        # Check for criminal vs civil
        if any(word in lower_text for word in ['criminal', 'indictment', 'charges']):
            details['is_criminal'] = True
            details['severity'] = 'critical'

        return details
