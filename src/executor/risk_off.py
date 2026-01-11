import asyncio
import time
from src.exchanges.trading_client import TradingClient
from src.executor.config import ExecutorConfig
from src.models.trading import OrderRequest
from src.executor.order_tracker import wait_fill


async def risk_off_close(client: TradingClient, symbol: str, side: str, qty: float, cfg: ExecutorConfig) -> bool:
    if qty <= 0:
        return False
    start = time.time()
    max_wait = 30
    pad = 0.002
    while time.time() - start < max_wait:
        book = await client.get_book_top(symbol)
        bid = book.get("bid", 0.0)
        ask = book.get("ask", 0.0)
        if bid <= 0 or ask <= 0:
            await asyncio.sleep(1.0)
            continue
        price = bid * (1.0 - pad) if side == "sell" else ask * (1.0 + pad)
        req = OrderRequest(
            exchange="",
            symbol=symbol,
            side=side,
            qty=qty,
            price=price,
            tif="GTC",
            client_id="risk_off",
        )
        result = await client.place_limit(req)
        status = await wait_fill(client, result.order_id, symbol, timeout_s=10)
        if status.status == "FILLED":
            return True
        await client.cancel(result.order_id, symbol)
        pad *= 1.5
        await asyncio.sleep(1.0)
    return False
