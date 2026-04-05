"""
Desktop notification system for trading signals.
Uses notify-send + sound for alerts.
"""

import subprocess
import os
from typing import Optional
from dataclasses import dataclass


@dataclass
class TradeNotification:
    """Trade notification data."""
    title: str
    body: str
    sound: str = "bell"
    urgency: str = "critical"


class DesktopNotifier:
    """
    Desktop notification sender with sound.
    """

    # Emoji prefixes for different trade types
    ICONS = {
        "buy": "🟢",
        "sell": "🔴",
        "signal": "⚡",
        "poly": "🟣",
        "news": "📰",
    }

    def __init__(self, enabled: bool = True, sound_enabled: bool = True):
        self.enabled = enabled
        self.sound_enabled = sound_enabled
        self._display = os.environ.get('DISPLAY', ':1')

    def _play_sound(self, sound_id: str = "bell"):
        """Play notification sound."""
        if not self.sound_enabled:
            return
        try:
            env = os.environ.copy()
            env['DISPLAY'] = self._display
            subprocess.Popen(
                ["canberra-gtk-play", "-i", sound_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
        except Exception:
            pass

    def send(self, notification: TradeNotification) -> bool:
        """Send a desktop notification with sound."""
        if not self.enabled:
            return False

        try:
            env = os.environ.copy()
            env['DISPLAY'] = self._display

            cmd = [
                "notify-send",
                "-u", notification.urgency,
                notification.title,
                notification.body,
            ]

            subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )

            # Play sound
            self._play_sound(notification.sound)

            return True

        except Exception as e:
            print(f"[NOTIFY] Error: {e}")
            return False

    def trade_buy(self, ticker: str, quantity: int, price: float,
                  catalyst: str = "", paper: bool = True):
        """Send buy trade notification."""
        mode = "[PAPER]" if paper else "[LIVE]"
        icon = self.ICONS["buy"]
        return self.send(TradeNotification(
            title=f"{icon} BUY {ticker}",
            body=f"{mode} {quantity} @ ${price:.2f}\n{catalyst}",
            sound="bell",
            urgency="critical",
        ))

    def trade_sell(self, ticker: str, quantity: int, price: float,
                   reason: str = "", paper: bool = True):
        """Send sell trade notification."""
        mode = "[PAPER]" if paper else "[LIVE]"
        icon = self.ICONS["sell"]
        return self.send(TradeNotification(
            title=f"{icon} SELL {ticker}",
            body=f"{mode} {quantity} @ ${price:.2f}\n{reason}",
            sound="bell",
            urgency="critical",
        ))

    def signal(self, ticker: str, catalyst: str, confidence: int):
        """Send signal detected notification."""
        icon = self.ICONS["signal"]
        return self.send(TradeNotification(
            title=f"{icon} SIGNAL: {ticker}",
            body=f"{catalyst}\nConfidence: {confidence}%",
            sound="message",
            urgency="normal",
        ))

    def poly_trade(self, market: str, direction: str, price: float,
                   amount: float, paper: bool = True):
        """Send Polymarket trade notification."""
        mode = "[PAPER]" if paper else "[LIVE]"
        icon = self.ICONS["poly"]
        dir_emoji = "✅" if direction == "YES" else "❌"
        return self.send(TradeNotification(
            title=f"{icon} POLY {dir_emoji} {direction}",
            body=f"{mode} ${amount:.0f} @ {price:.3f}\n{market[:50]}...",
            sound="bell",
            urgency="critical",
        ))

    def news(self, headline: str):
        """Send news notification (no sound)."""
        icon = self.ICONS["news"]
        return self.send(TradeNotification(
            title=f"{icon} NEWS",
            body=headline[:100],
            sound="message",
            urgency="low",
        ))


# Global notifier instance
_notifier: Optional[DesktopNotifier] = None


def get_notifier(enabled: bool = True) -> DesktopNotifier:
    """Get or create global notifier instance."""
    global _notifier
    if _notifier is None:
        _notifier = DesktopNotifier(enabled=enabled)
    return _notifier


def notify_buy(ticker: str, qty: int, price: float, catalyst: str = "", paper: bool = True):
    """Quick function to send buy notification."""
    return get_notifier().trade_buy(ticker, qty, price, catalyst, paper)


def notify_sell(ticker: str, qty: int, price: float, reason: str = "", paper: bool = True):
    """Quick function to send sell notification."""
    return get_notifier().trade_sell(ticker, qty, price, reason, paper)


def notify_signal(ticker: str, catalyst: str, confidence: int):
    """Quick function to send signal notification."""
    return get_notifier().signal(ticker, catalyst, confidence)


def notify_poly(market: str, direction: str, price: float, amount: float, paper: bool = True):
    """Quick function to send Polymarket notification."""
    return get_notifier().poly_trade(market, direction, price, amount, paper)


def notify_news(headline: str):
    """Quick function to send news notification."""
    return get_notifier().news(headline)
