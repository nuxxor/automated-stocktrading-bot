"""
Benzinga-specific data models.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List, Optional


class NewsAction(str, Enum):
    """WebSocket message action types."""
    CREATED = "Created"
    UPDATED = "Updated"
    REMOVED = "Removed"


@dataclass
class BenzingaNewsArticle:
    """Benzinga news article"""
    id: str
    title: str
    body: str
    url: str
    created: datetime
    updated: datetime
    tickers: List[str]
    channels: List[str]
    action: Optional[NewsAction] = None  # For WebSocket messages

    @classmethod
    def _parse_datetime(cls, dt_str: str) -> datetime:
        """Parse datetime from various formats."""
        if not dt_str:
            return datetime.now()

        if isinstance(dt_str, datetime):
            return dt_str

        # Try multiple formats
        formats = [
            '%Y-%m-%dT%H:%M:%S.%fZ',      # RFC3339Milli
            '%Y-%m-%dT%H:%M:%SZ',          # RFC3339
            '%Y-%m-%dT%H:%M:%S.%f%z',      # With timezone
            '%Y-%m-%dT%H:%M:%S%z',         # With timezone no ms
        ]

        for fmt in formats:
            try:
                return datetime.strptime(dt_str, fmt)
            except ValueError:
                continue

        # Fallback: try fromisoformat
        try:
            return datetime.fromisoformat(dt_str.replace('Z', '+00:00'))
        except ValueError:
            return datetime.now()

    @classmethod
    def _extract_tickers(cls, data: dict) -> List[str]:
        """Extract tickers from various field names."""
        tickers: List[str] = []

        # Try 'stocks' (REST API)
        stocks = data.get('stocks', [])
        if stocks:
            for stock in stocks:
                if isinstance(stock, dict):
                    ticker = stock.get('name', '') or stock.get('symbol', '')
                    if ticker:
                        tickers.append(ticker)
                elif stock:
                    tickers.append(str(stock))

        # Try 'securities' (WebSocket)
        securities = data.get('securities', [])
        if securities:
            for sec in securities:
                if isinstance(sec, dict):
                    ticker = sec.get('symbol', '') or sec.get('name', '')
                    if ticker:
                        tickers.append(ticker)
                elif sec:
                    tickers.append(str(sec))

        # Dedupe while preserving order (Benzinga usually puts the primary ticker first).
        seen = set()
        ordered: List[str] = []
        for t in tickers:
            symbol = str(t or "").strip().upper()
            if not symbol or symbol in seen:
                continue
            seen.add(symbol)
            ordered.append(symbol)

        return ordered

    @classmethod
    def _extract_channels(cls, data: dict) -> List[str]:
        """Extract channel names from various formats."""
        channels = []
        raw_channels = data.get('channels', [])

        if raw_channels:
            for ch in raw_channels:
                if isinstance(ch, dict):
                    name = ch.get('name', '')
                    if name:
                        channels.append(name)
                elif ch:
                    channels.append(str(ch))

        return channels

    @classmethod
    def from_api_response(cls, data: dict) -> 'BenzingaNewsArticle':
        """Parse from Benzinga REST API response"""
        return cls(
            id=str(data.get('id', '')),
            title=data.get('title', ''),
            body=data.get('body', data.get('teaser', '')),
            url=data.get('url', ''),
            created=cls._parse_datetime(data.get('created', '')),
            updated=cls._parse_datetime(data.get('updated', '')),
            tickers=cls._extract_tickers(data),
            channels=cls._extract_channels(data),
            action=None
        )

    @classmethod
    def from_websocket_message(cls, message: dict) -> Optional['BenzingaNewsArticle']:
        """
        Parse from Benzinga WebSocket message.

        WebSocket format:
        {
            "api_version": "websocket/v1",
            "kind": "News/v1",
            "data": {
                "id": 123,
                "action": "Created|Updated|Removed",
                "timestamp": "...",
                "content": { ... article data ... }
            }
        }
        """
        # Validate message structure
        if message.get('kind') != 'News/v1':
            return None

        data = message.get('data', {})
        action_str = data.get('action', '')
        content = data.get('content', {})

        if not content:
            return None

        # Parse action
        action = None
        if action_str:
            try:
                action = NewsAction(action_str)
            except ValueError:
                pass

        # Skip removed articles
        if action == NewsAction.REMOVED:
            return None

        return cls(
            id=str(content.get('id', data.get('id', ''))),
            title=content.get('title', ''),
            body=content.get('body', content.get('teaser', '')),
            url=content.get('url', ''),
            created=cls._parse_datetime(content.get('created_at', '')),
            updated=cls._parse_datetime(content.get('updated_at', data.get('timestamp', ''))),
            tickers=cls._extract_tickers(content),
            channels=cls._extract_channels(content),
            action=action
        )

    @property
    def is_new(self) -> bool:
        """Check if this is a newly created article."""
        return self.action == NewsAction.CREATED or self.action is None

    def __str__(self) -> str:
        action_str = f"[{self.action.value}] " if self.action else ""
        title_preview = self.title[:50] if self.title else "No title"
        return f"BenzingaArticle({action_str}{self.id}, {title_preview}...)"
