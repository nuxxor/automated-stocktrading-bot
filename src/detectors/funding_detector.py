"""
Funding/Investment detector.

Detects:
- Series A/B/C/D/E funding rounds
- Private placements
- Strategic investments
- Venture capital investments
- Major company investments (e.g., "Microsoft invests $500M in...")
"""

import re
from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import (
    FUNDING_PATTERNS,
    SERIES_ROUND_PATTERN,
    PRESTIGIOUS_INVESTORS,
    DILUTION_PATTERNS,
)
from ..extractors.number_extractor import extract_dollar_amounts


_CAPEX_INVESTMENT_PATTERNS = re.compile(
    r'\b('
    r'plant|facility|factory|manufactur(?:ing|e)|production|warehouse|'
    r'data\s+center|campus|site|expan(?:d|ds|ding|sion)|'
    r'build(?:s|ing)?|construction|new\s+(?:plant|facility|factory)'
    r')\b',
    re.IGNORECASE,
)


class FundingDetector(BaseDetector):
    """Detect funding rounds and major investments"""

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.FUNDING_RAISE

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for funding pattern match
        if not FUNDING_PATTERNS.search(full_text):
            return False, {}

        # Exclude internal capex headlines like:
        # "Company to invest $X in [plant/facility] ..." (not a funding raise).
        if re.search(r'\binvest(?:s|ed|ing)?\b', full_text, re.IGNORECASE) and _CAPEX_INVESTMENT_PATTERNS.search(full_text):
            return False, {}

        # Filter out dilutive offerings (secondary, ATM, convertible notes)
        # These are NEGATIVE for stock price
        if DILUTION_PATTERNS.search(full_text):
            return False, {}

        # Extract amounts
        amounts = extract_dollar_amounts(full_text)
        if not amounts:
            return False, {}

        # Require meaningful amount (at least $1M)
        max_amount = max(amounts)
        if max_amount < 1:  # Less than $1M
            return False, {}

        details = self.extract_details(full_text)
        details['deal_value_millions'] = max_amount

        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Extract series round (A, B, C, etc.)
        series_match = SERIES_ROUND_PATTERN.search(full_text)
        if series_match:
            details['series_round'] = series_match.group(1).upper()

        # Check for prestigious investors
        text_upper = full_text.upper()
        for investor in PRESTIGIOUS_INVESTORS:
            if investor in text_upper:
                details['prestigious_investor'] = True
                details['lead_investor'] = investor.title()
                break

        # Check for seed round
        if 'seed' in full_text.lower():
            details['series_round'] = 'SEED'

        # Check if it's a private placement
        if 'private placement' in full_text.lower():
            details['is_private_placement'] = True

        return details
