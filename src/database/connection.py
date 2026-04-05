"""
Database connection management with async support.
"""

import asyncio
import logging
import os
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, AsyncIterator, Iterator

import aiosqlite

from .schema import ALL_TABLES, ALL_INDEXES, SIGNALS_TABLE, run_migrations as run_schema_migrations

logger = logging.getLogger(__name__)


class DatabaseConnection:
    """
    SQLite database connection manager.
    Supports both sync and async operations.
    """

    def __init__(self, db_path: str = "data/stocktrading.db"):
        self.db_path = db_path
        self._ensure_directory()
        self._sync_connection: Optional[sqlite3.Connection] = None

    def _ensure_directory(self) -> None:
        """Ensure database directory exists"""
        db_dir = os.path.dirname(self.db_path)
        if db_dir:
            Path(db_dir).mkdir(parents=True, exist_ok=True)

    # =========================================================================
    # Synchronous operations
    # =========================================================================

    @contextmanager
    def get_sync_connection(self) -> Iterator[sqlite3.Connection]:
        """Get synchronous database connection"""
        conn = sqlite3.connect(
            self.db_path,
            check_same_thread=False,
            timeout=30.0
        )
        conn.row_factory = sqlite3.Row

        # Enable WAL mode for better concurrency
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")

        try:
            yield conn
        finally:
            conn.close()

    def execute_sync(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        """Execute SQL synchronously"""
        with self.get_sync_connection() as conn:
            cursor = conn.execute(sql, params)
            conn.commit()
            return cursor

    def fetch_one_sync(self, sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        """Fetch single row synchronously"""
        with self.get_sync_connection() as conn:
            cursor = conn.execute(sql, params)
            row = cursor.fetchone()
            return dict(row) if row else None

    def fetch_all_sync(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        """Fetch all rows synchronously"""
        with self.get_sync_connection() as conn:
            cursor = conn.execute(sql, params)
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    # =========================================================================
    # Asynchronous operations
    # =========================================================================

    @asynccontextmanager
    async def get_async_connection(self) -> AsyncIterator[aiosqlite.Connection]:
        """Get asynchronous database connection"""
        conn = await aiosqlite.connect(
            self.db_path,
            timeout=30.0
        )
        conn.row_factory = aiosqlite.Row

        # Enable WAL mode for better concurrency
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA busy_timeout=5000")
        await conn.execute("PRAGMA foreign_keys=ON")

        try:
            yield conn
        finally:
            await conn.close()

    async def execute(self, sql: str, params: tuple = ()) -> aiosqlite.Cursor:
        """Execute SQL asynchronously"""
        async with self.get_async_connection() as conn:
            cursor = await conn.execute(sql, params)
            await conn.commit()
            return cursor

    async def execute_many(self, sql: str, params_list: List[tuple]) -> None:
        """Execute SQL with multiple parameter sets"""
        async with self.get_async_connection() as conn:
            await conn.executemany(sql, params_list)
            await conn.commit()

    async def fetch_one(self, sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        """Fetch single row asynchronously"""
        async with self.get_async_connection() as conn:
            cursor = await conn.execute(sql, params)
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def fetch_all(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        """Fetch all rows asynchronously"""
        async with self.get_async_connection() as conn:
            cursor = await conn.execute(sql, params)
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def insert_returning_id(self, sql: str, params: tuple = ()) -> int:
        """Insert and return the new row ID"""
        async with self.get_async_connection() as conn:
            cursor = await conn.execute(sql, params)
            await conn.commit()
            return cursor.lastrowid

    # =========================================================================
    # Schema management
    # =========================================================================

    def initialize_schema(self) -> None:
        """Initialize database schema (synchronous)"""
        logger.info(f"Initializing database at {self.db_path}")

        with self.get_sync_connection() as conn:
            # Create tables
            for table_sql in ALL_TABLES:
                conn.execute(table_sql)

            # Run migrations for existing tables (add new columns)
            self._run_migrations(conn)

            # Create indexes (ignore errors for columns that don't exist yet)
            for index_sql in ALL_INDEXES:
                try:
                    conn.execute(index_sql)
                except Exception:
                    pass  # Index might reference non-existent column in old DB

            conn.commit()

        logger.info("Database schema initialized successfully")

    def _run_migrations(self, conn) -> None:
        """Add new columns to existing tables."""
        self._migrate_legacy_signals_table(conn)

        # news_cache migrations
        news_cache_columns = [
            ("benzinga_id", "TEXT"),
            ("body_snippet", "TEXT"),
            ("tickers", "TEXT"),
            ("channels", "TEXT"),
            ("created_at", "TEXT"),
            ("source", "TEXT DEFAULT 'benzinga'"),
        ]

        for col_name, col_type in news_cache_columns:
            try:
                conn.execute(f"ALTER TABLE news_cache ADD COLUMN {col_name} {col_type}")
            except Exception:
                pass  # Column already exists

        # Run schema-level migrations (safe/idempotent).
        try:
            results = run_schema_migrations(conn)
            if results.get("failed"):
                logger.warning(f"Database migrations had failures: {results}")
        except Exception as e:
            logger.debug(f"Schema migrations skipped/failed: {e}")

    def _migrate_legacy_signals_table(self, conn) -> None:
        """
        Migrate older `signals` tables that were created with a catalyst_type CHECK
        constraint (e.g. `catalyst_type_check`) which breaks when new catalyst types
        are added.
        """
        try:
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='signals'"
            ).fetchone()
            table_sql = row[0] if row else ""
        except Exception:
            return

        if not table_sql or "catalyst_type_check" not in table_sql:
            return

        logger.warning("Migrating legacy signals table (removing catalyst_type_check)")

        create_sql = SIGNALS_TABLE.replace(
            "CREATE TABLE IF NOT EXISTS signals", "CREATE TABLE signals_new"
        )

        try:
            # On some filesystems, schema changes under WAL can fail with
            # "unable to open database file". Temporarily switch to DELETE mode.
            try:
                previous_journal = conn.execute("PRAGMA journal_mode").fetchone()
                previous_journal = previous_journal[0] if previous_journal else None
            except Exception:
                previous_journal = None

            try:
                conn.execute("PRAGMA journal_mode=DELETE")
            except Exception:
                pass

            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("SAVEPOINT legacy_signals_migration")

            conn.execute("DROP TABLE IF EXISTS signals_new")
            conn.execute(create_sql)

            old_cols = [
                r[1] for r in conn.execute("PRAGMA table_info(signals)").fetchall()
            ]
            new_cols = [
                r[1] for r in conn.execute("PRAGMA table_info(signals_new)").fetchall()
            ]
            common = [c for c in old_cols if c in new_cols]
            if common:
                cols_csv = ", ".join(common)
                conn.execute(
                    f"INSERT INTO signals_new ({cols_csv}) SELECT {cols_csv} FROM signals"
                )

            conn.execute("DROP TABLE signals")
            conn.execute("ALTER TABLE signals_new RENAME TO signals")
            conn.execute("RELEASE legacy_signals_migration")
        except Exception as e:
            try:
                conn.execute("ROLLBACK TO legacy_signals_migration")
                conn.execute("RELEASE legacy_signals_migration")
            except Exception:
                pass
            logger.error(f"Legacy signals migration failed: {e}")
        finally:
            try:
                conn.execute("PRAGMA foreign_keys=ON")
            except Exception:
                pass
            if previous_journal:
                try:
                    conn.execute(f"PRAGMA journal_mode={previous_journal}")
                except Exception:
                    pass

    async def initialize_schema_async(self) -> None:
        """Initialize database schema (asynchronous)"""
        logger.info(f"Initializing database at {self.db_path}")

        async with self.get_async_connection() as conn:
            # Create tables
            for table_sql in ALL_TABLES:
                await conn.execute(table_sql)

            # Create indexes
            for index_sql in ALL_INDEXES:
                await conn.execute(index_sql)

            await conn.commit()

        logger.info("Database schema initialized successfully")

    def table_exists(self, table_name: str) -> bool:
        """Check if a table exists"""
        result = self.fetch_one_sync(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,)
        )
        return result is not None

    async def table_exists_async(self, table_name: str) -> bool:
        """Check if a table exists (async)"""
        result = await self.fetch_one(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,)
        )
        return result is not None

    # =========================================================================
    # Utility methods
    # =========================================================================

    def get_table_count(self, table_name: str) -> int:
        """Get row count for a table"""
        result = self.fetch_one_sync(f"SELECT COUNT(*) as count FROM {table_name}")
        return result['count'] if result else 0

    async def get_table_count_async(self, table_name: str) -> int:
        """Get row count for a table (async)"""
        result = await self.fetch_one(f"SELECT COUNT(*) as count FROM {table_name}")
        return result['count'] if result else 0

    def vacuum(self) -> None:
        """Optimize database by running VACUUM"""
        with self.get_sync_connection() as conn:
            conn.execute("VACUUM")

    async def vacuum_async(self) -> None:
        """Optimize database by running VACUUM (async)"""
        async with self.get_async_connection() as conn:
            await conn.execute("VACUUM")


# Global database instance
_db_instance: Optional[DatabaseConnection] = None


def get_database(db_path: Optional[str] = None) -> DatabaseConnection:
    """Get or create database instance"""
    global _db_instance

    if _db_instance is None:
        path = db_path or os.getenv("DATABASE_PATH", "data/stocktrading.db")
        _db_instance = DatabaseConnection(path)

    return _db_instance


def init_database(db_path: Optional[str] = None) -> DatabaseConnection:
    """Initialize database with schema"""
    db = get_database(db_path)
    db.initialize_schema()
    return db


async def init_database_async(db_path: Optional[str] = None) -> DatabaseConnection:
    """Initialize database with schema (async)"""
    db = get_database(db_path)
    await db.initialize_schema_async()
    return db
