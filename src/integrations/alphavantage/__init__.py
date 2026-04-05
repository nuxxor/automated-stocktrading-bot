"""
Alpha Vantage API integration.

TEMPORARY: Using Alpha Vantage until Benzinga API key arrives.
Switch back to Benzinga when API is available.
"""

from .client import AlphaVantageClient
from .models import AlphaVantageNews
from .political_news import PoliticalNewsGenerator, PoliticalNews, SAMPLE_POLITICAL_NEWS

__all__ = [
    "AlphaVantageClient",
    "AlphaVantageNews",
    "PoliticalNewsGenerator",
    "PoliticalNews",
    "SAMPLE_POLITICAL_NEWS",
]
