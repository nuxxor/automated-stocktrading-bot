"""
Ticker symbol extraction from news text.
"""

import re
from typing import List, Set

from ..core.constants import (
    DOLLAR_TICKER_PATTERN,
    PAREN_TICKER_PATTERN,
    COLON_TICKER_PATTERN,
    STOCK_TICKER_PATTERN,
    TICKER_STOPWORDS,
    ONE_LETTER_TICKERS
)


def extract_tickers(text: str) -> List[str]:
    """
    Extract stock tickers from text.

    Supported formats:
    - $TICKER (most reliable)
    - (TICKER) in parentheses
    - TICKER: with colon
    - "TICKER stock" or "TICKER shares"

    Args:
        text: Input text to search for tickers

    Returns:
        List of valid ticker symbols, sorted alphabetically
    """
    tickers: Set[str] = set()

    # Pattern 1: $TICKER (most reliable)
    dollar_tickers = DOLLAR_TICKER_PATTERN.findall(text)
    tickers.update(dollar_tickers)

    # Pattern 2: (TICKER) in parentheses
    paren_tickers = PAREN_TICKER_PATTERN.findall(text)
    tickers.update(paren_tickers)

    # Pattern 3: TICKER: or TICKER-
    colon_tickers = COLON_TICKER_PATTERN.findall(text)
    tickers.update(colon_tickers)

    # Pattern 4: "TICKER stock" or "TICKER shares"
    stock_tickers = STOCK_TICKER_PATTERN.findall(text)
    tickers.update(stock_tickers)

    # Filter and validate tickers
    valid_tickers = []
    for ticker in tickers:
        ticker = ticker.upper()

        # Skip stopwords
        if ticker in TICKER_STOPWORDS:
            continue

        # Handle 1-letter tickers
        if len(ticker) == 1:
            # Only allow if explicitly marked with $ or in whitelist
            if f'${ticker}' in text or ticker in ONE_LETTER_TICKERS:
                valid_tickers.append(ticker)
        elif len(ticker) >= 2:
            valid_tickers.append(ticker)

    return sorted(list(set(valid_tickers)))


def validate_ticker(ticker: str) -> bool:
    """
    Validate if a string is a valid ticker symbol.

    Args:
        ticker: Potential ticker symbol

    Returns:
        True if valid ticker format
    """
    # Must be uppercase letters only
    if not ticker.isalpha() or not ticker.isupper():
        return False

    # Length check (1-5 characters)
    if not 1 <= len(ticker) <= 5:
        return False

    # Not in stopwords
    if ticker in TICKER_STOPWORDS:
        return False

    return True


def find_tickers_with_context(text: str, context_window: int = 50) -> List[dict]:
    """
    Extract tickers with surrounding context.

    Args:
        text: Input text
        context_window: Number of characters before/after ticker

    Returns:
        List of dicts with ticker and context
    """
    results = []

    # Find all $TICKER occurrences with position
    for match in DOLLAR_TICKER_PATTERN.finditer(text):
        ticker = match.group(1)
        start = max(0, match.start() - context_window)
        end = min(len(text), match.end() + context_window)

        results.append({
            'ticker': ticker,
            'context': text[start:end].strip(),
            'position': match.start()
        })

    return results


def normalize_ticker(ticker: str) -> str:
    """
    Normalize ticker symbol.

    Args:
        ticker: Raw ticker string

    Returns:
        Normalized uppercase ticker
    """
    # Remove common prefixes/suffixes
    ticker = ticker.strip()

    # Remove $ prefix if present
    if ticker.startswith('$'):
        ticker = ticker[1:]

    # Remove exchange suffixes (e.g., .N, .O)
    if '.' in ticker:
        ticker = ticker.split('.')[0]

    return ticker.upper()


def extract_primary_ticker(text: str, headline_tickers: List[str] = None) -> str:
    """
    Extract the most relevant (primary) ticker from text.

    Priority:
    1. First $TICKER mention
    2. First headline ticker
    3. First extracted ticker

    Args:
        text: Input text
        headline_tickers: Tickers already found in headline

    Returns:
        Primary ticker or empty string
    """
    # Check for $TICKER first
    dollar_match = DOLLAR_TICKER_PATTERN.search(text)
    if dollar_match:
        return dollar_match.group(1).upper()

    # Check headline tickers
    if headline_tickers and len(headline_tickers) > 0:
        return headline_tickers[0]

    # Fall back to any extracted ticker
    all_tickers = extract_tickers(text)
    return all_tickers[0] if all_tickers else ""
