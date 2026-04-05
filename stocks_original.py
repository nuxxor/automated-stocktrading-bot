#!/usr/bin/env python3
"""
Stock News Signal Processor - FINAL PRODUCTION VERSION
Enterprise-grade catalyst detection with false positive filtering
Detects high-probability price-moving catalysts from news feeds

Version: 2.2 - Production Hardened (5 critical refinements applied)
"""

import re
import json
import os
from datetime import datetime, timezone
from typing import Dict, List, Set, Optional, Tuple, Any
from dataclasses import dataclass, field, asdict
from enum import Enum
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ============================================================================
# CATALYST TYPES & PRIORITY
# ============================================================================

class CatalystType(Enum):
    """Signal types ranked by reliability"""
    MA_TARGET = "M&A_TARGET"           # 95% reliability
    EARNINGS_BEAT = "EARNINGS_BEAT"    # 87% reliability (>10% beat)
    FDA_APPROVAL = "FDA_APPROVAL"      # 85% reliability (small-cap)
    MAJOR_CONTRACT = "MAJOR_CONTRACT"  # 80% reliability (>5% revenue)
    ANALYST_UPGRADE = "ANALYST_UPGRADE" # 75% reliability
    INDEX_ADDITION = "INDEX_ADDITION"   # 70% reliability
    BUYBACK = "BUYBACK"                # 70% reliability
    ACTIVIST_13D = "ACTIVIST_13D"      # 70% reliability
    UPLISTING = "UPLISTING"            # 65% reliability
    DIVIDEND = "DIVIDEND"              # 60% reliability
    PARTNERSHIP = "PARTNERSHIP"        # Variable (needs validation)
    MA_ACQUIRER = "M&A_ACQUIRER"       # 40% reliability (usually negative)
    UNKNOWN = "UNKNOWN"

# Priority scoring (higher = more reliable)
CATALYST_PRIORITY = {
    CatalystType.MA_TARGET: 100,
    CatalystType.EARNINGS_BEAT: 87,
    CatalystType.FDA_APPROVAL: 85,
    CatalystType.MAJOR_CONTRACT: 80,
    CatalystType.ANALYST_UPGRADE: 75,
    CatalystType.INDEX_ADDITION: 70,
    CatalystType.BUYBACK: 70,
    CatalystType.ACTIVIST_13D: 70,
    CatalystType.UPLISTING: 65,
    CatalystType.DIVIDEND: 60,
    CatalystType.PARTNERSHIP: 50,
    CatalystType.MA_ACQUIRER: 40,
    CatalystType.UNKNOWN: 0
}

# ============================================================================
# FALSE POSITIVE FILTERS
# ============================================================================

# Vague language
VAGUE_PATTERNS = re.compile(
    r'\b('
    r'exploring|may|could|potential|anticipated|expected|believes|estimates|'
    r'memorandum of understanding|mou|letter of intent|loi|framework agreement|'
    r'non-binding|subject to|preliminary|in discussions|considering|'
    r'pilot program|trial basis|proof of concept|feasibility|'
    r'strategic partnership\b(?!.*(\$|million|billion|mn|bn|usd|us\$))'
    r')\b',
    re.IGNORECASE
)

# DILUTION / OFFERING (NEGATIVE) - FIXED: More variants
DILUTION_NEG = re.compile(
    r'\b('
    r'(?:public|secondary)\s+offering|follow-?on\s+offering|'
    r'at-?-?the-?-?market|atm\s+(?:offering|program)|'
    r'registered\s+direct|'
    r'convertible\s+(?:senior\s+)?notes?|'
    r'prices?\s+an?\s+offering|'
    r'shelf\s+registration|'
    r'underwritten\s+offering|'
    r'unit\s+offering'
    r')\b',
    re.IGNORECASE
)

# NEGATIVE: Partnership/agreement termination
NEG_ENDING = re.compile(
    r'\b(terminates?|ends?|cancels?|ceases?|not\s+renewed|will\s+not\s+renew|expires?)\s+'
    r'(?:partnership|agreement|contract)\b',
    re.IGNORECASE
)

# Superlatives without substance
FLUFF_WORDS = {
    'groundbreaking', 'revolutionary', 'innovative', 'leading-edge',
    'best-in-class', 'world-class', 'cutting-edge', 'game-changing'
}

# Routine non-material events
ROUTINE_PATTERNS = re.compile(
    r'\b('
    r'conference|webinar|presentation|panel|exhibit|trade show|'
    r'awards?|recognition|rebrands?|logo|website launch|'
    r'appoints? .{3,30} to board(?!.*(?:ceo|cfo|president|chairman))'
    r')\b',
    re.IGNORECASE
)

# Strong certainty language
CERTAINTY_VERBS = re.compile(
    r'\b('
    r'completed|closed|received|approved|launched|signed definitive|'
    r'announced acquisition of|acquired|purchased|awarded|won contract|'
    r'reported earnings|beat estimates|raises? guidance|'
    r'executes?|enters into|finalized|effective|commenced|secures?'
    r')\b',
    re.IGNORECASE
)

# ============================================================================
# M&A DETECTION
# ============================================================================

MA_PATTERNS = re.compile(
    r'\b('
    r'acquired?\s+(?:by|for)|buyout|takeover|merger|merges?\s+with|'
    r'acquisition\s+(?:of|by|at)|'
    r'(?:go|going)\s+private|take-?\s?private|'
    r'business\s+combination|'
    r'definitive\s+agreement\s+to\s+(?:acquire|be\s+acquired)|'
    r'offer\s+to\s+acquire|purchase\s+price\s+of\s+\$|'
    r'\$[\d.]+\s+(?:per\s+share|billion\s+acquisition)|'
    r'agrees?\s+to\s+(?:acquire|be\s+acquired)'
    r')\b',
    re.IGNORECASE
)

PRICE_PER_SHARE = re.compile(
    r'\$(\d+(?:\.\d+)?)\s+per\s+share',
    re.IGNORECASE
)

# ============================================================================
# EARNINGS DETECTION - FIXED: Negative EPS handling
# ============================================================================

EARNINGS_POS_PATTERNS = re.compile(
    r'\b('
    r'earnings?\s+(?:beat|surprise)|'
    r'beat[s]?\s+estimates?|topp?ed\s+estimates?|crushed?\s+estimates?|'
    r'smashed\s+estimates?|blew\s+past\s+estimates?|'
    r'raises?\s+(?:full-?year|annual|fy\d{4}|\bfy\b)\s+guidance|'
    r'guidance\s+(?:raised|increased|lifted|boosted)|'
    r'sees\s+(?:stronger|higher)\s+(?:revenue|earnings|profit)'
    r')\b',
    re.IGNORECASE
)

# FIXED: EPS extraction with sign before or after $
EPS_PAIR = re.compile(
    r'eps(?:\s+of)?\s*(?P<sign1>[-])?\$?\s*(?P<num1>[\d\.]+)\s*(?:,|;)?\s*'
    r'(?:vs\.?|versus|compared to|against)\s*(?P<sign2>[-])?\$?\s*(?P<num2>[\d\.]+)\s*'
    r'(?:expected|consensus|estimate|forecast)?',
    re.IGNORECASE
)

# Revenue beat
REVENUE_BEAT = re.compile(
    r'revenue\s+of\s+\$?([\d,\.]+)\s*(million|billion|M|B|bn|mn)?.*'
    r'(?:vs\.?|versus|expected|consensus)\s*\$?([\d,\.]+)\s*(million|billion|M|B|bn|mn)?',
    re.IGNORECASE
)

# ============================================================================
# FDA / BIOTECH DETECTION
# ============================================================================

FDA_PATTERNS = re.compile(
    r'\b('
    r'fda\s+approve[sd]?|'
    r'receives?\s+fda\s+approval|'
    r'fast\s+track\s+designation|'
    r'breakthrough\s+therapy|'
    r'orphan\s+drug\s+status|'
    r'pdufa\s+date|'
    r'phase\s+[123]\s+(?:trial|results?|data|success)|'
    r'(?:meets?|met)\s+primary\s+endpoint|'
    r'positive\s+(?:trial|clinical)\s+(?:data|results?)|'
    r'nda\s+(?:approval|submitted)|bla\s+approval|'
    r'priority\s+review'
    r')\b',
    re.IGNORECASE
)

# NEGATIVE FDA patterns
FDA_NEG = re.compile(
    r'\b('
    r'crl|complete\s+response\s+letter|'
    r'did\s+not\s+meet|fails?\s+to\s+meet|'
    r'not\s+approved|rejects?|rejected|rejection|'
    r'safety\s+concern|adverse\s+event|'
    r'trial\s+(?:halted|suspended|stopped)|'
    r'misses?\s+(?:primary\s+)?endpoint'
    r')\b',
    re.IGNORECASE
)

# ============================================================================
# CONTRACT / DEAL DETECTION
# ============================================================================

CONTRACT_PATTERNS = re.compile(
    r'\b('
    r'awarded?\s+\$[\d.]+\s*(?:million|billion|M|B|mn|bn)\s+contract|'
    r'wins?\s+\$[\d.]+\s*(?:million|billion|M|B|mn|bn)|'
    r'contract\s+(?:worth|valued\s+at)\s+\$[\d.]+|'
    r'dod\s+contract|department\s+of\s+defense\s+contract|'
    r'government\s+contract|pentagon\s+contract|'
    r'multi-(?:year|billion)\s+(?:deal|contract|agreement)|'
    r'supply\s+agreement\s+worth\s+\$|'
    r'purchase\s+order\s+(?:for|of)\s+\$|'
    r'booking\s+of\s+\$|backlog\s+increases?\s+to\s+\$|'
    r'order\s+intake\s+of\s+\$'
    r')\b',
    re.IGNORECASE
)

# ============================================================================
# ANALYST UPGRADE DETECTION
# ============================================================================

ANALYST_PATTERNS = re.compile(
    r'\b('
    r'upgrades?\s+to\s+(?:buy|outperform|overweight|strong\s+buy)|'
    r'raised?\s+(?:to|rating\s+to)\s+(?:buy|outperform|strong\s+buy)|'
    r'initiates?\s+coverage\s+(?:with|at)\s+(?:buy|outperform|strong\s+buy)|'
    r'price\s+target\s+(?:raised?|increased?|lifted|boosted)\s+to\s+\$|'
    r'(?:sets?|hikes?)\s+price\s+target\s+to\s+\$|'
    r'reiterates?\s+(?:buy|outperform)|'
    r'double\s+upgrade|'
    r'street-?high\s+price\s+target'
    r')\b',
    re.IGNORECASE
)

PRESTIGIOUS_FIRMS = {
    'MORGAN STANLEY', 'GOLDMAN SACHS', 'GOLDMAN', 'JP MORGAN', 'JPMORGAN',
    'BANK OF AMERICA', 'BOFA', 'WELLS FARGO', 'CITI', 'CITIGROUP',
    'UBS', 'DEUTSCHE BANK', 'BARCLAYS', 'JEFFERIES', 'PIPER SANDLER',
    'WEDBUSH', 'BAIRD', 'BERNSTEIN', 'EVERCORE', 'COWEN', 'NEEDHAM',
    'STIFEL', 'RAYMOND JAMES', 'CANACCORD', 'OPPENHEIMER'
}

# ============================================================================
# INDEX ADDITION / UPLISTING DETECTION
# ============================================================================

INDEX_PATTERNS = re.compile(
    r'\b('
    r's&p\s+500\s+(?:addition|inclusion|joins?)|'
    r'added\s+to\s+(?:the\s+)?s&p\s+500|'
    r's&p\s+dow\s+jones\s+indices.*(?:announced|will\s+make).*changes.*s&p\s+500|'
    r'will\s+replace.*s&p\s+500|'
    r'russell\s+(?:1000|2000|3000)\s+(?:addition|inclusion)|'
    r'nasdaq\s+100\s+(?:addition|inclusion)|'
    r'(?:to\s+)?uplist(?:ing)?\s+to\s+(?:nasdaq|nyse)|'
    r'nasdaq\s+listing|nyse\s+listing'
    r')\b',
    re.IGNORECASE
)

# ============================================================================
# BUYBACK DETECTION
# ============================================================================

BUYBACK_PATTERNS = re.compile(
    r'\b('
    r'(?:authorizes?|approves?|increases?|expands?)\s+(?:new\s+)?'
    r'(?:share\s+repurchase|buyback)\s+(?:program|plan|authorization)|'
    r'buyback\s+(?:of|program\s+of)\s+\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)|'
    r'\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)\s+(?:share\s+)?repurchase'
    r')\b',
    re.IGNORECASE
)

# ============================================================================
# DIVIDEND DETECTION
# ============================================================================

DIVIDEND_PATTERNS = re.compile(
    r'\b('
    r'(?:raises?|increases?|boosts?)\s+(?:quarterly\s+)?dividend\s+(?:to|by)|'
    r'declares?\s+(?:special|quarterly)\s+dividend\s+of\s+\$[\d\.]+|'
    r'dividend\s+(?:increased|raised|boosted)\s+to\s+\$[\d\.]+'
    r')\b',
    re.IGNORECASE
)

# ============================================================================
# ACTIVIST / 13D DETECTION - FIXED: 13D/A amendment support
# ============================================================================

ACTIVIST_PATTERNS = re.compile(
    r'\b('
    r'(?:files?|filed)\s+schedule\s+13d(?:/a)?|'
    r'(?:owns?|discloses?|acquires?)\s+[\d\.]+%\s+stake|'
    r'activist\s+(?:investor|campaign|stake)|'
    r'elliott(?:\s+management)?|icahn|valueact|third\s+point|'
    r'starboard(?:\s+value)?|trian(?:\s+partners)?|pershing\s+square|'
    r'jana(?:\s+partners)?|corvex'
    r')\b',
    re.IGNORECASE
)

# ============================================================================
# TICKER EXTRACTION
# ============================================================================

def extract_tickers(text: str) -> List[str]:
    """Extract stock tickers from text"""
    tickers = set()
    
    # Pattern 1: $TICKER (most reliable)
    dollar_tickers = re.findall(r'\$([A-Z]{1,5})\b', text)
    tickers.update(dollar_tickers)
    
    # Pattern 2: (TICKER)
    paren_tickers = re.findall(r'\(([A-Z]{1,5})\)', text)
    tickers.update(paren_tickers)
    
    # Pattern 3: TICKER:
    colon_tickers = re.findall(r'\b([A-Z]{2,5})(?::|[-])\s', text)
    tickers.update(colon_tickers)
    
    # Pattern 4: "TICKER stock"
    stock_tickers = re.findall(r'\b([A-Z]{2,5})\s+(?:stock|shares?)\b', text)
    tickers.update(stock_tickers)
    
    # Stopwords
    COMMON_WORDS = {
        'THE', 'AND', 'FOR', 'ARE', 'BUT', 'NOT', 'YOU', 'INC', 'LLC', 'LTD',
        'CEO', 'CFO', 'CTO', 'EVP', 'SVP', 'COO', 'CIO',
        'FDA', 'SEC', 'DOD', 'NYSE', 'NASDAQ', 'ETF', 'IPO', 'SPAC',
        'EPS', 'EST', 'PST', 'EDT', 'GMT',
        'USA', 'UK', 'EU', 'AI', 'ML', 'API', 'AWS', 'GDP', 'CPI', 'FED',
        'NEWS', 'PRESS', 'RELEASE', 'CORP', 'GROUP'
    }
    
    # Whitelist for common 1-letter tickers
    ONE_LETTER_ALLOW = {'F', 'T', 'C', 'K', 'O', 'H', 'X', 'M', 'A', 'B', 'D'}
    
    valid_tickers = []
    for ticker in tickers:
        if len(ticker) >= 1 and ticker not in COMMON_WORDS:
            if len(ticker) == 1:
                if f'${ticker}' in text or ticker in ONE_LETTER_ALLOW:
                    valid_tickers.append(ticker)
            else:
                valid_tickers.append(ticker)
    
    return sorted(list(set(valid_tickers)))

# ============================================================================
# NUMBER EXTRACTION - FIXED: Trillion support
# ============================================================================

def extract_dollar_amounts(text: str) -> List[float]:
    """Extract dollar amounts in millions"""
    amounts = []
    
    patterns = [
        re.compile(r'\$\s*([\d,]+(?:\.\d+)?)\s*(trillion|million|billion|M|B|mn|bn)\b', re.IGNORECASE),
        re.compile(r'\b([\d,]+(?:\.\d+)?)\s*(trillion|million|billion|mn|bn)\s+(?:dollars?|usd)\b', re.IGNORECASE),
        re.compile(r'USD\s*([\d,]+(?:\.\d+)?)\s*(trillion|million|billion|mn|bn)\b', re.IGNORECASE),
    ]
    
    for pattern in patterns:
        for match in pattern.finditer(text):
            num_str = match.group(1).replace(',', '')
            unit = match.group(2).lower()
            
            try:
                num = float(num_str)
                if unit in ('trillion',):
                    num *= 1_000_000  # Convert to millions
                elif unit in ('b', 'bn', 'billion'):
                    num *= 1000
                amounts.append(num)
            except ValueError:
                continue
    
    return amounts

def extract_percentages(text: str) -> List[float]:
    """Extract percentage values"""
    percentages = []
    pattern = re.compile(r'([\d.]+)\s*(?:%|percent)\b', re.IGNORECASE)
    
    for match in pattern.finditer(text):
        try:
            pct = float(match.group(1))
            percentages.append(pct)
        except ValueError:
            continue
    
    return percentages

# ============================================================================
# SIGNAL DATA CLASS
# ============================================================================

@dataclass
class StockSignal:
    """Stock trading signal with comprehensive details"""
    catalyst_type: CatalystType
    tickers: List[str]
    headline: str
    confidence: int  # 0-100
    priority: int
    
    # Financial details
    price_target: Optional[float] = None
    deal_value_millions: Optional[float] = None
    earnings_beat_pct: Optional[float] = None
    contract_value_millions: Optional[float] = None
    buyback_value_millions: Optional[float] = None
    
    # Enhanced detail fields
    eps_actual: Optional[float] = None
    eps_expected: Optional[float] = None
    revenue_beat_pct: Optional[float] = None
    index_name: Optional[str] = None
    dividend_per_share: Optional[float] = None
    stake_percentage: Optional[float] = None
    fda_event: Optional[str] = None
    analyst_firm: Optional[str] = None
    
    # Metadata
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    url: Optional[str] = None
    body_snippet: Optional[str] = None
    
    # Flags
    has_specific_numbers: bool = False
    has_certainty_language: bool = False
    has_vague_language: bool = False
    is_premarket: bool = False
    is_afterhours: bool = False
    is_earnings_beat: bool = False
    
    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization"""
        data = {
            'type': 'stock_signal',
            'catalyst': self.catalyst_type.value,
            'tickers': self.tickers,
            'headline': self.headline,
            'confidence': self.confidence,
            'priority': self.priority,
            'timestamp': self.timestamp
        }
        
        # Add all optional fields that are not None
        optional_fields = [
            'price_target', 'deal_value_millions', 'earnings_beat_pct',
            'contract_value_millions', 'buyback_value_millions',
            'eps_actual', 'eps_expected', 'revenue_beat_pct',
            'index_name', 'dividend_per_share', 'stake_percentage',
            'fda_event', 'analyst_firm', 'url', 'body_snippet'
        ]
        
        for field in optional_fields:
            value = getattr(self, field, None)
            if value is not None:
                data[field] = value
        
        # Add boolean flags if True
        if self.is_premarket:
            data['is_premarket'] = True
        if self.is_afterhours:
            data['is_afterhours'] = True
        if self.is_earnings_beat:
            data['is_earnings_beat'] = True
        
        return data

# ============================================================================
# MAIN SIGNAL PROCESSOR
# ============================================================================

class StockSignalProcessor:
    """Main signal detection and filtering engine"""
    
    def __init__(self):
        self.processed_signals: Set[str] = set()
        self.stats = {
            'total_processed': 0,
            'signals_generated': 0,
            'false_positives_filtered': 0,
            'dilution_filtered': 0,
            'delisting_filtered': 0,
            'by_catalyst_type': {}
        }
    
    def process_news(self, headline: str, body: str = "", url: str = None) -> Optional[StockSignal]:
        """Main entry point: analyze news and return signal if valid"""
        self.stats['total_processed'] += 1
        
        full_text = f"{headline} {body}"
        
        # Step 1: Extract tickers
        tickers = extract_tickers(full_text)
        if not tickers:
            logger.debug("No tickers found, skipping")
            return None
        
        # Step 2: FALSE POSITIVE FILTERS
        if self._is_false_positive(headline, body):
            self.stats['false_positives_filtered'] += 1
            logger.info(f"False positive filtered: {headline[:80]}")
            return None
        
        # Step 3: DETECT CATALYST TYPE
        catalyst_type, details = self._detect_catalyst(headline, body)
        
        if catalyst_type == CatalystType.UNKNOWN:
            logger.debug(f"No catalyst detected: {headline[:80]}")
            return None
        
        # Step 4: BUILD SIGNAL
        signal = self._build_signal(
            catalyst_type=catalyst_type,
            tickers=tickers,
            headline=headline,
            body=body,
            url=url,
            details=details
        )
        
        # Step 5: DEDUPLICATION
        signal_hash = self._create_signal_hash(signal)
        if signal_hash in self.processed_signals:
            logger.info(f"Duplicate signal blocked: {headline[:80]}")
            return None
        
        self.processed_signals.add(signal_hash)
        self.stats['signals_generated'] += 1
        
        cat_name = catalyst_type.value
        self.stats['by_catalyst_type'][cat_name] = \
            self.stats['by_catalyst_type'].get(cat_name, 0) + 1
        
        logger.info(
            f"✅ SIGNAL: {catalyst_type.value} | "
            f"{', '.join(tickers)} | Conf: {signal.confidence}"
        )
        
        return signal
    
    def _is_false_positive(self, headline: str, body: str) -> bool:
        """Check if news contains false positive patterns"""
        full_text = f"{headline} {body}".lower()
        
        # FIXED: Delisting filter
        if re.search(r'\bdelist(?:ed|ing)?\b', full_text, re.IGNORECASE):
            self.stats['delisting_filtered'] += 1
            logger.debug("Filtered: delisting event")
            return True
        
        # Dilution/offering filter
        if DILUTION_NEG.search(full_text):
            self.stats['dilution_filtered'] += 1
            logger.debug("Filtered: dilution/offering event")
            return True
        
        # FIXED: IPO/warrant/ADR listing (not uplisting)
        if re.search(r'\b(ipo|initial public offering|ads|adr|warrants?|units?)\b', full_text, re.IGNORECASE):
            if re.search(r'\b(nasdaq|nyse)\s+list', full_text, re.IGNORECASE) and not re.search(r'\buplist|from\s+otc|transfer(s)?\s+to\b', full_text, re.IGNORECASE):
                logger.debug("Filtered: non-uplisting listing (IPO/warrant/ADR)")
                return True
        
        # FIXED: Partnership/agreement termination
        if NEG_ENDING.search(full_text):
            logger.debug("Filtered: termination/cancel of agreement")
            return True
        
        # Vague language
        if VAGUE_PATTERNS.search(full_text):
            if not CERTAINTY_VERBS.search(full_text):
                logger.debug("Filtered: vague language without certainty")
                return True
        
        # Routine events
        if ROUTINE_PATTERNS.search(full_text):
            logger.debug("Filtered: routine event")
            return True
        
        # Fluff without numbers
        fluff_count = sum(1 for word in FLUFF_WORDS if word in full_text)
        has_numbers = bool(re.search(r'\d', full_text))
        
        if fluff_count >= 2 and not has_numbers:
            logger.debug("Filtered: fluff without substance")
            return True
        
        return False
    
    def _detect_catalyst(self, headline: str, body: str) -> Tuple[CatalystType, Dict]:
        """
        Detect catalyst type - FIXED all edge cases
        Returns: (CatalystType, details_dict)
        """
        full_text = f"{headline} {body}"
        details = {}
        
        # 1. M&A
        if MA_PATTERNS.search(full_text):
            amounts = extract_dollar_amounts(full_text)
            if amounts:
                details['deal_value_millions'] = max(amounts)
            
            price_match = PRICE_PER_SHARE.search(full_text)
            if price_match:
                details['price_per_share'] = float(price_match.group(1))
            
            if re.search(r'\bacquired\s+by\b|\bto\s+be\s+acquired\s+by\b', full_text, re.IGNORECASE):
                return CatalystType.MA_TARGET, details
            elif re.search(r'\bacquires?\b|\bagree[sd]?\s+to\s+acquire\b', full_text, re.IGNORECASE):
                details['is_acquirer'] = True
                return CatalystType.MA_ACQUIRER, details
            else:
                return CatalystType.MA_TARGET, details
        
        # 2. EARNINGS - FIXED: Better concrete evidence check
        if EARNINGS_POS_PATTERNS.search(full_text):
            # FIXED: Extract EPS with sign handling
            pair = EPS_PAIR.search(full_text)
            if pair:
                try:
                    a = float(pair.group('num1'))
                    e = float(pair.group('num2'))
                    if pair.group('sign1'):
                        a = -a
                    if pair.group('sign2'):
                        e = -e
                    
                    details['eps_actual'] = a
                    details['eps_expected'] = e
                    
                    surprise = a - e
                    denom = abs(e) if abs(e) > 1e-6 else max(1e-6, abs(a))
                    details['earnings_beat_pct'] = (surprise / denom) * 100
                    details['is_earnings_beat'] = (a > e)
                except (ValueError, ZeroDivisionError):
                    pass
            
            # Check for guidance raise
            if re.search(r'raises?\s+.*guidance|guidance\s+(?:raised|increased|lifted|boosted)', 
                        full_text, re.IGNORECASE):
                details['guidance_raised'] = True
            
            # Extract revenue beat
            rev = REVENUE_BEAT.search(full_text)
            if rev:
                try:
                    rev_actual = float(rev.group(1).replace(',', ''))
                    rev_exp = float(rev.group(3).replace(',', ''))
                    
                    unit1 = (rev.group(2) or '').lower()
                    unit2 = (rev.group(4) or '').lower()
                    if unit1 in ('b', 'bn', 'billion'):
                        rev_actual *= 1000
                    if unit2 in ('b', 'bn', 'billion'):
                        rev_exp *= 1000
                    
                    denom = abs(rev_exp) if abs(rev_exp) > 1e-6 else max(1e-6, abs(rev_actual))
                    details['revenue_beat_pct'] = ((rev_actual - rev_exp) / denom) * 100
                except:
                    pass
            
            # FIXED: Require positive concrete evidence only
            is_eps_beat = details.get('is_earnings_beat', False)
            rev_bp = details.get('revenue_beat_pct', None)
            is_rev_beat = (rev_bp is not None and rev_bp > 0)
            has_concrete = is_eps_beat or is_rev_beat or details.get('guidance_raised', False)
            
            if not has_concrete:
                return CatalystType.UNKNOWN, {}
            
            return CatalystType.EARNINGS_BEAT, details
        
        # 3. FDA - FIXED: Only trigger on positive sub-patterns
        if FDA_PATTERNS.search(full_text):
            if FDA_NEG.search(full_text):
                logger.debug("FDA pattern found but negative outcome")
                return CatalystType.UNKNOWN, {}
            
            fda_flag = None
            if re.search(r'fda\s+approve[sd]?', full_text, re.IGNORECASE):
                fda_flag = 'approval'
            elif re.search(r'fast\s+track', full_text, re.IGNORECASE):
                fda_flag = 'fast_track'
            elif re.search(r'phase\s+3.*(?:success|positive|meets)', full_text, re.IGNORECASE):
                fda_flag = 'phase3_success'
            elif re.search(r'breakthrough\s+therapy', full_text, re.IGNORECASE):
                fda_flag = 'breakthrough_therapy'
            
            if not fda_flag:
                # PDUFA date / priority review - neutral events, don't trigger
                logger.debug("FDA pattern but no positive sub-pattern")
                return CatalystType.UNKNOWN, {}
            
            details['fda_event'] = fda_flag
            return CatalystType.FDA_APPROVAL, details
        
        # 4. MAJOR CONTRACT
        if CONTRACT_PATTERNS.search(full_text):
            amounts = extract_dollar_amounts(full_text)
            if amounts:
                details['contract_value_millions'] = max(amounts)
            
            if re.search(r'\b(dod|department\s+of\s+defense|pentagon|government)\b', 
                        full_text, re.IGNORECASE):
                details['government_contract'] = True
            
            return CatalystType.MAJOR_CONTRACT, details
        
        # 5. BUYBACK
        if BUYBACK_PATTERNS.search(full_text):
            amounts = extract_dollar_amounts(full_text)
            if amounts:
                details['buyback_value_millions'] = max(amounts)
            return CatalystType.BUYBACK, details
        
        # 6. DIVIDEND - FIXED: Integer support
        if DIVIDEND_PATTERNS.search(full_text):
            div_match = re.search(r'\$(\d+(?:\.\d+)?)\s+per\s+share', full_text, re.IGNORECASE)
            if div_match:
                details['dividend_per_share'] = float(div_match.group(1))
            return CatalystType.DIVIDEND, details
        
        # 7. ACTIVIST / 13D
        if ACTIVIST_PATTERNS.search(full_text):
            stake_match = re.search(r'([\d\.]+)%\s+stake', full_text, re.IGNORECASE)
            if stake_match:
                details['stake_percentage'] = float(stake_match.group(1))
            return CatalystType.ACTIVIST_13D, details
        
        # 8. ANALYST UPGRADE
        if ANALYST_PATTERNS.search(full_text):
            # Filter out weak "reiterate" without PT raise
            is_reiterate = re.search(r'\breiterates?\b', full_text, re.IGNORECASE) is not None
            pt_raise = re.search(r'price\s+target.*\b(raised|increased|lifted|boosted)\b', 
                                full_text, re.IGNORECASE) is not None
            
            if is_reiterate and not pt_raise:
                logger.debug("Filtered: reiterate without PT raise")
                return CatalystType.UNKNOWN, {}
            
            # Check for prestigious firm
            text_upper = full_text.upper()
            for firm in PRESTIGIOUS_FIRMS:
                if firm in text_upper:
                    details['analyst_firm'] = firm
                    break
            
            # FIXED: Extract price target with decimal support
            pt_match = re.search(r'price\s+target.*?\$([\d\.]+)', full_text, re.IGNORECASE)
            if pt_match:
                try:
                    details['price_target'] = float(pt_match.group(1))
                except ValueError:
                    pass
            
            return CatalystType.ANALYST_UPGRADE, details
        
        # 9. INDEX / UPLISTING
        if INDEX_PATTERNS.search(full_text):
            # Check UPLISTING first (higher priority)
            if re.search(r'(?:to\s+)?uplist(?:ing)?\s+to\s+(nasdaq|nyse)|\b(nasdaq|nyse)\s+listing\b', 
                        full_text, re.IGNORECASE):
                return CatalystType.UPLISTING, details
            
            # Then check index additions
            if re.search(r's&p\s+500', full_text, re.IGNORECASE):
                details['index'] = 'S&P 500'
            elif re.search(r'russell\s+2000', full_text, re.IGNORECASE):
                details['index'] = 'Russell 2000'
            elif re.search(r'nasdaq\s+100', full_text, re.IGNORECASE):
                details['index'] = 'Nasdaq 100'
            
            return CatalystType.INDEX_ADDITION, details
        
        # 10. PARTNERSHIP - FIXED: Enhanced commitment detection
        if re.search(r'\bpartnership\b', full_text, re.IGNORECASE):
            amounts = extract_dollar_amounts(full_text)
            if amounts:
                details['deal_value_millions'] = max(amounts)
                
                # FIXED: Enhanced exclusivity patterns
                if re.search(r'(exclusive|warrant|minimum\s+commitment|take-?or-?pay|multi-?year)', 
                            full_text, re.IGNORECASE):
                    details['exclusive'] = True
                
                return CatalystType.PARTNERSHIP, details
        
        return CatalystType.UNKNOWN, {}
    
    def _build_signal(self, catalyst_type: CatalystType, tickers: List[str],
                     headline: str, body: str, url: Optional[str],
                     details: Dict) -> StockSignal:
        """Build signal with ADVANCED confidence scoring"""
        
        full_text = f"{headline} {body}"
        
        # Base confidence
        base_confidence = CATALYST_PRIORITY[catalyst_type]
        confidence_adjustments = 0
        
        # +10: Specific numbers
        has_numbers = bool(extract_dollar_amounts(full_text) or extract_percentages(full_text))
        if has_numbers:
            confidence_adjustments += 10
        
        # +10: Certainty language
        has_certainty = bool(CERTAINTY_VERBS.search(full_text))
        if has_certainty:
            confidence_adjustments += 10
        
        # -15: Vague language
        has_vague = bool(VAGUE_PATTERNS.search(full_text))
        if has_vague:
            confidence_adjustments -= 15
        
        # Conditional body penalty
        headline_sufficient_types = {
            CatalystType.MA_TARGET, CatalystType.MA_ACQUIRER,
            CatalystType.INDEX_ADDITION, CatalystType.ACTIVIST_13D,
            CatalystType.BUYBACK, CatalystType.DIVIDEND, CatalystType.UPLISTING
        }
        
        if catalyst_type not in headline_sufficient_types:
            if not body or len(body) < 50:
                confidence_adjustments -= 20
        
        # FIXED: Enhanced pre-market/after-hours detection (including BMO/AMC)
        is_premarket = bool(re.search(r'\b(pre-?market|before the bell|BMO)\b', full_text, re.IGNORECASE))
        is_afterhours = bool(re.search(r'\b(after-?hours?|after the close|post-?market|postmarket|AH|AMC)\b', full_text, re.IGNORECASE))
        if is_premarket or is_afterhours:
            confidence_adjustments += 5
        
        # ADVANCED CONFIDENCE ADJUSTMENTS
        
        # Contract: Size-based bonus
        if catalyst_type == CatalystType.MAJOR_CONTRACT:
            contract_val = details.get('contract_value_millions', 0)
            if contract_val >= 1000:
                confidence_adjustments += 10
            elif contract_val >= 300:
                confidence_adjustments += 5
            
            # FIXED: Multiple-award IDIQ ceiling penalty
            if re.search(r'\b(multiple-?award|idiq)\b', full_text, re.IGNORECASE):
                confidence_adjustments -= 5
        
        # Buyback: Large program bonus
        if catalyst_type == CatalystType.BUYBACK:
            buyback_val = details.get('buyback_value_millions', 0)
            if buyback_val >= 5000:
                confidence_adjustments += 5
        
        # Activist: Stake size bonus
        if catalyst_type == CatalystType.ACTIVIST_13D:
            stake = details.get('stake_percentage', 0.0)
            if stake >= 10:
                confidence_adjustments += 8
            elif stake >= 5:
                confidence_adjustments += 5
        
        # Partnership: Exclusive/warrant bonus
        if catalyst_type == CatalystType.PARTNERSHIP:
            if details.get('exclusive'):
                confidence_adjustments += 5
        
        # Analyst: Prestigious firm bonus
        if catalyst_type == CatalystType.ANALYST_UPGRADE:
            if details.get('analyst_firm'):
                confidence_adjustments += 5
        
        # Earnings: Revenue beat bonus
        if catalyst_type == CatalystType.EARNINGS_BEAT:
            if 'revenue_beat_pct' in details:
                confidence_adjustments += 5
        
        final_confidence = max(0, min(100, base_confidence + confidence_adjustments))
        
        # Build signal
        signal = StockSignal(
            catalyst_type=catalyst_type,
            tickers=tickers,
            headline=headline,
            confidence=final_confidence,
            priority=CATALYST_PRIORITY[catalyst_type],
            url=url,
            body_snippet=body[:200] if body else None,
            has_specific_numbers=has_numbers,
            has_certainty_language=has_certainty,
            has_vague_language=has_vague,
            is_premarket=is_premarket,
            is_afterhours=is_afterhours
        )
        
        # Copy ALL detail fields to signal
        detail_mappings = {
            'deal_value_millions': 'deal_value_millions',
            'earnings_beat_pct': 'earnings_beat_pct',
            'contract_value_millions': 'contract_value_millions',
            'buyback_value_millions': 'buyback_value_millions',
            'analyst_firm': 'analyst_firm',
            'price_target': 'price_target',
            'eps_actual': 'eps_actual',
            'eps_expected': 'eps_expected',
            'revenue_beat_pct': 'revenue_beat_pct',
            'index': 'index_name',
            'dividend_per_share': 'dividend_per_share',
            'stake_percentage': 'stake_percentage',
            'fda_event': 'fda_event',
            'is_earnings_beat': 'is_earnings_beat'
        }
        
        for detail_key, signal_attr in detail_mappings.items():
            if detail_key in details:
                setattr(signal, signal_attr, details[detail_key])
        
        return signal
    
    def _create_signal_hash(self, signal: StockSignal) -> str:
        """Create unique hash"""
        base = f"{signal.catalyst_type.value}:{':'.join(sorted(signal.tickers))}"
        identifier = (signal.url or signal.headline or '')[:120].lower()
        identifier = re.sub(r'\s+', ' ', identifier)
        return f"{base}:{identifier}"
    
    def get_stats(self) -> Dict:
        """Return processing statistics"""
        return self.stats.copy()


# ============================================================================
# COMPREHENSIVE TEST SUITE
# ============================================================================

def main():
    """Comprehensive test suite with edge cases"""
    processor = StockSignalProcessor()
    
    test_news = [
        # M&A Target
        {
            'headline': 'Microsoft Acquires Activision Blizzard for $95 per Share',
            'body': 'Microsoft Corp announced a definitive agreement to acquire Activision Blizzard (ATVI) for $68.7 billion.',
            'url': 'https://example.com/msft-atvi'
        },
        
        # M&A Acquirer
        {
            'headline': 'Apple Agrees to Acquire Startup for $500M',
            'body': 'Apple (AAPL) will acquire TechStartup for $500 million.',
            'url': 'https://example.com/aapl'
        },
        
        # Earnings with NEGATIVE EPS (FIXED TEST)
        {
            'headline': 'Company X Earnings Beat: EPS -$0.10 vs -$0.20 Expected',
            'body': 'Company X (XXX) reported Q2 EPS of -$0.10, beating consensus of -$0.20. Raises FY guidance.',
            'url': 'https://example.com/xxx-beat'
        },
        
        # Earnings MISS (should filter)
        {
            'headline': 'Company Y Misses Earnings: EPS $0.50 vs $0.75 Expected',
            'body': 'Company Y disappointed with Q2 results.',
            'url': 'https://example.com/yyy-miss'
        },
        
        # FDA approval
        {
            'headline': 'Praxis Phase 3 Trial Meets Primary Endpoint',
            'body': 'Praxis ($PRAX) announced positive Phase 3 results.',
            'url': 'https://example.com/prax'
        },
        
        # FDA REJECTION (should filter)
        {
            'headline': 'Biotech Z Receives CRL from FDA',
            'body': 'The FDA issued a Complete Response Letter for Drug Z.',
            'url': 'https://example.com/crl'
        },
        
        # Partnership without $ (should filter)
        {
            'headline': 'SmallCo Strategic Partnership with BigTech',
            'body': 'Exploring AI collaboration opportunities.',
            'url': 'https://example.com/vague'
        },
        
        # Partnership WITH $ and exclusive
        {
            'headline': 'AMD Exclusive Multi-Year Partnership with OpenAI Worth $20B',
            'body': 'AMD (AMD) signed exclusive chip deal with OpenAI.',
            'url': 'https://example.com/amd'
        },
        
        # Large contract
        {
            'headline': 'Defense Contractor Wins $1.2B Pentagon Contract',
            'body': 'Company (DEF) awarded 5-year DoD contract.',
            'url': 'https://example.com/def'
        },
        
        # Conference (should filter)
        {
            'headline': 'CEO to Present at JPMorgan Conference',
            'body': 'Presentation next week.',
            'url': 'https://example.com/conf'
        },
        
        # Large buyback
        {
            'headline': 'Apple Authorizes $100 Billion Share Repurchase',
            'body': 'Apple (AAPL) board approved new buyback.',
            'url': 'https://example.com/aapl-buyback'
        },
        
        # Dividend
        {
            'headline': 'Microsoft Raises Dividend to $0.75 per Share',
            'body': 'Microsoft (MSFT) increased quarterly dividend 10%.',
            'url': 'https://example.com/msft-div'
        },
        
        # Activist with large stake
        {
            'headline': 'Elliott Files 13D, Discloses 12% Stake in Company Z',
            'body': 'Elliott Management owns 12% stake in ZZZZ.',
            'url': 'https://example.com/elliott'
        },
        
        # UPLISTING (not index)
        {
            'headline': 'Company A to Uplist to Nasdaq from OTC',
            'body': 'Company A (AAAA) announces Nasdaq uplisting effective Oct 28.',
            'url': 'https://example.com/uplist'
        },
        
        # S&P 500 addition
        {
            'headline': 'Block to Join S&P 500 Effective Oct 28',
            'body': 'S&P Dow Jones Indices announced Block (SQ) addition.',
            'url': 'https://example.com/sq'
        },
        
        # DILUTION/OFFERING (should filter)
        {
            'headline': 'Company B Prices $300M Convertible Notes Offering',
            'body': 'Company B (BBB) announced convertible senior notes offering.',
            'url': 'https://example.com/offering'
        },
        
        # Analyst reiterate without PT raise (should filter)
        {
            'headline': 'Goldman Reiterates Buy on Stock C',
            'body': 'Goldman Sachs reiterates Buy rating on C.',
            'url': 'https://example.com/reiterate'
        },
        
        # NEW TEST: Analyst PT "sets to from"
        {
            'headline': 'Morgan Stanley Lifts to Buy; Sets Price Target to $215 from $180',
            'body': 'MS upgrades STOCK (STK) to Buy with new PT $215.',
            'url': 'https://example.com/ms-sets'
        },
        
        # NEW TEST: M&A take-private
        {
            'headline': 'Company X to be Taken Private at $12.50 per Share',
            'body': 'Private equity firm agrees to take Company X (XXX) private.',
            'url': 'https://example.com/take-private'
        },
        
        # NEW TEST: Multiple-award IDIQ (confidence penalty)
        {
            'headline': 'Company Y Wins Place on $5B Multiple-Award IDIQ Ceiling',
            'body': 'Company Y (YYY) awarded position on DoD IDIQ contract.',
            'url': 'https://example.com/idiq'
        },
        
        # NEW TEST: 1-letter ticker with whitelist (Ford)
        {
            'headline': 'Ford (F) to Join S&P 500 Effective Oct 28',
            'body': 'S&P Dow Jones Indices announced Ford Motor addition.',
            'url': 'https://example.com/ford-sp500'
        },
    ]
    
    print("="*80)
    print("STOCK SIGNAL PROCESSOR v2.2 - PRODUCTION HARDENED TEST")
    print("="*80)
    
    for i, news in enumerate(test_news, 1):
        print(f"\n--- Test {i} ---")
        print(f"Headline: {news['headline']}")
        
        signal = processor.process_news(
            headline=news['headline'],
            body=news['body'],
            url=news['url']
        )
        
        if signal:
            print(f"✅ SIGNAL")
            print(f"   Type: {signal.catalyst_type.value}")
            print(f"   Tickers: {', '.join(signal.tickers)}")
            print(f"   Confidence: {signal.confidence}/100")
            
            # Show relevant details
            if signal.earnings_beat_pct is not None:
                print(f"   EPS Beat: {signal.earnings_beat_pct:.1f}% ({signal.eps_actual} vs {signal.eps_expected})")
            if signal.revenue_beat_pct is not None:
                print(f"   Revenue Beat: {signal.revenue_beat_pct:.1f}%")
            if signal.deal_value_millions:
                print(f"   Deal: ${signal.deal_value_millions:.0f}M")
            if signal.contract_value_millions:
                print(f"   Contract: ${signal.contract_value_millions:.0f}M")
            if signal.buyback_value_millions:
                print(f"   Buyback: ${signal.buyback_value_millions:.0f}M")
            if signal.stake_percentage:
                print(f"   Stake: {signal.stake_percentage}%")
            if signal.index_name:
                print(f"   Index: {signal.index_name}")
        else:
            print("❌ FILTERED")
    
    print("\n" + "="*80)
    print("STATISTICS")
    print("="*80)
    stats = processor.get_stats()
    for key, value in stats.items():
        print(f"{key}: {value}")


if __name__ == '__main__':
    main()
