"""Continuous scanner loop integrating connectors into arbitrage pipeline.

Fetches USDT pairs from Binance, Bybit, KuCoin, computes 3-exchange intersection,
collects tickers & orderbooks for common symbols, and calls process_scan_result.

Features:
- Per-exchange concurrency limits (Semaphore, default 3)
- Rate-limit protection (120-200ms delay per request)
- Exponential backoff for 429 responses (500ms → 1s → 2s max)
- Loop resilient to individual exchange throttles
"""
import asyncio
import random
import logging
from decimal import Decimal
from typing import Dict, List

from src.config.loader import load_config

from src.connectors.binance import BinanceConnector
from src.connectors.bybit import BybitConnector
from src.connectors.kucoin import KuCoinConnector

from src.core.filter import compute_common_coins
from src.core.pipeline import process_scan_result
from src.core.rate_limiter import RateLimiter
from src.core.orderbook_stream import (
    OrderbookStreamManager,
    create_binance_stream,
    create_bybit_stream,
    create_kucoin_stream
)

logger = logging.getLogger(__name__)


async def fetch_exchange_symbols(connector, name: str, rate_limiter: RateLimiter) -> List[str]:
    """Fetch trading symbols from exchange with rate limiting."""
    try:
        syms = await rate_limiter.rate_limited_call(name, connector.get_symbols)
        logger.debug(f"{name} symbols fetched: {len(syms or [])}")
        return syms or []
    except Exception as e:
        logger.error(f"Error fetching symbols from {name}: {e}")
        return []


async def fetch_ticker_and_orderbook(connector, symbol: str, name: str, rate_limiter: RateLimiter) -> Dict:
    """Fetch ticker and orderbook for a symbol with rate limiting.

    Returns a dict with ticker fields and orderbook under 'orderbook' key when available.
    """
    out = {}

    # fetch ticker with rate limiting
    try:
        ticker = await rate_limiter.rate_limited_call(name, connector.get_ticker, symbol)
        if ticker:
            out.update(ticker)
            logger.debug(f"{name}:{symbol} ticker fetched")
    except Exception as e:
        logger.debug(f"Ticker fetch error {name}:{symbol} -> {e}")

    # fetch orderbook with rate limiting
    try:
        ob = await rate_limiter.rate_limited_call(name, connector.get_order_book, symbol, 20)
        if ob and 'bids' in ob and 'asks' in ob:
            out['orderbook'] = ob
            logger.debug(f"{name}:{symbol} orderbook fetched")
    except Exception as e:
        logger.debug(f"Orderbook fetch error {name}:{symbol} -> {e}")

    return out


async def scan_loop():
    cfg = load_config()

    # instantiate connectors (API keys optional for public endpoints)
    binance = BinanceConnector(api_key="", api_secret="")
    bybit = BybitConnector(api_key="", api_secret="", testnet=False)
    kucoin = KuCoinConnector(api_key="", api_secret="", passphrase="")

    # keep connectors in a mapping
    conns = {
        'binance': binance,
        'bybit': bybit,
        'kucoin': kucoin
    }

    # initialize rate limiter with per-exchange concurrency control
    rate_limiter = RateLimiter(
        exchanges=list(conns.keys()),
        concurrent_limit=3,  # default: 3 concurrent requests per exchange
        min_delay_ms=120.0,   # minimum 120ms between requests
        max_delay_ms=200.0    # maximum 200ms between requests
    )

    # initialize WebSocket orderbook streaming
    stream_manager = OrderbookStreamManager()
    create_binance_stream(stream_manager)
    create_bybit_stream(stream_manager)
    create_kucoin_stream(stream_manager)

    # If TEST_MODE enabled in config, run lightweight WS test and exit
    if cfg.get('TEST_MODE'):
        test_secs = int(cfg.get('TEST_DURATION_SECONDS', 15))
        # run test against BTC/ETH/SOL and exit
        await stream_manager.start_test_stream(['BTCUSDT', 'ETHUSDT', 'SOLUSDT'], test_duration_seconds=test_secs)
        logger.info("Exiting due to TEST_MODE")
        return

    # callback to trigger pipeline on orderbook updates
    async def on_orderbook_update(symbol: str, exchange: str):
        """Callback triggered on each orderbook update from WebSocket."""
        logger.debug(f"Orderbook updated: {symbol} on {exchange}")

    stream_manager.set_update_callbacks(on_orderbook_update)

    # main loop
    sleep_min = cfg['SLEEP_MIN_SECONDS']
    sleep_max = cfg['SLEEP_MAX_SECONDS']

    logger.info(f"Starting continuous scan loop (sleep: {sleep_min}-{sleep_max}s)")

    # start WebSocket streams in background task
    stream_task = asyncio.create_task(
        stream_manager.subscribe_all([f"{b}USDT" for b in compute_common_coins({})])
    )

    while True:
        try:
            # 1) fetch symbol lists in parallel with rate limiting
            tasks = [
                fetch_exchange_symbols(binance, 'binance', rate_limiter),
                fetch_exchange_symbols(bybit, 'bybit', rate_limiter),
                fetch_exchange_symbols(kucoin, 'kucoin', rate_limiter)
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            exchange_pairs = {
                'binance': results[0] if not isinstance(results[0], Exception) else [],
                'bybit': results[1] if not isinstance(results[1], Exception) else [],
                'kucoin': results[2] if not isinstance(results[2], Exception) else [],
            }

            # log which exchanges succeeded
            success_count = sum(1 for r in results if not isinstance(r, Exception) and r)
            logger.info(f"Symbol fetch: {success_count}/3 exchanges succeeded")

            # 2) compute real intersection of base assets across three exchanges
            common_bases = compute_common_coins(exchange_pairs)
            logger.info(f"Common bases (3-exchange intersection): {len(common_bases)} symbols")

            # Build list of pair symbols to query (BASEUSDT)
            symbols = [f"{b}USDT" for b in common_bases]

            # Subscribe to WebSocket streams with latest symbol list (async, non-blocking)
            if symbols:
                asyncio.create_task(stream_manager.subscribe_all(symbols))

            # 3) for each symbol, fetch ticker & orderbook from each exchange with rate limiting
            # Use live orderbooks from WebSocket if available, fallback to REST
            prices = {}
            for sym in symbols:
                per_sym = {}
                # try to get live orderbooks from streams first
                for ex_name in ['binance', 'bybit', 'kucoin']:
                    live_ob = stream_manager.get_live_orderbook(sym, ex_name)
                    if live_ob:
                        logger.debug(f"Using live orderbook for {sym} on {ex_name}")
                        # fetch ticker separately, merge with live orderbook
                        try:
                            connector = conns[ex_name]
                            ticker = await rate_limiter.rate_limited_call(ex_name, connector.get_ticker, sym)
                            if ticker:
                                ticker['orderbook_raw'] = live_ob
                                per_sym[ex_name] = ticker
                        except Exception as e:
                            logger.debug(f"Ticker fetch error {ex_name}:{sym} -> {e}")
                    else:
                        # fallback to REST fetch if no live orderbook
                        try:
                            connector = conns[ex_name]
                            data = await fetch_ticker_and_orderbook(connector, sym, ex_name, rate_limiter)
                            if data:
                                per_sym[ex_name] = data
                        except Exception as e:
                            logger.debug(f"Error fetching {sym} from {ex_name}: {e}")

                if per_sym:
                    prices[sym] = per_sym

            logger.info(f"Price data collected for {len(prices)} symbols (live orderbooks + REST fallback)")

            scan_result = {'prices': prices}

            # 4) feed into pipeline with stream_manager (Top 10 & Top 3 will be printed)
            process_scan_result(scan_result, stream_manager=stream_manager)

        except Exception as e:
            logger.error(f"Scan loop error: {e}", exc_info=True)

        # randomized sleep to avoid detection and rate-limit exhaustion
        wait = random.uniform(sleep_min, sleep_max)
        logger.debug(f"Scan iteration complete, sleeping {wait:.1f}s")
        await asyncio.sleep(wait)


if __name__ == '__main__':
    # Quick runnable test example:
    # - Instantiates streams and runs TEST_MODE short run for BTC/ETH/SOL
    import asyncio
    import sys

    try:
        loop = asyncio.get_event_loop()
        from src.core.orderbook_stream import OrderbookStreamManager, create_binance_stream, create_bybit_stream, create_kucoin_stream

        sm = OrderbookStreamManager()
        create_binance_stream(sm)
        create_bybit_stream(sm)
        create_kucoin_stream(sm)

        # If user passed 'test' arg, use that duration (seconds)
        dur = 15
        if len(sys.argv) > 1 and sys.argv[1].isdigit():
            dur = int(sys.argv[1])
        print(f"Running quick TEST MODE for {dur}s (BTC/ETH/SOL)")
        loop.run_until_complete(sm.start_test_stream(['BTCUSDT', 'ETHUSDT', 'SOLUSDT'], test_duration_seconds=dur))
    except KeyboardInterrupt:
        logger.info("Scan loop interrupted")

