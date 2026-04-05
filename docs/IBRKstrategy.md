# IBRK News Trading Strategy

## Table of Contents
1. [Overview](#overview)
2. [Architecture](#architecture)
3. [News Sources](#news-sources)
4. [Catalyst Detection System](#catalyst-detection-system)
5. [False Positive Filtering](#false-positive-filtering)
6. [Confidence Scoring](#confidence-scoring)
7. [Stock Liquidity Filtering](#stock-liquidity-filtering)
8. [Smart Ticker Selection](#smart-ticker-selection)
9. [Trade Execution](#trade-execution)
10. [Position Management & Exit Strategy](#position-management--exit-strategy)
11. [Risk Management](#risk-management)

---

## Overview

This is an automated news trading system that:
1. Monitors real-time news from Benzinga WebSocket
2. Detects actionable catalysts using pattern matching
3. Filters false positives and illiquid stocks
4. Executes trades via Interactive Brokers (IB)
5. Manages positions with automated exit strategy

**Goal**: Capture 2-5% price movements within the first 5-30 minutes after material news breaks.

---

## Architecture

```
Benzinga WebSocket (Real-time News)
              |
              v
      Signal Processor
              |
       +------+------+
       |             |
       v             v
   Detectors    False Positive
   (24 types)      Filter
       |             |
       +------+------+
              |
              v
      Confidence Scorer
              |
              v
      Stock Liquidity Filter
              |
              v
      Smart Ticker Selector
              |
              v
      Trade Execution (IB)
              |
              v
      Position Manager
      (Exit Strategy)
```

---

## News Sources

### Benzinga WebSocket
- **Connection**: Real-time WebSocket feed
- **Latency**: ~100-300ms from publication
- **Content**: Headline, body, tickers, timestamp, URL

### Data Flow
```python
# Article structure from Benzinga
{
    "id": 49857429,
    "title": "Why Tempus AI Stock Is Trading Higher On Monday?",
    "body": "<p>Tempus AI, Inc. (NASDAQ: TEM)...",
    "tickers": ["TEM"],
    "created": "2026-01-12T19:53:50+00:00",
    "url": "https://www.benzinga.com/..."
}
```

---

## Catalyst Detection System

### Positive Catalysts (Bullish - BUY signals)

| Catalyst Type | Reliability | Description | Example Pattern |
|--------------|-------------|-------------|-----------------|
| **M&A_TARGET** | 95% | Company being acquired | "acquired by", "to be acquired", "$X per share" |
| **EARNINGS_BEAT** | 87% | EPS/revenue beat | "EPS $3.06 beats $2.64 estimate" |
| **FDA_APPROVAL** | 85% | FDA approves drug/device | "FDA approved", "receives FDA approval" |
| **CLINICAL_POSITIVE** | 80% | Phase 2/3 success | "met primary endpoint", "positive phase 3" |
| **MAJOR_CONTRACT** | 80% | Large contract win | "awarded $X million contract" |
| **FUNDING_RAISE** | 78% | Series funding | "raises $X million Series B" |
| **ANALYST_UPGRADE** | 75% | Upgrade to Buy | "upgrades to Buy", "raises price target" |
| **INDEX_ADDITION** | 70% | S&P 500/Russell add | "added to S&P 500" |
| **BUYBACK** | 70% | Share repurchase | "authorizes $X billion buyback" |
| **ACTIVIST_13D** | 70% | Activist stake | "files Schedule 13D", "5% stake" |
| **FDA_DESIGNATION** | 65% | BTD/Fast Track | "breakthrough therapy designation" |
| **UPLISTING** | 65% | Move to major exchange | "uplisting to NASDAQ" |
| **DIVIDEND** | 60% | Dividend increase | "raises dividend to $X" |
| **M&A_RUMOR** | 55% | M&A speculation | "reportedly in talks", "exploring sale" |
| **PARTNERSHIP** | 50% | Strategic partnership | "partners with", "collaboration with" |
| **M&A_ACQUIRER** | 40% | Company acquiring | "acquires X for $Y" (often negative) |

### Negative Catalysts (Bearish - WARNING signals)

| Catalyst Type | Severity | Description |
|--------------|----------|-------------|
| **FDA_REJECTION** | -90% | CRL, rejection |
| **GUIDANCE_CUT** | -85% | Lowered outlook |
| **CLINICAL_FAILURE** | -85% | Trial failed |
| **EARNINGS_MISS** | -80% | EPS/revenue miss |
| **PRODUCT_RECALL** | -80% | Safety recall |
| **RESTATEMENT** | -80% | Financial restatement |
| **LAWSUIT_FILED** | -75% | Class action/SEC |
| **DEBT_DOWNGRADE** | -75% | Credit downgrade |
| **DELISTING_WARNING** | -70% | Compliance notice |
| **EXECUTIVE_DEPARTURE** | -65% | CEO/CFO exits |

---

## Detailed Detector Patterns

### 1. M&A Target Detection
**File**: `src/detectors/ma_detector.py`

```python
# Patterns that indicate company is being ACQUIRED
MA_TARGET_PATTERNS = [
    r'acquired\s+by',
    r'to\s+be\s+acquired\s+by',
    r'being\s+acquired\s+by',
    r'will\s+be\s+acquired\s+by',
    r'acquisition\s+by',
    r'taken\s+private\s+by',
    r'definitive\s+agreement\s+to\s+be\s+acquired'
]

# Price per share extraction
r'\$(\d+(?:\.\d+)?)\s+per\s+share'
```

**Example Headlines**:
- "Company X To Be Acquired By Y For $50 Per Share"
- "Company X Agrees To Be Acquired For $2.1 Billion"

### 2. Earnings Beat Detection
**File**: `src/detectors/earnings_detector.py`

```python
EARNINGS_POSITIVE_PATTERNS = [
    r'beats?\s+estimates?',
    r'topped?\s+estimates?',
    r'eps\s+\$?[\d\.]+\s+beats?\s+\$?[\d\.]+\s+estimate',
    r'raises?\s+(?:full-?year|annual)\s+guidance'
]

# EPS extraction: "EPS $3.06 vs $2.64 expected"
EPS_PAIR_PATTERN = r'eps\s*\$?(\d+\.\d+)\s*(?:vs|beats?)\s*\$?(\d+\.\d+)'
```

**Requirements for Signal**:
- Must have EPS beat (actual > expected), OR
- Revenue beat percentage > 0, OR
- Guidance raised language

### 3. FDA Approval Detection
**File**: `src/detectors/fda_detector.py`

```python
# ACTUAL FDA APPROVAL (high reliability)
FDA_ACTUAL_APPROVAL_PATTERNS = [
    r'fda\s+approve[sd]?',
    r'receives?\s+fda\s+approval',
    r'nda\s+approval',
    r'bla\s+approval',
    r'fda\s+grants?\s+(?:full\s+)?approval'
]

# FALSE POSITIVE: Trial design approvals (NOT drug approvals)
FDA_TRIAL_DESIGN_APPROVAL_PATTERNS = [
    r'fda\s+approve[sd]?\s+(?:the\s+)?(?:\S+\s+)?(?:trial|study|protocol)\s+design',
    r'fda\s+(?:cleared|accepted)\s+(?:the\s+)?(?:trial|study|ind)'
]
```

**Distinction**:
- `FDA_APPROVAL` = Drug/device approved for market (HIGH reliability)
- `FDA_DESIGNATION` = BTD, Fast Track, Orphan Drug (LOWER reliability)

### 4. Partnership Detection
**File**: `src/detectors/partnership_detector.py`

```python
PARTNERSHIP_PATTERNS = [
    r'(?:announces?|enters?|signs?|forms?)\s+(?:\w+\s+)?(?:strategic\s+)?partnership',
    r'partners?\s+with\b',
    r'teamed?\s+(?:up\s+)?with\b',
    r'collaborat(?:es?|ion|ing)\s+with\b',
    r'joint\s+venture\s+(?:with|between|agreement)'
]

# Vague patterns to REJECT
PARTNERSHIP_VAGUE_PATTERNS = [
    r'(?:existing|prior|previous)\s+partnership',
    r'partnership\s+(?:history|portfolio|strategy)',
    r'revenue\s+goals?|expansion\s+plans?'
]
```

**Requirements**:
- Active partnership language (announces, enters, signs)
- Dollar amount mentioned (for materiality)
- NOT vague/historical partnership mention

### 5. Contract Detection
**File**: `src/detectors/contract_detector.py`

```python
CONTRACT_PATTERNS = [
    r'awarded?\s+\$[\d.]+\s*(?:million|billion)\s+contract',
    r'wins?\s+\$[\d.]+\s*(?:million|billion)',
    r'contract\s+(?:worth|valued\s+at)\s+\$[\d.]+',
    r'dod\s+contract|department\s+of\s+defense\s+contract',
    r'government\s+contract|pentagon\s+contract',
    r'multi-(?:year|billion)\s+(?:deal|contract|agreement)'
]

# IDIQ contracts (lower reliability - ceiling, not guaranteed)
IDIQ_PATTERN = r'\b(multiple-?award|idiq)\b'
```

### 6. Funding/Investment Detection
**File**: `src/detectors/funding_detector.py`

```python
FUNDING_PATTERNS = [
    r'(?:raises?|secures?|closes?)\s+\$[\d,\.]+\s*(?:million|billion)?\s*(?:in\s+)?(?:series\s+[a-f]|seed|funding)',
    r'series\s+[a-f]\s+(?:funding|round)\s+(?:of|worth)?\s*\$[\d,\.]+',
    r'(?:receives?|secures?)\s+\$[\d,\.]+\s*(?:million|billion)\s+investment',
    r'(?:invests?|investing)\s+\$[\d,\.]+\s*(?:million|billion)\s+in\b'
]

# Prestigious investors add confidence
PRESTIGIOUS_INVESTORS = {
    'SOFTBANK', 'SEQUOIA', 'ANDREESSEN', 'A16Z', 'TIGER GLOBAL',
    'KKR', 'BLACKSTONE', 'CARLYLE', 'TPG', 'SILVER LAKE',
    'GOOGLE VENTURES', 'MICROSOFT', 'NVIDIA', 'BERKSHIRE'
}
```

---

## False Positive Filtering

**File**: `src/filters/false_positive_filter.py`

The filter rejects news that matches these patterns:

### 1. Market Roundup Headlines
```python
MARKET_ROUNDUP_PATTERNS = [
    r'stock\s+market\s+today',
    r'market\s+wrap|market\s+movers?',
    r'top\s+(?:gainers?|losers?)',
    r'premarket\s+movers?',
    r'stocks?\s+to\s+watch'
]
```

### 2. Dilution/Offering Events (Negative)
```python
DILUTION_PATTERNS = [
    r'(?:public|secondary)\s+offering',
    r'at-?-?the-?-?market|atm\s+(?:offering|program)',
    r'convertible\s+(?:senior\s+)?notes?',
    r'prices?\s+an?\s+offering',
    r'shelf\s+registration'
]
```

### 3. Vague Language Without Certainty
```python
# VAGUE (negative)
VAGUE_PATTERNS = [
    r'exploring|may|could|potential|anticipated|expected|believes',
    r'memorandum of understanding|mou|letter of intent',
    r'non-binding|subject to|preliminary|in discussions'
]

# CERTAINTY (positive - cancels vague)
CERTAINTY_PATTERNS = [
    r'completed|closed|received|approved|launched',
    r'signed definitive|announced acquisition of',
    r'awarded|won contract|beat estimates'
]
```

### 4. Routine Events
```python
ROUTINE_PATTERNS = [
    r'conference|webinar|presentation|panel|exhibit',
    r'awards?|recognition|rebrands?|logo|website launch'
]
```

### 5. Partnership/Agreement Termination
```python
TERMINATION_PATTERNS = [
    r'(?:terminates?|ends?|cancels?|ceases?)\s+(?:partnership|agreement|contract)'
]
```

---

## Confidence Scoring

**File**: `src/filters/confidence_scorer.py`

### Base Confidence
Starts with catalyst priority (0-100):
- M&A_TARGET: 100
- EARNINGS_BEAT: 87
- FDA_APPROVAL: 85
- etc.

### Adjustments

| Factor | Adjustment | Condition |
|--------|------------|-----------|
| Specific Numbers | +10 | Dollar amounts or percentages present |
| Certainty Language | +10 | "completed", "approved", "awarded" |
| Vague Language | -15 | "may", "could", "exploring" |
| Missing Body | -20 | Body < 50 chars (except headline-sufficient types) |
| Pre-market/After-hours | +5 | Trading session timing |
| Large Contract (>$1B) | +10 | Contract value > $1 billion |
| Large Contract (>$300M) | +5 | Contract value > $300 million |
| IDIQ Contract | -5 | Multiple-award/ceiling contract |
| Prestigious Analyst | +5 | Morgan Stanley, Goldman, etc. |
| High Activist Stake (>10%) | +8 | 13D filing with >10% stake |
| Exclusive Partnership | +5 | "exclusive", "multi-year" |

### Final Confidence
```
final_confidence = max(0, min(100, base + adjustments))
```

**Minimum Confidence Threshold**: 65% (configurable)

---

## Stock Liquidity Filtering

**File**: `src/filters/stock_filter.py`

### Why Filter?
Illiquid stocks cause:
- Wide bid-ask spreads (eat profits)
- Slow/partial fills
- Difficulty exiting positions
- Manipulation risk

### Filter Criteria

| Criterion | Threshold | Reason |
|-----------|-----------|--------|
| **Min Price** | $5.00 | Avoid penny stocks |
| **Min Volume** | 500,000/day | Ensure liquidity |
| **Exchanges** | NYSE, NASDAQ (NMS) | Main markets only |
| **Rejected** | OTC, Pink Sheets, GREY | Too illiquid |
| **NASDAQ Tier** | NMS, NGS, NGM only | No Small Cap Market (SCM) |

### Allowed Exchanges
```python
ALLOWED_EXCHANGES = {'NYSE', 'NASDAQ', 'ARCA', 'BATS', 'IEX'}
```

### NASDAQ Trading Classes
```python
# ALLOWED
'NMS'   # National Market System (main NASDAQ)
'NGS'   # NASDAQ Global Select
'NGM'   # NASDAQ Global Market

# REJECTED
'SCM'   # Small Cap Market - ILLIQUID
```

### Example Rejections
```
MYSZ: NASDAQ/SCM -> REJECTED (Small Cap)
DVLT: $0.88     -> REJECTED (Penny stock)
ORIO: NASDAQ/SCM -> REJECTED (Small Cap)
```

---

## Smart Ticker Selection

**File**: `run_unified_trader.py` - `_select_best_ticker()`

### Problem
News often mentions multiple tickers:
```
"Apple Partners With Google's Gemini AI"
Tickers: [AAPL, GOOG, GOOGL]
```

Old behavior: Always take first ticker (AAPL)

### Smart Selection for Partnerships
In partnerships, prefer the **provider** (company selling/licensing product):
- Apple USES Google's Gemini -> Google is provider
- Google gets revenue, validation
- Smaller market cap = bigger relative impact

### Provider Detection Patterns
```python
provider_patterns = [
    r"partners?\s+with\s+(\w+)'s",      # "partners with Google's"
    r'powered\s+by\s+(\w+)',             # "powered by Google"
    r"based\s+on\s+(\w+)'s",             # "based on Google's"
    r"using\s+(\w+)'s",                  # "using Google's"
    r"selects?\s+(\w+)'s",               # "selects Google's"
    r"integrates?\s+(\w+)'s",            # "integrates Google's"
]
```

### Examples
| Headline | Tickers | Selected | Reason |
|----------|---------|----------|--------|
| "Apple Partners With Google's Gemini" | AAPL, GOOG | **GOOG** | Google is provider |
| "Microsoft integrates NVIDIA's AI" | MSFT, NVDA | **NVDA** | NVIDIA is provider |
| "Tesla powered by NVIDIA chips" | TSLA, NVDA | **NVDA** | NVIDIA is provider |

---

## Trade Execution

**File**: `run_unified_trader.py` - `IBComponent`

### Execution Flow
```
1. Signal received (ticker, catalyst, confidence)
2. Qualify contract via IB
3. Get current price (stream or snapshot)
4. Apply stock filter
5. Calculate position size
6. Place market order
7. Wait for fill
8. Add to position manager
```

### Position Sizing
```python
# Fixed dollar amount per trade
POSITION_SIZE_USD = 5000  # $5,000 per trade

# Calculate shares
quantity = int(POSITION_SIZE_USD / current_price)
```

### Order Type
- **Market Order** for speed (news trading)
- **SMART routing** (not direct exchange - avoids Error 10311)

### Timing Metrics
```
Contract: ~500ms   (qualify with IB)
Price:    ~750ms   (get current price)
Total:    ~1300ms  (full execution)
```

---

## Position Management & Exit Strategy

**File**: `src/integrations/ib/position_manager.py`

### Exit Rules

| Condition | Action | Sell % |
|-----------|--------|--------|
| **+2% profit** | Scale out | 40% of position |
| **+4% profit** | Scale out | 50% of remaining (30% original) |
| **+20% profit** | Full exit | 100% remaining (30% original) |
| **5min + breakeven** | Full exit | 100% (price returned to entry) |
| **2 hours** | Forced exit | 100% (time limit) |
| **-5% loss** | Stop loss | 100% |

### Scaling Example
```
Entry: 100 shares @ $50.00

+2% ($51.00): Sell 40 shares -> 60 remaining
+4% ($52.00): Sell 30 shares -> 30 remaining
+20% ($60.00): Sell 30 shares -> 0 remaining (CLOSED)

Total P&L: ~+8.7% weighted average
```

### Breakeven Exit Logic
```python
# Exit if:
# 1. Position age >= 5 minutes
# 2. Current P&L within +/- 0.3% of entry
if position.age_seconds >= 300 and abs(pnl_pct) <= 0.3:
    exit_reason = ExitReason.BREAKEVEN_EXIT
```

**Rationale**: If news didn't move the stock after 5 minutes, it's not going to.

### Position Monitoring
```python
# Check interval: every 5 seconds
# Get price from:
#   1. Price cache (if available)
#   2. IB snapshot fallback
```

---

## Risk Management

### Per-Trade Risk
| Parameter | Value |
|-----------|-------|
| Max position size | $5,000 |
| Stop loss | -5% |
| Max loss per trade | $250 |

### Portfolio Risk
| Parameter | Value |
|-----------|-------|
| Max concurrent positions | 10 |
| Max sector exposure | 30% |
| Daily loss limit | $2,000 |

### Latency Risk
| Location | Latency | Impact |
|----------|---------|--------|
| Turkey server | ~1300ms | Acceptable for news |
| US server | ~300ms | Better fills |
| Colocated (NJ) | ~50ms | Optimal |

### Liquidity Risk (Mitigated by Stock Filter)
- No penny stocks (< $5)
- No low volume (< 500K daily)
- No OTC/Pink Sheets
- No NASDAQ Small Cap

---

## Configuration

### Environment Variables
```bash
# Interactive Brokers
IB_HOST=127.0.0.1
IB_PORT=7497        # Paper: 7497, Live: 7496
IB_CLIENT_ID=1234   # Optional, auto-generated if not set

# Benzinga
BENZINGA_API_KEY=your_api_key

# Trading Mode
LIVE_MODE=false     # true for live trading
```

### Command Line
```bash
# Paper trading (default)
python3 run_unified_trader.py

# Live trading
python3 run_unified_trader.py --live

# IB only (no Polymarket)
python3 run_unified_trader.py --ib-only

# Custom confidence threshold
python3 run_unified_trader.py --min-confidence 70
```

---

## Logging & Monitoring

### Log Format
```
22:53:52 | INFO | SIGNAL: PARTNERSHIP | TEM | Conf: 75
22:53:53 | INFO |    [IB] BUY 72 TEM @ $68.93
22:53:53 | INFO |    [IB] Contract: 534ms | Price: 754ms | Total: 1333ms
22:53:55 | INFO |    [IB] FILLED @ $69.39
22:53:55 | INFO | [PM] Position added: TEM | Entry: $69.39 | Qty: 72
```

### Session Summary
```
========================================
UNIFIED SESSION SUMMARY
========================================
Runtime:          2h 15m 30s
Mode:             PAPER
News Processed:   1,247

INTERACTIVE BROKERS:
   Signals:  15
   Trades:   12
   Success:  10
   Filtered: 3

EXIT STRATEGY:
   Total Exits:     8
   Profit Exits:    5
   Breakeven Exits: 2
   Time Exits:      1
   Stop Loss:       0
========================================
```

---

## Database Schema

### signals table
```sql
CREATE TABLE signals (
    id INTEGER PRIMARY KEY,
    signal_hash TEXT UNIQUE,
    catalyst_type TEXT,
    tickers JSON,
    headline TEXT,
    confidence INTEGER,
    priority INTEGER,
    deal_value_millions REAL,
    timestamp TEXT,
    url TEXT,
    body_snippet TEXT,
    source TEXT,
    processed_at TEXT,
    signal_direction TEXT
);
```

### news_cache table
```sql
CREATE TABLE news_cache (
    id INTEGER PRIMARY KEY,
    news_hash TEXT UNIQUE,
    headline TEXT,
    url TEXT,
    processed_at TEXT,
    signal_generated BOOLEAN,
    benzinga_id TEXT,
    body_snippet TEXT,
    tickers JSON,
    channels JSON,
    created_at TEXT,
    source TEXT
);
```

---

## Performance Metrics

### Expected Performance
| Metric | Target |
|--------|--------|
| Signal accuracy | >65% |
| Average win | +2.5% |
| Average loss | -3.0% |
| Win rate | >55% |
| Profit factor | >1.5 |

### Latency Targets
| Component | Target |
|-----------|--------|
| News detection | <500ms |
| Signal processing | <100ms |
| Trade execution | <2000ms |
| Total | <3000ms |

---

## Common Issues & Solutions

### Error 10311 - Direct Routing
**Problem**: Orders cancelled when using specific exchange
**Solution**: Use SMART routing instead of NYSE/NASDAQ directly

### Partial Fills on Penny Stocks
**Problem**: Market orders fill slowly/partially
**Solution**: Stock filter rejects price < $5 and NASDAQ SCM

### WebSocket Disconnects (code=1006)
**Problem**: Connection drops
**Solution**: Auto-reconnect with exponential backoff (1s, 2s, 4s... max 30s)

### False Positive: Trial Design Approvals
**Problem**: "FDA approved the trial design" detected as FDA_APPROVAL
**Solution**: FDA_TRIAL_DESIGN_APPROVAL_PATTERNS filter added

---

## Version History

| Version | Date | Changes |
|---------|------|---------|
| 1.0 | 2026-01 | Initial system |
| 1.1 | 2026-01 | Added stock filter |
| 1.2 | 2026-01 | Added smart ticker selection |
| 1.3 | 2026-01 | FDA trial design filter |
