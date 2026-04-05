"""
Clinical Trial Positive detector.
Detects positive clinical trial results: Phase 2/3 success, endpoints met.
"""

import re
from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import CLINICAL_POSITIVE_PATTERNS, CLINICAL_NEGATIVE_PATTERNS


class ClinicalPositiveDetector(BaseDetector):
    """
    Detect positive clinical trial results.

    This catches news like:
    - "Phase 3 trial meets primary endpoint"
    - "Positive top-line data from pivotal study"
    - "Statistically significant improvement in efficacy"
    - "Primary and secondary endpoints achieved"

    Note: Different from FDA_APPROVAL (regulatory action) and FDA_DESIGNATION (BTD, Fast Track).
    This is specifically for clinical trial outcome news.
    """

    # Phase extraction pattern
    PHASE_PATTERN = re.compile(
        r'phase\s+(?P<phase>2b?|3[ab]?|ii[ab]?|iii[ab]?)',
        re.IGNORECASE
    )

    # Drug/indication extraction
    INDICATION_KEYWORDS = [
        'cancer', 'tumor', 'oncology', 'leukemia', 'lymphoma', 'melanoma',
        'diabetes', 'obesity', 'cardiovascular', 'heart', 'stroke',
        'alzheimer', 'parkinson', 'neurological', 'cns',
        'rheumatoid', 'arthritis', 'autoimmune', 'inflammatory',
        'covid', 'vaccine', 'infectious', 'viral', 'bacterial',
        'rare disease', 'orphan', 'genetic',
        'psoriasis', 'eczema', 'dermatology',
        'asthma', 'copd', 'respiratory', 'lung',
        'liver', 'kidney', 'renal', 'hepatic'
    ]

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.CLINICAL_POSITIVE

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # First check for negative patterns (exclude failures)
        if CLINICAL_NEGATIVE_PATTERNS.search(full_text):
            return False, {}

        # Check for positive clinical patterns
        if not CLINICAL_POSITIVE_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Extract trial phase
        phase_match = self.PHASE_PATTERN.search(full_text)
        if phase_match:
            phase = phase_match.group('phase').upper()
            # Normalize Roman numerals
            phase = phase.replace('III', '3').replace('II', '2')
            details['trial_phase'] = phase

        # Determine what was met
        lower_text = full_text.lower()

        if 'primary' in lower_text and 'endpoint' in lower_text:
            details['primary_endpoint_met'] = True
        if 'secondary' in lower_text and 'endpoint' in lower_text:
            details['secondary_endpoint_met'] = True
        if 'statistically significant' in lower_text:
            details['statistically_significant'] = True

        # Determine result type
        if 'top-line' in lower_text or 'topline' in lower_text:
            details['result_type'] = 'topline'
        elif 'pivotal' in lower_text:
            details['result_type'] = 'pivotal'
        elif 'late-stage' in lower_text or 'late stage' in lower_text:
            details['result_type'] = 'late_stage'
        else:
            details['result_type'] = 'trial_success'

        # Try to extract indication
        for indication in self.INDICATION_KEYWORDS:
            if indication in lower_text:
                details['indication'] = indication
                break

        return details
