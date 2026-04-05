# automated-stocktrading-bot

Sanitized public copy of a real-time signal detection and market-monitoring system.

Enterprise-grade stock news signal detection system with real-time monitoring, Telegram notifications, and backtesting capabilities.

This public copy keeps the core detection, scoring, backtesting, and CLI flows while excluding local databases, logs, reports, runtime state, and private credentials.

## Features

- **Real-time Monitoring**: Stream and process stock news from Benzinga Pro API
- **Catalyst Detection**: Detect 10+ catalyst types (M&A, Earnings Beat, FDA Approval, etc.)
- **False Positive Filtering**: Advanced filtering to reduce noise
- **Confidence Scoring**: 0-100 confidence score for each signal
- **Telegram Notifications**: Instant alerts via Telegram bot
- **Watchlist Management**: Track specific tickers with custom thresholds
- **Backtesting**: Validate signal quality with historical data
- **SQLite Database**: Persistent storage with WAL mode

## Supported Catalyst Types

| Catalyst | Reliability | Description |
|----------|-------------|-------------|
| M&A Target | 95% | Acquisition announcements |
| Earnings Beat | 87% | Positive earnings surprises |
| FDA Approval | 85% | Drug/device approvals |
| Major Contract | 82% | Significant contract wins |
| Analyst Upgrade | 78% | Rating/target upgrades |
| Index Addition | 80% | S&P 500, Russell additions |
| Buyback | 75% | Share repurchase programs |
| Dividend | 70% | Dividend announcements |
| Activist Stake | 72% | 13D filings, activist positions |
| Partnership | 68% | Strategic partnerships |

## Installation

```bash
# Clone or download the project
cd automated-stocktrading-bot

# Create virtual environment
python3 -m venv venv
source venv/bin/activate  # Linux/Mac
# or: venv\Scripts\activate  # Windows

# Install dependencies
pip install -r requirements.txt

# Copy environment template
cp .env.example .env
# Edit .env with your API keys

# Initialize database
python -m src.cli.main init
```

## Public copy scope

- Included: source code, CLI, config, tests, and environment templates
- Excluded: local `.env`, SQLite databases, logs, reports, and runtime state files

## Configuration

1. **Benzinga API**: Get API key from [Benzinga](https://www.benzinga.com/apis/)
2. **Telegram Bot**: Create bot via [@BotFather](https://t.me/botfather)
3. **Price API** (optional): For backtesting, get key from [Alpha Vantage](https://www.alphavantage.co/)

Edit `.env` with your credentials:

```env
BENZINGA_API_KEY=your_key
TELEGRAM_BOT_TOKEN=your_token
TELEGRAM_CHAT_ID=your_chat_id
PRICE_API_KEY=your_key  # Optional
```

## Usage

### Real-time Monitoring

```bash
# Start monitoring with default settings
python -m src.cli.main monitor

# With minimum confidence threshold
python -m src.cli.main monitor --min-confidence 75

# Watchlist only mode
python -m src.cli.main monitor --watchlist-only

# Dry run (no notifications or DB saves)
python -m src.cli.main monitor --dry-run
```

### Watchlist Management

```bash
# Add tickers
python -m src.cli.main watchlist add AAPL MSFT GOOGL

# Add with notes
python -m src.cli.main watchlist add NVDA --notes "AI play"

# List watchlist
python -m src.cli.main watchlist list

# Remove ticker
python -m src.cli.main watchlist remove AAPL

# View signals for ticker
python -m src.cli.main watchlist signals MSFT
```

### Backtesting

```bash
# Run backtest (last 30 days)
python -m src.cli.main backtest run

# Custom date range
python -m src.cli.main backtest run --start-date 2024-01-01 --end-date 2024-03-01

# List previous runs
python -m src.cli.main backtest list

# View run details
python -m src.cli.main backtest show 1

# Best performing catalysts
python -m src.cli.main backtest best-catalysts
```

### Statistics

```bash
# Daily stats
python -m src.cli.main stats daily

# By catalyst type
python -m src.cli.main stats by-catalyst

# Recent signals
python -m src.cli.main stats recent --limit 50

# Summary
python -m src.cli.main stats summary --days 7

# Export to CSV
python -m src.cli.main stats export signals.csv --days 30
```

### Testing Detection

```bash
# Test a headline
python -m src.cli.main test "AAPL Reports Record Q4 Earnings, Beats Estimates by 15%"

# With body text
python -m src.cli.main test "FDA Approves XYZ Drug" --body "The FDA has granted approval..."
```

## Project Structure

```
automated-stocktrading-bot/
├── src/
│   ├── core/           # Models, enums, constants
│   ├── detectors/      # Catalyst detection modules
│   ├── extractors/     # Ticker/number extraction
│   ├── filters/        # False positive filtering
│   ├── processor/      # Main signal processor
│   ├── integrations/   # Benzinga, Telegram
│   ├── database/       # SQLite connection, repos
│   ├── backtesting/    # Backtest engine
│   ├── watchlist/      # Watchlist management
│   └── cli/            # Command line interface
├── config/
│   └── config.yaml     # Configuration file
├── data/               # Local runtime artifacts are ignored in this public copy
├── logs/               # Local logs are ignored
└── tests/              # Unit tests
```

## Development

```bash
# Run tests
pytest

# With coverage
pytest --cov=src

# Format code
black src/
isort src/

# Type checking
mypy src/
```

## License

MIT License

## Disclaimer

This software is for educational and informational purposes only. It is not financial advice. Trading stocks involves risk, and past performance does not guarantee future results. Always do your own research and consult with a qualified financial advisor before making investment decisions.
