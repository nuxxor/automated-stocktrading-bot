"""
Market Indexer - SQLite storage for Polymarket markets.

This is JOB 1: Metadata indexer.
Runs periodically (every 5-15 minutes) to:
1. Fetch all active markets from Gamma API
2. Parse questions into EventKeys
3. Store in SQLite for fast querying

Query patterns supported:
- By ticker: "AAPL", "NVDA"
- By category: EARNINGS, FDA
- By quarter/year: Q4 2024
- By combination: AAPL + EARNINGS + Q4 2024
"""

import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any

from .schemas import MarketIndex, EventKey, Category, Metric, Predicate
from .gamma_client import GammaClient
from .market_parser import parse_market_question

logger = logging.getLogger(__name__)

# Default database path
DEFAULT_DB_PATH = Path(__file__).parent.parent.parent / "data" / "markets.db"

# Schema version for migrations
SCHEMA_VERSION = 1

SCHEMA_SQL = """
-- Markets table
CREATE TABLE IF NOT EXISTS markets (
    market_id TEXT PRIMARY KEY,
    clob_token_id_yes TEXT NOT NULL,
    clob_token_id_no TEXT NOT NULL,
    question TEXT NOT NULL,
    slug TEXT,
    description TEXT,

    -- Parsed EventKey (JSON)
    event_key_json TEXT,
    category TEXT,
    tickers_json TEXT,
    period_quarter INTEGER,
    period_year INTEGER,
    yes_means TEXT,

    -- Metadata from Gamma
    liquidity REAL DEFAULT 0,
    volume_total REAL DEFAULT 0,
    resolution_date TEXT,
    active INTEGER DEFAULT 1,
    closed INTEGER DEFAULT 0,

    -- Current prices (snapshot)
    yes_price REAL,
    no_price REAL,

    -- Indexing metadata
    indexed_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    parse_success INTEGER DEFAULT 0
);

-- Indexes for fast querying
CREATE INDEX IF NOT EXISTS idx_markets_category ON markets(category);
CREATE INDEX IF NOT EXISTS idx_markets_active ON markets(active);
CREATE INDEX IF NOT EXISTS idx_markets_quarter_year ON markets(period_quarter, period_year);
CREATE INDEX IF NOT EXISTS idx_markets_liquidity ON markets(liquidity DESC);

-- Ticker lookup table (market can have multiple tickers)
CREATE TABLE IF NOT EXISTS market_tickers (
    market_id TEXT NOT NULL,
    ticker TEXT NOT NULL,
    PRIMARY KEY (market_id, ticker),
    FOREIGN KEY (market_id) REFERENCES markets(market_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_market_tickers_ticker ON market_tickers(ticker);

-- Indexing history
CREATE TABLE IF NOT EXISTS index_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    total_markets INTEGER,
    new_markets INTEGER,
    updated_markets INTEGER,
    parsed_markets INTEGER,
    status TEXT DEFAULT 'running'
);

-- Schema version
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY
);
"""


class MarketIndexer:
    """
    SQLite-based market indexer for fast querying.

    Usage:
        indexer = MarketIndexer()
        await indexer.refresh()  # Fetch and index all markets
        markets = indexer.find_by_ticker("AAPL")
        markets = indexer.find_earnings_markets("NVDA", quarter=4, year=2024)
    """

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: Optional[sqlite3.Connection] = None
        self._rebuild_required: bool = False
        self._ensure_schema()

    def _get_conn(self) -> sqlite3.Connection:
        """Get database connection."""
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            try:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA busy_timeout=5000")
                self._conn.execute("PRAGMA foreign_keys=ON")
            except Exception:
                pass
        return self._conn

    def _detect_corrupted_index(self) -> None:
        """
        Detect a corrupted index and mark it for rebuild on next refresh.

        We previously had a bug where `clobTokenIds` was treated as a string,
        causing the first characters ('[', '"', ...) to be stored as token IDs
        for every market. That breaks real-time pricing and trading.
        """
        conn = self._get_conn()
        try:
            row = conn.execute("SELECT COUNT(*) FROM markets").fetchone()
            total = int(row[0]) if row else 0
            if total <= 0:
                return

            row = conn.execute(
                "SELECT COUNT(*) FROM markets WHERE clob_token_id_yes = '[' AND clob_token_id_no = '\"'"
            ).fetchone()
            bad = int(row[0]) if row else 0

            # Only reset if this looks systemic (avoid wiping on a few bad rows).
            if bad >= max(10, int(total * 0.5)):
                logger.warning(
                    "Detected corrupted Polymarket token IDs in markets.db; will rebuild on next refresh"
                )
                self._rebuild_required = True
        except Exception:
            # Never fail startup due to corruption detection.
            return
    
    def _clear_index(self) -> None:
        """Clear indexed markets and ticker mappings."""
        conn = self._get_conn()
        conn.execute("DELETE FROM market_tickers")
        conn.execute("DELETE FROM markets")
        conn.commit()

    def _ensure_schema(self):
        """Create tables if they don't exist."""
        conn = self._get_conn()
        conn.executescript(SCHEMA_SQL)

        # Check/set schema version
        cursor = conn.execute("SELECT version FROM schema_version LIMIT 1")
        row = cursor.fetchone()
        if row is None:
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
        conn.commit()
        self._detect_corrupted_index()

    def close(self):
        """Close database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None

    def _serialize_event_key(self, event_key: Optional[EventKey]) -> Dict[str, Any]:
        """Serialize EventKey to JSON-compatible dict."""
        if not event_key:
            return {}

        return {
            "category": event_key.category.value if event_key.category else None,
            "tickers": event_key.tickers,
            "company_names": event_key.company_names,
            "period_quarter": event_key.period_quarter,
            "period_year": event_key.period_year,
            "is_fiscal": event_key.is_fiscal,
            "metric": event_key.metric.value if event_key.metric else None,
            "predicate": event_key.predicate.value if event_key.predicate else None,
            "yes_means": event_key.yes_means.value if event_key.yes_means else None,
            "threshold_value": event_key.threshold_value,
            "parse_confidence": event_key.parse_confidence,
        }

    def _deserialize_event_key(self, data: Dict[str, Any]) -> Optional[EventKey]:
        """Deserialize EventKey from JSON dict."""
        if not data:
            return None

        try:
            return EventKey(
                category=Category(data["category"]) if data.get("category") else Category.OTHER,
                tickers=data.get("tickers", []),
                company_names=data.get("company_names", []),
                period_quarter=data.get("period_quarter"),
                period_year=data.get("period_year"),
                is_fiscal=data.get("is_fiscal", False),
                metric=Metric(data["metric"]) if data.get("metric") else Metric.OVERALL,
                predicate=Predicate(data["predicate"]) if data.get("predicate") else None,
                yes_means=Predicate(data["yes_means"]) if data.get("yes_means") else None,
                threshold_value=data.get("threshold_value"),
                parse_confidence=data.get("parse_confidence", 0.0),
            )
        except (KeyError, ValueError) as e:
            logger.warning(f"Error deserializing EventKey: {e}")
            return None

    def _row_to_market_index(self, row: sqlite3.Row) -> MarketIndex:
        """Convert database row to MarketIndex."""
        event_key = None
        if row["event_key_json"]:
            try:
                event_key_data = json.loads(row["event_key_json"])
                event_key = self._deserialize_event_key(event_key_data)
            except json.JSONDecodeError:
                pass

        resolution_date = None
        if row["resolution_date"]:
            try:
                resolution_date = datetime.fromisoformat(row["resolution_date"])
            except ValueError:
                pass

        indexed_at = None
        if row["indexed_at"]:
            try:
                indexed_at = datetime.fromisoformat(row["indexed_at"])
            except ValueError:
                pass

        return MarketIndex(
            market_id=row["market_id"],
            clob_token_id_yes=row["clob_token_id_yes"],
            clob_token_id_no=row["clob_token_id_no"],
            question=row["question"],
            slug=row["slug"],
            description=row["description"],
            event_key=event_key,
            liquidity=row["liquidity"] or 0.0,
            volume_24h=0.0,
            volume_total=row["volume_total"] or 0.0,
            resolution_date=resolution_date,
            active=bool(row["active"]),
            closed=bool(row["closed"]),
            yes_price=row["yes_price"],
            no_price=row["no_price"],
            indexed_at=indexed_at,
            parse_success=bool(row["parse_success"]),
        )

    def upsert_market(self, market: MarketIndex):
        """Insert or update a market."""
        conn = self._get_conn()
        now = datetime.now().isoformat()

        event_key_json = json.dumps(self._serialize_event_key(market.event_key))
        tickers_json = json.dumps(market.event_key.tickers if market.event_key else [])

        conn.execute("""
            INSERT INTO markets (
                market_id, clob_token_id_yes, clob_token_id_no,
                question, slug, description,
                event_key_json, category, tickers_json,
                period_quarter, period_year, yes_means,
                liquidity, volume_total, resolution_date,
                active, closed, yes_price, no_price,
                indexed_at, updated_at, parse_success
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(market_id) DO UPDATE SET
                clob_token_id_yes = excluded.clob_token_id_yes,
                clob_token_id_no = excluded.clob_token_id_no,
                question = excluded.question,
                event_key_json = excluded.event_key_json,
                category = excluded.category,
                tickers_json = excluded.tickers_json,
                period_quarter = excluded.period_quarter,
                period_year = excluded.period_year,
                yes_means = excluded.yes_means,
                liquidity = excluded.liquidity,
                volume_total = excluded.volume_total,
                active = excluded.active,
                closed = excluded.closed,
                yes_price = excluded.yes_price,
                no_price = excluded.no_price,
                updated_at = excluded.updated_at,
                parse_success = excluded.parse_success
        """, (
            market.market_id,
            market.clob_token_id_yes,
            market.clob_token_id_no,
            market.question,
            market.slug,
            market.description,
            event_key_json,
            market.event_key.category.value if market.event_key else None,
            tickers_json,
            market.event_key.period_quarter if market.event_key else None,
            market.event_key.period_year if market.event_key else None,
            market.event_key.yes_means.value if market.event_key and market.event_key.yes_means else None,
            market.liquidity,
            market.volume_total,
            market.resolution_date.isoformat() if market.resolution_date else None,
            1 if market.active else 0,
            1 if market.closed else 0,
            market.yes_price,
            market.no_price,
            now,
            now,
            1 if market.parse_success else 0,
        ))

        # Update ticker lookup table
        if market.event_key and market.event_key.tickers:
            # Remove old ticker mappings
            conn.execute("DELETE FROM market_tickers WHERE market_id = ?", (market.market_id,))
            # Insert new mappings
            for ticker in market.event_key.tickers:
                conn.execute(
                    "INSERT OR IGNORE INTO market_tickers (market_id, ticker) VALUES (?, ?)",
                    (market.market_id, ticker.upper())
                )

        conn.commit()

    def bulk_upsert(self, markets: List[MarketIndex]):
        """Bulk insert/update markets."""
        for market in markets:
            self.upsert_market(market)

    async def refresh(self, max_markets: int = 2000) -> Dict[str, int]:
        """
        Refresh market index from Gamma API.

        Returns stats about the refresh operation.
        """
        conn = self._get_conn()
        started_at = datetime.now().isoformat()

        # Record run start
        cursor = conn.execute(
            "INSERT INTO index_runs (started_at, status) VALUES (?, 'running')",
            (started_at,)
        )
        run_id = cursor.lastrowid
        conn.commit()

        stats = {
            "total": 0,
            "new": 0,
            "updated": 0,
            "parsed": 0,
        }

        try:
            client = GammaClient()

            fetch_limit = max_markets
            if self._rebuild_required:
                try:
                    row = conn.execute("SELECT COUNT(*) FROM markets").fetchone()
                    existing_total = int(row[0]) if row else 0
                    if existing_total > 0:
                        fetch_limit = min(max(max_markets, existing_total), 5000)
                except Exception:
                    pass

            # Get existing market IDs
            existing_ids = set()
            if not self._rebuild_required:
                cursor = conn.execute("SELECT market_id FROM markets")
                for row in cursor:
                    existing_ids.add(row[0])

            # Fetch all active markets
            logger.info("Fetching markets from Gamma API...")
            markets = await client.get_all_active_markets(fetch_limit)
            stats["total"] = len(markets)

            # If the existing index is corrupted, only clear it after we
            # successfully fetched fresh data (so we don't end up empty-handed).
            if self._rebuild_required and markets:
                self._clear_index()
                existing_ids = set()
                self._rebuild_required = False

            # Upsert each market
            for market in markets:
                if market.market_id in existing_ids:
                    stats["updated"] += 1
                else:
                    stats["new"] += 1

                if market.parse_success:
                    stats["parsed"] += 1

                self.upsert_market(market)

            # Update run record
            conn.execute("""
                UPDATE index_runs SET
                    completed_at = ?,
                    total_markets = ?,
                    new_markets = ?,
                    updated_markets = ?,
                    parsed_markets = ?,
                    status = 'completed'
                WHERE id = ?
            """, (
                datetime.now().isoformat(),
                stats["total"],
                stats["new"],
                stats["updated"],
                stats["parsed"],
                run_id,
            ))
            conn.commit()

            logger.info(
                f"Index refresh complete: {stats['total']} total, "
                f"{stats['new']} new, {stats['parsed']} parsed"
            )

            await client.close()

        except Exception as e:
            logger.error(f"Index refresh failed: {e}")
            conn.execute(
                "UPDATE index_runs SET status = 'failed' WHERE id = ?",
                (run_id,)
            )
            conn.commit()
            raise

        return stats

    # Query methods

    def get_market(self, market_id: str) -> Optional[MarketIndex]:
        """Get a single market by ID."""
        conn = self._get_conn()
        cursor = conn.execute(
            "SELECT * FROM markets WHERE market_id = ?",
            (market_id,)
        )
        row = cursor.fetchone()
        return self._row_to_market_index(row) if row else None

    def find_by_ticker(
        self,
        ticker: str,
        active_only: bool = True,
        min_liquidity: float = 0
    ) -> List[MarketIndex]:
        """Find markets by ticker."""
        conn = self._get_conn()

        query = """
            SELECT m.* FROM markets m
            JOIN market_tickers mt ON m.market_id = mt.market_id
            WHERE mt.ticker = ?
        """
        params = [ticker.upper()]

        if active_only:
            query += " AND m.active = 1"

        if min_liquidity > 0:
            query += " AND m.liquidity >= ?"
            params.append(min_liquidity)

        query += " ORDER BY m.liquidity DESC"

        cursor = conn.execute(query, params)
        return [self._row_to_market_index(row) for row in cursor]

    def find_by_category(
        self,
        category: Category,
        active_only: bool = True,
        min_liquidity: float = 0
    ) -> List[MarketIndex]:
        """Find markets by category."""
        conn = self._get_conn()

        query = "SELECT * FROM markets WHERE category = ?"
        params = [category.value]

        if active_only:
            query += " AND active = 1"

        if min_liquidity > 0:
            query += " AND liquidity >= ?"
            params.append(min_liquidity)

        query += " ORDER BY liquidity DESC"

        cursor = conn.execute(query, params)
        return [self._row_to_market_index(row) for row in cursor]

    def find_earnings_markets(
        self,
        ticker: Optional[str] = None,
        quarter: Optional[int] = None,
        year: Optional[int] = None,
        active_only: bool = True,
        min_liquidity: float = 1000,
    ) -> List[MarketIndex]:
        """
        Find earnings markets with specific criteria.

        This is the main query for news-market matching.
        """
        conn = self._get_conn()

        query = "SELECT m.* FROM markets m WHERE m.category = 'earnings'"
        params = []

        if ticker:
            query += """
                AND m.market_id IN (
                    SELECT market_id FROM market_tickers WHERE ticker = ?
                )
            """
            params.append(ticker.upper())

        if quarter:
            query += " AND m.period_quarter = ?"
            params.append(quarter)

        if year:
            query += " AND m.period_year = ?"
            params.append(year)

        if active_only:
            query += " AND m.active = 1"

        if min_liquidity > 0:
            query += " AND m.liquidity >= ?"
            params.append(min_liquidity)

        query += " ORDER BY m.liquidity DESC"

        cursor = conn.execute(query, params)
        return [self._row_to_market_index(row) for row in cursor]

    def find_matching_markets(
        self,
        event_key: EventKey,
        active_only: bool = True,
        min_liquidity: float = 1000,
    ) -> List[MarketIndex]:
        """
        Find markets matching an EventKey.

        Uses structured query for exact matching.
        """
        conn = self._get_conn()

        # Start with category
        query = "SELECT m.* FROM markets m WHERE m.category = ?"
        params = [event_key.category.value]

        # Add ticker filter if available
        if event_key.tickers:
            placeholders = ",".join("?" * len(event_key.tickers))
            query += f"""
                AND m.market_id IN (
                    SELECT market_id FROM market_tickers
                    WHERE ticker IN ({placeholders})
                )
            """
            params.extend([t.upper() for t in event_key.tickers])

        # Add quarter/year for earnings
        if event_key.category == Category.EARNINGS:
            if event_key.period_quarter:
                query += " AND m.period_quarter = ?"
                params.append(event_key.period_quarter)

            if event_key.period_year:
                query += " AND m.period_year = ?"
                params.append(event_key.period_year)

        if active_only:
            query += " AND m.active = 1"

        if min_liquidity > 0:
            query += " AND m.liquidity >= ?"
            params.append(min_liquidity)

        query += " ORDER BY m.liquidity DESC"

        cursor = conn.execute(query, params)
        results = [self._row_to_market_index(row) for row in cursor]

        # Post-filter with EventKey.matches() for additional validation
        filtered = []
        for market in results:
            if market.event_key and event_key.matches(market.event_key):
                filtered.append(market)

        return filtered

    def search_markets_by_keywords(
        self,
        keywords: List[str],
        active_only: bool = True,
        min_liquidity: float = 5000,
        limit: int = 100,
    ) -> List[MarketIndex]:
        """
        Search markets by keywords in question text.

        Useful for finding "hot" markets to subscribe to for real-time pricing.

        Args:
            keywords: List of keywords to search for (case-insensitive)
            active_only: Only return active markets
            min_liquidity: Minimum liquidity filter
            limit: Maximum results to return

        Returns:
            List of matching markets ordered by liquidity
        """
        conn = self._get_conn()

        # Build WHERE clause with OR conditions for each keyword
        conditions = []
        params = []

        for kw in keywords:
            conditions.append("LOWER(question) LIKE ?")
            params.append(f"%{kw.lower()}%")

        if not conditions:
            return []

        query = f"""
            SELECT * FROM markets
            WHERE ({' OR '.join(conditions)})
        """

        if active_only:
            query += " AND active = 1"

        if min_liquidity > 0:
            query += " AND liquidity >= ?"
            params.append(min_liquidity)

        query += f" ORDER BY liquidity DESC LIMIT {limit}"

        cursor = conn.execute(query, params)
        return [self._row_to_market_index(row) for row in cursor]

    def get_stats(self) -> Dict[str, Any]:
        """Get index statistics."""
        conn = self._get_conn()

        stats = {}

        # Total markets
        cursor = conn.execute("SELECT COUNT(*) FROM markets")
        stats["total_markets"] = cursor.fetchone()[0]

        # Active markets
        cursor = conn.execute("SELECT COUNT(*) FROM markets WHERE active = 1")
        stats["active_markets"] = cursor.fetchone()[0]

        # Parsed markets
        cursor = conn.execute("SELECT COUNT(*) FROM markets WHERE parse_success = 1")
        stats["parsed_markets"] = cursor.fetchone()[0]

        # By category
        cursor = conn.execute("""
            SELECT category, COUNT(*) as count
            FROM markets WHERE active = 1
            GROUP BY category
        """)
        stats["by_category"] = {row["category"]: row["count"] for row in cursor}

        # Last refresh
        cursor = conn.execute("""
            SELECT * FROM index_runs
            WHERE status = 'completed'
            ORDER BY completed_at DESC LIMIT 1
        """)
        row = cursor.fetchone()
        if row:
            stats["last_refresh"] = {
                "completed_at": row["completed_at"],
                "total_markets": row["total_markets"],
                "new_markets": row["new_markets"],
            }

        return stats


# Convenience functions
def get_indexer(db_path: Optional[Path] = None) -> MarketIndexer:
    """Get a MarketIndexer instance."""
    return MarketIndexer(db_path)


# CLI for manual refresh
if __name__ == "__main__":
    import asyncio

    async def main():
        indexer = MarketIndexer()

        print("Refreshing market index...")
        stats = await indexer.refresh()

        print(f"\nRefresh complete:")
        print(f"  Total: {stats['total']}")
        print(f"  New: {stats['new']}")
        print(f"  Updated: {stats['updated']}")
        print(f"  Parsed: {stats['parsed']}")

        print("\nIndex stats:")
        idx_stats = indexer.get_stats()
        print(f"  Total markets: {idx_stats['total_markets']}")
        print(f"  Active: {idx_stats['active_markets']}")
        print(f"  Parsed: {idx_stats['parsed_markets']}")
        print(f"  By category: {idx_stats.get('by_category', {})}")

        indexer.close()

    asyncio.run(main())
