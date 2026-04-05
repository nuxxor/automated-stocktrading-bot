"""
False positive filtering for news signals.
"""

import logging
import re
from typing import Optional

from ..core.constants import (
    VAGUE_PATTERNS,
    DILUTION_PATTERNS,
    TERMINATION_PATTERNS,
    FLUFF_WORDS,
    ROUTINE_PATTERNS,
    CERTAINTY_PATTERNS,
    DELISTING_PATTERN,
    IPO_LISTING_PATTERN,
    NASDAQ_NYSE_LISTING_PATTERN,
    NON_UPLISTING_CHECK_PATTERN,
    WHY_TRADING_PATTERNS,
)
from ..core.models import ProcessingStats

logger = logging.getLogger(__name__)

# Market roundup headlines - general news, not specific catalysts
MARKET_ROUNDUP_PATTERNS = re.compile(
    r'\b('
    r'market-?moving\s+news|'
    r'earnings\s+scheduled\s+for|'
    r'stock\s+market\s+today|market\s+wrap|market\s+movers?|'
    r'futures\s+(?:gain|fall|rise|drop|slip)|'
    r'(?:dow|s&p|nasdaq).*?(?:gain|fall|rise|drop|close)|'
    r'top\s+(?:gainers?|losers?)|'
    r'premarket\s+movers?|'
    r'stocks?\s+to\s+watch|'
    r'weekly\s+(?:roundup|recap)|'
    r'market\s+(?:update|recap|summary)|'
    r'trading\s+day\s+(?:recap|summary)'
    r')\b',
    re.IGNORECASE
)

# Comparison/analysis articles - opinion pieces, not news catalysts
# These compare stocks but don't announce new catalysts
COMPARISON_ARTICLE_PATTERNS = re.compile(
    r'('
    r'\b\w+\s+(?:vs\.?|versus)\s+\w+\b|'  # "X vs Y" format
    r'\bbut\s+\w+\s+(?:stock\s+)?leads\b|'  # "But X Stock Leads"
    r'\b\w+\s+leads\s+(?:in\s+)?(?:tech|growth|value).*?but\b|'  # "X Leads In Tech, But..."
    r'\bwhich\s+(?:stock|one)\s+(?:is|to)\s+(?:buy|better)\b|'  # "Which stock to buy"
    r'\b(?:stock|company)\s+comparison\b|'  # "Stock comparison"
    r'\bhead\s*-?\s*to\s*-?\s*head\b|'  # "Head-to-head"
    r'\bbattle\s+(?:of|between)\s+(?:the\s+)?(?:stocks?|titans?)\b|'  # "Battle of stocks"
    r'\b(?:better|worse)\s+(?:buy|investment|stock|pick)\s*[:\?]|'  # "Better Buy:" or "Better Pick?"
    r'\bshowdown\b|\bface-?off\b|\b(?:which|what)\s+to\s+(?:buy|pick)\b'  # Competition language
    r')',
    re.IGNORECASE
)


class FalsePositiveFilter:
    """
    Filter out false positive signals.

    Checks for:
    - Delisting events
    - Dilution/offering events
    - IPO/warrant listings (not uplistings)
    - Partnership terminations
    - Vague language without certainty
    - Routine non-material events
    - Fluff without substance
    """

    def __init__(self, stats: Optional[ProcessingStats] = None):
        self.stats = stats or ProcessingStats()

    def is_false_positive(self, headline: str, body: str) -> bool:
        """
        Check if news contains false positive patterns.

        Args:
            headline: News headline
            body: News body text

        Returns:
            True if this is a false positive (should be filtered)
        """
        full_text = f"{headline} {body}".lower()

        # 0. Market roundup filter (general news mentioning many tickers)
        if MARKET_ROUNDUP_PATTERNS.search(headline.lower()):
            self.stats.increment('market_roundup_filtered')
            logger.debug("Filtered: market roundup headline")
            return True

        # 0b. "Why X is trading higher/lower" filter - price move already happened
        if WHY_TRADING_PATTERNS.search(headline.lower()):
            self.stats.increment('why_trading_filtered')
            logger.debug("Filtered: 'why trading' headline (move already happened)")
            return True

        # 0c. Comparison/analysis article filter - not actual news catalyst
        if COMPARISON_ARTICLE_PATTERNS.search(headline.lower()):
            self.stats.increment('comparison_article_filtered')
            logger.debug("Filtered: comparison/analysis article (not news catalyst)")
            return True

        # 1. Delisting filter
        if DELISTING_PATTERN.search(full_text):
            self.stats.increment('delisting_filtered')
            logger.debug("Filtered: delisting event")
            return True

        # 2. Dilution/offering filter
        if DILUTION_PATTERNS.search(full_text):
            self.stats.increment('dilution_filtered')
            logger.debug("Filtered: dilution/offering event")
            return True

        # 3. IPO/warrant/ADR listing (not uplisting)
        if self._is_non_uplisting(full_text):
            logger.debug("Filtered: non-uplisting listing (IPO/warrant/ADR)")
            return True

        # 4. Partnership/agreement termination
        if TERMINATION_PATTERNS.search(full_text):
            logger.debug("Filtered: termination/cancel of agreement")
            return True

        # 5. Vague language without certainty
        if self._has_vague_without_certainty(full_text):
            logger.debug("Filtered: vague language without certainty")
            return True

        # 6. Routine events
        if ROUTINE_PATTERNS.search(full_text):
            logger.debug("Filtered: routine event")
            return True

        # 7. Fluff without numbers
        if self._is_fluff_without_substance(full_text):
            logger.debug("Filtered: fluff without substance")
            return True

        return False

    def _is_non_uplisting(self, full_text: str) -> bool:
        """Check if this is a non-uplisting listing (IPO, warrant, ADR)"""
        if not IPO_LISTING_PATTERN.search(full_text):
            return False

        # Has nasdaq/nyse listing mention
        if not NASDAQ_NYSE_LISTING_PATTERN.search(full_text):
            return False

        # But NOT an uplisting
        if NON_UPLISTING_CHECK_PATTERN.search(full_text):
            return False

        return True

    def _has_vague_without_certainty(self, full_text: str) -> bool:
        """Check for vague language without certainty verbs"""
        has_vague = VAGUE_PATTERNS.search(full_text) is not None
        has_certainty = CERTAINTY_PATTERNS.search(full_text) is not None

        return has_vague and not has_certainty

    def _is_fluff_without_substance(self, full_text: str) -> bool:
        """Check for marketing fluff without concrete numbers"""
        fluff_count = sum(1 for word in FLUFF_WORDS if word in full_text)
        has_numbers = bool(re.search(r'\d', full_text))

        return fluff_count >= 2 and not has_numbers

    def get_filter_reason(self, headline: str, body: str) -> Optional[str]:
        """
        Get the reason why this news would be filtered.

        Args:
            headline: News headline
            body: News body text

        Returns:
            Filter reason string or None if not filtered
        """
        full_text = f"{headline} {body}".lower()

        if MARKET_ROUNDUP_PATTERNS.search(headline.lower()):
            return "market_roundup"

        if WHY_TRADING_PATTERNS.search(headline.lower()):
            return "why_trading"

        if COMPARISON_ARTICLE_PATTERNS.search(headline.lower()):
            return "comparison_article"

        if DELISTING_PATTERN.search(full_text):
            return "delisting"

        if DILUTION_PATTERNS.search(full_text):
            return "dilution"

        if self._is_non_uplisting(full_text):
            return "non_uplisting"

        if TERMINATION_PATTERNS.search(full_text):
            return "termination"

        if self._has_vague_without_certainty(full_text):
            return "vague_language"

        if ROUTINE_PATTERNS.search(full_text):
            return "routine_event"

        if self._is_fluff_without_substance(full_text):
            return "fluff"

        return None
