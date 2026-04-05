"""
Activist investor / 13D filing detector.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import ACTIVIST_PATTERNS
from ..extractors.number_extractor import extract_stake_percentage


class Activist13DDetector(BaseDetector):
    """Detect activist investor involvement and 13D filings"""

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.ACTIVIST_13D

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for activist patterns
        if not ACTIVIST_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)

        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Extract stake percentage
        stake = extract_stake_percentage(full_text)
        if stake:
            details['stake_percentage'] = stake

        return details
