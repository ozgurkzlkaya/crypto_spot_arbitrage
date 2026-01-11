import asyncio
import json
import logging
import time
from typing import AsyncIterator, Dict, List

logger = logging.getLogger("src.feeds.kucoin_ws")

from src.utils.symbols import normalize_symbol, base_from_symbol


async def _fetch_token() -> Dict:
    import aiohttp

    url = "https://api.kucoin.com/api/v1/bullet-public"
    async with aiohttp.ClientSession(trust_env=False) as session:
        async with session.post(url, ssl=True) as resp:
            data = await resp.json()
            return data.get("data", {})


async def stream_orderbooks(bases: List[str]) -> AsyncIterator[Dict]:
    import websockets
    from uuid import uuid4

    symbols = [f"{b}-USDT" for b in bases]
    backoff = 1.0
    yield_count = 0
    last_yield_log = time.time()
    last_yield_detail_log = time.time()
    last_rx_log = time.time()
    skip_counts = {"missing_symbol": 0, "bid<=0": 0, "ask<=0": 0, "schema": 0}
    logged_full = False

    while True:
        try:
            data = await _fetch_token()
            token = data.get("token")
            servers = data.get("instanceServers") or []
            endpoint = servers[0].get("endpoint") if servers else "wss://ws-api.kucoin.com"
            ping_interval_ms = servers[0].get("pingInterval", 18000) if servers else 18000
            if not token:
                raise RuntimeError("KuCoin token missing")

            ws_url = f"{endpoint}?token={token}&connectId={uuid4().hex}"
            if not ws_url.startswith("wss://"):
                raise ValueError(f"KuCoin WS URL must be wss://, got: {ws_url}")
            logger.debug("KuCoin WS URL = %s", ws_url)
            try:
                ws_cm = websockets.connect(ws_url, ping_interval=None, proxy=None)
            except TypeError:
                ws_cm = websockets.connect(ws_url, ping_interval=None)
            async with ws_cm as ws:
                logger.info("KuCoin WS connected (%d symbols)", len(symbols))
                backoff = 1.0

                async def _ping_loop():
                    interval = (ping_interval_ms / 1000.0) * 0.8
                    while True:
                        await asyncio.sleep(interval)
                        try:
                            await ws.send(json.dumps({"id": uuid4().hex, "type": "ping"}))
                        except Exception:
                            break

                ping_task = asyncio.create_task(_ping_loop())

                for sym in symbols:
                    msg = {
                        "id": uuid4().hex,
                        "type": "subscribe",
                        "topic": f"/market/ticker:{sym}",
                        "response": False,
                    }
                    await ws.send(json.dumps(msg))

                try:
                    while True:
                        try:
                            raw = await ws.recv()
                        except asyncio.CancelledError:
                            raise
                        except Exception as e:
                            logger.warning("KuCoin WS recv failed: %s", e)
                            break

                        payload = None
                        try:
                            payload = json.loads(raw)
                            now = time.time()
                            if not logged_full and logger.isEnabledFor(logging.DEBUG):
                                logger.debug("KuCoin full payload: %s", str(payload)[:3000])
                                logged_full = True
                            if now - last_rx_log >= 2.0:
                                logger.debug(
                                    "RX kucoin keys=%s topic=%s skips=%s",
                                    list(payload.keys()),
                                    payload.get("topic"),
                                    skip_counts,
                                )
                                skip_counts = {k: 0 for k in skip_counts}
                                last_rx_log = now
                            p_type = payload.get("type")
                            if p_type == "ping":
                                await ws.send(json.dumps({"id": payload.get("id"), "type": "pong"}))
                                continue
                            if p_type == "ack":
                                logger.info("KuCoin subscribe ack: %s", payload.get("topic"))
                                continue
                            if p_type == "error":
                                logger.warning("KuCoin subscribe error: %s", payload.get("topic"))
                                continue
                            if p_type != "message":
                                continue
                            data = payload.get("data") or {}
                            symbol = data.get("symbol")
                            if not symbol:
                                topic = payload.get("topic") or ""
                                if ":" in topic:
                                    symbol = topic.split(":", 1)[1]
                            bid = float(data.get("bestBid", data.get("bid", 0.0)) or 0.0)
                            ask = float(data.get("bestAsk", data.get("ask", 0.0)) or 0.0)
                            ts = data.get("time") or 0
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
                            yield_count += 1
                            now = time.time()
                            if now - last_yield_log >= 5.0:
                                logger.debug("KuCoin yields in last 5s: %d", yield_count)
                                yield_count = 0
                                last_yield_log = now
                            if now - last_yield_detail_log >= 2.0:
                                logger.debug("YIELD kucoin %s bid=%s ask=%s", symbol, bid, ask)
                                last_yield_detail_log = now
                            yield {
                                "exchange": "kucoin",
                                "symbol": symbol,
                                "base": base,
                                "bids": [(bid, 999999.0)],
                                "asks": [(ask, 999999.0)],
                                "ts": float(ts) / 1000.0 if ts > 1e12 else float(ts),
                            }
                        except Exception:
                            skip_counts["schema"] += 1
                            logger.debug("KuCoin WS parse failed", exc_info=True)
                finally:
                    if not ping_task.done():
                        ping_task.cancel()
                        try:
                            await ping_task
                        except Exception:
                            pass
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("KuCoin WS connection failed: %s", e)

        await asyncio.sleep(backoff)
        backoff = min(30.0, backoff * 1.5)
