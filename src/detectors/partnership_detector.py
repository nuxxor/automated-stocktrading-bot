"""
Strategic partnership detector.

Detects NEW partnership announcements with financial commitments.
Filters out vague mentions of existing/historical partnerships.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import (
    PARTNERSHIP_PATTERNS,
    PARTNERSHIP_VAGUE_PATTERNS,
    EXCLUSIVE_COMMITMENT_PATTERN,
)
from ..extractors.number_extractor import extract_dollar_amounts


class PartnershipDetector(BaseDetector):
    """
    Detect strategic partnerships with financial commitments.

    Requires:
    1. Active partnership language (announces, enters, signs, partners with, etc.)
    2. Dollar amount mentioned (for materiality)

    Filters out:
    - Vague mentions of existing partnerships
    - Revenue goals/expansion plans that aren't actual deals
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.PARTNERSHIP

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for active partnership announcement patterns
        if not PARTNERSHIP_PATTERNS.search(full_text):
            return False, {}

        # Filter out vague/non-actionable partnership mentions
        if PARTNERSHIP_VAGUE_PATTERNS.search(full_text):
            return False, {}

        # Require financial commitment for reliability
        amounts = extract_dollar_amounts(full_text)
        if not amounts:
            return False, {}

        details = self.extract_details(full_text)
        details['deal_value_millions'] = max(amounts)

        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Check for exclusive/commitment language
        if EXCLUSIVE_COMMITMENT_PATTERN.search(full_text):
            details['exclusive'] = True

        return details
