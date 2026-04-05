# Ubuntu Desktop Notification System - Trading Alerts

## Mevcut Sistem

### Kullanılan Teknoloji
- **notify-send** - libnotify command-line tool
- **canberra-gtk-play** - Ses çalma (GTK sound events)
- **GNOME Shell Notification Daemon** - Bildirimleri render eden sistem

### Sistem Bilgileri
```
OS:           Ubuntu 24.04.3 LTS (Noble Numbat)
Desktop:      GNOME Shell 46.0
Display:      X11 (:1)
Notification: org.freedesktop.Notifications (GNOME Shell)
```

### Çalışma Şekli
```
Python (notify_buy/sell/poly)
        ↓
subprocess → notify-send
        ↓
D-Bus → org.freedesktop.Notifications
        ↓
GNOME Shell → Ekranda gösterir
        +
canberra-gtk-play → Ses çalar
```

### Dosyalar
```
src/notifications/
├── __init__.py          # Public API exports
├── desktop.py           # Ana notification modülü
└── gtk_overlay.py       # Custom GTK overlay (kullanılmıyor şu an)
```

### Kullanım
```python
from src.notifications import notify_buy, notify_sell, notify_poly

# IB Trade
notify_buy("AAPL", 150, 185.50, "FDA_APPROVAL", paper=True)
notify_sell("TSLA", 50, 245.00, "STOP_LOSS", paper=False)

# Polymarket
notify_poly("Will Bitcoin hit 100k?", "YES", 0.65, 100.0, paper=True)
```

---

## Sınırlamalar

| Özellik | Durum | Neden |
|---------|-------|-------|
| Custom Renk | ❌ | GNOME Shell markup desteklemiyor |
| Custom Font | ❌ | GNOME Shell teması kontrol ediyor |
| Pozisyon | ❌ | GNOME Shell sabit (ekran ortası üst) |
| Şeffaflık | ❌ | GNOME temasına bağlı |
| Animasyon | Sınırlı | GNOME default fade-in/out |

---

## Alternatifler (Araştırma İçin)

### 1. **Dunst** ⭐ EN İYİ ALTERNATİF
- **URL:** https://dunst-project.org/
- **Kurulum:** `sudo apt install dunst`
- **Özellikler:**
  - Tam özelleştirilebilir (renk, font, pozisyon, boyut)
  - Siyah tema, yeşil yazı mümkün
  - Sol üst köşe mümkün
  - Keyboard shortcuts
  - History
  - Rules (app'e göre farklı stil)
- **Dezavantaj:** GNOME Shell'i devre dışı bırakmak lazım (logout/login gerekli)
- **Config:** `~/.config/dunst/dunstrc` (zaten oluşturduk)

```bash
# Dunst'a geçmek için:
gsettings set org.gnome.desktop.notifications show-banners false
# Logout/login
dunst &
```

### 2. **Deadd Notification Center**
- **URL:** https://github.com/phuhl/linux_notification_center
- **Özellikler:**
  - Modern görünüm
  - Notification center (geçmiş)
  - CSS ile özelleştirme
  - Click actions
- **Kurulum:** AUR/build from source

### 3. **Wired Notify**
- **URL:** https://github.com/Toqozz/wired-notify
- **Özellikler:**
  - Rust ile yazılmış (hızlı)
  - Tam özelleştirilebilir layout
  - Şeffaflık desteği
  - Animasyonlar
- **Kurulum:** Cargo/build from source

### 4. **Sway Notification Center (SwayNC)**
- **URL:** https://github.com/ErikReider/SwayNotificationCenter
- **Özellikler:**
  - GTK4 tabanlı
  - JSON config
  - CSS styling
  - Do Not Disturb
- **Not:** Wayland için optimize ama X11'de de çalışır

### 5. **Noti**
- **URL:** https://github.com/variadico/noti
- **Özellikler:**
  - Basit CLI tool
  - Pushover/Slack/Telegram entegrasyonu
  - Uzaktan bildirim için ideal

### 6. **ntfy**
- **URL:** https://ntfy.sh/
- **Özellikler:**
  - Self-hosted veya cloud
  - Telefona push notification
  - HTTP API
  - Web UI
- **Kullanım:** Tokyo server → ntfy → Telefon + Desktop

### 7. **Avizo**
- **URL:** https://github.com/misterdanb/avizo
- **Özellikler:**
  - macOS tarzı OSD
  - Volume/brightness için güzel
  - Minimal

### 8. **Mako**
- **URL:** https://github.com/emersion/mako
- **Özellikler:**
  - Wayland native
  - Basit config
  - Hızlı

---

## Önerilen Yapılandırma

### Kısa Vadeli (Şu an)
```
notify-send + canberra-gtk-play
✅ Çalışıyor
✅ Ses var
❌ Özelleştirme yok
```

### Orta Vadeli (Logout yapabildiğinde)
```
Dunst
✅ Siyah/yeşil tema
✅ Sol üst köşe
✅ Custom font
✅ Config hazır (~/.config/dunst/dunstrc)
```

### Uzun Vadeli (Remote trading için)
```
ntfy.sh veya Telegram Bot
✅ Telefona bildirim
✅ Tokyo server'dan direkt
✅ Her yerden erişim
```

---

## Dunst Hazır Config

Zaten oluşturduk: `~/.config/dunst/dunstrc`

```ini
[global]
    origin = top-left
    offset = 20x40
    width = 400
    frame_color = "#00ff00"
    font = JetBrains Mono 11
    corner_radius = 12

[urgency_critical]
    background = "#0a0a0a"
    foreground = "#00ff00"
    frame_color = "#00ff00"
    timeout = 12
```

---

## Test Komutları

```bash
# Mevcut sistem test
notify-send -u critical "🟢 BUY AAPL" "150 @ \$185.50"
canberra-gtk-play -i bell

# Python ile test
python3 -c "from src.notifications import notify_buy; notify_buy('AAPL', 150, 185.50, 'FDA', True)"

# Dunst test (aktifse)
dunstify -u critical "BUY AAPL" "150 @ \$185.50"
```

---

## Kaynaklar

- [Arch Wiki - Desktop Notifications](https://wiki.archlinux.org/title/Desktop_notifications)
- [Dunst Documentation](https://dunst-project.org/documentation/)
- [freedesktop.org Notification Spec](https://specifications.freedesktop.org/notification-spec/)
- [GNOME Shell Extensions](https://extensions.gnome.org/) (notification pozisyonu için)
