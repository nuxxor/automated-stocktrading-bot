"""
Intelligent Delivery Manager.

Manages signal delivery with:
- Intelligent batching to reduce notification spam
- Priority-based delivery (CRITICAL/HIGH/MEDIUM)
- Quiet hours with emergency override
- Delivery strategy selection

Configuration:
- batch_window_minutes: 15 (default)
- max_batch_size: 5
- quiet_hours: 22:00-08:00
- emergency_override_confidence: 95
"""

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from enum import Enum
from typing import Dict, List, Optional, Callable
from collections import defaultdict
import logging

logger = logging.getLogger(__name__)


class DeliveryPriority(Enum):
    """Signal delivery priority levels"""
    CRITICAL = "critical"   # 90-100 confidence, send immediately
    HIGH = "high"          # 75-89 confidence, batch
    MEDIUM = "medium"      # 60-74 confidence, summary only
    LOW = "low"            # <60 confidence, suppress
    SUPPRESSED = "suppressed"  # Quiet hours or filtered


class DeliveryStrategy(Enum):
    """How to deliver the signal"""
    IMMEDIATE = "immediate"      # Send right away
    BATCHED = "batched"         # Add to batch, send when window closes
    SUMMARY_ONLY = "summary"    # Include in daily summary only
    SUPPRESSED = "suppressed"   # Don't deliver


@dataclass
class SignalForDelivery:
    """Signal prepared for delivery"""
    signal_id: str
    ticker: str
    catalyst_type: str
    confidence: int
    headline: str
    source: str
    timestamp: datetime
    is_negative: bool = False
    details: Dict = field(default_factory=dict)


@dataclass
class DeliveryDecision:
    """Result of delivery decision"""
    signal: SignalForDelivery
    priority: DeliveryPriority
    strategy: DeliveryStrategy
    batch_id: Optional[str] = None
    reason: str = ""
    will_be_sent_at: Optional[datetime] = None


@dataclass
class SignalBatch:
    """A batch of signals to be delivered together"""
    batch_id: str
    signals: List[SignalForDelivery] = field(default_factory=list)
    created_at: Optional[datetime] = None
    scheduled_delivery: Optional[datetime] = None
    delivered: bool = False

    @property
    def size(self) -> int:
        return len(self.signals)

    @property
    def max_confidence(self) -> int:
        if not self.signals:
            return 0
        return max(s.confidence for s in self.signals)

    @property
    def tickers(self) -> List[str]:
        return list(set(s.ticker for s in self.signals))


@dataclass
class QuietHoursConfig:
    """Quiet hours configuration"""
    enabled: bool = True
    start_hour: int = 22  # 10 PM
    start_minute: int = 0
    end_hour: int = 8     # 8 AM
    end_minute: int = 0
    emergency_override_confidence: int = 95


@dataclass
class DeliveryConfig:
    """Delivery manager configuration"""
    batch_window_minutes: int = 15
    max_batch_size: int = 5
    enable_batching: bool = True
    critical_threshold: int = 90
    high_threshold: int = 75
    medium_threshold: int = 60
    quiet_hours: QuietHoursConfig = field(default_factory=QuietHoursConfig)


class DeliveryManager:
    """
    Manages intelligent signal delivery with batching and priority.

    Features:
    - Batches similar signals together to reduce noise
    - Priority-based delivery routing
    - Quiet hours with emergency override
    - Tracks delivery statistics
    """

    def __init__(
        self,
        config: Optional[DeliveryConfig] = None,
        send_callback: Optional[Callable[[List[SignalForDelivery]], None]] = None
    ):
        """
        Initialize delivery manager.

        Args:
            config: Delivery configuration
            send_callback: Function to call when sending signals
        """
        self.config = config or DeliveryConfig()
        self.send_callback = send_callback

        # Active batches by priority
        self._batches: Dict[str, SignalBatch] = {}

        # Suppressed signals (for later review/summary)
        self._suppressed: List[SignalForDelivery] = []

        # Statistics
        self._stats = {
            'total_received': 0,
            'immediate_sent': 0,
            'batched': 0,
            'suppressed': 0,
            'batches_delivered': 0
        }

        # Batch counter for IDs
        self._batch_counter = 0

    def queue_signal(
        self,
        signal: SignalForDelivery,
        current_time: Optional[datetime] = None
    ) -> DeliveryDecision:
        """
        Queue a signal for delivery.

        Args:
            signal: Signal to deliver
            current_time: Reference time (defaults to now)

        Returns:
            DeliveryDecision with routing information
        """
        if current_time is None:
            current_time = datetime.now()

        self._stats['total_received'] += 1

        # Determine priority
        priority = self._determine_priority(signal.confidence)

        # Check quiet hours
        is_quiet = self._is_quiet_hours(current_time)

        # Determine strategy
        strategy, reason = self._determine_strategy(
            priority, is_quiet, signal.confidence
        )

        decision = DeliveryDecision(
            signal=signal,
            priority=priority,
            strategy=strategy,
            reason=reason
        )

        # Route based on strategy
        if strategy == DeliveryStrategy.IMMEDIATE:
            self._send_immediate(signal)
            self._stats['immediate_sent'] += 1

        elif strategy == DeliveryStrategy.BATCHED:
            batch = self._add_to_batch(signal, current_time)
            decision.batch_id = batch.batch_id
            decision.will_be_sent_at = batch.scheduled_delivery
            self._stats['batched'] += 1

        elif strategy == DeliveryStrategy.SUPPRESSED:
            self._suppressed.append(signal)
            self._stats['suppressed'] += 1

        return decision

    def flush_batches(self, current_time: Optional[datetime] = None) -> int:
        """
        Send all ready batches.

        Args:
            current_time: Reference time

        Returns:
            Number of batches sent
        """
        if current_time is None:
            current_time = datetime.now()

        sent_count = 0

        for batch_id, batch in list(self._batches.items()):
            if batch.delivered:
                continue

            # Check if batch is ready (time elapsed or max size)
            is_ready = (
                batch.scheduled_delivery and
                current_time >= batch.scheduled_delivery
            ) or batch.size >= self.config.max_batch_size

            if is_ready:
                self._send_batch(batch)
                batch.delivered = True
                sent_count += 1
                self._stats['batches_delivered'] += 1

        # Clean up delivered batches
        self._batches = {
            k: v for k, v in self._batches.items()
            if not v.delivered
        }

        return sent_count

    def get_pending_batches(self) -> List[SignalBatch]:
        """Get all pending (undelivered) batches"""
        return [b for b in self._batches.values() if not b.delivered]

    def get_suppressed_signals(self) -> List[SignalForDelivery]:
        """Get signals that were suppressed"""
        return self._suppressed.copy()

    def clear_suppressed(self):
        """Clear suppressed signals list"""
        self._suppressed.clear()

    def get_stats(self) -> Dict:
        """Get delivery statistics"""
        return self._stats.copy()

    def _determine_priority(self, confidence: int) -> DeliveryPriority:
        """Determine priority based on confidence"""
        if confidence >= self.config.critical_threshold:
            return DeliveryPriority.CRITICAL
        elif confidence >= self.config.high_threshold:
            return DeliveryPriority.HIGH
        elif confidence >= self.config.medium_threshold:
            return DeliveryPriority.MEDIUM
        else:
            return DeliveryPriority.LOW

    def _is_quiet_hours(self, current_time: datetime) -> bool:
        """Check if currently in quiet hours"""
        if not self.config.quiet_hours.enabled:
            return False

        qh = self.config.quiet_hours
        current = current_time.time()

        start = time(qh.start_hour, qh.start_minute)
        end = time(qh.end_hour, qh.end_minute)

        # Handle overnight quiet hours (e.g., 22:00 - 08:00)
        if start > end:
            return current >= start or current < end
        else:
            return start <= current < end

    def _determine_strategy(
        self,
        priority: DeliveryPriority,
        is_quiet: bool,
        confidence: int
    ) -> tuple[DeliveryStrategy, str]:
        """Determine delivery strategy"""
        qh = self.config.quiet_hours

        # Emergency override during quiet hours
        if is_quiet and confidence >= qh.emergency_override_confidence:
            return DeliveryStrategy.IMMEDIATE, "emergency_override"

        # Regular quiet hours
        if is_quiet:
            return DeliveryStrategy.SUPPRESSED, "quiet_hours"

        # Priority-based routing
        if priority == DeliveryPriority.CRITICAL:
            return DeliveryStrategy.IMMEDIATE, "critical_signal"

        elif priority == DeliveryPriority.HIGH:
            if self.config.enable_batching:
                return DeliveryStrategy.BATCHED, "high_priority_batched"
            else:
                return DeliveryStrategy.IMMEDIATE, "batching_disabled"

        elif priority == DeliveryPriority.MEDIUM:
            return DeliveryStrategy.SUMMARY_ONLY, "medium_priority"

        else:
            return DeliveryStrategy.SUPPRESSED, "low_confidence"

    def _add_to_batch(
        self,
        signal: SignalForDelivery,
        current_time: datetime
    ) -> SignalBatch:
        """Add signal to appropriate batch"""
        # Use ticker as batch key (signals for same ticker go together)
        batch_key = signal.ticker

        if batch_key not in self._batches:
            self._batch_counter += 1
            batch_id = f"batch_{self._batch_counter}_{batch_key}"

            scheduled = current_time + timedelta(
                minutes=self.config.batch_window_minutes
            )

            self._batches[batch_key] = SignalBatch(
                batch_id=batch_id,
                signals=[],
                created_at=current_time,
                scheduled_delivery=scheduled
            )

        batch = self._batches[batch_key]
        batch.signals.append(signal)

        return batch

    def _send_immediate(self, signal: SignalForDelivery):
        """Send a single signal immediately"""
        if self.send_callback:
            try:
                self.send_callback([signal])
            except Exception as e:
                logger.error(f"Failed to send signal {signal.signal_id}: {e}")

    def _send_batch(self, batch: SignalBatch):
        """Send a batch of signals"""
        if not batch.signals:
            return

        if self.send_callback:
            try:
                self.send_callback(batch.signals)
            except Exception as e:
                logger.error(f"Failed to send batch {batch.batch_id}: {e}")


# Convenience functions
_default_manager: Optional[DeliveryManager] = None


def get_delivery_manager(
    config: Optional[DeliveryConfig] = None,
    send_callback: Optional[Callable] = None
) -> DeliveryManager:
    """Get or create the default delivery manager"""
    global _default_manager
    if _default_manager is None:
        _default_manager = DeliveryManager(config, send_callback)
    return _default_manager


def queue_for_delivery(
    signal_id: str,
    ticker: str,
    catalyst_type: str,
    confidence: int,
    headline: str,
    **kwargs
) -> DeliveryDecision:
    """Quick function to queue a signal for delivery"""
    manager = get_delivery_manager()

    signal = SignalForDelivery(
        signal_id=signal_id,
        ticker=ticker,
        catalyst_type=catalyst_type,
        confidence=confidence,
        headline=headline,
        source=kwargs.get('source', ''),
        timestamp=kwargs.get('timestamp', datetime.now()),
        is_negative=kwargs.get('is_negative', False),
        details=kwargs.get('details', {})
    )

    return manager.queue_signal(signal)
