"""
Product Recall detector.
Detects FDA recalls, safety issues, and manufacturing problems.

WARNING SIGNAL: Not a short recommendation - alerts watchlist holders of risk.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import PRODUCT_RECALL_PATTERNS


class ProductRecallDetector(BaseDetector):
    """
    Detect product recalls and safety issues.

    Triggers on:
    - "Announces voluntary recall"
    - "FDA recall"
    - "Safety issue identified"
    - "Manufacturing defect"
    - "Contamination found"

    This is a WARNING signal for watchlist holders, not a short recommendation.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.PRODUCT_RECALL

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        if not PRODUCT_RECALL_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['signal_direction'] = 'bearish'
        details['is_warning'] = True
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine recall type
        if 'fda' in lower_text and 'recall' in lower_text:
            details['recall_type'] = 'fda_recall'
            details['severity'] = 'critical'
        elif 'voluntary' in lower_text:
            details['recall_type'] = 'voluntary_recall'
            details['severity'] = 'high'
        elif 'safety' in lower_text:
            details['recall_type'] = 'safety_issue'
            details['severity'] = 'critical'
        elif 'contamination' in lower_text:
            details['recall_type'] = 'contamination'
            details['severity'] = 'critical'
        elif 'defect' in lower_text:
            details['recall_type'] = 'defect'
            details['severity'] = 'high'
        elif 'manufacturing' in lower_text:
            details['recall_type'] = 'manufacturing_issue'
            details['severity'] = 'medium'
        else:
            details['recall_type'] = 'product_recall'
            details['severity'] = 'high'

        # Determine product type
        if 'drug' in lower_text or 'medication' in lower_text:
            details['product_category'] = 'pharmaceutical'
        elif 'device' in lower_text:
            details['product_category'] = 'medical_device'
        elif 'vehicle' in lower_text or 'car' in lower_text:
            details['product_category'] = 'automotive'
        elif 'food' in lower_text:
            details['product_category'] = 'food'

        # Check for adverse events
        if 'adverse' in lower_text or 'injury' in lower_text or 'death' in lower_text:
            details['has_adverse_events'] = True
            details['severity'] = 'critical'

        return details
