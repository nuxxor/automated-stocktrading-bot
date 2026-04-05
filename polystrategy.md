# Polymarket BTC Daily Trading Bot - Strateji Dokümantasyonu

## Genel Bakış

Bot, Polymarket'teki günlük Bitcoin fiyat aralığı tahmin marketlerinde otomatik alım-satım yapıyor.

**Market Tipi:** "Bitcoin price on January 12?" formatında günlük marketler
**Hedef:** BTC spot fiyatına en yakın fiyat bandının **NO** tokenını trade etmek

---

## Token Seçimi

### NO Token Alımı (Kritik Detay)

Bot, seçilen fiyat bandının **NO tokenını** alıyor (YES değil).

```
market_finder.py satır 282:
token_id=token_ids[no_index]
```

### Band Seçim Mantığı

1. BTC spot fiyatı çekilir (Binance/Coinbase)
2. Spot fiyata en yakın fiyat bandı seçilir
3. O bandın NO tokenı trade edilir

**Örnek:**
- BTC Spot: $91,500
- Seçilen Band: 90,000-92,000
- Trade Edilen: 90,000-92,000 bandının NO tokenı

---

## Kazanç/Kayıp Senaryoları

### NO Token Dinamiği

| BTC Final Fiyatı | Band Sonucu | NO Token Sonucu | Sonuç |
|------------------|-------------|-----------------|-------|
| $93,000 (band dışı) | Band KAYBEDER | NO = $1.00 | **KAZANÇ** |
| $89,000 (band dışı) | Band KAYBEDER | NO = $1.00 | **KAZANÇ** |
| $91,000 (band içi) | Band KAZANIR | NO = $0.00 | **KAYIP** |

### Özet
- BTC bandın **DIŞINDA** biterse → NO token kazanır → Sen kazanırsın
- BTC bandın **İÇİNDE** biterse → NO token kaybeder → Sen kaybedersin

---

## Grid Alım Stratejisi

### Fiyat Aralığı

```python
min_buy_price: float = 0.24
max_buy_price: float = 0.29  # ASLA bu fiyatın üstünde almaz
```

### Grid Seviyeleri

6 seviyeli grid yapısı ($0.24 - $0.29 arası):

| Seviye | Fiyat | Ağırlık Mantığı |
|--------|-------|-----------------|
| 1 | $0.24 | En yüksek miktar |
| 2 | $0.25 | |
| 3 | $0.26 | |
| 4 | $0.27 | |
| 5 | $0.28 | |
| 6 | $0.29 | En düşük miktar |

### Ağırlık Hesaplama

```python
buy_weight_growth_pct: float = 0.15  # Her alt seviye +%15 daha fazla
```

Her alt seviyede %15 daha fazla USD yatırılır. Düşük fiyatlarda daha agresif alım.

### Alım Tetikleme

- Fiyat grid seviyesine düştüğünde alım tetiklenir
- Her seviye bir kez doldurulur
- GTC (Good-Til-Cancelled) limit emirleri önceden yerleştirilir

---

## Satış Stratejisi

### Fiyat Aralığı

```python
sell_min_price: float = 0.35
sell_max_price: float = 0.40
sell_levels: int = 5
```

### Satış Seviyeleri

| Seviye | Fiyat |
|--------|-------|
| 1 | $0.350 |
| 2 | $0.3625 |
| 3 | $0.375 |
| 4 | $0.3875 |
| 5 | $0.400 |

### Satış Mantığı

- BID fiyatı satış seviyesine ulaştığında satış tetiklenir
- Ağırlıklı satış: üst seviyelerde daha fazla satılır
- FOK (Fill-or-Kill) emirleri ile anında satış

```python
sell_weight_exponent: float = 1.3
```

---

## Zaman Pencereleri (TSI = UTC+3)

### Ana Trading Penceresi

```python
start_hour: 15, start_minute: 50  # 15:50 TSI
end_hour: 17, end_minute: 50      # 17:50 TSI
```

**Toplam:** 2 saat aktif trading

### Buy Focus Penceresi

```python
buy_focus_start: 16:10 TSI
buy_focus_end: 16:55 TSI
```

Bu pencerede yeni alım emirleri yerleştirilir.

### Aggressive Sell Penceresi

```python
sell_aggressive_start: 17:05 TSI
sell_aggressive_end: 17:35 TSI
sell_aggressive_cooldown: 0.2s
```

Bu pencerede satış cooldown'u 1s'den 0.2s'ye düşer - daha hızlı satış.

### Forced Exit

```python
force_exit_on_window_close: bool = True
```

17:50 TSI'de pencere kapandığında:
1. Tüm açık alım emirleri iptal edilir
2. Kalan pozisyon agresif şekilde tasfiye edilir

---

## Bütçe Yönetimi

### Bütçe Hesaplama

```python
daily_budget_pct: float = 1.0  # Bakiyenin %100'ü
min_order_size: float = 5.0   # Minimum emir $5
```

### Bakiye Kontrolü

```python
# Açık BUY emirlerinin rezerve ettiği miktar düşülür
available_balance = total_balance - reserved_by_open_orders
```

### Rebalance Özelliği

```python
rebalance_unfilled_budget: bool = True
rebalance_threshold_pct: float = 0.10  # %10 fark varsa
rebalance_threshold_usd: float = 25.0  # veya $25 fark varsa
rebalance_cooldown: float = 30.0       # 30 saniye cooldown
```

Doldurulmamış grid seviyeleri, mevcut bakiyeye göre yeniden dağıtılır.

---

## Tatil/Hafta Sonu Yönetimi

```python
trade_weekends: bool = False
skip_us_market_holidays: bool = True
skip_us_market_early_closes: bool = True
force_exit_on_closed_day: bool = True
```

Hafta sonları ve ABD tatillerinde:
- Yeni alım yapılmaz
- Mevcut pozisyon tasfiye edilir

---

## Risk Parametreleri

### Slippage

```python
slippage_tolerance: float = 0.02  # %2
```

### Retry Mantığı

```python
max_retries: int = 3
exit_retry_attempts: int = 5
exit_retry_delay: float = 5.0  # saniye
sell_attempt_cooldown: float = 1.0  # saniye
```

---

## State Yönetimi

### Dosya Konumu

```
data/btc_daily_state.json
```

### Kaydedilen Veriler

- Güncel market/token bilgisi
- Grid seviyeleri ve doluluk durumu
- Satış seviyeleri ve doluluk durumu
- Pozisyon bilgisi (shares, avg_entry, cost)
- Günlük istatistikler (buys, sells, P&L)
- Geçmiş günlerin özeti

---

## Metrics Logging

### Dosya Formatı

```
data/btc_daily_metrics_YYYY-MM-DD.csv
```

### Kaydedilen Metrikler

- Timestamp (UTC & TSI)
- BTC spot fiyatı
- YES/NO token bid/ask/mid/spread
- Pozisyon büyüklüğü
- Bütçe durumu
- Market likidite/volume

```python
metrics_log_interval: float = 2.0  # Her 2 saniyede bir
```

---

## Order Book Kullanımı

### Alım (BUY)

- ASK tarafına bakılır
- Limit fiyat: `current_price + slippage_tolerance`
- Fakat asla `max_buy_price`'ı geçmez

### Satım (SELL)

- **BID** tarafına bakılır (önemli!)
- BID fiyatı satış seviyesine ulaşmalı
- FOK emirleri ile bid book'a karşı satış

```python
# bot.py satır 1190
sold, avg_price = await self._sell_against_bids(
    min_price=target_price,
    shares=shares_to_sell,
)
```

---

## Mevcut Durum Özeti (2026-01-12)

### Aktif Market
- **Slug:** bitcoin-price-on-january-12
- **Outcome:** 90,000-92,000
- **Token:** NO token

### Grid Seviyeleri

| Fiyat | Miktar | Durum |
|-------|--------|-------|
| $0.24 | $693.99 | Bekliyor |
| $0.25 | $603.47 | DOLDU (2413.88 shares) |
| $0.26 | $451.14 | DOLDU (1735.15 shares) |
| $0.27 | $350.18 | DOLDU (1296.96 shares) |
| $0.28 | $272.81 | DOLDU (974.32 shares) |
| $0.29 | $237.23 | DOLDU (818.03 shares) |

### Satış Seviyeleri

| Fiyat | Durum |
|-------|-------|
| $0.350 | DOLDU (332.08 shares) |
| $0.375 | DOLDU (720.87 shares) |
| $0.400 | Bekliyor |
| $0.425 | Bekliyor |
| $0.450 | Bekliyor |

### Günlük İstatistikler

- **Alımlar:** 5 adet, toplam $1,914.83
- **Satımlar:** 6 adet, toplam $1,056.02
- **Realized P&L:** +$281.97

---

## Eksik Özellikler (Tartışma Aşamasında)

### BTC Spot Fiyat Koruması

Henüz implement edilmedi. Potansiyel mantık:

- BTC bandın içine girerse veya yaklaşırsa → Risk artar
- Risk artınca agresif satış tetiklenebilir
- Şu an bot sadece NO token fiyatına bakıyor, BTC spot'a bakmıyor

---

## Teknik Detaylar

### API Endpoints

```python
GAMMA_API_URL = "https://gamma-api.polymarket.com"
CLOB_API_URL = "https://clob.polymarket.com"
COINBASE_SPOT_URL = "https://api.coinbase.com/v2/prices/spot?currency=USD"
BINANCE_SPOT_URL = "https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT"
```

### Rate Limits

```python
price_check_interval: float = 0.02  # 20ms (150 req/s limit)
order_sync_interval: float = 5.0    # 5 saniye
market_check_interval: int = 300    # 5 dakika
position_sync_interval: float = 30.0  # 30 saniye
```

---

## Kod Dosyaları

| Dosya | Açıklama |
|-------|----------|
| `bot.py` | Ana bot mantığı, trading loop |
| `config.py` | Tüm konfigürasyon parametreleri |
| `market_finder.py` | Market bulma, outcome seçimi |
| `state_manager.py` | State persistence |
| `trader.py` | Polymarket API entegrasyonu |
| `market_calendar.py` | US market takvimi |
