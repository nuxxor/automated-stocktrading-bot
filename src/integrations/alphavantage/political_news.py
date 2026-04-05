"""
Political/Economic News Generator for Polymarket Testing.

Generates realistic news for ALL Polymarket categories (except sports):
- Politics (elections, Trump, Biden, 2028 candidates)
- Fed/Monetary (rate decisions, Powell, FOMC)
- Crypto (Bitcoin, Ethereum price movements)
- Tech/AI (OpenAI, Google, Apple, Musk)
- Geopolitics (Russia/Ukraine, Venezuela, China)
- Entertainment (movies, awards)

TEMPORARY: Until we get Benzinga API with real political news.
"""

import asyncio
import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, AsyncGenerator, Dict
import logging

logger = logging.getLogger(__name__)


@dataclass
class PoliticalNews:
    """A political/economic news article."""
    id: str
    title: str
    summary: str
    source: str
    url: str
    published_at: datetime
    category: str = ""  # politics, fed, crypto, tech, geopolitics, entertainment
    topics: List[str] = field(default_factory=list)
    sentiment: str = "neutral"  # positive, negative, neutral
    relevance_score: float = 0.9


# ============================================================================
# NEWS TEMPLATES BY CATEGORY - Designed to match Polymarket markets
# ============================================================================

NEWS_TEMPLATES: Dict[str, List[str]] = {
    # POLITICS - Elections, Trump, 2028 candidates
    "politics": [
        "BREAKING: {candidate} announces 2028 presidential campaign",
        "{candidate} leads latest 2028 Democratic primary poll with {percent}%",
        "Poll: {candidate} surges in 2028 presidential race",
        "Trump {action} amid {event} controversy",
        "{candidate} endorsed by major Democratic figures for 2028",
        "BREAKING: {candidate} drops out of 2028 race",
        "{candidate} gains momentum in early 2028 primary states",
        "Trump administration announces {policy} policy shift",
        "Republican strategists react to {candidate}'s 2028 announcement",
        "{candidate} fundraising hits record {amount}M in Q1",
    ],

    # FED/MONETARY - Rate decisions, Powell, FOMC
    "fed": [
        "BREAKING: Federal Reserve {action} interest rates by {bps} basis points",
        "Fed Chair Powell signals {stance} on future rate {direction}",
        "FOMC minutes reveal {stance} stance on monetary policy",
        "Markets react as Fed {action} rates, signals {future}",
        "Powell testimony: Fed 'prepared to {action}' if inflation {trend}",
        "Fed's {member} hints at {bps}bp rate {direction} at next meeting",
        "BREAKING: Fed holds rates steady, signals {future} for 2026",
        "Inflation data {trend}, Fed rate {direction} expectations rise",
        "Trump nominates {nominee} for Federal Reserve Chair position",
        "Fed rate decision: {action} by {bps}bps, {stance} guidance",
    ],

    # CRYPTO - Bitcoin, Ethereum prices
    "crypto": [
        "BREAKING: Bitcoin {action} ${price}K mark amid {event}",
        "Bitcoin {direction} {percent}% as {event} unfolds",
        "Institutional investors {action} Bitcoin positions worth ${amount}B",
        "Bitcoin ETF {action} as trading volume {trend}",
        "Crypto market {direction} as Bitcoin tests ${price}K support",
        "BREAKING: Bitcoin {action} new all-time high of ${price}K",
        "Ethereum {direction} {percent}% following Bitcoin's {movement}",
        "Major exchange reports {amount}B in Bitcoin {flow} flows",
        "Bitcoin {action} ${price}K, analysts predict {target}K next",
        "Crypto selloff: Bitcoin drops to ${price}K on {event}",
    ],

    # TECH/AI - OpenAI, Google, Musk, Apple
    "tech": [
        "BREAKING: OpenAI announces {product}, CEO says 'major milestone'",
        "Elon Musk {action} regarding {topic}",
        "Google unveils {product} to compete with OpenAI",
        "Apple {action} in major strategic shift",
        "Microsoft {action} AI investment worth ${amount}B",
        "BREAKING: {company} stock {direction} {percent}% on {event}",
        "Musk's {company} announces {action} plans",
        "OpenAI CEO Sam Altman {action} amid {event}",
        "Meta's Zuckerberg announces {product} launch",
        "NVIDIA {direction} as AI chip demand {trend}",
    ],

    # GEOPOLITICS - Russia/Ukraine, Venezuela, China
    "geopolitics": [
        "BREAKING: Russia and Ukraine {action} ceasefire talks",
        "U.S. {action} military options for Venezuela",
        "BREAKING: {country} {action} in major diplomatic shift",
        "Russia-Ukraine: {event} as peace talks {status}",
        "Venezuela's Maduro {action} amid U.S. pressure",
        "China {action} Taiwan tensions with {event}",
        "NATO allies {action} on {region} strategy",
        "BREAKING: U.S. sends troops to {region} amid {crisis}",
        "Maria Corina Machado {action} Venezuela return",
        "Putin and Zelensky {action} direct talks for first time",
    ],

    # ENTERTAINMENT - Movies, awards
    "entertainment": [
        "BREAKING: {movie} breaks box office records with ${amount}M opening",
        "{movie} projected to be highest grossing film of 2025",
        "Box office: {movie} {action} with ${amount}M weekend",
        "{movie} surpasses {competitor} in global box office",
        "Disney announces {movie} sequel following record success",
        "Streaming wars: {movie} draws {amount}M viewers in first week",
    ],
}

# Fill values for templates
FILL_VALUES = {
    # Politics
    "candidate": ["Andrew Yang", "Oprah Winfrey", "Hillary Clinton", "Bernie Sanders",
                  "George Clooney", "LeBron James", "MrBeast", "AOC", "Michelle Obama",
                  "Gavin Newsom", "Pete Buttigieg", "Elizabeth Warren"],
    "percent": ["32", "28", "24", "18", "15", "42", "38"],
    "policy": ["immigration", "economic", "trade", "foreign", "energy", "tax"],
    "amount": ["50", "100", "150", "200", "75", "120"],

    # Fed
    "action": ["raises", "cuts", "holds", "maintains", "increases", "decreases"],
    "bps": ["25", "50", "75", "100"],
    "stance": ["hawkish", "dovish", "neutral", "cautious", "aggressive"],
    "direction": ["hike", "cut", "increase", "decrease"],
    "future": ["more cuts ahead", "pause in hikes", "data-dependent approach", "further tightening"],
    "member": ["Waller", "Bowman", "Jefferson", "Cook", "Barr"],
    "nominee": ["Janet Yellen", "Larry Kudlow", "Kevin Warsh", "himself", "Barron Trump"],
    "trend": ["rises", "falls", "stabilizes", "accelerates", "moderates"],

    # Crypto
    "price": ["85", "90", "95", "100", "105", "110", "115", "120", "150"],
    "target": ["100", "120", "150", "200", "80", "75"],
    "movement": ["rally", "selloff", "surge", "decline"],
    "flow": ["inflow", "outflow"],
    "event": ["institutional buying", "ETF approval", "regulatory news", "whale movements",
              "macro uncertainty", "Fed decision", "halving anticipation"],

    # Tech
    "product": ["GPT-5", "Gemini 2.0", "Claude 4", "new AI assistant", "autonomous agent"],
    "company": ["Tesla", "SpaceX", "X", "Neuralink", "xAI"],
    "topic": ["AI regulation", "X platform changes", "Tesla production", "SpaceX launch"],

    # Geopolitics
    "country": ["Russia", "China", "Iran", "North Korea", "Venezuela"],
    "region": ["Eastern Europe", "Middle East", "South America", "Asia-Pacific", "Taiwan Strait"],
    "status": ["stall", "progress", "break down", "resume"],
    "crisis": ["escalating tensions", "humanitarian concerns", "military buildup"],

    # Entertainment
    "movie": ["A Minecraft Movie", "Superman", "Lilo and Stitch", "Avatar 3", "Spider-Man 4"],
    "competitor": ["Barbie", "Oppenheimer", "Avatar", "Top Gun", "Endgame"],
}

# Sources for each category
SOURCES = {
    "politics": ["AP", "Reuters", "CNN", "Fox News", "Politico", "The Hill", "WSJ"],
    "fed": ["Reuters", "Bloomberg", "CNBC", "WSJ", "Financial Times", "MarketWatch"],
    "crypto": ["CoinDesk", "Cointelegraph", "Bloomberg", "CNBC", "The Block"],
    "tech": ["TechCrunch", "The Verge", "Reuters", "Bloomberg", "WSJ", "Ars Technica"],
    "geopolitics": ["AP", "Reuters", "BBC", "Al Jazeera", "CNN", "NYT"],
    "entertainment": ["Variety", "Deadline", "The Hollywood Reporter", "Box Office Mojo"],
}


class PoliticalNewsGenerator:
    """
    Generates realistic political/economic news for Polymarket testing.

    Covers all major Polymarket categories except sports.
    """

    def __init__(self, polymarket_client=None):
        self.polymarket_client = polymarket_client
        self._market_keywords: List[str] = []
        self._last_refresh = None

        # Category weights (based on Polymarket volume)
        self.category_weights = {
            "politics": 0.35,    # $748M - highest
            "fed": 0.20,         # $139M
            "tech": 0.15,        # $55M
            "crypto": 0.12,      # $16M
            "geopolitics": 0.12, # $16M
            "entertainment": 0.06,  # $13M
        }

    async def refresh_market_keywords(self):
        """Fetch current Polymarket markets to generate relevant news."""
        if not self.polymarket_client:
            return

        try:
            markets = await self.polymarket_client.get_markets(limit=100)
            keywords = set()
            for market in markets:
                # Extract keywords from market questions
                question = market.question.lower()
                for word in question.split():
                    if len(word) > 4 and word.isalpha():
                        keywords.add(word)
            self._market_keywords = list(keywords)[:50]
            self._last_refresh = datetime.utcnow()
            logger.info(f"Refreshed {len(self._market_keywords)} market keywords")
        except Exception as e:
            logger.error(f"Error refreshing market keywords: {e}")

    def _fill_template(self, template: str, category: str) -> str:
        """Fill template placeholders with random values."""
        result = template
        for key, values in FILL_VALUES.items():
            placeholder = "{" + key + "}"
            while placeholder in result:
                result = result.replace(placeholder, random.choice(values), 1)
        return result

    def _choose_category(self) -> str:
        """Choose a random category based on weights."""
        categories = list(self.category_weights.keys())
        weights = list(self.category_weights.values())
        return random.choices(categories, weights=weights, k=1)[0]

    def generate_news(self, category: str = None, count: int = 1) -> List[PoliticalNews]:
        """Generate random political/economic news articles."""
        articles = []

        for _ in range(count):
            # Choose category
            cat = category if category else self._choose_category()

            # Get templates for category
            templates = NEWS_TEMPLATES.get(cat, NEWS_TEMPLATES["politics"])
            template = random.choice(templates)

            # Fill template
            title = self._fill_template(template, cat)

            # Choose source
            sources = SOURCES.get(cat, ["Reuters", "AP"])
            source = random.choice(sources)

            # Determine sentiment from title
            positive_words = ["surge", "rally", "rise", "gain", "success", "breakthrough", "win", "leads"]
            negative_words = ["drop", "fall", "crash", "selloff", "decline", "crisis", "controversy"]

            title_lower = title.lower()
            if any(w in title_lower for w in positive_words):
                sentiment = "positive"
            elif any(w in title_lower for w in negative_words):
                sentiment = "negative"
            else:
                sentiment = "neutral"

            article = PoliticalNews(
                id=f"{cat}_{datetime.utcnow().timestamp()}_{random.randint(1000,9999)}",
                title=title,
                summary=f"Full story: {title}. Analysts and experts are closely monitoring developments.",
                source=source,
                url=f"https://example.com/news/{cat}/{random.randint(10000,99999)}",
                published_at=datetime.utcnow(),
                category=cat,
                topics=[cat],
                sentiment=sentiment,
            )
            articles.append(article)

        return articles

    async def stream_news(
        self,
        interval_seconds: int = 30,
        categories: List[str] = None,
    ) -> AsyncGenerator[PoliticalNews, None]:
        """
        Stream political/economic news at regular intervals.

        Args:
            interval_seconds: Time between news generation
            categories: Filter to specific categories (politics, fed, crypto, tech, geopolitics, entertainment)
        """
        logger.info(f"Starting political news stream (interval: {interval_seconds}s)")
        logger.info(f"Categories: {categories or 'all'}")

        # Refresh market keywords if we have a client
        if self.polymarket_client:
            await self.refresh_market_keywords()

        while True:
            # Generate 1-2 articles per cycle
            count = random.randint(1, 2)

            # Choose category
            if categories:
                cat = random.choice(categories)
            else:
                cat = self._choose_category()

            articles = self.generate_news(category=cat, count=count)

            for article in articles:
                logger.info(f"📰 [{article.category.upper()}] {article.title[:60]}...")
                yield article

            await asyncio.sleep(interval_seconds)


# ============================================================================
# SAMPLE NEWS - Pre-made realistic news for quick testing
# ============================================================================

SAMPLE_POLITICAL_NEWS = [
    # Fed/Monetary
    PoliticalNews(
        id="fed_001",
        title="BREAKING: Federal Reserve raises interest rates by 25 basis points",
        summary="The Federal Reserve announced a 25 basis point rate hike, signaling continued efforts to combat inflation.",
        source="Reuters",
        url="https://reuters.com/fed-rate-hike",
        published_at=datetime.utcnow(),
        category="fed",
        topics=["fed", "rates"],
        sentiment="neutral",
    ),
    PoliticalNews(
        id="fed_002",
        title="Trump nominates Janet Yellen for Federal Reserve Chair position",
        summary="Former President Trump revealed his pick for Fed Chair, sending markets into speculation.",
        source="WSJ",
        url="https://wsj.com/trump-fed-pick",
        published_at=datetime.utcnow(),
        category="fed",
        topics=["trump", "fed"],
        sentiment="neutral",
    ),
    PoliticalNews(
        id="fed_003",
        title="Fed Chair Powell signals dovish stance, hints at rate cuts in 2026",
        summary="Powell's congressional testimony suggests the Fed may pivot to rate cuts sooner than expected.",
        source="Bloomberg",
        url="https://bloomberg.com/powell-testimony",
        published_at=datetime.utcnow(),
        category="fed",
        topics=["fed", "powell"],
        sentiment="positive",
    ),

    # Politics
    PoliticalNews(
        id="pol_001",
        title="BREAKING: Andrew Yang announces 2028 presidential campaign",
        summary="Former presidential candidate Andrew Yang officially enters the 2028 Democratic primary race.",
        source="CNN",
        url="https://cnn.com/yang-2028",
        published_at=datetime.utcnow(),
        category="politics",
        topics=["politics", "election"],
        sentiment="neutral",
    ),
    PoliticalNews(
        id="pol_002",
        title="Poll: Oprah Winfrey leads 2028 Democratic primary with 28%",
        summary="New national poll shows Oprah Winfrey leading the 2028 Democratic field ahead of other candidates.",
        source="Politico",
        url="https://politico.com/oprah-poll",
        published_at=datetime.utcnow(),
        category="politics",
        topics=["politics", "oprah"],
        sentiment="positive",
    ),
    PoliticalNews(
        id="pol_003",
        title="Bernie Sanders surges in early 2028 primary states",
        summary="Senator Bernie Sanders gains momentum in Iowa and New Hampshire ahead of 2028 primaries.",
        source="The Hill",
        url="https://thehill.com/bernie-surge",
        published_at=datetime.utcnow(),
        category="politics",
        topics=["politics", "bernie"],
        sentiment="positive",
    ),

    # Crypto
    PoliticalNews(
        id="crypto_001",
        title="BREAKING: Bitcoin surges past $100K mark amid institutional buying",
        summary="Bitcoin breaks the $100,000 barrier for the first time as major institutions increase holdings.",
        source="CoinDesk",
        url="https://coindesk.com/bitcoin-100k",
        published_at=datetime.utcnow(),
        category="crypto",
        topics=["crypto", "bitcoin"],
        sentiment="positive",
    ),
    PoliticalNews(
        id="crypto_002",
        title="Bitcoin drops to $86K on Fed rate concerns",
        summary="Cryptocurrency selloff intensifies as Federal Reserve signals hawkish stance.",
        source="Bloomberg",
        url="https://bloomberg.com/btc-drop",
        published_at=datetime.utcnow(),
        category="crypto",
        topics=["crypto", "bitcoin"],
        sentiment="negative",
    ),

    # Geopolitics
    PoliticalNews(
        id="geo_001",
        title="BREAKING: Russia and Ukraine announce ceasefire agreement",
        summary="Major breakthrough as Russia and Ukraine agree to ceasefire, ending months of conflict.",
        source="Reuters",
        url="https://reuters.com/ukraine-ceasefire",
        published_at=datetime.utcnow(),
        category="geopolitics",
        topics=["russia", "ukraine", "ceasefire"],
        sentiment="positive",
    ),
    PoliticalNews(
        id="geo_002",
        title="U.S. considering military options for Venezuela, officials say",
        summary="Senior administration officials confirm discussions about potential military intervention in Venezuela.",
        source="AP",
        url="https://apnews.com/venezuela-military",
        published_at=datetime.utcnow(),
        category="geopolitics",
        topics=["venezuela", "military"],
        sentiment="negative",
    ),
    PoliticalNews(
        id="geo_003",
        title="Venezuela's Maduro surrenders to U.S. custody",
        summary="In a stunning development, Venezuelan leader Nicolas Maduro turns himself in to American authorities.",
        source="BBC",
        url="https://bbc.com/maduro-custody",
        published_at=datetime.utcnow(),
        category="geopolitics",
        topics=["venezuela", "maduro"],
        sentiment="positive",
    ),

    # Tech/AI
    PoliticalNews(
        id="tech_001",
        title="BREAKING: OpenAI announces GPT-5, CEO says 'major milestone'",
        summary="OpenAI unveils GPT-5 with significant improvements in reasoning and capabilities.",
        source="TechCrunch",
        url="https://techcrunch.com/gpt5",
        published_at=datetime.utcnow(),
        category="tech",
        topics=["openai", "ai", "gpt"],
        sentiment="positive",
    ),
    PoliticalNews(
        id="tech_002",
        title="Elon Musk announces major Tesla production expansion",
        summary="Tesla CEO reveals plans to double production capacity at Gigafactory Texas.",
        source="Reuters",
        url="https://reuters.com/tesla-expansion",
        published_at=datetime.utcnow(),
        category="tech",
        topics=["musk", "tesla"],
        sentiment="positive",
    ),

    # Entertainment
    PoliticalNews(
        id="ent_001",
        title="BREAKING: A Minecraft Movie breaks box office records with $200M opening",
        summary="The Minecraft Movie shatters expectations with record-breaking opening weekend.",
        source="Variety",
        url="https://variety.com/minecraft-box-office",
        published_at=datetime.utcnow(),
        category="entertainment",
        topics=["movie", "minecraft"],
        sentiment="positive",
    ),
]
