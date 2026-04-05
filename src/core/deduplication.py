"""
Cross-Source Deduplication System.

Detects duplicate news articles across multiple sources using:
1. Exact hash matching - identical content
2. Fuzzy headline similarity - similar headlines (>85%)
3. Semantic similarity - similar content/meaning

Prevents alerting users multiple times for the same news event.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Set, Tuple
from collections import defaultdict


@dataclass
class DeduplicationResult:
    """Result of deduplication check"""
    is_duplicate: bool
    duplicate_type: Optional[str]  # 'exact', 'fuzzy_headline', 'semantic'
    similarity_score: float  # 0.0 to 1.0
    original_article_id: Optional[str]
    confidence: str  # 'high', 'medium', 'low'


@dataclass
class ArticleFingerprint:
    """Fingerprint for quick article comparison"""
    article_id: str
    exact_hash: str
    headline_normalized: str
    headline_tokens: Set[str]
    ticker: str
    timestamp: datetime
    source: str


class DeduplicationEngine:
    """
    Multi-level deduplication engine for news articles.

    Uses a sliding time window to compare new articles against recent ones.
    Supports three levels of similarity detection:
    1. Exact hash (identical content)
    2. Fuzzy headline (normalized string similarity)
    3. Semantic/token overlap (keyword-based similarity)
    """

    # Thresholds
    FUZZY_HEADLINE_THRESHOLD = 0.85  # 85% similarity
    SEMANTIC_THRESHOLD = 0.70  # 70% token overlap
    TIME_WINDOW_HOURS = 24  # Look back 24 hours for duplicates

    # Words to remove for normalization
    STOP_WORDS = {
        'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
        'of', 'with', 'by', 'from', 'as', 'is', 'was', 'are', 'were', 'been',
        'be', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would',
        'could', 'should', 'may', 'might', 'must', 'shall', 'can', 'need',
        'that', 'this', 'these', 'those', 'it', 'its', 'says', 'said',
        'inc', 'corp', 'ltd', 'llc', 'co', 'company', 'announces'
    }

    def __init__(self, time_window_hours: int = 24):
        """
        Initialize deduplication engine.

        Args:
            time_window_hours: How far back to look for duplicates
        """
        self.time_window_hours = time_window_hours

        # Storage for fingerprints by ticker (for fast lookup)
        self._fingerprints_by_ticker: Dict[str, List[ArticleFingerprint]] = defaultdict(list)

        # Hash index for O(1) exact match lookup
        self._hash_index: Dict[str, str] = {}  # hash -> article_id

        # Statistics
        self._total_checked = 0
        self._duplicates_found = 0

    def check_duplicate(
        self,
        article_id: str,
        headline: str,
        body: str,
        ticker: str,
        timestamp: datetime,
        source: str = ''
    ) -> DeduplicationResult:
        """
        Check if an article is a duplicate of a recent article.

        Args:
            article_id: Unique identifier for this article
            headline: Article headline
            body: Article body text
            ticker: Stock ticker mentioned
            timestamp: Article publication time
            source: News source name

        Returns:
            DeduplicationResult with duplicate status and details
        """
        self._total_checked += 1

        # Create fingerprint
        fingerprint = self._create_fingerprint(
            article_id, headline, body, ticker, timestamp, source
        )

        # Clean old entries
        self._cleanup_old_entries(timestamp)

        # Level 1: Exact hash match
        if fingerprint.exact_hash in self._hash_index:
            original_id = self._hash_index[fingerprint.exact_hash]
            self._duplicates_found += 1
            return DeduplicationResult(
                is_duplicate=True,
                duplicate_type='exact',
                similarity_score=1.0,
                original_article_id=original_id,
                confidence='high'
            )

        # Level 2 & 3: Check against recent articles for same ticker
        recent_articles = self._fingerprints_by_ticker.get(ticker, [])

        for existing in recent_articles:
            # Skip if same article
            if existing.article_id == article_id:
                continue

            # Level 2: Fuzzy headline match
            headline_similarity = self._headline_similarity(
                fingerprint.headline_normalized,
                existing.headline_normalized
            )

            if headline_similarity >= self.FUZZY_HEADLINE_THRESHOLD:
                self._duplicates_found += 1
                # Add to index anyway to catch future duplicates
                self._add_to_index(fingerprint)
                return DeduplicationResult(
                    is_duplicate=True,
                    duplicate_type='fuzzy_headline',
                    similarity_score=headline_similarity,
                    original_article_id=existing.article_id,
                    confidence='high' if headline_similarity > 0.95 else 'medium'
                )

            # Level 3: Semantic/token overlap
            token_similarity = self._token_overlap(
                fingerprint.headline_tokens,
                existing.headline_tokens
            )

            if token_similarity >= self.SEMANTIC_THRESHOLD:
                self._duplicates_found += 1
                self._add_to_index(fingerprint)
                return DeduplicationResult(
                    is_duplicate=True,
                    duplicate_type='semantic',
                    similarity_score=token_similarity,
                    original_article_id=existing.article_id,
                    confidence='medium' if token_similarity > 0.85 else 'low'
                )

        # Not a duplicate - add to index
        self._add_to_index(fingerprint)

        return DeduplicationResult(
            is_duplicate=False,
            duplicate_type=None,
            similarity_score=0.0,
            original_article_id=None,
            confidence='high'
        )

    def _create_fingerprint(
        self,
        article_id: str,
        headline: str,
        body: str,
        ticker: str,
        timestamp: datetime,
        source: str
    ) -> ArticleFingerprint:
        """Create article fingerprint for comparison"""
        # Exact hash of headline + body
        content = f"{headline.lower().strip()}|{body.lower().strip()}"
        exact_hash = hashlib.md5(content.encode()).hexdigest()

        # Normalized headline
        headline_normalized = self._normalize_text(headline)

        # Token set for semantic comparison
        headline_tokens = self._tokenize(headline)

        return ArticleFingerprint(
            article_id=article_id,
            exact_hash=exact_hash,
            headline_normalized=headline_normalized,
            headline_tokens=headline_tokens,
            ticker=ticker.upper(),
            timestamp=timestamp,
            source=source
        )

    def _normalize_text(self, text: str) -> str:
        """Normalize text for comparison"""
        # Lowercase
        text = text.lower()

        # Remove punctuation
        text = re.sub(r'[^\w\s]', ' ', text)

        # Remove extra whitespace
        text = ' '.join(text.split())

        # Remove stop words
        words = text.split()
        words = [w for w in words if w not in self.STOP_WORDS]

        return ' '.join(words)

    def _tokenize(self, text: str) -> Set[str]:
        """Extract significant tokens from text"""
        # Lowercase and remove punctuation
        text = re.sub(r'[^\w\s$%]', ' ', text.lower())

        # Split into words
        words = text.split()

        # Filter stop words and short words
        tokens = {
            w for w in words
            if w not in self.STOP_WORDS and len(w) > 2
        }

        # Also add bigrams for better matching
        word_list = [w for w in words if w not in self.STOP_WORDS]
        for i in range(len(word_list) - 1):
            bigram = f"{word_list[i]}_{word_list[i+1]}"
            tokens.add(bigram)

        return tokens

    def _headline_similarity(self, text1: str, text2: str) -> float:
        """Calculate string similarity between normalized headlines"""
        return SequenceMatcher(None, text1, text2).ratio()

    def _token_overlap(self, tokens1: Set[str], tokens2: Set[str]) -> float:
        """Calculate Jaccard similarity between token sets"""
        if not tokens1 or not tokens2:
            return 0.0

        intersection = len(tokens1 & tokens2)
        union = len(tokens1 | tokens2)

        return intersection / union if union > 0 else 0.0

    def _add_to_index(self, fingerprint: ArticleFingerprint):
        """Add fingerprint to indices"""
        # Add to hash index
        self._hash_index[fingerprint.exact_hash] = fingerprint.article_id

        # Add to ticker index
        self._fingerprints_by_ticker[fingerprint.ticker].append(fingerprint)

    def _cleanup_old_entries(self, current_time: datetime):
        """Remove entries older than time window"""
        cutoff = current_time - timedelta(hours=self.time_window_hours)

        # Clean ticker index
        for ticker in list(self._fingerprints_by_ticker.keys()):
            self._fingerprints_by_ticker[ticker] = [
                fp for fp in self._fingerprints_by_ticker[ticker]
                if fp.timestamp > cutoff
            ]

            # Remove empty ticker entries
            if not self._fingerprints_by_ticker[ticker]:
                del self._fingerprints_by_ticker[ticker]

    def get_stats(self) -> Dict:
        """Get deduplication statistics"""
        total_stored = sum(
            len(fps) for fps in self._fingerprints_by_ticker.values()
        )

        return {
            'total_checked': self._total_checked,
            'duplicates_found': self._duplicates_found,
            'duplicate_rate': (
                self._duplicates_found / self._total_checked
                if self._total_checked > 0 else 0
            ),
            'articles_in_memory': total_stored,
            'tickers_tracked': len(self._fingerprints_by_ticker),
        }

    def clear(self):
        """Clear all stored fingerprints"""
        self._fingerprints_by_ticker.clear()
        self._hash_index.clear()
        self._total_checked = 0
        self._duplicates_found = 0


# Global instance for convenience
_default_engine: Optional[DeduplicationEngine] = None


def get_deduplication_engine() -> DeduplicationEngine:
    """Get or create the default deduplication engine"""
    global _default_engine
    if _default_engine is None:
        _default_engine = DeduplicationEngine()
    return _default_engine


def is_duplicate(
    article_id: str,
    headline: str,
    body: str,
    ticker: str,
    timestamp: Optional[datetime] = None,
    source: str = ''
) -> Tuple[bool, Optional[str]]:
    """
    Quick check if an article is a duplicate.

    Args:
        article_id: Unique article identifier
        headline: Article headline
        body: Article body
        ticker: Stock ticker
        timestamp: Publication time (defaults to now)
        source: News source

    Returns:
        Tuple of (is_duplicate, duplicate_type)
    """
    engine = get_deduplication_engine()

    if timestamp is None:
        timestamp = datetime.now()

    result = engine.check_duplicate(
        article_id, headline, body, ticker, timestamp, source
    )

    return result.is_duplicate, result.duplicate_type
