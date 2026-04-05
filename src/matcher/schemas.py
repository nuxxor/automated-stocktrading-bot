"""
Data schemas for news-market matching.

Key insight: For earnings markets, exact structured matching beats embedding.
The EventKey allows deterministic matching without LLM or semantic search.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List
from enum import Enum


class Category(str, Enum):
    """Market/news categories we track (NO SPORTS)."""
    # Financial
    EARNINGS = "earnings"          # Company earnings beat/miss
    FED = "fed"                    # Federal Reserve decisions
    ECONOMY = "economy"            # GDP, inflation, unemployment

    # Politics
    ELECTION = "election"          # Elections, voting
    POLITICS = "politics"          # Political events, appointments
    GOVERNMENT = "government"      # Government actions, bills

    # Crypto
    CRYPTO_PRICE = "crypto_price"  # BTC/ETH price targets
    CRYPTO_EVENT = "crypto_event"  # ETF approvals, halvings

    # Healthcare
    FDA = "fda"                    # FDA approvals/rejections
    HEALTH = "health"             # Disease outbreaks, vaccines

    # Tech & Business
    TECH = "tech"                  # Product launches, acquisitions
    IPO = "ipo"                    # IPOs, direct listings
    LEGAL = "legal"               # Lawsuits, antitrust

    # Entertainment (non-sports)
    ENTERTAINMENT = "entertainment"  # Awards, movies, music
    CELEBRITY = "celebrity"          # Celebrity events

    # World
    WORLD = "world"               # International events
    CONFLICT = "conflict"         # Wars, treaties

    # Catch-all
    OTHER = "other"


class Metric(str, Enum):
    """What metric the earnings question is about."""
    OVERALL = "overall"      # General "beat/miss earnings"
    EPS = "eps"              # Earnings per share
    REVENUE = "revenue"      # Revenue/sales
    GUIDANCE = "guidance"    # Forward guidance


class Predicate(str, Enum):
    """What the question/news is asserting (what YES means or what happened)."""
    # Earnings
    BEAT = "beat"            # Exceeded expectations
    MISS = "miss"            # Below expectations
    MEET = "meet"            # Met expectations exactly

    # Price/Number thresholds
    ABOVE = "above"          # Above specific number/price
    BELOW = "below"          # Below specific number/price
    REACH = "reach"          # Will reach target
    NOT_REACH = "not_reach"  # Won't reach target

    # FDA/Approval
    APPROVE = "approve"      # FDA/regulatory approval
    REJECT = "reject"        # FDA/regulatory rejection

    # Elections/Politics
    WIN = "win"              # Will win election/vote
    LOSE = "lose"            # Will lose
    PASS = "pass"            # Bill/measure will pass
    FAIL = "fail"            # Bill/measure will fail
    YES_OUTCOME = "yes"      # Generic yes outcome
    NO_OUTCOME = "no"        # Generic no outcome

    # Fed/Economics
    RAISE = "raise"          # Rate hike
    CUT = "cut"              # Rate cut
    HOLD = "hold"            # No change
    INCREASE = "increase"    # Increase (generic)
    DECREASE = "decrease"    # Decrease (generic)

    # Events
    HAPPEN = "happen"        # Event will occur
    NOT_HAPPEN = "not_happen"  # Event won't occur
    BEFORE = "before"        # Before deadline
    AFTER = "after"          # After deadline

    # Crypto
    MOON = "moon"            # Price go up significantly
    CRASH = "crash"          # Price crash

    # Legal/Business
    GUILTY = "guilty"        # Found guilty
    NOT_GUILTY = "not_guilty"  # Acquitted
    SETTLE = "settle"        # Case settled
    ACQUIRE = "acquire"      # M&A happens
    CANCEL = "cancel"        # Deal cancelled


@dataclass
class EventKey:
    """
    Structured representation of a market question or news headline.

    This is the core matching primitive. Two EventKeys match if their
    structured fields align, allowing deterministic matching without
    semantic search for templated markets like earnings.

    Example market: "Will NVIDIA beat Q4 2024 earnings?"
    → EventKey(
        category=EARNINGS,
        tickers=["NVDA"],
        period_quarter=4,
        period_year=2024,
        metric=OVERALL,
        predicate=BEAT  # for news: what happened
        yes_means=BEAT  # for market: what YES represents
    )
    """
    # Category
    category: Category

    # Company/asset identifiers
    tickers: List[str] = field(default_factory=list)
    company_names: List[str] = field(default_factory=list)

    # Time period (for earnings)
    period_quarter: Optional[int] = None   # 1-4
    period_year: Optional[int] = None      # 2024, 2025
    is_fiscal: bool = False                # FY vs calendar year

    # Event semantics
    metric: Metric = Metric.OVERALL
    predicate: Optional[Predicate] = None  # For news: what happened

    # Market-specific: what does YES mean?
    # CRITICAL for direction calculation
    yes_means: Optional[Predicate] = None

    # Numeric threshold (for "above $X" type questions)
    threshold_value: Optional[float] = None

    # Confidence in parsing (0-1)
    parse_confidence: float = 1.0

    def matches(self, other: "EventKey") -> bool:
        """
        Check if two EventKeys match.
        Used to find market for a news event.
        """
        # Category must match
        if self.category != other.category:
            return False

        # At least one ticker must overlap
        if not set(self.tickers) & set(other.tickers):
            # Try company names
            if not set(self.company_names) & set(other.company_names):
                return False

        # Quarter/year must match (if both have them)
        if self.period_quarter and other.period_quarter:
            if self.period_quarter != other.period_quarter:
                return False

        if self.period_year and other.period_year:
            if self.period_year != other.period_year:
                return False

        # Metric should match (or one is OVERALL)
        if self.metric != Metric.OVERALL and other.metric != Metric.OVERALL:
            if self.metric != other.metric:
                return False

        return True

    def get_match_score(self, other: "EventKey") -> float:
        """
        Calculate match score (0-1) between two EventKeys.
        Higher = better match.
        """
        if not self.matches(other):
            return 0.0

        score = 0.5  # Base score for category match

        # Ticker exact match
        if set(self.tickers) & set(other.tickers):
            score += 0.2

        # Quarter match
        if self.period_quarter == other.period_quarter:
            score += 0.15

        # Year match
        if self.period_year == other.period_year:
            score += 0.1

        # Metric match
        if self.metric == other.metric:
            score += 0.05

        return min(score, 1.0)


@dataclass
class MarketIndex:
    """
    Indexed Polymarket market with parsed EventKey.

    Stored in SQLite for fast querying.
    Updated periodically from Gamma API.
    """
    # Polymarket identifiers
    market_id: str                          # condition_id
    clob_token_id_yes: str                  # For trading YES
    clob_token_id_no: str                   # For trading NO

    # Raw data
    question: str
    slug: str
    description: Optional[str] = None

    # Parsed EventKey
    event_key: Optional[EventKey] = None

    # Metadata from Gamma (updated periodically)
    liquidity: float = 0.0
    volume_24h: float = 0.0
    volume_total: float = 0.0
    resolution_date: Optional[datetime] = None
    active: bool = True
    closed: bool = False

    # Current prices (updated more frequently or on-demand)
    yes_price: Optional[float] = None
    no_price: Optional[float] = None

    # Embedding for fallback semantic search
    embedding: Optional[List[float]] = None

    # Indexing metadata
    indexed_at: Optional[datetime] = None
    parse_success: bool = False


@dataclass
class LivePriceInfo:
    """Real-time price/orderbook info from CLOB."""
    token_id: str
    best_bid: float
    best_ask: float
    spread: float
    mid_price: float
    depth_at_1pct: float = 0.0    # How much $ within 1% of mid
    last_trade_price: Optional[float] = None
    last_trade_time: Optional[datetime] = None

    @property
    def is_tradeable(self) -> bool:
        """Check if spread is acceptable for trading."""
        return self.spread <= 0.05  # 5% max spread

    @property
    def is_priced_in(self) -> bool:
        """Check if outcome already priced in."""
        return self.best_ask > 0.95 or self.best_bid < 0.05


@dataclass
class MatchResult:
    """Result of matching a news item to markets."""
    # Input
    news_headline: str
    news_event_key: Optional[EventKey]

    # Matching
    candidates: List[MarketIndex] = field(default_factory=list)
    best_match: Optional[MarketIndex] = None
    match_score: float = 0.0
    match_type: str = "none"  # "exact", "semantic", "none"

    # Why we might skip
    skip_reason: Optional[str] = None

    @property
    def candidate_count(self) -> int:
        return len(self.candidates)

    @property
    def is_confident(self) -> bool:
        """High confidence = single exact match."""
        return (
            self.match_type == "exact" and
            self.candidate_count == 1 and
            self.match_score >= 0.8
        )


@dataclass
class TradeDecision:
    """Final trade decision after matching and price checks."""
    # Market info
    market_id: str
    market_question: str
    token_id: str            # Which token to trade (YES or NO)

    # Direction
    direction: str           # "YES" or "NO"

    # Price info
    entry_price: float       # Expected entry price
    spread: float

    # Sizing
    amount_usd: float        # How much to trade
    shares: float            # Number of shares

    # Confidence
    confidence: float        # 0-1, based on match quality

    # Metadata
    news_headline: str
    news_event: str          # "beat" or "miss"
    market_yes_means: str    # What YES represents

    # Timestamp
    created_at: datetime = field(default_factory=datetime.now)

    def explain(self) -> str:
        """Human-readable explanation of the trade."""
        return (
            f"News: '{self.news_headline}'\n"
            f"Event: {self.news_event}\n"
            f"Market: '{self.market_question}'\n"
            f"YES means: {self.market_yes_means}\n"
            f"→ Direction: BUY {self.direction}\n"
            f"→ Entry: ${self.entry_price:.3f}, Spread: {self.spread:.1%}\n"
            f"→ Amount: ${self.amount_usd:.2f} ({self.shares:.2f} shares)\n"
            f"→ Confidence: {self.confidence:.0%}"
        )


# Company name to ticker mapping (expandable)
COMPANY_TICKER_MAP = {
    # Tech
    "apple": "AAPL",
    "microsoft": "MSFT",
    "google": "GOOGL",
    "alphabet": "GOOGL",
    "amazon": "AMZN",
    "meta": "META",
    "facebook": "META",
    "nvidia": "NVDA",
    "tesla": "TSLA",
    "netflix": "NFLX",
    "amd": "AMD",
    "intel": "INTC",
    "salesforce": "CRM",
    "adobe": "ADBE",
    "oracle": "ORCL",
    "cisco": "CSCO",
    "ibm": "IBM",
    "qualcomm": "QCOM",
    "broadcom": "AVGO",

    # Finance
    "jpmorgan": "JPM",
    "jp morgan": "JPM",
    "bank of america": "BAC",
    "wells fargo": "WFC",
    "goldman sachs": "GS",
    "morgan stanley": "MS",
    "citigroup": "C",
    "visa": "V",
    "mastercard": "MA",
    "paypal": "PYPL",

    # Healthcare/Pharma
    "pfizer": "PFE",
    "moderna": "MRNA",
    "johnson & johnson": "JNJ",
    "j&j": "JNJ",
    "unitedhealth": "UNH",
    "eli lilly": "LLY",
    "abbvie": "ABBV",
    "merck": "MRK",
    "bristol-myers": "BMY",
    "amgen": "AMGN",

    # Retail/Consumer
    "walmart": "WMT",
    "costco": "COST",
    "home depot": "HD",
    "target": "TGT",
    "nike": "NKE",
    "starbucks": "SBUX",
    "mcdonald's": "MCD",
    "coca-cola": "KO",
    "pepsi": "PEP",
    "pepsico": "PEP",
    "disney": "DIS",

    # Industrial/Energy
    "exxon": "XOM",
    "exxonmobil": "XOM",
    "chevron": "CVX",
    "boeing": "BA",
    "caterpillar": "CAT",
    "3m": "MMM",
    "general electric": "GE",
    "honeywell": "HON",
    "lockheed martin": "LMT",
    "ups": "UPS",
    "fedex": "FDX",
}

# Reverse mapping
TICKER_COMPANY_MAP = {v: k for k, v in COMPANY_TICKER_MAP.items()}
