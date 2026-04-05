#!/usr/bin/env python3
"""
Liquidate all IB positions (paper or live).

Safety:
- Default is dry-run (no orders).
- Use --confirm to actually place orders.

Typical (paper) usage:
  python3 scripts/liquidate_ib_positions.py --paper
  python3 scripts/liquidate_ib_positions.py --paper --confirm
"""

from __future__ import annotations

import argparse
import sys
import time
import re
from typing import Iterable, Tuple

from ib_insync import IB, LimitOrder, MarketOrder, Stock

# ib_insync treats IB code 10349 ("Order TIF was set to DAY based on order preset.")
# as a fatal error and marks the trade Cancelled locally. In practice this is a
# non-fatal preset adjustment notice. Patch the wrapper to treat 10349 as warning
# for orders (not for request futures).
import ib_insync.wrapper as _ibw

if not getattr(_ibw.Wrapper.error, "_stocktrading_patched_10349", False):
    _orig_ib_error = _ibw.Wrapper.error

    def _patched_ib_error(self, reqId, errorCode, errorString, advancedOrderRejectJson):
        if errorCode == 10349 and reqId not in self._futures:
            return _orig_ib_error(self, reqId, 0, errorString, advancedOrderRejectJson)
        return _orig_ib_error(self, reqId, errorCode, errorString, advancedOrderRejectJson)

    _patched_ib_error._stocktrading_patched_10349 = True
    _ibw.Wrapper.error = _patched_ib_error


def _iter_positions(ib: IB) -> Iterable[Tuple[str, float, object]]:
    for p in ib.positions():
        qty = float(getattr(p, "position", 0) or 0)
        if qty == 0:
            continue
        contract = getattr(p, "contract", None)
        symbol = getattr(contract, "symbol", None) or getattr(p, "symbol", None) or "UNKNOWN"
        yield str(symbol), qty, contract


def _has_working_order(ib: IB, symbol: str, action: str) -> bool:
    """True if there is already a working order for this symbol+side."""
    sym = str(symbol or "").upper()
    side = str(action or "").upper()
    for trade in ib.openTrades():
        try:
            tsym = str(getattr(trade.contract, "symbol", "") or "").upper()
            if tsym != sym:
                continue
            tside = str(getattr(trade.order, "action", "") or "").upper()
            if tside != side:
                continue
            status = getattr(trade.orderStatus, "status", "")
            if status not in {"Filled", "Cancelled", "ApiCancelled", "Inactive"}:
                return True
        except Exception:
            continue
    return False


_MAX_SIZE_RE = re.compile(r"not\\s*exceeding\\s+(\\d+)", re.IGNORECASE)


def main() -> int:
    parser = argparse.ArgumentParser(description="Liquidate all Interactive Brokers positions.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--paper", action="store_true", help="Use paper trading port (default 7497)")
    mode.add_argument("--live", action="store_true", help="Use live trading port (default 7496)")

    parser.add_argument("--host", default="127.0.0.1", help="TWS/IB Gateway host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Override port (paper 7497, live 7496)")
    parser.add_argument("--client-id", type=int, default=None, help="Client ID (optional)")
    parser.add_argument(
        "--ticker",
        action="append",
        default=None,
        help="Only liquidate this ticker (repeatable)",
    )
    outside_group = parser.add_mutually_exclusive_group()
    outside_group.add_argument(
        "--outside-rth",
        dest="outside_rth",
        action="store_true",
        help="Allow orders outside regular trading hours",
    )
    outside_group.add_argument(
        "--no-outside-rth",
        dest="outside_rth",
        action="store_false",
        help="Do not allow orders outside regular trading hours (default)",
    )
    parser.set_defaults(outside_rth=False)
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Actually place liquidation orders (otherwise dry-run)",
    )
    parser.add_argument("--timeout-s", type=float, default=20.0, help="Wait timeout per order (default 20s)")
    parser.add_argument("--passes", type=int, default=3, help="Max liquidation passes (default 3)")
    parser.add_argument("--settle-s", type=float, default=2.0, help="Seconds to wait between passes (default 2s)")
    parser.add_argument(
        "--max-order-qty",
        type=float,
        default=None,
        help="Max quantity per order (optional; helps illiquid microcaps)",
    )
    parser.add_argument(
        "--cancel-open",
        action="store_true",
        help="Cancel any open orders before each pass (reduces overshoot risk)",
    )
    parser.add_argument(
        "--use-limit",
        action="store_true",
        help="Use aggressive limit orders (better for illiquid microcaps)",
    )
    parser.add_argument(
        "--slippage-pct",
        type=float,
        default=20.0,
        help="Limit slippage percent for marketable limit orders (default 20)",
    )

    args = parser.parse_args()
    tickers_filter = {t.strip().upper() for t in (args.ticker or []) if str(t).strip()}

    port = args.port
    if port is None:
        port = 7496 if args.live else 7497

    client_id = args.client_id
    if client_id is None:
        # Use a stable default so repeated runs can manage/cancel previous orders.
        client_id = 9001

    ib = IB()
    try:
        ib.connect(args.host, port, clientId=client_id, readonly=False, timeout=8)
    except Exception as e:
        print(f"❌ IB connect failed: {e}")
        return 2

    try:
        # Only clientId=0 can auto-bind orders from other clientIds.
        if client_id == 0:
            try:
                ib.reqAutoOpenOrders(True)
            except Exception:
                try:
                    ib.client.reqAutoOpenOrders(True)
                except Exception:
                    pass

        print(f"Connected: {args.host}:{port} (clientId={client_id})")
        positions = list(_iter_positions(ib))
        if tickers_filter:
            positions = [p for p in positions if str(p[0]).upper() in tickers_filter]
        if not positions:
            print("✅ No open positions.")
            return 0

        print(f"Found {len(positions)} open positions:")
        for symbol, qty, _ in positions:
            side = "LONG" if qty > 0 else "SHORT"
            print(f" - {symbol}: {side} {abs(qty)}")

        if not args.confirm:
            print("\nDRY RUN: no orders placed. Re-run with --confirm to liquidate.")
            return 0

        max_passes = max(1, int(args.passes))
        settle_s = max(0.0, float(args.settle_s))

        for pass_idx in range(1, max_passes + 1):
            positions = list(_iter_positions(ib))
            if tickers_filter:
                positions = [p for p in positions if str(p[0]).upper() in tickers_filter]
            if not positions:
                print("\n✅ All positions closed.")
                return 0

            print(f"\nPass {pass_idx}/{max_passes}: placing liquidation orders for {len(positions)} positions...")
            if args.cancel_open:
                try:
                    symbols = {s for (s, _q, _c) in positions}
                    try:
                        ib.reqAllOpenOrders()
                    except Exception:
                        ib.reqOpenOrders()
                    ib.sleep(0.5)

                    # Cancel any open trades for the symbols we're liquidating,
                    # even if they were placed by another clientId.
                    for trade in ib.openTrades():
                        try:
                            sym = getattr(trade.contract, "symbol", None)
                            status = getattr(trade.orderStatus, "status", "")
                            if sym in symbols and status not in {"Filled", "Cancelled", "ApiCancelled", "Inactive"}:
                                ib.cancelOrder(trade.order)
                        except Exception:
                            pass
                    ib.sleep(0.5)
                except Exception:
                    pass

            for symbol, qty, _contract in positions:
                action = "SELL" if qty > 0 else "BUY"
                total_qty = abs(qty)
                if args.max_order_qty is not None:
                    try:
                        max_qty = float(args.max_order_qty)
                        if max_qty > 0:
                            total_qty = min(total_qty, max_qty)
                    except Exception:
                        pass

                # If market is closed, orders may sit working; don't stack duplicates.
                if _has_working_order(ib, symbol, action):
                    print(f" - {symbol}: {action} skipped (existing working order)")
                    continue

                # Use SMART routing to avoid direct-route precautionary blocks (10311).
                try:
                    smart = Stock(symbol, "SMART", "USD")
                    qualified = ib.qualifyContracts(smart)
                    if not qualified:
                        print(f"❌ {symbol}: could not qualify SMART contract")
                        continue
                    contract = qualified[0]
                except Exception as e:
                    print(f"❌ {symbol}: qualifyContracts failed: {e}")
                    continue

                order = None
                if args.use_limit:
                    try:
                        tickers = ib.reqTickers(contract)
                        t = tickers[0] if tickers else None
                        bid = float(getattr(t, "bid", 0) or 0) if t else 0.0
                        ask = float(getattr(t, "ask", 0) or 0) if t else 0.0
                        last = float(getattr(t, "last", 0) or 0) if t else 0.0
                        mid = float(getattr(t, "marketPrice", lambda: 0)() or 0) if t else 0.0
                    except Exception:
                        bid = ask = last = mid = 0.0

                    ref = 0.0
                    if action == "SELL":
                        ref = bid or last or mid or ask
                        if ref <= 0:
                            ref = 0.01
                        limit_price = max(0.01, ref * (1.0 - abs(float(args.slippage_pct)) / 100.0))
                    else:
                        ref = ask or last or mid or bid
                        if ref <= 0:
                            ref = 0.01
                        limit_price = max(0.01, ref * (1.0 + abs(float(args.slippage_pct)) / 100.0))

                    order = LimitOrder(action, total_qty, round(limit_price, 4))
                else:
                    order = MarketOrder(action, total_qty)

                try:
                    order.outsideRth = bool(args.outside_rth)
                    order.tif = "DAY"
                except Exception:
                    pass

                try:
                    trade = ib.placeOrder(contract, order)
                except Exception as e:
                    print(f"❌ {symbol}: placeOrder failed: {e}")
                    continue

                deadline = time.time() + float(args.timeout_s)
                while time.time() < deadline:
                    ib.waitOnUpdate(timeout=1)
                    status = getattr(trade.orderStatus, "status", "")
                    if status in {"Filled", "Cancelled", "ApiCancelled", "Inactive"}:
                        break

                status = getattr(trade.orderStatus, "status", "UNKNOWN")
                filled = getattr(trade.orderStatus, "filled", None)
                remaining = getattr(trade.orderStatus, "remaining", None)
                print(f" - {symbol}: {action} {total_qty} -> status={status} filled={filled} remaining={remaining}")

                # If rejected due to max-size control ("not exceeding 22000"), retry once with that size.
                if status in {"Inactive", "Cancelled"} and not args.max_order_qty:
                    msg = ""
                    try:
                        if trade.log:
                            msg = str(trade.log[-1].message or "")
                    except Exception:
                        msg = ""
                    m = _MAX_SIZE_RE.search(msg)
                    if m:
                        try:
                            allowed = float(m.group(1))
                        except Exception:
                            allowed = None
                        if allowed and allowed > 0 and allowed < total_qty and not _has_working_order(ib, symbol, action):
                            retry = MarketOrder(action, allowed)
                            try:
                                retry.outsideRth = bool(args.outside_rth)
                                retry.tif = "DAY"
                            except Exception:
                                pass
                            try:
                                retry_trade = ib.placeOrder(contract, retry)
                                deadline = time.time() + float(args.timeout_s)
                                while time.time() < deadline:
                                    ib.waitOnUpdate(timeout=1)
                                    st = getattr(retry_trade.orderStatus, "status", "")
                                    if st in {"Filled", "Cancelled", "ApiCancelled", "Inactive"}:
                                        break
                                st = getattr(retry_trade.orderStatus, "status", "UNKNOWN")
                                f = getattr(retry_trade.orderStatus, "filled", None)
                                r = getattr(retry_trade.orderStatus, "remaining", None)
                                print(f"   ↳ retry {symbol}: {action} {allowed} -> status={st} filled={f} remaining={r}")
                            except Exception as e:
                                print(f"   ↳ retry {symbol} failed: {e}")

            if settle_s:
                ib.sleep(settle_s)

        remaining = list(_iter_positions(ib))
        if not remaining:
            print("\n✅ All positions closed.")
            return 0

        print(f"\n⚠️ Remaining {len(remaining)} open positions after {max_passes} passes:")
        for symbol, qty, _ in remaining:
            side = "LONG" if qty > 0 else "SHORT"
            print(f" - {symbol}: {side} {abs(qty)}")

        return 1
    finally:
        try:
            ib.disconnect()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
