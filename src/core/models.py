"""
Core data models for stock signal processing.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from .enums import CatalystType, CATALYST_PRIORITY


@dataclass
class StockSignal:
    """Stock trading signal with comprehensive details"""
    catalyst_type: CatalystType
    tickers: List[str]
    headline: str
    confidence: int  # 0-100
    priority: int

    # Financial details
    price_target: Optional[float] = None
    deal_value_millions: Optional[float] = None
    earnings_beat_pct: Optional[float] = None
    contract_value_millions: Optional[float] = None
    buyback_value_millions: Optional[float] = None

    # Enhanced detail fields
    eps_actual: Optional[float] = None
    eps_expected: Optional[float] = None
    revenue_beat_pct: Optional[float] = None
    index_name: Optional[str] = None
    dividend_per_share: Optional[float] = None
    stake_percentage: Optional[float] = None
    fda_event: Optional[str] = None
    analyst_firm: Optional[str] = None

    # Metadata
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    url: Optional[str] = None
    body_snippet: Optional[str] = None
    source: str = "benzinga"

    # Flags
    has_specific_numbers: bool = False
    has_certainty_language: bool = False
    has_vague_language: bool = False
    is_premarket: bool = False
    is_afterhours: bool = False
    is_earnings_beat: bool = False

    # Database fields (populated after save)
    id: Optional[int] = None
    signal_hash: Optional[str] = None
    notified: bool = False

    # Intelligence layer fields
    signal_direction: str = "bullish"  # 'bullish' or 'bearish'
    source_tier: Optional[str] = None  # 'premium', 'mainstream', etc.
    source_credibility: Optional[int] = None  # 0-100
    market_cap_millions: Optional[float] = None
    relative_impact_score: Optional[int] = None  # 0-100
    cluster_id: Optional[int] = None
    time_decay_adjustment: int = 0
    calibrated_confidence: Optional[int] = None
    calibration_adjustment: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = {
            'type': 'stock_signal',
            'catalyst': self.catalyst_type.value,
            'tickers': self.tickers,
            'headline': self.headline,
            'confidence': self.confidence,
            'priority': self.priority,
            'timestamp': self._format_timestamp(self.timestamp),
            'source': self.source
        }

        # Add all optional fields that are not None
        optional_fields = [
            'price_target', 'deal_value_millions', 'earnings_beat_pct',
            'contract_value_millions', 'buyback_value_millions',
            'eps_actual', 'eps_expected', 'revenue_beat_pct',
            'index_name', 'dividend_per_share', 'stake_percentage',
            'fda_event', 'analyst_firm', 'url', 'body_snippet'
        ]

        for field_name in optional_fields:
            value = getattr(self, field_name, None)
            if value is not None:
                data[field_name] = value

        # Add boolean flags if True
        if self.is_premarket:
            data['is_premarket'] = True
        if self.is_afterhours:
            data['is_afterhours'] = True
        if self.is_earnings_beat:
            data['is_earnings_beat'] = True

        return data

    def to_db_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for database insertion"""
        return {
            'signal_hash': self.signal_hash or self.create_hash(),
            'catalyst_type': self.catalyst_type.value,
            'tickers': json.dumps(self.tickers),
            'headline': self.headline,
            'confidence': self.confidence,
            'priority': self.priority,
            'price_target': self.price_target,
            'deal_value_millions': self.deal_value_millions,
            'earnings_beat_pct': self.earnings_beat_pct,
            'contract_value_millions': self.contract_value_millions,
            'buyback_value_millions': self.buyback_value_millions,
            'eps_actual': self.eps_actual,
            'eps_expected': self.eps_expected,
            'timestamp': self._format_timestamp(self.timestamp),
            'url': self.url,
            'body_snippet': self.body_snippet,
            'source': self.source,
            'processed_at': datetime.now(timezone.utc).isoformat(),
            'notified': 1 if self.notified else 0,
            # Intelligence layer fields
            'signal_direction': self.signal_direction,
            'source_tier': self.source_tier,
            'source_credibility': self.source_credibility,
            'market_cap_millions': self.market_cap_millions,
            'relative_impact_score': self.relative_impact_score,
            'cluster_id': self.cluster_id,
            'time_decay_adjustment': self.time_decay_adjustment,
            'calibrated_confidence': self.calibrated_confidence,
            'calibration_adjustment': self.calibration_adjustment
        }

    def create_hash(self) -> str:
        """Create unique hash for deduplication"""
        base = f"{self.catalyst_type.value}:{':'.join(sorted(self.tickers))}"
        identifier = (self.url or self.headline or '')[:120].lower()
        identifier = re.sub(r'\s+', ' ', identifier)
        return f"{base}:{identifier}"

    @staticmethod
    def _format_timestamp(value: Any) -> str:
        """Format timestamp for storage/serialization."""
        if isinstance(value, datetime):
            return value.isoformat()
        return str(value) if value is not None else ""

    @staticmethod
    def _parse_timestamp(value: Any) -> datetime:
        """Parse timestamp from storage into datetime."""
        if isinstance(value, datetime):
            return value
        if isinstance(value, str) and value:
            try:
                return datetime.fromisoformat(value.replace('Z', '+00:00'))
            except ValueError:
                pass
        return datetime.now(timezone.utc)

    @classmethod
    def from_db_row(cls, row: Dict[str, Any]) -> 'StockSignal':
        """Create StockSignal from database row"""
        return cls(
            id=row.get('id'),
            signal_hash=row.get('signal_hash'),
            catalyst_type=CatalystType(row['catalyst_type']),
            tickers=json.loads(row['tickers']),
            headline=row['headline'],
            confidence=row['confidence'],
            priority=row['priority'],
            price_target=row.get('price_target'),
            deal_value_millions=row.get('deal_value_millions'),
            earnings_beat_pct=row.get('earnings_beat_pct'),
            contract_value_millions=row.get('contract_value_millions'),
            buyback_value_millions=row.get('buyback_value_millions'),
            eps_actual=row.get('eps_actual'),
            eps_expected=row.get('eps_expected'),
            timestamp=cls._parse_timestamp(row.get('timestamp')),
            url=row.get('url'),
            body_snippet=row.get('body_snippet'),
            source=row.get('source', 'benzinga'),
            notified=bool(row.get('notified', 0)),
            # Intelligence layer fields
            signal_direction=row.get('signal_direction', 'bullish'),
            source_tier=row.get('source_tier'),
            source_credibility=row.get('source_credibility'),
            market_cap_millions=row.get('market_cap_millions'),
            relative_impact_score=row.get('relative_impact_score'),
            cluster_id=row.get('cluster_id'),
            time_decay_adjustment=row.get('time_decay_adjustment', 0),
            calibrated_confidence=row.get('calibrated_confidence'),
            calibration_adjustment=row.get('calibration_adjustment', 0)
        )

    def __str__(self) -> str:
        return f"Signal({self.catalyst_type.value}, {self.tickers}, conf={self.confidence})"


@dataclass
class ProcessingStats:
    """Statistics for signal processing"""
    total_processed: int = 0
    signals_generated: int = 0
    false_positives_filtered: int = 0
    dilution_filtered: int = 0
    delisting_filtered: int = 0
    fuzzy_duplicates_filtered: int = 0  # Cross-source fuzzy deduplication
    ambiguous_multi_ticker_filtered: int = 0  # Multi-ticker signals we couldn't disambiguate
    by_catalyst_type: Dict[str, int] = field(default_factory=dict)

    def increment(self, field_name: str, amount: int = 1) -> None:
        """Increment a stat field"""
        current = getattr(self, field_name, 0)
        setattr(self, field_name, current + amount)

    def record_catalyst(self, catalyst_type: CatalystType) -> None:
        """Record a signal by catalyst type"""
        cat_name = catalyst_type.value
        self.by_catalyst_type[cat_name] = self.by_catalyst_type.get(cat_name, 0) + 1

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return {
            'total_processed': self.total_processed,
            'signals_generated': self.signals_generated,
            'false_positives_filtered': self.false_positives_filtered,
            'dilution_filtered': self.dilution_filtered,
            'delisting_filtered': self.delisting_filtered,
            'fuzzy_duplicates_filtered': self.fuzzy_duplicates_filtered,
            'ambiguous_multi_ticker_filtered': self.ambiguous_multi_ticker_filtered,
            'by_catalyst_type': self.by_catalyst_type.copy()
        }


@dataclass
class WatchlistItem:
    """Watchlist entry for tracking specific tickers"""
    ticker: str
    added_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    notes: str = ""
    active: bool = True
    min_confidence: int = 60
    catalyst_types: Optional[List[str]] = None
    total_signals: int = 0
    last_signal_at: Optional[str] = None

    # Database fields
    id: Optional[int] = None

    def to_db_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for database insertion"""
        return {
            'ticker': self.ticker.upper(),
            'added_at': self.added_at,
            'notes': self.notes,
            'active': 1 if self.active else 0,
            'min_confidence': self.min_confidence,
            'total_signals': self.total_signals
        }

    @classmethod
    def from_db_row(cls, row: Dict[str, Any]) -> 'WatchlistItem':
        """Create WatchlistItem from database row"""
        return cls(
            id=row.get('id'),
            ticker=row['ticker'],
            added_at=row.get('added_at', ''),
            notes=row.get('notes', ''),
            active=bool(row.get('active', 1)),
            min_confidence=row.get('min_confidence', 60),
            total_signals=row.get('total_signals', 0),
            last_signal_at=row.get('last_signal_at')
        )


@dataclass
class BacktestRun:
    """Backtesting run metadata"""
    run_name: str
    start_date: str
    end_date: str

    # Filters
    catalyst_types: Optional[List[str]] = None
    min_confidence: int = 60
    tickers: Optional[List[str]] = None

    # Results
    total_signals: int = 0
    profitable_signals: int = 0
    loss_signals: int = 0
    neutral_signals: int = 0
    avg_return_pct: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    max_drawdown_pct: Optional[float] = None
    win_rate: Optional[float] = None

    # Metadata
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: Optional[str] = None
    status: str = "running"  # 'running', 'completed', 'failed'

    # Database fields
    id: Optional[int] = None

    def to_db_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for database insertion"""
        return {
            'run_name': self.run_name,
            'start_date': self.start_date,
            'end_date': self.end_date,
            'total_signals': self.total_signals,
            'win_rate': self.win_rate,
            'avg_return_pct': self.avg_return_pct,
            'sharpe_ratio': self.sharpe_ratio,
            'created_at': self.created_at,
            'status': self.status
        }

    @classmethod
    def from_db_row(cls, row: Dict[str, Any]) -> 'BacktestRun':
        """Create BacktestRun from database row"""
        return cls(
            id=row.get('id'),
            run_name=row['run_name'],
            start_date=row['start_date'],
            end_date=row['end_date'],
            total_signals=row.get('total_signals', 0),
            win_rate=row.get('win_rate'),
            avg_return_pct=row.get('avg_return_pct'),
            sharpe_ratio=row.get('sharpe_ratio'),
            created_at=row.get('created_at', ''),
            completed_at=row.get('completed_at'),
            status=row.get('status', 'running')
        )
