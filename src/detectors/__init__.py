"""
Catalyst detectors module.

Updated Jan 2026: Added new detectors based on real-world analysis:
- MARumorDetector: "in talks", "reportedly" patterns (55% reliability)
- ClinicalPositiveDetector: Phase 2/3 success, endpoints met (80% reliability)
- FDADesignationDetector: BTD, Fast Track, Orphan Drug (65% reliability - NOT approval)

NEGATIVE CATALYSTS (Warning signals - not short recommendations):
- FDARejectionDetector: CRL, FDA rejects (-90%)
- GuidanceCutDetector: Lowers outlook (-85%)
- ClinicalFailureDetector: Trial fails endpoints (-85%)
- EarningsMissDetector: EPS/revenue miss (-80%)
- ProductRecallDetector: FDA recall, safety issue (-80%)
- RestatementDetector: Accounting restatement (-80%)
- LawsuitDetector: Class action, SEC investigation (-75%)
- DebtDowngradeDetector: Credit downgrade (-75%)
- DelistingWarningDetector: Compliance notice (-70%)
- ExecutiveDepartureDetector: CEO/CFO resignation (-65%)
"""

from typing import List

from .base import BaseDetector

# ===== POSITIVE CATALYSTS (Bullish) =====
from .ma_detector import MATargetDetector, MAAcquirerDetector
from .ma_rumor_detector import MARumorDetector
from .earnings_detector import EarningsBeatDetector
from .fda_detector import FDAApprovalDetector, FDADesignationDetector
from .clinical_detector import ClinicalPositiveDetector
from .contract_detector import MajorContractDetector
from .analyst_detector import AnalystUpgradeDetector
from .index_detector import IndexAdditionDetector, UplistingDetector
from .buyback_detector import BuybackDetector
from .dividend_detector import DividendDetector
from .activist_detector import Activist13DDetector
from .partnership_detector import PartnershipDetector
from .funding_detector import FundingDetector

# ===== NEGATIVE CATALYSTS (Bearish/Warning) =====
from .fda_rejection_detector import FDARejectionDetector
from .guidance_cut_detector import GuidanceCutDetector
from .clinical_failure_detector import ClinicalFailureDetector
from .earnings_miss_detector import EarningsMissDetector
from .recall_detector import ProductRecallDetector
from .restatement_detector import RestatementDetector
from .lawsuit_detector import LawsuitDetector
from .debt_downgrade_detector import DebtDowngradeDetector
from .delisting_warning_detector import DelistingWarningDetector
from .executive_departure_detector import ExecutiveDepartureDetector


def get_all_detectors() -> List[BaseDetector]:
    """
    Get all POSITIVE detector instances in priority order.

    Order matters - higher priority detectors should be checked first
    to avoid false matches on lower priority catalysts.

    Priority Order (by reliability):
    - MA_TARGET: 95% - Confirmed acquisition target
    - EARNINGS_BEAT: 87% - Earnings beat >10%
    - FDA_APPROVAL: 85% - Actual FDA approval (NDA/BLA)
    - CLINICAL_POSITIVE: 80% - Phase 2/3 success, endpoints met
    - MAJOR_CONTRACT: 80% - Contract >5% revenue
    - FUNDING_RAISE: 78% - Series A/B/C
    - ANALYST_UPGRADE: 75%
    - INDEX_ADDITION: 70%
    - BUYBACK: 70%
    - ACTIVIST_13D: 70%
    - FDA_DESIGNATION: 65% - BTD, Fast Track (NOT approval)
    - UPLISTING: 65%
    - DIVIDEND: 60%
    - MA_RUMOR: 55% - "in talks", "reportedly"
    - PARTNERSHIP: 50%
    - MA_ACQUIRER: 40%
    """
    return [
        # Highest priority (95%)
        MATargetDetector(),

        # High priority (85-87%)
        EarningsBeatDetector(),
        FDAApprovalDetector(),

        # Medium-high priority (75-80%)
        ClinicalPositiveDetector(),  # 80% - Phase 2/3 success
        MajorContractDetector(),
        FundingDetector(),  # 78% - Series A/B/C, investments
        AnalystUpgradeDetector(),

        # Medium priority (65-70%)
        IndexAdditionDetector(),
        BuybackDetector(),
        Activist13DDetector(),
        FDADesignationDetector(),  # 65% - BTD, Fast Track (not approval)
        UplistingDetector(),

        # Lower priority (50-60%)
        DividendDetector(),
        MARumorDetector(),  # 55% - "in talks", speculative
        PartnershipDetector(),

        # Lowest priority (40%)
        MAAcquirerDetector(),
    ]


def get_negative_detectors() -> List[BaseDetector]:
    """
    Get all NEGATIVE detector instances in priority order.

    These are WARNING signals for watchlist holders, not short recommendations.
    Ordered by severity (most severe first):

    - FDA_REJECTION: -90% - CRL, FDA rejects
    - GUIDANCE_CUT: -85% - Lowers outlook
    - CLINICAL_FAILURE: -85% - Trial fails endpoints
    - EARNINGS_MISS: -80% - EPS/revenue miss
    - PRODUCT_RECALL: -80% - FDA recall, safety issue
    - RESTATEMENT: -80% - Accounting restatement
    - LAWSUIT_FILED: -75% - Class action, SEC investigation
    - DEBT_DOWNGRADE: -75% - Credit downgrade
    - DELISTING_WARNING: -70% - Compliance notice
    - EXECUTIVE_DEPARTURE: -65% - CEO/CFO resignation
    """
    return [
        # Highest severity (-90%)
        FDARejectionDetector(),

        # High severity (-85%)
        GuidanceCutDetector(),
        ClinicalFailureDetector(),

        # Medium-high severity (-80%)
        EarningsMissDetector(),
        ProductRecallDetector(),
        RestatementDetector(),

        # Medium severity (-75%)
        LawsuitDetector(),
        DebtDowngradeDetector(),

        # Lower severity (-65 to -70%)
        DelistingWarningDetector(),
        ExecutiveDepartureDetector(),
    ]


def get_all_detectors_with_negative() -> List[BaseDetector]:
    """
    Get both positive AND negative detectors.

    Positive detectors are checked first, then negative.
    Use this when you want to detect all types of catalysts.
    """
    return get_all_detectors() + get_negative_detectors()


__all__ = [
    # Base class
    'BaseDetector',

    # Positive catalyst detectors
    'MATargetDetector',
    'MAAcquirerDetector',
    'MARumorDetector',
    'EarningsBeatDetector',
    'FDAApprovalDetector',
    'FDADesignationDetector',
    'ClinicalPositiveDetector',
    'MajorContractDetector',
    'FundingDetector',
    'AnalystUpgradeDetector',
    'IndexAdditionDetector',
    'UplistingDetector',
    'BuybackDetector',
    'DividendDetector',
    'Activist13DDetector',
    'PartnershipDetector',

    # Negative catalyst detectors (warnings)
    'FDARejectionDetector',
    'GuidanceCutDetector',
    'ClinicalFailureDetector',
    'EarningsMissDetector',
    'ProductRecallDetector',
    'RestatementDetector',
    'LawsuitDetector',
    'DebtDowngradeDetector',
    'DelistingWarningDetector',
    'ExecutiveDepartureDetector',

    # Factory functions
    'get_all_detectors',
    'get_negative_detectors',
    'get_all_detectors_with_negative',
]
