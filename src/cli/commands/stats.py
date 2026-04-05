"""
Stats command - view statistics and reports.
"""

from datetime import datetime, timedelta

import click

from ..main import pass_context
from ...core.enums import CatalystType, CATALYST_DESCRIPTIONS


@click.group()
def stats():
    """View statistics and reports"""
    pass


@stats.command('daily')
@click.option(
    '--date', '-d',
    type=click.DateTime(formats=['%Y-%m-%d']),
    default=None,
    help='Specific date (default: today)'
)
@pass_context
def daily(ctx, date):
    """Show daily statistics"""
    if date is None:
        date = datetime.now()

    stats = ctx.signal_repo.get_daily_stats(date)

    click.echo(click.style(f"Daily Stats for {stats['date']}", fg='cyan', bold=True))
    click.echo("=" * 40)
    click.echo(f"Total Signals: {stats['total_signals']}")
    click.echo(f"Avg Confidence: {stats['avg_confidence']}")
    click.echo(f"Unique Tickers: {stats['unique_tickers']}")
    click.echo("=" * 40)


@stats.command('by-catalyst')
@pass_context
def by_catalyst(ctx):
    """Show signal counts by catalyst type"""
    counts = ctx.signal_repo.get_stats_by_catalyst()

    if not counts:
        click.echo("No signals found in database.")
        return

    click.echo(click.style("Signals by Catalyst Type", fg='cyan', bold=True))
    click.echo("=" * 60)

    total = sum(counts.values())

    for catalyst, count in sorted(counts.items(), key=lambda x: -x[1]):
        pct = (count / total) * 100
        bar = '#' * int(pct / 2)

        try:
            desc = CATALYST_DESCRIPTIONS.get(CatalystType(catalyst), "")[:30]
        except ValueError:
            desc = ""

        click.echo(f"  {catalyst:18} | {count:5} ({pct:5.1f}%) {bar}")

    click.echo("=" * 60)
    click.echo(f"Total: {total}")


@stats.command('recent')
@click.option('--limit', '-l', type=int, default=20, help='Number of signals')
@click.option(
    '--min-confidence', '-c',
    type=int,
    default=0,
    help='Minimum confidence filter'
)
@pass_context
def recent(ctx, limit, min_confidence):
    """Show recent signals"""
    end_date = datetime.now()
    start_date = end_date - timedelta(days=7)

    signals = ctx.signal_repo.get_signals_in_range(
        start_date=start_date,
        end_date=end_date,
        min_confidence=min_confidence
    )[:limit]

    if not signals:
        click.echo("No recent signals found.")
        return

    click.echo(click.style("Recent Signals", fg='cyan', bold=True))
    click.echo("=" * 90)

    for sig in signals:
        timestamp = sig.timestamp.strftime("%Y-%m-%d %H:%M")
        catalyst = sig.catalyst_type.value[:15].ljust(15)
        tickers = ', '.join(sig.tickers[:3])
        if len(sig.tickers) > 3:
            tickers += "..."

        conf_color = 'green' if sig.confidence >= 80 else ('yellow' if sig.confidence >= 60 else 'red')

        click.echo(
            f"  {timestamp} | "
            f"{catalyst} | "
            f"Conf: {click.style(f'{sig.confidence:3}', fg=conf_color)} | "
            f"{tickers:15} | "
            f"{sig.headline[:35]}..."
        )

    click.echo("=" * 90)


@stats.command('summary')
@click.option(
    '--days', '-d',
    type=int,
    default=7,
    help='Days to summarize'
)
@pass_context
def summary(ctx, days):
    """Show summary statistics"""
    end_date = datetime.now()
    start_date = end_date - timedelta(days=days)

    signals = ctx.signal_repo.get_signals_in_range(start_date, end_date)

    click.echo(click.style(f"Summary: Last {days} Days", fg='cyan', bold=True))
    click.echo("=" * 50)

    if not signals:
        click.echo("No signals in this period.")
        return

    # Basic counts
    click.echo(f"Total Signals: {len(signals)}")
    click.echo(f"Signals/Day: {len(signals) / days:.1f}")

    # Confidence stats
    confidences = [s.confidence for s in signals]
    avg_conf = sum(confidences) / len(confidences)
    high_conf = sum(1 for c in confidences if c >= 80)

    click.echo(f"Average Confidence: {avg_conf:.1f}")
    click.echo(f"High Confidence (80+): {high_conf} ({high_conf/len(signals)*100:.1f}%)")
    click.echo("")

    # By catalyst
    by_catalyst = {}
    for sig in signals:
        cat = sig.catalyst_type.value
        by_catalyst[cat] = by_catalyst.get(cat, 0) + 1

    click.echo("By Catalyst Type:")
    for cat, count in sorted(by_catalyst.items(), key=lambda x: -x[1])[:5]:
        click.echo(f"  {cat:18} {count:4}")

    # Unique tickers
    all_tickers = set()
    for sig in signals:
        all_tickers.update(sig.tickers)

    click.echo(f"\nUnique Tickers: {len(all_tickers)}")

    # Top tickers
    ticker_counts = {}
    for sig in signals:
        for t in sig.tickers:
            ticker_counts[t] = ticker_counts.get(t, 0) + 1

    top_tickers = sorted(ticker_counts.items(), key=lambda x: -x[1])[:5]
    click.echo("Top Tickers:")
    for ticker, count in top_tickers:
        click.echo(f"  ${ticker:6} {count:4} signals")

    click.echo("=" * 50)


@stats.command('backtest-summary')
@pass_context
def backtest_summary(ctx):
    """Show overall backtesting statistics"""
    summary = ctx.backtest_repo.get_summary_stats()

    click.echo(click.style("Backtesting Summary", fg='cyan', bold=True))
    click.echo("=" * 40)

    if summary['total_trades'] == 0:
        click.echo("No backtest data available.")
        click.echo("Run a backtest with: stocktrading backtest run")
        return

    click.echo(f"Total Runs: {summary['total_runs']}")
    click.echo(f"Total Trades Tested: {summary['total_trades']}")

    win_color = 'green' if summary['overall_win_rate'] >= 50 else 'red'
    win_rate_text = f"{summary['overall_win_rate']:.1f}%"
    click.echo(
        f"Overall Win Rate: "
        f"{click.style(win_rate_text, fg=win_color, bold=True)}"
    )

    return_color = 'green' if summary['overall_avg_return'] >= 0 else 'red'
    avg_return_text = f"{summary['overall_avg_return']:+.2f}%"
    click.echo(
        f"Overall Avg Return: "
        f"{click.style(avg_return_text, fg=return_color)}"
    )

    click.echo("=" * 40)


@stats.command('export')
@click.argument('file', type=click.Path())
@click.option(
    '--days', '-d',
    type=int,
    default=30,
    help='Days to export'
)
@click.option(
    '--format', '-f',
    type=click.Choice(['csv', 'json']),
    default='csv',
    help='Export format'
)
@pass_context
def export(ctx, file, days, format):
    """Export signals to file"""
    import csv
    import json

    end_date = datetime.now()
    start_date = end_date - timedelta(days=days)

    signals = ctx.signal_repo.get_signals_in_range(start_date, end_date)

    if not signals:
        raise click.ClickException("No signals to export")

    if format == 'csv':
        with open(file, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow([
                'timestamp', 'catalyst_type', 'tickers', 'headline',
                'confidence', 'priority', 'url'
            ])
            for sig in signals:
                writer.writerow([
                    sig.timestamp.isoformat(),
                    sig.catalyst_type.value,
                    ','.join(sig.tickers),
                    sig.headline,
                    sig.confidence,
                    sig.priority,
                    sig.url or ''
                ])

    elif format == 'json':
        data = [sig.to_dict() for sig in signals]
        with open(file, 'w') as f:
            json.dump(data, f, indent=2, default=str)

    click.echo(f"Exported {len(signals)} signals to {file}")
