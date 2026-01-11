import logging
import time
from typing import Dict, Any, Optional
from uuid import uuid4

from src.exchanges.trading_client import TradingClient
from src.models.trading import OrderRequest, OrderResult, OrderStatus
from src.models.trading import STATUS_NEW, STATUS_FILLED, STATUS_CANCELED, STATUS_PARTIALLY_FILLED

logger = logging.getLogger(__name__)


class FakeTradeClient(TradingClient):
    def __init__(
        self,
        balances: Optional[Dict[str, float]] = None,
        books: Optional[Dict[str, Dict[str, float]]] = None,
        partial_fill_mode: bool = False,
    ):
        self.balances = balances or {}
        self.books = books or {}
        self.orders: Dict[str, Dict[str, Any]] = {}
        self.partial_fill_mode = partial_fill_mode
        self._partial_seen: Dict[str, bool] = {}

    def seed_book(self, symbol: str, bid: float, ask: float, bid_qty: float = 1.0, ask_qty: float = 1.0) -> None:
        self.books[symbol] = {
            "bid": bid,
            "ask": ask,
            "bid_qty": bid_qty,
            "ask_qty": ask_qty,
            "ts": time.time(),
        }

    async def place_limit(self, req: OrderRequest) -> OrderResult:
        book = self.books.get(req.symbol, {})
        bid = float(book.get("bid", 0.0))
        ask = float(book.get("ask", 0.0))
        filled_qty = 0.0
        avg_price = 0.0
        status = STATUS_NEW

        order_key = f"{req.symbol}:{req.side.lower()}"
        should_partial = self.partial_fill_mode and not self._partial_seen.get(order_key, False)

        if req.side.lower() == "buy" and ask > 0 and req.price >= ask:
            if should_partial:
                filled_qty = req.qty * 0.5
                avg_price = ask
                status = STATUS_PARTIALLY_FILLED
                self._partial_seen[order_key] = True
            else:
                filled_qty = req.qty
                avg_price = ask
                status = STATUS_FILLED
            self._apply_fill(req.symbol, "buy", filled_qty, avg_price)
        elif req.side.lower() == "sell" and bid > 0 and req.price <= bid:
            if should_partial:
                filled_qty = req.qty * 0.5
                avg_price = bid
                status = STATUS_PARTIALLY_FILLED
                self._partial_seen[order_key] = True
            else:
                filled_qty = req.qty
                avg_price = bid
                status = STATUS_FILLED
            self._apply_fill(req.symbol, "sell", filled_qty, avg_price)

        order_id = uuid4().hex
        remaining = max(0.0, req.qty - filled_qty)
        self.orders[order_id] = {
            "symbol": req.symbol,
            "status": status,
            "filled_qty": filled_qty,
            "remaining_qty": remaining,
            "avg_price": avg_price,
        }
        return OrderResult(order_id=order_id, status=status, filled_qty=filled_qty, avg_price=avg_price, raw={})

    async def cancel(self, order_id: str, symbol: str) -> bool:
        order = self.orders.get(order_id)
        if not order:
            return False
        order["status"] = STATUS_CANCELED
        return True

    async def get_status(self, order_id: str, symbol: str) -> OrderStatus:
        order = self.orders.get(order_id)
        if not order:
            return OrderStatus(order_id=order_id, status=STATUS_CANCELED, filled_qty=0.0, remaining_qty=0.0, avg_price=0.0, raw={})
        return OrderStatus(
            order_id=order_id,
            status=order["status"],
            filled_qty=order["filled_qty"],
            remaining_qty=order["remaining_qty"],
            avg_price=order["avg_price"],
            raw={},
        )

    async def get_balance(self, asset: str) -> float:
        return float(self.balances.get(asset, 0.0))

    async def get_rules(self, symbol: str) -> Dict:
        return {"min_notional": 5.0, "step": 0.0001, "tick": 0.0001}

    async def get_book_top(self, symbol: str) -> Dict:
        book = self.books.get(symbol, {})
        return {
            "bid": float(book.get("bid", 0.0)),
            "bid_qty": float(book.get("bid_qty", 0.0)),
            "ask": float(book.get("ask", 0.0)),
            "ask_qty": float(book.get("ask_qty", 0.0)),
            "ts": float(book.get("ts", time.time())),
        }

    async def get_book_levels(self, symbol: str, depth: int = 5) -> Dict:
        book = self.books.get(symbol, {})
        bid = float(book.get("bid", 0.0))
        ask = float(book.get("ask", 0.0))
        bid_qty = float(book.get("bid_qty", 0.0))
        ask_qty = float(book.get("ask_qty", 0.0))
        bids = [(bid, bid_qty)] if bid > 0 else []
        asks = [(ask, ask_qty)] if ask > 0 else []
        return {"bids": bids, "asks": asks, "ts": time.time()}

    def _apply_fill(self, symbol: str, side: str, qty: float, price: float) -> None:
        base = _base_from_symbol(symbol)
        if side == "buy":
            self.balances["USDT"] = float(self.balances.get("USDT", 0.0)) - (qty * price)
            self.balances[base] = float(self.balances.get(base, 0.0)) + qty
        else:
            self.balances[base] = float(self.balances.get(base, 0.0)) - qty
            self.balances["USDT"] = float(self.balances.get("USDT", 0.0)) + (qty * price)


def _base_from_symbol(symbol: str) -> str:
    if symbol.endswith("USDT"):
        return symbol[:-4]
    if symbol.endswith("-USDT"):
        return symbol[:-5]
    return symbol
