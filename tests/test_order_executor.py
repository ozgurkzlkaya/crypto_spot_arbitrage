import asyncio
import pytest

from src.cross_exchange_arb.order_executor import CrossExchangeOrderExecutor


@pytest.mark.asyncio
async def test_execute_arbitrage_test_mode_success():
    executor = CrossExchangeOrderExecutor(test_mode=True)

    opportunity = {
        "symbol": "BTCUSDT",
        "buy_exchange": "binance",
        "sell_exchange": "kucoin",
        "buy_price": 30000.0,
        "sell_price": 30100.0,
        "net_profit_usdt": 1.0,
        "net_profit_pct": 0.0033,
        "trade_amount": 40.0,
    }

    result = await executor.execute_arbitrage(opportunity, exchanges={})

    assert result["success"] is True
    assert "trade_id" in result
    assert result["net_profit_usdt"] == pytest.approx(1.0)
    # Successful trade should increment counters
    assert executor.successful_trades == 1


@pytest.mark.asyncio
async def test_check_order_status_in_test_mode_fast_fill():
    executor = CrossExchangeOrderExecutor(test_mode=True)
    status = await executor._check_order_status(exchange=None, order_id="abc123")
    assert status["status"] == "FILLED"
    assert status["order_id"] == "abc123"


