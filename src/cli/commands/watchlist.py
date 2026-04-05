"""
Watchlist command - manage watched tickers.
"""

import click

from ..main import pass_context


@click.group()
def watchlist():
    """Manage watchlist tickers"""
    pass


@watchlist.command('add')
@click.argument('tickers', nargs=-1, required=True)
@click.option('--notes', '-n', default='', help='Notes for the ticker')
@click.option(
    '--min-confidence', '-c',
    default=60,
    type=int,
    help='Minimum confidence for alerts'
)
@pass_context
def add(ctx, tickers, notes, min_confidence):
    """Add ticker(s) to watchlist"""
    added = 0
    for ticker in tickers:
        if ctx.watchlist_manager.add(ticker, notes, min_confidence):
            click.echo(click.style(f"+ {ticker.upper()}", fg='green'))
            added += 1
        else:
            click.echo(click.style(f"= {ticker.upper()} (already exists)", fg='yellow'))

    click.echo(f"\nAdded {added} ticker(s) to watchlist")


@watchlist.command('remove')
@click.argument('tickers', nargs=-1, required=True)
@pass_context
def remove(ctx, tickers):
    """Remove ticker(s) from watchlist"""
    removed = 0
    for ticker in tickers:
        if ctx.watchlist_manager.remove(ticker):
            click.echo(click.style(f"- {ticker.upper()}", fg='red'))
            removed += 1
        else:
            click.echo(click.style(f"? {ticker.upper()} (not found)", fg='yellow'))

    click.echo(f"\nRemoved {removed} ticker(s) from watchlist")


@watchlist.command('list')
@click.option('--all', '-a', 'show_all', is_flag=True, help='Show inactive too')
@pass_context
def list_tickers(ctx, show_all):
    """List all watchlist tickers"""
    items = ctx.watchlist_manager.get_all()

    if not items:
        click.echo("Watchlist is empty. Add tickers with: stocktrading watchlist add AAPL")
        return

    click.echo(click.style("Watchlist Tickers", fg='cyan', bold=True))
    click.echo("=" * 60)

    for item in items:
        if not show_all and not item.active:
            continue

        status = click.style("ACTIVE", fg='green') if item.active else click.style("DISABLED", fg='red')
        signals = f"({item.total_signals} signals)"

        click.echo(f"  {item.ticker:8} | Min Conf: {item.min_confidence:3} | {status} {signals}")

        if item.notes:
            click.echo(f"           Note: {item.notes}")

    click.echo("=" * 60)
    stats = ctx.watchlist_manager.get_stats()
    click.echo(f"Total: {stats['total_tickers']} | Active: {stats['active_tickers']} | Total Signals: {stats['total_signals']}")


@watchlist.command('update')
@click.argument('ticker')
@click.option('--notes', '-n', help='Update notes')
@click.option('--min-confidence', '-c', type=int, help='Update minimum confidence')
@pass_context
def update(ctx, ticker, notes, min_confidence):
    """Update watchlist ticker settings"""
    item = ctx.watchlist_manager.get_item(ticker)
    if not item:
        raise click.ClickException(f"Ticker {ticker.upper()} not in watchlist")

    if notes is not None:
        ctx.watchlist_manager.update_notes(ticker, notes)
        click.echo(f"Updated notes for {ticker.upper()}")

    if min_confidence is not None:
        ctx.watchlist_manager.update_confidence(ticker, min_confidence)
        click.echo(f"Updated min confidence to {min_confidence} for {ticker.upper()}")

    if notes is None and min_confidence is None:
        click.echo("No updates specified. Use --notes or --min-confidence")


@watchlist.command('enable')
@click.argument('ticker')
@pass_context
def enable(ctx, ticker):
    """Enable a disabled ticker"""
    if ctx.watchlist_manager.enable(ticker):
        click.echo(click.style(f"Enabled {ticker.upper()}", fg='green'))
    else:
        raise click.ClickException(f"Ticker {ticker.upper()} not found")


@watchlist.command('disable')
@click.argument('ticker')
@pass_context
def disable(ctx, ticker):
    """Disable a ticker without removing"""
    if ctx.watchlist_manager.disable(ticker):
        click.echo(click.style(f"Disabled {ticker.upper()}", fg='yellow'))
    else:
        raise click.ClickException(f"Ticker {ticker.upper()} not found")


@watchlist.command('clear')
@click.confirmation_option(prompt='Are you sure you want to clear the watchlist?')
@pass_context
def clear(ctx):
    """Clear all tickers from watchlist"""
    count = ctx.watchlist_manager.clear()
    click.echo(f"Removed {count} ticker(s) from watchlist")


@watchlist.command('import')
@click.argument('file', type=click.Path(exists=True))
@click.option('--clear', '-c', is_flag=True, help='Clear existing before import')
@pass_context
def import_file(ctx, file, clear):
    """Import tickers from a file (one per line)"""
    with open(file, 'r') as f:
        tickers = [line.strip().upper() for line in f if line.strip()]

    if not tickers:
        raise click.ClickException("No tickers found in file")

    if clear:
        ctx.watchlist_manager.clear()

    added = ctx.watchlist_manager.bulk_add(tickers)
    click.echo(f"Imported {added} ticker(s) from {file}")


@watchlist.command('export')
@click.argument('file', type=click.Path())
@pass_context
def export_file(ctx, file):
    """Export watchlist to a file"""
    tickers = ctx.watchlist_manager.get_tickers()

    with open(file, 'w') as f:
        for ticker in tickers:
            f.write(f"{ticker}\n")

    click.echo(f"Exported {len(tickers)} ticker(s) to {file}")


@watchlist.command('signals')
@click.argument('ticker')
@click.option('--limit', '-l', default=10, type=int, help='Number of signals')
@pass_context
def signals(ctx, ticker, limit):
    """Show recent signals for a ticker"""
    signals = ctx.signal_repo.get_signals_by_ticker(ticker, limit)

    if not signals:
        click.echo(f"No signals found for {ticker.upper()}")
        return

    click.echo(click.style(f"Recent Signals for {ticker.upper()}", fg='cyan', bold=True))
    click.echo("=" * 70)

    for sig in signals:
        timestamp = sig.timestamp.strftime("%Y-%m-%d %H:%M")
        catalyst = sig.catalyst_type.value[:15].ljust(15)
        conf = f"{sig.confidence:3}"

        click.echo(f"  {timestamp} | {catalyst} | Conf: {conf} | {sig.headline[:40]}...")

    click.echo("=" * 70)
