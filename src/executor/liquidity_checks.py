import math
from typing import Tuple, Dict, Any
from src.executor.config import ExecutorConfig
from src.models.trading import Opportunity
from src.exchanges.trading_client import TradingClient


def compute_vwap(levels, qty: float) -> Tuple[float, bool]:
    remaining = qty
    notional = 0.0
    for price, size in levels:
        take = min(remaining, size)
        notional += take * price
        remaining -= take
        if remaining <= 0:
            return notional / qty, True
    return (notional / max(qty, 1e-9)), False


async def validate_liquidity(op: Opportunity, clients: Dict[str, TradingClient], cfg: ExecutorConfig) -> Tuple[bool, str, Dict[str, Any]]:
    buy_client = clients.get(op.buy_exchange)
    sell_client = clients.get(op.sell_exchange)
    if not buy_client or not sell_client:
        return False, "NO_CLIENT", {}

    symbol_buy = _format_symbol(op.base, op.buy_exchange)
    symbol_sell = _format_symbol(op.base, op.sell_exchange)
    qty = _compute_qty(op, cfg)

    quote_balance = await buy_client.get_balance("USDT")
    base_balance = await sell_client.get_balance(op.base)

    required_quote = qty * op.buy_ask * (1.0 + cfg.fees_buffer)
    if quote_balance < required_quote:
        return False, "NO_BALANCE", {"required_quote": required_quote, "free_quote": quote_balance}
    if base_balance < qty:
        return False, "NO_INVENTORY", {"required_base": qty, "free_base": base_balance}

    book_buy = await buy_client.get_book_top(symbol_buy)
    book_sell = await sell_client.get_book_top(symbol_sell)
    if not book_buy or not book_sell:
        return False, "NO_BOOK", {}

    depth_mult = cfg.depth_mult_major if op.base in cfg.majors else cfg.depth_mult_other
    if book_buy.get("ask_qty", 0.0) < qty * depth_mult:
        return False, "TOPQTY_LOW", {"side": "buy"}
    if book_sell.get("bid_qty", 0.0) < qty * depth_mult:
        return False, "TOPQTY_LOW", {"side": "sell"}

    levels_buy = (await buy_client.get_book_levels(symbol_buy, depth=5)).get("asks", [])
    levels_sell = (await sell_client.get_book_levels(symbol_sell, depth=5)).get("bids", [])

    vwap_buy, ok_buy = compute_vwap(levels_buy, qty)
    vwap_sell, ok_sell = compute_vwap(levels_sell, qty)
    if not ok_buy or not ok_sell:
        return False, "VWAP_SLIPPAGE", {"vwap_buy": vwap_buy, "vwap_sell": vwap_sell}

    slip_limit = cfg.vwap_slip_major if op.base in cfg.majors else cfg.vwap_slip_other
    if vwap_buy > 0 and (vwap_buy - op.buy_ask) / vwap_buy > slip_limit:
        return False, "VWAP_SLIPPAGE", {"vwap_buy": vwap_buy}
    if vwap_sell > 0 and (op.sell_bid - vwap_sell) / vwap_sell > slip_limit:
        return False, "VWAP_SLIPPAGE", {"vwap_sell": vwap_sell}

    rules_buy = await buy_client.get_rules(symbol_buy)
    rules_sell = await sell_client.get_rules(symbol_sell)
    step = max(float(rules_buy.get("step", 0.0)), float(rules_sell.get("step", 0.0)))
    tick = max(float(rules_buy.get("tick", 0.0)), float(rules_sell.get("tick", 0.0)))
    min_notional = max(float(rules_buy.get("min_notional", 0.0)), float(rules_sell.get("min_notional", 0.0)))

    qty = _round_qty(qty, step)
    buy_ask = _round_price(op.buy_ask, tick)
    sell_bid = _round_price(op.sell_bid, tick)
    if qty * buy_ask < min_notional:
        return False, "MIN_NOTIONAL", {"min_notional": min_notional}

    return True, "OK", {
        "qty": qty,
        "buy_ask": buy_ask,
        "sell_bid": sell_bid,
        "buy_symbol": symbol_buy,
        "sell_symbol": symbol_sell,
    }


def _compute_qty(op: Opportunity, cfg: ExecutorConfig) -> float:
    if op.buy_ask <= 0:
        return 0.0
    return cfg.trade_usd / op.buy_ask


def _round_qty(qty: float, step: float) -> float:
    if step <= 0:
        return qty
    return max(step, math.floor(qty / step) * step)


def _round_price(price: float, tick: float) -> float:
    if tick <= 0:
        return price
    return max(tick, math.floor(price / tick) * tick)


def _format_symbol(base: str, exchange: str) -> str:
    if exchange == "kucoin":
        return f"{base}-USDT"
    return f"{base}USDT"
