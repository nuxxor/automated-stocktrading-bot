"""
News-to-Market Matcher for Polymarket.

Uses regex patterns to match news headlines to relevant prediction markets.
No LLM required - pure pattern matching.
"""

import re
import logging
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple, Set
from datetime import datetime

from .models import (
    PolymarketMarket,
    MarketMatchResult,
    MarketOutcome,
    OrderSide,
)

logger = logging.getLogger(__name__)


@dataclass
class MarketPattern:
    """Pattern for matching news to markets."""
    name: str
    news_patterns: List[str]  # Regex patterns for news headlines
    market_patterns: List[str]  # Regex patterns for market questions
    keywords: List[str]  # Keywords to extract
    outcome_bias: MarketOutcome = MarketOutcome.YES  # Default outcome if news is positive
    confidence_boost: int = 0  # Additional confidence points


# ============================================================================
# NEWS PATTERNS - What triggers the match
# ============================================================================

MARKET_PATTERNS: List[MarketPattern] = [
    # Politics - Elections
    MarketPattern(
        name="election_win",
        news_patterns=[
            r"(?P<candidate>\w+)\s+(wins?|won|victory|elected|defeats?|defeated)",
            r"(?P<candidate>\w+)\s+(?:is\s+)?(?:projected|declared)\s+(?:winner|president)",
            r"(?P<candidate>\w+)\s+clinch(?:es|ed)?\s+(?:victory|presidency|election)",
            r"polls?\s+show\s+(?P<candidate>\w+)\s+(?:leading|ahead|winning)",
            r"(?P<candidate>\w+)\s+(?:takes?|took)\s+lead",
            # New patterns for campaign announcements and polls
            r"(?P<candidate>[\w\s]+)\s+(?:announces?|announced|launching|launches?)\s+(?:\d{4}\s+)?(?:presidential\s+)?campaign",
            r"(?P<candidate>[\w\s]+)\s+(?:leads?|leading|ahead)\s+(?:\d{4}\s+)?(?:democratic|republican|primary)",
            r"(?P<candidate>[\w\s]+)\s+(?:surges?|surging|rising)\s+in\s+(?:polls?|primary|race)",
            r"(?P<candidate>[\w\s]+)\s+(?:enters?|entering|joins?|joining)\s+(?:\d{4}\s+)?(?:presidential\s+)?race",
            r"poll(?:s)?[:\s]+(?P<candidate>[\w\s]+)\s+(?:leads?|ahead|winning|first)",
        ],
        market_patterns=[
            r"will\s+(?P<candidate>\w+)\s+win",
            r"(?P<candidate>\w+)\s+(?:to\s+)?win",
            r"(?P<candidate>\w+)\s+(?:next\s+)?president",
            r"(?P<candidate>\w+)\s+(?:win|victory|elected|nomination)",
            r"(?P<candidate>\w+)\s+(?:democratic|republican)\s+(?:presidential\s+)?(?:nomination|primary)",
        ],
        keywords=["Trump", "Biden", "Harris", "election", "president", "vote", "poll", "primary", "nomination", "campaign", "2028", "2024"],
        outcome_bias=MarketOutcome.YES,
        confidence_boost=10,
    ),

    # Politics - Policy
    MarketPattern(
        name="policy_pass",
        news_patterns=[
            r"(?P<policy>[\w\s]+)\s+(?:bill|act|law)\s+(?:passes?|passed|approved|signed)",
            r"(?:house|senate|congress)\s+(?:passes?|passed|approves?)\s+(?P<policy>[\w\s]+)",
            r"president\s+signs?\s+(?P<policy>[\w\s]+)",
        ],
        market_patterns=[
            r"will\s+(?P<policy>[\w\s]+)\s+(?:pass|become\s+law|be\s+signed)",
            r"(?P<policy>[\w\s]+)\s+(?:to\s+)?(?:pass|signed|approved)",
        ],
        keywords=["bill", "law", "congress", "senate", "house", "legislation"],
        outcome_bias=MarketOutcome.YES,
    ),

    # Fed / Interest Rates
    MarketPattern(
        name="fed_rate",
        news_patterns=[
            r"fed(?:eral\s+reserve)?\s+(?P<action>raises?|raised|cuts?|cut|hikes?|hiked|lowers?|lowered)\s+(?:interest\s+)?rates?",
            r"(?P<action>rate\s+hike|rate\s+cut|rate\s+increase|rate\s+decrease)",
            r"fomc\s+(?P<action>raises?|cuts?|holds?)\s+rates?",
            r"powell\s+(?:announces?|signals?)\s+(?P<action>rate\s+\w+)",
        ],
        market_patterns=[
            r"will\s+(?:the\s+)?fed\s+(?P<action>raise|cut|hike|lower)\s+rates?",
            r"fed\s+(?:to\s+)?(?P<action>raise|cut|hike)\s+rates?",
            r"interest\s+rate\s+(?P<action>increase|decrease|cut|hike)",
        ],
        keywords=["fed", "fomc", "rate", "powell", "interest", "monetary"],
        outcome_bias=MarketOutcome.YES,
    ),

    # Crypto
    MarketPattern(
        name="crypto_price",
        news_patterns=[
            r"(?P<crypto>bitcoin|btc|ethereum|eth)\s+(?:price\s+)?(?:hits?|reaches?|surges?\s+(?:to|past)?|breaks?|crosses)\s+\$?(?P<price>[\d,]+)",
            r"(?P<crypto>bitcoin|btc|ethereum|eth)\s+(?:rallies?|soars?|jumps?|crashes?|drops?|falls?|plunges?|tumbles?)",
            r"(?P<crypto>bitcoin|btc)\s+etf\s+(?:approved|rejected|launched)",
            r"(?P<crypto>bitcoin|btc|ethereum|eth)\s+(?:above|below|at)\s+\$?(?P<price>[\d,]+)",
            r"(?P<crypto>bitcoin|btc|ethereum|eth)\s+(?:surges?|jumps?|rises?|climbs?)\s+(?:past|above|to)\s+\$?(?P<price>[\d,]+)",
            r"\$?(?P<price>[\d,]+)[Kk]?\s+(?P<crypto>bitcoin|btc|ethereum|eth)",
        ],
        market_patterns=[
            r"will\s+(?P<crypto>bitcoin|btc|ethereum|eth)\s+(?:reach|hit|surpass|be\s+above)\s+\$?(?P<price>[\d,]+)",
            r"(?P<crypto>bitcoin|btc|ethereum|eth)\s+(?:to\s+)?\$?(?P<price>[\d,]+)",
            r"(?P<crypto>bitcoin|btc)\s+etf\s+(?:approval|approved)",
            r"(?:price\s+of\s+)?(?P<crypto>bitcoin|btc|ethereum|eth)\s+(?:above|below|reach)",
            r"(?P<crypto>bitcoin|btc|ethereum|eth)\s+(?:reach|hit)\s+\$?(?P<price>[\d,]+)",
        ],
        keywords=["bitcoin", "btc", "ethereum", "eth", "crypto", "etf", "price", "$100", "$150", "$200"],
        outcome_bias=MarketOutcome.YES,
        confidence_boost=5,
    ),

    # Tech / Companies
    MarketPattern(
        name="company_event",
        news_patterns=[
            r"(?P<company>apple|google|microsoft|meta|amazon|tesla|nvidia)\s+(?:announces?|launches?|releases?)\s+(?P<product>[\w\s]+)",
            r"(?P<company>apple|google|microsoft|meta|amazon|tesla|nvidia)\s+(?:acquires?|acquired|buys?|bought)\s+(?P<target>[\w\s]+)",
            r"(?P<company>apple|google|microsoft|meta|amazon|tesla|nvidia)\s+(?:stock\s+)?(?:surges?|drops?|crashes?|rallies?)",
            r"(?P<company>elon\s+musk|musk)\s+(?:announces?|tweets?|posts?)",
        ],
        market_patterns=[
            r"will\s+(?P<company>apple|google|microsoft|meta|amazon|tesla|nvidia)\s+(?:release|launch|announce)",
            r"(?P<company>apple|google|microsoft|meta|amazon|tesla|nvidia)\s+(?:to\s+)?(?:acquire|buy|release)",
            r"(?P<company>elon\s+musk|musk)\s+(?:to\s+)?(?:do|announce|tweet)",
        ],
        keywords=["apple", "google", "microsoft", "meta", "amazon", "tesla", "nvidia", "musk", "elon"],
        outcome_bias=MarketOutcome.YES,
    ),

    # Sports
    MarketPattern(
        name="sports_result",
        news_patterns=[
            r"(?P<team>[\w\s]+)\s+(?:beats?|defeated?|wins?\s+against)\s+(?P<opponent>[\w\s]+)",
            r"(?P<team>[\w\s]+)\s+wins?\s+(?P<event>super\s+bowl|world\s+series|nba\s+finals|championship)",
            r"(?P<player>[\w\s]+)\s+wins?\s+(?P<event>mvp|ballon\s+d'or|heisman)",
        ],
        market_patterns=[
            r"will\s+(?P<team>[\w\s]+)\s+win\s+(?P<event>[\w\s]+)",
            r"(?P<team>[\w\s]+)\s+(?:to\s+)?win\s+(?P<event>[\w\s]+)",
            r"(?P<player>[\w\s]+)\s+(?:to\s+)?win\s+(?P<event>mvp|award)",
        ],
        keywords=["super bowl", "world series", "nba", "nfl", "mlb", "championship", "finals"],
        outcome_bias=MarketOutcome.YES,
    ),

    # FDA / Biotech
    MarketPattern(
        name="fda_approval",
        news_patterns=[
            r"fda\s+(?:approves?|approved|grants?|granted)\s+(?P<drug>[\w\s]+)",
            r"(?P<company>[\w\s]+)\s+(?:drug|treatment|vaccine)\s+(?:approved|gets?\s+fda\s+approval)",
            r"fda\s+(?:rejects?|rejected|denies?|denied)\s+(?P<drug>[\w\s]+)",
        ],
        market_patterns=[
            r"will\s+(?:the\s+)?fda\s+approve\s+(?P<drug>[\w\s]+)",
            r"fda\s+(?:to\s+)?approve\s+(?P<drug>[\w\s]+)",
            r"(?P<drug>[\w\s]+)\s+fda\s+approval",
        ],
        keywords=["fda", "approval", "drug", "vaccine", "treatment", "biotech"],
        outcome_bias=MarketOutcome.YES,
        confidence_boost=5,
    ),

    # Geopolitics / Wars
    MarketPattern(
        name="geopolitics",
        news_patterns=[
            r"(?P<country>russia|ukraine|china|taiwan|israel|iran)\s+(?:attacks?|invades?|strikes?)",
            r"(?P<event>ceasefire|peace\s+deal|truce)\s+(?:agreed|signed|reached)",
            r"(?P<country>[\w\s]+)\s+(?:declares?\s+war|military\s+action)",
        ],
        market_patterns=[
            r"will\s+(?P<country>russia|china|iran)\s+(?:invade|attack|strike)",
            r"(?P<event>ceasefire|peace)\s+in\s+(?P<region>[\w\s]+)",
            r"(?P<country>[\w\s]+)\s+(?:war|conflict|invasion)",
        ],
        keywords=["russia", "ukraine", "china", "taiwan", "war", "invasion", "ceasefire", "peace"],
        outcome_bias=MarketOutcome.YES,
    ),

    # AI / Technology
    MarketPattern(
        name="ai_tech",
        news_patterns=[
            r"(?P<company>openai|anthropic|google|meta)\s+(?:releases?|launches?|announces?)\s+(?P<model>gpt|claude|gemini|llama)",
            r"(?P<model>gpt-?5|gpt-?4|claude|gemini)\s+(?:released|launched|announced)",
            r"artificial\s+(?:general\s+)?intelligence\s+(?:achieved|breakthrough)",
            r"agi\s+(?:achieved|reached|breakthrough)",
        ],
        market_patterns=[
            r"will\s+(?P<company>openai|anthropic|google)\s+release\s+(?P<model>[\w\s]+)",
            r"(?P<model>gpt-?5|agi)\s+(?:by|before|in)\s+(?P<date>\d{4})",
            r"artificial\s+general\s+intelligence\s+(?:by|before|in)",
        ],
        keywords=["openai", "gpt", "claude", "gemini", "anthropic", "agi", "ai"],
        outcome_bias=MarketOutcome.YES,
        confidence_boost=5,
    ),
]


# ============================================================================
# SENTIMENT MODIFIERS
# ============================================================================

POSITIVE_MODIFIERS = [
    r"\b(approved|confirmed|passed|won|wins|victory|success|breakthrough|surge|rally|jump|soar)\b",
    r"\b(positive|bullish|strong|record|high|increase|gain|rise|up)\b",
]

NEGATIVE_MODIFIERS = [
    r"\b(rejected|denied|failed|lost|loses|defeat|crash|drop|fall|plunge|sink)\b",
    r"\b(negative|bearish|weak|low|decrease|loss|down|decline)\b",
]

UNCERTAINTY_MODIFIERS = [
    r"\b(may|might|could|possibly|potentially|uncertain|unclear|expected)\b",
    r"\b(rumor|speculation|reports?|sources?\s+say)\b",
]


class NewsToMarketMatcher:
    """
    Matches news headlines to Polymarket markets using regex patterns.
    """

    def __init__(self, min_confidence: int = 50):
        """
        Initialize matcher.

        Args:
            min_confidence: Minimum confidence score to return a match
        """
        self.min_confidence = min_confidence
        self.patterns = MARKET_PATTERNS
        self._compiled_patterns: Dict[str, List[re.Pattern]] = {}
        self._compile_patterns()

    def _compile_patterns(self):
        """Compile all regex patterns for performance."""
        for pattern in self.patterns:
            self._compiled_patterns[f"{pattern.name}_news"] = [
                re.compile(p, re.IGNORECASE) for p in pattern.news_patterns
            ]
            self._compiled_patterns[f"{pattern.name}_market"] = [
                re.compile(p, re.IGNORECASE) for p in pattern.market_patterns
            ]

    def match_news_to_markets(
        self,
        headline: str,
        body: Optional[str],
        markets: List[PolymarketMarket],
    ) -> List[MarketMatchResult]:
        """
        Match a news headline to relevant markets.

        Args:
            headline: News headline
            body: Optional news body text
            markets: List of available markets

        Returns:
            List of MarketMatchResult sorted by confidence
        """
        results = []
        text = f"{headline} {body or ''}"

        # Find which patterns match the news
        matched_patterns = self._find_matching_patterns(headline, body)

        if not matched_patterns:
            logger.debug(f"No patterns matched for: {headline[:50]}...")
            return []

        # For each matched pattern, find relevant markets
        for pattern, news_match, extracted in matched_patterns:
            for market in markets:
                match_result = self._match_market(
                    market, pattern, news_match, extracted, headline, body
                )
                if match_result and match_result.confidence >= self.min_confidence:
                    results.append(match_result)

        # Sort by confidence and deduplicate
        results = sorted(results, key=lambda x: -x.confidence)
        seen_markets = set()
        unique_results = []

        for r in results:
            if r.market.condition_id not in seen_markets:
                seen_markets.add(r.market.condition_id)
                unique_results.append(r)

        return unique_results

    def _find_matching_patterns(
        self,
        headline: str,
        body: Optional[str],
    ) -> List[Tuple[MarketPattern, re.Match, Dict[str, str]]]:
        """Find all patterns that match the news."""
        matches = []
        text = f"{headline} {body or ''}"

        for pattern in self.patterns:
            # Check news patterns
            for compiled in self._compiled_patterns.get(f"{pattern.name}_news", []):
                match = compiled.search(text)
                if match:
                    extracted = match.groupdict()
                    matches.append((pattern, match, extracted))
                    break  # One match per pattern is enough

            # Also check for keyword matches
            keyword_count = sum(
                1 for kw in pattern.keywords
                if kw.lower() in text.lower()
            )
            if keyword_count >= 2 and not any(p[0].name == pattern.name for p in matches):
                matches.append((pattern, None, {"keywords": keyword_count}))

        return matches

    def _match_market(
        self,
        market: PolymarketMarket,
        pattern: MarketPattern,
        news_match: Optional[re.Match],
        extracted: Dict[str, str],
        headline: str,
        body: Optional[str],
    ) -> Optional[MarketMatchResult]:
        """Check if a market matches the pattern and news."""
        confidence = 0
        matched_keywords = []
        question = market.question.lower()
        text = f"{headline} {body or ''}".lower()

        # Extract key entities from news
        news_entities = self.extract_entities_from_news(headline)
        news_people = news_entities.get("people", [])
        news_companies = news_entities.get("companies", [])
        news_topics = news_entities.get("topics", [])

        # Check if any person/company from news appears in market question
        entity_match = False
        for entity in news_people + news_companies:
            if entity.lower() in question:
                entity_match = True
                confidence += 25
                matched_keywords.append(entity)

        # Check if any topic from news appears in market question
        topic_match = False
        for topic in news_topics:
            topic_lower = topic.lower().strip()
            if topic_lower in question or topic_lower.replace(" ", "") in question.replace(" ", ""):
                topic_match = True
                confidence += 20
                matched_keywords.append(topic)

        # Check market question against market patterns
        pattern_match = False
        for compiled in self._compiled_patterns.get(f"{pattern.name}_market", []):
            if compiled.search(question):
                pattern_match = True
                confidence += 30
                break

        # Check keyword overlap - require BOTH in news AND market
        keyword_matches = 0
        for keyword in pattern.keywords:
            kw_lower = keyword.lower()
            if kw_lower in question and kw_lower in text:
                confidence += 10
                matched_keywords.append(keyword)
                keyword_matches += 1

        # MATCHING RULES:
        # 1. Entity from news in market (person/company) → MATCH
        # 2. Topic from news in market (Fed, Bitcoin, etc) → MATCH
        # 3. Pattern match + at least 2 keyword overlaps → MATCH
        # 4. 3+ keyword overlaps (strong overlap) → MATCH
        has_strong_match = (
            entity_match or
            topic_match or
            (pattern_match and keyword_matches >= 2) or
            keyword_matches >= 3
        )

        if not has_strong_match:
            # Not enough evidence for a match
            return None

        # ANTI FALSE-POSITIVE: If news has a specific person, market should mention them
        # This prevents "Trump news → random unrelated market"
        if news_people and not entity_match and not topic_match:
            # News mentions specific people but market doesn't mention any of them
            # Only allow if keyword overlap is very strong (4+)
            if keyword_matches < 4:
                return None

        # Check extracted entities from pattern match
        for key, value in extracted.items():
            if key == "keywords":
                confidence += int(value) * 3
            elif value and value.lower() in question:
                confidence += 15
                matched_keywords.append(value)

        # Apply pattern confidence boost
        confidence += pattern.confidence_boost

        # Check sentiment for outcome suggestion
        outcome, sentiment_conf = self._determine_outcome(headline, body, pattern)
        confidence += sentiment_conf

        # Cap confidence at 100
        confidence = min(100, confidence)

        # Require at least one actual keyword match
        if not matched_keywords:
            return None

        if confidence >= self.min_confidence:
            # Determine side based on outcome and market direction
            side = OrderSide.BUY if outcome == MarketOutcome.YES else OrderSide.SELL

            return MarketMatchResult(
                market=market,
                confidence=confidence,
                matched_keywords=matched_keywords,
                suggested_outcome=outcome,
                suggested_side=side,
                reasoning=f"Matched via {pattern.name} pattern with keywords: {', '.join(matched_keywords)}",
            )

        return None

    def _determine_outcome(
        self,
        headline: str,
        body: Optional[str],
        pattern: MarketPattern,
    ) -> Tuple[MarketOutcome, int]:
        """Determine suggested outcome based on sentiment."""
        text = f"{headline} {body or ''}"
        positive_score = 0
        negative_score = 0

        for p in POSITIVE_MODIFIERS:
            if re.search(p, text, re.IGNORECASE):
                positive_score += 1

        for p in NEGATIVE_MODIFIERS:
            if re.search(p, text, re.IGNORECASE):
                negative_score += 1

        # Check for uncertainty
        uncertainty = 0
        for p in UNCERTAINTY_MODIFIERS:
            if re.search(p, text, re.IGNORECASE):
                uncertainty += 1

        # Calculate outcome
        if positive_score > negative_score:
            outcome = pattern.outcome_bias
            conf_boost = min(10, (positive_score - negative_score) * 3)
        elif negative_score > positive_score:
            # Invert the outcome bias
            outcome = MarketOutcome.NO if pattern.outcome_bias == MarketOutcome.YES else MarketOutcome.YES
            conf_boost = min(10, (negative_score - positive_score) * 3)
        else:
            outcome = pattern.outcome_bias
            conf_boost = 0

        # Reduce confidence for uncertain language
        conf_boost -= uncertainty * 5

        return outcome, conf_boost

    def search_markets_by_keywords(
        self,
        keywords: List[str],
        markets: List[PolymarketMarket],
        min_matches: int = 2,
    ) -> List[PolymarketMarket]:
        """
        Simple keyword search across markets.

        Args:
            keywords: Keywords to search
            markets: List of markets
            min_matches: Minimum keyword matches required

        Returns:
            Matching markets
        """
        results = []

        for market in markets:
            question_lower = market.question.lower()
            desc_lower = (market.description or "").lower()
            text = f"{question_lower} {desc_lower}"

            match_count = sum(
                1 for kw in keywords
                if kw.lower() in text
            )

            if match_count >= min_matches:
                results.append(market)

        return results

    def extract_entities_from_news(self, headline: str) -> Dict[str, List[str]]:
        """
        Extract named entities from news headline.

        Returns:
            Dict with entity types and values
        """
        entities = {
            "people": [],
            "companies": [],
            "prices": [],
            "dates": [],
            "topics": [],  # New: Fed, Bitcoin, etc.
        }

        # People patterns - expanded list
        people_pattern = r"(?:Trump|Biden|Harris|Musk|Powell|Zelensky|Putin|Xi|" \
                        r"Yellen|Janet\s+Yellen|Kudlow|Larry\s+Kudlow|Warsh|Kevin\s+Warsh|" \
                        r"Andrew\s+Yang|Yang|Oprah|Oprah\s+Winfrey|Winfrey|" \
                        r"Hillary|Hillary\s+Clinton|Clinton|Bernie|Bernie\s+Sanders|Sanders|" \
                        r"AOC|Alexandria\s+Ocasio|Ocasio-Cortez|Pete\s+Buttigieg|Buttigieg|" \
                        r"Gavin\s+Newsom|Newsom|Gretchen\s+Whitmer|Whitmer|" \
                        r"DeSantis|Ron\s+DeSantis|Haley|Nikki\s+Haley|" \
                        r"Vance|JD\s+Vance|Obama|Michelle\s+Obama|" \
                        r"Zuckerberg|Bezos|Gates|Bill\s+Gates|Sam\s+Altman|Altman|" \
                        r"Satya\s+Nadella|Nadella|Tim\s+Cook|Cook|Jensen\s+Huang|Huang|" \
                        r"Netanyahu|Macron|Scholz|Sunak|Trudeau|Modi)"
        for match in re.finditer(people_pattern, headline, re.IGNORECASE):
            # Get the matched text and normalize
            name = match.group().strip()
            entities["people"].append(name)

        # Company patterns
        company_pattern = r"(?:Apple|Google|Microsoft|Meta|Amazon|Tesla|Nvidia|OpenAI|Anthropic|" \
                         r"Alphabet|Facebook|Twitter|X\s+Corp|SpaceX|Neuralink|xAI|" \
                         r"Goldman\s+Sachs|Goldman|JPMorgan|JP\s+Morgan|Morgan\s+Stanley|" \
                         r"Coinbase|Binance|FTX|BlackRock|Vanguard|Fidelity)"
        for match in re.finditer(company_pattern, headline, re.IGNORECASE):
            entities["companies"].append(match.group())

        # Price patterns
        price_pattern = r"\$[\d,]+(?:\.\d+)?[KMB]?"
        for match in re.finditer(price_pattern, headline):
            entities["prices"].append(match.group())

        # Date patterns
        date_pattern = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:,?\s+\d{4})?"
        for match in re.finditer(date_pattern, headline, re.IGNORECASE):
            entities["dates"].append(match.group())

        # Topic patterns - these are important for non-person-specific news
        topic_pattern = r"(?:Federal\s+Reserve|Fed\s+|FOMC|interest\s+rate|" \
                       r"Bitcoin|BTC|Ethereum|ETH|cryptocurrency|crypto|" \
                       r"AGI|GPT-?5|artificial\s+intelligence|" \
                       r"Ukraine|Russia|Israel|Gaza|Iran|Taiwan|China|" \
                       r"TikTok|ban|tariff|impeach)"
        for match in re.finditer(topic_pattern, headline, re.IGNORECASE):
            entities["topics"].append(match.group())

        return entities
