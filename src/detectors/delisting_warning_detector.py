"""
Delisting Warning detector.
Detects compliance notices, delisting risks, and exchange warnings.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import DELISTING_WARNING_PATTERNS


class DelistingWarningDetector(BaseDetector):
    """
    Detect delisting warnings and compliance issues.

    Triggers on:
    - "Receives compliance notice"
    - "Non-compliance with listing requirements"
    - "Delisting warning"
    - "Fails to meet minimum bid price"
    - "Transfer to OTC"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.DELISTING_WARNING

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not DELISTING_WARNING_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine exchange
        if 'nasdaq' in lower_text:
            details['exchange'] = 'NASDAQ'
        elif 'nyse' in lower_text:
            details['exchange'] = 'NYSE'

        # Determine warning type
        if 'delist' in lower_text:
            details['warning_type'] = 'delisting_notice'
            details['severity'] = 'critical'
        elif 'compliance' in lower_text or 'deficiency' in lower_text:
            details['warning_type'] = 'compliance_notice'
            details['severity'] = 'high'
        elif 'bid price' in lower_text or 'share price' in lower_text:
            details['warning_type'] = 'minimum_price_violation'
            details['severity'] = 'high'
        elif 'equity' in lower_text and 'requirement' in lower_text:
            details['warning_type'] = 'equity_requirement'
            details['severity'] = 'high'
        elif 'otc' in lower_text or 'pink sheet' in lower_text:
            details['warning_type'] = 'transfer_to_otc'
            details['severity'] = 'critical'
        else:
            details['warning_type'] = 'listing_concern'
            details['severity'] = 'medium'

        # Check for immediate risk
        if any(phrase in lower_text for phrase in ['may be delisted', 'could be delisted', 'will be delisted']):
            details['imminent_delisting'] = True
            details['severity'] = 'critical'

        return details
