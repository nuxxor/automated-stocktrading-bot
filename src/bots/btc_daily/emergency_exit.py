#!/usr/bin/env python3
"""
BTC Daily Bot - Emergency Exit Script

Acil durumlarda tum pozisyonlardan cikis yapar:
1. Tum acik orderlari iptal eder
2. Exchange'den gercek pozisyonu alir
3. Tum share'leri bid price'larindan satar

KULLANIM:
    # Sadece ne yapacagini goster (DRY RUN - DEFAULT)
    python emergency_exit.py

    # Gercek satis yap (DIKKAT!)
    python emergency_exit.py --execute

    # Onay istemeden direkt sat (CIFT DIKKAT!)
    python emergency_exit.py --execute --force

    # Kucuk miktar test (ornegin 20 share)
    python emergency_exit.py --execute --test-amount 20

    # Sadece belirli token sat (diger pozisyonlara dokunma)
    python emergency_exit.py --execute --token-id "TOKEN_ID"

GUVENLIK:
    - Default olarak DRY RUN modunda calisir
    - --execute olmadan hicbir islem yapilmaz
    - --force olmadan her adimda onay ister
"""

import asyncio
import argparse
import logging
import os
import sys
import json
from datetime import datetime
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from typing import Optional, List, Dict

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from dotenv import load_dotenv

from bots.btc_daily.trader import PolymarketTrader, OrderSide, OrderType, OrderResult
from bots.btc_daily.market_finder import BTCMarketFinder

# Direct py_clob_client for selling (bypasses async wrapper issues)
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import ApiCreds, OrderArgs, OrderType as ClobOrderType

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def floor_to_tick(price: float, tick_size: str) -> float:
    """Fiyati tick size'a gore asagi yuvarla."""
    try:
        p = Decimal(str(price))
        t = Decimal(str(tick_size))
        if t <= 0:
            t = Decimal("0.01")
        result = float((p / t).to_integral_value(rounding=ROUND_DOWN) * t)
        return result
    except Exception:
        return round(price, 2)

def ceil_to_tick(price: float, tick_size: str) -> float:
    """Fiyati tick size'a gore yukari yuvarla (min price'i garantilemek icin)."""
    try:
        p = Decimal(str(price))
        t = Decimal(str(tick_size))
        if t <= 0:
            t = Decimal("0.01")
        result = float((p / t).to_integral_value(rounding=ROUND_UP) * t)
        return result
    except Exception:
        return round(price, 2)


def clamp_price(price: float, min_p: float = 0.01, max_p: float = 0.99) -> float:
    """Fiyati min/max araligina sinirla."""
    return max(min_p, min(max_p, price))


class EmergencyExit:
    """
    Acil cikis yoneticisi.

    Tum pozisyonlari kapatir ve acik orderlari iptal eder.
    """

    def __init__(
        self,
        dry_run: bool = True,
        force: bool = False,
        slippage: float = 0.0,  # Nearest price by default (best bid)
        min_sell_price: float = 0.15,  # SAFETY: Never sell below $0.15
        test_amount: Optional[float] = None,
    ):
        self.dry_run = dry_run
        self.force = force
        self.slippage = slippage
        self.min_sell_price = min_sell_price
        self.test_amount = test_amount

        self.trader: Optional[PolymarketTrader] = None
        self.market_finder: Optional[BTCMarketFinder] = None
        self._clob_client: Optional[ClobClient] = None
        self._executor = None

        # Load credentials
        load_dotenv()
        self.api_key = os.getenv("POLYMARKET_API_KEY", "")
        self.api_secret = os.getenv("POLYMARKET_API_SECRET", "")
        self.api_passphrase = os.getenv("POLYMARKET_API_PASSPHRASE", "")
        self.private_key = os.getenv("POLYMARKET_PRIVATE_KEY", "")
        self.proxy_wallet = os.getenv("POLYMARKET_PROXY_WALLET", "")

    def _check_credentials(self) -> bool:
        """API credentials kontrolu."""
        missing = []
        if not self.api_key:
            missing.append("POLYMARKET_API_KEY")
        if not self.api_secret:
            missing.append("POLYMARKET_API_SECRET")
        if not self.api_passphrase:
            missing.append("POLYMARKET_API_PASSPHRASE")
        if not self.private_key:
            missing.append("POLYMARKET_PRIVATE_KEY")
        if not self.proxy_wallet:
            missing.append("POLYMARKET_PROXY_WALLET")

        if missing:
            logger.error(f"Eksik credentials: {', '.join(missing)}")
            return False
        return True

    def _get_confirmation(self, message: str) -> bool:
        """Kullanicidan onay al."""
        if self.force:
            return True

        print(f"\n{'='*60}")
        print(f"ONAY GEREKLI: {message}")
        print(f"{'='*60}")
        response = input("Devam etmek icin 'evet' yazin: ").strip().lower()
        return response in ("evet", "yes", "e", "y")

    async def _init_trader(self):
        """Trader'i baslat."""
        if self.trader is not None:
            return

        self.trader = PolymarketTrader(
            api_key=self.api_key,
            api_secret=self.api_secret,
            api_passphrase=self.api_passphrase,
            private_key=self.private_key,
            proxy_wallet=self.proxy_wallet,
            dry_run=False,
        )
        self.market_finder = BTCMarketFinder()

        # Direct CLOB client for selling
        self._clob_client = ClobClient(
            host="https://clob.polymarket.com",
            chain_id=137,
            key=self.private_key,
            creds=ApiCreds(
                api_key=self.api_key,
                api_secret=self.api_secret,
                api_passphrase=self.api_passphrase,
            ),
            signature_type=2,
            funder=self.proxy_wallet,
        )

    async def _close(self):
        """Kaynaklari kapat."""
        if self.market_finder:
            await self.market_finder.close()
        if self.trader:
            await self.trader.close()
        if self._executor:
            try:
                self._executor.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                # Python <3.9 compatibility for cancel_futures
                self._executor.shutdown(wait=False)

    async def _run_sync(self, func, *args, **kwargs):
        """Senkron fonksiyonlari async icinde bloklamadan calistir."""
        import concurrent.futures

        if self._executor is None:
            self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._executor,
            lambda: func(*args, **kwargs),
        )

    def _load_state(self) -> Dict:
        """State dosyasini yukle."""
        state_file = os.path.join(
            os.path.dirname(__file__),
            "../../../data/btc_daily_state.json"
        )

        if not os.path.exists(state_file):
            logger.warning(f"State dosyasi bulunamadi: {state_file}")
            return {}

        try:
            with open(state_file, 'r') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"State dosyasi okunamadi: {e}")
            return {}

    def _parse_bids(self, book: Dict) -> List[tuple]:
        """Order book'tan bid'leri parse et."""
        bids = book.get("bids", [])
        parsed = []

        for bid in bids:
            try:
                if isinstance(bid, dict):
                    price = float(bid.get("price", 0))
                    size = float(bid.get("size", 0))
                elif isinstance(bid, (list, tuple)) and len(bid) >= 2:
                    price = float(bid[0])
                    size = float(bid[1])
                else:
                    continue

                if price > 0 and size > 0:
                    parsed.append((price, size))
            except (TypeError, ValueError):
                continue

        parsed.sort(key=lambda x: x[0], reverse=True)
        return parsed

    async def get_positions(self) -> List[Dict]:
        """Exchange'den tum pozisyonlari al."""
        await self._init_trader()

        logger.info("Exchange'den pozisyonlar aliniyor...")
        positions = await self.trader.get_positions()

        result = []
        for pos in positions:
            if pos.size > 0:
                result.append({
                    "token_id": pos.token_id,
                    "size": pos.size,
                    "avg_entry": pos.avg_entry_price,
                    "current_price": pos.current_price,
                    "unrealized_pnl": pos.unrealized_pnl,
                })

        return result

    async def cancel_all_orders(self, token_id: Optional[str] = None) -> int:
        """Tum acik orderlari iptal et."""
        await self._init_trader()

        if self.dry_run:
            logger.info("[DRY RUN] Orderlar iptal edilecekti")
            return 0

        logger.info("Acik orderlar iptal ediliyor...")

        if token_id:
            orders = await self.trader.get_open_orders(token_id)
            order_ids = []
            for order in orders:
                order_id = order.get("orderID") or order.get("order_id") or order.get("id")
                if order_id:
                    order_ids.append(order_id)

            if order_ids:
                return await self.trader.cancel_orders(order_ids)
            return 0
        else:
            return await self.trader.cancel_all_orders()

    async def sell_position(
        self,
        token_id: str,
        shares_to_sell: float,
    ) -> tuple:
        """
        Pozisyonu sat.

        Order book'taki bid'lere FOK orderlar vererek satar.
        Tick size ve min order size'i /book'tan alir.

        Returns:
            (total_sold, total_value, avg_price)
        """
        await self._init_trader()

        def _to_int_shares(value: float) -> int:
            try:
                return int(Decimal(str(value)).to_integral_value(rounding=ROUND_DOWN))
            except Exception:
                return int(value)

        target_shares = _to_int_shares(shares_to_sell)
        if target_shares <= 0:
            logger.warning(f"Satilamayacak share miktari: {shares_to_sell}")
            return 0.0, 0.0, 0.0

        total_sold = 0
        total_value = 0.0

        # Basit yaklasim: her iterasyonda best bid'i al, uygun chunk'i FOK ile sat.
        # Buyuk pozisyonda birkac iterasyonda depth'i "toplayarak" cikar.
        max_attempts = 50
        attempts = 0
        while (target_shares - total_sold) > 0 and attempts < max_attempts:
            attempts += 1
            remaining = target_shares - total_sold

            book = await self.market_finder.get_order_book(token_id)
            bids = self._parse_bids(book)
            if not bids:
                logger.error("Order book'ta bid yok!")
                break

            tick_size = book.get("tick_size", "0.01")
            min_order_size_raw = book.get("min_order_size", 0)
            try:
                min_order_size = int(float(min_order_size_raw))
            except (TypeError, ValueError):
                min_order_size = 0
            if min_order_size < 1:
                min_order_size = 5  # Fallback

            effective_min_price = ceil_to_tick(self.min_sell_price, tick_size)
            if remaining < min_order_size:
                break

            bid_price, bid_size = bids[0]
            bid_size_int = _to_int_shares(bid_size)
            if bid_price < effective_min_price:
                logger.warning(
                    f"Best bid ${bid_price:.3f} efektif min ${effective_min_price:.3f}'in altinda, durduruluyor"
                )
                break
            if bid_size_int < min_order_size:
                # Top of book cok kucukse, bir sonraki refresh'te degisebilir.
                continue

            chunk = min(remaining, bid_size_int)
            if chunk < min_order_size:
                break

            raw_price = bid_price - max(0.0, self.slippage)
            sell_price = clamp_price(raw_price, 0.01, 0.99)
            sell_price = floor_to_tick(sell_price, tick_size)
            if sell_price < effective_min_price:
                sell_price = effective_min_price
            if sell_price > bid_price:
                # Bu fiyattan top-of-book'a vuramaz; bir sonraki refresh'i dene.
                continue

            logger.info(f"Satis denemesi: {chunk} share @ ${sell_price:.3f} (best bid ${bid_price:.3f})")

            if self.dry_run:
                total_sold += chunk
                total_value += chunk * sell_price
                continue

            try:
                signed_order = await self._run_sync(
                    self._clob_client.create_order,
                    OrderArgs(
                        token_id=token_id,
                        price=sell_price,
                        size=int(chunk),
                        side="SELL",
                    ),
                )
                result = await self._run_sync(
                    self._clob_client.post_order,
                    signed_order,
                    ClobOrderType.FOK,
                )

                if result.get("success"):
                    # FOK: ya tamamen ya hic; ama response alanlari degisebildigi icin chunk'i esas al.
                    total_sold += int(chunk)
                    total_value += float(chunk) * sell_price
                    logger.info(f"SATILDI: {chunk} @ ${sell_price:.3f}")
                else:
                    error_msg = result.get("errorMsg", "Unknown error")
                    logger.warning(f"Satis basarisiz: {error_msg}")
            except Exception as e:
                logger.error(f"Satis hatasi: {e}")

        avg_price = (total_value / total_sold) if total_sold > 0 else 0.0
        return float(total_sold), total_value, avg_price

    async def run(self, token_id: Optional[str] = None):
        """
        Ana cikis proseduru.

        1. Hedef token'i belirle (state/arg/gercek pozisyon)
        2. Pozisyonlari kontrol et
        3. Hedef token icin acik orderlari iptal et
        4. Pozisyonu sat
        """
        print("\n" + "="*70)
        print("  BTC DAILY BOT - ACIL CIKIS SCRIPTI")
        print("="*70)

        if self.dry_run:
            print("\n[DRY RUN MODU] Hicbir gercek islem yapilmayacak!")
        else:
            print("\n[!!! LIVE MODU !!!] GERCEK ISLEMLER YAPILACAK!")

        if self.test_amount:
            print(f"\n[TEST MODU] Sadece {self.test_amount:.2f} share satilacak")

        if token_id:
            print(f"\n[FILTRE] Sadece belirtilen token satilacak")

        print()

        # Credentials kontrolu
        if not self._check_credentials():
            logger.error("API credentials eksik!")
            return False

        try:
            await self._init_trader()

            # State'den token_id al (eger verilmediyse)
            state_token_id = None
            if not token_id:
                state = self._load_state()
                state_token_id = state.get("current_token_id", "")
                if state_token_id:
                    logger.info(f"State'den token_id alindi:")
                    logger.info(f"  Outcome: {state.get('current_outcome', 'Unknown')}")
                    logger.info(f"  Market: {state.get('current_market_slug', 'Unknown')}")
                    token_id = state_token_id

            # Pozisyonlari al
            logger.info("=" * 50)
            logger.info("ADIM 1: Pozisyonlar kontrol ediliyor...")
            logger.info("=" * 50)
            positions = await self.get_positions()

            if not positions:
                logger.info("Exchange'de pozisyon yok")
                return True

            # Hedef token secimi:
            # - token_id arg/state varsa onu tercih et
            # - state stale ise ve tek pozisyon varsa otomatik onu sec
            # - birden fazla pozisyon varsa ekstra onay
            if token_id:
                matching = [p for p in positions if p["token_id"] == token_id]
                if not matching:
                    if len(positions) == 1:
                        detected = positions[0]["token_id"]
                        logger.warning(
                            "State/arg token icin pozisyon bulunamadi; tek pozisyon tespit edildi, onu hedefliyorum: "
                            f"...{detected[-20:]}"
                        )
                        token_id = detected
                    else:
                        logger.error("Hedef token icin pozisyon yok ve birden fazla pozisyon var; guvenlik icin durduruldu.")
                        logger.error("Cozum: --token-id ver veya --force ile devam et.")
                        if self.force:
                            logger.warning("--force aktif; ilk pozisyon hedeflenecek (riskli).")
                            token_id = positions[0]["token_id"]
                        else:
                            return False

            if not token_id:
                if len(positions) == 1:
                    token_id = positions[0]["token_id"]
                    logger.info(f"Tek pozisyon bulundu, hedef token: ...{token_id[-20:]}")
                else:
                    if not self.force:
                        if not self._get_confirmation(
                            f"Beklenmeyen durum: {len(positions)} pozisyon bulundu. Ilkini satmak istiyor musun?"
                        ):
                            logger.info("Kullanici onay vermedi, iptal.")
                            return False
                    token_id = positions[0]["token_id"]

            # Sadece hedef token'i isle
            positions = [p for p in positions if p["token_id"] == token_id]
            if not positions:
                logger.info("Hedef token icin pozisyon yok")
                return True

            # KRITIK: Hedef token icin acik orderlari iptal et (locked balance riski)
            if not self.dry_run:
                logger.info("=" * 50)
                logger.info("ADIM 2: Acik orderlar iptal ediliyor...")
                logger.info("=" * 50)
                canceled = await self.cancel_all_orders(token_id)
                logger.info(f"{canceled} order iptal edildi")
            else:
                logger.info("[DRY RUN] Orderlar iptal edilecekti")

            # Pozisyonlari goster
            print("\n" + "-"*50)
            print("MEVCUT POZISYONLAR:")
            print("-"*50)

            total_value = 0.0
            for pos in positions:
                value = pos["size"] * pos["current_price"]
                total_value += value
                print(f"\nToken: {pos['token_id'][:30]}...")
                print(f"  Size: {pos['size']:.2f} shares")
                print(f"  Entry: ${pos['avg_entry']:.3f}")
                print(f"  Current: ${pos['current_price']:.3f}")
                print(f"  Value: ${value:.2f}")
                print(f"  Unrealized P&L: ${pos['unrealized_pnl']:.2f}")

            print(f"\nToplam Deger: ${total_value:.2f}")
            print("-"*50)

            # Her pozisyon icin sat
            logger.info("=" * 50)
            logger.info("ADIM 3: Pozisyon satiliyor...")
            logger.info("=" * 50)

            for pos in positions:
                pos_token_id = pos["token_id"]
                shares = pos["size"]

                # Test modu: sadece belirli miktar sat
                if self.test_amount:
                    shares = min(shares, self.test_amount)

                if shares < 5.0:
                    logger.info(f"Pozisyon cok kucuk: {shares:.2f} shares")
                    continue

                # Onay al
                if not self._get_confirmation(
                    f"{shares:.2f} share satilacak (token: ...{pos_token_id[-20:]})"
                ):
                    logger.info("Kullanici onay vermedi, atlaniyor...")
                    continue

                # Sat
                sold, value, avg_price = await self.sell_position(
                    token_id=pos_token_id,
                    shares_to_sell=shares,
                )

                print(f"\n{'='*50}")
                print(f"SATIS SONUCU:")
                print(f"  Satilan: {sold:.2f} shares")
                print(f"  Toplam Deger: ${value:.2f}")
                print(f"  Ortalama Fiyat: ${avg_price:.3f}")
                print(f"{'='*50}\n")

            return True

        except Exception as e:
            logger.error(f"Hata: {e}", exc_info=True)
            return False

        finally:
            await self._close()


async def main():
    """Ana giris noktasi."""
    parser = argparse.ArgumentParser(
        description="BTC Daily Bot - Acil Cikis Scripti",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
ORNEKLER:
  # Sadece ne yapacagini goster (guvenli)
  python emergency_exit.py

  # Gercek satis yap (tum pozisyonlar)
  python emergency_exit.py --execute

  # Onay istemeden sat
  python emergency_exit.py --execute --force

  # Kucuk test satisi
  python emergency_exit.py --execute --test-amount 50

  # SADECE belirli token sat (diger pozisyonlara dokunmaz)
  python emergency_exit.py --execute --token-id "TOKEN_ID_HERE"
        """
    )

    parser.add_argument(
        "--execute",
        action="store_true",
        help="Gercek satis yap (bu olmadan DRY RUN calisir)"
    )
    parser.add_argument(
        "--force", "-f",
        action="store_true",
        help="Onay istemeden sat (DIKKATLI KULLAN)"
    )
    parser.add_argument(
        "--test-amount",
        type=float,
        default=None,
        help="Test icin sadece bu kadar share sat (ornegin: 50)"
    )
    parser.add_argument(
        "--token-id",
        type=str,
        default=None,
        help="SADECE bu token'i sat (diger pozisyonlara dokunmaz)"
    )
    parser.add_argument(
        "--slippage",
        type=float,
        default=0.0,
        help="Bid fiyattan dusulecek tolerans (default: 0.0 = en yakin fiyat)"
    )
    parser.add_argument(
        "--min-price",
        type=float,
        default=0.15,
        help="Minimum satis fiyati (default: 0.15 - ASLA bunun altinda satmaz)"
    )

    args = parser.parse_args()

    # Guvenlik uyarisi
    if args.execute and not args.test_amount and args.force:
        print("\n" + "!"*70)
        print("  UYARI: LIVE + FORCE MODU")
        print("  TUM POZISYONLAR ONAYSIZ SATILACAK!")
        print("!"*70)
        response = input("\nDevam etmek icin 'ONAYLI' yazin: ").strip()
        if response != "ONAYLI":
            print("Iptal edildi.")
            return

    exit_handler = EmergencyExit(
        dry_run=not args.execute,
        force=args.force,
        slippage=args.slippage,
        min_sell_price=args.min_price,
        test_amount=args.test_amount,
    )

    success = await exit_handler.run(token_id=args.token_id)

    if success:
        print("\nIslem tamamlandi.")
    else:
        print("\nIslem basarisiz!")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
