import asyncio
import time

from src.executor.arbitrage_executor import ArbitrageExecutor
from src.executor.config import ExecutorConfig
from src.exchanges.fake_trade import FakeTradeClient
from src.scanner.ws_arbitrage_scanner import WSArbitrageScanner, async_generator_from_list
from src.scanner.opportunity_bus import pick_best, to_opportunity
from src.utils.logging_setup import setup_logging


async def main() -> None:
    setup_logging()
    print("SCAN_EXEC_DEMO START")

    b_parsed = {
        "exchange": "binance",
        "symbol": "TESTUSDT",
        "bids": [(99.5, 10.0)],
        "asks": [(100.0, 10.0)],
        "ts": time.time(),
    }
    k_parsed = {
        "exchange": "kucoin",
        "symbol": "TEST-USDT",
        "bids": [(99.0, 10.0)],
        "asks": [(100.5, 10.0)],
        "ts": time.time(),
    }
    by_parsed = {
        "exchange": "bybit",
        "symbol": "TESTUSDT",
        "bids": [(101.2, 10.0)],
        "asks": [(101.24, 10.0)],
        "ts": time.time(),
    }

    scanner = WSArbitrageScanner(common_assets=["TEST"], threshold_bps_other=0.00001)
    task = asyncio.create_task(
        scanner.run(
            binance_feed=async_generator_from_list([b_parsed] * 200, delay=0.02),
            kucoin_feed=async_generator_from_list([k_parsed] * 200, delay=0.02),
            bybit_feed=async_generator_from_list([by_parsed] * 200, delay=0.02),
            timeout=0.5,
        )
    )

    await asyncio.sleep(1.5)
    best = pick_best(scanner._opportunities)
    op = to_opportunity(best)
    if op:
        cfg = ExecutorConfig()
        buy_client = FakeTradeClient(balances={"USDT": 10000.0}, partial_fill_mode=True)
        sell_client = FakeTradeClient(balances={"TEST": 10.0})
        buy_client.seed_book("TESTUSDT", bid=99.5, ask=100.0, bid_qty=1000.0, ask_qty=1000.0)
        sell_client.seed_book("TESTUSDT", bid=101.2, ask=101.24, bid_qty=1000.0, ask_qty=1000.0)

        clients = {
            "binance": buy_client,
            "bybit": sell_client,
        }
        executor = ArbitrageExecutor(scanner, clients, cfg)
        await executor.execute(op)

    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


if __name__ == "__main__":
    asyncio.run(main())
