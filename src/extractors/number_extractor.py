"""
Number extraction utilities for financial data.
"""

import re
from typing import List, Optional, Tuple

from ..core.constants import (
    DOLLAR_AMOUNT_PATTERNS,
    PERCENTAGE_PATTERN,
    PRICE_PER_SHARE_PATTERN,
    EPS_PAIR_PATTERN,
    REVENUE_BEAT_PATTERN,
    SALES_RESULT_PATTERN,
)


def extract_dollar_amounts(text: str) -> List[float]:
    """
    Extract dollar amounts from text, normalized to millions.

    Supports:
    - $X million/billion/trillion
    - X million/billion USD
    - USD X million/billion

    Args:
        text: Input text

    Returns:
        List of amounts in millions
    """
    amounts = []

    for pattern in DOLLAR_AMOUNT_PATTERNS:
        for match in pattern.finditer(text):
            num_str = match.group(1).replace(',', '')
            unit = match.group(2).lower()

            try:
                num = float(num_str)

                # Convert to millions
                if unit in ('trillion',):
                    num *= 1_000_000
                elif unit in ('b', 'bn', 'billion'):
                    num *= 1000
                # million, M, mn stay as-is

                amounts.append(num)
            except ValueError:
                continue

    return amounts


def extract_percentages(text: str) -> List[float]:
    """
    Extract percentage values from text.

    Args:
        text: Input text

    Returns:
        List of percentage values
    """
    percentages = []

    for match in PERCENTAGE_PATTERN.finditer(text):
        try:
            pct = float(match.group(1))
            percentages.append(pct)
        except ValueError:
            continue

    return percentages


def extract_price_per_share(text: str) -> Optional[float]:
    """
    Extract price per share from M&A news.

    Args:
        text: Input text

    Returns:
        Price per share or None
    """
    match = PRICE_PER_SHARE_PATTERN.search(text)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass
    return None


def extract_eps_data(text: str) -> Optional[dict]:
    """
    Extract EPS actual vs expected data.

    Handles negative EPS values.

    Args:
        text: Input text

    Returns:
        Dict with eps_actual, eps_expected, beat_pct or None
    """
    match = EPS_PAIR_PATTERN.search(text)
    if not match:
        return None

    try:
        actual = float(match.group('num1'))
        expected = float(match.group('num2'))

        # Handle negative signs
        if match.group('sign1'):
            actual = -actual
        if match.group('sign2'):
            expected = -expected

        # Calculate beat percentage
        # Handle edge cases for denominator
        if abs(expected) > 1e-6:
            denom = abs(expected)
        else:
            denom = max(1e-6, abs(actual))

        surprise = actual - expected
        beat_pct = (surprise / denom) * 100

        return {
            'eps_actual': actual,
            'eps_expected': expected,
            'beat_pct': beat_pct,
            'is_beat': actual > expected
        }
    except (ValueError, ZeroDivisionError):
        return None


def extract_revenue_beat(text: str) -> Optional[dict]:
    """
    Extract revenue actual vs expected data.

    Args:
        text: Input text

    Returns:
        Dict with revenue_actual, revenue_expected, beat_pct or None
    """
    match = REVENUE_BEAT_PATTERN.search(text)
    if not match:
        return None

    try:
        rev_actual = float(match.group(1).replace(',', ''))
        rev_expected = float(match.group(3).replace(',', ''))

        # Handle units
        unit1 = (match.group(2) or '').lower()
        unit2 = (match.group(4) or '').lower()

        if unit1 in ('b', 'bn', 'billion'):
            rev_actual *= 1000
        if unit2 in ('b', 'bn', 'billion'):
            rev_expected *= 1000

        # Calculate beat percentage
        if abs(rev_expected) > 1e-6:
            denom = abs(rev_expected)
        else:
            denom = max(1e-6, abs(rev_actual))

        beat_pct = ((rev_actual - rev_expected) / denom) * 100

        return {
            'revenue_actual': rev_actual,
            'revenue_expected': rev_expected,
            'beat_pct': beat_pct,
            'is_beat': rev_actual > rev_expected
        }
    except (ValueError, ZeroDivisionError):
        return None


def extract_sales_data(text: str) -> Optional[dict]:
    """
    Extract sales/revenue data from Benzinga format.

    Handles: "Sales $93.220M Miss $93.233M Estimate"
             "Sales $100M Beats $95M Estimate"

    Args:
        text: Input text

    Returns:
        Dict with sales_actual, sales_expected, beat_pct, is_beat, is_miss or None
    """
    match = SALES_RESULT_PATTERN.search(text)
    if not match:
        return None

    try:
        sales_actual = float(match.group(1).replace(',', ''))
        indicator = match.group(3).lower()
        sales_expected = float(match.group(4).replace(',', ''))

        # Handle units
        unit1 = (match.group(2) or '').lower()
        unit2 = (match.group(5) or '').lower()

        if unit1 in ('b', 'bn', 'billion'):
            sales_actual *= 1000
        if unit2 in ('b', 'bn', 'billion'):
            sales_expected *= 1000

        # Determine if it's a beat or miss based on indicator word
        is_beat_indicator = indicator in ('beat', 'beats', 'top', 'topped')
        is_miss_indicator = indicator in ('miss', 'misses', 'fell short')

        # Calculate beat percentage
        if abs(sales_expected) > 1e-6:
            denom = abs(sales_expected)
        else:
            denom = max(1e-6, abs(sales_actual))

        beat_pct = ((sales_actual - sales_expected) / denom) * 100

        return {
            'sales_actual': sales_actual,
            'sales_expected': sales_expected,
            'beat_pct': beat_pct,
            'is_beat': is_beat_indicator or (sales_actual > sales_expected),
            'is_miss': is_miss_indicator or (sales_actual < sales_expected),
        }
    except (ValueError, ZeroDivisionError):
        return None


def extract_stake_percentage(text: str) -> Optional[float]:
    """
    Extract stake percentage from activist/13D filings.

    Args:
        text: Input text

    Returns:
        Stake percentage or None
    """
    # Pattern: X% stake
    pattern = re.compile(r'([\d\.]+)%\s+stake', re.IGNORECASE)
    match = pattern.search(text)

    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass

    return None


def extract_dividend_per_share(text: str) -> Optional[float]:
    """
    Extract dividend per share amount.

    Args:
        text: Input text

    Returns:
        Dividend per share or None
    """
    pattern = re.compile(r'\$(\d+(?:\.\d+)?)\s+per\s+share', re.IGNORECASE)
    match = pattern.search(text)

    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass

    return None


def extract_price_target(text: str) -> Optional[float]:
    """
    Extract analyst price target.

    Args:
        text: Input text

    Returns:
        Price target or None
    """
    pattern = re.compile(r'price\s+target.*?\$([\d\.]+)', re.IGNORECASE)
    match = pattern.search(text)

    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass

    return None


def extract_contract_value(text: str) -> Optional[float]:
    """
    Extract contract value in millions.

    Args:
        text: Input text

    Returns:
        Contract value in millions or None
    """
    amounts = extract_dollar_amounts(text)
    return max(amounts) if amounts else None


def parse_financial_number(text: str) -> Optional[float]:
    """
    Parse a financial number string.

    Handles:
    - Commas as thousand separators
    - B/M/K suffixes
    - $ prefix

    Args:
        text: Number string (e.g., "$1.5B", "100M", "1,000")

    Returns:
        Parsed float or None
    """
    text = text.strip().upper()

    # Remove $ prefix
    if text.startswith('$'):
        text = text[1:]

    # Remove commas
    text = text.replace(',', '')

    # Handle suffixes
    multiplier = 1
    if text.endswith('T'):
        multiplier = 1_000_000_000_000
        text = text[:-1]
    elif text.endswith('B') or text.endswith('BN'):
        multiplier = 1_000_000_000
        text = text.rstrip('BN')
    elif text.endswith('M') or text.endswith('MN'):
        multiplier = 1_000_000
        text = text.rstrip('MN')
    elif text.endswith('K'):
        multiplier = 1_000
        text = text[:-1]

    try:
        return float(text) * multiplier
    except ValueError:
        return None
