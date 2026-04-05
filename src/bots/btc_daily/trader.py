"""
Polymarket CLOB API Trader.

Uses py_clob_client for proper EIP-712 order signing.
Supports proxy wallet (Gnosis Safe) signatures.
"""

import time
import logging
from datetime import datetime
from typing import Optional, Dict, Any, List
from dataclasses import dataclass
from enum import Enum
import asyncio
from concurrent.futures import ThreadPoolExecutor

import httpx
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import (
    ApiCreds,
    OrderArgs,
    OrderType as ClobOrderType,
    OpenOrderParams,
    BalanceAllowanceParams,
    AssetType,
)

logger = logging.getLogger(__name__)

# Thread pool for running sync py_clob_client in async context
_executor = ThreadPoolExecutor(max_workers=3)


class OrderSide(Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(Enum):
    LIMIT = "GTC"  # Good Till Cancelled
    FOK = "FOK"    # Fill Or Kill
    IOC = "IOC"    # Immediate Or Cancel


@dataclass
class OrderResult:
    """Result of an order placement."""
    success: bool
    order_id: Optional[str] = None
    filled_amount: float = 0.0
    avg_price: float = 0.0
    error: Optional[str] = None
    raw_response: Optional[Dict] = None


@dataclass
class Position:
    """A position in a market."""
    token_id: str
    size: float  # Number of shares
    avg_entry_price: float
    current_price: float
    unrealized_pnl: float


class PolymarketTrader:
    """
    Polymarket CLOB API trader using py_clob_client.

    Requires API credentials from Polymarket:
    - API Key
    - API Secret
    - API Passphrase
    - Wallet Private Key (for signing orders)
    - Proxy Wallet Address (funder for orders)
    """

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        api_passphrase: str,
        private_key: str,
        proxy_wallet: str,
        dry_run: bool = True,
    ):
        self.api_key = api_key
        self.api_secret = api_secret
        self.api_passphrase = api_passphrase
        self.private_key = private_key
        self.proxy_wallet = proxy_wallet
        self.dry_run = dry_run

        self._client: Optional[ClobClient] = None

        # Track orders
        self.pending_orders: List[Dict] = []
        self.filled_orders: List[Dict] = []

    def _get_client(self) -> ClobClient:
        """Get or create CLOB client."""
        if self._client is None:
            self._client = ClobClient(
                host="https://clob.polymarket.com",
                chain_id=137,
                key=self.private_key,
                creds=ApiCreds(
                    api_key=self.api_key,
                    api_secret=self.api_secret,
                    api_passphrase=self.api_passphrase,
                ),
                signature_type=2,  # GNOSIS_SAFE
                funder=self.proxy_wallet,
            )
        return self._client

    async def _run_sync(self, func, *args, **kwargs):
        """Run synchronous function in thread pool."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            _executor,
            lambda: func(*args, **kwargs)
        )

    async def close(self):
        """Cleanup resources."""
        self._client = None

    async def get_balance(self) -> float:
        """Get USDC balance."""
        if self.dry_run:
            logger.info("[DRY RUN] Getting balance: $10000.00")
            return 10000.0

        try:
            client = self._get_client()
            params = BalanceAllowanceParams(
                asset_type=AssetType.COLLATERAL,
                signature_type=2,
            )
            balance_data = await self._run_sync(client.get_balance_allowance, params)
            balance_raw = balance_data.get("balance", "0")
            allowance_raw = (
                balance_data.get("allowance")
                if isinstance(balance_data, dict)
                else None
            )
            if allowance_raw is None and isinstance(balance_data, dict):
                allowance_raw = balance_data.get("allowanceRemaining")

            try:
                balance = float(balance_raw) / 1e6  # Convert from USDC decimals
            except (TypeError, ValueError):
                balance = 0.0

            allowance = None
            if allowance_raw is not None:
                try:
                    allowance = float(allowance_raw) / 1e6
                except (TypeError, ValueError):
                    allowance = None

            if allowance is not None:
                available = min(balance, allowance)
                logger.info(
                    f"Balance: ${balance:.2f} | Allowance: ${allowance:.2f}"
                )
            else:
                available = balance
                logger.info(f"Balance: ${balance:.2f}")

            return available
        except Exception as e:
            logger.error(f"Error getting balance: {e}")
            return 0.0

    async def get_positions(self) -> List[Position]:
        """Get current positions from Polymarket data API."""
        if self.dry_run:
            logger.info("[DRY RUN] Getting positions: []")
            return []

        try:
            # Positions are fetched from the data API, not the CLOB API
            url = f"https://data-api.polymarket.com/positions?user={self.proxy_wallet}"
            async with httpx.AsyncClient() as http_client:
                response = await http_client.get(url, timeout=10.0)
                response.raise_for_status()
                positions_data = response.json()

            positions = []
            for p in positions_data:
                size = float(p.get("size", 0))
                if size <= 0:
                    continue
                positions.append(Position(
                    token_id=p.get("asset", p.get("asset_id", "")),
                    size=size,
                    avg_entry_price=float(p.get("avgPrice", p.get("avg_price", 0))),
                    current_price=float(p.get("curPrice", p.get("current_price", 0))),
                    unrealized_pnl=float(p.get("unrealizedPnl", p.get("unrealized_pnl", 0))),
                ))
            return positions
        except Exception as e:
            logger.error(f"Error getting positions: {e}")
            return []

    async def get_market_info(self, token_id: str) -> Optional[Dict]:
        """Get market information for a token."""
        try:
            client = self._get_client()
            book = await self._run_sync(client.get_order_book, token_id)
            return book
        except Exception as e:
            logger.error(f"Error getting market info: {e}")
            return None

    async def place_limit_order(
        self,
        token_id: str,
        side: OrderSide,
        price: float,
        size: float,
        order_type: OrderType = OrderType.LIMIT,
        neg_risk: bool = True,
    ) -> OrderResult:
        """
        Place a limit order.

        Args:
            token_id: The token to trade
            side: BUY or SELL
            price: Limit price (0.01 - 0.99)
            size: Number of shares
            order_type: GTC, FOK, or IOC
            neg_risk: Whether market uses neg_risk (most markets do)

        Returns:
            OrderResult with success status and details
        """
        # Validate price
        if price < 0.01 or price > 0.99:
            return OrderResult(
                success=False,
                error=f"Invalid price: {price}. Must be 0.01-0.99"
            )

        # Round to valid size
        size = round(size, 2)

        # Check minimum order size (Polymarket requires min 5 shares)
        if size < 5.0:
            return OrderResult(
                success=False,
                error=f"Order too small: {size:.2f} shares. Minimum is 5"
            )

        logger.info(
            f"{'[DRY RUN] ' if self.dry_run else ''}"
            f"Placing {side.value} order: {size:.2f} shares @ ${price:.3f}"
        )

        if self.dry_run:
            return OrderResult(
                success=True,
                order_id=f"dry_run_{int(time.time())}",
                filled_amount=size,
                avg_price=price,
            )

        try:
            client = self._get_client()

            # Map order type
            clob_order_type = {
                OrderType.LIMIT: ClobOrderType.GTC,
                OrderType.FOK: ClobOrderType.FOK,
                OrderType.IOC: ClobOrderType.GTC,  # IOC not directly supported
            }.get(order_type, ClobOrderType.GTC)

            # Create and post order
            signed_order = await self._run_sync(
                client.create_order,
                OrderArgs(
                    token_id=token_id,
                    price=price,
                    size=size,
                    side=side.value,
                )
            )

            result = await self._run_sync(
                client.post_order,
                signed_order,
                clob_order_type
            )

            if result.get("success"):
                order_id = result.get("orderID", "")
                logger.info(f"Order placed: {order_id}")
                return OrderResult(
                    success=True,
                    order_id=order_id,
                    filled_amount=size,
                    avg_price=price,
                    raw_response=result
                )
            else:
                error_msg = result.get("errorMsg", "Unknown error")
                logger.error(f"Order failed: {error_msg}")
                return OrderResult(
                    success=False,
                    error=error_msg,
                    raw_response=result
                )

        except Exception as e:
            logger.error(f"Order error: {e}")
            return OrderResult(
                success=False,
                error=str(e)
            )

    async def place_market_buy(
        self,
        token_id: str,
        amount_usd: float,
        max_price: float,
        neg_risk: bool = True,
    ) -> OrderResult:
        """
        Place a market buy order with price protection.

        Args:
            token_id: Token to buy
            amount_usd: USD amount to spend
            max_price: Maximum price willing to pay
            neg_risk: Whether market uses neg_risk
        """
        # Calculate shares
        shares = amount_usd / max_price
        shares = round(shares, 2)

        return await self.place_limit_order(
            token_id=token_id,
            side=OrderSide.BUY,
            price=max_price,
            size=shares,
            order_type=OrderType.FOK,
            neg_risk=neg_risk,
        )

    async def place_market_sell(
        self,
        token_id: str,
        shares: float,
        min_price: float,
        neg_risk: bool = True,
    ) -> OrderResult:
        """
        Place a market sell order with price protection.

        Args:
            token_id: Token to sell
            shares: Number of shares to sell
            min_price: Minimum price willing to accept
            neg_risk: Whether market uses neg_risk
        """
        return await self.place_limit_order(
            token_id=token_id,
            side=OrderSide.SELL,
            price=min_price,
            size=shares,
            order_type=OrderType.FOK,
            neg_risk=neg_risk,
        )

    async def cancel_order(self, order_id: str) -> bool:
        """Cancel a pending order."""
        if self.dry_run:
            logger.info(f"[DRY RUN] Cancelling order: {order_id}")
            return True

        try:
            client = self._get_client()
            result = await self._run_sync(client.cancel, order_id)

            canceled = result.get("canceled", [])
            if order_id in canceled:
                logger.info(f"Order cancelled: {order_id}")
                return True
            else:
                logger.error(f"Cancel failed: {result}")
                return False
        except Exception as e:
            logger.error(f"Cancel error: {e}")
            return False

    async def cancel_orders(self, order_ids: List[str]) -> int:
        """Cancel multiple pending orders."""
        if self.dry_run:
            logger.info(f"[DRY RUN] Cancelling {len(order_ids)} orders")
            return len(order_ids)

        if not order_ids:
            return 0

        try:
            client = self._get_client()
            result = await self._run_sync(client.cancel_orders, order_ids)
            canceled = result.get("canceled", [])
            logger.info(f"Cancelled {len(canceled)} orders")
            return len(canceled)
        except Exception as e:
            logger.error(f"Cancel orders error: {e}")
            return 0
    async def cancel_all_orders(self) -> int:
        """Cancel all pending orders."""
        if self.dry_run:
            logger.info("[DRY RUN] Cancelling all orders")
            return 0

        try:
            client = self._get_client()
            result = await self._run_sync(client.cancel_all)
            canceled = result.get("canceled", [])
            logger.info(f"Cancelled {len(canceled)} orders")
            return len(canceled)
        except Exception as e:
            logger.error(f"Cancel all error: {e}")
            return 0

    async def get_open_orders(self, token_id: Optional[str] = None) -> List[Dict]:
        """Get open orders."""
        if self.dry_run:
            return []

        try:
            client = self._get_client()
            if token_id:
                orders = await self._run_sync(
                    client.get_orders,
                    OpenOrderParams(asset_id=token_id)
                )
            else:
                orders = await self._run_sync(client.get_orders)
            return orders
        except Exception as e:
            logger.error(f"Error getting orders: {e}")
            return []

    async def get_order(self, order_id: str) -> Optional[Dict]:
        """Get order details by id."""
        if self.dry_run:
            return None

        try:
            client = self._get_client()
            return await self._run_sync(client.get_order, order_id)
        except Exception as e:
            logger.error(f"Error getting order {order_id}: {e}")
            return None

    async def get_trades(self, limit: int = 10) -> List[Dict]:
        """Get recent trades."""
        if self.dry_run:
            return []

        try:
            client = self._get_client()
            trades = await self._run_sync(client.get_trades)
            return trades[:limit]
        except Exception as e:
            logger.error(f"Error getting trades: {e}")
            return []


class DryRunTrader(PolymarketTrader):
    """
    Dry run trader that simulates trading without real orders.

    Tracks simulated positions and P&L.
    """

    def __init__(self):
        super().__init__(
            api_key="",
            api_secret="",
            api_passphrase="",
            private_key="",
            proxy_wallet="",
            dry_run=True
        )

        # Simulated state
        self.balance = 10000.0
        self.positions: Dict[str, Position] = {}
        self.order_history: List[Dict] = []

    async def get_balance(self) -> float:
        return self.balance

    async def get_positions(self) -> List[Position]:
        return list(self.positions.values())

    async def place_limit_order(
        self,
        token_id: str,
        side: OrderSide,
        price: float,
        size: float,
        order_type: OrderType = OrderType.LIMIT,
        neg_risk: bool = True,
    ) -> OrderResult:
        """Simulate order execution."""
        if side == OrderSide.BUY:
            cost = size * price

            if cost > self.balance:
                return OrderResult(
                    success=False,
                    error=f"Insufficient balance: ${self.balance:.2f} < ${cost:.2f}"
                )

            # Update balance
            self.balance -= cost

            # Update position
            if token_id in self.positions:
                pos = self.positions[token_id]
                total_shares = pos.size + size
                total_cost = (pos.size * pos.avg_entry_price) + cost
                pos.avg_entry_price = total_cost / total_shares
                pos.size = total_shares
            else:
                self.positions[token_id] = Position(
                    token_id=token_id,
                    size=size,
                    avg_entry_price=price,
                    current_price=price,
                    unrealized_pnl=0.0
                )

            logger.info(
                f"[SIM] BUY {size:.2f} shares @ ${price:.3f} = ${cost:.2f}"
            )

        else:  # SELL
            if token_id not in self.positions:
                return OrderResult(
                    success=False,
                    error="No position to sell"
                )

            pos = self.positions[token_id]
            if pos.size < size:
                return OrderResult(
                    success=False,
                    error=f"Insufficient shares: {pos.size:.2f} < {size:.2f}"
                )

            # Calculate P&L
            revenue = size * price
            cost_basis = size * pos.avg_entry_price
            pnl = revenue - cost_basis

            # Update balance
            self.balance += revenue

            # Update position
            pos.size -= size
            if pos.size <= 0.01:
                del self.positions[token_id]

            logger.info(
                f"[SIM] SELL {size:.2f} shares @ ${price:.3f} = ${revenue:.2f} (P&L: ${pnl:+.2f})"
            )

        # Record order
        order = {
            "id": f"sim_{int(time.time())}",
            "token_id": token_id,
            "side": side.value,
            "price": price,
            "size": size,
            "timestamp": datetime.now().isoformat(),
        }
        self.order_history.append(order)

        return OrderResult(
            success=True,
            order_id=order["id"],
            filled_amount=size,
            avg_price=price,
        )

    def get_summary(self) -> Dict:
        """Get trading summary."""
        total_value = self.balance
        for pos in self.positions.values():
            total_value += pos.size * pos.current_price

        return {
            "balance": self.balance,
            "positions": len(self.positions),
            "total_value": total_value,
            "total_orders": len(self.order_history),
            "pnl": total_value - 10000.0,
        }
