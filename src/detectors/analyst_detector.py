"""
Analyst upgrade detector.
Detects rating upgrades and price target increases.
"""

import re
from typing import Dict, List, Optional, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import (
    ANALYST_PATTERNS,
    REITERATE_PATTERN,
    PT_RAISE_PATTERN,
    PRICE_TARGET_EXTRACT_PATTERN,
    PRESTIGIOUS_FIRMS
)


class AnalystUpgradeDetector(BaseDetector):
    """Detect analyst upgrades and price target raises"""

    _SUBJECT_KEYWORDS = re.compile(
        r"\b("
        r"upgrades?|raised?|initiates?\\s+coverage|price\\s+target|"
        r"reiterates?|double\\s+upgrade|street-?high"
        r")\b",
        re.IGNORECASE,
    )

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.ANALYST_UPGRADE

    def select_preferred_ticker(
        self,
        headline: str,
        body: str,
        tickers: List[str],
        details: Dict,
    ) -> Optional[str]:
        if not tickers:
            return None
        if len(tickers) == 1:
            return tickers[0]

        head_mentions = self._find_ticker_mentions(headline or "", tickers)
        if len(head_mentions) == 1:
            return head_mentions[0][0]

        preferred = self._pick_ticker_near_keywords(headline or "", tickers, self._SUBJECT_KEYWORDS, max_distance=80)
        if preferred:
            return preferred

        body_mentions = self._find_ticker_mentions(body or "", tickers)
        if len(body_mentions) == 1:
            return body_mentions[0][0]

        preferred = self._pick_ticker_near_keywords(body or "", tickers, self._SUBJECT_KEYWORDS, max_distance=140)
        if preferred:
            return preferred

        return None

    @staticmethod
    def _pick_ticker_near_keywords(
        text: str,
        tickers: List[str],
        keyword_pattern: re.Pattern,
        max_distance: int,
    ) -> Optional[str]:
        if not text or not tickers:
            return None

        keywords = [m.start() for m in keyword_pattern.finditer(text)]
        if not keywords:
            return None

        upper_text = text.upper()
        best_ticker: Optional[str] = None
        best_distance: Optional[int] = None

        for ticker in tickers:
            symbol = str(ticker or "").strip().upper()
            if not symbol:
                continue
            m = re.search(rf"(?<![A-Z0-9]){re.escape(symbol)}(?![A-Z0-9])", upper_text)
            if not m:
                continue

            pos = m.start()
            distance = min(abs(pos - k) for k in keywords)
            if distance <= max_distance and (best_distance is None or distance < best_distance):
                best_distance = distance
                best_ticker = symbol

        return best_ticker

    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        full_text = self.get_full_text(headline, body)

        # Check for analyst patterns
        if not ANALYST_PATTERNS.search(full_text):
            return False, {}

        # Filter out weak "reiterate" without PT raise
        is_reiterate = REITERATE_PATTERN.search(full_text) is not None
        pt_raise = PT_RAISE_PATTERN.search(full_text) is not None

        if is_reiterate and not pt_raise:
            return False, {}

        details = self.extract_details(full_text)

        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Check for prestigious firm
        text_upper = full_text.upper()
        for firm in PRESTIGIOUS_FIRMS:
            if firm in text_upper:
                details['analyst_firm'] = firm
                break

        # Extract price target
        pt_match = PRICE_TARGET_EXTRACT_PATTERN.search(full_text)
        if pt_match:
            try:
                details['price_target'] = float(pt_match.group(1))
            except ValueError:
                pass

        return details
