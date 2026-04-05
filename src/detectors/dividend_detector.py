"""
Dividend increase detector.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import DIVIDEND_PATTERNS
from ..extractors.number_extractor import extract_dividend_per_share


class DividendDetector(BaseDetector):
    """Detect dividend increases"""

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.DIVIDEND

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for dividend patterns
        if not DIVIDEND_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)

        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Extract dividend per share
        div = extract_dividend_per_share(full_text)
        if div:
            details['dividend_per_share'] = div

        return details
