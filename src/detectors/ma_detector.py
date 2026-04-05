"""
M&A (Mergers & Acquisitions) detector.
Detects both target and acquirer roles.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import (
    MA_PATTERNS,
    MA_TARGET_PATTERNS,
    MA_ACQUIRER_PATTERNS,
    MA_SPECULATIVE_PATTERNS,
    PRICE_PER_SHARE_PATTERN
)
from ..extractors.number_extractor import extract_dollar_amounts, extract_price_per_share


class MATargetDetector(BaseDetector):
    """Detect M&A target (company being acquired)"""

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.MA_TARGET

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for M&A patterns
        if not MA_PATTERNS.search(full_text):
            return False, {}

        # IMPORTANT: Filter out speculative M&A language
        # e.g., "could be acquired", "Trump signals support for purchase"
        if MA_SPECULATIVE_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)

        # Determine if this is target or acquirer
        if MA_TARGET_PATTERNS.search(full_text):
            details['role'] = 'target'
            return True, details

        # If acquirer pattern found, this detector should not match
        if MA_ACQUIRER_PATTERNS.search(full_text):
            return False, {}

        # Ambiguous M&A language: do not assume target (too many false positives).
        return False, {}

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Extract deal value
        amounts = extract_dollar_amounts(full_text)
        if amounts:
            details['deal_value_millions'] = max(amounts)

        # Extract price per share
        price = extract_price_per_share(full_text)
        if price:
            details['price_per_share'] = price

        return details


class MAAcquirerDetector(BaseDetector):
    """Detect M&A acquirer (company making acquisition)"""

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.MA_ACQUIRER

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for M&A patterns
        if not MA_PATTERNS.search(full_text):
            return False, {}

        # IMPORTANT: Filter out speculative M&A language
        if MA_SPECULATIVE_PATTERNS.search(full_text):
            return False, {}

        # Must have acquirer-specific language
        if not MA_ACQUIRER_PATTERNS.search(full_text):
            return False, {}

        # Should NOT be a target
        if MA_TARGET_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        details['role'] = 'acquirer'
        details['is_acquirer'] = True

        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Extract deal value
        amounts = extract_dollar_amounts(full_text)
        if amounts:
            details['deal_value_millions'] = max(amounts)

        return details
