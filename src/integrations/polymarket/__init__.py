"""
Polymarket integration module.

Provides CLOB API client, WebSocket handler, and trading executor
for prediction market trading based on news signals.
"""

from .models import (
    PolymarketMarket,
    PolymarketOrder,
    PolymarketPosition,
    PolymarketTrade,
    OrderSide,
    OrderType,
    MarketOutcome,
)
from .client import PolymarketClient
from .websocket_handler import PolymarketWebSocket
from .market_detector import NewsToMarketMatcher
from .executor import PolymarketExecutor
from .slippage import SlippageCalculator, VolumeFilter
from .categories import (
    classify_market,
    classify_markets,
    get_markets_by_category,
    get_category_stats,
    ALL_CATEGORIES,
    CATEGORY_KEYWORDS,
)

__all__ = [
    # Models
    "PolymarketMarket",
    "PolymarketOrder",
    "PolymarketPosition",
    "PolymarketTrade",
    "OrderSide",
    "OrderType",
    "MarketOutcome",
    # Client
    "PolymarketClient",
    # WebSocket
    "PolymarketWebSocket",
    # Detector
    "NewsToMarketMatcher",
    # Executor
    "PolymarketExecutor",
    # Slippage
    "SlippageCalculator",
    "VolumeFilter",
]
