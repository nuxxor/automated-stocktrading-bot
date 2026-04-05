"""
Monitor command - real-time news monitoring.
"""

import asyncio
import signal
import sys
from datetime import datetime

import click

from ..main import pass_context


@click.command()
@click.option(
    '--min-confidence', '-c',
    default=60,
    type=int,
    help='Minimum confidence threshold (0-100)'
)
@click.option(
    '--watchlist-only', '-w',
    is_flag=True,
    help='Only alert for watchlist tickers'
)
@click.option(
    '--no-telegram', '-n',
    is_flag=True,
    help='Disable Telegram notifications'
)
@click.option(
    '--dry-run', '-d',
    is_flag=True,
    help='Process signals without saving or notifying'
)
@pass_context
def monitor(ctx, min_confidence, watchlist_only, no_telegram, dry_run):
    """Start real-time news monitoring"""
    click.echo(click.style("Starting Stock Signal Monitor...", fg='cyan', bold=True))
    click.echo(f"Min Confidence: {min_confidence}")
    click.echo(f"Watchlist Only: {watchlist_only}")
    click.echo(f"Dry Run: {dry_run}")
    click.echo("")

    # Load dedup cache from recent signals
    recent_hashes = ctx.signal_repo.get_recent_hashes(hours=24)
    ctx.processor.set_dedup_cache_from_db(recent_hashes)
    click.echo(f"Loaded {len(recent_hashes)} recent signal hashes")

    # Get watchlist if needed
    watchlist_tickers = None
    if watchlist_only:
        watchlist_tickers = ctx.watchlist_manager.get_tickers()
        if not watchlist_tickers:
            raise click.ClickException("Watchlist is empty. Add tickers first.")
        click.echo(f"Watching {len(watchlist_tickers)} tickers: {', '.join(watchlist_tickers[:10])}...")

    # Setup signal handler for graceful shutdown
    running = True

    def shutdown_handler(signum, frame):
        nonlocal running
        click.echo("\nShutting down...")
        running = False
        if hasattr(ctx.benzinga, "stop"):
            ctx.benzinga.stop()
        elif hasattr(ctx.benzinga, "stop_streaming"):
            ctx.benzinga.stop_streaming()

    signal.signal(signal.SIGINT, shutdown_handler)
    signal.signal(signal.SIGTERM, shutdown_handler)

    # Run async monitor
    # Note: save_news=True always - we want to cache all news for analytics
    try:
        asyncio.run(
            _run_monitor(
                ctx=ctx,
                min_confidence=min_confidence,
                watchlist_tickers=watchlist_tickers,
                send_telegram=not no_telegram and not dry_run,
                save_signals=not dry_run,
                save_news=True,  # Always cache news for analytics
                running_check=lambda: running
            )
        )
    except KeyboardInterrupt:
        pass

    # Show stats
    stats = ctx.processor.get_stats()
    click.echo("\n" + "=" * 50)
    click.echo("Session Statistics:")
    click.echo(f"  Total Processed: {stats.get('total_processed', 0)}")
    click.echo(f"  Signals Generated: {stats.get('signals_generated', 0)}")
    click.echo(f"  False Positives Filtered: {stats.get('false_positives_filtered', 0)}")


async def _run_monitor(
    ctx,
    min_confidence: int,
    watchlist_tickers: list,
    send_telegram: bool,
    save_signals: bool,
    save_news: bool,
    running_check
):
    """Async monitoring loop"""
    signal_count = 0

    async with ctx.benzinga:
        click.echo(click.style("Connected to Benzinga. Monitoring...", fg='green'))
        click.echo("Press Ctrl+C to stop\n")

        async for article in ctx.benzinga.stream_news(tickers=watchlist_tickers):
            if not running_check():
                break

            # Process the article
            signal = await ctx.processor.process_news_async(
                headline=article.title,
                body=article.body,
                url=article.url
            )

            if save_news:
                try:
                    ctx.news_repo.save_article(article, signal is not None)
                except Exception as e:
                    click.echo(click.style(f"News cache error: {e}", fg='red'))

            if signal is None:
                continue

            # Check confidence threshold
            if signal.confidence < min_confidence:
                continue

            # Check watchlist if required
            if watchlist_tickers:
                if not any(t in watchlist_tickers for t in signal.tickers):
                    continue

            signal_count += 1

            # Display signal
            _display_signal(signal, signal_count)

            # Save to database
            if save_signals:
                ctx.signal_repo.save_signal(signal)

            # Send Telegram notification
            if send_telegram:
                try:
                    await ctx.telegram.send_signal(signal)
                except Exception as e:
                    click.echo(click.style(f"Telegram error: {e}", fg='red'))

            # Check watchlist for special alerts
            if ctx.watchlist_manager:
                await ctx.watchlist_manager.process_signal(signal)


def _display_signal(signal, count: int):
    """Display signal in terminal"""
    timestamp = datetime.now().strftime("%H:%M:%S")

    click.echo(f"\n[{timestamp}] Signal #{count}")
    click.echo("-" * 40)
    click.echo(f"Type: {click.style(signal.catalyst_type.value, fg='cyan', bold=True)}")
    click.echo(f"Tickers: {click.style(', '.join(signal.tickers), fg='yellow')}")
    click.echo(f"Confidence: {_confidence_color(signal.confidence)}")
    click.echo(f"Headline: {signal.headline[:80]}...")

    if signal.deal_value_millions:
        click.echo(f"Deal Value: ${signal.deal_value_millions:,.0f}M")
    if signal.earnings_beat_pct:
        click.echo(f"Earnings Beat: {signal.earnings_beat_pct:.1f}%")
    if signal.price_target:
        click.echo(f"Price Target: ${signal.price_target:.2f}")

    click.echo("-" * 40)


def _confidence_color(confidence: int) -> str:
    """Color confidence based on level"""
    if confidence >= 90:
        color = 'green'
    elif confidence >= 75:
        color = 'cyan'
    elif confidence >= 60:
        color = 'yellow'
    else:
        color = 'red'

    return click.style(f"{confidence}/100", fg=color, bold=True)
