"""
Market Context Provider.

Enriches signals with market context data:
- Market cap
- Average volume
- Liquidity score
- Sector classification
- Relative impact calculation

Uses Benzinga API for market data with caching for efficiency.
"""

import os
import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple
from pathlib import Path
import logging

logger = logging.getLogger(__name__)


@dataclass
class MarketContext:
    """Market context for a ticker"""
    ticker: str
    market_cap_millions: Optional[float] = None
    avg_volume_30d: Optional[int] = None
    liquidity_score: int = 5  # 1-10 scale
    sector: Optional[str] = None
    last_price: Optional[float] = None
    updated_at: Optional[datetime] = None

    @property
    def market_cap_category(self) -> str:
        """Classify by market cap"""
        if self.market_cap_millions is None:
            return 'unknown'
        if self.market_cap_millions >= 10000:  # $10B+
            return 'large_cap'
        if self.market_cap_millions >= 2000:  # $2B+
            return 'mid_cap'
        if self.market_cap_millions >= 300:  # $300M+
            return 'small_cap'
        return 'micro_cap'

    def to_dict(self) -> Dict:
        """Convert to dictionary"""
        return {
            'ticker': self.ticker,
            'market_cap_millions': self.market_cap_millions,
            'avg_volume_30d': self.avg_volume_30d,
            'liquidity_score': self.liquidity_score,
            'sector': self.sector,
            'last_price': self.last_price,
            'market_cap_category': self.market_cap_category,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


@dataclass
class RelativeImpact:
    """Calculates relative impact of a catalyst"""
    value_millions: float  # Deal/contract value
    market_cap_millions: float
    impact_score: int  # 0-100
    impact_category: str  # 'low', 'medium', 'high', 'transformative'

    @property
    def impact_percentage(self) -> float:
        """Impact as percentage of market cap"""
        if self.market_cap_millions <= 0:
            return 0.0
        return (self.value_millions / self.market_cap_millions) * 100


class MarketContextProvider:
    """
    Provides market context data for tickers.

    Features:
    - Caches data to reduce API calls
    - Calculates liquidity scores
    - Computes relative impact of catalysts
    - Provides confidence adjustments
    """

    # Cache settings
    CACHE_TTL_HOURS = 24

    # Liquidity thresholds (avg daily volume)
    LIQUIDITY_THRESHOLDS = {
        10: 10_000_000,  # 10M+ = excellent
        9: 5_000_000,    # 5M+ = very high
        8: 2_000_000,    # 2M+ = high
        7: 1_000_000,    # 1M+ = good
        6: 500_000,      # 500K+ = moderate
        5: 250_000,      # 250K+ = acceptable
        4: 100_000,      # 100K+ = low
        3: 50_000,       # 50K+ = very low
        2: 25_000,       # 25K+ = poor
        1: 0,            # <25K = extremely low
    }

    def __init__(
        self,
        api_key: Optional[str] = None,
        cache_path: Optional[Path] = None
    ):
        """
        Initialize market context provider.

        Args:
            api_key: Benzinga API key (or from env BENZINGA_API_KEY)
            cache_path: Path to cache file
        """
        self.api_key = api_key or os.getenv('BENZINGA_API_KEY')
        self.enable_benzinga_api = os.getenv(
            "ENABLE_BENZINGA_MARKET_CONTEXT_API", ""
        ).lower() in {"1", "true", "yes", "y"}
        self.cache_path = cache_path

        # In-memory cache
        self._cache: Dict[str, MarketContext] = {}

        # Load cache from disk
        if cache_path and cache_path.exists():
            self._load_cache()

    def get_context(self, ticker: str) -> MarketContext:
        """
        Get market context for a ticker.

        Args:
            ticker: Stock ticker symbol

        Returns:
            MarketContext with available data
        """
        ticker = ticker.upper()

        # Check cache
        if ticker in self._cache:
            cached = self._cache[ticker]
            if self._is_cache_valid(cached):
                return cached

        # Fetch fresh data
        context = self._fetch_market_data(ticker)

        # Update cache
        self._cache[ticker] = context
        self._save_cache()

        return context

    def calculate_relative_impact(
        self,
        ticker: str,
        value_millions: float
    ) -> RelativeImpact:
        """
        Calculate the relative impact of a catalyst value.

        Example:
        - $10M contract for $50M company = 20% impact = transformative
        - $10M contract for $10B company = 0.1% impact = low

        Args:
            ticker: Stock ticker
            value_millions: Catalyst value in millions (e.g., deal value)

        Returns:
            RelativeImpact with score and category
        """
        context = self.get_context(ticker)

        market_cap = context.market_cap_millions or 0

        if market_cap <= 0 or value_millions <= 0:
            return RelativeImpact(
                value_millions=value_millions,
                market_cap_millions=market_cap,
                impact_score=50,  # Neutral score when unknown
                impact_category='unknown'
            )

        # Calculate impact percentage
        impact_pct = (value_millions / market_cap) * 100

        # Convert to 0-100 score
        # >20% = transformative (90-100)
        # 10-20% = high (70-89)
        # 5-10% = medium (50-69)
        # 1-5% = low-medium (30-49)
        # <1% = low (0-29)

        if impact_pct >= 20:
            score = min(100, 90 + int(impact_pct - 20))
            category = 'transformative'
        elif impact_pct >= 10:
            score = 70 + int((impact_pct - 10) * 2)
            category = 'high'
        elif impact_pct >= 5:
            score = 50 + int((impact_pct - 5) * 4)
            category = 'medium'
        elif impact_pct >= 1:
            score = 30 + int((impact_pct - 1) * 5)
            category = 'low_medium'
        else:
            score = int(impact_pct * 30)
            category = 'low'

        return RelativeImpact(
            value_millions=value_millions,
            market_cap_millions=market_cap,
            impact_score=score,
            impact_category=category
        )

    def get_confidence_adjustment(
        self,
        ticker: str,
        value_millions: Optional[float] = None
    ) -> int:
        """
        Calculate confidence adjustment based on market context.

        Adjustments:
        - Low liquidity (score 1-2): -10
        - Low liquidity (score 3-4): -5
        - High relative impact (>80): +15
        - Medium impact (50-80): +10
        - Micro cap (<$300M): -5 (more volatile/manipulable)

        Args:
            ticker: Stock ticker
            value_millions: Optional catalyst value for impact calculation

        Returns:
            Confidence adjustment (-15 to +15)
        """
        context = self.get_context(ticker)
        adjustment = 0

        # Liquidity adjustment
        if context.liquidity_score <= 2:
            adjustment -= 10
        elif context.liquidity_score <= 4:
            adjustment -= 5

        # Market cap adjustment (micro caps are riskier)
        if context.market_cap_category == 'micro_cap':
            adjustment -= 5

        # Relative impact adjustment (if value provided)
        if value_millions and value_millions > 0:
            impact = self.calculate_relative_impact(ticker, value_millions)
            if impact.impact_score >= 80:
                adjustment += 15
            elif impact.impact_score >= 50:
                adjustment += 10
            elif impact.impact_score >= 30:
                adjustment += 5

        # Clamp to reasonable range
        return max(-15, min(15, adjustment))

    def _fetch_market_data(self, ticker: str) -> MarketContext:
        """
        Fetch market data from API or use fallback.

        Currently implements a simple fallback approach.
        TODO: Integrate with Benzinga API when ready.
        """
        # For now, return a basic context
        # This can be enhanced with actual API calls later

        context = MarketContext(
            ticker=ticker,
            market_cap_millions=None,
            avg_volume_30d=None,
            liquidity_score=5,  # Default to middle
            sector=None,
            last_price=None,
            updated_at=datetime.now()
        )

        # Try to make API call only if explicitly enabled.
        # (The Benzinga quote endpoint below is a placeholder and can be slow/noisy.)
        if self.api_key and self.enable_benzinga_api:
            try:
                api_data = self._call_benzinga_api(ticker)
                if api_data:
                    context.market_cap_millions = api_data.get('market_cap_millions')
                    context.avg_volume_30d = api_data.get('avg_volume')
                    context.last_price = api_data.get('last_price')
                    context.sector = api_data.get('sector')
                    context.liquidity_score = self._calculate_liquidity_score(
                        api_data.get('avg_volume', 0)
                    )
            except Exception as e:
                logger.warning(f"Failed to fetch market data for {ticker}: {e}")

        return context

    def _call_benzinga_api(self, ticker: str) -> Optional[Dict]:
        """
        Call Benzinga API for market data.

        Note: This is a placeholder implementation.
        The actual API integration depends on Benzinga's endpoints.
        """
        # Placeholder - would need actual API implementation
        # Example endpoints might include:
        # - Quote data for last_price
        # - Fundamentals for market_cap
        # - Historical data for avg_volume

        try:
            import requests

            # Benzinga delayed quotes endpoint (example)
            url = f"https://api.benzinga.com/api/v2/quote"
            params = {
                'token': self.api_key,
                'symbols': ticker
            }

            response = requests.get(url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                if data and len(data) > 0:
                    quote = data[0]
                    return {
                        'last_price': quote.get('lastPrice'),
                        'market_cap_millions': quote.get('marketCap', 0) / 1_000_000,
                        'avg_volume': quote.get('avgVolume'),
                        'sector': quote.get('sector')
                    }
        except ImportError:
            logger.debug("requests module not available for API calls")
        except Exception as e:
            logger.debug(f"Benzinga API call failed: {e}")

        return None

    def _calculate_liquidity_score(self, avg_volume: int) -> int:
        """Calculate liquidity score from average volume"""
        for score, threshold in self.LIQUIDITY_THRESHOLDS.items():
            if avg_volume >= threshold:
                return score
        return 1

    def _is_cache_valid(self, context: MarketContext) -> bool:
        """Check if cached data is still valid"""
        if context.updated_at is None:
            return False

        age = datetime.now() - context.updated_at
        return age < timedelta(hours=self.CACHE_TTL_HOURS)

    def _load_cache(self):
        """Load cache from disk"""
        if not self.cache_path or not self.cache_path.exists():
            return

        try:
            with open(self.cache_path) as f:
                data = json.load(f)

            for ticker, ctx_dict in data.items():
                if 'updated_at' in ctx_dict and ctx_dict['updated_at']:
                    ctx_dict['updated_at'] = datetime.fromisoformat(
                        ctx_dict['updated_at']
                    )
                else:
                    ctx_dict['updated_at'] = None

                # Remove market_cap_category if present (it's a property)
                ctx_dict.pop('market_cap_category', None)

                self._cache[ticker] = MarketContext(**ctx_dict)

        except (json.JSONDecodeError, TypeError) as e:
            logger.warning(f"Failed to load market context cache: {e}")

    def _save_cache(self):
        """Save cache to disk"""
        if not self.cache_path:
            return

        try:
            data = {}
            for ticker, context in self._cache.items():
                ctx_dict = context.to_dict()
                data[ticker] = ctx_dict

            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache_path, 'w') as f:
                json.dump(data, f, indent=2)

        except Exception as e:
            logger.warning(f"Failed to save market context cache: {e}")


# Global instance
_default_provider: Optional[MarketContextProvider] = None


def get_market_context_provider(
    api_key: Optional[str] = None,
    cache_path: Optional[Path] = None
) -> MarketContextProvider:
    """Get or create the default market context provider"""
    global _default_provider
    if _default_provider is None:
        _default_provider = MarketContextProvider(api_key, cache_path)
    return _default_provider


def get_market_context(ticker: str) -> MarketContext:
    """Quick function to get market context for a ticker"""
    provider = get_market_context_provider()
    return provider.get_context(ticker)
