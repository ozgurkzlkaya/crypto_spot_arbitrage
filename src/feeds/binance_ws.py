import asyncio
import json
import logging
import time
from typing import AsyncIterator, Dict, List

logger = logging.getLogger("src.feeds.binance_ws")

BINANCE_WS_URL = "wss://stream.binance.com:9443/stream?streams="

from src.utils.symbols import normalize_symbol, base_from_symbol


async def stream_orderbooks(bases: List[str]) -> AsyncIterator[Dict]:
    import websockets

    symbols = [f"{b}USDT".lower() for b in bases]
    streams = "/".join(f"{s}@bookTicker" for s in symbols)
    url = BINANCE_WS_URL + streams
    if not url.startswith("wss://"):
        raise ValueError(f"Binance WS URL must be wss://, got: {url}")
    backoff = 1.0
    yield_count = 0
    last_yield_log = time.time()
    last_yield_detail_log = time.time()
    last_rx_log = time.time()
    skip_counts = {"missing_symbol": 0, "bid<=0": 0, "ask<=0": 0, "schema": 0}

    while True:
        try:
            logger.debug("Binance WS URL = %s", url)
            try:
                ws_cm = websockets.connect(url, ping_interval=20, ping_timeout=10, proxy=None)
            except TypeError:
                ws_cm = websockets.connect(url, ping_interval=20, ping_timeout=10)
            async with ws_cm as ws:
                logger.info("Binance WS connected (%d symbols)", len(symbols))
                backoff = 1.0
                while True:
                    try:
                        raw = await ws.recv()
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        logger.warning("Binance WS recv failed: %s", e)
                        break

                    try:
                        payload = json.loads(raw)
                        now = time.time()
                        if now - last_rx_log >= 2.0:
                            logger.debug(
                                "RX binance keys=%s topic=%s skips=%s",
                                list(payload.keys()),
                                payload.get("stream"),
                                skip_counts,
                            )
                            skip_counts = {k: 0 for k in skip_counts}
                            last_rx_log = now
                        data = payload.get("data") or payload
                        symbol = data.get("s")
                        bid = float(data.get("b", 0.0))
                        ask = float(data.get("a", 0.0))
                        bid_qty = float(data.get("B", 0.0))
                        ask_qty = float(data.get("A", 0.0))
                        ts = data.get("E") or data.get("u") or 0
                        if not symbol:
                            skip_counts["missing_symbol"] += 1
                            continue
                        if bid <= 0:
                            skip_counts["bid<=0"] += 1
                            continue
                        if ask <= 0:
                            skip_counts["ask<=0"] += 1
                            continue
                        symbol = normalize_symbol(symbol)
                        base = base_from_symbol(symbol)
                        if bid_qty <= 0:
                            bid_qty = 999999.0
                        if ask_qty <= 0:
                            ask_qty = 999999.0
                        yield_count += 1
                        now = time.time()
                        if now - last_yield_log >= 5.0:
                            logger.debug("Binance yields in last 5s: %d", yield_count)
                            yield_count = 0
                            last_yield_log = now
                        if now - last_yield_detail_log >= 2.0:
                            logger.debug("YIELD binance %s bid=%s ask=%s", symbol, bid, ask)
                            last_yield_detail_log = now
                        yield {
                            "exchange": "binance",
                            "symbol": symbol,
                            "base": base,
                            "bids": [(bid, bid_qty)],
                            "asks": [(ask, ask_qty)],
                            "ts": float(ts) / 1000.0 if ts > 1e12 else float(ts),
                        }
                    except Exception:
                        skip_counts["schema"] += 1
                        logger.debug("Binance WS parse failed", exc_info=True)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("Binance WS connection failed: %s", e)

        await asyncio.sleep(backoff)
        backoff = min(30.0, backoff * 1.5)
