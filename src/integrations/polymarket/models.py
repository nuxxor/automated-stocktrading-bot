"""
Polymarket data models.

Contains dataclasses for markets, orders, positions, and trades.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional, List, Dict, Any


class OrderSide(Enum):
    """Order side - buy or sell."""
    BUY = "BUY"
    SELL = "SELL"


class OrderType(Enum):
    """Order type."""
    GTC = "GTC"  # Good Till Cancelled
    GTD = "GTD"  # Good Till Date
    FOK = "FOK"  # Fill Or Kill


class MarketOutcome(Enum):
    """Market outcome token."""
    YES = "YES"
    NO = "NO"


class OrderStatus(Enum):
    """Order status."""
    LIVE = "LIVE"
    MATCHED = "MATCHED"
    CANCELLED = "CANCELLED"
    DELAYED = "DELAYED"


@dataclass
class TokenInfo:
    """Information about a market's outcome token."""
    token_id: str
    outcome: str  # "Yes" or "No"
    price: float = 0.0
    winner: bool = False


@dataclass
class PolymarketMarket:
    """
    Polymarket market data.

    Represents a prediction market with Yes/No outcomes.
    """
    # Core identifiers
    condition_id: str
    question_id: str
    slug: str

    # Market info
    question: str
    description: str
    category: str

    # Tokens
    tokens: List[TokenInfo] = field(default_factory=list)

    # Market state
    active: bool = True
    closed: bool = False
    accepting_orders: bool = True

    # Liquidity & volume
    volume: float = 0.0
    volume_24h: float = 0.0
    liquidity: float = 0.0

    # Pricing
    outcome_prices: Dict[str, float] = field(default_factory=dict)
    best_bid: float = 0.0
    best_ask: float = 0.0
    spread: float = 0.0

    # Timestamps
    end_date: Optional[datetime] = None
    created_at: Optional[datetime] = None

    # Metadata
    tags: List[str] = field(default_factory=list)
    market_maker_address: Optional[str] = None

    # Raw data for reference
    raw_data: Dict[str, Any] = field(default_factory=dict)

    @property
    def yes_token_id(self) -> Optional[str]:
        """Get Yes outcome token ID."""
        for token in self.tokens:
            if token.outcome.lower() == "yes":
                return token.token_id
        return None

    @property
    def no_token_id(self) -> Optional[str]:
        """Get No outcome token ID."""
        for token in self.tokens:
            if token.outcome.lower() == "no":
                return token.token_id
        return None

    @property
    def yes_price(self) -> float:
        """Get Yes outcome price."""
        return self.outcome_prices.get("Yes", 0.0)

    @property
    def no_price(self) -> float:
        """Get No outcome price."""
        return self.outcome_prices.get("No", 0.0)

    def __str__(self) -> str:
        return f"Market({self.slug}): {self.question[:50]}... Yes={self.yes_price:.2f} No={self.no_price:.2f}"


@dataclass
class OrderBookLevel:
    """Single level in the order book."""
    price: float
    size: float


@dataclass
class OrderBook:
    """Order book for a market."""
    token_id: str
    bids: List[OrderBookLevel] = field(default_factory=list)
    asks: List[OrderBookLevel] = field(default_factory=list)
    timestamp: Optional[datetime] = None

    @property
    def best_bid(self) -> Optional[float]:
        """Best bid price."""
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> Optional[float]:
        """Best ask price."""
        return self.asks[0].price if self.asks else None

    @property
    def spread(self) -> Optional[float]:
        """Bid-ask spread."""
        if self.best_bid and self.best_ask:
            return self.best_ask - self.best_bid
        return None

    @property
    def mid_price(self) -> Optional[float]:
        """Mid price."""
        if self.best_bid and self.best_ask:
            return (self.best_bid + self.best_ask) / 2
        return None

    def total_bid_depth(self, levels: int = 5) -> float:
        """Total bid depth for first N levels."""
        return sum(level.size for level in self.bids[:levels])

    def total_ask_depth(self, levels: int = 5) -> float:
        """Total ask depth for first N levels."""
        return sum(level.size for level in self.asks[:levels])


@dataclass
class PolymarketOrder:
    """
    Polymarket order.

    Represents a limit order on the CLOB.
    """
    # Order identifiers
    order_id: Optional[str] = None

    # Market info
    token_id: str = ""
    market_slug: str = ""

    # Order details
    side: OrderSide = OrderSide.BUY
    price: float = 0.0
    size: float = 0.0

    # Order type
    order_type: OrderType = OrderType.GTC
    expiration: Optional[int] = None  # Unix timestamp for GTD

    # Status
    status: OrderStatus = OrderStatus.LIVE
    size_matched: float = 0.0

    # Timestamps
    created_at: Optional[datetime] = None

    # For signed orders
    signature: Optional[str] = None
    salt: Optional[int] = None
    maker: Optional[str] = None
    signer: Optional[str] = None
    taker: Optional[str] = None
    fee_rate_bps: int = 0
    nonce: int = 0

    @property
    def remaining_size(self) -> float:
        """Remaining unfilled size."""
        return self.size - self.size_matched

    @property
    def is_filled(self) -> bool:
        """Check if order is fully filled."""
        return self.size_matched >= self.size

    @property
    def notional_value(self) -> float:
        """Total notional value of order."""
        return self.price * self.size

    def to_signed_order_dict(self) -> Dict[str, Any]:
        """Convert to signed order format for API."""
        return {
            "salt": self.salt,
            "maker": self.maker,
            "signer": self.signer,
            "taker": self.taker or "0x0000000000000000000000000000000000000000",
            "tokenId": self.token_id,
            "makerAmount": str(int(self.size * 1e6)),  # USDC has 6 decimals
            "takerAmount": str(int(self.size * self.price * 1e6)),
            "expiration": str(self.expiration or 0),
            "nonce": str(self.nonce),
            "feeRateBps": str(self.fee_rate_bps),
            "side": self.side.value,
            "signatureType": 0,
            "signature": self.signature,
        }


@dataclass
class PolymarketPosition:
    """
    User position in a market.
    """
    # Market info
    condition_id: str
    market_slug: str = ""
    question: str = ""

    # Position details
    outcome: str = ""  # "Yes" or "No"
    token_id: str = ""
    size: float = 0.0
    avg_price: float = 0.0

    # Current market price
    current_price: float = 0.0

    # P&L
    realized_pnl: float = 0.0

    @property
    def unrealized_pnl(self) -> float:
        """Unrealized P&L based on current price."""
        return (self.current_price - self.avg_price) * self.size

    @property
    def total_pnl(self) -> float:
        """Total P&L (realized + unrealized)."""
        return self.realized_pnl + self.unrealized_pnl

    @property
    def cost_basis(self) -> float:
        """Total cost basis."""
        return self.avg_price * self.size

    @property
    def current_value(self) -> float:
        """Current position value."""
        return self.current_price * self.size


@dataclass
class PolymarketTrade:
    """
    Executed trade.
    """
    # Trade identifiers
    trade_id: str = ""

    # Market info
    token_id: str = ""
    market_slug: str = ""

    # Trade details
    side: OrderSide = OrderSide.BUY
    price: float = 0.0
    size: float = 0.0

    # Fees
    fee: float = 0.0
    fee_rate_bps: int = 0

    # Timestamps
    timestamp: Optional[datetime] = None

    # Order reference
    order_id: Optional[str] = None

    # Transaction
    transaction_hash: Optional[str] = None

    @property
    def notional_value(self) -> float:
        """Trade notional value."""
        return self.price * self.size

    @property
    def net_value(self) -> float:
        """Net value after fees."""
        if self.side == OrderSide.BUY:
            return self.notional_value + self.fee
        return self.notional_value - self.fee


@dataclass
class MarketMatchResult:
    """
    Result of matching news to a market.

    Contains the matched market and confidence score.
    """
    market: PolymarketMarket
    confidence: float  # 0-100
    matched_keywords: List[str] = field(default_factory=list)
    suggested_outcome: MarketOutcome = MarketOutcome.YES
    suggested_side: OrderSide = OrderSide.BUY
    reasoning: str = ""

    def __str__(self) -> str:
        return f"Match({self.market.slug}, conf={self.confidence:.0f}%, {self.suggested_outcome.value})"
