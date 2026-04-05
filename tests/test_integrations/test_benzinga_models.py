from src.integrations.benzinga.models import BenzingaNewsArticle


def test_extract_tickers_preserves_order_and_dedupes():
    data = {
        "id": 1,
        "title": "Example",
        "stocks": [
            {"name": "ABBV"},
            {"name": "WST"},
            {"name": "abbv"},
            {"symbol": "WST"},
        ],
    }

    article = BenzingaNewsArticle.from_api_response(data)

    assert article.tickers == ["ABBV", "WST"]

