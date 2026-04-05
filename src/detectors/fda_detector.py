"""
FDA/Biotech detectors.

Separates FDA events into two categories:
1. FDA_APPROVAL - Actual FDA approval (NDA, BLA approved) - higher reliability
2. FDA_DESIGNATION - BTD, Fast Track, Orphan Drug status - lower reliability (not approval)
"""

from typing import Dict, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import (
    FDA_NEGATIVE_PATTERNS,
    FDA_ACTUAL_APPROVAL_PATTERNS,
    FDA_DESIGNATION_PATTERNS,
    FDA_TRIAL_DESIGN_APPROVAL_PATTERNS,
)


class FDAApprovalDetector(BaseDetector):
    """
    Detect actual FDA approvals.

    Only triggers on confirmed regulatory approvals:
    - "FDA approved"
    - "Receives FDA approval"
    - "NDA approval"
    - "BLA approval"

    Does NOT trigger on designations (BTD, Fast Track) - those go to FDADesignationDetector.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.FDA_APPROVAL

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for actual FDA approval patterns
        if not FDA_ACTUAL_APPROVAL_PATTERNS.search(full_text):
            return False, {}

        # Filter out negative outcomes
        if FDA_NEGATIVE_PATTERNS.search(full_text):
            return False, {}

        # Filter out trial/study design approvals - these are NOT drug/device approvals
        # Example: "FDA approved the BENEFIT-HF trial design" is procedural, not market-moving
        if FDA_TRIAL_DESIGN_APPROVAL_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {'fda_event': 'approval'}

        # Determine approval type
        if 'nda approval' in lower_text or 'nda approved' in lower_text:
            details['approval_type'] = 'NDA'
        elif 'bla approval' in lower_text or 'bla approved' in lower_text:
            details['approval_type'] = 'BLA'
        elif 'full approval' in lower_text:
            details['approval_type'] = 'full'
        else:
            details['approval_type'] = 'standard'

        return details


class FDADesignationDetector(BaseDetector):
    """
    Detect FDA designations (NOT actual approval).

    These are regulatory milestones that can be positive but are NOT approvals:
    - Breakthrough Therapy Designation (BTD)
    - Fast Track Designation
    - Orphan Drug Designation/Status
    - Priority Review Designation

    Lower reliability than actual approval because:
    - Designation ≠ approval
    - Drug can still fail after designation
    - RVMD example: BTD announced but price was dominated by M&A rumor

    Still newsworthy but lower priority signal.
    """

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.FDA_DESIGNATION

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for designation patterns
        if not FDA_DESIGNATION_PATTERNS.search(full_text):
            return False, {}

        # Filter out negative outcomes
        if FDA_NEGATIVE_PATTERNS.search(full_text):
            return False, {}

        # Make sure this is NOT an actual approval
        if FDA_ACTUAL_APPROVAL_PATTERNS.search(full_text):
            return False, {}  # Let FDAApprovalDetector handle it

        details = self.extract_details(full_text)
        return True, details

    def extract_details(self, full_text: str) -> Dict:
        lower_text = full_text.lower()
        details = {}

        # Determine designation type
        if 'breakthrough therapy' in lower_text or 'btd' in lower_text:
            details['fda_event'] = 'breakthrough_therapy_designation'
            details['designation_type'] = 'BTD'
        elif 'fast track' in lower_text:
            details['fda_event'] = 'fast_track_designation'
            details['designation_type'] = 'fast_track'
        elif 'orphan drug' in lower_text or 'orphan designation' in lower_text:
            details['fda_event'] = 'orphan_drug_designation'
            details['designation_type'] = 'orphan'
        elif 'priority review' in lower_text:
            details['fda_event'] = 'priority_review_designation'
            details['designation_type'] = 'priority_review'
        else:
            details['fda_event'] = 'fda_designation'
            details['designation_type'] = 'other'

        return details
