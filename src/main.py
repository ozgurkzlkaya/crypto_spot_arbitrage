import argparse
import asyncio
import logging
import os
import time
from typing import Dict, List, Tuple

from src.executor.arbitrage_executor import ArbitrageExecutor
from src.executor.config import ExecutorConfig
from src.exchanges.fake_trade import FakeTradeClient
from src.exchanges.binance_trade import BinanceTradeClient
from src.exchanges.bybit_trade import BybitTradeClient
from src.exchanges.kucoin_trade import KucoinTradeClient
from src.scanner.opportunity_bus import pick_best, to_opportunity
from src.scanner.ws_arbitrage_scanner import WSArbitrageScanner, async_generator_from_list
from src.utils.logging_setup import setup_logging
from src.utils.net_debug import clear_proxy_env, dump_net_env
from src.utils.net_probe import run_preflight
from src.feeds import binance_ws as feed_binance
from src.feeds import bybit_ws as feed_bybit
from src.feeds import kucoin_ws as feed_kucoin

logger = logging.getLogger("src.main")


def _parse_assets(raw: str) -> List[str]:
    return [a.strip().upper() for a in raw.split(",") if a.strip()]


def _make_demo_books(base: str, idx: int) -> Tuple[Dict, Dict, Dict]:
    anchor = 100.0 + (idx * 10.0)
    b_parsed = {
        "exchange": "binance",
        "symbol": f"{base}USDT",
        "bids": [(anchor - 0.5, 10.0)],
        "asks": [(anchor, 10.0)],
        "ts": time.time(),
    }
    k_parsed = {
        "exchange": "kucoin",
        "symbol": f"{base}-USDT",
        "bids": [(anchor - 1.0, 10.0)],
        "asks": [(anchor + 0.5, 10.0)],
        "ts": time.time(),
    }
    by_parsed = {
        "exchange": "bybit",
        "symbol": f"{base}USDT",
        "bids": [(anchor + 1.2, 10.0)],
        "asks": [(anchor + 1.24, 10.0)],
        "ts": time.time(),
    }
    return b_parsed, k_parsed, by_parsed


def _format_symbol(base: str, exchange: str) -> str:
    return f"{base}-USDT" if exchange == "kucoin" else f"{base}USDT"


def _build_fake_clients(op) -> Dict[str, FakeTradeClient]:
    buy_ex = op.buy_exchange
    sell_ex = op.sell_exchange
    base = op.base

    clients: Dict[str, FakeTradeClient] = {}
    clients[buy_ex] = FakeTradeClient(balances={"USDT": 10000.0}, partial_fill_mode=True)
    clients[sell_ex] = FakeTradeClient(balances={base: 10.0})

    buy_symbol = _format_symbol(base, buy_ex)
    sell_symbol = _format_symbol(base, sell_ex)
    buy_bid = max(0.0, op.buy_ask - 0.5)
    sell_ask = op.sell_bid + 0.04
    clients[buy_ex].seed_book(buy_symbol, bid=buy_bid, ask=op.buy_ask, bid_qty=1000.0, ask_qty=1000.0)
    clients[sell_ex].seed_book(sell_symbol, bid=op.sell_bid, ask=sell_ask, bid_qty=1000.0, ask_qty=1000.0)
    return clients


async def async_cycle_generator(items, delay: float = 0.02):
    while True:
        for it in items:
            await asyncio.sleep(delay)
            yield it


async def _run_demo(
    scanner: WSArbitrageScanner,
    assets: List[str],
    run_seconds: int,
    execute: bool,
    min_exec_gap: float,
    min_profit_usd: float,
    min_profit_step_usd: float,
    min_profit_step_pct: float,
) -> None:
    books = [(_make_demo_books(a, i)) for i, a in enumerate(assets)]
    binance_feed = [b for b, _, _ in books]
    kucoin_feed = [k for _, k, _ in books]
    bybit_feed = [y for _, _, y in books]

    task = asyncio.create_task(
        scanner.run(
            binance_feed=async_cycle_generator(binance_feed, delay=0.02),
            kucoin_feed=async_cycle_generator(kucoin_feed, delay=0.02),
            bybit_feed=async_cycle_generator(bybit_feed, delay=0.02),
            timeout=0.5,
        )
    )

    last_exec_ts: Dict[str, float] = {}
    last_exec_profit: Dict[str, float] = {}
    start = time.time()
    while time.time() - start < run_seconds:
        await asyncio.sleep(1.0)
        best = pick_best(scanner._opportunities)
        op = to_opportunity(best)
        if not op or not execute:
            continue
        key = f"{op.base}:{op.direction}"
        now = time.time()
        if op.net_profit_est < min_profit_usd:
            logger.debug("Skipping due to min_profit_usd: %s profit=%s", key, op.net_profit_est)
            continue
        if now - float(op.ts) > 2.0:
            logger.debug("Skipping stale opportunity: %s", key)
            continue
        if now - last_exec_ts.get(key, 0.0) < min_exec_gap:
            logger.debug("Skipping due to min_exec_gap: %s", key)
            continue
        prev = last_exec_profit.get(key)
        if prev is not None:
            required = prev + min_profit_step_usd
            if min_profit_step_pct > 0:
                required = max(required, prev * (1 + min_profit_step_pct))
            if op.net_profit_est < required:
                logger.debug(
                    "Skipping due to profit_improve: %s profit=%s prev=%s required=%s step_usd=%s step_pct=%s",
                    key,
                    op.net_profit_est,
                    prev,
                    required,
                    min_profit_step_usd,
                    min_profit_step_pct,
                )
                continue
        last_exec_ts[key] = now
        clients = _build_fake_clients(op)
        executor = ArbitrageExecutor(scanner, clients, ExecutorConfig())
        report = await executor.execute(op)
        if getattr(report, "status", None) == "FILLED":
            last_exec_profit[key] = op.net_profit_est
        else:
            logger.debug("Execution failed for %s status=%s", key, getattr(report, "status", None))

    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def _run_paper_or_live(
    scanner: WSArbitrageScanner,
    mode: str,
    run_seconds: int,
    execute: bool,
    min_exec_gap: float,
    min_profit_usd: float,
    min_profit_step_usd: float,
    min_profit_step_pct: float,
) -> None:
    task = asyncio.create_task(
        scanner.run(
            binance_feed=feed_binance.stream_orderbooks(list(scanner.common_assets)),
            kucoin_feed=feed_kucoin.stream_orderbooks(list(scanner.common_assets)),
            bybit_feed=feed_bybit.stream_orderbooks(list(scanner.common_assets)),
            timeout=0.5,
        )
    )

    last_exec_ts: Dict[str, float] = {}
    last_exec_profit: Dict[str, float] = {}
    start = time.time()
    while time.time() - start < run_seconds:
        await asyncio.sleep(1.0)
        best = pick_best(scanner._opportunities)
        op = to_opportunity(best)
        if not op or not execute:
            continue
        key = f"{op.base}:{op.direction}"
        now = time.time()
        if op.net_profit_est < min_profit_usd:
            logger.debug("Skipping due to min_profit_usd: %s profit=%s", key, op.net_profit_est)
            continue
        if now - float(op.ts) > 2.0:
            logger.debug("Skipping stale opportunity: %s", key)
            continue
        if now - last_exec_ts.get(key, 0.0) < min_exec_gap:
            logger.debug("Skipping due to min_exec_gap: %s", key)
            continue
        prev = last_exec_profit.get(key)
        if prev is not None:
            required = prev + min_profit_step_usd
            if min_profit_step_pct > 0:
                required = max(required, prev * (1 + min_profit_step_pct))
            if op.net_profit_est < required:
                logger.debug(
                    "Skipping due to profit_improve: %s profit=%s prev=%s required=%s step_usd=%s step_pct=%s",
                    key,
                    op.net_profit_est,
                    prev,
                    required,
                    min_profit_step_usd,
                    min_profit_step_pct,
                )
                continue
        last_exec_ts[key] = now
        if mode == "live" and os.getenv("LIVE_TRADING") != "1":
            logger.warning("LIVE_TRADING=1 not set; skipping live execution")
            continue
        if mode == "live":
            clients = {
                "binance": BinanceTradeClient(),
                "bybit": BybitTradeClient(),
                "kucoin": KucoinTradeClient(),
            }
        else:
            clients = _build_fake_clients(op)
        executor = ArbitrageExecutor(scanner, clients, ExecutorConfig())
        report = await executor.execute(op)
        if getattr(report, "status", None) == "FILLED":
            last_exec_profit[key] = op.net_profit_est
        else:
            logger.debug("Execution failed for %s status=%s", key, getattr(report, "status", None))

    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["demo", "paper", "live"], default="demo")
    parser.add_argument("--assets", default="BTC")
    parser.add_argument("--threshold_major", type=float, default=None)
    parser.add_argument("--threshold_other", type=float, default=None)
    parser.add_argument("--run_seconds", type=int, default=30)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--min_exec_gap", type=float, default=3.0)
    parser.add_argument("--min_profit_usd", type=float, default=0.0)
    parser.add_argument("--min_profit_step_usd", type=float, default=0.0)
    parser.add_argument("--min_profit_step_pct", type=float, default=0.0)
    parser.add_argument("--log_level", choices=["DEBUG", "INFO", "WARNING", "ERROR"], default="INFO")
    parser.add_argument("--debug_opps", action="store_true")
    parser.add_argument("--assume_notional", type=float, default=100.0)
    args = parser.parse_args()

    level = getattr(logging, args.log_level, logging.INFO)
    setup_logging(level=level)
    clear_proxy_env()
    dump_net_env(logger)
    await run_preflight(logger)
    print("SCAN_EXEC_DEMO START")

    assets = _parse_assets(args.assets)
    cfg = ExecutorConfig()
    threshold_major = args.threshold_major if args.threshold_major is not None else cfg.scanner_threshold_bps_major
    threshold_other = args.threshold_other if args.threshold_other is not None else cfg.scanner_threshold_bps_other

    scanner = WSArbitrageScanner(
        common_assets=assets,
        threshold_bps_major=threshold_major,
        threshold_bps_other=threshold_other,
        debug_opps=args.debug_opps,
        assume_notional_usd=args.assume_notional,
    )

    if args.mode == "demo":
        await _run_demo(
            scanner,
            assets,
            args.run_seconds,
            args.execute,
            args.min_exec_gap,
            args.min_profit_usd,
            args.min_profit_step_usd,
            args.min_profit_step_pct,
        )
    else:
        await _run_paper_or_live(
            scanner,
            args.mode,
            args.run_seconds,
            args.execute,
            args.min_exec_gap,
            args.min_profit_usd,
            args.min_profit_step_usd,
            args.min_profit_step_pct,
        )


if __name__ == "__main__":
    asyncio.run(main())
