"""
Accounting Restatement detector.
Detects financial restatements, material weaknesses, and accounting issues.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import RESTATEMENT_PATTERNS


class RestatementDetector(BaseDetector):
    """
    Detect accounting restatements and financial irregularities.

    Triggers on:
    - "Announces restatement"
    - "Material weakness identified"
    - "Accounting irregularities"
    - "Revises prior financials"
    - "Going concern warning"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.RESTATEMENT

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not RESTATEMENT_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine issue type
        if 'restate' in lower_text or 'restatement' in lower_text:
            details['issue_type'] = 'restatement'
            details['severity'] = 'critical'
        elif 'material weakness' in lower_text:
            details['issue_type'] = 'material_weakness'
            details['severity'] = 'critical'
        elif 'going concern' in lower_text:
            details['issue_type'] = 'going_concern'
            details['severity'] = 'critical'
        elif 'irregularity' in lower_text or 'irregularities' in lower_text:
            details['issue_type'] = 'irregularities'
            details['severity'] = 'critical'
        elif 'auditor' in lower_text and ('resign' in lower_text or 'concern' in lower_text):
            details['issue_type'] = 'auditor_concern'
            details['severity'] = 'critical'
        elif 'revise' in lower_text and ('financial' in lower_text or 'prior' in lower_text):
            details['issue_type'] = 'revision'
            details['severity'] = 'high'
        elif 'delay' in lower_text and ('filing' in lower_text or '10-k' in lower_text or '10-q' in lower_text):
            details['issue_type'] = 'filing_delay'
            details['severity'] = 'high'
        else:
            details['issue_type'] = 'accounting_issue'
            details['severity'] = 'high'

        # Check for specific indicators
        if 'fraud' in lower_text:
            details['fraud_indication'] = True
            details['severity'] = 'critical'

        if 'sec' in lower_text and ('investigation' in lower_text or 'inquiry' in lower_text):
            details['sec_involvement'] = True

        return details
