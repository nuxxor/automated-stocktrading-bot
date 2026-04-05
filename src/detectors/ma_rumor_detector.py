"""
M&A Rumor detector.
Detects speculative M&A news: "in talks", "reportedly", "exploring acquisition".
Lower confidence than confirmed M&A as these may not materialize.
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import MA_RUMOR_PATTERNS, MA_PATTERNS


class MARumorDetector(BaseDetector):
    """
    Detect M&A rumors and speculation.

    This catches news like:
    - "Company X in talks to acquire Company Y"
    - "Company reportedly exploring acquisition"
    - "Sources say merger discussions ongoing"

    Lower reliability than confirmed M&A (MA_TARGET/MA_ACQUIRER) because:
    - Many rumored deals never close
    - Price often retraces if deal falls through
    - AbbVie/RVMD example: +28% on rumor -> -11% on denial
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.MA_RUMOR

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for rumor patterns
        if not MA_RUMOR_PATTERNS.search(full_text):
            return False, {}

        # Make sure it's NOT a confirmed deal (those go to MA_TARGET/MA_ACQUIRER)
        if MA_PATTERNS.search(full_text):
            # Has both rumor language AND confirmed language - could be update
            # Check if headline specifically has confirmed language
            if MA_PATTERNS.search(headline):
                return False, {}  # Let confirmed M&A detector handle it

        details = self.extract_details(full_text)
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {'is_rumor': True}

        # Determine rumor type
        lower_text = full_text.lower()

        if 'in talks' in lower_text or 'discussions' in lower_text:
            details['rumor_type'] = 'in_talks'
        elif 'reportedly' in lower_text:
            details['rumor_type'] = 'reportedly'
        elif 'exploring' in lower_text or 'considering' in lower_text:
            details['rumor_type'] = 'exploring'
        elif 'sources say' in lower_text or 'people familiar' in lower_text:
            details['rumor_type'] = 'sources'
        else:
            details['rumor_type'] = 'speculation'

        # Try to determine if target or acquirer
        if 'to be acquired' in lower_text or 'could be sold' in lower_text:
            details['role'] = 'potential_target'
        elif 'to acquire' in lower_text or 'looking to buy' in lower_text:
            details['role'] = 'potential_acquirer'
        else:
            details['role'] = 'unknown'

        return details
