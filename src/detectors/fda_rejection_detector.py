"""
FDA Rejection detector.
Detects Complete Response Letters (CRL) and FDA rejections.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import FDA_REJECTION_PATTERNS


class FDARejectionDetector(BaseDetector):
    """
    Detect FDA rejections and Complete Response Letters.

    Triggers on:
    - "Receives Complete Response Letter"
    - "FDA rejects application"
    - "FDA declines to approve"
    - "CRL issued"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.FDA_REJECTION

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not FDA_REJECTION_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine rejection type
        if 'complete response letter' in lower_text or 'crl' in lower_text:
            details['rejection_type'] = 'CRL'
            details['severity'] = 'high'
        elif 'reject' in lower_text or 'denied' in lower_text:
            details['rejection_type'] = 'rejection'
            details['severity'] = 'critical'
        elif 'additional' in lower_text and ('data' in lower_text or 'studies' in lower_text):
            details['rejection_type'] = 'additional_data_required'
            details['severity'] = 'medium'
        else:
            details['rejection_type'] = 'regulatory_setback'
            details['severity'] = 'medium'

        # Check for specific drug/application type
        if 'nda' in lower_text:
            details['application_type'] = 'NDA'
        elif 'bla' in lower_text:
            details['application_type'] = 'BLA'

        return details
