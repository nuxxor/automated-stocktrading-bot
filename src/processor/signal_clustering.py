"""
Signal Clustering Manager.

Groups related signals together to:
- Combine confidence scores for multiple signals on same ticker
- Reduce alert spam from correlated news
- Identify stronger signal patterns

Clustering Logic:
- Same ticker + within time window = cluster
- Combined confidence = max(individual) + (count-1) × 5
- Maximum bonus: +20
"""

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from collections import defaultdict


@dataclass
class SignalInfo:
    """Information about a single signal"""
    signal_id: str
    ticker: str
    catalyst_type: str
    confidence: int
    headline: str
    source: str
    timestamp: datetime
    details: Dict = field(default_factory=dict)


@dataclass
class SignalCluster:
    """A cluster of related signals"""
    cluster_id: str
    ticker: str
    signals: List[SignalInfo] = field(default_factory=list)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @property
    def signal_count(self) -> int:
        """Number of signals in cluster"""
        return len(self.signals)

    @property
    def max_confidence(self) -> int:
        """Highest individual confidence"""
        if not self.signals:
            return 0
        return max(s.confidence for s in self.signals)

    @property
    def combined_confidence(self) -> int:
        """
        Combined confidence score.

        Formula: max(individual) + (count-1) × 5
        Capped at +20 bonus
        """
        if not self.signals:
            return 0

        max_conf = self.max_confidence
        bonus = min(20, (self.signal_count - 1) * 5)
        return min(100, max_conf + bonus)

    @property
    def catalyst_types(self) -> List[str]:
        """Unique catalyst types in cluster"""
        return list(set(s.catalyst_type for s in self.signals))

    @property
    def sources(self) -> List[str]:
        """Unique sources in cluster"""
        return list(set(s.source for s in self.signals if s.source))

    @property
    def primary_signal(self) -> Optional[SignalInfo]:
        """Signal with highest confidence"""
        if not self.signals:
            return None
        return max(self.signals, key=lambda s: s.confidence)

    @property
    def time_span_minutes(self) -> float:
        """Time span of signals in cluster"""
        if len(self.signals) < 2:
            return 0.0

        timestamps = [s.timestamp for s in self.signals]
        span = max(timestamps) - min(timestamps)
        return span.total_seconds() / 60

    def to_dict(self) -> Dict:
        """Convert to dictionary"""
        return {
            'cluster_id': self.cluster_id,
            'ticker': self.ticker,
            'signal_count': self.signal_count,
            'combined_confidence': self.combined_confidence,
            'max_confidence': self.max_confidence,
            'catalyst_types': self.catalyst_types,
            'sources': self.sources,
            'time_span_minutes': self.time_span_minutes,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
            'signals': [
                {
                    'signal_id': s.signal_id,
                    'catalyst_type': s.catalyst_type,
                    'confidence': s.confidence,
                    'headline': s.headline,
                    'source': s.source
                }
                for s in self.signals
            ]
        }


class SignalClusteringManager:
    """
    Manages signal clustering for enhanced confidence scoring.

    When multiple signals arrive for the same ticker within a time window,
    they are grouped together with a boosted confidence score.
    """

    # Default configuration
    DEFAULT_WINDOW_HOURS = 6
    CONFIDENCE_BONUS_PER_SIGNAL = 5
    MAX_CONFIDENCE_BONUS = 20

    def __init__(
        self,
        window_hours: int = 6,
        bonus_per_signal: int = 5,
        max_bonus: int = 20
    ):
        """
        Initialize clustering manager.

        Args:
            window_hours: Time window for clustering (default 6 hours)
            bonus_per_signal: Confidence bonus per additional signal
            max_bonus: Maximum confidence bonus from clustering
        """
        self.window_hours = window_hours
        self.bonus_per_signal = bonus_per_signal
        self.max_bonus = max_bonus

        # Active clusters by ticker
        self._clusters: Dict[str, SignalCluster] = {}

        # Signal to cluster mapping
        self._signal_to_cluster: Dict[str, str] = {}

        # Statistics
        self._total_signals = 0
        self._clusters_created = 0

    def add_signal(
        self,
        signal_id: str,
        ticker: str,
        catalyst_type: str,
        confidence: int,
        headline: str,
        source: str = '',
        timestamp: Optional[datetime] = None,
        details: Optional[Dict] = None
    ) -> Tuple[SignalCluster, bool]:
        """
        Add a signal, clustering with existing signals if applicable.

        Args:
            signal_id: Unique signal identifier
            ticker: Stock ticker
            catalyst_type: Type of catalyst
            confidence: Confidence score
            headline: Signal headline
            source: News source
            timestamp: Signal timestamp (defaults to now)
            details: Additional signal details

        Returns:
            Tuple of (cluster, is_new_cluster)
        """
        if timestamp is None:
            timestamp = datetime.now()

        ticker = ticker.upper()
        self._total_signals += 1

        # Create signal info
        signal = SignalInfo(
            signal_id=signal_id,
            ticker=ticker,
            catalyst_type=catalyst_type,
            confidence=confidence,
            headline=headline,
            source=source,
            timestamp=timestamp,
            details=details or {}
        )

        # Clean up old clusters
        self._cleanup_old_clusters(timestamp)

        # Check for existing cluster
        existing_cluster = self._clusters.get(ticker)

        if existing_cluster:
            # Add to existing cluster
            existing_cluster.signals.append(signal)
            existing_cluster.updated_at = timestamp
            self._signal_to_cluster[signal_id] = existing_cluster.cluster_id
            return existing_cluster, False

        # Create new cluster
        cluster_id = self._generate_cluster_id(ticker, timestamp)
        cluster = SignalCluster(
            cluster_id=cluster_id,
            ticker=ticker,
            signals=[signal],
            created_at=timestamp,
            updated_at=timestamp
        )

        self._clusters[ticker] = cluster
        self._signal_to_cluster[signal_id] = cluster_id
        self._clusters_created += 1

        return cluster, True

    def get_cluster(self, ticker: str) -> Optional[SignalCluster]:
        """Get current cluster for a ticker"""
        return self._clusters.get(ticker.upper())

    def get_cluster_for_signal(self, signal_id: str) -> Optional[SignalCluster]:
        """Get cluster containing a specific signal"""
        cluster_id = self._signal_to_cluster.get(signal_id)
        if not cluster_id:
            return None

        for cluster in self._clusters.values():
            if cluster.cluster_id == cluster_id:
                return cluster

        return None

    def get_combined_confidence(self, ticker: str) -> int:
        """Get combined confidence for a ticker's cluster"""
        cluster = self.get_cluster(ticker)
        return cluster.combined_confidence if cluster else 0

    def get_active_clusters(self) -> List[SignalCluster]:
        """Get all active clusters"""
        return list(self._clusters.values())

    def get_multi_signal_clusters(self) -> List[SignalCluster]:
        """Get clusters with more than one signal"""
        return [c for c in self._clusters.values() if c.signal_count > 1]

    def _generate_cluster_id(self, ticker: str, timestamp: datetime) -> str:
        """Generate unique cluster ID"""
        content = f"{ticker}:{timestamp.isoformat()}"
        return hashlib.md5(content.encode()).hexdigest()[:12]

    def _cleanup_old_clusters(self, current_time: datetime):
        """Remove clusters outside time window"""
        cutoff = current_time - timedelta(hours=self.window_hours)

        expired_tickers = []
        for ticker, cluster in self._clusters.items():
            if cluster.updated_at and cluster.updated_at < cutoff:
                expired_tickers.append(ticker)

        for ticker in expired_tickers:
            cluster = self._clusters.pop(ticker)
            # Clean up signal mappings
            for signal in cluster.signals:
                self._signal_to_cluster.pop(signal.signal_id, None)

    def get_stats(self) -> Dict:
        """Get clustering statistics"""
        active_clusters = len(self._clusters)
        multi_signal = len(self.get_multi_signal_clusters())

        signals_in_clusters = sum(c.signal_count for c in self._clusters.values())
        avg_cluster_size = (
            signals_in_clusters / active_clusters if active_clusters > 0 else 0
        )

        return {
            'total_signals_processed': self._total_signals,
            'clusters_created': self._clusters_created,
            'active_clusters': active_clusters,
            'multi_signal_clusters': multi_signal,
            'avg_cluster_size': round(avg_cluster_size, 2),
            'window_hours': self.window_hours
        }

    def clear(self):
        """Clear all clusters"""
        self._clusters.clear()
        self._signal_to_cluster.clear()


# Global instance
_default_manager: Optional[SignalClusteringManager] = None


def get_clustering_manager(
    window_hours: int = 6,
    bonus_per_signal: int = 5,
    max_bonus: int = 20
) -> SignalClusteringManager:
    """Get or create the default clustering manager"""
    global _default_manager
    if _default_manager is None:
        _default_manager = SignalClusteringManager(
            window_hours, bonus_per_signal, max_bonus
        )
    return _default_manager


def cluster_signal(
    signal_id: str,
    ticker: str,
    catalyst_type: str,
    confidence: int,
    headline: str,
    **kwargs
) -> Tuple[SignalCluster, int]:
    """
    Quick function to cluster a signal and get combined confidence.

    Returns:
        Tuple of (cluster, combined_confidence)
    """
    manager = get_clustering_manager()
    cluster, _ = manager.add_signal(
        signal_id, ticker, catalyst_type, confidence, headline, **kwargs
    )
    return cluster, cluster.combined_confidence
