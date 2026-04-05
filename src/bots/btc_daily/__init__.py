"""
BTC Daily Price Range Trading Bot for Polymarket.

Automated grid trading strategy for daily Bitcoin price markets.
"""

from .bot import BTCDailyBot
from .config import BotConfig

__all__ = ["BTCDailyBot", "BotConfig"]
