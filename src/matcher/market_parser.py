"""
Parse Polymarket market questions into structured EventKeys.

Handles ALL categories (except sports):
- Earnings: "Will NVIDIA beat Q4 2024 earnings?"
- Politics: "Will Trump win 2024 election?"
- Crypto: "Will Bitcoin reach $100k by Dec 2024?"
- Fed: "Will Fed cut rates in January?"
- FDA: "Will FDA approve Pfizer's vaccine?"
- And more...

Key insight: yes_means tells us what the YES token represents.
This is CRITICAL for determining trade direction.
"""

import re
from typing import Optional, List, Tuple
from datetime import datetime
from .schemas import (
    EventKey, Category, Metric, Predicate,
    COMPANY_TICKER_MAP, TICKER_COMPANY_MAP
)


# =============================================================================
# EARNINGS PATTERNS
# =============================================================================

EARNINGS_PATTERNS = [
    # "Will NVIDIA beat Q4 2024 earnings?"
    r"will\s+(?P<company>[\w\s&'.]+?)\s+(?P<predicate>beat|miss|exceed|meet)\s+"
    r"(?:Q(?P<quarter>[1-4])|(?P<quarter_word>first|second|third|fourth))[- ]?"
    r"(?:quarter\s+)?(?P<year>\d{4})?\s*(?:earnings|EPS|revenue)",

    # "Will NVDA beat Q4 earnings?"
    r"will\s+(?P<ticker>[A-Z]{1,5})\s+(?P<predicate>beat|miss|exceed|meet)\s+"
    r"(?:Q(?P<quarter>[1-4])|(?P<quarter_word>first|second|third|fourth))[- ]?"
    r"(?:quarter\s+)?(?P<year>\d{4})?\s*(?:earnings|EPS|revenue)",

    # "Will Tesla report Q4 2024 earnings above expectations?"
    r"will\s+(?P<company>[\w\s&'.]+?)\s+report\s+"
    r"(?:Q(?P<quarter>[1-4])|(?P<quarter_word>first|second|third|fourth))[- ]?"
    r"(?:quarter\s+)?(?P<year>\d{4})?\s*(?:earnings|EPS|revenue)\s+"
    r"(?P<predicate>above|below)\s+(?:expectations|\$?(?P<threshold>[\d.]+))",
]


# =============================================================================
# POLITICS/ELECTION PATTERNS
# =============================================================================

POLITICS_PATTERNS = [
    # "Will Trump win the 2024 election?"
    r"will\s+(?P<person>[\w\s]+?)\s+(?P<predicate>win|lose)\s+"
    r"(?:the\s+)?(?P<year>\d{4})?\s*(?P<election_type>election|presidency|primary|nomination)",

    # "Will Democrats win the Senate?"
    r"will\s+(?P<party>democrats?|republicans?|gop)\s+(?P<predicate>win|lose|keep|flip)\s+"
    r"(?:the\s+)?(?P<body>senate|house|congress)",

    # "Will Biden drop out before the election?"
    r"will\s+(?P<person>[\w\s]+?)\s+(?P<predicate>drop\s+out|resign|withdraw|run)",

    # "Will [Person] be [Position]?"
    r"will\s+(?P<person>[\w\s]+?)\s+(?:be|become)\s+"
    r"(?:the\s+)?(?:next\s+)?(?P<position>president|vice\s+president|speaker|senator|governor)",

    # "Will [Person] be nominated/confirmed?"
    r"will\s+(?P<person>[\w\s]+?)\s+(?:be\s+)?(?P<predicate>nominated|confirmed|appointed|impeached)",
]


# =============================================================================
# CRYPTO PATTERNS
# =============================================================================

CRYPTO_PATTERNS = [
    # "Will Bitcoin reach $100,000 by December 2024?"
    r"will\s+(?P<crypto>bitcoin|btc|ethereum|eth|solana|sol|xrp|dogecoin|doge)\s+"
    r"(?P<predicate>reach|hit|exceed|surpass|fall\s+below|drop\s+below)\s+"
    r"\$?(?P<price>[\d,]+(?:\.\d+)?)[k]?\s*(?:by|before|in)?\s*(?P<deadline>[\w\s]+)?",

    # "Will BTC close above $50k on [date]?"
    r"will\s+(?P<crypto>btc|eth|sol|bitcoin|ethereum)\s+"
    r"(?:close\s+)?(?P<predicate>above|below)\s+\$?(?P<price>[\d,]+(?:\.\d+)?)[k]?",

    # "Will Bitcoin ETF be approved?"
    r"will\s+(?P<crypto>bitcoin|btc|ethereum|eth|spot)\s+"
    r"(?P<type>etf|futures)\s+(?:be\s+)?(?P<predicate>approved|rejected|launched)",

    # "Will [Crypto] halving happen before [date]?"
    r"will\s+(?P<crypto>bitcoin|btc)\s+(?P<event>halving)\s+"
    r"(?P<predicate>happen|occur)\s+(?:before|by)\s+(?P<deadline>[\w\s]+)",
]


# =============================================================================
# FED/ECONOMICS PATTERNS
# =============================================================================

FED_PATTERNS = [
    # "Will Fed raise/cut rates in January 2024?"
    r"will\s+(?:the\s+)?(?P<entity>fed|federal\s+reserve|fomc)\s+"
    r"(?P<predicate>raise|cut|lower|hike|hold|pause|increase|decrease)\s+"
    r"(?:interest\s+)?rates?\s*(?:by\s+(?P<bps>\d+)\s*(?:bps|basis\s+points))?\s*"
    r"(?:in|at|after|before)?\s*(?P<meeting>[\w\s]+)?",

    # "Will rates be above/below X% by [date]?"
    r"will\s+(?:interest\s+)?rates?\s+(?:be\s+)?(?P<predicate>above|below)\s+"
    r"(?P<rate>[\d.]+)%?\s*(?:by|in|before)?\s*(?P<deadline>[\w\s]+)?",

    # "Fed decreases/increases rates by 50+ bps"
    r"fed\s+(?P<predicate>decreases?|increases?|cuts?|raises?|hikes?)\s+"
    r"(?:interest\s+)?rates?\s+by\s+(?P<bps>\d+)\+?\s*(?:bps|basis\s+points)",
]

ECONOMY_PATTERNS = [
    # "Will inflation fall below 3%?"
    r"will\s+(?P<metric>inflation|cpi|pce)\s+"
    r"(?P<predicate>fall|drop|rise|exceed|reach)\s+"
    r"(?:below|above|to)?\s*(?P<value>[\d.]+)%?",

    # "Will unemployment rise above 5%?"
    r"will\s+(?P<metric>unemployment|jobless\s+rate)\s+"
    r"(?P<predicate>rise|fall|drop|exceed|reach)\s+"
    r"(?:above|below|to)?\s*(?P<value>[\d.]+)%?",

    # "Will GDP growth exceed 2%?"
    r"will\s+(?P<metric>gdp|gdp\s+growth)\s+"
    r"(?P<predicate>exceed|reach|fall|contract)\s+"
    r"(?P<value>[\d.]+)%?",

    # "Will there be a recession in 2024?"
    r"will\s+(?:there\s+be\s+)?(?:a\s+)?(?P<event>recession)\s+"
    r"(?:in|by|before)?\s*(?P<year>\d{4})?",
]


# =============================================================================
# FDA/HEALTH PATTERNS
# =============================================================================

FDA_PATTERNS = [
    # "Will FDA approve Pfizer's RSV vaccine?"
    r"will\s+(?:the\s+)?fda\s+(?P<predicate>approve|reject|authorize|clear)\s+"
    r"(?P<company>[\w\s&'.]+?)(?:'s)?\s+(?P<drug>[\w\s-]+)",

    # "Will [Company] receive FDA approval?"
    r"will\s+(?P<company>[\w\s&'.]+?)\s+(?:receive|get|obtain)\s+"
    r"fda\s+(?P<predicate>approval|authorization|clearance)",

    # "Will FDA approve [drug] by [date]?"
    r"will\s+(?:the\s+)?fda\s+(?P<predicate>approve|reject)\s+"
    r"(?P<drug>[\w\s-]+)\s+(?:by|before)\s+(?P<deadline>[\w\s]+)",
]


# =============================================================================
# TECH/BUSINESS PATTERNS
# =============================================================================

TECH_PATTERNS = [
    # "Will Apple release iPhone 16 in September?"
    r"will\s+(?P<company>[\w\s&'.]+?)\s+"
    r"(?P<predicate>release|launch|announce|unveil)\s+"
    r"(?P<product>[\w\s\d]+)\s+(?:in|by|before)?\s*(?P<deadline>[\w\s]+)?",

    # "Will [Company] acquire [Company]?"
    r"will\s+(?P<acquirer>[\w\s&'.]+?)\s+"
    r"(?P<predicate>acquire|buy|purchase|merge\s+with)\s+"
    r"(?P<target>[\w\s&'.]+)",

    # "Will [Company] IPO in 2024?"
    r"will\s+(?P<company>[\w\s&'.]+?)\s+"
    r"(?P<predicate>ipo|go\s+public|list)\s+"
    r"(?:in|by|before)?\s*(?P<year>\d{4})?",

    # "Will [deal] be completed/cancelled?"
    r"will\s+(?:the\s+)?(?P<deal>[\w\s&'.-]+?)\s+"
    r"(?:deal|acquisition|merger)\s+(?:be\s+)?(?P<predicate>completed|cancelled|blocked|approved)",
]

LEGAL_PATTERNS = [
    # "Will [Person] be found guilty?"
    r"will\s+(?P<person>[\w\s]+?)\s+(?:be\s+)?(?:found\s+)?(?P<predicate>guilty|not\s+guilty|convicted|acquitted)",

    # "Will [Case] result in conviction?"
    r"will\s+(?P<case>[\w\s]+?)\s+(?:case\s+)?(?:result\s+in|lead\s+to)\s+"
    r"(?:a\s+)?(?P<predicate>conviction|acquittal|settlement|dismissal)",

    # "Will [Company] lose antitrust case?"
    r"will\s+(?P<company>[\w\s&'.]+?)\s+"
    r"(?P<predicate>lose|win|settle)\s+(?:the\s+)?(?P<case_type>antitrust|lawsuit|case)",
]


# =============================================================================
# ENTERTAINMENT PATTERNS (Non-Sports)
# =============================================================================

ENTERTAINMENT_PATTERNS = [
    # "Will [Movie] win Best Picture?"
    r"will\s+(?P<work>[\w\s:'-]+?)\s+(?P<predicate>win|receive|get)\s+"
    r"(?:the\s+)?(?P<award>best\s+picture|oscar|grammy|emmy|golden\s+globe)",

    # "Will [Person] win Best Actor?"
    r"will\s+(?P<person>[\w\s]+?)\s+(?P<predicate>win|receive)\s+"
    r"(?:the\s+)?(?P<award>best\s+actor|best\s+actress|best\s+director|oscar|grammy)",

    # "Will [Movie] gross over $X?"
    r"will\s+(?P<movie>[\w\s:'-]+?)\s+"
    r"(?P<predicate>gross|earn|make)\s+(?:over|more\s+than|above)?\s*"
    r"\$?(?P<amount>[\d,]+(?:\.\d+)?)\s*(?:million|m|billion|b)?",

    # "Will [Movie] be the top grossing movie?"
    r"will\s+(?P<movie>[\w\s:'-]+?)\s+be\s+(?:the\s+)?"
    r"(?P<predicate>top|highest)\s+grossing\s+(?:movie|film)",
]


# =============================================================================
# WORLD EVENTS PATTERNS
# =============================================================================

WORLD_PATTERNS = [
    # "Will [Country] invade [Country]?"
    r"will\s+(?P<actor>[\w\s]+?)\s+(?P<predicate>invade|attack|strike)\s+(?P<target>[\w\s]+)",

    # "Will there be a ceasefire in [conflict]?"
    r"will\s+(?:there\s+be\s+)?(?:a\s+)?(?P<predicate>ceasefire|peace\s+deal|treaty)\s+"
    r"(?:in|between)?\s*(?P<conflict>[\w\s]+)?",

    # "Will [Person] be [captured/killed/arrested]?"
    r"will\s+(?P<person>[\w\s]+?)\s+(?:be\s+)?(?P<predicate>captured|killed|arrested|extradited|sanctioned)",

    # "Will [Person] be in [Location] by [date]?"
    r"will\s+(?P<person>[\w\s]+?)\s+(?:be\s+)?(?:in\s+)?(?P<predicate>custody|prison|jail)",
]


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

# Quarter word to number mapping
QUARTER_WORDS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4,
    "q1": 1, "q2": 2, "q3": 3, "q4": 4,
}

# Predicate normalization for markets
MARKET_PREDICATE_MAP = {
    # Earnings
    "beat": Predicate.BEAT,
    "beats": Predicate.BEAT,
    "exceed": Predicate.BEAT,
    "exceeds": Predicate.BEAT,
    "surpass": Predicate.BEAT,
    "top": Predicate.BEAT,
    "above": Predicate.ABOVE,
    "miss": Predicate.MISS,
    "misses": Predicate.MISS,
    "below": Predicate.BELOW,
    "meet": Predicate.MEET,
    "meets": Predicate.MEET,

    # Politics
    "win": Predicate.WIN,
    "wins": Predicate.WIN,
    "lose": Predicate.LOSE,
    "loses": Predicate.LOSE,
    "pass": Predicate.PASS,
    "fail": Predicate.FAIL,
    "drop out": Predicate.HAPPEN,
    "resign": Predicate.HAPPEN,
    "withdraw": Predicate.HAPPEN,
    "run": Predicate.HAPPEN,
    "nominated": Predicate.HAPPEN,
    "confirmed": Predicate.HAPPEN,
    "appointed": Predicate.HAPPEN,
    "impeached": Predicate.HAPPEN,
    "keep": Predicate.WIN,
    "flip": Predicate.WIN,

    # Crypto
    "reach": Predicate.REACH,
    "hit": Predicate.REACH,
    "fall below": Predicate.BELOW,
    "drop below": Predicate.BELOW,
    "approved": Predicate.APPROVE,
    "rejected": Predicate.REJECT,
    "launched": Predicate.HAPPEN,
    "happen": Predicate.HAPPEN,
    "occur": Predicate.HAPPEN,

    # Fed
    "raise": Predicate.RAISE,
    "hike": Predicate.RAISE,
    "increase": Predicate.INCREASE,
    "increases": Predicate.INCREASE,
    "cut": Predicate.CUT,
    "lower": Predicate.CUT,
    "decrease": Predicate.DECREASE,
    "decreases": Predicate.DECREASE,
    "hold": Predicate.HOLD,
    "pause": Predicate.HOLD,

    # FDA
    "approve": Predicate.APPROVE,
    "approves": Predicate.APPROVE,
    "authorize": Predicate.APPROVE,
    "clear": Predicate.APPROVE,
    "reject": Predicate.REJECT,
    "rejects": Predicate.REJECT,
    "approval": Predicate.APPROVE,
    "authorization": Predicate.APPROVE,
    "clearance": Predicate.APPROVE,

    # Tech/Business
    "release": Predicate.HAPPEN,
    "launch": Predicate.HAPPEN,
    "announce": Predicate.HAPPEN,
    "unveil": Predicate.HAPPEN,
    "acquire": Predicate.ACQUIRE,
    "buy": Predicate.ACQUIRE,
    "purchase": Predicate.ACQUIRE,
    "merge with": Predicate.ACQUIRE,
    "ipo": Predicate.HAPPEN,
    "go public": Predicate.HAPPEN,
    "list": Predicate.HAPPEN,
    "completed": Predicate.HAPPEN,
    "cancelled": Predicate.CANCEL,
    "blocked": Predicate.CANCEL,

    # Legal
    "guilty": Predicate.GUILTY,
    "not guilty": Predicate.NOT_GUILTY,
    "convicted": Predicate.GUILTY,
    "acquitted": Predicate.NOT_GUILTY,
    "conviction": Predicate.GUILTY,
    "acquittal": Predicate.NOT_GUILTY,
    "settlement": Predicate.SETTLE,
    "settle": Predicate.SETTLE,
    "dismissal": Predicate.NOT_GUILTY,

    # World
    "invade": Predicate.HAPPEN,
    "attack": Predicate.HAPPEN,
    "strike": Predicate.HAPPEN,
    "ceasefire": Predicate.HAPPEN,
    "peace deal": Predicate.HAPPEN,
    "treaty": Predicate.HAPPEN,
    "captured": Predicate.HAPPEN,
    "killed": Predicate.HAPPEN,
    "arrested": Predicate.HAPPEN,
    "extradited": Predicate.HAPPEN,
    "custody": Predicate.HAPPEN,

    # Entertainment
    "gross": Predicate.ABOVE,
    "earn": Predicate.ABOVE,
    "make": Predicate.ABOVE,
    "top": Predicate.WIN,
    "highest": Predicate.WIN,

    # Economy
    "fall": Predicate.DECREASE,
    "drop": Predicate.DECREASE,
    "rise": Predicate.INCREASE,
    "contract": Predicate.DECREASE,
    "recession": Predicate.HAPPEN,
}

# Crypto symbol mapping
CRYPTO_MAP = {
    "bitcoin": "BTC",
    "btc": "BTC",
    "ethereum": "ETH",
    "eth": "ETH",
    "solana": "SOL",
    "sol": "SOL",
    "xrp": "XRP",
    "ripple": "XRP",
    "dogecoin": "DOGE",
    "doge": "DOGE",
    "cardano": "ADA",
    "ada": "ADA",
}


def normalize_company_name(name: str) -> str:
    """Normalize company name for matching."""
    return name.lower().strip().replace("'s", "").replace("'", "")


def extract_ticker_from_name(name: str) -> Optional[str]:
    """Try to get ticker from company name."""
    normalized = normalize_company_name(name)
    return COMPANY_TICKER_MAP.get(normalized)


def extract_tickers_and_companies(text: str) -> Tuple[List[str], List[str]]:
    """Extract tickers and company names from text."""
    tickers = []
    companies = []

    # Find explicit tickers (1-5 uppercase letters)
    ticker_matches = re.findall(r'\b([A-Z]{1,5})\b', text)
    for t in ticker_matches:
        if t not in ["Q1", "Q2", "Q3", "Q4", "EPS", "FDA", "CEO", "CFO", "IPO",
                     "THE", "AND", "FOR", "NOT", "FED", "GDP", "ETF", "BTC", "ETH"]:
            if t in TICKER_COMPANY_MAP or len(t) <= 4:
                tickers.append(t)

    # Find company names
    text_lower = text.lower()
    for company, ticker in COMPANY_TICKER_MAP.items():
        if company in text_lower:
            companies.append(company)
            if ticker not in tickers:
                tickers.append(ticker)

    return list(set(tickers)), list(set(companies))


def parse_quarter(match_dict: dict) -> Optional[int]:
    """Extract quarter number from regex match."""
    if match_dict.get("quarter"):
        return int(match_dict["quarter"])

    quarter_word = match_dict.get("quarter_word", "").lower()
    if quarter_word:
        return QUARTER_WORDS.get(quarter_word)

    return None


def parse_price(price_str: str) -> Optional[float]:
    """Parse price string like '100,000' or '100k' to float."""
    if not price_str:
        return None
    try:
        # Remove commas
        price_str = price_str.replace(",", "")
        # Handle 'k' suffix
        if price_str.lower().endswith("k"):
            return float(price_str[:-1]) * 1000
        return float(price_str)
    except ValueError:
        return None


# =============================================================================
# CATEGORY-SPECIFIC PARSERS
# =============================================================================

def parse_earnings_market(question: str) -> Optional[EventKey]:
    """Parse an earnings market question."""
    for pattern in EARNINGS_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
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

            predicate_str = d.get("predicate", "").lower()
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str)

            if not yes_means:
                continue

            quarter = parse_quarter(d)
            year = int(d["year"]) if d.get("year") else None

            threshold = None
            if d.get("threshold"):
                threshold = parse_price(d["threshold"])

            return EventKey(
                category=Category.EARNINGS,
                tickers=tickers,
                company_names=companies,
                period_quarter=quarter,
                period_year=year,
                yes_means=yes_means,
                threshold_value=threshold,
                parse_confidence=0.9 if (tickers and quarter) else 0.7,
            )

    return None


def parse_politics_market(question: str) -> Optional[EventKey]:
    """Parse a politics/election market question."""
    for pattern in POLITICS_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
        if match:
            d = match.groupdict()

            # Extract person/party
            entity = d.get("person") or d.get("party") or ""
            entity = entity.strip()

            predicate_str = d.get("predicate", "").lower()
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            year = int(d["year"]) if d.get("year") else None

            return EventKey(
                category=Category.ELECTION if d.get("election_type") else Category.POLITICS,
                company_names=[entity] if entity else [],
                period_year=year,
                yes_means=yes_means,
                parse_confidence=0.8,
            )

    return None


def parse_crypto_market(question: str) -> Optional[EventKey]:
    """Parse a crypto market question."""
    for pattern in CRYPTO_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
        if match:
            d = match.groupdict()

            crypto = d.get("crypto", "").lower()
            symbol = CRYPTO_MAP.get(crypto, crypto.upper())

            predicate_str = d.get("predicate", "").lower()
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str, Predicate.REACH)

            price = parse_price(d.get("price", ""))

            # Determine category
            type_str = d.get("type", "").lower()
            if type_str in ["etf", "futures"]:
                category = Category.CRYPTO_EVENT
            else:
                category = Category.CRYPTO_PRICE

            return EventKey(
                category=category,
                tickers=[symbol],
                yes_means=yes_means,
                threshold_value=price,
                parse_confidence=0.85,
            )

    return None


def parse_fed_market(question: str) -> Optional[EventKey]:
    """Parse a Fed/rates market question."""
    for pattern in FED_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
        if match:
            d = match.groupdict()

            predicate_str = d.get("predicate", "").lower()
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            bps = int(d["bps"]) if d.get("bps") else None

            return EventKey(
                category=Category.FED,
                yes_means=yes_means,
                threshold_value=bps,
                parse_confidence=0.85,
            )

    return None


def parse_economy_market(question: str) -> Optional[EventKey]:
    """Parse an economy market question."""
    for pattern in ECONOMY_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
        if match:
            d = match.groupdict()

            predicate_str = d.get("predicate", "").lower()
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            value = None
            if d.get("value"):
                try:
                    value = float(d["value"])
                except ValueError:
                    pass

            year = int(d["year"]) if d.get("year") else None

            return EventKey(
                category=Category.ECONOMY,
                period_year=year,
                yes_means=yes_means,
                threshold_value=value,
                parse_confidence=0.8,
            )

    return None


def parse_fda_market(question: str) -> Optional[EventKey]:
    """Parse FDA approval market question."""
    for pattern in FDA_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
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
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str, Predicate.APPROVE)

            return EventKey(
                category=Category.FDA,
                tickers=tickers,
                company_names=companies,
                yes_means=yes_means,
                parse_confidence=0.8,
            )

    return None


def parse_tech_market(question: str) -> Optional[EventKey]:
    """Parse tech/business market question."""
    for pattern in TECH_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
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
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            year = int(d["year"]) if d.get("year") else None

            # Determine specific category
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
                period_year=year,
                yes_means=yes_means,
                parse_confidence=0.75,
            )

    return None


def parse_legal_market(question: str) -> Optional[EventKey]:
    """Parse legal market question."""
    for pattern in LEGAL_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
        if match:
            d = match.groupdict()

            tickers = []
            companies = []
            persons = []

            if d.get("company"):
                company = d["company"].strip()
                companies.append(company)
                ticker = extract_ticker_from_name(company)
                if ticker:
                    tickers.append(ticker)

            if d.get("person"):
                persons.append(d["person"].strip())

            predicate_str = d.get("predicate", "").lower()
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            return EventKey(
                category=Category.LEGAL,
                tickers=tickers,
                company_names=companies + persons,
                yes_means=yes_means,
                parse_confidence=0.75,
            )

    return None


def parse_entertainment_market(question: str) -> Optional[EventKey]:
    """Parse entertainment market question."""
    for pattern in ENTERTAINMENT_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
        if match:
            d = match.groupdict()

            # Extract movie/work/person name
            entity = d.get("work") or d.get("movie") or d.get("person") or ""
            entity = entity.strip()

            predicate_str = d.get("predicate", "").lower()
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str, Predicate.WIN)

            amount = None
            if d.get("amount"):
                amount = parse_price(d["amount"])

            return EventKey(
                category=Category.ENTERTAINMENT,
                company_names=[entity] if entity else [],
                yes_means=yes_means,
                threshold_value=amount,
                parse_confidence=0.7,
            )

    return None


def parse_world_market(question: str) -> Optional[EventKey]:
    """Parse world events market question."""
    for pattern in WORLD_PATTERNS:
        match = re.search(pattern, question, re.IGNORECASE)
        if match:
            d = match.groupdict()

            entities = []
            for key in ["actor", "target", "person", "conflict"]:
                if d.get(key):
                    entities.append(d[key].strip())

            predicate_str = d.get("predicate", "").lower()
            yes_means = MARKET_PREDICATE_MAP.get(predicate_str, Predicate.HAPPEN)

            return EventKey(
                category=Category.WORLD if "invade" not in predicate_str else Category.CONFLICT,
                company_names=entities,
                yes_means=yes_means,
                parse_confidence=0.7,
            )

    return None


# =============================================================================
# MAIN PARSER
# =============================================================================

def parse_market_question(question: str) -> Optional[EventKey]:
    """
    Main entry point: parse any market question into EventKey.

    Tries specialized parsers in order of likelihood.
    """
    if not question:
        return None

    question = question.strip()

    # Try parsers in order of specificity/likelihood
    parsers = [
        parse_earnings_market,
        parse_politics_market,
        parse_crypto_market,
        parse_fed_market,
        parse_economy_market,
        parse_fda_market,
        parse_tech_market,
        parse_legal_market,
        parse_entertainment_market,
        parse_world_market,
    ]

    for parser in parsers:
        result = parser(question)
        if result:
            return result

    # Generic extraction (fallback)
    tickers, companies = extract_tickers_and_companies(question)

    if not tickers and not companies:
        return None

    # Try to detect category from keywords
    question_lower = question.lower()

    category = Category.OTHER
    if any(w in question_lower for w in ["earnings", "eps", "revenue", "profit", "quarter"]):
        category = Category.EARNINGS
    elif any(w in question_lower for w in ["fda", "approval", "drug", "vaccine"]):
        category = Category.FDA
    elif any(w in question_lower for w in ["election", "vote", "president", "senate", "congress", "win"]):
        category = Category.ELECTION
    elif any(w in question_lower for w in ["bitcoin", "btc", "ethereum", "eth", "crypto"]):
        category = Category.CRYPTO_PRICE
    elif any(w in question_lower for w in ["fed", "rate", "fomc", "basis points"]):
        category = Category.FED
    elif any(w in question_lower for w in ["inflation", "gdp", "unemployment", "recession"]):
        category = Category.ECONOMY

    return EventKey(
        category=category,
        tickers=tickers,
        company_names=companies,
        parse_confidence=0.4,
    )


def validate_event_key(key: EventKey) -> Tuple[bool, Optional[str]]:
    """Validate an EventKey for trading."""
    if not key:
        return False, "No EventKey parsed"

    if not key.tickers and not key.company_names:
        return False, "No identifier found"

    if not key.yes_means:
        return False, "Can't determine what YES means"

    if key.category == Category.EARNINGS:
        if not key.period_quarter:
            return False, "Earnings market missing quarter"

    return True, None


# Test
def _test_parser():
    """Test the parser with examples from each category."""
    test_cases = [
        # Earnings
        ("Will NVIDIA beat Q4 2024 earnings?", Category.EARNINGS, Predicate.BEAT),
        ("Will Apple miss Q3 2024 EPS?", Category.EARNINGS, Predicate.MISS),

        # Politics
        ("Will Trump win the 2024 election?", Category.ELECTION, Predicate.WIN),
        ("Will Biden drop out before the election?", Category.POLITICS, Predicate.HAPPEN),

        # Crypto
        ("Will Bitcoin reach $100,000 by December 2024?", Category.CRYPTO_PRICE, Predicate.REACH),
        ("Will BTC ETF be approved?", Category.CRYPTO_EVENT, Predicate.APPROVE),

        # Fed
        ("Will Fed cut rates in January 2025?", Category.FED, Predicate.CUT),
        ("Fed decreases interest rates by 50+ bps after January 2026 meeting?", Category.FED, Predicate.DECREASE),

        # FDA
        ("Will FDA approve Pfizer's RSV vaccine?", Category.FDA, Predicate.APPROVE),

        # Tech
        ("Will Microsoft acquire Activision?", Category.TECH, Predicate.ACQUIRE),
    ]

    print("Testing market parser:\n")
    for question, expected_cat, expected_pred in test_cases:
        key = parse_market_question(question)
        status = "✓" if key and key.category == expected_cat and key.yes_means == expected_pred else "✗"
        print(f"{status} {question}")
        if key:
            print(f"   Category: {key.category.value}, yes_means: {key.yes_means.value if key.yes_means else 'None'}")
        else:
            print(f"   FAILED TO PARSE")
        print()


if __name__ == "__main__":
    _test_parser()
