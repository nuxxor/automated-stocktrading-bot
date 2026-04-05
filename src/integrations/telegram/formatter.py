"""
Telegram message formatting.

Enhanced with:
- Enriched signal context (market cap, source quality, freshness)
- Signal direction indicators (bullish/bearish)
- Cluster information
- Historical performance context
"""

from typing import Dict, List, Optional

from ...core.models import StockSignal, ProcessingStats
from ...core.enums import CatalystType, CATALYST_EMOJI


class SignalFormatter:
    """Format signals for Telegram messages"""

    # Direction indicators
    DIRECTION_EMOJI = {
        'bullish': '🟢',
        'bearish': '🔴',
        'neutral': '⚪'
    }

    # Freshness indicators
    FRESHNESS_EMOJI = {
        'breaking': '🔥',
        'fresh': '✨',
        'recent': '🕐',
        'aging': '⏳',
        'stale': '📅'
    }

    # Source tier indicators
    SOURCE_TIER_EMOJI = {
        'premium': '⭐',
        'mainstream': '📰',
        'community': '👥',
        'wire': '📡',
        'unknown': '❓'
    }

    def format_signal(self, signal: StockSignal, show_enrichment: bool = True) -> str:
        """
        Format signal as Telegram message.

        Args:
            signal: StockSignal to format
            show_enrichment: Include enrichment context (default True)

        Returns:
            Formatted markdown message
        """
        emoji = CATALYST_EMOJI.get(signal.catalyst_type, "🔔")

        # Direction indicator
        direction = getattr(signal, 'signal_direction', 'bullish')
        direction_emoji = self.DIRECTION_EMOJI.get(direction, '🟢')

        message = f"{direction_emoji}{emoji} *{signal.catalyst_type.value}*\n\n"
        message += f"*Tickers:* {', '.join(f'${t}' for t in signal.tickers)}\n"
        message += f"*Confidence:* {signal.confidence}/100\n"

        # Add enrichment info if available and enabled
        if show_enrichment:
            enrichment_line = self._format_enrichment_line(signal)
            if enrichment_line:
                message += enrichment_line

        message += f"\n_{signal.headline}_\n\n"

        # Add catalyst-specific details
        if signal.earnings_beat_pct is not None:
            message += f"📊 EPS Beat: {signal.earnings_beat_pct:.1f}%\n"
            if signal.eps_actual is not None and signal.eps_expected is not None:
                message += f"   Actual: ${signal.eps_actual:.2f} vs Expected: ${signal.eps_expected:.2f}\n"

        if signal.deal_value_millions:
            value = signal.deal_value_millions
            if value >= 1000:
                message += f"💰 Deal Value: ${value/1000:.1f}B\n"
            else:
                message += f"💰 Deal Value: ${value:.0f}M\n"

        if signal.contract_value_millions:
            value = signal.contract_value_millions
            if value >= 1000:
                message += f"📝 Contract: ${value/1000:.1f}B\n"
            else:
                message += f"📝 Contract: ${value:.0f}M\n"

        if signal.buyback_value_millions:
            value = signal.buyback_value_millions
            if value >= 1000:
                message += f"💵 Buyback: ${value/1000:.1f}B\n"
            else:
                message += f"💵 Buyback: ${value:.0f}M\n"

        if signal.analyst_firm:
            message += f"🏦 Firm: {signal.analyst_firm}\n"

        if signal.price_target:
            message += f"🎯 Price Target: ${signal.price_target:.2f}\n"

        if signal.stake_percentage:
            message += f"📊 Stake: {signal.stake_percentage:.1f}%\n"

        if signal.index_name:
            message += f"🏛 Index: {signal.index_name}\n"

        if signal.fda_event:
            message += f"💊 FDA Event: {signal.fda_event}\n"

        if signal.dividend_per_share:
            message += f"💵 Dividend: ${signal.dividend_per_share:.2f}/share\n"

        # Timing flags
        if signal.is_premarket:
            message += "\n⏰ Pre-Market"
        elif signal.is_afterhours:
            message += "\n⏰ After-Hours"

        if signal.url:
            message += f"\n\n[Read More]({signal.url})"

        return message

    def format_daily_summary(
        self,
        signals: List[StockSignal],
        stats: Dict
    ) -> str:
        """
        Format daily summary message.

        Args:
            signals: List of signals from the day
            stats: Processing statistics

        Returns:
            Formatted markdown message
        """
        message = "📊 *Daily Summary*\n\n"
        message += f"Signals Generated: {stats.get('signals_generated', 0)}\n"
        message += f"False Positives Filtered: {stats.get('false_positives_filtered', 0)}\n"
        message += f"Total Processed: {stats.get('total_processed', 0)}\n\n"

        # By catalyst type
        by_type = stats.get('by_catalyst_type', {})
        if by_type:
            message += "*By Catalyst Type:*\n"
            for cat_type, count in sorted(by_type.items(), key=lambda x: -x[1]):
                message += f"  • {cat_type}: {count}\n"
            message += "\n"

        # Top signals by confidence
        if signals:
            top_signals = sorted(signals, key=lambda s: s.confidence, reverse=True)[:5]
            message += "*Top Signals:*\n"
            for sig in top_signals:
                emoji = CATALYST_EMOJI.get(sig.catalyst_type, "🔔")
                tickers = ', '.join(f'${t}' for t in sig.tickers[:3])
                message += f"  {emoji} {tickers} - {sig.catalyst_type.value} ({sig.confidence}%)\n"

        return message

    def format_watchlist_alert(
        self,
        signal: StockSignal,
        watchlist_note: str = ""
    ) -> str:
        """
        Format watchlist-specific alert.

        Args:
            signal: Signal for watchlist ticker
            watchlist_note: User's note about this ticker

        Returns:
            Formatted markdown message
        """
        message = f"🔔 *WATCHLIST ALERT*\n\n"
        message += self.format_signal(signal)

        if watchlist_note:
            message += f"\n\n📝 *Your Note:* {watchlist_note}"

        return message

    def format_backtest_result(self, result: Dict) -> str:
        """
        Format backtest result summary.

        Args:
            result: Backtest metrics dictionary

        Returns:
            Formatted markdown message
        """
        message = "📈 *Backtest Results*\n\n"

        message += f"Total Signals: {result.get('total_signals', 0)}\n"
        message += f"Win Rate: {result.get('win_rate', 0):.1f}%\n"
        message += f"Avg Return: {result.get('avg_return', 0):.2f}%\n"

        if result.get('sharpe_ratio'):
            message += f"Sharpe Ratio: {result['sharpe_ratio']:.2f}\n"

        if result.get('max_drawdown'):
            message += f"Max Drawdown: {result['max_drawdown']:.2f}%\n"

        return message

    def _format_enrichment_line(self, signal: StockSignal) -> str:
        """
        Format enrichment context line.

        Args:
            signal: Signal with enrichment data

        Returns:
            Formatted enrichment string or empty string
        """
        parts = []

        # Market cap category
        market_cap = getattr(signal, 'market_cap_millions', None)
        if market_cap:
            if market_cap >= 10000:
                parts.append("Large Cap")
            elif market_cap >= 2000:
                parts.append("Mid Cap")
            elif market_cap >= 300:
                parts.append("Small Cap")
            else:
                parts.append("Micro Cap")

        # Source tier
        source_tier = getattr(signal, 'source_tier', None)
        if source_tier:
            tier_emoji = self.SOURCE_TIER_EMOJI.get(source_tier, '')
            if tier_emoji:
                parts.append(f"{tier_emoji}")

        # Relative impact
        impact_score = getattr(signal, 'relative_impact_score', None)
        if impact_score:
            if impact_score >= 80:
                parts.append("High Impact")
            elif impact_score >= 50:
                parts.append("Med Impact")

        # Cluster info
        cluster_id = getattr(signal, 'cluster_id', None)
        if cluster_id:
            parts.append("📊 Clustered")

        if parts:
            return f"*Context:* {' | '.join(parts)}\n"

        return ""

    def format_negative_alert(self, signal: StockSignal) -> str:
        """
        Format negative catalyst alert (warning style).

        Args:
            signal: Signal with negative catalyst

        Returns:
            Formatted warning message
        """
        emoji = CATALYST_EMOJI.get(signal.catalyst_type, "⚠️")

        message = f"⚠️{emoji} *WARNING: {signal.catalyst_type.value}*\n\n"
        message += f"*Tickers:* {', '.join(f'${t}' for t in signal.tickers)}\n"
        message += f"*Severity:* {signal.confidence}/100\n\n"
        message += f"_{signal.headline}_\n\n"

        # Add specific warning context
        if 'FDA' in signal.catalyst_type.value:
            message += "⚠️ FDA rejection or CRL received\n"
        elif 'LAWSUIT' in signal.catalyst_type.value:
            message += "⚠️ Legal action filed\n"
        elif 'GUIDANCE' in signal.catalyst_type.value:
            message += "⚠️ Company lowered guidance\n"
        elif 'RECALL' in signal.catalyst_type.value:
            message += "⚠️ Product recall announced\n"
        elif 'CLINICAL' in signal.catalyst_type.value:
            message += "⚠️ Clinical trial failed/discontinued\n"

        message += "\n_This is a warning alert for your watchlist. Not a trade signal._"

        if signal.url:
            message += f"\n\n[Read More]({signal.url})"

        return message

    def format_batch(
        self,
        signals: List[StockSignal],
        batch_id: Optional[str] = None
    ) -> str:
        """
        Format a batch of signals as single message.

        Args:
            signals: List of signals to batch
            batch_id: Optional batch identifier

        Returns:
            Formatted batch message
        """
        if not signals:
            return ""

        # Group by ticker
        tickers = list(set(s.tickers[0] for s in signals if s.tickers))
        ticker_str = ', '.join(f'${t}' for t in tickers[:3])
        if len(tickers) > 3:
            ticker_str += f" +{len(tickers)-3} more"

        message = f"📦 *Signal Batch* ({len(signals)} signals)\n"
        message += f"*Tickers:* {ticker_str}\n\n"

        # List each signal briefly
        for i, sig in enumerate(signals[:5], 1):
            emoji = CATALYST_EMOJI.get(sig.catalyst_type, "🔔")
            direction = getattr(sig, 'signal_direction', 'bullish')
            dir_emoji = self.DIRECTION_EMOJI.get(direction, '🟢')
            message += f"{i}. {dir_emoji}{emoji} {sig.catalyst_type.value} ({sig.confidence}%)\n"
            message += f"   _{sig.headline[:60]}..._\n\n"

        if len(signals) > 5:
            message += f"_...and {len(signals)-5} more signals_\n"

        return message
