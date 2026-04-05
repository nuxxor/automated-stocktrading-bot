"""
Telegram notification bot.
"""

import asyncio
import logging
from typing import List, Optional

from telegram import Bot
from telegram.error import TelegramError

from ...core.models import StockSignal
from .formatter import SignalFormatter

logger = logging.getLogger(__name__)


class TelegramNotifier:
    """
    Async Telegram notification sender.

    Handles:
    - Signal notifications
    - Daily summaries
    - Watchlist alerts
    - Backtest results
    """

    def __init__(self, bot_token: str, chat_id: str):
        """
        Initialize Telegram notifier.

        Args:
            bot_token: Telegram bot token from BotFather
            chat_id: Chat ID to send messages to
        """
        self.bot = Bot(token=bot_token)
        self.chat_id = chat_id
        self.formatter = SignalFormatter()
        self._enabled = True

    async def send_signal(self, signal: StockSignal) -> bool:
        """
        Send signal notification to Telegram.

        Args:
            signal: StockSignal to send

        Returns:
            True if sent successfully
        """
        if not self._enabled:
            return False

        try:
            message = self.formatter.format_signal(signal)

            await self.bot.send_message(
                chat_id=self.chat_id,
                text=message,
                parse_mode='Markdown',
                disable_web_page_preview=True
            )

            logger.info(f"Telegram notification sent for {signal.tickers}")
            return True

        except TelegramError as e:
            logger.error(f"Telegram error: {e}")
            return False
        except Exception as e:
            logger.error(f"Unexpected error sending Telegram: {e}")
            return False

    async def send_daily_summary(
        self,
        signals: List[StockSignal],
        stats: dict
    ) -> bool:
        """
        Send daily summary.

        Args:
            signals: List of signals from the day
            stats: Processing statistics

        Returns:
            True if sent successfully
        """
        if not self._enabled:
            return False

        try:
            message = self.formatter.format_daily_summary(signals, stats)

            await self.bot.send_message(
                chat_id=self.chat_id,
                text=message,
                parse_mode='Markdown'
            )

            logger.info("Daily summary sent")
            return True

        except TelegramError as e:
            logger.error(f"Telegram error: {e}")
            return False

    async def send_watchlist_alert(
        self,
        signal: StockSignal,
        note: str = ""
    ) -> bool:
        """
        Send watchlist-specific alert.

        Args:
            signal: Signal for watchlist ticker
            note: User's note about this ticker

        Returns:
            True if sent successfully
        """
        if not self._enabled:
            return False

        try:
            message = self.formatter.format_watchlist_alert(signal, note)

            await self.bot.send_message(
                chat_id=self.chat_id,
                text=message,
                parse_mode='Markdown',
                disable_web_page_preview=True
            )

            logger.info(f"Watchlist alert sent for {signal.tickers}")
            return True

        except TelegramError as e:
            logger.error(f"Telegram error: {e}")
            return False

    async def send_backtest_result(self, result: dict) -> bool:
        """
        Send backtest results.

        Args:
            result: Backtest metrics dictionary

        Returns:
            True if sent successfully
        """
        if not self._enabled:
            return False

        try:
            message = self.formatter.format_backtest_result(result)

            await self.bot.send_message(
                chat_id=self.chat_id,
                text=message,
                parse_mode='Markdown'
            )

            logger.info("Backtest results sent")
            return True

        except TelegramError as e:
            logger.error(f"Telegram error: {e}")
            return False

    async def send_text(self, text: str) -> bool:
        """
        Send plain text message.

        Args:
            text: Message text

        Returns:
            True if sent successfully
        """
        if not self._enabled:
            return False

        try:
            await self.bot.send_message(
                chat_id=self.chat_id,
                text=text
            )
            return True
        except TelegramError as e:
            logger.error(f"Telegram error: {e}")
            return False

    def enable(self) -> None:
        """Enable notifications"""
        self._enabled = True

    def disable(self) -> None:
        """Disable notifications"""
        self._enabled = False

    @property
    def is_enabled(self) -> bool:
        """Check if notifications are enabled"""
        return self._enabled
