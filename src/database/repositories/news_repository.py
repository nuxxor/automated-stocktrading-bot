"""
News cache repository for database operations.
"""

import hashlib
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from ..connection import DatabaseConnection
from ...integrations.benzinga.models import BenzingaNewsArticle

logger = logging.getLogger(__name__)


class NewsRepository:
    """
    Repository for storing all processed news articles.

    Uses the news_cache table for deduplication and audit trails.
    Stores tickers and channels for analytics.
    """

    def __init__(self, db: DatabaseConnection):
        self.db = db
        # Note: Column migrations are handled in DatabaseConnection._run_migrations()

    def save_article(self, article: BenzingaNewsArticle, signal_generated: bool) -> int:
        """
        Save a news article to the cache.

        Args:
            article: BenzingaNewsArticle to store
            signal_generated: Whether a signal was generated for this article

        Returns:
            Inserted row ID, or -1 if already exists
        """
        news_hash = self._build_hash(article)
        processed_at = datetime.now(timezone.utc).isoformat()

        # Convert lists to JSON strings
        tickers_json = json.dumps(article.tickers) if article.tickers else None
        channels_json = json.dumps(article.channels) if article.channels else None

        # Get body snippet (first 500 chars)
        body_snippet = article.body[:500] if article.body else None

        # Get created_at from article
        created_at = article.created.isoformat() if article.created else None

        sql = """
            INSERT OR IGNORE INTO news_cache (
                news_hash, benzinga_id, headline, body_snippet, url,
                tickers, channels, created_at, processed_at, signal_generated, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """

        cursor = self.db.execute_sync(sql, (
            news_hash,
            article.id,
            article.title,
            body_snippet,
            article.url,
            tickers_json,
            channels_json,
            created_at,
            processed_at,
            1 if signal_generated else 0,
            'benzinga'
        ))

        if cursor.rowcount == 0:
            # Article already exists, update signal_generated if needed
            if signal_generated:
                self._mark_signal_generated(news_hash)
            return -1

        return cursor.lastrowid

    def _mark_signal_generated(self, news_hash: str) -> None:
        """Mark an existing article as having generated a signal."""
        sql = """
            UPDATE news_cache
            SET signal_generated = 1
            WHERE news_hash = ?
        """
        self.db.execute_sync(sql, (news_hash,))

    def get_recent_articles(self, hours: int = 24, limit: int = 100) -> List[dict]:
        """Get recent articles from cache."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        sql = """
            SELECT id, benzinga_id, headline, url, body_snippet, tickers, channels,
                   created_at, processed_at, signal_generated
            FROM news_cache
            WHERE processed_at >= ?
            ORDER BY processed_at DESC
            LIMIT ?
        """
        rows = self.db.fetch_all_sync(sql, (cutoff, limit))

        articles = []
        for row in rows:
            articles.append({
                'id': row.get('id'),
                'benzinga_id': row.get('benzinga_id'),
                'headline': row.get('headline'),
                'url': row.get('url'),
                'body_snippet': row.get('body_snippet'),
                'tickers': json.loads(row.get('tickers') or "[]"),
                'channels': json.loads(row.get('channels') or "[]"),
                'created_at': row.get('created_at'),
                'processed_at': row.get('processed_at'),
                'signal_generated': bool(row.get('signal_generated') or 0),
            })
        return articles

    def get_articles_by_ticker(self, ticker: str, limit: int = 50) -> List[dict]:
        """Get articles mentioning a specific ticker."""
        # Use LIKE since tickers is JSON array
        sql = """
            SELECT id, benzinga_id, headline, tickers, channels,
                   created_at, processed_at, signal_generated
            FROM news_cache
            WHERE tickers LIKE ?
            ORDER BY processed_at DESC
            LIMIT ?
        """
        rows = self.db.fetch_all_sync(sql, (f'%"{ticker}"%', limit))

        articles = []
        for row in rows:
            articles.append({
                'id': row.get('id'),
                'benzinga_id': row.get('benzinga_id'),
                'headline': row.get('headline'),
                'tickers': json.loads(row.get('tickers') or "[]"),
                'channels': json.loads(row.get('channels') or "[]"),
                'created_at': row.get('created_at'),
                'processed_at': row.get('processed_at'),
                'signal_generated': bool(row.get('signal_generated') or 0),
            })
        return articles

    def get_stats(self) -> dict:
        """Get news cache statistics."""
        sql = """
            SELECT
                COUNT(*) as total,
                SUM(signal_generated) as with_signals,
                MIN(processed_at) as oldest,
                MAX(processed_at) as newest
            FROM news_cache
        """
        row = self.db.fetch_one_sync(sql)

        if row:
            return {
                'total_articles': row.get('total') or 0,
                'articles_with_signals': row.get('with_signals') or 0,
                'oldest_article': row.get('oldest'),
                'newest_article': row.get('newest'),
                'signal_rate': ((row.get('with_signals') or 0) / (row.get('total') or 1)) * 100
                if (row.get('total') or 0) > 0 else 0,
            }
        return {'total_articles': 0}

    def get_articles_for_replay(
        self,
        hours: int = 24,
        limit: int = 200,
        ticker: Optional[str] = None,
        only_signal_generated: bool = False,
        order: str = "asc",
    ) -> List[BenzingaNewsArticle]:
        """
        Load recent Benzinga articles from the DB for replay/testing.

        Notes:
        - Uses `body_snippet` (first 500 chars) stored in `news_cache`.
        - `created_at` is often stored without timezone; we assume UTC.
        """

        def _parse_dt(dt_str: Optional[str]) -> datetime:
            if not dt_str:
                return datetime.now(timezone.utc)
            try:
                dt = datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
            except Exception:
                return datetime.now(timezone.utc)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt

        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        where = ["processed_at >= ?"]
        params: list = [cutoff]

        if ticker:
            where.append("tickers LIKE ?")
            params.append(f'%"{ticker.upper()}"%')

        if only_signal_generated:
            where.append("signal_generated = 1")

        order_sql = "ASC" if str(order).lower() == "asc" else "DESC"

        sql = f"""
            SELECT id, benzinga_id, headline, body_snippet, url,
                   tickers, channels, created_at, processed_at
            FROM news_cache
            WHERE {' AND '.join(where)}
            ORDER BY processed_at {order_sql}
            LIMIT ?
        """
        params.append(limit)

        rows = self.db.fetch_all_sync(sql, tuple(params))
        articles: List[BenzingaNewsArticle] = []

        for row in rows:
            tickers = []
            channels = []
            try:
                tickers = json.loads(row.get("tickers") or "[]") if isinstance(row, dict) else json.loads(row[5] or "[]")
            except Exception:
                tickers = []
            try:
                channels = json.loads(row.get("channels") or "[]") if isinstance(row, dict) else json.loads(row[6] or "[]")
            except Exception:
                channels = []

            benzinga_id = row.get("benzinga_id") if isinstance(row, dict) else row[1]
            internal_id = row.get("id") if isinstance(row, dict) else row[0]
            article_id = str(benzinga_id or internal_id or "")

            headline = row.get("headline") if isinstance(row, dict) else row[2]
            body = row.get("body_snippet") if isinstance(row, dict) else row[3]
            url = row.get("url") if isinstance(row, dict) else row[4]

            created_at = row.get("created_at") if isinstance(row, dict) else row[7]
            processed_at = row.get("processed_at") if isinstance(row, dict) else row[8]
            created = _parse_dt(created_at) if created_at else _parse_dt(processed_at)

            articles.append(
                BenzingaNewsArticle(
                    id=article_id,
                    title=headline or "",
                    body=body or "",
                    url=url or "",
                    created=created,
                    updated=created,
                    tickers=[str(t).upper() for t in (tickers or []) if t],
                    channels=[str(c) for c in (channels or []) if c],
                    action=None,
                )
            )

        return articles

    @staticmethod
    def _build_hash(article: BenzingaNewsArticle) -> str:
        """Build unique hash for deduplication."""
        parts = [
            str(article.id or ""),
            article.url or "",
            article.title or "",
        ]
        raw = "|".join(parts)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()
