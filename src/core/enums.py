"""
Catalyst type enumeration and priority definitions.
"""

from enum import Enum
from typing import Dict


class CatalystType(Enum):
    """Signal types ranked by reliability"""
    # ===== POSITIVE CATALYSTS (Bullish) =====
    MA_TARGET = "M&A_TARGET"           # 95% reliability - confirmed acquisition target
    EARNINGS_BEAT = "EARNINGS_BEAT"    # 87% reliability (>10% beat)
    FDA_APPROVAL = "FDA_APPROVAL"      # 85% reliability - actual FDA approval
    CLINICAL_POSITIVE = "CLINICAL_POSITIVE"  # 80% reliability - Phase 2/3 success, endpoints met
    MAJOR_CONTRACT = "MAJOR_CONTRACT"  # 80% reliability (>5% revenue)
    FUNDING_RAISE = "FUNDING_RAISE"    # 78% reliability (Series A/B/C, investments)
    ANALYST_UPGRADE = "ANALYST_UPGRADE" # 75% reliability
    INDEX_ADDITION = "INDEX_ADDITION"   # 70% reliability
    BUYBACK = "BUYBACK"                # 70% reliability
    ACTIVIST_13D = "ACTIVIST_13D"      # 70% reliability
    FDA_DESIGNATION = "FDA_DESIGNATION" # 65% reliability - BTD, Fast Track, Orphan Drug (not approval)
    UPLISTING = "UPLISTING"            # 65% reliability
    DIVIDEND = "DIVIDEND"              # 60% reliability
    MA_RUMOR = "M&A_RUMOR"             # 55% reliability - "in talks", "reportedly", speculative
    PARTNERSHIP = "PARTNERSHIP"        # Variable (needs validation)
    MA_ACQUIRER = "M&A_ACQUIRER"       # 40% reliability (usually negative)

    # ===== NEGATIVE CATALYSTS (Bearish/Warning) =====
    # These are WARNING signals only - not short recommendations
    FDA_REJECTION = "FDA_REJECTION"           # -90% - CRL, FDA rejects application
    GUIDANCE_CUT = "GUIDANCE_CUT"             # -85% - Company lowers guidance/outlook
    CLINICAL_FAILURE = "CLINICAL_FAILURE"     # -85% - Trial failed endpoints, discontinued
    EARNINGS_MISS = "EARNINGS_MISS"           # -80% - EPS/revenue miss expectations
    PRODUCT_RECALL = "PRODUCT_RECALL"         # -80% - FDA recall, safety issue
    RESTATEMENT = "RESTATEMENT"               # -80% - Accounting restatement, revises financials
    LAWSUIT_FILED = "LAWSUIT_FILED"           # -75% - Class action, SEC investigation
    DEBT_DOWNGRADE = "DEBT_DOWNGRADE"         # -75% - Credit rating downgrade
    DELISTING_WARNING = "DELISTING_WARNING"   # -70% - Compliance notice, delisting risk
    EXECUTIVE_DEPARTURE = "EXECUTIVE_DEPARTURE" # -65% - CEO/CFO resignation

    UNKNOWN = "UNKNOWN"


# Priority scoring (higher = more reliable for bullish, more negative = more reliable for bearish)
CATALYST_PRIORITY: Dict[CatalystType, int] = {
    # Positive catalysts (bullish)
    CatalystType.MA_TARGET: 100,
    CatalystType.EARNINGS_BEAT: 87,
    CatalystType.FDA_APPROVAL: 85,
    CatalystType.CLINICAL_POSITIVE: 80,
    CatalystType.MAJOR_CONTRACT: 80,
    CatalystType.FUNDING_RAISE: 78,
    CatalystType.ANALYST_UPGRADE: 75,
    CatalystType.INDEX_ADDITION: 70,
    CatalystType.BUYBACK: 70,
    CatalystType.ACTIVIST_13D: 70,
    CatalystType.FDA_DESIGNATION: 65,
    CatalystType.UPLISTING: 65,
    CatalystType.DIVIDEND: 60,
    CatalystType.MA_RUMOR: 55,
    CatalystType.PARTNERSHIP: 50,
    CatalystType.MA_ACQUIRER: 40,
    # Negative catalysts (bearish/warning) - negative scores indicate downside risk
    CatalystType.FDA_REJECTION: -90,
    CatalystType.GUIDANCE_CUT: -85,
    CatalystType.CLINICAL_FAILURE: -85,
    CatalystType.EARNINGS_MISS: -80,
    CatalystType.PRODUCT_RECALL: -80,
    CatalystType.RESTATEMENT: -80,
    CatalystType.LAWSUIT_FILED: -75,
    CatalystType.DEBT_DOWNGRADE: -75,
    CatalystType.DELISTING_WARNING: -70,
    CatalystType.EXECUTIVE_DEPARTURE: -65,
    CatalystType.UNKNOWN: 0
}


# Catalyst type descriptions for UI/reports
CATALYST_DESCRIPTIONS: Dict[CatalystType, str] = {
    # Positive catalysts
    CatalystType.MA_TARGET: "Company being acquired (confirmed)",
    CatalystType.EARNINGS_BEAT: "Earnings beat expectations",
    CatalystType.FDA_APPROVAL: "FDA approval granted",
    CatalystType.CLINICAL_POSITIVE: "Positive clinical trial results (Phase 2/3 success, endpoints met)",
    CatalystType.MAJOR_CONTRACT: "Major contract awarded",
    CatalystType.FUNDING_RAISE: "Funding round or major investment",
    CatalystType.ANALYST_UPGRADE: "Analyst upgrade or PT raise",
    CatalystType.INDEX_ADDITION: "Added to major index",
    CatalystType.BUYBACK: "Share repurchase announced",
    CatalystType.ACTIVIST_13D: "Activist investor involvement",
    CatalystType.FDA_DESIGNATION: "FDA designation (BTD, Fast Track, Orphan Drug - not approval)",
    CatalystType.UPLISTING: "Uplisting to major exchange",
    CatalystType.DIVIDEND: "Dividend increase",
    CatalystType.MA_RUMOR: "M&A rumor/speculation (in talks, reportedly)",
    CatalystType.PARTNERSHIP: "Strategic partnership",
    CatalystType.MA_ACQUIRER: "Company making acquisition",
    # Negative catalysts (warnings)
    CatalystType.FDA_REJECTION: "⚠️ FDA rejection (CRL issued)",
    CatalystType.GUIDANCE_CUT: "⚠️ Company lowered guidance/outlook",
    CatalystType.CLINICAL_FAILURE: "⚠️ Clinical trial failed endpoints",
    CatalystType.EARNINGS_MISS: "⚠️ Earnings missed expectations",
    CatalystType.PRODUCT_RECALL: "⚠️ Product recall or safety issue",
    CatalystType.RESTATEMENT: "⚠️ Accounting restatement",
    CatalystType.LAWSUIT_FILED: "⚠️ Class action or SEC investigation",
    CatalystType.DEBT_DOWNGRADE: "⚠️ Credit rating downgrade",
    CatalystType.DELISTING_WARNING: "⚠️ Delisting/compliance warning",
    CatalystType.EXECUTIVE_DEPARTURE: "⚠️ Executive departure (CEO/CFO)",
    CatalystType.UNKNOWN: "Unknown catalyst"
}


# Emoji mapping for Telegram notifications
CATALYST_EMOJI: Dict[CatalystType, str] = {
    # Positive catalysts
    CatalystType.MA_TARGET: "🎯",
    CatalystType.EARNINGS_BEAT: "📊",
    CatalystType.FDA_APPROVAL: "💊",
    CatalystType.CLINICAL_POSITIVE: "🧬",
    CatalystType.MAJOR_CONTRACT: "📝",
    CatalystType.FUNDING_RAISE: "🚀",
    CatalystType.ANALYST_UPGRADE: "📈",
    CatalystType.INDEX_ADDITION: "🏛",
    CatalystType.BUYBACK: "💰",
    CatalystType.ACTIVIST_13D: "🦅",
    CatalystType.FDA_DESIGNATION: "🏷️",
    CatalystType.UPLISTING: "⬆️",
    CatalystType.DIVIDEND: "💵",
    CatalystType.MA_RUMOR: "👀",
    CatalystType.PARTNERSHIP: "🤝",
    CatalystType.MA_ACQUIRER: "🏢",
    # Negative catalysts (warnings)
    CatalystType.FDA_REJECTION: "🚫",
    CatalystType.GUIDANCE_CUT: "📉",
    CatalystType.CLINICAL_FAILURE: "❌",
    CatalystType.EARNINGS_MISS: "💔",
    CatalystType.PRODUCT_RECALL: "🔙",
    CatalystType.RESTATEMENT: "📑",
    CatalystType.LAWSUIT_FILED: "⚖️",
    CatalystType.DEBT_DOWNGRADE: "⬇️",
    CatalystType.DELISTING_WARNING: "⚠️",
    CatalystType.EXECUTIVE_DEPARTURE: "🚪",
    CatalystType.UNKNOWN: "❓"
}


# Helper function to check if catalyst is negative/warning
def is_negative_catalyst(catalyst_type: CatalystType) -> bool:
    """Check if a catalyst type is a negative/warning signal."""
    return CATALYST_PRIORITY.get(catalyst_type, 0) < 0


# Get all positive catalyst types
POSITIVE_CATALYSTS = [ct for ct in CatalystType if CATALYST_PRIORITY.get(ct, 0) > 0]

# Get all negative catalyst types
NEGATIVE_CATALYSTS = [ct for ct in CatalystType if CATALYST_PRIORITY.get(ct, 0) < 0]
