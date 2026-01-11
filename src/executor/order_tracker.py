import asyncio
import time
from src.exchanges.trading_client import TradingClient
from src.models.trading import OrderStatus
from src.models.trading import STATUS_FILLED, STATUS_PARTIALLY_FILLED, STATUS_EXPIRED


async def wait_fill(client: TradingClient, order_id: str, symbol: str, timeout_s: int) -> OrderStatus:
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        status = await client.get_status(order_id, symbol)
        last = status
        if status.status == STATUS_FILLED:
            return status
        if status.status == STATUS_PARTIALLY_FILLED:
            return status
        if status.filled_qty > 0 and status.remaining_qty > 0:
            return OrderStatus(
                order_id=status.order_id,
                status=STATUS_PARTIALLY_FILLED,
                filled_qty=status.filled_qty,
                remaining_qty=status.remaining_qty,
                avg_price=status.avg_price,
                raw=status.raw,
            )
        await asyncio.sleep(0.7)
    if last:
        await client.cancel(order_id, symbol)
        return last
    return OrderStatus(order_id=order_id, status=STATUS_EXPIRED, filled_qty=0.0, remaining_qty=0.0, avg_price=0.0, raw={})
