"""
Parse news headlines into structured EventKeys.

Handles ALL categories (except sports):
- Earnings: "NVIDIA beats Q4 earnings" → predicate=BEAT
- Politics: "Trump wins 2024 election" → predicate=WIN
- Crypto: "Bitcoin hits $100k" → predicate=REACH
- Fed: "Fed cuts rates by 25bps" → predicate=CUT
- FDA: "FDA approves Pfizer vaccine" → predicate=APPROVE
- And more...

Key insight: News tells us WHAT HAPPENED (predicate).
Market tells us WHAT YES MEANS (yes_means).
Comparing these determines trade direction.
"""

import re
from typing import Optional, List, Tuple
from datetime import datetime
from .schemas import (
    EventKey, Category, Metric, Predicate,
    COMPANY_TICKER_MAP, TICKER_COMPANY_MAP
)


# =============================================================================
# EARNINGS NEWS PATTERNS
# =============================================================================

EARNINGS_NEWS_PATTERNS = [
    # "NVIDIA beats Q4 2024 earnings"
    r"(?P<company>[\w\s&'.]+?)\s+(?P<predicate>beats?|exceeds?|tops?|surpass(?:es)?)\s+"
    r"(?:Q(?P<quarter>[1-4])|(?P<quarter_word>first|second|third|fourth)[- ]?quarter)?\s*"
    r"(?P<year>\d{4})?\s*(?:earnings|EPS|revenue|expectations?|estimates?)",

    # "Apple reports Q3 earnings beat/miss"
    r"(?P<company>[\w\s&'.]+?)\s+reports?\s+"
    r"(?:Q(?P<quarter>[1-4])|(?P<quarter_word>first|second|third|fourth)[- ]?quarter)?\s*"
    r"(?P<year>\d{4})?\s*earnings?\s+(?P<predicate>beat|miss)",

    # "Tesla reports EPS $0.85 vs $0.72 expected" (need to calculate)
    r"(?P<company>[\w\s&'.]+?)\s+(?:reports?|posts?)\s+"
    r"(?:Q(?P<quarter>[1-4]))?\s*(?P<year>\d{4})?\s*"
    r"(?:EPS|earnings)\s+\$?(?P<actual>[\d.]+)\s+vs\.?\s+\$?(?P<expected>[\d.]+)",

    # "Company Q4 earnings above expectations"
    r"(?P<company>[\w\s&'.]+?)\s+"
    r"(?:Q(?P<quarter>[1-4])|(?P<quarter_word>first|second|third|fourth)[- ]?quarter)\s*"
    r"(?P<year>\d{4})?\s*(?:earnings|EPS|revenue)\s+"
    r"(?P<predicate>above|below|beats?|miss(?:es)?)",

    # "NVDA beats Q4 earnings"
    r"\b(?P<ticker>[A-Z]{1,5})\b\s+(?P<predicate>beats?|miss(?:es)?|exceeds?|tops?)\s+"
    r"(?:Q(?P<quarter>[1-4])|(?P<quarter_word>first|second|third|fourth)[- ]?quarter)?\s*"
    r"(?P<year>\d{4})?\s*(?:earnings|EPS|revenue|expectations?)",

    # "Company misses/disappoints Q4 expectations"
    r"(?P<company>[\w\s&'.]+?)\s+(?P<predicate>miss(?:es)?|falls?\s+short|disappoints?)\s+"
    r"(?:Q(?P<quarter>[1-4])|(?P<quarter_word>first|second|third|fourth)[- ]?quarter)?\s*"
    r"(?P<year>\d{4})?\s*(?:earnings|EPS|revenue|expectations?|estimates?)",

    # "Company falls short of Q4 guidance"
    r"(?P<company>[\w\s&'.]+?)\s+(?P<predicate>falls?\s+short)\s+of\s+"
    r"(?:Q(?P<quarter>[1-4])|(?P<quarter_word>first|second|third|fourth)[- ]?quarter)\s*"
    r"(?P<year>\d{4})?\s*(?:earnings|EPS|revenue|guidance|expectations?|estimates?)",
]


# =============================================================================
# POLITICS/ELECTION NEWS PATTERNS
# =============================================================================

POLITICS_NEWS_PATTERNS = [
    # "Trump wins 2024 presidential election"
    r"(?P<person>[\w\s]+?)\s+(?P<predicate>wins?|loses?|defeats?|elected)\s+"
    r"(?:the\s+)?(?P<year>\d{4})?\s*(?:presidential\s+)?(?P<election_type>election|primary|race)",

    # "Democrats win/lose control of Senate"
    r"(?P<party>democrats?|republicans?|gop)\s+(?P<predicate>wins?|loses?|keeps?|flips?|takes?)\s+"
    r"(?:control\s+of\s+)?(?:the\s+)?(?P<body>senate|house|congress)",

    # "Biden drops out / resigns"
    r"(?P<person>[\w\s]+?)\s+(?P<predicate>drops?\s+out|resigns?|withdraws?|suspends?\s+campaign)",

    # "Person nominated/confirmed as Position"
    r"(?P<person>[\w\s]+?)\s+(?P<predicate>nominated|confirmed|appointed|elected)\s+"
    r"(?:as|to\s+be)\s+(?P<position>[\w\s]+)",

    # "Person impeached/indicted"
    r"(?P<person>[\w\s]+?)\s+(?P<predicate>impeached|indicted|convicted|acquitted)",

    # "Bill passes/fails in Congress"
    r"(?P<bill>[\w\s]+?)\s+(?:bill\s+)?(?P<predicate>passes|fails|signed|vetoed)\s+"
    r"(?:in\s+)?(?P<body>senate|house|congress)?",
]


# =============================================================================
# CRYPTO NEWS PATTERNS
# =============================================================================

CRYPTO_NEWS_PATTERNS = [
    # "Bitcoin hits/reaches $100,000"
    r"(?P<crypto>bitcoin|btc|ethereum|eth|solana|sol|xrp|dogecoin|doge)\s+"
    r"(?P<predicate>hits?|reaches?|surpasses?|breaks?|tops?|crosses?)\s+"
    r"\$?(?P<price>[\d,]+(?:\.\d+)?)[k]?",

    # "BTC falls/crashes below $50k"
    r"(?P<crypto>bitcoin|btc|ethereum|eth|solana|sol)\s+"
    r"(?P<predicate>falls?|crashes?|drops?|plunges?)\s+"
    r"(?:below|to)?\s*\$?(?P<price>[\d,]+(?:\.\d+)?)[k]?",

    # "Bitcoin ETF approved/rejected"
    r"(?P<crypto>bitcoin|btc|ethereum|eth|spot)\s+"
    r"(?P<type>etf|futures)\s+(?P<predicate>approved|rejected|denied|launched)",

    # "SEC approves Bitcoin ETF"
    r"(?P<regulator>sec|cftc)\s+(?P<predicate>approves?|rejects?|denies?)\s+"
    r"(?P<crypto>bitcoin|btc|ethereum|eth|spot)\s+(?P<type>etf|futures)?",

    # "Bitcoin halving completed"
    r"(?P<crypto>bitcoin|btc)\s+(?P<event>halving)\s+"
    r"(?P<predicate>completed|occurs?|happens?)",
]


# =============================================================================
# FED/ECONOMICS NEWS PATTERNS
# =============================================================================

FED_NEWS_PATTERNS = [
    # "Fed raises/cuts rates by 25bps"
    r"(?:the\s+)?(?P<entity>fed|federal\s+reserve|fomc)\s+"
    r"(?P<predicate>raises?|cuts?|lowers?|hikes?|holds?|pauses?|increases?|decreases?)\s+"
    r"(?:interest\s+)?rates?\s*(?:by\s+(?P<bps>\d+)\s*(?:bps|basis\s+points)?)?",

    # "Interest rates raised/cut to X%"
    r"(?:interest\s+)?rates?\s+(?P<predicate>raised|cut|lowered|hiked|held)\s+"
    r"(?:to\s+)?(?P<rate>[\d.]+)%?",

    # "Fed announces rate cut/hike"
    r"(?:the\s+)?fed\s+announces?\s+"
    r"(?:(?P<bps>\d+)\s*(?:bps|basis\s+point)?\s+)?(?P<predicate>rate\s+cut|rate\s+hike|rate\s+hold)",
]

ECONOMY_NEWS_PATTERNS = [
    # "Inflation falls/rises to X%"
    r"(?P<metric>inflation|cpi|pce)\s+"
    r"(?P<predicate>falls?|rises?|drops?|increases?|decreases?)\s+"
    r"(?:to\s+)?(?P<value>[\d.]+)%?",

    # "Unemployment rises/falls to X%"
    r"(?P<metric>unemployment|jobless\s+rate)\s+"
    r"(?P<predicate>rises?|falls?|drops?|increases?|decreases?)\s+"
    r"(?:to\s+)?(?P<value>[\d.]+)%?",

    # "GDP grows/contracts by X%"
    r"(?P<metric>gdp)\s+(?P<predicate>grows?|contracts?|expands?|shrinks?)\s+"
    r"(?:by\s+)?(?P<value>[\d.]+)%?",

    # "US enters recession"
    r"(?P<country>us|usa|united\s+states)\s+(?:officially\s+)?(?P<predicate>enters?|in)\s+(?P<event>recession)",
]


# =============================================================================
# FDA/HEALTH NEWS PATTERNS
# =============================================================================

FDA_NEWS_PATTERNS = [
    # "FDA approves Pfizer vaccine"
    r"fda\s+(?P<predicate>approves?|rejects?|authorizes?|clears?|denies?)\s+"
    r"(?P<company>[\w\s&'.]+?)(?:'s)?\s+(?P<drug>[\w\s-]+)",

    # "Pfizer receives FDA approval"
    r"(?P<company>[\w\s&'.]+?)\s+(?:receives?|gets?|wins?|granted)\s+"
    r"fda\s+(?P<predicate>approval|authorization|clearance|rejection)",

    # "Drug approved for treatment"
    r"(?P<drug>[\w\s-]+?)\s+(?P<predicate>approved|rejected|authorized)\s+"
    r"(?:by\s+fda\s+)?for\s+(?P<condition>[\w\s]+)",
]


# =============================================================================
# TECH/BUSINESS NEWS PATTERNS
# =============================================================================

TECH_NEWS_PATTERNS = [
    # "Apple announces/releases iPhone 16"
    r"(?P<company>[\w\s&'.]+?)\s+(?P<predicate>announces?|releases?|launches?|unveils?)\s+"
    r"(?P<product>[\w\s\d]+)",

    # "Microsoft acquires Activision"
    r"(?P<acquirer>[\w\s&'.]+?)\s+(?P<predicate>acquires?|buys?|purchases?|merges?\s+with)\s+"
    r"(?P<target>[\w\s&'.]+)",

    # "Acquisition deal completed/cancelled"
    r"(?P<deal>[\w\s&'.-]+?)\s+(?:acquisition|merger|deal)\s+"
    r"(?P<predicate>completed|finalized|closed|cancelled|blocked|terminated)",

    # "Company files for IPO"
    r"(?P<company>[\w\s&'.]+?)\s+(?P<predicate>files?\s+for\s+ipo|goes?\s+public|ipos?)",

    # "Company goes public / IPO successful"
    r"(?P<company>[\w\s&'.]+?)\s+(?P<predicate>ipo|goes?\s+public)\s*"
    r"(?:at\s+\$(?P<price>[\d.]+))?",
]

LEGAL_NEWS_PATTERNS = [
    # "Person found guilty/not guilty"
    r"(?P<person>[\w\s]+?)\s+(?:found\s+)?(?P<predicate>guilty|not\s+guilty|convicted|acquitted)",

    # "Jury convicts/acquits Person"
    r"(?:jury\s+)?(?P<predicate>convicts?|acquits?)\s+(?P<person>[\w\s]+)",

    # "Company settles lawsuit"
    r"(?P<company>[\w\s&'.]+?)\s+(?P<predicate>settles?|wins?|loses?)\s+"
    r"(?P<case_type>lawsuit|antitrust\s+case|case)",

    # "Court rules against/for Company"
    r"court\s+rules?\s+(?P<predicate>against|for|in\s+favor\s+of)\s+"
    r"(?P<company>[\w\s&'.]+)",
]


# =============================================================================
# WORLD EVENTS NEWS PATTERNS
# =============================================================================

WORLD_NEWS_PATTERNS = [
    # "Country invades/attacks Country"
    r"(?P<actor>[\w\s]+?)\s+(?P<predicate>invades?|attacks?|strikes?|bombs?)\s+"
    r"(?P<target>[\w\s]+)",

    # "Ceasefire announced/begins"
    r"(?P<predicate>ceasefire|peace\s+deal|treaty)\s+"
    r"(?:announced|signed|begins?|reached)\s*"
    r"(?:in|between)?\s*(?P<conflict>[\w\s]+)?",

    # "Person captured/arrested/killed"
    r"(?P<person>[\w\s]+?)\s+(?P<predicate>captured|arrested|killed|extradited|dies?|dead)",

    # "Person in custody / surrenders"
    r"(?P<person>[\w\s]+?)\s+(?P<predicate>in\s+custody|surrenders?|turned\s+over)",
]


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

QUARTER_WORDS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4,
    "q1": 1, "q2": 2, "q3": 3, "q4": 4,
}

# Map news predicates to standardized Predicate enum
NEWS_PREDICATE_MAP = {
    # Earnings
    "beat": Predicate.BEAT, "beats": Predicate.BEAT,
    "exceed": Predicate.BEAT, "exceeds": Predicate.BEAT, "exceeded": Predicate.BEAT,
    "top": Predicate.BEAT, "tops": Predicate.BEAT, "topped": Predicate.BEAT,
    "surpass": Predicate.BEAT, "surpasses": Predicate.BEAT,
    "above": Predicate.BEAT,
    "miss": Predicate.MISS, "misses": Predicate.MISS, "missed": Predicate.MISS,
    "below": Predicate.MISS,
    "falls short": Predicate.MISS, "fell short": Predicate.MISS,
    "disappoints": Predicate.MISS, "disappointed": Predicate.MISS,

    # Politics
    "win": Predicate.WIN, "wins": Predicate.WIN, "won": Predicate.WIN,
    "elected": Predicate.WIN, "defeats": Predicate.WIN,
    "lose": Predicate.LOSE, "loses": Predicate.LOSE, "lost": Predicate.LOSE,
    "keep": Predicate.WIN, "keeps": Predicate.WIN, "kept": Predicate.WIN,
    "flip": Predicate.WIN, "flips": Predicate.WIN, "take": Predicate.WIN, "takes": Predicate.WIN,
    "drops out": Predicate.HAPPEN, "drop out": Predicate.HAPPEN,
    "resign": Predicate.HAPPEN, "resigns": Predicate.HAPPEN, "resigned": Predicate.HAPPEN,
    "withdraw": Predicate.HAPPEN, "withdraws": Predicate.HAPPEN,
    "suspends campaign": Predicate.HAPPEN,
    "nominated": Predicate.HAPPEN, "confirmed": Predicate.HAPPEN,
    "appointed": Predicate.HAPPEN, "impeached": Predicate.HAPPEN,
    "indicted": Predicate.HAPPEN,
    "passes": Predicate.PASS, "pass": Predicate.PASS, "passed": Predicate.PASS,
    "fails": Predicate.FAIL, "fail": Predicate.FAIL, "failed": Predicate.FAIL,
    "signed": Predicate.PASS, "vetoed": Predicate.FAIL,

    # Crypto
    "hit": Predicate.REACH, "hits": Predicate.REACH,
    "reach": Predicate.REACH, "reaches": Predicate.REACH, "reached": Predicate.REACH,
    "break": Predicate.REACH, "breaks": Predicate.REACH,
    "cross": Predicate.REACH, "crosses": Predicate.REACH,
    "fall": Predicate.BELOW, "falls": Predicate.BELOW,
    "crash": Predicate.CRASH, "crashes": Predicate.CRASH,
    "drop": Predicate.BELOW, "drops": Predicate.BELOW,
    "plunge": Predicate.CRASH, "plunges": Predicate.CRASH,

    # Fed
    "raise": Predicate.RAISE, "raises": Predicate.RAISE, "raised": Predicate.RAISE,
    "hike": Predicate.RAISE, "hikes": Predicate.RAISE, "hiked": Predicate.RAISE,
    "increase": Predicate.INCREASE, "increases": Predicate.INCREASE, "increased": Predicate.INCREASE,
    "cut": Predicate.CUT, "cuts": Predicate.CUT,
    "lower": Predicate.CUT, "lowers": Predicate.CUT, "lowered": Predicate.CUT,
    "decrease": Predicate.DECREASE, "decreases": Predicate.DECREASE, "decreased": Predicate.DECREASE,
    "hold": Predicate.HOLD, "holds": Predicate.HOLD, "held": Predicate.HOLD,
    "pause": Predicate.HOLD, "pauses": Predicate.HOLD, "paused": Predicate.HOLD,
    "rate cut": Predicate.CUT, "rate hike": Predicate.RAISE, "rate hold": Predicate.HOLD,

    # Economy
    "grows": Predicate.INCREASE, "grow": Predicate.INCREASE, "grew": Predicate.INCREASE,
    "expand": Predicate.INCREASE, "expands": Predicate.INCREASE,
    "contract": Predicate.DECREASE, "contracts": Predicate.DECREASE,
    "shrink": Predicate.DECREASE, "shrinks": Predicate.DECREASE,
    "enters": Predicate.HAPPEN, "enter": Predicate.HAPPEN, "in": Predicate.HAPPEN,

    # FDA
    "approve": Predicate.APPROVE, "approves": Predicate.APPROVE, "approved": Predicate.APPROVE,
    "authorize": Predicate.APPROVE, "authorizes": Predicate.APPROVE, "authorized": Predicate.APPROVE,
    "clear": Predicate.APPROVE, "clears": Predicate.APPROVE, "cleared": Predicate.APPROVE,
    "reject": Predicate.REJECT, "rejects": Predicate.REJECT, "rejected": Predicate.REJECT,
    "deny": Predicate.REJECT, "denies": Predicate.REJECT, "denied": Predicate.REJECT,
    "approval": Predicate.APPROVE, "authorization": Predicate.APPROVE, "clearance": Predicate.APPROVE,
    "rejection": Predicate.REJECT,
    "granted": Predicate.APPROVE,

    # Tech/Business
    "announce": Predicate.HAPPEN, "announces": Predicate.HAPPEN, "announced": Predicate.HAPPEN,
    "release": Predicate.HAPPEN, "releases": Predicate.HAPPEN, "released": Predicate.HAPPEN,
    "launch": Predicate.HAPPEN, "launches": Predicate.HAPPEN, "launched": Predicate.HAPPEN,
    "unveil": Predicate.HAPPEN, "unveils": Predicate.HAPPEN, "unveiled": Predicate.HAPPEN,
    "acquire": Predicate.ACQUIRE, "acquires": Predicate.ACQUIRE, "acquired": Predicate.ACQUIRE,
    "buy": Predicate.ACQUIRE, "buys": Predicate.ACQUIRE, "bought": Predicate.ACQUIRE,
    "purchase": Predicate.ACQUIRE, "purchases": Predicate.ACQUIRE,
    "merge": Predicate.ACQUIRE, "merges": Predicate.ACQUIRE, "merged": Predicate.ACQUIRE,
    "files for ipo": Predicate.HAPPEN, "goes public": Predicate.HAPPEN, "ipo": Predicate.HAPPEN,
    "completed": Predicate.HAPPEN, "finalized": Predicate.HAPPEN, "closed": Predicate.HAPPEN,
    "cancelled": Predicate.CANCEL, "blocked": Predicate.CANCEL, "terminated": Predicate.CANCEL,

    # Legal
    "guilty": Predicate.GUILTY, "convicted": Predicate.GUILTY, "convicts": Predicate.GUILTY,
    "not guilty": Predicate.NOT_GUILTY, "acquitted": Predicate.NOT_GUILTY, "acquits": Predicate.NOT_GUILTY,
    "settle": Predicate.SETTLE, "settles": Predicate.SETTLE, "settled": Predicate.SETTLE,
    "against": Predicate.GUILTY, "for": Predicate.NOT_GUILTY, "in favor of": Predicate.NOT_GUILTY,

    # World
    "invade": Predicate.HAPPEN, "invades": Predicate.HAPPEN, "invaded": Predicate.HAPPEN,
    "attack": Predicate.HAPPEN, "attacks": Predicate.HAPPEN, "attacked": Predicate.HAPPEN,
    "strike": Predicate.HAPPEN, "strikes": Predicate.HAPPEN,
    "bomb": Predicate.HAPPEN, "bombs": Predicate.HAPPEN,
    "ceasefire": Predicate.HAPPEN, "peace deal": Predicate.HAPPEN, "treaty": Predicate.HAPPEN,
    "captured": Predicate.HAPPEN, "arrested": Predicate.HAPPEN,
    "killed": Predicate.HAPPEN, "dies": Predicate.HAPPEN, "dead": Predicate.HAPPEN,
    "extradited": Predicate.HAPPEN, "surrenders": Predicate.HAPPEN,
    "in custody": Predicate.HAPPEN, "turned over": Predicate.HAPPEN,
}

CRYPTO_MAP = {
    "bitcoin": "BTC", "btc": "BTC",
    "ethereum": "ETH", "eth": "ETH",
    "solana": "SOL", "sol": "SOL",
    "xrp": "XRP", "ripple": "XRP",
    "dogecoin": "DOGE", "doge": "DOGE",
    "cardano": "ADA", "ada": "ADA",
}


def normalize_company_name(name: str) -> str:
    """Normalize company name for matching."""
    return name.lower().strip().replace("'s", "").replace("'", "")


def extract_ticker_from_name(name: str) -> Optional[str]:
    """Try to get ticker from company name."""
    normalized = normalize_company_name(name)
    return COMPANY_TICKER_MAP.get(normalized)


def parse_quarter(match_dict: dict) -> Optional[int]:
    """Extract quarter number from regex match."""
    if match_dict.get("quarter"):
        return int(match_dict["quarter"])
    quarter_word = match_dict.get("quarter_word", "")
    if quarter_word:
        return QUARTER_WORDS.get(quarter_word.lower())
    return None


def infer_quarter_from_date(news_date: datetime) -> int:
    """Infer earnings quarter from news date."""
    month = news_date.month
    if month in [1, 2, 3]:
        return 4
    elif month in [4, 5, 6]:
        return 1
    elif month in [7, 8, 9]:
        return 2
    else:
        return 3


def infer_year_from_date(news_date: datetime, quarter: int) -> int:
    """Infer earnings year from news date."""
    year = news_date.year
    if quarter == 4 and news_date.month in [1, 2, 3]:
        return year - 1
    return year


def parse_price(price_str: str) -> Optional[float]:
    """Parse price string like '100,000' or '100k' to float."""
    if not price_str:
        return None
    try:
        price_str = price_str.replace(",", "")
        if price_str.lower().endswith("k"):
            return float(price_str[:-1]) * 1000
        return float(price_str)
    except ValueError:
        return None


def extract_tickers_from_headline(headline: str) -> List[str]:
    """Extract stock tickers from headline."""
    tickers = []
    ticker_matches = re.findall(r'\b([A-Z]{1,5})\b', headline)
    exclude = ["Q1", "Q2", "Q3", "Q4", "EPS", "FDA", "CEO", "CFO", "IPO", "THE",
               "AND", "FOR", "NOT", "ALL", "NEW", "USD", "USA", "GDP", "ETF",
               "RSV", "HIV", "AI", "SEC", "FED", "BTC", "ETH", "SOL", "XRP"]
    for t in ticker_matches:
        if t not in exclude:
            if t in TICKER_COMPANY_MAP or len(t) <= 4:
                tickers.append(t)
    return list(set(tickers))


# =============================================================================
# CATEGORY-SPECIFIC NEWS PARSERS
# =============================================================================

def parse_earnings_news(headline: str, news_date: Optional[datetime] = None) -> Optional[EventKey]:
    """Parse an earnings news headline."""
    for pattern in EARNINGS_NEWS_PATTERNS:
        match = re.search(pattern, headline, re.IGNORECASE)
        if match:
            d = match.groupdict()

            tickers = []
            companies = []

            if d.get("ticker"):
                tickers.append(d["ticker"].upper())
            if d.get("company"):
                company = d["company"].strip()
                companies.append(company)
                ticker = extract_ticker_from_name(company)
                if ticker:
                    tickers.append(ticker)

            if not tickers:
                tickers = extract_tickers_from_headline(headline)

            # Determine predicate
            predicate = None
            if d.get("actual") and d.get("expected"):
                try:
                    actual = float(d["actual"])
                    expected = float(d["expected"])
                    if actual > expected * 1.001:
                        predicate = Predicate.BEAT
                    elif actual < expected * 0.999:
                        predicate = Predicate.MISS
                    else:
                        predicate = Predicate.MEET
                except ValueError:
                    pass

            if not predicate and d.get("predicate"):
                predicate_str = d["predicate"].lower()
                predicate = NEWS_PREDICATE_MAP.get(predicate_str)

            if not predicate:
                continue

            quarter = parse_quarter(d)
            year = int(d["year"]) if d.get("year") else None

            if news_date:
                if not quarter:
                    quarter = infer_quarter_from_date(news_date)
                if not year:
                    year = infer_year_from_date(news_date, quarter)

            headline_lower = headline.lower()
            if "eps" in headline_lower:
                metric = Metric.EPS
            elif "revenue" in headline_lower:
                metric = Metric.REVENUE
            elif "guidance" in headline_lower:
                metric = Metric.GUIDANCE
            else:
                metric = Metric.OVERALL

            return EventKey(
                category=Category.EARNINGS,
                tickers=tickers,
                company_names=companies,
                period_quarter=quarter,
                period_year=year,
                metric=metric,
                predicate=predicate,
                parse_confidence=0.85 if (tickers and quarter and predicate) else 0.6,
            )

    return None


def parse_politics_news(headline: str) -> Optional[EventKey]:
    """Parse a politics/election news headline."""
    for pattern in POLITICS_NEWS_PATTERNS:
        match = re.search(pattern, headline, re.IGNORECASE)
        if match:
            d = match.groupdict()

            entity = d.get("person") or d.get("party") or d.get("bill") or ""
            entity = entity.strip()

            predicate_str = d.get("predicate", "").lower()
            predicate = NEWS_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            year = int(d["year"]) if d.get("year") else None

            category = Category.ELECTION if d.get("election_type") else Category.POLITICS

            return EventKey(
                category=category,
                company_names=[entity] if entity else [],
                period_year=year,
                predicate=predicate,
                parse_confidence=0.8,
            )

    return None


def parse_crypto_news(headline: str) -> Optional[EventKey]:
    """Parse a crypto news headline."""
    for pattern in CRYPTO_NEWS_PATTERNS:
        match = re.search(pattern, headline, re.IGNORECASE)
        if match:
            d = match.groupdict()

            crypto = d.get("crypto", "").lower()
            symbol = CRYPTO_MAP.get(crypto, crypto.upper())

            predicate_str = d.get("predicate", "").lower()
            predicate = NEWS_PREDICATE_MAP.get(predicate_str, Predicate.REACH)

            price = parse_price(d.get("price", ""))

            type_str = d.get("type", "").lower()
            if type_str in ["etf", "futures"]:
                category = Category.CRYPTO_EVENT
            else:
                category = Category.CRYPTO_PRICE

            return EventKey(
                category=category,
                tickers=[symbol],
                predicate=predicate,
                threshold_value=price,
                parse_confidence=0.85,
            )

    return None


def parse_fed_news(headline: str) -> Optional[EventKey]:
    """Parse a Fed/rates news headline."""
    for pattern in FED_NEWS_PATTERNS:
        match = re.search(pattern, headline, re.IGNORECASE)
        if match:
            d = match.groupdict()

            predicate_str = d.get("predicate", "").lower()
            predicate = NEWS_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            bps = int(d["bps"]) if d.get("bps") else None

            return EventKey(
                category=Category.FED,
                predicate=predicate,
                threshold_value=bps,
                parse_confidence=0.85,
            )

    return None


def parse_economy_news(headline: str) -> Optional[EventKey]:
    """Parse an economy news headline."""
    for pattern in ECONOMY_NEWS_PATTERNS:
        match = re.search(pattern, headline, re.IGNORECASE)
        if match:
            d = match.groupdict()

            predicate_str = d.get("predicate", "").lower()
            predicate = NEWS_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            value = None
            if d.get("value"):
                try:
                    value = float(d["value"])
                except ValueError:
                    pass

            return EventKey(
                category=Category.ECONOMY,
                predicate=predicate,
                threshold_value=value,
                parse_confidence=0.8,
            )

    return None


def parse_fda_news(headline: str) -> Optional[EventKey]:
    """Parse FDA news headline."""
    for pattern in FDA_NEWS_PATTERNS:
        match = re.search(pattern, headline, re.IGNORECASE)
        if match:
            d = match.groupdict()

            tickers = []
            companies = []

            if d.get("company"):
                company = d["company"].strip()
                companies.append(company)
                ticker = extract_ticker_from_name(company)
                if ticker:
                    tickers.append(ticker)

            predicate_str = d.get("predicate", "").lower()
            predicate = NEWS_PREDICATE_MAP.get(predicate_str, Predicate.APPROVE)

            return EventKey(
                category=Category.FDA,
                tickers=tickers,
                company_names=companies,
                predicate=predicate,
                parse_confidence=0.8,
            )

    return None


def parse_tech_news(headline: str) -> Optional[EventKey]:
    """Parse tech/business news headline."""
    for pattern in TECH_NEWS_PATTERNS:
        match = re.search(pattern, headline, re.IGNORECASE)
        if match:
            d = match.groupdict()

            tickers = []
            companies = []

            for key in ["company", "acquirer", "target"]:
                if d.get(key):
                    company = d[key].strip()
                    companies.append(company)
                    ticker = extract_ticker_from_name(company)
                    if ticker:
                        tickers.append(ticker)

            predicate_str = d.get("predicate", "").lower()
            predicate = NEWS_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            if "acquire" in predicate_str or "buy" in predicate_str or "merge" in predicate_str:
                category = Category.TECH
            elif "ipo" in predicate_str or "public" in predicate_str:
                category = Category.IPO
            else:
                category = Category.TECH

            return EventKey(
                category=category,
                tickers=tickers,
                company_names=companies,
                predicate=predicate,
                parse_confidence=0.75,
            )

    return None


def parse_legal_news(headline: str) -> Optional[EventKey]:
    """Parse legal news headline."""
    for pattern in LEGAL_NEWS_PATTERNS:
        match = re.search(pattern, headline, re.IGNORECASE)
        if match:
            d = match.groupdict()

            tickers = []
            companies = []
            entities = []

            if d.get("company"):
                company = d["company"].strip()
                companies.append(company)
                ticker = extract_ticker_from_name(company)
                if ticker:
                    tickers.append(ticker)

            if d.get("person"):
                entities.append(d["person"].strip())

            predicate_str = d.get("predicate", "").lower()
            predicate = NEWS_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            return EventKey(
                category=Category.LEGAL,
                tickers=tickers,
                company_names=companies + entities,
                predicate=predicate,
                parse_confidence=0.75,
            )

    return None


def parse_world_news(headline: str) -> Optional[EventKey]:
    """Parse world events news headline."""
    for pattern in WORLD_NEWS_PATTERNS:
        match = re.search(pattern, headline, re.IGNORECASE)
        if match:
            d = match.groupdict()

            entities = []
            for key in ["actor", "target", "person", "conflict"]:
                if d.get(key):
                    entities.append(d[key].strip())

            predicate_str = d.get("predicate", "").lower()
            predicate = NEWS_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            return EventKey(
                category=Category.WORLD,
                company_names=entities,
                predicate=predicate,
                parse_confidence=0.7,
            )

    return None


# =============================================================================
# MAIN PARSER
# =============================================================================

def parse_news_headline(
    headline: str,
    news_date: Optional[datetime] = None,
    benzinga_tickers: Optional[List[str]] = None,
    benzinga_channels: Optional[List[str]] = None,
) -> Optional[EventKey]:
    """
    Main entry point: parse any news headline into EventKey.
    """
    if not headline:
        return None

    headline = headline.strip()

    # Try parsers in order
    parsers = [
        lambda h: parse_earnings_news(h, news_date),
        parse_politics_news,
        parse_crypto_news,
        parse_fed_news,
        parse_economy_news,
        parse_fda_news,
        parse_tech_news,
        parse_legal_news,
        parse_world_news,
    ]

    for parser in parsers:
        result = parser(headline)
        if result:
            # Enhance with Benzinga tickers
            if benzinga_tickers:
                for t in benzinga_tickers:
                    if t not in result.tickers:
                        result.tickers.append(t)
            return result

    # Generic fallback
    tickers = benzinga_tickers.copy() if benzinga_tickers else []
    tickers.extend(extract_tickers_from_headline(headline))
    tickers = list(set(tickers))

    if not tickers:
        return None

    # Detect category from keywords
    headline_lower = headline.lower()

    category = Category.OTHER
    predicate = None

    if any(w in headline_lower for w in ["earnings", "eps", "revenue", "profit", "beat", "miss"]):
        category = Category.EARNINGS
    elif any(w in headline_lower for w in ["fda", "approval", "drug", "vaccine"]):
        category = Category.FDA
    elif any(w in headline_lower for w in ["election", "vote", "president", "win", "senate"]):
        category = Category.ELECTION
    elif any(w in headline_lower for w in ["bitcoin", "btc", "ethereum", "crypto"]):
        category = Category.CRYPTO_PRICE
    elif any(w in headline_lower for w in ["fed", "rate", "fomc", "basis point"]):
        category = Category.FED

    # Try to detect predicate
    for keyword, pred in NEWS_PREDICATE_MAP.items():
        if keyword in headline_lower:
            predicate = pred
            break

    return EventKey(
        category=category,
        tickers=tickers,
        predicate=predicate,
        parse_confidence=0.4,
    )


def determine_trade_direction(news_key: EventKey, market_key: EventKey) -> Optional[str]:
    """
    Determine trade direction based on news predicate and market yes_means.

    Returns: "YES" or "NO" or None if can't determine
    """
    if not news_key or not market_key:
        return None

    if not news_key.predicate or not market_key.yes_means:
        return None

    # Direct match = BUY YES
    if news_key.predicate == market_key.yes_means:
        return "YES"

    # Define opposite pairs
    opposite_pairs = [
        (Predicate.BEAT, Predicate.MISS),
        (Predicate.MISS, Predicate.BEAT),
        (Predicate.ABOVE, Predicate.BELOW),
        (Predicate.BELOW, Predicate.ABOVE),
        (Predicate.APPROVE, Predicate.REJECT),
        (Predicate.REJECT, Predicate.APPROVE),
        (Predicate.WIN, Predicate.LOSE),
        (Predicate.LOSE, Predicate.WIN),
        (Predicate.PASS, Predicate.FAIL),
        (Predicate.FAIL, Predicate.PASS),
        (Predicate.RAISE, Predicate.CUT),
        (Predicate.CUT, Predicate.RAISE),
        (Predicate.INCREASE, Predicate.DECREASE),
        (Predicate.DECREASE, Predicate.INCREASE),
        (Predicate.REACH, Predicate.NOT_REACH),
        (Predicate.NOT_REACH, Predicate.REACH),
        (Predicate.HAPPEN, Predicate.NOT_HAPPEN),
        (Predicate.NOT_HAPPEN, Predicate.HAPPEN),
        (Predicate.GUILTY, Predicate.NOT_GUILTY),
        (Predicate.NOT_GUILTY, Predicate.GUILTY),
        (Predicate.ACQUIRE, Predicate.CANCEL),
        (Predicate.CANCEL, Predicate.ACQUIRE),
    ]

    # Opposite match = BUY NO
    if (news_key.predicate, market_key.yes_means) in opposite_pairs:
        return "NO"

    # Special cases: HAPPEN matches various positive outcomes
    if news_key.predicate == Predicate.HAPPEN:
        if market_key.yes_means in [Predicate.WIN, Predicate.PASS, Predicate.APPROVE,
                                     Predicate.HAPPEN, Predicate.REACH, Predicate.ACQUIRE]:
            return "YES"
        if market_key.yes_means in [Predicate.LOSE, Predicate.FAIL, Predicate.REJECT,
                                     Predicate.NOT_HAPPEN, Predicate.NOT_REACH, Predicate.CANCEL]:
            return "NO"

    return None


# Test
def _test_news_parser():
    """Test the parser with examples from each category."""
    test_cases = [
        ("NVIDIA beats Q4 2024 earnings expectations", Category.EARNINGS, Predicate.BEAT),
        ("Apple misses Q3 revenue estimates", Category.EARNINGS, Predicate.MISS),
        ("Trump wins 2024 presidential election", Category.ELECTION, Predicate.WIN),
        ("Biden drops out of race", Category.POLITICS, Predicate.HAPPEN),
        ("Bitcoin hits $100,000", Category.CRYPTO_PRICE, Predicate.REACH),
        ("BTC ETF approved by SEC", Category.CRYPTO_EVENT, Predicate.APPROVE),
        ("Fed cuts rates by 25bps", Category.FED, Predicate.CUT),
        ("FDA approves Pfizer's RSV vaccine", Category.FDA, Predicate.APPROVE),
        ("Microsoft acquires Activision", Category.TECH, Predicate.ACQUIRE),
    ]

    print("Testing news parser:\n")
    for headline, expected_cat, expected_pred in test_cases:
        key = parse_news_headline(headline)
        status = "✓" if key and key.category == expected_cat and key.predicate == expected_pred else "✗"
        print(f"{status} {headline}")
        if key:
            print(f"   Category: {key.category.value}, predicate: {key.predicate.value if key.predicate else 'None'}")
        else:
            print("   FAILED TO PARSE")
        print()


if __name__ == "__main__":
    _test_news_parser()
