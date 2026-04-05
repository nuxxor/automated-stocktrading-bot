#!/usr/bin/env python3
"""
Test historical price data fetching from Polymarket.

Goal: Fetch price history for BTC daily markets from January 10-15, 2026.
"""

import asyncio
import json
import aiohttp
from datetime import datetime, timezone
from typing import Optional, Dict, List

GAMMA_API_URL = "https://gamma-api.polymarket.com"
CLOB_API_URL = "https://clob.polymarket.com"


async def fetch_all_btc_events(session: aiohttp.ClientSession) -> List[Dict]:
    """Fetch all BTC price events (including closed ones)."""
    all_events = []

    # Fetch active events
    for closed in ["false", "true"]:
        offset = 0
        limit = 200

        while True:
            params = {
                "closed": closed,
                "limit": str(limit),
                "offset": str(offset),
            }

            try:
                async with session.get(f"{GAMMA_API_URL}/events", params=params) as resp:
                    if resp.status != 200:
                        print(f"Error fetching events: {resp.status}")
                        break

                    events = await resp.json()
                    if not events:
                        break

                    for event in events:
                        title = (event.get("title") or "").lower()
                        if "bitcoin price on" in title:
                            all_events.append(event)

                    if len(events) < limit:
                        break

                    offset += limit

            except Exception as e:
                print(f"Error: {e}")
                break

    return all_events


async def fetch_prices_history(
    session: aiohttp.ClientSession,
    token_id: str,
    fidelity: int = 60  # 60 = 1 minute, 1 = 1 second
) -> List[Dict]:
    """Fetch price history from CLOB API."""

    # Try different endpoints
    endpoints = [
        f"{CLOB_API_URL}/prices-history",
        f"{CLOB_API_URL}/price-history",
    ]

    for endpoint in endpoints:
        params = {
            "market": token_id,
            "fidelity": str(fidelity),
        }

        try:
            async with session.get(endpoint, params=params) as resp:
                print(f"  {endpoint}?market={token_id[:20]}... -> {resp.status}")

                if resp.status == 200:
                    data = await resp.json()

                    # Check different response formats
                    if isinstance(data, list):
                        return data
                    elif isinstance(data, dict):
                        if "history" in data:
                            return data["history"]
                        elif "prices" in data:
                            return data["prices"]
                        else:
                            print(f"  Response keys: {list(data.keys())}")
                            return [data]
                else:
                    text = await resp.text()
                    print(f"  Response: {text[:200]}")

        except Exception as e:
            print(f"  Error: {e}")

    return []


async def main():
    print("=" * 70)
    print("POLYMARKET HISTORICAL DATA TEST")
    print("=" * 70)

    async with aiohttp.ClientSession() as session:
        # Step 1: Fetch all BTC events
        print("\n1. Fetching BTC price events...")
        events = await fetch_all_btc_events(session)
        print(f"   Found {len(events)} BTC price events")

        # Step 2: Filter for January 10-15
        target_dates = ["january 10", "january 11", "january 12",
                       "january 13", "january 14", "january 15"]

        filtered_events = []
        for event in events:
            title = (event.get("title") or "").lower()
            for date in target_dates:
                if date in title:
                    filtered_events.append(event)
                    break

        print(f"\n2. Events for January 10-15:")
        for event in filtered_events:
            title = event.get("title", "")
            slug = event.get("slug", "")
            closed = event.get("closed", False)
            end_date = event.get("endDate", "")
            print(f"   - {title}")
            print(f"     Slug: {slug}")
            print(f"     Closed: {closed}")
            print(f"     End: {end_date}")

        if not filtered_events:
            print("   No events found for these dates!")
            return

        # Step 3: Get token IDs and fetch price history
        print("\n3. Fetching price history...")

        for event in filtered_events[:3]:  # Test first 3
            title = event.get("title", "")
            markets = event.get("markets", [])

            print(f"\n   Event: {title}")
            print(f"   Markets: {len(markets)}")

            if not markets:
                continue

            # Get first market with token IDs
            for market in markets[:1]:
                question = market.get("question", "")
                clob_ids = market.get("clobTokenIds", "[]")

                if isinstance(clob_ids, str):
                    try:
                        clob_ids = json.loads(clob_ids)
                    except:
                        clob_ids = []

                if not clob_ids:
                    print(f"   No token IDs for: {question[:50]}")
                    continue

                print(f"   Market: {question[:60]}...")
                print(f"   Token IDs: {len(clob_ids)}")

                # Try fetching history for first token
                token_id = clob_ids[0]
                print(f"   Testing token: {token_id[:30]}...")

                history = await fetch_prices_history(session, token_id)

                if history:
                    print(f"   SUCCESS! Got {len(history)} price points")
                    if history:
                        sample = history[0]
                        print(f"   Sample: {sample}")
                else:
                    print(f"   No history data returned")

        # Step 4: Test CLOB midpoint endpoint
        print("\n4. Testing CLOB midpoint endpoint...")

        if filtered_events:
            event = filtered_events[-1]  # Most recent
            markets = event.get("markets", [])

            if markets:
                market = markets[0]
                clob_ids = market.get("clobTokenIds", "[]")

                if isinstance(clob_ids, str):
                    try:
                        clob_ids = json.loads(clob_ids)
                    except:
                        clob_ids = []

                if clob_ids:
                    token_id = clob_ids[0]

                    # Try midpoint endpoint
                    try:
                        async with session.get(
                            f"{CLOB_API_URL}/midpoint",
                            params={"token_id": token_id}
                        ) as resp:
                            print(f"   Midpoint endpoint: {resp.status}")
                            if resp.status == 200:
                                data = await resp.json()
                                print(f"   Response: {data}")
                    except Exception as e:
                        print(f"   Error: {e}")

        print("\n" + "=" * 70)
        print("TEST COMPLETE")
        print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
