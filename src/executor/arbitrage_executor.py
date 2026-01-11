import asyncio
import time
import logging
from typing import Dict, Optional
from src.models.trading import Opportunity, ExecReport, OrderRequest
from src.models.trading import (
    STATUS_FILLED,
    STATUS_PARTIALLY_FILLED,
    REASON_BUY_TIMEOUT,
    REASON_MAX_LOSS_GUARD,
    REASON_MIN_NOTIONAL,
    REASON_NO_BALANCE,
    REASON_NO_BOOK,
    REASON_NO_INVENTORY,
    REASON_SELL_TIMEOUT,
    REASON_STALE_BOOK,
    REASON_TOPQTY_LOW,
    REASON_VWAP_SLIPPAGE,
)
from src.scanner.opportunity_bus import pick_best
from src.exchanges.trading_client import TradingClient
from src.executor.config import ExecutorConfig
from src.executor.liquidity_checks import validate_liquidity, _format_symbol, _compute_qty
from src.executor.order_tracker import wait_fill
from src.executor.risk_off import risk_off_close
from src.utils.logging_setup import setup_logging

logger = logging.getLogger("src.executor.arbitrage_executor")


class ArbitrageExecutor:
    def __init__(self, scanner, clients: Dict[str, TradingClient], cfg: ExecutorConfig):
        self.scanner = scanner
        self.clients = clients
        self.cfg = cfg
        self.trade_lock = asyncio.Lock()
        self.cooldowns: Dict[str, float] = {}
        self.fail_streak = 0
        self.circuit_until = 0.0
        self.active_trade_key: Optional[str] = None

    async def run_loop(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            if self.active_trade_key:
                continue
            if self.trade_lock.locked():
                continue
            now = time.time()
            if now < self.circuit_until:
                continue
            best = pick_best(self.scanner._opportunities)
            if not best:
                continue
            if self._is_on_cooldown(best.base):
                continue
            async with self.trade_lock:
                if self.active_trade_key:
                    continue
                report = await self.execute(best)
                if report.status != "FILLED":
                    self.fail_streak += 1
                else:
                    self.fail_streak = 0
                if self.fail_streak >= self.cfg.circuit_fail_streak:
                    self.circuit_until = time.time() + self.cfg.circuit_pause_s
                    self.fail_streak = 0

    async def execute(self, op: Opportunity) -> ExecReport:
        start = time.time()
        trade_key = f"{op.base}:{op.direction}"
        self.active_trade_key = trade_key
        buy_client = self.clients.get(op.buy_exchange)
        sell_client = self.clients.get(op.sell_exchange)
        if not buy_client or not sell_client:
            self.active_trade_key = None
            return self._report(op, "REJECTED", "NO_CLIENT", 0, 0, 0, start)

        buy_symbol = _format_symbol(op.base, op.buy_exchange)
        sell_symbol = _format_symbol(op.base, op.sell_exchange)

        try:
            book_buy = await buy_client.get_book_top(buy_symbol)
            book_sell = await sell_client.get_book_top(sell_symbol)
            if not book_buy or not book_sell:
                self._set_cooldown(op.base, REASON_NO_BOOK)
                return self._report(op, "REJECTED", REASON_NO_BOOK, 0, 0, 0, start)

            if self._book_stale(book_buy) or self._book_stale(book_sell):
                self._set_cooldown(op.base, REASON_STALE_BOOK)
                return self._report(op, "REJECTED", REASON_STALE_BOOK, 0, 0, 0, start)

            ok, reason, calc = await validate_liquidity(op, self.clients, self.cfg)
            pad_multiplier = 1.0
            if not ok and reason == REASON_TOPQTY_LOW and op.base not in self.cfg.majors:
                pad_multiplier = 1.5
                ok, reason, calc = await validate_liquidity(op, self.clients, self.cfg)
            if not ok:
                self._set_cooldown(op.base, reason)
                return self._report(op, "REJECTED", reason, 0, 0, 0, start)

            qty = calc["qty"]
            buy_ask = calc["buy_ask"]
            sell_bid = calc["sell_bid"]
            buy_symbol = calc.get("buy_symbol", buy_symbol)
            sell_symbol = calc.get("sell_symbol", sell_symbol)
            pad = self.cfg.price_pad_major if op.base in self.cfg.majors else self.cfg.price_pad_other
            pad *= pad_multiplier
            buy_limit = buy_ask * (1.0 + pad)
            sell_limit = sell_bid * (1.0 - pad)

            logger.info(
                "[EXEC_START] %s %s buy=%s sell=%s qty=%.6f buy_limit=%.6f sell_limit=%.6f",
                op.base, op.direction, op.buy_exchange, op.sell_exchange, qty, buy_limit, sell_limit
            )

            buy_req = OrderRequest(
                exchange=op.buy_exchange,
                symbol=buy_symbol,
                side="buy",
                qty=qty,
                price=buy_limit,
                tif="GTC",
                client_id=f"buy_{op.base}",
            )
            buy_res = await buy_client.place_limit(buy_req)
            buy_status = await wait_fill(buy_client, buy_res.order_id, buy_symbol, timeout_s=self.cfg.order_timeout_s)
            buy_filled = buy_status.filled_qty
            buy_remaining = max(0.0, qty - buy_filled)
            buy_avg = buy_status.avg_price

            if buy_status.status != STATUS_FILLED:
                if self._is_partial(buy_status, qty):
                    await buy_client.cancel(buy_res.order_id, buy_symbol)
                    retry_status = await self._retry_partial("buy", buy_client, buy_symbol, buy_remaining, op.base, op.buy_exchange)
                    if retry_status:
                        buy_filled += retry_status.filled_qty
                        buy_remaining = max(0.0, qty - buy_filled)
                        buy_avg = self._weighted_avg(buy_avg, buy_status.filled_qty, retry_status.avg_price, retry_status.filled_qty)
                    if buy_remaining > 0:
                        if retry_status:
                            await buy_client.cancel(retry_status.order_id, buy_symbol)
                        if buy_filled > 0:
                            await self._sell_after_partial(op, sell_client, sell_symbol, sell_limit, buy_filled)
                        self._set_cooldown(op.base, REASON_BUY_TIMEOUT)
                        return self._report(op, "REJECTED", REASON_BUY_TIMEOUT, buy_filled, 0, 0, start)
                else:
                    await buy_client.cancel(buy_res.order_id, buy_symbol)
                    if buy_filled > 0:
                        await self._sell_after_partial(op, sell_client, sell_symbol, sell_limit, buy_filled)
                    self._set_cooldown(op.base, REASON_BUY_TIMEOUT)
                    return self._report(op, "REJECTED", REASON_BUY_TIMEOUT, buy_filled, 0, 0, start)

            sell_req = OrderRequest(
                exchange=op.sell_exchange,
                symbol=sell_symbol,
                side="sell",
                qty=buy_filled,
                price=sell_limit,
                tif="GTC",
                client_id=f"sell_{op.base}",
            )
            sell_res = await sell_client.place_limit(sell_req)
            sell_status = await wait_fill(sell_client, sell_res.order_id, sell_symbol, timeout_s=self.cfg.order_timeout_s)
            sell_filled = sell_status.filled_qty
            sell_remaining = max(0.0, buy_filled - sell_filled)
            sell_avg = sell_status.avg_price

            if sell_status.status != STATUS_FILLED:
                retry_status = None
                if self._is_partial(sell_status, buy_filled):
                    await sell_client.cancel(sell_res.order_id, sell_symbol)
                    retry_status = await self._retry_partial("sell", sell_client, sell_symbol, sell_remaining, op.base, op.sell_exchange)
                    if retry_status:
                        sell_filled += retry_status.filled_qty
                        sell_remaining = max(0.0, buy_filled - sell_filled)
                        sell_avg = self._weighted_avg(sell_avg, sell_status.filled_qty, retry_status.avg_price, retry_status.filled_qty)
                if sell_remaining > 0:
                    if retry_status:
                        await sell_client.cancel(retry_status.order_id, sell_symbol)
                    await sell_client.cancel(sell_res.order_id, sell_symbol)
                    max_loss = self.cfg.max_loss_usd_major if op.base in self.cfg.majors else self.cfg.max_loss_usd_other
                    buy_price = buy_avg or buy_limit
                    loss_est = max(0.0, (buy_price - sell_limit) * sell_remaining)
                    if sell_remaining > 0 and loss_est > max_loss:
                        self._set_cooldown(op.base, REASON_MAX_LOSS_GUARD)
                        return self._report(op, "REJECTED", REASON_MAX_LOSS_GUARD, buy_filled, sell_filled, 0, start)
                    await risk_off_close(sell_client, sell_symbol, "sell", sell_remaining, self.cfg)
                    self._set_cooldown(op.base, REASON_SELL_TIMEOUT)
                    return self._report(op, "REJECTED", REASON_SELL_TIMEOUT, buy_filled, sell_filled, 0, start)

            pnl_est = (sell_avg - buy_avg) * sell_filled
            self._set_cooldown(op.base, "OK")
            return self._report(op, "FILLED", "OK", buy_filled, sell_filled, pnl_est, start)
        finally:
            self.active_trade_key = None

    async def _sell_after_partial(self, op: Opportunity, client: TradingClient, symbol: str, price: float, qty: float) -> None:
        if qty <= 0:
            return
        sell_req = OrderRequest(
            exchange=op.sell_exchange,
            symbol=symbol,
            side="sell",
            qty=qty,
            price=price,
            tif="GTC",
            client_id=f"sell_partial_{op.base}",
        )
        sell_res = await client.place_limit(sell_req)
        await wait_fill(client, sell_res.order_id, symbol, timeout_s=self.cfg.order_timeout_s)

    def _book_stale(self, book: Dict) -> bool:
        ts = book.get("ts", 0.0)
        if ts > 1e12:
            ts = ts / 1000.0
        return (time.time() - float(ts)) > 2.0

    def _is_on_cooldown(self, base: str) -> bool:
        until = self.cooldowns.get(base, 0.0)
        return time.time() < until

    def _set_cooldown(self, base: str, reason: str) -> None:
        cd = self._cooldown_seconds(base, reason)
        self.cooldowns[base] = time.time() + cd

    def _cooldown_seconds(self, base: str, reason: str) -> int:
        if reason in (REASON_STALE_BOOK, REASON_NO_BOOK):
            return 10
        if reason in (REASON_NO_BALANCE, REASON_NO_INVENTORY, REASON_MIN_NOTIONAL):
            return 60
        if reason in (REASON_BUY_TIMEOUT, REASON_SELL_TIMEOUT, REASON_VWAP_SLIPPAGE):
            return 120
        if reason == "OK":
            return self.cfg.cooldown_major_s if base in self.cfg.majors else self.cfg.cooldown_other_s
        return self.cfg.cooldown_fail_s

    def _is_partial(self, status, expected_qty: float) -> bool:
        if status.status == STATUS_PARTIALLY_FILLED:
            return True
        return status.filled_qty > 0 and status.filled_qty < expected_qty

    def _weighted_avg(self, p1: float, q1: float, p2: float, q2: float) -> float:
        total = q1 + q2
        if total <= 0:
            return 0.0
        return ((p1 * q1) + (p2 * q2)) / total

    async def _retry_partial(self, side: str, client: TradingClient, symbol: str, remaining_qty: float, base: str, exchange: str):
        if remaining_qty <= 0:
            return None
        book = await client.get_book_top(symbol)
        if not book:
            return None
        retry_pad = 0.0005 if base in self.cfg.majors else 0.0015
        if side == "buy":
            best = float(book.get("ask", 0.0))
            price = best * (1.0 + retry_pad) if best > 0 else 0.0
        else:
            best = float(book.get("bid", 0.0))
            price = best * (1.0 - retry_pad) if best > 0 else 0.0
        if price <= 0:
            return None
        logger.info(
            "[PARTIAL_RETRY] side=%s symbol=%s remaining=%.6f price=%.6f",
            side, symbol, remaining_qty, price
        )
        req = OrderRequest(
            exchange=exchange,
            symbol=symbol,
            side=side,
            qty=remaining_qty,
            price=price,
            tif="GTC",
            client_id=f"retry_{symbol}",
        )
        res = await client.place_limit(req)
        return await wait_fill(client, res.order_id, symbol, timeout_s=self.cfg.order_timeout_s)

    def _report(self, op: Opportunity, status: str, reason: str, buy_filled: float, sell_filled: float, pnl_est: float, start: float) -> ExecReport:
        duration_ms = max(1, int((time.time() - start) * 1000))
        logger.info(
            "[EXEC_END] %s %s status=%s reason=%s buy_filled=%.6f sell_filled=%.6f pnl_est=%.6f duration_ms=%d",
            op.base, op.direction, status, reason, buy_filled, sell_filled, pnl_est, duration_ms
        )
        return ExecReport(
            base=op.base,
            direction=op.direction,
            status=status,
            reason=reason,
            buy_filled=buy_filled,
            sell_filled=sell_filled,
            pnl_est=pnl_est,
            duration_ms=duration_ms,
        )


if __name__ == "__main__":
    import asyncio
    from src.exchanges.fake_trade import FakeTradeClient
    from src.executor.config import ExecutorConfig

    class _DummyScanner:
        _opportunities = {}

    async def _demo() -> None:
        print("DEMO START")
        cfg = ExecutorConfig()
        buy_client = FakeTradeClient(balances={"USDT": 10000.0}, partial_fill_mode=True)
        sell_client = FakeTradeClient(balances={"TEST": 10.0})
        buy_client.seed_book("TESTUSDT", bid=99.5, ask=100.0, bid_qty=1000.0, ask_qty=1000.0)
        sell_client.seed_book("TESTUSDT", bid=101.0, ask=101.5, bid_qty=1000.0, ask_qty=1000.0)

        clients = {
            "binance": buy_client,
            "bybit": sell_client,
        }
        executor = ArbitrageExecutor(_DummyScanner(), clients, cfg)
        op = Opportunity(
            base="TEST",
            direction="B->Y",
            buy_exchange="binance",
            sell_exchange="bybit",
            buy_ask=100.0,
            sell_bid=101.0,
            best_spread=1.0,
            reference_price=100.5,
            net_profit_est=0.5,
            ts=time.time(),
        )
        await executor.execute(op)

    setup_logging()
    asyncio.run(_demo())
