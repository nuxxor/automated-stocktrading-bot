"""
Share buyback/repurchase detector.

IMPORTANT: Buyback announcements can be a bull trap when accompanied by
negative guidance. Example: CSGP (Jan 2026) announced $1.5B buyback but
also delayed profitability timeline -> stock dropped 8%.

This detector flags when buyback + negative guidance appear together.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import BUYBACK_PATTERNS, GUIDANCE_NEGATIVE_PATTERNS
from ..extractors.number_extractor import extract_dollar_amounts


class BuybackDetector(BaseDetector):
    """
    Detect share repurchase announcements.

    Includes negative guidance detection to avoid bull traps where
    a company announces buyback to offset bad news.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.BUYBACK

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for buyback patterns
        if not BUYBACK_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text, body)

        # If negative guidance detected, add warning flag
        # The confidence scorer can use this to reduce score
        if details.get('has_negative_guidance'):
            details['warning'] = 'buyback_with_bad_guidance'

        return True, details

    def extract_details(self, full_text: str, body: str = '') -> Dict:
        details = {}

        # Extract buyback value
        amounts = extract_dollar_amounts(full_text)
        if amounts:
            details['buyback_value_millions'] = max(amounts)

        # Check for negative guidance in body (not just headline)
        # This is critical - CSGP case: buyback headline but bad guidance in body
        if GUIDANCE_NEGATIVE_PATTERNS.search(full_text):
            details['has_negative_guidance'] = True
            details['guidance_risk'] = 'high'
        elif body and GUIDANCE_NEGATIVE_PATTERNS.search(body):
            details['has_negative_guidance'] = True
            details['guidance_risk'] = 'medium'
        else:
            details['has_negative_guidance'] = False

        return details
