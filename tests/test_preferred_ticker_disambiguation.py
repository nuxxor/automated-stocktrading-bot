from src.processor.signal_processor import StockSignalProcessor


def test_multi_ticker_earnings_without_subject_is_blocked():
    sp = StockSignalProcessor(enable_intelligence=False)
    headline = "Market-Moving News for January 15th..."
    body = "EPS $1.00 Beats $0.90 Estimate"
    tickers = ["BSX", "CWEN", "TSM"]
    signal = sp.process_news(headline=headline, body=body, tickers=tickers, source="benzinga")
    assert signal is None


def test_multi_ticker_earnings_with_explicit_ticker_is_reordered():
    sp = StockSignalProcessor(enable_intelligence=False)
    headline = "Taiwan Semi (TSM) EPS $1.00 Beats $0.90 Estimate"
    body = ""
    tickers = ["AAPL", "TSM"]
    signal = sp.process_news(headline=headline, body=body, tickers=tickers, source="benzinga")
    assert signal is not None
    assert signal.tickers[0] == "TSM"


def test_multi_ticker_analyst_with_explicit_ticker_is_reordered():
    sp = StockSignalProcessor(enable_intelligence=False)
    headline = "Rosenblatt initiates coverage on $QUBT with Buy rating, announces price target $12"
    body = ""
    tickers = ["IBM", "QUBT"]
    signal = sp.process_news(headline=headline, body=body, tickers=tickers, source="benzinga")
    assert signal is not None
    assert signal.tickers[0] == "QUBT"

