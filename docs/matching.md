# Benzinga → Polymarket Eşleştirme Problemi

## Mevcut Sistem Yapısı

```
stocktrading/
├── src/
│   ├── bots/
│   │   └── btc_daily/           # Tek bir sabit market için bot
│   │       ├── bot.py           # Ana orchestrator
│   │       ├── trader.py        # Polymarket API (ÇALIŞIYOR)
│   │       ├── market_finder.py # "Bitcoin Up or Down" market bulucu
│   │       ├── config.py        # Ayarlar
│   │       └── state_manager.py # State persistence
│   │
│   ├── integrations/
│   │   ├── benzinga/            # PLANLI - henüz yok
│   │   │   ├── client.py        # API client
│   │   │   └── models.py        # Haber modelleri
│   │   └── telegram/            # PLANLI - henüz yok
│   │
│   ├── detectors/               # PLANLI - stock catalyst detectors
│   └── processor/               # PLANLI - signal processor
│
├── .env                         # API keys (Benzinga, Polymarket)
└── docs/
    └── matching.md              # Bu dosya
```

### Şu An Çalışan

- **Polymarket Trader**: Order koyma, iptal etme, balance sorgulama
- **BTC Daily Bot**: Sabit "Bitcoin Up or Down" market'ı için grid trading

### Eksik Olan

- Benzinga API entegrasyonu
- Haber → Market eşleştirme sistemi
- Dinamik market keşfi

---

## Hedef: Haber-Market Eşleştirme

### Senaryo

```
┌─────────────────────────────────────────────────────────────────┐
│                      BENZINGA HABERİ                            │
├─────────────────────────────────────────────────────────────────┤
│ Başlık: "Apple Reports Q4 Earnings Beat, EPS $2.10 vs $1.95"   │
│ Ticker: AAPL                                                    │
│ Zaman: 2024-01-15 16:05:00 UTC                                 │
│ Kategori: Earnings                                              │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
                    ┌─────────────────┐
                    │   MATCHER ???   │
                    └─────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    POLYMARKET MARKETS                           │
├─────────────────────────────────────────────────────────────────┤
│ 1. "Will AAPL close above $200 on Jan 15?"      [72% YES]      │
│ 2. "Will Apple beat Q4 2024 earnings?"          [85% YES] ←──  │
│ 3. "Will Tim Cook announce AI product in Q1?"   [45% YES]      │
│ 4. "Will iPhone 16 sales exceed 50M units?"     [62% YES]      │
│ 5. "Will Apple stock hit ATH in January?"       [38% YES]      │
│ ... 200+ daha Apple ile ilgili market                          │
└─────────────────────────────────────────────────────────────────┘
```

### Problem Tanımı

**Input**: Benzinga'dan gelen haber (başlık, body, ticker, kategori, zaman)

**Output**: İlgili Polymarket market(ler) + işlem yönü (BUY YES / BUY NO)

**Zorluklar**:

1. **Semantic Gap**: "earnings beat" → "Will Apple beat earnings?" eşleşmesi semantic
2. **Temporal Matching**: Haber zamanı ile market resolution zamanı uyumlu olmalı
3. **Market Abundance**: Tek bir şirket için 100+ market olabilir
4. **False Positives**: Yanlış eşleşme = para kaybı
5. **Latency**: Haber geldiğinde hızlı karar vermek lazım (saniyeler)
6. **Market Liquidity**: Eşleşen market'ta yeterli likidite var mı?

---

## Örnek Senaryolar

### Senaryo 1: Earnings Beat

```
HABER:
  "Microsoft beats Q3 earnings expectations, cloud revenue up 29%"

BEKLENEN EŞLEŞMEler:
  ✓ "Will Microsoft beat Q3 2024 earnings?" → BUY YES
  ✓ "Will MSFT close above $400 today?" → BUY YES (momentum)
  ✗ "Will Microsoft acquire Activision?" → İLGİSİZ
  ✗ "Will Satya Nadella resign in 2024?" → İLGİSİZ
```

### Senaryo 2: FDA Approval

```
HABER:
  "FDA approves Pfizer's new RSV vaccine for adults 60+"

BEKLENEN EŞLEŞME:
  ✓ "Will FDA approve Pfizer RSV vaccine by Feb 2024?" → BUY YES
  ✓ "Will PFE stock rise 5%+ on FDA decision day?" → BUY YES
  ✗ "Will Pfizer CEO resign?" → İLGİSİZ
```

### Senaryo 3: M&A Announcement

```
HABER:
  "Breaking: Adobe to acquire Figma for $20B"

BEKLENEN EŞLEŞME:
  ✓ "Will Adobe acquire Figma?" → BUY YES (eğer varsa)
  ✓ "Will ADBE drop 10%+ on acquisition news?" → BUY YES
  ? "Will Figma IPO in 2024?" → RESOLVED NO (artık IPO olmayacak)
```

### Senaryo 4: Macro Event

```
HABER:
  "Fed raises interest rates by 25 basis points"

BEKLENEN EŞLEŞME:
  ✓ "Will Fed raise rates in January meeting?" → BUY YES
  ✓ "Will S&P 500 drop on Fed decision day?" → ???
  ✗ "Will Fed cut rates in 2024?" → FARKLI SORU
```

---

## Potansiyel Yaklaşımlar

### Yaklaşım 1: Keyword + Rule Based

```python
# Basit ama kırılgan
EARNINGS_KEYWORDS = ["earnings", "EPS", "revenue", "beat", "miss"]
FDA_KEYWORDS = ["FDA", "approval", "approved", "drug", "vaccine"]

def match_news_to_market(news, markets):
    if any(kw in news.title for kw in EARNINGS_KEYWORDS):
        # "earnings" içeren marketları filtrele
        return [m for m in markets if "earnings" in m.question.lower()]
```

**Pros**: Hızlı, basit, açıklanabilir
**Cons**: Çok fazla false positive/negative, ölçeklenmiyor

---

### Yaklaşım 2: Embedding + Semantic Search

```python
# Haber ve market'ları vektöre çevir, benzerlik hesapla
from sentence_transformers import SentenceTransformer

model = SentenceTransformer('all-MiniLM-L6-v2')

def match_news_to_market(news, markets):
    news_embedding = model.encode(news.title + " " + news.body)

    scores = []
    for market in markets:
        market_embedding = model.encode(market.question)
        similarity = cosine_similarity(news_embedding, market_embedding)
        scores.append((market, similarity))

    # En yüksek benzerlik
    return sorted(scores, key=lambda x: -x[1])[:5]
```

**Pros**: Semantic anlayış, keyword'e bağımlı değil
**Cons**: Embedding maliyeti, threshold belirleme zorluğu

---

### Yaklaşım 3: LLM Classification

```python
# GPT/Claude'a sor
def match_news_to_market(news, markets):
    prompt = f"""
    Haber: {news.title}

    Aşağıdaki Polymarket marketlarından hangisi bu haberle DOĞRUDAN ilgili?

    Marketlar:
    {format_markets(markets)}

    Sadece DOĞRUDAN ilgili olanları seç ve işlem yönünü belirt (BUY YES / BUY NO).
    Emin değilsen "NONE" de.
    """

    response = llm.complete(prompt)
    return parse_response(response)
```

**Pros**: En doğru anlayış, reasoning yapabilir
**Cons**: Yavaş (1-3 saniye), pahalı, rate limit

---

### Yaklaşım 4: Hybrid (Önerilen)

```
Step 1: Coarse Filter (hızlı)
  - Ticker bazlı filtreleme (AAPL haberi → AAPL marketları)
  - Kategori bazlı (Earnings haberi → Earnings marketları)
  - Zaman bazlı (aktif, yakında resolve olacak marketlar)

Step 2: Semantic Ranking (orta)
  - Kalan marketları embedding ile sırala
  - Top 10'u al

Step 3: LLM Verification (yavaş ama doğru)
  - Top 10'u LLM'e gönder
  - Kesin eşleşme ve işlem yönü al
```

```
Benzinga Haber
      │
      ▼
┌─────────────────┐
│  Coarse Filter  │  → 1000 market → 50 market (ticker + kategori)
│  (< 100ms)      │
└─────────────────┘
      │
      ▼
┌─────────────────┐
│ Semantic Rank   │  → 50 market → 10 market (embedding similarity)
│  (< 500ms)      │
└─────────────────┘
      │
      ▼
┌─────────────────┐
│ LLM Verify      │  → 10 market → 1-3 market (kesin eşleşme)
│  (1-3 sec)      │
└─────────────────┘
      │
      ▼
   Trade Decision
```

---

## Polymarket API: Market Discovery

### Mevcut Marketları Çekme

```python
# Polymarket Gamma API
import httpx

# Tüm aktif marketları çek
resp = httpx.get("https://gamma-api.polymarket.com/markets", params={
    "active": True,
    "closed": False,
    "limit": 100,
})
markets = resp.json()

# Örnek market yapısı
{
    "id": "0x...",
    "question": "Will Apple beat Q4 2024 earnings?",
    "slug": "will-apple-beat-q4-2024-earnings",
    "outcomes": ["Yes", "No"],
    "outcomePrices": ["0.85", "0.15"],
    "volume": "125000",
    "liquidity": "50000",
    "endDate": "2024-01-30T00:00:00Z",
    "category": "Business",
    "tags": ["Apple", "AAPL", "Earnings", "Tech"],
}
```

### Ticker ile Filtreleme

```python
# Polymarket'te direkt ticker search yok
# Tags veya question içinde arama yapmak lazım

def find_markets_by_ticker(ticker: str):
    resp = httpx.get("https://gamma-api.polymarket.com/markets", params={
        "active": True,
        "tag_slug": ticker.lower(),  # Bazen çalışıyor
    })

    # Veya question'da arama
    all_markets = get_all_active_markets()
    return [m for m in all_markets if ticker in m["question"]]
```

---

## Benzinga API: Haber Yapısı

```python
# Benzinga News API response örneği
{
    "id": "12345678",
    "title": "Apple Reports Q4 Earnings Beat, EPS $2.10 vs $1.95 Expected",
    "body": "Apple Inc. reported fourth-quarter earnings that exceeded...",
    "created": "2024-01-15T16:05:00Z",
    "updated": "2024-01-15T16:05:00Z",
    "author": "John Doe",
    "stocks": [
        {"name": "Apple Inc.", "ticker": "AAPL"}
    ],
    "channels": ["earnings", "tech"],
    "tags": ["earnings", "beat", "tech", "AAPL"],
}
```

---

## Açık Sorular (Research İçin)

1. **Polymarket API Limitleri**
   - Rate limit nedir?
   - Tüm marketları çekmenin en iyi yolu?
   - Real-time market updates var mı (WebSocket)?

2. **Embedding Model Seçimi**
   - Finans haberlerine özel model var mı?
   - FinBERT vs all-MiniLM vs OpenAI embeddings?

3. **Latency Gereksinimleri**
   - Haber geldiğinde ne kadar sürede trade açmalıyız?
   - Market fiyatları ne kadar hızlı hareket ediyor?

4. **Backtesting**
   - Geçmiş haberleri Polymarket geçmiş fiyatlarıyla eşleştirebilir miyiz?
   - Strateji karlı mı?

5. **Risk Yönetimi**
   - Yanlış eşleşme durumunda max kayıp?
   - Position sizing nasıl olmalı?

---

## Sonraki Adımlar

1. [ ] Benzinga API entegrasyonu (haber çekme)
2. [ ] Polymarket market discovery (aktif marketları indexleme)
3. [ ] Basit keyword matcher PoC
4. [ ] Embedding-based matcher PoC
5. [ ] Backtesting framework
6. [ ] LLM verification layer
7. [ ] End-to-end pipeline

---

## Kaynaklar

- [Polymarket API Docs](https://docs.polymarket.com/)
- [Benzinga API Docs](https://docs.benzinga.com/)
- [Sentence Transformers](https://www.sbert.net/)
- [FinBERT](https://huggingface.co/ProsusAI/finbert)
