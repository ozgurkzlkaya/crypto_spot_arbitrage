"""Production-ready global WebSocket arbitrage scanner for Binance, Bybit, and KuCoin.

This module:
1. Fetches ALL spot symbols from Binance, Bybit, and KuCoin REST APIs
2. Finds common base assets across all three exchanges (no volume limit)
3. Connects to Binance, Bybit, and KuCoin WebSocket for all common assets
4. Parses orderbook updates to common format
5. Calculates 6-directional spreads and net profit for each asset
6. Reports top 10 opportunities + top 3 medals every 3 seconds
7. Runs continuously with auto-retry on connection loss

Entry point: python src/scanner/ws_feed_wiring.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections import deque
from typing import Any, AsyncIterable, Callable, Dict, List, Optional, Set, Tuple

from src.exchanges import binance_ws, kucoin_ws, bybit_ws
from src.utils.orderbook_parsers import parse_binance_depth, parse_kucoin_depth, parse_bybit_depth
from src.scanner.ws_arbitrage_scanner import WSArbitrageScanner
from src.scanner.symbol_fetcher import (
    fetch_all_symbols, find_common_symbols, select_top_by_volume, normalize_base
)
from src.executor.arbitrage_executor import ArbitrageExecutor
from src.executor.config import ExecutorConfig
from src.exchanges.binance_trade import BinanceTradeClient
from src.exchanges.bybit_trade import BybitTradeClient
from src.exchanges.kucoin_trade import KucoinTradeClient

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)

BINANCE_SHARD_SIZE = 40
BINANCE_BATCH_SIZE = 40
BINANCE_BATCH_DELAY_RANGE = (0.2, 0.6)

BYBIT_BATCH_SIZE = 8
BYBIT_BATCH_DELAY_RANGE = (0.2, 0.6)

KUCOIN_BATCH_SIZE = 8
KUCOIN_PER_SYMBOL_DELAY_RANGE = (0.05, 0.15)
KUCOIN_BATCH_DELAY_RANGE = (0.3, 0.8)
KUCOIN_SHARD_SIZE = 50

STATS_LOG_INTERVAL_SECONDS = 10


def _chunked(items: List[str], size: int) -> List[List[str]]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def _init_stats() -> Dict[str, Dict[str, Any]]:
    return {
        'binance': {'sub_ok': 0, 'sub_fail': 0, 'msg_times': deque()},
        'kucoin': {'sub_ok': 0, 'sub_fail': 0, 'msg_times': deque()},
        'bybit': {'sub_ok': 0, 'sub_fail': 0, 'msg_times': deque()},
    }


def _record_msg(stats: Dict[str, Dict[str, Any]], exchange: str) -> None:
    st = stats.get(exchange)
    if st is not None:
        st['msg_times'].append(time.time())


def _trim_msg_times(times: deque, cutoff: float) -> None:
    while times and times[0] < cutoff:
        times.popleft()


async def _log_stats(stats: Dict[str, Dict[str, Any]], queues: Dict[str, asyncio.Queue]) -> None:
    while True:
        await asyncio.sleep(STATS_LOG_INTERVAL_SECONDS)
        now = time.time()
        for exchange, st in stats.items():
            _trim_msg_times(st['msg_times'], now - STATS_LOG_INTERVAL_SECONDS)
            msg_rate = len(st['msg_times'])
            qsize = queues.get(exchange).qsize() if exchange in queues else -1
            logger.info(
                '[WS] %s subs ok=%d fail=%d msg_rate_10s=%d qsize=%s',
                exchange, st['sub_ok'], st['sub_fail'], msg_rate, qsize
            )


async def _connect_with_retry(
    connect_func: Callable[[], Any],
    retries: int = 5,
    initial_delay: float = 2.0,
    max_delay: float = 30.0
):
    """Connect with exponential backoff retry logic."""
    delay = initial_delay
    for attempt in range(1, retries + 1):
        try:
            logger.info('Connection attempt %d/%d', attempt, retries)
            conn = await connect_func()
            if conn:
                logger.info('Connection succeeded on attempt %d', attempt)
                return conn
        except Exception as e:
            logger.warning('Connection attempt %d failed: %s', attempt, e)
        
        if attempt < retries:
            logger.info('Retrying in %.1f seconds...', delay)
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, max_delay)
    
    logger.error('Failed to connect after %d attempts', retries)
    return None


async def _ws_reader_loop(
    conn,
    parser: Callable[[Dict[str, Any]], Dict[str, Any]],
    out_queue: asyncio.Queue,
    exchange: str,
    subscribed_bases: Set[str],
    stats: Optional[Dict[str, Dict[str, Any]]] = None,
    preloaded: Optional[List[Dict[str, Any]]] = None,
    kucoin_client: Optional[kucoin_ws.KuCoinWebSocket] = None,
    bybit_client: Optional[bybit_ws.BybitWebSocket] = None
):
    """Read raw messages from `conn`, parse with `parser`, and put into `out_queue`.
    
    Filters messages to only those for subscribed symbols.
    `conn` is expected to be a websockets connection supporting `recv()`.
    """
    raw_log_count = 0
    bybit_raw_log_count = 0
    kucoin_parsed_count = 0
    kucoin_message_payload_logged = False
    try:
        while True:
            try:
                msg = await conn.recv()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning('Error receiving message from %s: %s', exchange, e)
                break

            # Attempt to decode JSON payloads
            try:
                if isinstance(msg, (bytes, bytearray)):
                    raw = msg.decode('utf-8')
                    payload = json.loads(raw)
                elif isinstance(msg, str):
                    payload = json.loads(msg)
                elif isinstance(msg, dict):
                    payload = msg
                else:
                    continue
            except Exception:
                continue

            if exchange == 'kucoin' and raw_log_count < 20 and isinstance(payload, dict):
                logger.info(
                    '[KuCoin] Payload %d: type=%s topic=%s',
                    raw_log_count + 1,
                    payload.get('type'),
                    payload.get('topic')
                )
                raw_log_count += 1
            if (exchange == 'kucoin' and not kucoin_message_payload_logged
                    and isinstance(payload, dict) and payload.get('type') == 'message'):
                logger.info(
                    '[KuCoin] Message payload sample: topic=%s data_keys=%s',
                    payload.get('topic'),
                    list((payload.get('data') or {}).keys())
                )
                kucoin_message_payload_logged = True

            if exchange == 'bybit' and bybit_raw_log_count < 30 and isinstance(payload, dict):
                logger.info(
                    '[Bybit] Payload %d: type=%s topic=%s op=%s success=%s ret_msg=%s',
                    bybit_raw_log_count + 1,
                    payload.get('type'),
                    payload.get('topic'),
                    payload.get('op'),
                    payload.get('success'),
                    payload.get('ret_msg')
                )
                bybit_raw_log_count += 1

            if exchange == 'kucoin' and kucoin_client and isinstance(payload, dict):
                handled = await kucoin_client.handle_payload(payload)
                if handled:
                    continue
            if exchange == 'bybit' and bybit_client and isinstance(payload, dict):
                handled = await bybit_client.handle_payload(payload)
                if handled:
                    continue

            # Parse into common format
            try:
                if exchange == 'kucoin' and kucoin_client:
                    parsed = await kucoin_client.parse_depth(payload)
                else:
                    parsed = parser(payload)
                if not parsed:
                    continue
                
                # Filter: only include if symbol base in subscribed set
                raw_symbol = parsed.get('symbol', '')
                base = normalize_base(raw_symbol).upper() if raw_symbol else ''
                if not base:
                    continue
                if base not in subscribed_bases:
                    continue
                
                if raw_symbol:
                    parsed['raw_symbol'] = raw_symbol
                    parsed['symbol'] = base or raw_symbol

                if stats is not None:
                    _record_msg(stats, exchange)

                await out_queue.put(parsed)

                if exchange == 'kucoin':
                    kucoin_parsed_count += 1
                    if kucoin_parsed_count % 200 == 0:
                        bids = parsed.get('bids') or []
                        asks = parsed.get('asks') or []
                        top_bid = bids[0] if bids else None
                        top_ask = asks[0] if asks else None
                        logger.info(
                            '[KuCoin] Parsed sample #%d keys=%s symbol=%s raw=%s top_bid=%s top_ask=%s base=%s',
                            kucoin_parsed_count,
                            list(parsed.keys()),
                            parsed.get('symbol'),
                            parsed.get('raw_symbol'),
                            top_bid,
                            top_ask,
                            normalize_base(parsed.get('raw_symbol') or parsed.get('symbol') or '')
                        )
            except Exception as e:
                logger.warning('Parser failed for %s message: %s', exchange, e)

    finally:
        try:
            await conn.close()
        except Exception:
            pass


async def _subscribe_binance(
    ws_client: Any,
    symbols: List[str],
    stats: Dict[str, Dict[str, Any]]
) -> Tuple[int, int]:
    ok = 0
    fail = 0
    for batch in _chunked(symbols, BINANCE_BATCH_SIZE):
        try:
            if hasattr(ws_client, 'subscribe_many'):
                count = await ws_client.subscribe_many(batch)
                if isinstance(count, int):
                    ok += count
                    fail += max(0, len(batch) - count)
                elif count:
                    ok += len(batch)
                else:
                    fail += len(batch)
            else:
                for sym in batch:
                    if await ws_client.subscribe(sym):
                        ok += 1
                    else:
                        fail += 1
        except Exception as e:
            logger.warning('[Binance] Batch subscribe failed: %s', e)
            fail += len(batch)

        await asyncio.sleep(random.uniform(*BINANCE_BATCH_DELAY_RANGE))

    stats['binance']['sub_ok'] += ok
    stats['binance']['sub_fail'] += fail
    return ok, fail


async def _binance_listener(symbols: List[str], out_queue: asyncio.Queue, shard_id: int,
                            stats: Dict[str, Dict[str, Any]]) -> None:
    """Binance listener: infinite reconnect loop for shard symbols."""
    subscribed_bases = {normalize_base(s).upper() for s in symbols}
    attempt = 0
    ws_client = binance_ws.BinanceWebSocket()
    
    while True:
        attempt += 1
        logger.info('[Binance:%d] Reconnection attempt %d', shard_id, attempt)
        
        conn = await _connect_with_retry(ws_client.connect, retries=5, initial_delay=2.0)
        if not conn:
            logger.warning('[Binance:%d] Connection failed, waiting 30s before retry', shard_id)
            await asyncio.sleep(30)
            continue

        ok, fail = await _subscribe_binance(ws_client, symbols, stats)
        logger.info('[Binance:%d] Subscribed ok=%d fail=%d (symbols=%d)', shard_id, ok, fail, len(symbols))

        # Read messages
        try:
            await _ws_reader_loop(conn, parse_binance_depth, out_queue, 'binance', subscribed_bases, stats=stats)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning('[Binance:%d] Reader loop failed: %s', shard_id, e)

        # Reconnect after delay
        await asyncio.sleep(2)


async def _kucoin_listener(symbols: List[str], out_queue: asyncio.Queue,
                           stats: Dict[str, Dict[str, Any]], shard_id: int) -> None:
    """KuCoin listener: infinite reconnect loop with rate limiting.
    
    KuCoin has stricter subscription limits, so we throttle subscriptions.
    """
    subscribed_bases = {normalize_base(s).upper() for s in symbols}
    attempt = 0
    start_index = 0
    ws_client = kucoin_ws.KuCoinWebSocket()
    
    while True:
        attempt += 1
        logger.info('[KuCoin:%d] Reconnection attempt %d', shard_id, attempt)
        
        conn = await _connect_with_retry(ws_client.connect, retries=5, initial_delay=2.0)
        if not conn:
            logger.warning('[KuCoin:%d] Connection failed, waiting 30s before retry', shard_id)
            await asyncio.sleep(30)
            continue

        reader_task = asyncio.create_task(
            _ws_reader_loop(
                conn,
                parse_kucoin_depth,
                out_queue,
                'kucoin',
                subscribed_bases,
                stats=stats,
                kucoin_client=ws_client
            )
        )

        i = start_index
        total = len(symbols)
        sub_count = 0
        while i < len(symbols):
            batch = symbols[i:i + KUCOIN_BATCH_SIZE]
            batch_ok = True
            for sym in batch:
                try:
                    ok = await ws_client.subscribe(sym)
                    if ok:
                        stats['kucoin']['sub_ok'] += 1
                        sub_count += 1
                        if sub_count % 10 == 0:
                            logger.info('[KuCoin:%d] subscribed %d/%d', shard_id, sub_count, total)
                    else:
                        stats['kucoin']['sub_fail'] += 1
                        batch_ok = False
                        logger.warning('[KuCoin:%d] Subscribe failed for %s', shard_id, sym)
                        break
                except Exception as e:
                    stats['kucoin']['sub_fail'] += 1
                    batch_ok = False
                    logger.warning('[KuCoin:%d] Subscribe %s failed: %s', shard_id, sym, e)
                    break
                await asyncio.sleep(random.uniform(*KUCOIN_PER_SYMBOL_DELAY_RANGE))

            if not batch_ok:
                start_index = i
                logger.warning('[KuCoin:%d] Batch failed, reconnecting from index %d', shard_id, start_index)
                try:
                    if not reader_task.done():
                        reader_task.cancel()
                    await ws_client.disconnect()
                except Exception:
                    pass
                await asyncio.sleep(random.uniform(1.0, 2.0))
                break

            i += KUCOIN_BATCH_SIZE
            await asyncio.sleep(random.uniform(*KUCOIN_BATCH_DELAY_RANGE))

        if i < len(symbols):
            continue

        start_index = 0
        logger.info('[KuCoin:%d] Subscribed ok=%d fail=%d (symbols=%d)',
                    shard_id, stats['kucoin']['sub_ok'], stats['kucoin']['sub_fail'], len(symbols))

        try:
            await reader_task
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning('[KuCoin:%d] Reader loop failed: %s', shard_id, e)

        # Reconnect after delay
        await asyncio.sleep(2)


async def _bybit_listener(symbols: List[str], out_queue: asyncio.Queue,
                          stats: Dict[str, Dict[str, Any]]) -> None:
    """Bybit listener: infinite reconnect loop for ALL symbols."""
    subscribed_bases = {normalize_base(s).upper() for s in symbols}
    attempt = 0
    ws_client = bybit_ws.BybitWebSocket()
    
    while True:
        attempt += 1
        logger.info('[Bybit] Reconnection attempt %d', attempt)
        
        conn = await _connect_with_retry(ws_client.connect, retries=5, initial_delay=2.0)
        if not conn:
            logger.warning('[Bybit] Connection failed, waiting 30s before retry')
            await asyncio.sleep(30)
            continue

        reader_task = asyncio.create_task(
            _ws_reader_loop(
                conn,
                parse_bybit_depth,
                out_queue,
                'bybit',
                subscribed_bases,
                stats=stats,
                bybit_client=ws_client
            )
        )

        for batch in _chunked(symbols, BYBIT_BATCH_SIZE):
            success = False
            for attempt_idx in range(3):
                try:
                    success = await ws_client.subscribe_many(batch)
                except Exception as e:
                    logger.warning('[Bybit] Subscribe batch attempt %d failed: %s', attempt_idx + 1, e)
                    success = False
                if success:
                    break
                await asyncio.sleep(0.5 + (attempt_idx * 0.5))

            if success:
                stats['bybit']['sub_ok'] += len(batch)
            else:
                stats['bybit']['sub_fail'] += len(batch)
                logger.warning('[Bybit] Batch subscribe failed after retries; isolating symbols')
                for sym in batch:
                    try:
                        if await ws_client.subscribe(sym):
                            stats['bybit']['sub_ok'] += 1
                        else:
                            stats['bybit']['sub_fail'] += 1
                    except Exception as e:
                        stats['bybit']['sub_fail'] += 1
                        logger.warning('[Bybit] Subscribe %s failed: %s', sym, e)

            await asyncio.sleep(random.uniform(*BYBIT_BATCH_DELAY_RANGE))

        logger.info('[Bybit] Subscribed ok=%d fail=%d (symbols=%d)',
                    stats['bybit']['sub_ok'], stats['bybit']['sub_fail'], len(symbols))

        # Read messages
        try:
            await reader_task
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning('[Bybit] Reader loop failed: %s', e)

        # Reconnect after delay
        await asyncio.sleep(2)


async def queue_async_iter(queue: asyncio.Queue):
    """Async generator that yields items from asyncio.Queue."""
    while True:
        try:
            item = await queue.get()
            try:
                yield item
            finally:
                queue.task_done()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass


async def run_production_scanner(
    symbols: List[str],
    demo_timeout: Optional[float] = None
):
    """Production scanner: fetch symbols, subscribe to all 3 exchanges, run continuously.
    
    Args:
        symbols: List of base asset symbols to scan (e.g., ['BTC', 'ETH', ...])
        demo_timeout: Optional timeout for demo mode; if None, runs indefinitely.
    """
    # Normalize symbols to exchange-specific formats
    symbols = sorted({s.upper() for s in symbols})
    # Binance: BTCUSDT, ETHUSDT, etc.
    # KuCoin: BTC-USDT, ETH-USDT, etc.
    # Bybit: BTCUSDT, ETHUSDT, etc.
    binance_symbols = [f'{sym}USDT' for sym in symbols]
    kucoin_symbols = [f'{sym}-USDT' for sym in symbols]
    bybit_symbols = [f'{sym}USDT' for sym in symbols]
    
    binance_q: asyncio.Queue = asyncio.Queue()
    kucoin_q: asyncio.Queue = asyncio.Queue()
    bybit_q: asyncio.Queue = asyncio.Queue()
    stats = _init_stats()

    # Start listener tasks (infinite reconnect loops)
    binance_shards = _chunked(binance_symbols, BINANCE_SHARD_SIZE)
    binance_tasks = []
    for shard_id, shard in enumerate(binance_shards, start=1):
        binance_tasks.append(asyncio.create_task(_binance_listener(shard, binance_q, shard_id, stats)))
    kucoin_shards = _chunked(kucoin_symbols, KUCOIN_SHARD_SIZE)
    kucoin_tasks = []
    for shard_id, shard in enumerate(kucoin_shards, start=1):
        kucoin_tasks.append(asyncio.create_task(_kucoin_listener(shard, kucoin_q, stats, shard_id)))
    task_bybit = asyncio.create_task(_bybit_listener(bybit_symbols, bybit_q, stats))
    task_stats = asyncio.create_task(_log_stats(stats, {
        'binance': binance_q,
        'kucoin': kucoin_q,
        'bybit': bybit_q,
    }))

    logger.info('Starting listeners for %d symbols: %s', len(symbols), symbols[:10] if len(symbols) > 10 else symbols)
    if len(binance_shards) > 1:
        logger.info('Binance sharded connections: %d (size=%d)', len(binance_shards), BINANCE_SHARD_SIZE)

    # Create async generators for scanner
    async def binance_feed():
        async for item in queue_async_iter(binance_q):
            yield item

    async def kucoin_feed():
        async for item in queue_async_iter(kucoin_q):
            yield item

    async def bybit_feed():
        async for item in queue_async_iter(bybit_q):
            yield item

    # Pass common_assets list to scanner (from REST API intersection)
    scanner = WSArbitrageScanner(common_assets=symbols)
    clients = {
        "binance": BinanceTradeClient(),
        "bybit": BybitTradeClient(),
        "kucoin": KucoinTradeClient(),
    }
    executor = ArbitrageExecutor(scanner, clients, ExecutorConfig())

    # Run scanner concurrently with listeners
    try:
        if demo_timeout:
            await asyncio.wait_for(
                asyncio.gather(
                    scanner.run(
                        binance_feed=binance_feed(),
                        kucoin_feed=kucoin_feed(),
                        bybit_feed=bybit_feed(),
                        timeout=3.0
                    ),
                    executor.run_loop(),
                ),
                timeout=demo_timeout
            )
        else:
            # Infinite operation with periodic reports
            await asyncio.gather(
                scanner.run(
                    binance_feed=binance_feed(),
                    kucoin_feed=kucoin_feed(),
                    bybit_feed=bybit_feed(),
                    timeout=3.0
                ),
                executor.run_loop(),
            )
    except asyncio.TimeoutError:
        logger.info('Demo timeout reached (%s seconds)', demo_timeout)
    except KeyboardInterrupt:
        logger.info('Interrupted by user')
    finally:
        # Cancel listener tasks
        logger.info('Shutting down listeners...')
        for task in (*kucoin_tasks, task_bybit, task_stats, *binance_tasks):
            if not task.done():
                task.cancel()
        await asyncio.gather(*kucoin_tasks, task_bybit, task_stats, *binance_tasks, return_exceptions=True)
        logger.info('Shutdown complete')


async def main():
    """Main entry point: orchestrate full production pipeline.
    
    1. Fetch symbols from all three exchanges (REST APIs)
    2. Find common base assets across all exchanges
    3. Use ALL common assets (no limiting to top 10) for global mode
    4. Start production scanner with auto-reconnect
    """
    logger.info('=== GLOBAL MODE ARBITRAGE SCANNER STARTUP ===')
    logger.info('Fetching symbols from all exchanges...')
    
    # Fetch symbols from all three exchanges in parallel
    try:
        all_symbols = await fetch_all_symbols()
        binance_syms = all_symbols.get('binance', [])
        bybit_syms = all_symbols.get('bybit', [])
        kucoin_syms = all_symbols.get('kucoin', [])
        
        logger.info('Binance: %d symbols', len(binance_syms))
        logger.info('Bybit: %d symbols', len(bybit_syms))
        logger.info('KuCoin: %d symbols', len(kucoin_syms))
    except Exception as e:
        logger.error('Failed to fetch symbols: %s', e)
        return

    # Find common base assets across all three exchanges
    try:
        common = find_common_symbols(binance_syms, bybit_syms, kucoin_syms)
        logger.info('Found %d common base assets', len(common))
    except Exception as e:
        logger.error('Failed to find common symbols: %s', e)
        return

    if not common:
        logger.error('No common assets found across exchanges')
        return

    # Select ALL common assets sorted by volume (global mode, no limiting)
    try:
        all_common = select_top_by_volume(binance_syms, kucoin_syms, common, limit=False)
        logger.info('Scanning all %d common assets (sorted by volume)', len(all_common))
        if len(all_common) > 10:
            logger.info('  Top 10: %s', all_common[:10])
        else:
            logger.info('  All: %s', all_common)
    except Exception as e:
        logger.error('Failed to select symbols: %s', e)
        all_common = sorted(common)
        logger.warning('Using all common assets sorted alphabetically: %d total', len(all_common))

    # Start production scanner with all common assets
    logger.info('Starting production scanner for %d symbols (global mode)', len(all_common))
    try:
        await run_production_scanner(all_common, demo_timeout=None)
    except Exception as e:
        logger.error('Scanner failed: %s', e)
        raise


if __name__ == '__main__':
    # Run production pipeline
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info('Interrupted by user')
    except Exception as e:
        logger.error('Fatal error: %s', e, exc_info=True)
