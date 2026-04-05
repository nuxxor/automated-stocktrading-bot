"""
Source Quality Scoring System.

Assigns credibility scores and confidence adjustments based on news source.
Different sources have different reliability levels.

Tier System:
- Tier 1 (Premium): WSJ, Bloomberg, Reuters, FT - High credibility, +15 confidence
- Tier 2 (Mainstream): CNBC, MarketWatch, Barron's - Good credibility, +8 confidence
- Tier 3 (Analysis): Seeking Alpha, Motley Fool, Zacks - Variable, +0 confidence
- Tier 4 (Wire): PR Newswire, Business Wire - Company statements, -5 confidence
- Tier 5 (Unknown): Unknown sources - Low confidence, -10 confidence
"""

import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Dict, Tuple


class SourceTier(Enum):
    """Source credibility tiers"""
    TIER_1_PREMIUM = "tier_1"      # WSJ, Bloomberg, Reuters
    TIER_2_MAINSTREAM = "tier_2"   # CNBC, MarketWatch
    TIER_3_ANALYSIS = "tier_3"     # Seeking Alpha, Zacks
    TIER_4_WIRE = "tier_4"         # PR Newswire, Business Wire
    TIER_5_UNKNOWN = "tier_5"      # Unknown sources


@dataclass
class SourceQuality:
    """Source quality assessment result"""
    source_name: str
    tier: SourceTier
    credibility_score: int  # 0-100
    confidence_adjustment: int  # -10 to +15
    is_wire_service: bool
    is_press_release: bool


# Source classification patterns
# Each pattern maps to (tier, credibility_score, confidence_adjustment)
TIER_1_SOURCES: Dict[str, Tuple[int, int]] = {
    # (credibility_score, confidence_adjustment)
    'wall street journal': (98, 15),
    'wsj': (98, 15),
    'bloomberg': (97, 15),
    'reuters': (97, 15),
    'financial times': (96, 15),
    'ft.com': (96, 15),
    'the economist': (95, 12),
    'new york times': (94, 12),
    'nytimes': (94, 12),
    'washington post': (93, 10),
}

TIER_2_SOURCES: Dict[str, Tuple[int, int]] = {
    'cnbc': (88, 8),
    'marketwatch': (86, 8),
    'barrons': (87, 8),
    "barron's": (87, 8),
    'yahoo finance': (82, 5),
    'investor\'s business daily': (85, 8),
    'ibd': (85, 8),
    'benzinga': (80, 5),
    'thestreet': (78, 5),
    'the street': (78, 5),
    'fortune': (84, 6),
    'forbes': (82, 5),
    'business insider': (78, 5),
}

TIER_3_SOURCES: Dict[str, Tuple[int, int]] = {
    'seeking alpha': (70, 0),
    'seekingalpha': (70, 0),
    'motley fool': (68, 0),
    'fool.com': (68, 0),
    'zacks': (72, 0),
    'tipranks': (70, 0),
    'stocktwits': (55, -3),
    'investorplace': (65, 0),
    'gurufocus': (70, 0),
    '24/7 wall st': (65, 0),
    '247wallst': (65, 0),
}

TIER_4_WIRE_SERVICES: Dict[str, Tuple[int, int]] = {
    # Wire services - neutral reliability but company-controlled content
    'pr newswire': (55, -5),
    'prnewswire': (55, -5),
    'business wire': (55, -5),
    'businesswire': (55, -5),
    'globe newswire': (52, -5),
    'globenewswire': (52, -5),
    'accesswire': (50, -5),
    'cision': (52, -5),
    'news wire': (50, -5),
    'marketwire': (50, -5),
    'ein presswire': (45, -8),
    'einpresswire': (45, -8),
}

# Press release indicators (in headline/body)
PRESS_RELEASE_PATTERNS = re.compile(
    r'\b(press release|announces?|announces today|company announces|'
    r'issued the following|for immediate release|media contact|'
    r'investor relations|forward-looking statements)\b',
    re.IGNORECASE
)


def get_source_quality(
    source_name: Optional[str],
    headline: str = '',
    url: str = ''
) -> SourceQuality:
    """
    Assess the quality/credibility of a news source.

    Args:
        source_name: Name of the source (e.g., "Bloomberg", "PR Newswire")
        headline: Article headline (used to detect press releases)
        url: Article URL (used as fallback for source detection)

    Returns:
        SourceQuality with tier, scores, and adjustments
    """
    # Normalize source name
    if source_name:
        source_lower = source_name.lower().strip()
    else:
        source_lower = ''

    # Try to extract source from URL if not provided
    if not source_lower and url:
        source_lower = _extract_source_from_url(url)

    # Check Tier 1 sources
    for name, (credibility, adjustment) in TIER_1_SOURCES.items():
        if name in source_lower:
            return SourceQuality(
                source_name=source_name or name,
                tier=SourceTier.TIER_1_PREMIUM,
                credibility_score=credibility,
                confidence_adjustment=adjustment,
                is_wire_service=False,
                is_press_release=False
            )

    # Check Tier 2 sources
    for name, (credibility, adjustment) in TIER_2_SOURCES.items():
        if name in source_lower:
            return SourceQuality(
                source_name=source_name or name,
                tier=SourceTier.TIER_2_MAINSTREAM,
                credibility_score=credibility,
                confidence_adjustment=adjustment,
                is_wire_service=False,
                is_press_release=_is_press_release(headline)
            )

    # Check Tier 3 sources
    for name, (credibility, adjustment) in TIER_3_SOURCES.items():
        if name in source_lower:
            return SourceQuality(
                source_name=source_name or name,
                tier=SourceTier.TIER_3_ANALYSIS,
                credibility_score=credibility,
                confidence_adjustment=adjustment,
                is_wire_service=False,
                is_press_release=False
            )

    # Check Tier 4 wire services
    for name, (credibility, adjustment) in TIER_4_WIRE_SERVICES.items():
        if name in source_lower:
            return SourceQuality(
                source_name=source_name or name,
                tier=SourceTier.TIER_4_WIRE,
                credibility_score=credibility,
                confidence_adjustment=adjustment,
                is_wire_service=True,
                is_press_release=True
            )

    # Check if headline indicates press release (even if source unknown)
    is_pr = _is_press_release(headline)

    # Tier 5 - Unknown source
    return SourceQuality(
        source_name=source_name or 'unknown',
        tier=SourceTier.TIER_5_UNKNOWN,
        credibility_score=40 if is_pr else 35,
        confidence_adjustment=-8 if is_pr else -10,
        is_wire_service=False,
        is_press_release=is_pr
    )


def _extract_source_from_url(url: str) -> str:
    """Extract source name from URL domain"""
    url_lower = url.lower()

    # Common domain patterns
    domain_mappings = {
        'wsj.com': 'wall street journal',
        'bloomberg.com': 'bloomberg',
        'reuters.com': 'reuters',
        'ft.com': 'financial times',
        'cnbc.com': 'cnbc',
        'marketwatch.com': 'marketwatch',
        'barrons.com': 'barrons',
        'yahoo.com/finance': 'yahoo finance',
        'finance.yahoo.com': 'yahoo finance',
        'benzinga.com': 'benzinga',
        'seekingalpha.com': 'seeking alpha',
        'fool.com': 'motley fool',
        'zacks.com': 'zacks',
        'prnewswire.com': 'pr newswire',
        'businesswire.com': 'business wire',
        'globenewswire.com': 'globe newswire',
    }

    for domain, source in domain_mappings.items():
        if domain in url_lower:
            return source

    return ''


def _is_press_release(headline: str) -> bool:
    """Check if headline indicates a press release"""
    return bool(PRESS_RELEASE_PATTERNS.search(headline))


def get_confidence_adjustment(source_quality: SourceQuality) -> int:
    """
    Get the confidence score adjustment based on source quality.

    Returns:
        Integer adjustment (-10 to +15)
    """
    return source_quality.confidence_adjustment


def get_source_tier_description(tier: SourceTier) -> str:
    """Get human-readable description of source tier"""
    descriptions = {
        SourceTier.TIER_1_PREMIUM: "Premium (WSJ, Bloomberg, Reuters)",
        SourceTier.TIER_2_MAINSTREAM: "Mainstream (CNBC, MarketWatch)",
        SourceTier.TIER_3_ANALYSIS: "Analysis (Seeking Alpha, Zacks)",
        SourceTier.TIER_4_WIRE: "Wire Service (PR Newswire)",
        SourceTier.TIER_5_UNKNOWN: "Unknown Source",
    }
    return descriptions.get(tier, "Unknown")


# Convenience function for quick scoring
def score_source(source_name: str, headline: str = '', url: str = '') -> int:
    """
    Quick function to get confidence adjustment for a source.

    Args:
        source_name: Name of the news source
        headline: Optional headline to detect press releases
        url: Optional URL for source detection

    Returns:
        Confidence adjustment (-10 to +15)
    """
    quality = get_source_quality(source_name, headline, url)
    return quality.confidence_adjustment
