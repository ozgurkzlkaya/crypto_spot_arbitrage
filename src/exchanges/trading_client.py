from typing import Protocol, Dict
from src.models.trading import OrderRequest, OrderResult, OrderStatus


class TradingClient(Protocol):
    async def place_limit(self, req: OrderRequest) -> OrderResult:
        ...

    async def cancel(self, order_id: str, symbol: str) -> bool:
        ...

    async def get_status(self, order_id: str, symbol: str) -> OrderStatus:
        ...

    async def get_balance(self, asset: str) -> float:
        ...

    async def get_rules(self, symbol: str) -> Dict:
        ...

    async def get_book_top(self, symbol: str) -> Dict:
        ...

    async def get_book_levels(self, symbol: str, depth: int = 5) -> Dict:
        ...
