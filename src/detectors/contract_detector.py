"""
Major contract detector.
Detects government contracts, large deals, and purchase orders.

Enhanced: Identifies contractor (winner) vs customer to ensure correct ticker selection.
"""

import re
from typing import Dict, List, Optional, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import (
    CONTRACT_PATTERNS,
    GOVERNMENT_CONTRACT_PATTERN,
    IDIQ_PATTERN,
    DOLLAR_TICKER_PATTERN,
    PAREN_TICKER_PATTERN,
)
from ..extractors.number_extractor import extract_dollar_amounts


# Patterns to identify contractor (winner) in headlines
# Format: "Company signs/wins/awarded contract with/from Customer"
CONTRACTOR_VERB_PATTERNS = re.compile(
    r'\b('
    r'signs?|signed|signing|'
    r'wins?|won|winning|'
    r'awarded?|'
    r'secures?|secured|'
    r'lands?|landed|'
    r'receives?|received|'
    r'obtains?|obtained|'
    r'clinches?|clinched'
    r')\b',
    re.IGNORECASE
)

# Customer indicator patterns (what comes after these = customer)
CUSTOMER_INDICATOR_PATTERNS = re.compile(
    r'\b(with|from|by)\s+',
    re.IGNORECASE
)


class MajorContractDetector(BaseDetector):
    """Detect major contract awards"""

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.MAJOR_CONTRACT

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for contract patterns
        if not CONTRACT_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text, headline)

        return True, details

    def extract_details(self, full_text: str, headline: str = "") -> Dict:
        details = {}

        # Extract contract value
        amounts = extract_dollar_amounts(full_text)
        if amounts:
            details['contract_value_millions'] = max(amounts)

        # Check for government contract
        if GOVERNMENT_CONTRACT_PATTERN.search(full_text):
            details['government_contract'] = True

        # Check for IDIQ (lower confidence)
        if IDIQ_PATTERN.search(full_text):
            details['is_idiq'] = True

        # Identify contractor (winner) ticker - this is who should be traded
        contractor_ticker = self._identify_contractor_ticker(headline or full_text)
        if contractor_ticker:
            details['preferred_ticker'] = contractor_ticker

        return details

    def _identify_contractor_ticker(self, text: str) -> Optional[str]:
        """
        Identify which ticker is the contractor (winner) vs customer.

        Logic:
        - Find the contractor verb (signs, wins, awarded, etc.)
        - The ticker/company BEFORE the verb is the contractor (winner)
        - The ticker/company AFTER "with/from/by" is the customer

        Example: "Trax Signs A Contract With Air Atlanta Icelandic"
        - Trax = contractor (winner) - this is who we want to trade
        - Air Atlanta = customer

        Returns the preferred ticker to trade (contractor).
        """
        # Extract all tickers from text with positions
        tickers_with_pos = []

        # $TICKER format
        for match in DOLLAR_TICKER_PATTERN.finditer(text):
            tickers_with_pos.append((match.group(1), match.start()))

        # (TICKER) format
        for match in PAREN_TICKER_PATTERN.finditer(text):
            tickers_with_pos.append((match.group(1), match.start()))

        if len(tickers_with_pos) < 2:
            # Can't determine preference with only one ticker
            return None

        # Sort by position
        tickers_with_pos.sort(key=lambda x: x[1])

        # Find contractor verb position
        verb_match = CONTRACTOR_VERB_PATTERNS.search(text)
        if not verb_match:
            return None

        verb_pos = verb_match.start()

        # Find customer indicator position (with/from/by)
        customer_match = CUSTOMER_INDICATOR_PATTERNS.search(text[verb_pos:])
        if not customer_match:
            # No clear customer indicator, assume first ticker is contractor
            return tickers_with_pos[0][0]

        customer_indicator_pos = verb_pos + customer_match.start()

        # Contractor = ticker that appears before the verb or between verb and customer indicator
        # Customer = ticker that appears after customer indicator

        contractor_ticker = None
        customer_ticker = None

        for ticker, pos in tickers_with_pos:
            if pos < verb_pos:
                # Before verb = likely contractor
                contractor_ticker = ticker
            elif pos > customer_indicator_pos:
                # After "with/from" = customer
                if customer_ticker is None:
                    customer_ticker = ticker

        # If we found contractor, return it as preferred
        if contractor_ticker:
            return contractor_ticker

        # If all tickers are after customer indicator, first one might still be contractor
        # (e.g., "$TRAX Signs Contract With $AIR")
        # In this case, return first ticker that's not after customer indicator
        for ticker, pos in tickers_with_pos:
            if pos < customer_indicator_pos:
                return ticker

        # Fallback: return first ticker
        return tickers_with_pos[0][0] if tickers_with_pos else None
