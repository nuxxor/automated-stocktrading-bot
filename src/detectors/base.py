"""
Base detector class for all catalyst detectors.
"""

from abc import ABC, abstractmethod
import re
from typing import Dict, List, Optional, Tuple

from ..core.enums import CatalystType


class BaseDetector(ABC):
    """
    Abstract base class for all catalyst detectors.

    Each detector is responsible for detecting ONE specific catalyst type
    and extracting relevant details.
    """

    @property
    @abstractmethod
    def catalyst_type(self) -> CatalystType:
        """The catalyst type this detector handles"""
        pass

    @abstractmethod
    def detect(self, headline: str, body: str) -> Tuple[bool, Dict]:
        """
        Detect if news matches this catalyst type.

        Args:
            headline: News headline
            body: News body text

        Returns:
            Tuple of (is_match, details_dict)
            - is_match: True if this catalyst was detected
            - details_dict: Extracted details (e.g., deal value, EPS, etc.)
        """
        pass

    def get_full_text(self, headline: str, body: str) -> str:
        """Combine headline and body for analysis"""
        return f"{headline} {body}"

    def select_preferred_ticker(
        self,
        headline: str,
        body: str,
        tickers: List[str],
        details: Dict,
    ) -> Optional[str]:
        """
        Pick the most likely "subject" ticker for this catalyst when multiple tickers are present.

        Default implementation: choose the first ticker explicitly mentioned in headline (then body).
        Detectors can override for catalyst-specific logic.
        """
        if not tickers:
            return None
        if len(tickers) == 1:
            return tickers[0]

        mentioned = self._find_ticker_mentions(headline or "", tickers)
        if mentioned:
            return mentioned[0][0]

        mentioned = self._find_ticker_mentions(body or "", tickers)
        if mentioned:
            return mentioned[0][0]

        return None

    @staticmethod
    def _find_ticker_mentions(text: str, tickers: List[str]) -> List[Tuple[str, int]]:
        """
        Find ticker mentions in text and return ordered (ticker, position) matches.

        Uses a conservative boundary: not preceded/followed by alnum, to avoid partial matches.
        """
        if not text or not tickers:
            return []

        matches: List[Tuple[str, int]] = []
        upper_text = text.upper()

        for ticker in tickers:
            symbol = str(ticker or "").strip().upper()
            if not symbol:
                continue
            pattern = re.compile(rf"(?<![A-Z0-9]){re.escape(symbol)}(?![A-Z0-9])")
            m = pattern.search(upper_text)
            if m:
                matches.append((symbol, m.start()))

        matches.sort(key=lambda x: x[1])
        return matches

    def extract_details(self, full_text: str) -> Dict:
        """
        Extract catalyst-specific details from text.

        Override in subclasses for custom extraction logic.

        Args:
            full_text: Combined headline and body

        Returns:
            Dictionary of extracted details
        """
        return {}

    def __str__(self) -> str:
        return f"{self.__class__.__name__}({self.catalyst_type.value})"

    def __repr__(self) -> str:
        return self.__str__()
