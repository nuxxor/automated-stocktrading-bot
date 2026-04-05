"""
Backtest command - run and manage backtests.
"""

import asyncio
from datetime import datetime, timedelta

import click

from ..main import pass_context
from ...backtesting import BacktestConfig, BacktestEngine


@click.group()
def backtest():
    """Run and manage backtests"""
    pass


@backtest.command('run')
@click.option(
    '--start-date', '-s',
    type=click.DateTime(formats=['%Y-%m-%d']),
    help='Start date (YYYY-MM-DD)'
)
@click.option(
    '--end-date', '-e',
    type=click.DateTime(formats=['%Y-%m-%d']),
    help='End date (YYYY-MM-DD)'
)
@click.option(
    '--days', '-d',
    type=int,
    default=30,
    help='Days to look back (default: 30)'
)
@click.option(
    '--min-confidence', '-c',
    type=int,
    default=60,
    help='Minimum confidence threshold'
)
@click.option(
    '--holding-hours', '-h',
    type=float,
    default=1.0,
    help='Holding period in hours'
)
@click.option(
    '--name', '-n',
    default=None,
    help='Name for this backtest run'
)
@pass_context
def run(ctx, start_date, end_date, days, min_confidence, holding_hours, name):
    """Run a backtest on historical signals"""
    # Determine date range
    if end_date is None:
        end_date = datetime.now()
    if start_date is None:
        start_date = end_date - timedelta(days=days)

    run_name = name or f"Backtest {start_date.date()} to {end_date.date()}"

    click.echo(click.style("Starting Backtest", fg='cyan', bold=True))
    click.echo(f"Date Range: {start_date.date()} to {end_date.date()}")
    click.echo(f"Min Confidence: {min_confidence}")
    click.echo(f"Holding Period: {holding_hours}h")
    click.echo("")

    # Check for price API key
    import os
    price_api_key = os.environ.get('PRICE_API_KEY')

    if not price_api_key:
        click.echo(click.style(
            "Warning: PRICE_API_KEY not set. Using simulated prices.",
            fg='yellow'
        ))
        click.echo("Set PRICE_API_KEY for real backtest results.\n")

    # Create config
    config = BacktestConfig(
        holding_period_hours=holding_hours,
        min_confidence=min_confidence,
        price_api_key=price_api_key
    )

    # Create engine
    engine = BacktestEngine(
        signal_repo=ctx.signal_repo,
        backtest_repo=ctx.backtest_repo,
        config=config
    )

    # Progress callback
    def progress(current, total):
        pct = (current / total) * 100
        bar = '#' * int(pct / 5) + '-' * (20 - int(pct / 5))
        click.echo(f"\rProgress: [{bar}] {pct:.1f}% ({current}/{total})", nl=False)

    # Run backtest
    try:
        metrics = asyncio.run(engine.run(
            start_date=start_date,
            end_date=end_date,
            run_name=run_name,
            progress_callback=progress
        ))
    except Exception as e:
        raise click.ClickException(f"Backtest failed: {e}")

    click.echo("\n")

    # Display results
    _display_results(metrics)


@backtest.command('list')
@click.option('--limit', '-l', type=int, default=10, help='Number of runs to show')
@pass_context
def list_runs(ctx, limit):
    """List previous backtest runs"""
    runs = ctx.backtest_repo.get_all_runs(limit)

    if not runs:
        click.echo("No backtest runs found. Run a backtest first.")
        return

    click.echo(click.style("Backtest Runs", fg='cyan', bold=True))
    click.echo("=" * 80)
    click.echo(f"{'ID':4} | {'Name':30} | {'Status':10} | {'Win Rate':10} | {'Avg Return':12}")
    click.echo("-" * 80)

    for run in runs:
        win_rate = f"{run.win_rate:.1f}%" if run.win_rate else "N/A"
        avg_return = f"{run.avg_return_pct:+.2f}%" if run.avg_return_pct else "N/A"
        status_color = 'green' if run.status == 'completed' else 'yellow'

        click.echo(
            f"{run.id:4} | "
            f"{run.run_name[:30]:30} | "
            f"{click.style(run.status[:10], fg=status_color):10} | "
            f"{win_rate:10} | "
            f"{avg_return:12}"
        )

    click.echo("=" * 80)


@backtest.command('show')
@click.argument('run_id', type=int)
@pass_context
def show(ctx, run_id):
    """Show details for a backtest run"""
    run = ctx.backtest_repo.get_run(run_id)

    if not run:
        raise click.ClickException(f"Backtest run {run_id} not found")

    click.echo(click.style(f"Backtest Run #{run_id}", fg='cyan', bold=True))
    click.echo("=" * 60)
    click.echo(f"Name: {run.run_name}")
    click.echo(f"Date Range: {run.start_date.date()} to {run.end_date.date()}")
    click.echo(f"Status: {run.status}")
    click.echo(f"Created: {run.created_at}")
    click.echo("")

    if run.status == 'completed':
        click.echo("Results:")
        click.echo(f"  Total Signals: {run.total_signals}")
        click.echo(f"  Win Rate: {run.win_rate:.1f}%")
        click.echo(f"  Avg Return: {run.avg_return_pct:+.2f}%")
        if run.sharpe_ratio:
            click.echo(f"  Sharpe Ratio: {run.sharpe_ratio:.2f}")

        # Show by catalyst
        by_catalyst = ctx.backtest_repo.get_results_by_catalyst(run_id)
        if by_catalyst:
            click.echo("\nBy Catalyst Type:")
            for catalyst, stats in by_catalyst.items():
                click.echo(
                    f"  {catalyst:20} | "
                    f"Trades: {stats['total']:3} | "
                    f"Win Rate: {stats['win_rate']:.1f}% | "
                    f"Avg: {stats['avg_return']:+.2f}%"
                )


@backtest.command('delete')
@click.argument('run_id', type=int)
@click.confirmation_option(prompt='Are you sure you want to delete this run?')
@pass_context
def delete(ctx, run_id):
    """Delete a backtest run"""
    if ctx.backtest_repo.delete_run(run_id):
        click.echo(f"Deleted backtest run {run_id}")
    else:
        raise click.ClickException(f"Backtest run {run_id} not found")


@backtest.command('best-catalysts')
@pass_context
def best_catalysts(ctx):
    """Show best performing catalyst types"""
    results = ctx.backtest_repo.get_best_performing_catalysts()

    if not results:
        click.echo("No backtest data available. Run a backtest first.")
        return

    click.echo(click.style("Best Performing Catalysts", fg='cyan', bold=True))
    click.echo("=" * 80)
    click.echo(f"{'Catalyst':20} | {'Trades':7} | {'Win Rate':10} | {'Avg Return':12} | {'Best':10}")
    click.echo("-" * 80)

    for cat in results:
        click.echo(
            f"{cat['catalyst_type'][:20]:20} | "
            f"{cat['total_trades']:7} | "
            f"{cat['win_rate']:9.1f}% | "
            f"{cat['avg_return']:+11.2f}% | "
            f"{cat['best_trade']:+9.2f}%"
        )

    click.echo("=" * 80)


def _display_results(metrics):
    """Display backtest results"""
    click.echo(click.style("Backtest Results", fg='green', bold=True))
    click.echo("=" * 50)

    # Main stats
    click.echo(f"Total Trades: {metrics.total_trades}")
    click.echo(f"Wins: {metrics.wins} | Losses: {metrics.losses}")

    win_color = 'green' if metrics.win_rate >= 50 else 'red'
    click.echo(f"Win Rate: {click.style(f'{metrics.win_rate:.1f}%', fg=win_color, bold=True)}")
    click.echo("")

    # Returns
    return_color = 'green' if metrics.avg_return >= 0 else 'red'
    click.echo(f"Average Return: {click.style(f'{metrics.avg_return:+.2f}%', fg=return_color)}")
    click.echo(f"Total Return: {metrics.total_return:+.2f}%")
    click.echo(f"Best Trade: {metrics.best_trade:+.2f}%")
    click.echo(f"Worst Trade: {metrics.worst_trade:+.2f}%")
    click.echo("")

    # Risk metrics
    click.echo(f"Profit Factor: {metrics.profit_factor:.2f}")
    click.echo(f"Expectancy: {metrics.expectancy:.3f}%")
    if metrics.sharpe_ratio:
        click.echo(f"Sharpe Ratio: {metrics.sharpe_ratio:.2f}")
    click.echo(f"Max Drawdown: {metrics.max_drawdown:.2f}%")
    click.echo("")

    # Streaks
    click.echo(f"Max Consecutive Wins: {metrics.consecutive_wins}")
    click.echo(f"Max Consecutive Losses: {metrics.consecutive_losses}")

    click.echo("=" * 50)

    # By catalyst
    by_catalyst = metrics.by_catalyst()
    if by_catalyst:
        click.echo("\nPerformance by Catalyst:")
        for catalyst, stats in sorted(by_catalyst.items(), key=lambda x: -x[1]['avg_return']):
            click.echo(
                f"  {catalyst[:20]:20} | "
                f"Win: {stats['win_rate']:.0f}% | "
                f"Avg: {stats['avg_return']:+.2f}%"
            )
