"""
Index addition and uplisting detector.
Detects S&P 500, Russell, Nasdaq 100 additions and exchange uplistings.
"""

import re
from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import (
    INDEX_PATTERNS,
    UPLISTING_PATTERN
)


class IndexAdditionDetector(BaseDetector):
    """Detect index additions (S&P 500, Russell, Nasdaq 100)"""

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.INDEX_ADDITION

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for index patterns
        if not INDEX_PATTERNS.search(full_text):
            return False, {}

        # Check if this is uplisting (higher priority detector)
        if UPLISTING_PATTERN.search(full_text):
            return False, {}

        details = self.extract_details(full_text)

        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Determine which index
        if re.search(r's&p\s+500', full_text, re.IGNORECASE):
            details['index'] = 'S&P 500'
            details['index_name'] = 'S&P 500'
        elif re.search(r'russell\s+2000', full_text, re.IGNORECASE):
            details['index'] = 'Russell 2000'
            details['index_name'] = 'Russell 2000'
        elif re.search(r'russell\s+1000', full_text, re.IGNORECASE):
            details['index'] = 'Russell 1000'
            details['index_name'] = 'Russell 1000'
        elif re.search(r'nasdaq\s+100', full_text, re.IGNORECASE):
            details['index'] = 'Nasdaq 100'
            details['index_name'] = 'Nasdaq 100'

        return details


class UplistingDetector(BaseDetector):
    """Detect uplisting to major exchanges"""

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.UPLISTING

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for uplisting patterns
        if not UPLISTING_PATTERN.search(full_text):
            return False, {}

        details = self.extract_details(full_text)

        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Determine target exchange
        if re.search(r'nasdaq', full_text, re.IGNORECASE):
            details['target_exchange'] = 'NASDAQ'
        elif re.search(r'nyse', full_text, re.IGNORECASE):
            details['target_exchange'] = 'NYSE'

        return details
