"""
Regex patterns and constants for signal detection.
All patterns are pre-compiled for performance.
"""

import re
from typing import Set


# ============================================================================
# FALSE POSITIVE FILTERS
# ============================================================================

# Vague language patterns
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

# Dilution / Offering (NEGATIVE)
DILUTION_PATTERNS = re.compile(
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

# Partnership/agreement termination (NEGATIVE)
TERMINATION_PATTERNS = re.compile(
    r'\b(terminates?|ends?|cancels?|ceases?|not\s+renewed|will\s+not\s+renew|expires?)\s+'
    r'(?:partnership|agreement|contract)\b',
    re.IGNORECASE
)

# Superlatives without substance
FLUFF_WORDS: Set[str] = {
    'groundbreaking', 'revolutionary', 'innovative', 'leading-edge',
    'best-in-class', 'world-class', 'cutting-edge', 'game-changing'
}

# Routine non-material events
ROUTINE_PATTERNS = re.compile(
    r'\b('
    r'conference|webinar|presentation|panel|exhibit|trade show|'
    r'awards?|recognition|rebrands?|logo|website launch|'
    r'appoints? .{3,30} to board(?!.*(?:ceo|cfo|president|chairman))|'
    # Routine hiring / staffing PRs (often non-material, high false-positive rate)
    r'(?:has\s+)?joined\s+the\s+firm\s+as|'
    r'joins?\s+the\s+firm\s+as|'
    r'appointed\s+as\s+(?:a\s+)?(?:managing\s+director|director|vp|vice\s+president)|'
    r'named\s+(?:as\s+)?(?:a\s+)?(?:managing\s+director|director|vp|vice\s+president)'
    r')\b',
    re.IGNORECASE
)

# Strong certainty language
CERTAINTY_PATTERNS = re.compile(
    r'\b('
    r'completed|closed|received|approved|launched|signed definitive|'
    r'announced acquisition of|acquired|purchased|awarded|won contract|'
    r'reported earnings|beat estimates|raises? guidance|'
    r'executes?|enters into|finalized|effective|commenced|secures?'
    r')\b',
    re.IGNORECASE
)

# "Why X is trading higher/lower" - price move already happened, not actionable
# These headlines explain past moves, not announcing new catalysts
WHY_TRADING_PATTERNS = re.compile(
    r'\b('
    # "Why XYZ is trading higher/lower today"
    r'why\s+\w+\s+(?:stock\s+)?(?:is|are)\s+(?:trading\s+)?(?:higher|lower|up|down)|'
    # "Why XYZ stock is moving/surging"
    r'why\s+\w+\s+(?:stock\s+)?(?:is|are)\s+(?:moving|surging|plunging|falling|rising|dropping)|'
    # "Here's why XYZ is up/down"
    r"here'?s?\s+why\s+\w+\s+(?:stock\s+)?(?:is|are)\s+(?:up|down|higher|lower|moving|surging)|"
    # "Reason(s) XYZ (stock) is moving higher"
    r'reasons?\s+(?:why\s+)?\w+\s+(?:stock\s+)?(?:is|are)\s+(?:trading\s+)?(?:higher|lower|up|down|moving)|'
    # "What's moving/driving XYZ stock"
    r"what(?:'?s?|\s+is)\s+(?:moving|driving|behind)\s+\w+\s+(?:stock|shares?)|"
    # "XYZ stock: Why it's moving"
    r'\w+\s+stock:?\s+why\s+it\'?s?\s+(?:moving|up|down|higher|lower)'
    r')\b',
    re.IGNORECASE
)


# ============================================================================
# M&A DETECTION
# ============================================================================

# Speculative M&A language - these should NOT trigger M&A signals
# Used in ma_detector.py to filter out speculative news
MA_SPECULATIVE_PATTERNS = re.compile(
    r'\b('
    r'(?:could|may|might|would|should|can)\s+(?:be\s+)?acquired|'
    r'(?:could|may|might|would|should|can)\s+(?:be\s+)?(?:bought|purchased|sold)|'
    r'(?:could|may|might|would|should|can)\s+acquire|'
    r'support(?:s|ing)?\s+(?:purchase|acquisition)\s+of|'
    r'signal(?:s|ing)?\s+(?:he|she|they)\s+would\s+support|'
    r'is\s+president\s+signal(?:ing)?'
    r')\b',
    re.IGNORECASE
)

MA_PATTERNS = re.compile(
    r'\b('
    r'acquired?\s+(?:by|for)|buyout|takeover|merger|merges?\s+with|'
    r'acquisition\s+(?:of|by|at)|'
    r'(?:go|going)\s+private|take[ns]?-?\s?private|'
    r'business\s+combination|'
    r'definitive\s+agreement\s+to\s+(?:acquire|be\s+acquired)|'
    r'offer\s+to\s+acquire|purchase\s+price\s+of\s+\$|'
    r'\$[\d.]+\s+(?:per\s+share|billion\s+acquisition)|'
    r'agrees?\s+to\s+(?:acquire|be\s+acquired)|'
    # "To Acquire X For $Y" format (Benzinga style)
    r'to\s+acquire\s+\w+.*?for\s+\$[\d\.]+|'
    r'will\s+acquire\s+\w+|'
    r'acquires?\s+\w+\s+for\s+\$'
    r')\b',
    re.IGNORECASE
)

MA_TARGET_PATTERNS = re.compile(
    r'\b('
    # Definitive target language
    r'(?:will\s+be|is\s+being|has\s+been|to\s+be)\s+acquired\s+by|'
    r'being\s+acquired\s+by|'
    r'acquired\s+by\s+\w+\s+(?:for|at|in)\s+(?:a\s+)?\$|'  # "acquired by X for $Y"
    r'taken\s+private\s+by|'
    r'definitive\s+agreement\s+to\s+be\s+acquired|'
    r'agrees?\s+to\s+be\s+acquired\s+by|'
    r'will\s+be\s+(?:bought|purchased)\s+by'
    r')\b',
    re.IGNORECASE
)

MA_ACQUIRER_PATTERNS = re.compile(
    r'\b('
    r'acquires?|'
    r'agree[sd]?\s+to\s+acquire|'
    r'to\s+acquire|'
    r'acquisition\s+of|'
    r'announces?\s+acquisition\s+of'
    r')\b',
    re.IGNORECASE
)

PRICE_PER_SHARE_PATTERN = re.compile(
    r'\$(\d+(?:\.\d+)?)\s+per\s+share',
    re.IGNORECASE
)


# ============================================================================
# EARNINGS DETECTION
# ============================================================================

EARNINGS_POSITIVE_PATTERNS = re.compile(
    r'\b('
    r'earnings?\s+(?:beat|surprise)|'
    # Original patterns
    r'beat[s]?\s+estimates?|topp?ed\s+estimates?|crushed?\s+estimates?|'
    r'smashed\s+estimates?|blew\s+past\s+estimates?|'
    # Benzinga format: "EPS $X Beats $Y Estimate" - number between beats and estimate
    r'eps\s+\$?[\d\.]+\s+beats?\s+\$?[\d\.]+\s+estimate|'
    # Guidance patterns
    r'raises?\s+(?:full-?year|annual|fy\d{4}|\bfy\b)\s+guidance|'
    r'guidance\s+(?:raised|increased|lifted|boosted)|'
    r'sees\s+(?:stronger|higher)\s+(?:revenue|earnings|profit)'
    r')\b',
    re.IGNORECASE
)

# EPS extraction with sign handling
# Supports: "EPS $3.06 vs $2.64", "EPS $3.06 Beats $2.64 Estimate"
EPS_PAIR_PATTERN = re.compile(
    r'eps(?:\s+of)?\s*(?P<sign1>[-])?\$?\s*(?P<num1>[\d\.]+)\s*(?:,|;)?\s*'
    r'(?:vs\.?|versus|compared to|against|beats?|topped?|exceeded?)\s*(?P<sign2>[-])?\$?\s*(?P<num2>[\d\.]+)\s*'
    r'(?:expected|consensus|estimate|forecast)?',
    re.IGNORECASE
)

# Revenue beat pattern
REVENUE_BEAT_PATTERN = re.compile(
    r'revenue\s+of\s+\$?([\d,\.]+)\s*(million|billion|M|B|bn|mn)?.*'
    r'(?:vs\.?|versus|expected|consensus)\s*\$?([\d,\.]+)\s*(million|billion|M|B|bn|mn)?',
    re.IGNORECASE
)

# Benzinga format: "Sales $93.220M Beats/Miss $93.233M Estimate"
# Captures: actual value, unit, beat/miss indicator, expected value, unit
SALES_RESULT_PATTERN = re.compile(
    r'(?:sales|revenue)\s+\$?([\d,\.]+)\s*(million|billion|M|B|bn|mn)?\s+'
    r'(beats?|miss(?:es)?|topped?|fell\s+short)\s+'
    r'\$?([\d,\.]+)\s*(million|billion|M|B|bn|mn)?\s*(?:estimate)?',
    re.IGNORECASE
)

GUIDANCE_RAISE_PATTERN = re.compile(
    r'raises?\s+.*guidance|guidance\s+(?:raised|increased|lifted|boosted)',
    re.IGNORECASE
)


# ============================================================================
# FDA / BIOTECH DETECTION
# ============================================================================

FDA_POSITIVE_PATTERNS = re.compile(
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

FDA_NEGATIVE_PATTERNS = re.compile(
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

# FDA sub-patterns for detail extraction
FDA_APPROVAL_PATTERN = re.compile(r'fda\s+approve[sd]?', re.IGNORECASE)
FDA_FAST_TRACK_PATTERN = re.compile(r'fast\s+track', re.IGNORECASE)
FDA_PHASE3_SUCCESS_PATTERN = re.compile(r'phase\s+3.*(?:success|positive|meets)', re.IGNORECASE)
FDA_BREAKTHROUGH_PATTERN = re.compile(r'breakthrough\s+therapy', re.IGNORECASE)

# FDA Actual Approval (strong signal) vs Designation (weaker signal)
FDA_ACTUAL_APPROVAL_PATTERNS = re.compile(
    r'\b('
    r'fda\s+approve[sd]?|'
    r'receives?\s+fda\s+approval|'
    r'nda\s+approval|bla\s+approval|'
    r'fda\s+grants?\s+(?:full\s+)?approval'
    r')\b',
    re.IGNORECASE
)

# FDA Trial/Study Design Approvals - NOT actual drug/device approvals (false positive filter)
# These are procedural regulatory steps, not market-moving approval events
# Examples: "FDA approved the trial design", "FDA approved the BENEFIT-HF trial design"
FDA_TRIAL_DESIGN_APPROVAL_PATTERNS = re.compile(
    r'\b('
    # "FDA approved the [NAME] trial/study design" - allows study names between
    r'fda\s+approve[sd]?\s+(?:the\s+)?(?:\S+\s+)?(?:trial|study|protocol)\s+design|'
    # "FDA approved the trial/study" directly
    r'fda\s+approve[sd]?\s+(?:the\s+)?(?:trial|study|protocol|ind|investigational)\b|'
    # "trial/study was approved by FDA"
    r'(?:trial|study|protocol)\s+(?:design\s+)?(?:was\s+)?(?:approved|cleared)\s+by\s+(?:the\s+)?fda|'
    # "FDA cleared/accepted the trial/study/IND"
    r'fda\s+(?:has\s+)?(?:cleared|accepted|allowed)\s+(?:the\s+)?(?:\S+\s+)?(?:trial|study|ind|protocol)'
    r')\b',
    re.IGNORECASE
)

# FDA Designations (not actual approval - lower reliability)
FDA_DESIGNATION_PATTERNS = re.compile(
    r'\b('
    r'breakthrough\s+therapy\s+designation|'
    r'fast\s+track\s+designation|'
    r'orphan\s+drug\s+(?:designation|status)|'
    r'priority\s+review\s+(?:designation|status)|'
    r'receives?\s+(?:fda\s+)?(?:breakthrough|fast\s+track|orphan|priority)\s+(?:therapy\s+)?designation|'
    r'(?:grants?|receives?)\s+(?:breakthrough|fast\s+track)\s+(?:therapy\s+)?(?:designation|status)'
    r')\b',
    re.IGNORECASE
)


# ============================================================================
# CLINICAL TRIAL POSITIVE (Phase 2/3 success, endpoints met)
# ============================================================================

CLINICAL_POSITIVE_PATTERNS = re.compile(
    r'\b('
    # Phase success patterns
    r'phase\s+(?:2b?|3[ab]?|ii[ab]?|iii[ab]?)\s+(?:trial\s+)?(?:success|positive|met|meets)|'
    r'positive\s+phase\s+(?:2|3|ii|iii)|'
    # Endpoint patterns
    r'(?:meets?|met|achieved?)\s+(?:its\s+)?(?:primary|co-primary|key\s+secondary)\s+endpoint|'
    r'primary\s+(?:and\s+(?:key\s+)?secondary\s+)?endpoints?\s+(?:met|achieved|reached)|'
    # Results patterns
    r'positive\s+(?:top-?line|pivotal|late-?stage)\s+(?:data|results?)|'
    r'statistically\s+significant\s+(?:improvement|results?|efficacy)|'
    # Specific trial language
    r'(?:trial|study)\s+(?:met|achieved|reached)\s+(?:its\s+)?(?:primary|key)'
    r')\b',
    re.IGNORECASE
)

# Negative clinical patterns (to exclude)
CLINICAL_NEGATIVE_PATTERNS = re.compile(
    r'\b('
    r'(?:did\s+not|failed?\s+to)\s+meet|'
    r'missed?\s+(?:primary\s+)?endpoint|'
    r'(?:trial|study)\s+(?:failed?|halted|stopped|discontinued)|'
    r'negative\s+(?:data|results?|outcome)'
    r')\b',
    re.IGNORECASE
)


# ============================================================================
# M&A RUMOR DETECTION (speculative, not confirmed)
# ============================================================================

MA_RUMOR_PATTERNS = re.compile(
    r'\b('
    # "In talks" patterns
    r'(?:in|holds?|holding)\s+(?:talks?|discussions?|negotiations?)\s+(?:to|with|about|for|over)\s+(?:acquire|buy|merge|sell)|'
    r'(?:talks?|discussions?|negotiations?)\s+(?:to|about|for)\s+(?:acquire|buy|merge|potential\s+(?:sale|deal))|'
    # "Reportedly" patterns
    r'reportedly\s+(?:in\s+talks?|exploring|considering|weighing)\s+(?:acquisition|merger|sale|deal)|'
    r'(?:sources?\s+say|according\s+to\s+sources?|people\s+familiar).*(?:acquire|merger|acquisition|deal)|'
    # "Exploring/considering" patterns
    r'(?:exploring|considering|weighing|evaluating)\s+(?:a\s+)?(?:potential\s+)?(?:acquisition|merger|sale|deal|offer)|'
    r'(?:mulls?|mulling|eyes?|eyeing)\s+(?:acquisition|merger|takeover|deal)|'
    # "Could/may" patterns
    r'(?:could|may|might)\s+(?:be\s+)?(?:acquired|sold|bought|merge)|'
    # WSJ/Bloomberg style
    r'(?:said\s+to\s+be|is\s+said\s+to\s+be)\s+(?:in\s+talks?|exploring|considering)'
    r'|'
    # Headlines like "Potential ... deal" / "Superdeal"
    r'potential\s+(?:acquisition|merger|deal|takeover|buyout|superdeal)|'
    r'possible\s+(?:acquisition|merger|deal|takeover|buyout)|'
    r'superdeal|mega\s+deal'
    r')\b',
    re.IGNORECASE
)


# ============================================================================
# BUYBACK NEGATIVE GUIDANCE (filter for buyback with bad news)
# ============================================================================

GUIDANCE_NEGATIVE_PATTERNS = re.compile(
    r'\b('
    # Guidance cuts
    r'(?:cuts?|lowers?|reduces?|slashes?)\s+(?:full-?year|annual|quarterly|fy\d{4})?\s*(?:guidance|outlook|forecast|expectations?)|'
    r'(?:guidance|outlook|forecast)\s+(?:cut|lowered|reduced|slashed)|'
    # Profitability delays
    r'(?:delays?|pushes?\s+back|extends?)\s+(?:profitability|break-?even|profit\s+target)|'
    r'(?:profitability|break-?even)\s+(?:delayed|pushed\s+back|extended)|'
    # Revenue/earnings misses in same release
    r'(?:revenue|earnings|eps)\s+(?:miss(?:es)?|below|short\s+of)|'
    r'(?:misses?|missed)\s+(?:revenue|earnings|eps)\s+(?:estimates?|expectations?)|'
    # Margin compression
    r'(?:margin|margins)\s+(?:pressure|compression|decline|squeeze)|'
    # Cost increases
    r'(?:higher|increased|rising)\s+(?:costs?|expenses?|investments?)\s+(?:expected|forecast|projected)'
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

GOVERNMENT_CONTRACT_PATTERN = re.compile(
    r'\b(dod|department\s+of\s+defense|pentagon|government)\b',
    re.IGNORECASE
)

IDIQ_PATTERN = re.compile(r'\b(multiple-?award|idiq)\b', re.IGNORECASE)


# ============================================================================
# ANALYST UPGRADE DETECTION
# ============================================================================

ANALYST_PATTERNS = re.compile(
    r'\b('
    r'upgrades?\s+to\s+(?:buy|outperform|overweight|strong\s+buy)|'
    r'raised?\s+(?:to|rating\s+to)\s+(?:buy|outperform|strong\s+buy)|'
    r'initiates?\s+coverage\s+(?:with|at)\s+(?:buy|outperform|strong\s+buy)|'
    r'initiates?\s+coverage\s+on.{0,80}?\b(?:buy|outperform|strong\s+buy)\b|'
    r'price\s+target\s+(?:raised?|increased?|lifted|boosted)\s+to\s+\$|'
    r'(?:sets?|hikes?)\s+price\s+target\s+to\s+\$|'
    r'reiterates?\s+(?:buy|outperform)|'
    r'double\s+upgrade|'
    r'street-?high\s+price\s+target'
    r')\b',
    re.IGNORECASE
)

REITERATE_PATTERN = re.compile(r'\breiterates?\b', re.IGNORECASE)
PT_RAISE_PATTERN = re.compile(
    r'price\s+target.*\b(raised|increased|lifted|boosted)\b',
    re.IGNORECASE
)
PRICE_TARGET_EXTRACT_PATTERN = re.compile(
    r'price\s+target.*?\$([\d\.]+)',
    re.IGNORECASE
)

# Prestigious analyst firms
PRESTIGIOUS_FIRMS: Set[str] = {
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
    r'nasdaq[-\s]+100\s+(?:addition|inclusion)|'
    r'(?:to\s+)?join\s+nasdaq[-\s]+100\s+index|'
    r'(?:to\s+)?uplist(?:ing)?\s+to\s+(?:nasdaq|nyse)|'
    r'nasdaq\s+listing|nyse\s+listing'
    r')\b',
    re.IGNORECASE
)

UPLISTING_PATTERN = re.compile(
    r'(?:to\s+)?uplist(?:ing)?\s+to\s+(nasdaq|nyse)|\b(nasdaq|nyse)\s+listing\b',
    re.IGNORECASE
)


# ============================================================================
# BUYBACK DETECTION
# ============================================================================

BUYBACK_PATTERNS = re.compile(
    r'\b('
    r'(?:authorizes?|approves?|increases?|expands?)\s+(?:new\s+)?'
    r'(?:share\s+repurchase|stock\s+repurchase|buyback)\s+(?:program|plan|authorization)|'
    # "Authorizes $70 Billion Share/Stock Repurchase Program"
    r'(?:authorizes?|approves?)\s+\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)\s+(?:share\s+|stock\s+)?repurchase|'
    r'buyback\s+(?:of|program\s+of)\s+\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)|'
    r'\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)\s+(?:share\s+|stock\s+)?repurchase|'
    # "Expands Buyback Program By $X"
    r'(?:expands?|increases?)\s+buyback\s+(?:program\s+)?by\s+\$[\d,\.]+'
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

DIVIDEND_PER_SHARE_PATTERN = re.compile(
    r'\$(\d+(?:\.\d+)?)\s+per\s+share',
    re.IGNORECASE
)


# ============================================================================
# ACTIVIST / 13D DETECTION
# ============================================================================

ACTIVIST_PATTERNS = re.compile(
    r'\b('
    r'(?:files?|filed)\s+schedule\s+13d(?:/a)?|'
    r'schedule\s+13d(?:/a)?\s+filing|'
    r'activist\s+(?:investor|campaign|stake)|'
    r'elliott(?:\s+management)?|icahn|valueact|third\s+point|'
    r'starboard(?:\s+value)?|trian(?:\s+partners)?|pershing\s+square|'
    r'jana(?:\s+partners)?|corvex'
    r')\b',
    re.IGNORECASE
)

STAKE_PERCENTAGE_PATTERN = re.compile(
    r'([\d\.]+)%\s+stake',
    re.IGNORECASE
)


# ============================================================================
# PARTNERSHIP DETECTION
# ============================================================================

# Partnership announcement patterns - requires action verbs indicating NEW partnership
# Avoids false positives from mentions of existing/historical partnerships
PARTNERSHIP_PATTERNS = re.compile(
    r'\b('
    # Active partnership announcements
    r'(?:announces?|enters?|signs?|forms?|establishes?|launches?|expands?)\s+(?:\w+\s+)?(?:strategic\s+)?(?:partnership|relationship)|'
    r'(?:strategic\s+)?(?:partnership|relationship)\s+(?:with|between|agreement|featuring)|'
    r'partners?\s+with\b|'
    r'teamed?\s+(?:up\s+)?with\b|'
    r'teams?\s+with\b|'
    r'collaborat(?:es?|ion|ing)\s+with\b|'
    # Joint venture patterns (more flexible)
    r'(?:forms?|establishes?|announces?|enters?|featuring)\s+(?:\S+\s+)?joint\s+venture|'
    r'joint\s+venture\s+(?:with|between|agreement|worth|valued)|'
    r'\bjv\s+(?:with|agreement|partnership)|'
    # Collaboration/alliance patterns
    r'(?:enters?|signs?|announces?)\s+(?:\w+\s+)?(?:collaboration|alliance|agreement)\s+with'
    r')\b',
    re.IGNORECASE
)

# Legacy simple pattern (kept for backwards compatibility, but use PARTNERSHIP_PATTERNS)
PARTNERSHIP_PATTERN = re.compile(r'\bpartnership\b', re.IGNORECASE)

EXCLUSIVE_COMMITMENT_PATTERN = re.compile(
    r'(exclusive|warrant|minimum\s+commitment|take-?or-?pay|multi-?year)',
    re.IGNORECASE
)

# Vague partnership mentions - filter these out (not actual announcements)
PARTNERSHIP_VAGUE_PATTERNS = re.compile(
    r'\b('
    r'(?:existing|prior|previous|historical|past)\s+partnership|'
    r'partnership\s+(?:history|portfolio|strategy)|'
    r'revenue\s+goals?|expansion\s+plans?|'  # Generic corporate announcements
    r'billion-?dollar\s+(?:revenue|goal|target)|'  # Revenue targets, not deals
    # Comparison/analysis articles (not actual partnership news)
    r'\w+\s+(?:vs\.?|versus)\s+\w+|'  # "X vs Y" comparisons
    r'but\s+\w+\s+(?:stock\s+)?leads|'  # "But X Leads" comparison
    r'leads\s+(?:in\s+)?tech.*but|'  # "Leads In Tech, But..."
    r'compared\s+to\s+\w+|'  # "Compared to X"
    r'which\s+(?:stock|company)\s+is\s+better|'  # "Which stock is better"
    r'(?:stock|company)\s+comparison|'  # "Stock comparison"
    r'head\s*-?\s*to\s*-?\s*head|'  # "Head-to-head" comparisons
    r'battle\s+(?:of|between)|'  # "Battle of/between"
    r'(?:better|worse)\s+(?:buy|investment|pick)|'  # Investment comparison
    r'showdown|face-?off'  # Competition language
    r')\b',
    re.IGNORECASE
)


# ============================================================================
# FUNDING / INVESTMENT DETECTION
# ============================================================================

# Main funding patterns - Series rounds, raises, investments
FUNDING_PATTERNS = re.compile(
    r'\b('
    # Series rounds
    r'(?:raises?|secures?|closes?|completes?)\s+\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)?\s*(?:in\s+)?(?:series\s+[a-f]|seed|funding|round)|'
    r'series\s+[a-f]\s+(?:funding|round|financing)\s+(?:of|worth|valued\s+at)?\s*\$[\d,\.]+|'
    # Investment received
    r'(?:receives?|secures?|lands?|gets?)\s+\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)\s+investment|'
    r'\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)\s+(?:strategic\s+)?investment\s+(?:from|by)|'
    # Company invests in another
    r'(?:invests?|investing)\s+\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)\s+in\b|'
    r'leads?\s+\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)\s+(?:round|investment|funding)|'
    # Private placement
    r'private\s+placement\s+(?:of|worth|valued\s+at)?\s*\$[\d,\.]+|'
    r'\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)\s+private\s+placement|'
    # Venture/PE investment
    r'(?:venture|growth|equity)\s+(?:capital|investment|funding)\s+(?:of|worth)?\s*\$[\d,\.]+|'
    # General raise patterns
    r'(?:capital\s+raise|fundraise|funding\s+round)\s+(?:of|worth|totaling)?\s*\$[\d,\.]+|'
    r'\$[\d,\.]+\s*(?:million|billion|M|B|mn|bn)\s+(?:capital\s+)?raise'
    r')\b',
    re.IGNORECASE
)

# Prestigious investors (adds confidence)
PRESTIGIOUS_INVESTORS: Set[str] = {
    'SOFTBANK', 'SEQUOIA', 'ANDREESSEN', 'A16Z', 'TIGER GLOBAL', 'COATUE',
    'INSIGHT PARTNERS', 'GENERAL ATLANTIC', 'KKR', 'BLACKSTONE', 'CARLYLE',
    'TPG', 'SILVER LAKE', 'THOMA BRAVO', 'VISTA EQUITY', 'WARBURG PINCUS',
    'BENCHMARK', 'GREYLOCK', 'ACCEL', 'LIGHTSPEED', 'GGV', 'NEA', 'KLEINER',
    'GOOGLE VENTURES', 'GV', 'MICROSOFT', 'APPLE', 'AMAZON', 'META', 'NVIDIA',
    'INTEL CAPITAL', 'SALESFORCE VENTURES', 'BERKSHIRE', 'BRIDGEWATER'
}

# Series round extraction
SERIES_ROUND_PATTERN = re.compile(
    r'series\s+([a-f])',
    re.IGNORECASE
)

# Investment amount extraction (specific for funding context)
FUNDING_AMOUNT_PATTERN = re.compile(
    r'\$\s*([\d,]+(?:\.\d+)?)\s*(trillion|million|billion|M|B|mn|bn)?',
    re.IGNORECASE
)


# ============================================================================
# TICKER EXTRACTION
# ============================================================================

# Common words that look like tickers but aren't
TICKER_STOPWORDS: Set[str] = {
    'THE', 'AND', 'FOR', 'ARE', 'BUT', 'NOT', 'YOU', 'INC', 'LLC', 'LTD',
    'CEO', 'CFO', 'CTO', 'EVP', 'SVP', 'COO', 'CIO',
    'FDA', 'SEC', 'DOD', 'NYSE', 'NASDAQ', 'ETF', 'IPO', 'SPAC', 'ADR', 'ADS',
    'EPS', 'EST', 'PST', 'EDT', 'GMT',
    'USA', 'UK', 'EU', 'AI', 'ML', 'API', 'AWS', 'GDP', 'CPI', 'FED',
    'NEWS', 'PRESS', 'RELEASE', 'CORP', 'GROUP',
    # Common press-release acronyms that are not tickers
    'DMO',
}

# Allowed 1-letter tickers
ONE_LETTER_TICKERS: Set[str] = {'F', 'T', 'C', 'K', 'O', 'H', 'X', 'M', 'A', 'B', 'D'}

# Ticker extraction patterns
DOLLAR_TICKER_PATTERN = re.compile(r'\$([A-Z]{1,5})\b')
PAREN_TICKER_PATTERN = re.compile(r'\(([A-Z]{1,5})\)')
COLON_TICKER_PATTERN = re.compile(r'\b([A-Z]{2,5})(?::|[-])\s')
STOCK_TICKER_PATTERN = re.compile(r'\b([A-Z]{2,5})\s+(?:stock|shares?)\b')


# ============================================================================
# NUMBER EXTRACTION
# ============================================================================

DOLLAR_AMOUNT_PATTERNS = [
    re.compile(r'\$\s*([\d,]+(?:\.\d+)?)\s*(trillion|million|billion|M|B|mn|bn)\b', re.IGNORECASE),
    re.compile(r'\b([\d,]+(?:\.\d+)?)\s*(trillion|million|billion|mn|bn)\s+(?:dollars?|usd)\b', re.IGNORECASE),
    re.compile(r'USD\s*([\d,]+(?:\.\d+)?)\s*(trillion|million|billion|mn|bn)\b', re.IGNORECASE),
]

PERCENTAGE_PATTERN = re.compile(r'([\d.]+)\s*(?:%|percent)\b', re.IGNORECASE)


# ============================================================================
# MISC PATTERNS
# ============================================================================

DELISTING_PATTERN = re.compile(r'\bdelist(?:ed|ing)?\b', re.IGNORECASE)

IPO_LISTING_PATTERN = re.compile(
    r'\b(ipo|initial public offering|ads|adr|warrants?|units?)\b',
    re.IGNORECASE
)

NASDAQ_NYSE_LISTING_PATTERN = re.compile(
    r'\b(nasdaq|nyse)\s+list',
    re.IGNORECASE
)

NON_UPLISTING_CHECK_PATTERN = re.compile(
    r'\buplist|from\s+otc|transfer(s)?\s+to\b',
    re.IGNORECASE
)

# Pre-market / After-hours patterns
PREMARKET_PATTERN = re.compile(
    r'\b(pre-?market|before the bell|BMO)\b',
    re.IGNORECASE
)

AFTERHOURS_PATTERN = re.compile(
    r'\b(after-?hours?|after the close|post-?market|postmarket|AH|AMC)\b',
    re.IGNORECASE
)


# ============================================================================
# NEGATIVE CATALYST DETECTION (Warning Signals)
# These patterns detect bearish/negative news for watchlist alerts
# ============================================================================

# FDA Rejection patterns (CRL, rejection)
FDA_REJECTION_PATTERNS = re.compile(
    r'\b('
    # Complete Response Letter (CRL)
    r'(?:receives?|issued?|gets?)\s+(?:a\s+)?complete\s+response\s+letter|'
    r'crl\s+(?:issued?|received?)|'
    r'fda\s+(?:issues?|sends?)\s+(?:a\s+)?crl|'
    # Rejection patterns
    r'fda\s+(?:rejects?|declined?|denied?)\s+(?:application|nda|bla)|'
    r'(?:nda|bla|application)\s+(?:rejected|declined|denied)\s+by\s+fda|'
    r'fda\s+(?:refuses?|declines?)\s+to\s+approve|'
    # Approvable letter with concerns
    r'fda\s+(?:requests?|requires?)\s+additional\s+(?:data|studies|trials?)|'
    r'regulatory\s+setback'
    r')\b',
    re.IGNORECASE
)

# Guidance Cut patterns (lowers outlook)
GUIDANCE_CUT_PATTERNS = re.compile(
    r'\b('
    # Explicit guidance cuts
    r'(?:cuts?|lowers?|reduces?|slashes?|trims?)\s+(?:full-?year|annual|quarterly|fy\d{4}|\d{4})?\s*(?:guidance|outlook|forecast|expectations?)|'
    r'(?:guidance|outlook|forecast)\s+(?:cut|lowered|reduced|slashed|trimmed)|'
    # Misses own guidance
    r'(?:misses?|falls?\s+short\s+of)\s+(?:its\s+)?(?:own\s+)?(?:guidance|outlook)|'
    # Withdraws/suspends guidance
    r'(?:withdraws?|suspends?|pulls?)\s+(?:full-?year|annual|quarterly)?\s*(?:guidance|outlook|forecast)|'
    r'(?:guidance|outlook)\s+(?:withdrawn|suspended|pulled)|'
    # Lowers expectations
    r'(?:lowers?|reduces?)\s+(?:revenue|earnings|sales|profit)\s+(?:outlook|expectations?|forecast)|'
    # Warns of
    r'(?:warns?|cautions?)\s+(?:of|about)\s+(?:lower|weaker|softer)\s+(?:revenue|earnings|sales|demand)|'
    # Sees lower/weaker
    r'(?:sees?|expects?|forecasts?)\s+(?:lower|weaker|softer)\s+(?:than\s+expected\s+)?(?:revenue|earnings|sales|demand)'
    r')\b',
    re.IGNORECASE
)

# Clinical Trial Failure patterns
CLINICAL_FAILURE_PATTERNS = re.compile(
    r'\b('
    # Failed to meet endpoints
    r'(?:fails?|failed)\s+to\s+meet\s+(?:primary|co-primary|key)?\s*endpoints?|'
    r'(?:did\s+not|didn\'t)\s+meet\s+(?:primary|key)?\s*endpoints?|'
    r'(?:missed?|misses?)\s+(?:primary|key)?\s*endpoints?|'
    # Trial discontinued/halted
    r'(?:trial|study)\s+(?:halted|stopped|discontinued|terminated|suspended)|'
    r'(?:halts?|stops?|discontinues?|terminates?|suspends?)\s+(?:phase\s+)?(?:trial|study|development)|'
    # Negative results
    r'(?:negative|disappointing|unfavorable)\s+(?:trial|clinical|phase)\s+(?:data|results?)|'
    r'(?:trial|study)\s+(?:failure|failed)|'
    # Safety concerns leading to halt
    r'(?:safety|adverse)\s+(?:concerns?|events?|signals?).*(?:halt|stop|discontinue)|'
    # Did not demonstrate efficacy
    r'(?:did\s+not|failed\s+to)\s+(?:demonstrate|show|achieve)\s+(?:efficacy|benefit|improvement)'
    r')\b',
    re.IGNORECASE
)

# Earnings Miss patterns
EARNINGS_MISS_PATTERNS = re.compile(
    r'\b('
    # EPS misses
    r'eps\s+(?:misses?|missed|falls?\s+short|below)\s+(?:estimates?|expectations?|consensus)|'
    r'(?:misses?|missed)\s+(?:eps|earnings)\s+(?:estimates?|expectations?)|'
    r'earnings?\s+(?:miss|below|short\s+of|disappoint)|'
    # Revenue misses
    r'revenue\s+(?:misses?|missed|falls?\s+short|below)\s+(?:estimates?|expectations?)|'
    r'(?:misses?|missed)\s+(?:revenue|sales)\s+(?:estimates?|expectations?)|'
    r'(?:revenue|sales)\s+(?:miss|below|short\s+of|disappoint)|'
    # Loss wider than expected
    r'(?:loss|losses)\s+(?:wider|larger|bigger)\s+than\s+(?:expected|estimates?)|'
    r'(?:reports?|posts?)\s+(?:surprise|unexpected)\s+(?:loss|decline)|'
    # Weak results
    r'(?:weak|disappointing|softer)\s+(?:quarterly|q\d|earnings?|results?)|'
    r'(?:quarterly|q\d)\s+(?:earnings?|results?)\s+(?:disappoint|miss)'
    r')\b',
    re.IGNORECASE
)

# Product Recall patterns
PRODUCT_RECALL_PATTERNS = re.compile(
    r'\b('
    # Explicit recalls
    r'(?:announces?|issues?|initiates?)\s+(?:voluntary\s+)?(?:product\s+)?recall|'
    r'(?:fda|voluntary|product)\s+recall\s+(?:of|for|due\s+to)|'
    r'recalls?\s+(?:products?|devices?|drugs?|vehicles?|units?)|'
    # Safety issues
    r'(?:safety|defect|quality)\s+(?:issue|concern|problem|alert|warning)|'
    r'(?:fda|nhtsa)\s+(?:safety\s+)?(?:alert|warning)|'
    # Manufacturing issues
    r'(?:manufacturing|production|quality\s+control)\s+(?:issue|problem|defect)|'
    r'(?:contamination|contaminant)\s+(?:found|detected|discovered)|'
    # Adverse events
    r'(?:serious\s+)?adverse\s+(?:events?|reactions?)\s+(?:reported|linked)'
    r')\b',
    re.IGNORECASE
)

# Accounting Restatement patterns
RESTATEMENT_PATTERNS = re.compile(
    r'\b('
    # Explicit restatement
    r'(?:announces?|discloses?|reports?)\s+(?:financial\s+)?restatement|'
    r'(?:will\s+)?restate\s+(?:financial\s+)?(?:results?|statements?|earnings?)|'
    r'restatement\s+of\s+(?:financial|prior|previous)\s+(?:results?|statements?)|'
    # Material weakness
    r'material\s+weakness\s+(?:in|identified|disclosed)|'
    r'(?:identifies?|discloses?|reports?)\s+material\s+weakness|'
    # Accounting irregularities
    r'(?:accounting|financial)\s+(?:irregularit(?:y|ies)|errors?|misstatements?)|'
    r'(?:revises?|revising)\s+(?:prior|previous)\s+(?:financials?|results?|statements?)|'
    # Auditor concerns
    r'(?:auditor|accountant)\s+(?:raises?\s+concerns?|resigns?|expresses?\s+doubt)|'
    r'going\s+concern\s+(?:warning|doubt|qualification)|'
    # Delayed filings due to review
    r'(?:delays?|postpones?)\s+(?:filing|10-[kq])\s+(?:due\s+to|for)\s+(?:review|investigation)'
    r')\b',
    re.IGNORECASE
)

# Lawsuit / Investigation patterns
LAWSUIT_PATTERNS = re.compile(
    r'\b('
    # Class action
    r'class\s+action\s+(?:lawsuit|suit|filed|complaint)|'
    r'(?:files?|filed|brings?)\s+class\s+action|'
    r'(?:shareholder|securities?)\s+(?:lawsuit|litigation|suit|class\s+action)|'
    # SEC investigation
    r'sec\s+(?:investigation|inquiry|probe|subpoena|enforcement)|'
    r'(?:under|faces?|receives?)\s+sec\s+(?:investigation|inquiry|probe)|'
    r'(?:subpoena|subpoenaed)\s+(?:by|from)\s+(?:sec|doj|regulators?)|'
    # DOJ investigation
    r'(?:doj|justice\s+department|federal)\s+(?:investigation|probe|inquiry)|'
    # Fraud allegations
    r'(?:fraud|fraudulent|misleading)\s+(?:allegations?|claims?|charges?)|'
    r'(?:accused|charged)\s+(?:of|with)\s+(?:fraud|securities\s+violation)|'
    # General litigation
    r'(?:faces?|hit\s+with|named\s+in)\s+(?:lawsuit|litigation|legal\s+action)|'
    r'(?:patent|antitrust|regulatory)\s+(?:lawsuit|suit|litigation)'
    r')\b',
    re.IGNORECASE
)

# Credit/Debt Downgrade patterns
DEBT_DOWNGRADE_PATTERNS = re.compile(
    r'\b('
    # Rating downgrade
    r'(?:moody\'?s|s&p|fitch|rating\s+agency)\s+(?:downgrades?|cuts?|lowers?)\s+(?:rating|outlook)|'
    r'(?:credit|debt|bond)\s+(?:rating|outlook)\s+(?:downgraded?|cut|lowered)|'
    r'(?:downgrades?|cuts?)\s+(?:credit|debt|bond)\s+rating|'
    # Junk status
    r'(?:cut|downgraded?)\s+to\s+(?:junk|speculative|non-investment)\s+(?:grade|status)|'
    r'(?:loses?|lost)\s+(?:investment\s+grade|IG)\s+(?:rating|status)|'
    # Outlook negative
    r'(?:outlook|watch)\s+(?:revised|changed|cut)\s+to\s+negative|'
    r'(?:places?|puts?)\s+(?:on|under)\s+(?:negative|review\s+for\s+downgrade)|'
    # Credit concerns
    r'(?:credit\s+)?(?:concerns?|deterioration|pressure)\s+(?:cited|flagged)'
    r')\b',
    re.IGNORECASE
)

# Delisting Warning patterns
DELISTING_WARNING_PATTERNS = re.compile(
    r'\b('
    # Compliance notices
    r'(?:receives?|gets?|issued?)\s+(?:nasdaq|nyse)?\s*(?:compliance|deficiency)\s+(?:notice|warning|letter)|'
    r'(?:non-?compliance|out\s+of\s+compliance)\s+(?:with|notice)|'
    r'(?:compliance|deficiency)\s+(?:notice|warning|letter)\s+(?:from|by)\s+(?:nasdaq|nyse)|'
    # Delisting warning/risk
    r'(?:delisting|de-listing)\s+(?:warning|notice|risk|threat)|'
    r'(?:faces?|risk\s+of|warns?\s+of)\s+(?:delisting|de-listing)|'
    r'(?:may\s+be|could\s+be)\s+(?:delisted|de-listed)|'
    # Minimum price/equity requirements
    r'(?:fails?|failed)\s+to\s+(?:meet|maintain)\s+(?:minimum\s+)?(?:bid\s+price|share\s+price|equity|listing)\s+(?:requirement|standard)|'
    r'(?:below|under)\s+\$1(?:\.\d+)?\s+(?:minimum|bid\s+price)|'
    # Transfer to lower tier
    r'(?:moves?|transfers?|relegated)\s+to\s+(?:otc|pink\s+sheets|lower\s+tier)'
    r')\b',
    re.IGNORECASE
)

# Executive Departure patterns
EXECUTIVE_DEPARTURE_PATTERNS = re.compile(
    r'\b('
    # CEO departure
    r'ceo\s+(?:resigns?|resigned|steps?\s+down|leaves?|left|departing|departure|exits?|ousted|fired)|'
    r'(?:chief\s+executive|chief\s+executive\s+officer)\s+(?:resigns?|steps?\s+down|leaves?|departing)|'
    # CFO departure
    r'cfo\s+(?:resigns?|resigned|steps?\s+down|leaves?|left|departing|departure|exits?)|'
    r'(?:chief\s+financial|chief\s+financial\s+officer)\s+(?:resigns?|steps?\s+down|leaves?)|'
    # Other C-suite
    r'(?:coo|cto|cio|cmo)\s+(?:resigns?|resigned|steps?\s+down|leaves?|departing)|'
    # General executive
    r'(?:executive|president|chairman)\s+(?:resigns?|resigned|steps?\s+down|leaves?|departing)|'
    # Abrupt/unexpected departure
    r'(?:abrupt|sudden|unexpected|immediate)\s+(?:departure|resignation|exit)\s+of\s+(?:ceo|cfo|chief)|'
    # Interim appointment (signals departure)
    r'(?:appoints?|names?)\s+interim\s+(?:ceo|cfo|chief)'
    r')\b',
    re.IGNORECASE
)
