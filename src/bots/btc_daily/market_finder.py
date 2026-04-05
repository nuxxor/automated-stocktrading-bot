"""
BTC Daily Market Finder.

Finds today's "Bitcoin price on {date}?" event and selects the closest
price range market on Polymarket.
"""

import re
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, List
from dataclasses import dataclass

import aiohttp

logger = logging.getLogger(__name__)

# Month names for parsing
MONTH_NAMES = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12
}


@dataclass
class BTCOutcomeInfo:
    """Information about a single price range market."""
    name: str
    token_id: str
    price: float
    low: Optional[float]
    high: Optional[float]
    yes_token_id: Optional[str] = None
    no_token_id: Optional[str] = None
    yes_price: Optional[float] = None
    no_price: Optional[float] = None

    def contains(self, spot_price: float) -> bool:
        """Return True if the spot price is within the range."""
        if self.low is not None and spot_price < self.low:
            return False
        if self.high is not None and spot_price >= self.high:
            return False
        return True

    def distance_to(self, spot_price: float) -> float:
        """Distance from spot to the outcome range (0 if inside)."""
        if self.contains(spot_price):
            return 0.0
        if self.low is not None and spot_price < self.low:
            return self.low - spot_price
        if self.high is not None and spot_price >= self.high:
            return spot_price - self.high
        return float("inf")


@dataclass
class BTCMarketInfo:
    """Information about a BTC daily price event."""
    question: str
    slug: str
    condition_id: str
    outcomes: List[BTCOutcomeInfo]
    volume_24h: float
    liquidity: float
    end_date: datetime
    market_date: datetime
    active: bool

    def get_outcome_by_token_id(self, token_id: str) -> Optional[BTCOutcomeInfo]:
        """Find outcome by token id."""
        for outcome in self.outcomes:
            if outcome.token_id == token_id:
                return outcome
        return None


class BTCMarketFinder:
    """
    Finds and monitors daily BTC price range markets on Polymarket.

    These markets follow the pattern:
    "Bitcoin price on January 7?"
    """

    GAMMA_API_URL = "https://gamma-api.polymarket.com"
    CLOB_API_URL = "https://clob.polymarket.com"
    COINBASE_SPOT_URL = "https://api.coinbase.com/v2/prices/spot?currency=USD"
    BINANCE_SPOT_URL = "https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT"

    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None
        self._cached_events: List[Dict] = []
        self._cache_time: Optional[datetime] = None
        self._cache_duration = timedelta(minutes=2)

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create HTTP session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self):
        """Close HTTP session."""
        if self._session and not self._session.closed:
            await self._session.close()

    def _normalize_label(self, label: str) -> str:
        """Normalize label text for parsing."""
        text = label.lower().strip()
        text = text.replace("\u2013", "-")
        text = text.replace("\u2014", "-")
        text = text.replace("\u2264", "<=")
        text = text.replace("\u2265", ">=")
        return text

    def _parse_number(self, raw: str) -> Optional[float]:
        """Parse a numeric string like '78,000' or '80k'."""
        value = raw.strip().lower()
        value = value.replace("$", "").replace(",", "")
        multiplier = 1
        if value.endswith("k"):
            multiplier = 1000
            value = value[:-1]
        elif value.endswith("m"):
            multiplier = 1_000_000
            value = value[:-1]
        try:
            return float(value) * multiplier
        except ValueError:
            return None

    def _format_range_label(self, low: Optional[float], high: Optional[float]) -> str:
        """Format a range label for logging."""
        if low is None and high is None:
            return "unknown"
        if low is None:
            return f"<{high:,.0f}"
        if high is None:
            return f">{low:,.0f}"
        return f"{low:,.0f}-{high:,.0f}"

    def _parse_range_from_question(
        self,
        question: str
    ) -> tuple[Optional[float], Optional[float]]:
        """Parse a price range from a market question."""
        normalized = self._normalize_label(question)

        between_match = re.search(
            r"between\s+\$?([0-9][0-9,\.]*[kKmM]?)\s+and\s+\$?([0-9][0-9,\.]*[kKmM]?)",
            normalized,
        )
        if between_match:
            low = self._parse_number(between_match.group(1))
            high = self._parse_number(between_match.group(2))
            if low is not None and high is not None:
                if low > high:
                    low, high = high, low
                return low, high

        less_match = re.search(
            r"(less than|under|below)\s+\$?([0-9][0-9,\.]*[kKmM]?)",
            normalized,
        )
        if less_match:
            high = self._parse_number(less_match.group(2))
            return None, high

        greater_match = re.search(
            r"(greater than|more than|over|above|at least|>=)\s+\$?([0-9][0-9,\.]*[kKmM]?)",
            normalized,
        )
        if greater_match:
            low = self._parse_number(greater_match.group(2))
            return low, None

        return None, None

    def _parse_market_date(self, question: str) -> Optional[datetime]:
        """
        Parse the date from market question.

        Example: "Bitcoin price on January 7?"
        Returns: datetime(2026, 1, 7)
        """
        pattern = r"bitcoin price on\s+(\w+)\s+(\d{1,2})"
        match = re.search(pattern, question, re.IGNORECASE)

        if not match:
            return None

        month_name = match.group(1).lower()
        day = int(match.group(2))

        month = MONTH_NAMES.get(month_name)
        if not month:
            return None

        year = datetime.now().year
        current_month = datetime.now().month
        if month < current_month and current_month >= 11:
            year += 1

        try:
            return datetime(year, month, day)
        except ValueError:
            return None

    def _parse_event_markets(self, event: Dict) -> List[BTCOutcomeInfo]:
        """Extract price range markets from a BTC price event."""
        parsed: List[BTCOutcomeInfo] = []

        for market in event.get("markets", []) or []:
            if not market.get("active", True) or market.get("closed", False):
                continue

            question = market.get("question", "")
            low, high = self._parse_range_from_question(question)
            if low is None and high is None:
                continue

            outcomes = market.get("outcomes", "[]")
            outcome_prices = market.get("outcomePrices", "[]")
            token_ids = market.get("clobTokenIds", "[]")

            if isinstance(outcomes, str):
                try:
                    outcomes = json.loads(outcomes)
                except json.JSONDecodeError:
                    outcomes = []

            if isinstance(outcome_prices, str):
                try:
                    outcome_prices = json.loads(outcome_prices)
                except json.JSONDecodeError:
                    outcome_prices = []

            if isinstance(token_ids, str):
                try:
                    token_ids = json.loads(token_ids)
                except json.JSONDecodeError:
                    token_ids = []

            yes_index = None
            no_index = None
            for idx, outcome_name in enumerate(outcomes):
                outcome_normalized = str(outcome_name).strip().lower()
                if outcome_normalized == "yes":
                    yes_index = idx
                elif outcome_normalized == "no":
                    no_index = idx

            if (
                yes_index is None
                or no_index is None
                or yes_index >= len(token_ids)
                or no_index >= len(token_ids)
            ):
                continue

            yes_price = None
            no_price = None
            if yes_index < len(outcome_prices):
                try:
                    yes_price = float(outcome_prices[yes_index])
                except (TypeError, ValueError):
                    yes_price = None
            if no_index < len(outcome_prices):
                try:
                    no_price = float(outcome_prices[no_index])
                except (TypeError, ValueError):
                    no_price = None

            price = no_price if no_price is not None else 0.0

            label = self._format_range_label(low, high)
            parsed.append(BTCOutcomeInfo(
                name=label,
                token_id=token_ids[no_index],
                price=price,
                low=low,
                high=high,
                yes_token_id=token_ids[yes_index],
                no_token_id=token_ids[no_index],
                yes_price=yes_price,
                no_price=no_price,
            ))

        return parsed

    async def _fetch_events(self) -> List[Dict]:
        """Fetch BTC price events from Gamma API."""
        now = datetime.now()
        if self._cache_time and now - self._cache_time < self._cache_duration:
            return self._cached_events

        session = await self._get_session()
        btc_events: List[Dict] = []

        limit = 200
        max_pages = 50
        offset = 0

        for _ in range(max_pages):
            params = {
                "active": "true",
                "closed": "false",
                "limit": str(limit),
                "offset": str(offset),
            }

            try:
                async with session.get(
                    f"{self.GAMMA_API_URL}/events",
                    params=params
                ) as resp:
                    if resp.status != 200:
                        logger.error(f"Gamma API error: {resp.status}")
                        break

                    events = await resp.json()
                    if not events:
                        break

                    for event in events:
                        title = (event.get("title") or "").lower()
                        if "bitcoin price on" in title:
                            btc_events.append(event)

                    if len(events) < limit:
                        break

                    offset += limit

            except Exception as e:
                logger.error(f"Event fetch error: {e}")
                break

        self._cached_events = btc_events
        self._cache_time = now

        logger.info(f"Found {len(btc_events)} BTC price events")
        return btc_events

    async def get_spot_price(self) -> Optional[float]:
        """Get current BTC spot price in USD."""
        session = await self._get_session()

        sources = [
            ("binance", self.BINANCE_SPOT_URL),
            ("coinbase", self.COINBASE_SPOT_URL),
        ]

        for name, url in sources:
            try:
                async with session.get(url, timeout=10) as resp:
                    if resp.status != 200:
                        continue

                    data = await resp.json()
                    if name == "coinbase":
                        amount = data.get("data", {}).get("amount")
                        if amount:
                            return float(amount)
                    elif name == "binance":
                        price = data.get("price")
                        if price:
                            return float(price)
            except Exception as e:
                logger.debug(f"Spot price fetch failed ({name}): {e}")
                continue

        logger.warning("Could not fetch BTC spot price")
        return None

    def select_closest_outcome(
        self,
        market: BTCMarketInfo,
        spot_price: float
    ) -> Optional[BTCOutcomeInfo]:
        """Pick the outcome whose range is closest to spot price."""
        best: Optional[BTCOutcomeInfo] = None
        best_distance: Optional[float] = None

        for outcome in market.outcomes:
            distance = outcome.distance_to(spot_price)
            if best_distance is None or distance < best_distance:
                best = outcome
                best_distance = distance
                continue

            if best is None or distance != best_distance:
                continue

            if outcome.low is not None and best.low is not None:
                if outcome.low > best.low:
                    best = outcome
                    continue
            elif outcome.low is not None and best.low is None:
                best = outcome
                continue

            if outcome.price < best.price:
                best = outcome

        return best

    async def find_todays_market(self) -> Optional[BTCMarketInfo]:
        """Find the active BTC price event that closes soonest."""
        events = await self._fetch_events()

        if not events:
            logger.warning("No BTC price events found")
            return None

        now = datetime.now(timezone.utc)
        candidates: List[BTCMarketInfo] = []

        for event in events:
            end_date_str = event.get("endDate", "")
            try:
                end_date = datetime.fromisoformat(end_date_str.replace("Z", "+00:00"))
            except Exception:
                continue

            if end_date <= now:
                continue

            question = event.get("title", "")
            market_date = self._parse_market_date(question)
            if not market_date:
                market_date = datetime(end_date.year, end_date.month, end_date.day)

            outcomes = self._parse_event_markets(event)
            if not outcomes:
                continue

            candidates.append(BTCMarketInfo(
                question=question,
                slug=event.get("slug", ""),
                condition_id=str(event.get("id", "")),
                outcomes=outcomes,
                volume_24h=float(event.get("volume24hr", 0)),
                liquidity=float(event.get("liquidity", 0)),
                end_date=end_date,
                market_date=market_date,
                active=event.get("active", False),
            ))

        if not candidates:
            logger.warning("No active BTC price events found")
            return None

        market = min(candidates, key=lambda m: m.end_date)

        logger.info(f"Found today's market: {market.question}")
        logger.info(f"  Ends at: {market.end_date}")

        return market

    async def find_market_by_date(self, target_date: datetime) -> Optional[BTCMarketInfo]:
        """Find BTC price event for a specific date."""
        events = await self._fetch_events()

        for event in events:
            question = event.get("title", "")
            market_date = self._parse_market_date(question)

            if market_date and market_date.date() == target_date.date():
                outcomes = self._parse_event_markets(event)
                if not outcomes:
                    continue

                end_date_str = event.get("endDate", "")
                try:
                    end_date = datetime.fromisoformat(end_date_str.replace("Z", "+00:00"))
                except Exception:
                    end_date = datetime.now(timezone.utc)

                return BTCMarketInfo(
                    question=question,
                    slug=event.get("slug", ""),
                    condition_id=str(event.get("id", "")),
                    outcomes=outcomes,
                    volume_24h=float(event.get("volume24hr", 0)),
                    liquidity=float(event.get("liquidity", 0)),
                    end_date=end_date,
                    market_date=market_date,
                    active=event.get("active", False),
                )

        return None

    async def get_current_price(self, token_id: str) -> Optional[float]:
        """
        Get current price from order book.

        Returns the best ask price (what you'd pay to buy).
        """
        session = await self._get_session()

        try:
            async with session.get(
                f"{self.CLOB_API_URL}/book",
                params={"token_id": token_id}
            ) as resp:
                if resp.status != 200:
                    return None

                book = await resp.json()

                asks = book.get("asks", [])
                if asks:
                    return float(asks[0].get("price", 0))

                bids = book.get("bids", [])
                if bids:
                    return float(bids[0].get("price", 0))

                return None

        except Exception as e:
            logger.error(f"Error getting price: {e}")
            return None

    async def get_order_book(self, token_id: str) -> Dict[str, List]:
        """Get full order book for a token."""
        session = await self._get_session()

        try:
            async with session.get(
                f"{self.CLOB_API_URL}/book",
                params={"token_id": token_id}
            ) as resp:
                if resp.status != 200:
                    return {"bids": [], "asks": []}

                return await resp.json()

        except Exception as e:
            logger.error(f"Error getting order book: {e}")
            return {"bids": [], "asks": []}


async def test_market_finder():
    """Test the market finder."""
    finder = BTCMarketFinder()

    try:
        print("Searching for today's BTC market...")
        market = await finder.find_todays_market()

        if market:
            print(f"\n{'=' * 60}")
            print(f"MARKET FOUND: {market.question}")
            print(f"{'=' * 60}")
            print(f"Slug: {market.slug}")
            print(f"Market Date: {market.market_date.strftime('%B %d, %Y')}")
            print(f"End Date: {market.end_date}")
            print(f"Active: {market.active}")
            print()
            print(f"Ranges: {len(market.outcomes)}")
            for outcome in market.outcomes[:5]:
                print(f"  {outcome.name} @ ${outcome.price:.3f}")

            spot = await finder.get_spot_price()
            if spot:
                print(f"\nSpot Price: ${spot:,.2f}")
                chosen = finder.select_closest_outcome(market, spot)
                if chosen:
                    print(f"Closest Range: {chosen.name} @ ${chosen.price:.3f}")

        else:
            print("No market found for today!")

    finally:
        await finder.close()


if __name__ == "__main__":
    import asyncio
    asyncio.run(test_market_finder())
