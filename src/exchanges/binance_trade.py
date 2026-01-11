import logging
import time
from typing import Dict
from src.exchanges.trading_client import TradingClient
from src.models.trading import OrderRequest, OrderResult, OrderStatus

logger = logging.getLogger(__name__)


class BinanceTradeClient(TradingClient):
    async def place_limit(self, req: OrderRequest) -> OrderResult:
        logger.warning("[BinanceTrade] place_limit stub called")
        return OrderResult(order_id="stub", status="REJECTED", filled_qty=0.0, avg_price=0.0, raw={})

    async def cancel(self, order_id: str, symbol: str) -> bool:
        logger.warning("[BinanceTrade] cancel stub called")
        return False

    async def get_status(self, order_id: str, symbol: str) -> OrderStatus:
        logger.warning("[BinanceTrade] get_status stub called")
        return OrderStatus(order_id=order_id, status="REJECTED", filled_qty=0.0, remaining_qty=0.0, avg_price=0.0, raw={})

    async def get_balance(self, asset: str) -> float:
        logger.warning("[BinanceTrade] get_balance stub called")
        return 0.0

    async def get_rules(self, symbol: str) -> Dict:
        logger.warning("[BinanceTrade] get_rules stub called")
        return {"min_notional": 0.0, "step": 0.000001, "tick": 0.000001}

    async def get_book_top(self, symbol: str) -> Dict:
        logger.warning("[BinanceTrade] get_book_top stub called")
        return {"bid": 0.0, "bid_qty": 0.0, "ask": 0.0, "ask_qty": 0.0, "ts": time.time()}

    async def get_book_levels(self, symbol: str, depth: int = 5) -> Dict:
        logger.warning("[BinanceTrade] get_book_levels stub called")
        return {"bids": [], "asks": [], "ts": time.time()}
