"""
Stock Trading Signal CLI.

Main entry point for the command line interface.
"""

import asyncio
import logging
import os
import sys
from pathlib import Path

import click
import yaml
from dotenv import load_dotenv

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

# Ensure a single module instance when executed as a script.
if __name__ == "__main__":
    sys.modules.setdefault("src.cli.main", sys.modules[__name__])

from src.database.connection import init_database, DatabaseConnection
from src.database.repositories import (
    SignalRepository,
    WatchlistRepository,
    BacktestRepository,
    NewsRepository,
)
from src.processor.signal_processor import StockSignalProcessor
from src.integrations.benzinga import BenzingaClient
from src.integrations.telegram import TelegramNotifier
from src.watchlist import WatchlistManager


# Load environment variables
load_dotenv()


def setup_logging(verbose: bool = False) -> None:
    """Configure logging"""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format='%(asctime)s | %(levelname)s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )


def load_config(config_path: str = None) -> dict:
    """Load configuration from YAML file"""
    if config_path is None:
        config_path = os.environ.get(
            'STOCKTRADING_CONFIG',
            'config/config.yaml'
        )

    if os.path.exists(config_path):
        with open(config_path, 'r') as f:
            return yaml.safe_load(f)

    return {}


class Context:
    """Shared CLI context"""

    def __init__(self, config: dict, verbose: bool = False):
        self.config = config
        self.verbose = verbose
        self._db = None
        self._processor = None
        self._benzinga = None
        self._telegram = None
        self._watchlist_manager = None

    @property
    def db(self) -> DatabaseConnection:
        """Get database connection"""
        if self._db is None:
            db_path = self.config.get('database', {}).get(
                'path', 'data/stocktrading.db'
            )
            init_database(db_path)
            self._db = DatabaseConnection(db_path)
        return self._db

    @property
    def processor(self) -> StockSignalProcessor:
        """Get signal processor"""
        if self._processor is None:
            self._processor = StockSignalProcessor()
        return self._processor

    @property
    def signal_repo(self) -> SignalRepository:
        """Get signal repository"""
        return SignalRepository(self.db)

    @property
    def watchlist_repo(self) -> WatchlistRepository:
        """Get watchlist repository"""
        return WatchlistRepository(self.db)

    @property
    def backtest_repo(self) -> BacktestRepository:
        """Get backtest repository"""
        return BacktestRepository(self.db)

    @property
    def news_repo(self) -> NewsRepository:
        """Get news cache repository"""
        return NewsRepository(self.db)

    @property
    def benzinga(self) -> BenzingaClient:
        """Get Benzinga client"""
        if self._benzinga is None:
            api_key = os.environ.get('BENZINGA_API_KEY')
            if not api_key:
                raise click.ClickException("BENZINGA_API_KEY not set")

            # Use WebSocket for zero latency (default: True)
            use_websocket = self.config.get('benzinga', {}).get(
                'use_websocket', True
            )
            poll_interval = self.config.get('benzinga', {}).get(
                'poll_interval_seconds', 30
            )
            self._benzinga = BenzingaClient(
                api_key=api_key,
                use_websocket=use_websocket,
                poll_interval=poll_interval
            )
        return self._benzinga

    @property
    def telegram(self) -> TelegramNotifier:
        """Get Telegram notifier"""
        if self._telegram is None:
            bot_token = os.environ.get('TELEGRAM_BOT_TOKEN')
            chat_id = os.environ.get('TELEGRAM_CHAT_ID')

            if not bot_token or not chat_id:
                raise click.ClickException(
                    "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set"
                )

            self._telegram = TelegramNotifier(bot_token, chat_id)
        return self._telegram

    @property
    def watchlist_manager(self) -> WatchlistManager:
        """Get watchlist manager"""
        if self._watchlist_manager is None:
            try:
                notifier = self.telegram
            except click.ClickException:
                notifier = None

            self._watchlist_manager = WatchlistManager(
                self.watchlist_repo,
                notifier
            )
        return self._watchlist_manager


pass_context = click.make_pass_decorator(Context)


@click.group()
@click.option('--config', '-c', type=click.Path(), help='Config file path')
@click.option('--verbose', '-v', is_flag=True, help='Verbose output')
@click.pass_context
def cli(ctx, config, verbose):
    """Stock Trading Signal Processor CLI"""
    setup_logging(verbose)
    ctx.obj = Context(load_config(config), verbose)


# Import and register command groups
from .commands import monitor, watchlist, backtest, stats

cli.add_command(monitor.monitor)
cli.add_command(watchlist.watchlist)
cli.add_command(backtest.backtest)
cli.add_command(stats.stats)


@cli.command()
@pass_context
def version(ctx):
    """Show version information"""
    click.echo("Stock Trading Signal Processor v1.0.0")
    click.echo("Python 3.9+")


@cli.command()
@click.argument('headline')
@click.option('--body', '-b', default='', help='News body text')
@pass_context
def test(ctx, headline, body):
    """Test signal detection on a headline"""
    signal = ctx.processor.process_news(headline, body)

    if signal:
        click.echo(click.style("Signal Detected!", fg='green', bold=True))
        click.echo(f"Type: {signal.catalyst_type.value}")
        click.echo(f"Tickers: {', '.join(signal.tickers)}")
        click.echo(f"Confidence: {signal.confidence}/100")
        click.echo(f"Priority: {signal.priority}")

        if signal.deal_value_millions:
            click.echo(f"Deal Value: ${signal.deal_value_millions}M")
        if signal.earnings_beat_pct:
            click.echo(f"Earnings Beat: {signal.earnings_beat_pct}%")
    else:
        click.echo(click.style("No signal detected", fg='yellow'))


@cli.command()
@pass_context
def init(ctx):
    """Initialize database and configuration"""
    db_path = ctx.config.get('database', {}).get('path', 'data/stocktrading.db')

    # Create data directory
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    # Initialize database
    init_database(db_path)

    click.echo(click.style("Database initialized!", fg='green'))
    click.echo(f"Path: {db_path}")


def main():
    """Main entry point"""
    cli(obj=None)


if __name__ == '__main__':
    main()
