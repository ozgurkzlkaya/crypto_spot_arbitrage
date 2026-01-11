import asyncio
import logging
import time
from typing import Dict, List

import aiohttp

from app.core.normalize import exchange_symbol
from app.core.types import GrossOpportunity

logger = logging.getLogger("app.core.scanner")

async def compute_gross_opportunities(
    connectors: Dict[str, object],
    filtered: Dict[str, Dict[str, Dict[str, str]]],
    common: List[str],
    scanning_cfg: Dict[str, object],
    volumes: Dict[str, Dict[str, float]],
    cfg: Dict[str, object],
) -> List[GrossOpportunity]:
    sem = asyncio.Semaphore(int(scanning_cfg.get("concurrency", 10)))
    stale_ms = int(scanning_cfg.get("stale_price_max_ms", 1500))
    presets = cfg.get("presets", {})
    active = cfg.get("active_preset") or presets.get("active_preset", "")
    _ = (
        cfg.get("risk", {}).get("min_gross_spread_pct")
        or scanning_cfg.get("min_gross_spread_pct")
        or presets.get(active, {}).get("min_gross_spread_pct")
        or 0.0
    )

    async def _fetch_one(pair: str):
        try:
            base, quote = pair.split("/")
            results = {}

            async def _fetch_ex(name, conn):
                symbol = exchange_symbol(name, base, quote)
                try:
                    async with sem:
                        book = await conn.fetch_book_top(symbol)
                    ts = time.time()
                    results[name] = {
                        "bid": float(book.get("bid", 0.0)),
                        "ask": float(book.get("ask", 0.0)),
                        "bid_qty": float(book.get("bid_qty", 0.0)),
                        "ask_qty": float(book.get("ask_qty", 0.0)),
                        "ts": ts,
                    }
                except (aiohttp.ClientError, asyncio.TimeoutError, aiohttp.ContentTypeError, RuntimeError) as e:
                    if logger.isEnabledFor(logging.DEBUG):
                        logger.debug("fetch_book_top failed %s %s: %s", name, symbol, e)
                    results[name] = None
                except asyncio.CancelledError:
                    results[name] = None
                except Exception as e:
                    if logger.isEnabledFor(logging.DEBUG):
                        logger.debug("fetch_book_top error %s %s: %s", name, symbol, e)
                    results[name] = None

            res = await asyncio.gather(
                _fetch_ex("binance", connectors["binance"]),
                _fetch_ex("bybit", connectors["bybit"]),
                _fetch_ex("kucoin", connectors["kucoin"]),
                return_exceptions=True,
            )
            for item in res:
                if isinstance(item, Exception) and logger.isEnabledFor(logging.DEBUG):
                    logger.debug("fetch_one exception: %s", item)

            if any(r is None for r in results.values()):
                return None
            # skip invalid
            for ex, r in results.items():
                if r["bid"] <= 0 or r["ask"] <= 0 or r["ask"] <= r["bid"]:
                    return None
            # staleness
            now = time.time()
            ages = {ex: int((now - r["ts"]) * 1000) for ex, r in results.items()}
            if any(age > stale_ms for age in ages.values()):
                return None

            buy_ex = min(results.items(), key=lambda x: x[1]["ask"])[0]
            sell_ex = max(results.items(), key=lambda x: x[1]["bid"])[0]
            if buy_ex == sell_ex:
                return None
            buy_ask = results[buy_ex]["ask"]
            sell_bid = results[sell_ex]["bid"]
            buy_bid = results[buy_ex]["bid"]
            sell_ask = results[sell_ex]["ask"]
            if buy_ask <= 0 or sell_bid <= 0 or sell_bid <= buy_ask:
                return None
            gross_pct = ((sell_bid - buy_ask) / buy_ask) * 100.0
            if gross_pct <= 0:
                return None
            buy_vol = float(volumes.get(buy_ex, {}).get(exchange_symbol(buy_ex, base, quote), 0.0))
            sell_vol = float(volumes.get(sell_ex, {}).get(exchange_symbol(sell_ex, base, quote), 0.0))
            return GrossOpportunity(
                base=base,
                quote=quote,
                symbol=pair.replace("/", ""),
                buy_exchange=buy_ex,
                sell_exchange=sell_ex,
                buy_bid=buy_bid,
                buy_ask=buy_ask,
                sell_bid=sell_bid,
                sell_ask=sell_ask,
                gross_spread_pct=gross_pct,
                buy_age_ms=ages[buy_ex],
                sell_age_ms=ages[sell_ex],
                buy_volume_usdt=buy_vol,
                sell_volume_usdt=sell_vol,
            )
        except (aiohttp.ClientError, asyncio.TimeoutError, aiohttp.ContentTypeError, RuntimeError) as e:
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug("fetch_one failed %s: %s", pair, e)
            return None
        except asyncio.CancelledError:
            return None
        except Exception as e:
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug("fetch_one error %s: %s", pair, e)
            return None

    tasks = [_fetch_one(pair) for pair in common]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    out = []
    for res in results:
        if isinstance(res, GrossOpportunity):
            out.append(res)
    return out
