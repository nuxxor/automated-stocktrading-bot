"""
Streaming price cache for Interactive Brokers via ib_insync.

Goal: avoid repeated snapshot requests by keeping a small set of streaming
subscriptions alive and serving fresh prices from memory.
"""

from __future__ import annotations

import asyncio
import math
import time
from dataclasses import dataclass
from typing import Dict, Optional

from ib_insync import IB


@dataclass
class _Subscription:
    contract: object
    ticker: object
    last_price: Optional[float] = None
    updated_at: float = 0.0  # time.time()


class IBPriceCache:
    """
    Maintains streaming market data subscriptions and a small in-memory cache.

    Notes:
    - Requires an active IB connection.
    - Uses `reqMktData(..., snapshot=False)` and listens to `ticker.updateEvent`.
    """

    def __init__(
        self,
        ib: IB,
        max_subscriptions: int = 200,
        stale_after_s: float = 5.0,
    ):
        self._ib = ib
        self._max_subscriptions = max_subscriptions
        self._stale_after_s = stale_after_s

        self._subs: Dict[str, _Subscription] = {}
        self._order: Dict[str, float] = {}  # symbol -> last_touch time.time()
        self._lock = asyncio.Lock()

    def close(self) -> None:
        """Cancel all subscriptions and clear cache."""
        for symbol, sub in list(self._subs.items()):
            try:
                sub.ticker.updateEvent -= self._on_ticker_update
            except Exception:
                pass
            try:
                self._ib.cancelMktData(sub.contract)
            except Exception:
                pass
            self._subs.pop(symbol, None)
            self._order.pop(symbol, None)

    def _touch(self, symbol: str) -> None:
        self._order[symbol] = time.time()

    def _extract_price(self, ticker: object) -> Optional[float]:
        # First, try to get bid/ask for midpoint calculation (best for extended hours)
        bid = getattr(ticker, "bid", None)
        ask = getattr(ticker, "ask", None)

        try:
            if bid is not None and ask is not None:
                bid_f = float(bid)
                ask_f = float(ask)
                if math.isfinite(bid_f) and math.isfinite(ask_f) and bid_f > 0 and ask_f > 0:
                    # Use midpoint if spread is reasonable (< 10%)
                    spread_pct = (ask_f - bid_f) / bid_f * 100
                    if spread_pct < 10:
                        midpoint = (bid_f + ask_f) / 2
                        return midpoint
                    # Wide spread - use ask (safer for stop loss calculations)
                    return ask_f
        except Exception:
            pass

        # Fallback: try marketPrice() or midpoint() methods
        for fn in ("marketPrice", "midpoint"):
            try:
                value = getattr(ticker, fn)()
                value = float(value)
                if math.isfinite(value) and value > 0:
                    return value
            except Exception:
                pass

        # Last resort: individual fields
        candidates = [
            getattr(ticker, "last", None),
            getattr(ticker, "close", None),
            getattr(ticker, "bid", None),
            getattr(ticker, "ask", None),
        ]
        for price in candidates:
            try:
                if price is None:
                    continue
                price = float(price)
                if math.isfinite(price) and price > 0:
                    return price
            except Exception:
                continue

        return None

    def _on_ticker_update(self, ticker: object) -> None:
        contract = getattr(ticker, "contract", None)
        symbol = getattr(contract, "symbol", None) if contract else None
        if not symbol:
            return
        symbol = str(symbol).upper()
        sub = self._subs.get(symbol)
        if not sub:
            return
        price = self._extract_price(ticker)
        if price is None:
            return
        sub.last_price = price
        sub.updated_at = time.time()
        self._touch(symbol)

    def _evict_if_needed(self) -> None:
        if len(self._subs) <= self._max_subscriptions:
            return
        # Evict least-recently-touched
        oldest_symbol = min(self._order.items(), key=lambda kv: kv[1])[0]
        sub = self._subs.pop(oldest_symbol, None)
        self._order.pop(oldest_symbol, None)
        if not sub:
            return
        try:
            sub.ticker.updateEvent -= self._on_ticker_update
        except Exception:
            pass
        try:
            self._ib.cancelMktData(sub.contract)
        except Exception:
            pass

    def get_cached_price(self, symbol: str) -> Optional[float]:
        """Return cached price if fresh enough."""
        symbol = symbol.upper()
        sub = self._subs.get(symbol)
        if not sub or sub.last_price is None:
            return None
        if (time.time() - sub.updated_at) > self._stale_after_s:
            return None
        return sub.last_price

    def subscribe(self, contract: object) -> None:
        """Ensure streaming subscription exists for contract.symbol."""
        symbol = getattr(contract, "symbol", None)
        if not symbol:
            return
        symbol = str(symbol).upper()
        if symbol in self._subs:
            self._touch(symbol)
            return

        ticker = self._ib.reqMktData(contract, "", snapshot=False, regulatorySnapshot=False)
        try:
            ticker.updateEvent += self._on_ticker_update
        except Exception:
            # If event wiring fails, we can still poll the ticker later.
            pass

        sub = _Subscription(contract=contract, ticker=ticker)
        # Try immediate extraction (some fields might already be populated).
        price = self._extract_price(ticker)
        if price is not None:
            sub.last_price = price
            sub.updated_at = time.time()

        self._subs[symbol] = sub
        self._touch(symbol)
        self._evict_if_needed()

    async def get_price(
        self,
        contract: object,
        timeout_s: float = 1.0,
        allow_stale: bool = True,
    ) -> Optional[float]:
        """
        Get a price quickly, preferring streaming cache.

        If no fresh price arrives within `timeout_s`, return the last known price
        if `allow_stale` is True.
        """
        symbol = getattr(contract, "symbol", None)
        if not symbol:
            return None
        symbol = str(symbol).upper()

        async with self._lock:
            self.subscribe(contract)
            sub = self._subs.get(symbol)

        if not sub:
            return None

        cached = self.get_cached_price(symbol)
        if cached is not None:
            return cached

        start = time.time()
        while (time.time() - start) < max(0.0, timeout_s):
            # Poll in case updateEvent isn't wired/triggered.
            price = self._extract_price(sub.ticker)
            if price is not None:
                sub.last_price = price
                sub.updated_at = time.time()
                self._touch(symbol)
                return price
            await asyncio.sleep(0.05)

        if allow_stale:
            return sub.last_price
        return None

