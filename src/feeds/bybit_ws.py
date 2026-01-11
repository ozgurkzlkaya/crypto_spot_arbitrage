import asyncio
import json
import logging
import time
from typing import AsyncIterator, Dict, List

logger = logging.getLogger("src.feeds.bybit_ws")

BYBIT_WS_URL = "wss://stream.bybit.com/v5/public/spot"

from src.utils.symbols import normalize_symbol, base_from_symbol


async def stream_orderbooks(bases: List[str]) -> AsyncIterator[Dict]:
    import websockets

    symbols = [f"{b}USDT" for b in bases]
    args = []
    for s in symbols:
        s = normalize_symbol(s)
        args.append(f"tickers.{s}")
        args.append(f"orderbook.1.{s}")
    if not BYBIT_WS_URL.startswith("wss://"):
        raise ValueError(f"Bybit WS URL must be wss://, got: {BYBIT_WS_URL}")
    backoff = 1.0
    yield_count = 0
    last_yield_log = time.time()
    last_yield_detail_log = time.time()
    last_rx_log = time.time()
    skip_counts = {"missing_symbol": 0, "bid<=0": 0, "ask<=0": 0, "schema": 0}
    logged_full = False
    last_bad_log = time.time()
    last_samples = []
    connect_ts = time.time()
    logged_startup = False

    while True:
        try:
            logger.debug("Bybit WS URL = %s", BYBIT_WS_URL)
            try:
                ws_cm = websockets.connect(BYBIT_WS_URL, ping_interval=20, ping_timeout=10, proxy=None)
            except TypeError:
                ws_cm = websockets.connect(BYBIT_WS_URL, ping_interval=20, ping_timeout=10)
            async with ws_cm as ws:
                logger.info("Bybit WS connected (%d symbols)", len(symbols))
                backoff = 1.0

                sub_msg = {"op": "subscribe", "args": args}
                await ws.send(json.dumps(sub_msg))

                while True:
                    try:
                        raw = await ws.recv()
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        logger.warning("Bybit WS recv failed: %s", e)
                        break

                    payload = None
                    try:
                        payload = json.loads(raw)
                        now = time.time()
                        if not logged_full and logger.isEnabledFor(logging.DEBUG):
                            logger.debug("Bybit full payload: %s", str(payload)[:3000])
                            logged_full = True
                        if now - last_rx_log >= 2.0:
                            logger.debug(
                                "RX bybit keys=%s topic=%s skips=%s",
                                list(payload.keys()),
                                payload.get("topic"),
                                skip_counts,
                            )
                            skip_counts = {k: 0 for k in skip_counts}
                            last_rx_log = now
                        data = payload.get("data")
                        items = []
                        if isinstance(data, list):
                            items = data[:1]
                        elif isinstance(data, dict):
                            items = [data]
                        else:
                            skip_counts["schema"] += 1
                            continue

                        topic = payload.get("topic", "")
                        topic_symbol = ""
                        if "tickers." in topic:
                            topic_symbol = topic.split("tickers.")[-1]
                        elif "orderbook.1." in topic:
                            topic_symbol = topic.split("orderbook.1.")[-1]
                        ts = payload.get("ts") or 0

                        def _f(x) -> float:
                            try:
                                return float(x)
                            except Exception:
                                return 0.0

                        def _should_log_bad(now: float, every: float = 5.0) -> bool:
                            nonlocal last_bad_log
                            if now - last_bad_log >= every:
                                last_bad_log = now
                                return True
                            return False

                        for item in items:
                            if not isinstance(item, dict):
                                skip_counts["schema"] += 1
                                continue
                            symbol = item.get("symbol") or topic_symbol
                            bid = 0.0
                            ask = 0.0
                            if topic.startswith("orderbook.1."):
                                bids = item.get("b") or []
                                asks = item.get("a") or []
                                bid = _f(bids[0][0]) if bids and len(bids[0]) >= 1 else 0.0
                                ask = _f(asks[0][0]) if asks and len(asks[0]) >= 1 else 0.0
                            elif topic.startswith("tickers."):
                                bid = _f(item.get("bestBidPrice") or item.get("bid1Price") or item.get("bidPrice") or item.get("bp"))
                                ask = _f(item.get("bestAskPrice") or item.get("ask1Price") or item.get("askPrice") or item.get("ap"))
                            if not symbol:
                                skip_counts["missing_symbol"] += 1
                                continue
                            if bid <= 0:
                                skip_counts["bid<=0"] += 1
                                if _should_log_bad(time.time(), 5.0):
                                    logger.debug("Bybit missing bid topic=%s keys=%s data=%s", topic, list(item.keys()), item)
                                continue
                            if ask <= 0:
                                skip_counts["ask<=0"] += 1
                                if _should_log_bad(time.time(), 5.0):
                                    logger.debug("Bybit missing ask topic=%s keys=%s data=%s", topic, list(item.keys()), item)
                                continue
                            symbol = normalize_symbol(symbol)
                            base = base_from_symbol(symbol)
                            yield_count += 1
                            now = time.time()
                            if now - last_yield_log >= 5.0:
                                logger.debug("Bybit yields in last 5s: %d", yield_count)
                                yield_count = 0
                                last_yield_log = now
                            if now - last_yield_detail_log >= 2.0:
                                logger.debug("YIELD bybit %s bid=%s ask=%s", symbol, bid, ask)
                                last_yield_detail_log = now
                            last_samples.append(("parsed", list(item.keys())))
                            if len(last_samples) > 5:
                                last_samples = last_samples[-5:]
                            if not logged_startup and now - connect_ts >= 15.0:
                                logger.debug("Bybit startup samples: %s", last_samples)
                                logged_startup = True
                            yield {
                                "exchange": "bybit",
                                "symbol": symbol,
                                "base": base,
                                "bids": [(bid, 999999.0)],
                                "asks": [(ask, 999999.0)],
                                "ts": float(ts) / 1000.0 if ts > 1e12 else float(ts),
                            }
                    except Exception:
                        skip_counts["schema"] += 1
                        last_samples.append(("unparsed", list(payload.keys()) if isinstance(payload, dict) else []))
                        if len(last_samples) > 5:
                            last_samples = last_samples[-5:]
                        logger.debug("Bybit WS parse failed", exc_info=True)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("Bybit WS connection failed: %s", e)

        await asyncio.sleep(backoff)
        backoff = min(30.0, backoff * 1.5)
