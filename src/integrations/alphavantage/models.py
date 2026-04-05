"""
Alpha Vantage data models.

TEMPORARY: Using Alpha Vantage until Benzinga API key arrives.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Dict, Any


@dataclass
class TickerSentiment:
    """Sentiment for a specific ticker."""
    ticker: str
    relevance_score: float
    sentiment_score: float
    sentiment_label: str


@dataclass
class AlphaVantageNews:
    """News article from Alpha Vantage."""
    title: str
    url: str
    time_published: datetime
    summary: str
    source: str
    source_domain: str

    # Optional fields
    authors: List[str] = field(default_factory=list)
    banner_image: Optional[str] = None
    category: Optional[str] = None
    topics: List[Dict[str, Any]] = field(default_factory=list)

    # Sentiment
    overall_sentiment_score: float = 0.0
    overall_sentiment_label: str = "Neutral"
    ticker_sentiment: List[TickerSentiment] = field(default_factory=list)

    @classmethod
    def from_api(cls, data: Dict[str, Any]) -> "AlphaVantageNews":
        """Create from API response."""
        # Parse time - format: 20260104T215533
        time_str = data.get("time_published", "")
        try:
            published = datetime.strptime(time_str, "%Y%m%dT%H%M%S")
        except ValueError:
            published = datetime.utcnow()

        # Parse ticker sentiment
        ticker_sentiments = []
        for ts in data.get("ticker_sentiment", []):
            ticker_sentiments.append(TickerSentiment(
                ticker=ts.get("ticker", ""),
                relevance_score=float(ts.get("relevance_score", 0)),
                sentiment_score=float(ts.get("ticker_sentiment_score", 0)),
                sentiment_label=ts.get("ticker_sentiment_label", "Neutral"),
            ))

        return cls(
            title=data.get("title", ""),
            url=data.get("url", ""),
            time_published=published,
            summary=data.get("summary", ""),
            source=data.get("source", ""),
            source_domain=data.get("source_domain", ""),
            authors=data.get("authors", []),
            banner_image=data.get("banner_image"),
            category=data.get("category_within_source"),
            topics=data.get("topics", []),
            overall_sentiment_score=float(data.get("overall_sentiment_score", 0)),
            overall_sentiment_label=data.get("overall_sentiment_label", "Neutral"),
            ticker_sentiment=ticker_sentiments,
        )

    @property
    def tickers(self) -> List[str]:
        """Get list of tickers mentioned."""
        return [ts.ticker for ts in self.ticker_sentiment]

    @property
    def body(self) -> str:
        """Alias for summary (compatibility with Benzinga)."""
        return self.summary
