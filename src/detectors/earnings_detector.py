"""
Earnings beat detector.
Detects positive earnings surprises and guidance raises.

Handles mixed signals:
- EPS beat + Revenue beat = Strong signal (high confidence)
- EPS beat + Revenue miss = Mixed signal (skip or low confidence)
- Guidance raise = Positive signal
"""

import re
from typing import Dict, List, Optional, Tuple

from .base import BaseDetector
from ..core.enums import CatalystType
from ..core.constants import (
    EARNINGS_POSITIVE_PATTERNS,
    GUIDANCE_RAISE_PATTERN
)
from ..extractors.number_extractor import extract_eps_data, extract_revenue_beat, extract_sales_data


class EarningsBeatDetector(BaseDetector):
    """Detect earnings beats and guidance raises"""

    _SUBJECT_KEYWORDS = re.compile(
        r"\b("
        r"earnings|results|financial results|preliminary|quarter|q[1-4]|"
        r"eps|revenue|sales|guidance"
        r")\b",
        re.IGNORECASE,
    )

    @property
    def catalyst_type(self) -> CatalystType:
        return CatalystType.EARNINGS_BEAT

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

        # If only one ticker is explicitly mentioned, it's almost always the subject.
        head_mentions = self._find_ticker_mentions(headline or "", tickers)
        if len(head_mentions) == 1:
            return head_mentions[0][0]

        # Prefer the ticker closest to earnings-specific keywords in the headline.
        preferred = self._pick_ticker_near_keywords(headline or "", tickers, self._SUBJECT_KEYWORDS, max_distance=80)
        if preferred:
            return preferred

        # Fallback: try the body snippet.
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

        # Check for earnings positive patterns
        if not EARNINGS_POSITIVE_PATTERNS.search(full_text):
            return False, {}

        details = self.extract_details(full_text)

        # Check for mixed signal: EPS beat but revenue miss
        has_eps_beat = details.get('is_earnings_beat', False)
        has_revenue_miss = details.get('is_revenue_miss', False)
        has_guidance_raise = details.get('guidance_raised', False)

        # MIXED SIGNAL CHECK: EPS beats but revenue misses
        # This is typically a bearish signal despite EPS beat
        if has_eps_beat and has_revenue_miss and not has_guidance_raise:
            details['mixed_signal'] = True
            details['mixed_signal_reason'] = 'EPS beat but revenue miss'
            # Skip this signal - mixed signals are unreliable
            return False, details

        # Require concrete evidence of beat
        rev_beat_pct = details.get('revenue_beat_pct')
        has_rev_beat = rev_beat_pct is not None and rev_beat_pct > 0

        has_concrete_evidence = has_eps_beat or has_rev_beat or has_guidance_raise

        if not has_concrete_evidence:
            return False, {}

        return True, details

    def extract_details(self, full_text: str) -> Dict:
        details = {}

        # Extract EPS data
        eps_data = extract_eps_data(full_text)
        if eps_data:
            details['eps_actual'] = eps_data['eps_actual']
            details['eps_expected'] = eps_data['eps_expected']
            details['earnings_beat_pct'] = eps_data['beat_pct']
            details['is_earnings_beat'] = eps_data['is_beat']

        # Check for guidance raise
        if GUIDANCE_RAISE_PATTERN.search(full_text):
            details['guidance_raised'] = True

        # Extract revenue beat (original format)
        rev_data = extract_revenue_beat(full_text)
        if rev_data:
            details['revenue_beat_pct'] = rev_data['beat_pct']
            details['is_revenue_miss'] = not rev_data['is_beat']

        # Extract sales data (Benzinga format: "Sales $X Miss/Beats $Y")
        sales_data = extract_sales_data(full_text)
        if sales_data:
            details['sales_actual'] = sales_data['sales_actual']
            details['sales_expected'] = sales_data['sales_expected']
            details['sales_beat_pct'] = sales_data['beat_pct']
            details['is_revenue_miss'] = sales_data['is_miss']
            # Also update revenue_beat_pct if not already set
            if 'revenue_beat_pct' not in details:
                details['revenue_beat_pct'] = sales_data['beat_pct']

        return details
