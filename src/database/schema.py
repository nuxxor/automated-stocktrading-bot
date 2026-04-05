"""
SQLite database schema definitions.

Enhanced with:
- Market context caching
- Signal clustering support
- Confidence calibration tracking
- Source credibility scoring
- Notification delivery management
- Pattern performance tracking
"""

# Main signals table
SIGNALS_TABLE = """
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_hash TEXT UNIQUE NOT NULL,

    -- Core fields
    catalyst_type TEXT NOT NULL,
    tickers TEXT NOT NULL,
    headline TEXT NOT NULL,
    confidence INTEGER NOT NULL,
    priority INTEGER NOT NULL,

    -- Financial details
    price_target REAL,
    deal_value_millions REAL,
    earnings_beat_pct REAL,
    contract_value_millions REAL,
    buyback_value_millions REAL,
    eps_actual REAL,
    eps_expected REAL,
    revenue_beat_pct REAL,
    index_name TEXT,
    dividend_per_share REAL,
    stake_percentage REAL,
    fda_event TEXT,
    analyst_firm TEXT,

    -- Metadata
    timestamp TEXT NOT NULL,
    url TEXT,
    body_snippet TEXT,
    source TEXT DEFAULT 'benzinga',
    processed_at TEXT NOT NULL,
    notified INTEGER DEFAULT 0,
    notified_at TEXT,

    -- Flags
    has_specific_numbers INTEGER DEFAULT 0,
    has_certainty_language INTEGER DEFAULT 0,
    has_vague_language INTEGER DEFAULT 0,
    is_premarket INTEGER DEFAULT 0,
    is_afterhours INTEGER DEFAULT 0,
    is_earnings_beat INTEGER DEFAULT 0,

    -- Backtesting
    actual_price_move_5min REAL,
    actual_price_move_1hr REAL,
    actual_price_move_1day REAL,
    backtest_result TEXT,

    -- NEW: Signal direction (bullish/bearish)
    signal_direction TEXT DEFAULT 'bullish',

    -- NEW: Source quality tracking
    source_credibility INTEGER,
    source_tier TEXT,

    -- NEW: Market context
    market_cap_millions REAL,
    relative_impact_score INTEGER,

    -- NEW: Clustering
    cluster_id INTEGER,

    -- NEW: Time decay
    time_decay_adjustment INTEGER DEFAULT 0,

    -- NEW: Calibrated confidence
    calibrated_confidence INTEGER,
    calibration_adjustment INTEGER DEFAULT 0
)
"""

SIGNALS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_signals_timestamp ON signals(timestamp DESC)",
    "CREATE INDEX IF NOT EXISTS idx_signals_catalyst_type ON signals(catalyst_type)",
    "CREATE INDEX IF NOT EXISTS idx_signals_confidence ON signals(confidence DESC)",
    "CREATE INDEX IF NOT EXISTS idx_signals_tickers ON signals(tickers)",
    "CREATE INDEX IF NOT EXISTS idx_signals_notified ON signals(notified)",
    "CREATE INDEX IF NOT EXISTS idx_signals_processed_at ON signals(processed_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_signals_hash ON signals(signal_hash)",
]


# Watchlist table
WATCHLIST_TABLE = """
CREATE TABLE IF NOT EXISTS watchlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT UNIQUE NOT NULL,
    added_at TEXT NOT NULL,
    notes TEXT,
    active INTEGER DEFAULT 1,
    min_confidence INTEGER DEFAULT 60,
    catalyst_types TEXT,
    total_signals INTEGER DEFAULT 0,
    last_signal_at TEXT
)
"""

WATCHLIST_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_watchlist_active ON watchlist(active)",
    "CREATE INDEX IF NOT EXISTS idx_watchlist_ticker ON watchlist(ticker)",
]


# Signal tickers junction table for efficient search
SIGNAL_TICKERS_TABLE = """
CREATE TABLE IF NOT EXISTS signal_tickers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id INTEGER NOT NULL,
    ticker TEXT NOT NULL,

    FOREIGN KEY (signal_id) REFERENCES signals(id) ON DELETE CASCADE
)
"""

SIGNAL_TICKERS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_signal_tickers_ticker ON signal_tickers(ticker)",
    "CREATE INDEX IF NOT EXISTS idx_signal_tickers_signal_id ON signal_tickers(signal_id)",
]


# Backtesting runs table
BACKTESTING_RUNS_TABLE = """
CREATE TABLE IF NOT EXISTS backtesting_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,

    -- Filters
    catalyst_types TEXT,
    min_confidence INTEGER,
    tickers TEXT,

    -- Results
    total_signals INTEGER,
    profitable_signals INTEGER,
    loss_signals INTEGER,
    neutral_signals INTEGER,
    avg_return_pct REAL,
    sharpe_ratio REAL,
    max_drawdown_pct REAL,
    win_rate REAL,

    -- Metadata
    created_at TEXT NOT NULL,
    completed_at TEXT,
    status TEXT DEFAULT 'running'
)
"""

BACKTESTING_RUNS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_backtesting_runs_created_at ON backtesting_runs(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_backtesting_runs_status ON backtesting_runs(status)",
]


# Backtesting results table
BACKTESTING_RESULTS_TABLE = """
CREATE TABLE IF NOT EXISTS backtesting_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    signal_id INTEGER NOT NULL,

    -- Price data
    ticker TEXT NOT NULL,
    entry_price REAL,
    exit_price REAL,
    return_pct REAL,
    holding_period_minutes INTEGER,

    -- Verdict
    result TEXT,

    FOREIGN KEY (run_id) REFERENCES backtesting_runs(id) ON DELETE CASCADE,
    FOREIGN KEY (signal_id) REFERENCES signals(id) ON DELETE CASCADE
)
"""

BACKTESTING_RESULTS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_backtesting_results_run_id ON backtesting_results(run_id)",
    "CREATE INDEX IF NOT EXISTS idx_backtesting_results_signal_id ON backtesting_results(signal_id)",
]


# Processing stats table
PROCESSING_STATS_TABLE = """
CREATE TABLE IF NOT EXISTS processing_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT UNIQUE NOT NULL,

    total_processed INTEGER DEFAULT 0,
    signals_generated INTEGER DEFAULT 0,
    false_positives_filtered INTEGER DEFAULT 0,
    dilution_filtered INTEGER DEFAULT 0,
    delisting_filtered INTEGER DEFAULT 0,

    -- By catalyst type (JSON)
    by_catalyst_type TEXT,

    -- Performance
    avg_processing_time_ms REAL,
    errors_count INTEGER DEFAULT 0
)
"""

PROCESSING_STATS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_processing_stats_date ON processing_stats(date DESC)",
]


# News cache table
NEWS_CACHE_TABLE = """
CREATE TABLE IF NOT EXISTS news_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    news_hash TEXT UNIQUE NOT NULL,
    benzinga_id TEXT,
    headline TEXT NOT NULL,
    body_snippet TEXT,
    url TEXT,
    tickers TEXT,
    channels TEXT,
    created_at TEXT,
    processed_at TEXT NOT NULL,
    signal_generated INTEGER DEFAULT 0,
    source TEXT DEFAULT 'benzinga'
)
"""

NEWS_CACHE_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_news_cache_hash ON news_cache(news_hash)",
    "CREATE INDEX IF NOT EXISTS idx_news_cache_processed_at ON news_cache(processed_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_news_cache_tickers ON news_cache(tickers)",
    "CREATE INDEX IF NOT EXISTS idx_news_cache_created_at ON news_cache(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_news_cache_signal ON news_cache(signal_generated)",
]


# ==========================================
# NEW TABLES FOR INTELLIGENCE LAYER
# ==========================================

# Market Context Cache - stores market cap, liquidity, sector info
MARKET_CONTEXT_TABLE = """
CREATE TABLE IF NOT EXISTS market_context (
    ticker TEXT PRIMARY KEY,
    market_cap_millions REAL,
    avg_volume_30d INTEGER,
    liquidity_score INTEGER,
    sector TEXT,
    industry TEXT,
    updated_at TEXT NOT NULL
)
"""

MARKET_CONTEXT_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_market_context_sector ON market_context(sector)",
    "CREATE INDEX IF NOT EXISTS idx_market_context_liquidity ON market_context(liquidity_score)",
    "CREATE INDEX IF NOT EXISTS idx_market_context_updated ON market_context(updated_at DESC)",
]


# Signal Clusters - groups related signals for combined analysis
SIGNAL_CLUSTERS_TABLE = """
CREATE TABLE IF NOT EXISTS signal_clusters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cluster_hash TEXT UNIQUE NOT NULL,
    ticker TEXT NOT NULL,
    signal_count INTEGER DEFAULT 1,
    combined_confidence INTEGER,
    max_individual_confidence INTEGER,
    confidence_boost INTEGER DEFAULT 0,
    first_signal_at TEXT NOT NULL,
    last_signal_at TEXT NOT NULL,
    catalyst_types TEXT,
    is_active INTEGER DEFAULT 1,
    closed_at TEXT
)
"""

SIGNAL_CLUSTERS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_signal_clusters_ticker ON signal_clusters(ticker)",
    "CREATE INDEX IF NOT EXISTS idx_signal_clusters_active ON signal_clusters(is_active)",
    "CREATE INDEX IF NOT EXISTS idx_signal_clusters_first_signal ON signal_clusters(first_signal_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_signal_clusters_hash ON signal_clusters(cluster_hash)",
]


# Confidence Calibration - tracks predicted vs actual win rates
CONFIDENCE_CALIBRATION_TABLE = """
CREATE TABLE IF NOT EXISTS confidence_calibration (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    catalyst_type TEXT NOT NULL,
    confidence_bucket TEXT NOT NULL,
    total_signals INTEGER DEFAULT 0,
    winning_signals INTEGER DEFAULT 0,
    total_return_pct REAL DEFAULT 0.0,
    actual_win_rate REAL,
    expected_win_rate REAL,
    calibration_error REAL,
    confidence_adjustment INTEGER DEFAULT 0,
    last_updated TEXT NOT NULL,

    UNIQUE(catalyst_type, confidence_bucket)
)
"""

CONFIDENCE_CALIBRATION_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_confidence_calibration_catalyst ON confidence_calibration(catalyst_type)",
    "CREATE INDEX IF NOT EXISTS idx_confidence_calibration_bucket ON confidence_calibration(confidence_bucket)",
    "CREATE INDEX IF NOT EXISTS idx_confidence_calibration_updated ON confidence_calibration(last_updated DESC)",
]


# Source Credibility - tracks reliability of news sources
SOURCE_CREDIBILITY_TABLE = """
CREATE TABLE IF NOT EXISTS source_credibility (
    source_name TEXT PRIMARY KEY,
    tier TEXT NOT NULL,
    credibility_score INTEGER NOT NULL,
    confidence_adjustment INTEGER DEFAULT 0,
    total_signals INTEGER DEFAULT 0,
    winning_signals INTEGER DEFAULT 0,
    avg_signal_performance REAL,
    total_return_pct REAL DEFAULT 0.0,
    last_updated TEXT NOT NULL
)
"""

SOURCE_CREDIBILITY_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_source_credibility_tier ON source_credibility(tier)",
    "CREATE INDEX IF NOT EXISTS idx_source_credibility_score ON source_credibility(credibility_score DESC)",
]


# Notification Log - tracks delivery of signals
NOTIFICATION_LOG_TABLE = """
CREATE TABLE IF NOT EXISTS notification_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id INTEGER NOT NULL,
    delivery_strategy TEXT NOT NULL,
    delivery_priority TEXT NOT NULL,
    batch_id TEXT,
    queued_at TEXT NOT NULL,
    scheduled_for TEXT,
    sent_at TEXT,
    suppressed INTEGER DEFAULT 0,
    suppression_reason TEXT,

    FOREIGN KEY (signal_id) REFERENCES signals(id) ON DELETE CASCADE
)
"""

NOTIFICATION_LOG_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_notification_log_signal ON notification_log(signal_id)",
    "CREATE INDEX IF NOT EXISTS idx_notification_log_batch ON notification_log(batch_id)",
    "CREATE INDEX IF NOT EXISTS idx_notification_log_queued ON notification_log(queued_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_notification_log_sent ON notification_log(sent_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_notification_log_suppressed ON notification_log(suppressed)",
]


# Pattern Performance - tracks detection pattern effectiveness
PATTERN_PERFORMANCE_TABLE = """
CREATE TABLE IF NOT EXISTS pattern_performance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern_name TEXT NOT NULL,
    catalyst_type TEXT NOT NULL,
    total_matches INTEGER DEFAULT 0,
    true_positives INTEGER DEFAULT 0,
    false_positives INTEGER DEFAULT 0,
    precision REAL,
    win_rate REAL,
    avg_return_pct REAL,
    total_return_pct REAL DEFAULT 0.0,
    last_match_at TEXT,
    last_updated TEXT NOT NULL,
    is_underperforming INTEGER DEFAULT 0,

    UNIQUE(pattern_name, catalyst_type)
)
"""

PATTERN_PERFORMANCE_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_pattern_performance_catalyst ON pattern_performance(catalyst_type)",
    "CREATE INDEX IF NOT EXISTS idx_pattern_performance_precision ON pattern_performance(precision DESC)",
    "CREATE INDEX IF NOT EXISTS idx_pattern_performance_underperforming ON pattern_performance(is_underperforming)",
]


# Deduplication Log - tracks duplicate detection
DEDUPLICATION_LOG_TABLE = """
CREATE TABLE IF NOT EXISTS deduplication_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_signal_id INTEGER,
    duplicate_hash TEXT NOT NULL,
    duplicate_headline TEXT NOT NULL,
    match_type TEXT NOT NULL,
    similarity_score REAL,
    detected_at TEXT NOT NULL,

    FOREIGN KEY (original_signal_id) REFERENCES signals(id) ON DELETE SET NULL
)
"""

DEDUPLICATION_LOG_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_deduplication_log_hash ON deduplication_log(duplicate_hash)",
    "CREATE INDEX IF NOT EXISTS idx_deduplication_log_detected ON deduplication_log(detected_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_deduplication_log_type ON deduplication_log(match_type)",
]


# All tables in creation order
ALL_TABLES = [
    SIGNALS_TABLE,
    WATCHLIST_TABLE,
    SIGNAL_TICKERS_TABLE,
    BACKTESTING_RUNS_TABLE,
    BACKTESTING_RESULTS_TABLE,
    PROCESSING_STATS_TABLE,
    NEWS_CACHE_TABLE,
    # New intelligence layer tables
    MARKET_CONTEXT_TABLE,
    SIGNAL_CLUSTERS_TABLE,
    CONFIDENCE_CALIBRATION_TABLE,
    SOURCE_CREDIBILITY_TABLE,
    NOTIFICATION_LOG_TABLE,
    PATTERN_PERFORMANCE_TABLE,
    DEDUPLICATION_LOG_TABLE,
]

# All indexes
ALL_INDEXES = (
    SIGNALS_INDEXES +
    WATCHLIST_INDEXES +
    SIGNAL_TICKERS_INDEXES +
    BACKTESTING_RUNS_INDEXES +
    BACKTESTING_RESULTS_INDEXES +
    PROCESSING_STATS_INDEXES +
    NEWS_CACHE_INDEXES +
    # New intelligence layer indexes
    MARKET_CONTEXT_INDEXES +
    SIGNAL_CLUSTERS_INDEXES +
    CONFIDENCE_CALIBRATION_INDEXES +
    SOURCE_CREDIBILITY_INDEXES +
    NOTIFICATION_LOG_INDEXES +
    PATTERN_PERFORMANCE_INDEXES +
    DEDUPLICATION_LOG_INDEXES
)


def get_all_schema_sql() -> str:
    """Get complete schema SQL for database initialization"""
    sql_parts = []

    # Add tables
    for table in ALL_TABLES:
        sql_parts.append(table.strip())

    # Add indexes
    for index in ALL_INDEXES:
        sql_parts.append(index.strip())

    return ";\n\n".join(sql_parts) + ";"


# ==========================================
# MIGRATION SQL FOR EXISTING DATABASES
# ==========================================

# Migration for signals table - adds new columns
SIGNALS_MIGRATION_V2 = [
    # Signal direction (bullish/bearish)
    "ALTER TABLE signals ADD COLUMN signal_direction TEXT DEFAULT 'bullish'",
    # Source quality tracking
    "ALTER TABLE signals ADD COLUMN source_credibility INTEGER",
    "ALTER TABLE signals ADD COLUMN source_tier TEXT",
    # Market context
    "ALTER TABLE signals ADD COLUMN market_cap_millions REAL",
    "ALTER TABLE signals ADD COLUMN relative_impact_score INTEGER",
    # Clustering
    "ALTER TABLE signals ADD COLUMN cluster_id INTEGER",
    # Time decay
    "ALTER TABLE signals ADD COLUMN time_decay_adjustment INTEGER DEFAULT 0",
    # Calibration
    "ALTER TABLE signals ADD COLUMN calibrated_confidence INTEGER",
    "ALTER TABLE signals ADD COLUMN calibration_adjustment INTEGER DEFAULT 0",
]

# New indexes for signals table
SIGNALS_NEW_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_signals_direction ON signals(signal_direction)",
    "CREATE INDEX IF NOT EXISTS idx_signals_cluster ON signals(cluster_id)",
    "CREATE INDEX IF NOT EXISTS idx_signals_source_tier ON signals(source_tier)",
]


def get_migration_sql() -> list:
    """
    Get migration SQL statements for upgrading existing databases.

    Returns list of SQL statements that should be executed with
    'IF NOT EXISTS' or wrapped in try/except for safety.
    """
    migrations = []

    # Add new columns to signals table
    migrations.extend(SIGNALS_MIGRATION_V2)

    # Add new indexes to signals table
    migrations.extend(SIGNALS_NEW_INDEXES)

    # Create new tables (IF NOT EXISTS handles existing)
    new_tables = [
        MARKET_CONTEXT_TABLE,
        SIGNAL_CLUSTERS_TABLE,
        CONFIDENCE_CALIBRATION_TABLE,
        SOURCE_CREDIBILITY_TABLE,
        NOTIFICATION_LOG_TABLE,
        PATTERN_PERFORMANCE_TABLE,
        DEDUPLICATION_LOG_TABLE,
    ]

    for table in new_tables:
        migrations.append(table.strip())

    # Add new indexes
    new_indexes = (
        MARKET_CONTEXT_INDEXES +
        SIGNAL_CLUSTERS_INDEXES +
        CONFIDENCE_CALIBRATION_INDEXES +
        SOURCE_CREDIBILITY_INDEXES +
        NOTIFICATION_LOG_INDEXES +
        PATTERN_PERFORMANCE_INDEXES +
        DEDUPLICATION_LOG_INDEXES
    )

    migrations.extend(new_indexes)

    return migrations


def run_migrations(conn) -> dict:
    """
    Run database migrations safely.

    Args:
        conn: SQLite connection object

    Returns:
        Dict with migration results
    """
    results = {
        'successful': 0,
        'skipped': 0,
        'failed': 0,
        'errors': []
    }

    cursor = conn.cursor()

    for sql in get_migration_sql():
        try:
            cursor.execute(sql)
            results['successful'] += 1
        except Exception as e:
            error_str = str(e).lower()
            # Column already exists or similar - skip
            if 'duplicate column' in error_str or 'already exists' in error_str:
                results['skipped'] += 1
            else:
                results['failed'] += 1
                results['errors'].append(f"{sql[:50]}...: {e}")

    conn.commit()
    return results
