"""
External service integrations.

- benzinga: Benzinga Pro news API
- telegram: Telegram bot notifications
- polymarket: Polymarket prediction market trading
- alphavantage: Alpha Vantage news API (TEMPORARY - until Benzinga API arrives)
"""

# Lazy imports to handle missing optional dependencies
__all__ = []

# Benzinga (required when API key available)
try:
    from .benzinga import BenzingaClient, BenzingaNewsArticle
    __all__.extend(["BenzingaClient", "BenzingaNewsArticle"])
except ImportError:
    pass

# Alpha Vantage (TEMPORARY - until Benzinga API arrives)
try:
    from .alphavantage import AlphaVantageClient, AlphaVantageNews
    __all__.extend(["AlphaVantageClient", "AlphaVantageNews"])
except ImportError:
    pass

# Telegram (optional)
try:
    from .telegram import TelegramNotifier, SignalFormatter
    __all__.extend(["TelegramNotifier", "SignalFormatter"])
except ImportError:
    TelegramNotifier = None
    SignalFormatter = None

# Polymarket (optional)
try:
    from .polymarket import (
        PolymarketClient,
        PolymarketMarket,
        PolymarketOrder,
        PolymarketExecutor,
        NewsToMarketMatcher,
    )
    __all__.extend([
        "PolymarketClient",
        "PolymarketMarket",
        "PolymarketOrder",
        "PolymarketExecutor",
        "NewsToMarketMatcher",
    ])
except ImportError:
    pass
