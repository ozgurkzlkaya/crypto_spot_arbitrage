import math
from typing import Dict, Optional, List

from app.core.normalize import exchange_symbol
from app.core.types import GrossOpportunity, NetOpportunity


def _rate_normalize(rate: float) -> float:
    try:
        r = float(rate)
    except Exception:
        return 0.0
    if r > 0.01:
        return r / 100.0
    return r


def _vwap(levels, qty_base: float) -> Optional[float]:
    cost = 0.0
    remain = qty_base
    for price, qty in levels:
        p = float(price)
        q = float(qty)
        if q <= 0:
            continue
        take = min(remain, q)
        cost += take * p
        remain -= take
        if remain <= 0:
            break
    if remain > 0:
        return None
    return cost / qty_base


def _fill_buy_notional(levels, notional_usdt: float):
    remain = notional_usdt
    cost = 0.0
    qty_base = 0.0
    levels_used = 0
    for price, qty in levels:
        p = float(price)
        q = float(qty)
        if p <= 0 or q <= 0:
            continue
        max_quote = p * q
        take_quote = min(remain, max_quote)
        take_qty = take_quote / p
        cost += take_quote
        qty_base += take_qty
        if take_quote > 0:
            levels_used += 1
        remain -= take_quote
        if remain <= 0:
            break
    filled = notional_usdt - remain
    if filled <= 0 or qty_base <= 0:
        return None, 0.0, 0.0, 0, 0.0
    avg_price = cost / qty_base
    fill_pct = filled / notional_usdt if notional_usdt > 0 else 0.0
    return avg_price, qty_base, fill_pct, levels_used, filled


def _fill_sell_qty(levels, qty_base: float):
    remain = qty_base
    proceeds = 0.0
    filled = 0.0
    levels_used = 0
    for price, qty in levels:
        p = float(price)
        q = float(qty)
        if p <= 0 or q <= 0:
            continue
        take = min(remain, q)
        proceeds += take * p
        filled += take
        if take > 0:
            levels_used += 1
        remain -= take
        if remain <= 0:
            break
    if filled <= 0:
        return None, 0.0, 0, 0.0
    avg_price = proceeds / filled
    fill_pct = filled / qty_base if qty_base > 0 else 0.0
    return avg_price, fill_pct, levels_used, proceeds


def _depth_usdt(levels, mid: float, window_pct: float) -> float:
    if mid <= 0:
        return 0.0
    lo = mid * (1 - window_pct / 100.0)
    hi = mid * (1 + window_pct / 100.0)
    total = 0.0
    for price, qty in levels:
        p = float(price)
        q = float(qty)
        if p < lo or p > hi:
            continue
        total += p * q
    return total


# -------------------------------------------------------------------
# NEW: compute net using already fetched orderbook levels (fast path)
# -------------------------------------------------------------------
def _compute_net_from_books(
    op: GrossOpportunity,
    buy_levels,
    sell_levels,
    notional: float,
    cfg: dict,
    cache,
) -> Optional[NetOpportunity]:
    if not buy_levels or not sell_levels:
        return None

    buy_ex = op.buy_exchange
    sell_ex = op.sell_exchange
    base = op.base

    # Use OB best prices for effective spread (more realistic than stale op snapshot)
    ob_best_ask = float(buy_levels[0][0])
    ob_best_bid = float(sell_levels[0][0])
    buy_ask = ob_best_ask
    sell_bid = ob_best_bid
    effective_gross_spread_pct = ((sell_bid - buy_ask) / buy_ask) * 100.0 if buy_ask > 0 else 0.0
    drift_buy_pct = abs(ob_best_ask - op.buy_ask) / op.buy_ask * 100.0 if op.buy_ask > 0 else 999.0
    drift_sell_pct = abs(ob_best_bid - op.sell_bid) / op.sell_bid * 100.0 if op.sell_bid > 0 else 999.0
    drift_max = float(cfg["scanning"].get("max_ob_drift_pct", 0.15))
    if drift_buy_pct > drift_max or drift_sell_pct > drift_max:
        return None

    buy_vwap, qty_base, buy_fill_pct, buy_levels_used, buy_filled_usdt = _fill_buy_notional(buy_levels, notional)
    if buy_vwap is None or qty_base <= 0:
        return None

    sell_vwap, sell_fill_pct, sell_levels_used, sell_filled_usdt = _fill_sell_qty(sell_levels, qty_base)
    if sell_vwap is None:
        return None

    depth_fill_pct = min(buy_fill_pct, sell_fill_pct)

    raw_slip_buy = ((buy_vwap - buy_ask) / buy_ask) * 100.0
    raw_slip_sell = ((sell_bid - sell_vwap) / sell_bid) * 100.0
    slip_buy_pct = max(0.0, raw_slip_buy)
    slip_sell_pct = max(0.0, raw_slip_sell)

    fee_mode = cfg.get("risk", {}).get("fee_mode", "taker")
    fee_key = "maker_fee_pct" if fee_mode == "maker" else "taker_fee_pct"
    buy_fee_raw = cfg["exchanges"][buy_ex].get(fee_key, cfg["exchanges"][buy_ex].get("taker_fee_pct"))
    sell_fee_raw = cfg["exchanges"][sell_ex].get(fee_key, cfg["exchanges"][sell_ex].get("taker_fee_pct"))
    fee_buy_pct = _rate_normalize(buy_fee_raw) * 100.0
    fee_sell_pct = _rate_normalize(sell_fee_raw) * 100.0

    # Withdraw fee logic (kept same as your current)
    withdraw_fee_usdt = 0.0
    flags = []
    fee_source = "cached"
    fee_chain = ""
    fee_map = cache.get("withdraw_fees") or {}
    assume_inventory = bool(cfg.get("risk", {}).get("assume_inventory"))

    if assume_inventory:
        withdraw_fee_usdt = 0.0
        fee_source = "inventory"
        fee_chain = ""
        fee_map = {}

    ex_map = fee_map.get(buy_ex, {})
    coin_map = ex_map.get(base, {})
    prefer_min = bool(cfg["withdraw_fees"].get("prefer_min_chain", True))

    if isinstance(coin_map, dict) and coin_map:
        entries = []
        for chain, val in coin_map.items():
            if isinstance(val, dict):
                fee_val = val.get("fee")
                unit = val.get("unit", "coin")
            else:
                fee_val = val
                unit = "coin"
            try:
                fee_num = float(fee_val)
            except Exception:
                continue
            if unit == "coin":
                fee_usdt = fee_num * buy_ask if buy_ask > 0 else 0.0
                source = "cached_coin_fee"
            else:
                fee_usdt = fee_num
                source = "cached"
            entries.append((chain, fee_usdt, source))

        if entries:
            if prefer_min:
                best_chain, best_fee, source = min(entries, key=lambda x: x[1])
                fee_source = source
            else:
                best_chain, best_fee, source = sorted(entries, key=lambda x: x[0])[0]
                fee_source = "cached_nonmin"
            withdraw_fee_usdt = best_fee
            fee_chain = str(best_chain)
        else:
            coin_map = {}
    elif isinstance(coin_map, (int, float)):
        withdraw_fee_usdt = float(coin_map)
        fee_source = "legacy_cached"
    elif isinstance(fee_map.get(base), (int, float)):
        withdraw_fee_usdt = float(fee_map.get(base))
        fee_source = "legacy_cached"

    if withdraw_fee_usdt <= 0 and not assume_inventory:
        if cfg["withdraw_fees"].get("allow_unknown", True):
            flags.append("FEE_UNKNOWN")
            fee_source = "unknown_penalty"
            pen_pct = cfg["withdraw_fees"].get("unknown_fee_penalty_pct")
            min_fee = cfg["withdraw_fees"].get("unknown_fee_min_usdt")
            max_fee = cfg["withdraw_fees"].get("unknown_fee_max_usdt")
            legacy = cfg["withdraw_fees"].get("unknown_fee_penalty")
            if pen_pct is None and min_fee is None and max_fee is None and legacy is not None:
                pen_pct = 0.0
                min_fee = legacy
                max_fee = legacy
            pen_pct = float(pen_pct if pen_pct is not None else 0.15) / 100.0
            min_fee = float(min_fee if min_fee is not None else 0.05)
            max_fee = float(max_fee if max_fee is not None else 1.00)
            computed_fee = notional * pen_pct
            withdraw_fee_usdt = max(min_fee, min(max_fee, computed_fee))
        else:
            return None

    buy_cost_quote = buy_filled_usdt
    executed_qty_base = qty_base
    sell_proceeds_quote = sell_filled_usdt

    buy_fee_usdt = buy_cost_quote * (fee_buy_pct / 100.0)
    sell_fee_usdt = sell_proceeds_quote * (fee_sell_pct / 100.0)
    fee_total_usdt = buy_fee_usdt + sell_fee_usdt

    # Slippage in USDT using ideal-vs-actual (your current approach)
    ideal_buy_cost_quote = executed_qty_base * buy_ask
    ideal_sell_proceeds_quote = executed_qty_base * sell_bid
    buy_slip_usdt = max(0.0, buy_cost_quote - ideal_buy_cost_quote)
    sell_slip_usdt = max(0.0, ideal_sell_proceeds_quote - sell_proceeds_quote)
    slip_total_usdt = buy_slip_usdt + sell_slip_usdt
    total_slippage_pct = (slip_total_usdt / notional) * 100.0 if notional > 0 else 0.0

    slip_cap = cfg["slippage"].get("max_slippage_cap_pct")
    if slip_cap is not None:
        try:
            cap_pct = float(slip_cap)
            cap_usdt = notional * cap_pct / 100.0
            slip_total_usdt = min(slip_total_usdt, cap_usdt)
            total_slippage_pct = (slip_total_usdt / notional) * 100.0 if notional > 0 else 0.0
        except Exception:
            pass

    net_before_withdraw = (sell_proceeds_quote - sell_fee_usdt) - (buy_cost_quote + buy_fee_usdt)
    net_profit = net_before_withdraw - withdraw_fee_usdt
    net_pct = (net_profit / notional) * 100.0 if notional > 0 else 0.0

    gross_usdt = notional * (effective_gross_spread_pct / 100.0)
    withdraw_ratio_pct = (withdraw_fee_usdt / notional) * 100.0 if notional > 0 else 0.0
    required_gross_pct = (fee_buy_pct + fee_sell_pct) + total_slippage_pct + withdraw_ratio_pct
    headroom_pct = effective_gross_spread_pct - required_gross_pct

    depth_window = cfg["slippage"]["depth_window_pct"]
    buy_mid = (buy_ask + buy_vwap) / 2.0
    sell_mid = (sell_bid + sell_vwap) / 2.0
    buy_depth = _depth_usdt(buy_levels, buy_mid, depth_window)
    sell_depth = _depth_usdt(sell_levels, sell_mid, depth_window)

    if buy_depth < cfg["risk"]["min_orderbook_depth_usdt"]:
        flags.append("LOW_DEPTH_WARN")
    if sell_depth < cfg["risk"]["min_orderbook_depth_usdt"]:
        flags.append("LOW_DEPTH_WARN")
    if depth_fill_pct < 1.0:
        flags.append("INSUFFICIENT_DEPTH")

    buy_inside = (
        ((op.buy_ask - op.buy_bid) / ((op.buy_ask + op.buy_bid) / 2.0)) * 100.0
        if (op.buy_ask + op.buy_bid) > 0
        else 0.0
    )
    sell_inside = (
        ((op.sell_ask - op.sell_bid) / ((op.sell_ask + op.sell_bid) / 2.0)) * 100.0
        if (op.sell_ask + op.sell_bid) > 0
        else 0.0
    )

    return NetOpportunity(
        base=op.base,
        quote=op.quote,
        symbol=op.symbol,
        buy_exchange=buy_ex,
        sell_exchange=sell_ex,
        buy_bid=op.buy_bid,
        buy_ask=op.buy_ask,
        sell_bid=op.sell_bid,
        sell_ask=op.sell_ask,
        notional_usdt=float(notional),
        gross_spread_pct=effective_gross_spread_pct,
        buy_inside_spread_pct=buy_inside,
        sell_inside_spread_pct=sell_inside,
        buy_fee_pct=fee_buy_pct,
        sell_fee_pct=fee_sell_pct,
        slip_buy_pct=slip_buy_pct,
        slip_sell_pct=slip_sell_pct,
        total_slippage_pct=total_slippage_pct,
        gross_usdt=gross_usdt,
        fee_total_usdt=fee_total_usdt,
        slip_total_usdt=slip_total_usdt,
        buy_best_ask=buy_ask,
        buy_avg_price=buy_vwap,
        buy_levels_used=buy_levels_used,
        buy_filled_usdt=buy_filled_usdt,
        buy_fill_pct=buy_fill_pct,
        buy_slip_pct=slip_buy_pct,
        sell_best_bid=sell_bid,
        sell_avg_price=sell_vwap,
        sell_levels_used=sell_levels_used,
        sell_filled_usdt=sell_filled_usdt,
        sell_fill_pct=sell_fill_pct,
        sell_slip_pct=slip_sell_pct,
        buy_depth_usdt=buy_depth,
        sell_depth_usdt=sell_depth,
        depth_fill_pct=depth_fill_pct,
        buy_volume_usdt=op.buy_volume_usdt,
        sell_volume_usdt=op.sell_volume_usdt,
        buy_age_ms=op.buy_age_ms,
        sell_age_ms=op.sell_age_ms,
        withdraw_fee_usdt=withdraw_fee_usdt,
        withdraw_ratio_pct=withdraw_ratio_pct,
        required_gross_pct=required_gross_pct,
        headroom_pct=headroom_pct,
        fee_source=fee_source,
        fee_chain=fee_chain,
        net_profit_usdt=net_profit,
        net_profit_pct=net_pct,
        net_before_withdraw_usdt=net_before_withdraw,
        flags=flags,
    )


async def compute_net_opportunity(
    op: GrossOpportunity,
    connectors: Dict[str, object],
    cfg: dict,
    cache,
    notional_override: Optional[float] = None,
) -> Optional[NetOpportunity]:
    notional = float(notional_override) if notional_override is not None else float(cfg["risk"]["target_notional_usdt"])

    buy_ex = op.buy_exchange
    sell_ex = op.sell_exchange
    base = op.base
    quote = op.quote
    buy_symbol = exchange_symbol(buy_ex, base, quote)
    sell_symbol = exchange_symbol(sell_ex, base, quote)

    depth_limit = int(cfg["slippage"].get("orderbook_depth_limit", cfg["slippage"]["depth_levels"]))
    buy_book = await connectors[buy_ex].fetch_orderbook(buy_symbol, limit=depth_limit)
    sell_book = await connectors[sell_ex].fetch_orderbook(sell_symbol, limit=depth_limit)
    if not buy_book or buy_book.get("error"):
        raise RuntimeError("REQUEST_FAILED")
    if not sell_book or sell_book.get("error"):
        raise RuntimeError("REQUEST_FAILED")

    buy_levels = buy_book.get("asks", [])
    sell_levels = sell_book.get("bids", [])
    return _compute_net_from_books(op, buy_levels, sell_levels, notional, cfg, cache)


async def compute_best_net_opportunity(
    op: GrossOpportunity,
    connectors: Dict[str, object],
    cfg: dict,
    cache,
) -> Optional[NetOpportunity]:
    # grid (safe defaults)
    notionals = cfg.get("risk", {}).get("notional_grid_usdt", [50, 100, 250, 500, 1000])
    grid: List[float] = [float(x) for x in notionals if x is not None]

    buy_ex = op.buy_exchange
    sell_ex = op.sell_exchange
    base = op.base
    quote = op.quote
    buy_symbol = exchange_symbol(buy_ex, base, quote)
    sell_symbol = exchange_symbol(sell_ex, base, quote)

    # Fetch books ONCE (huge speedup)
    depth_limit = int(cfg["slippage"].get("orderbook_depth_limit", cfg["slippage"]["depth_levels"]))
    buy_book = await connectors[buy_ex].fetch_orderbook(buy_symbol, limit=depth_limit)
    sell_book = await connectors[sell_ex].fetch_orderbook(sell_symbol, limit=depth_limit)
    if not buy_book or buy_book.get("error"):
        raise RuntimeError("REQUEST_FAILED")
    if not sell_book or sell_book.get("error"):
        raise RuntimeError("REQUEST_FAILED")
    buy_levels = buy_book.get("asks", [])
    sell_levels = sell_book.get("bids", [])
    if not buy_levels or not sell_levels:
        return None

    best: Optional[NetOpportunity] = None

    for n in grid:
        net = _compute_net_from_books(op, buy_levels, sell_levels, float(n), cfg, cache)
        if not net:
            continue
        if net.depth_fill_pct < 1.0:
            continue
        if best is None or net.net_profit_usdt > best.net_profit_usdt:
            best = net
        if net.headroom_pct < -0.15 and n >= 250:
            break

    return best
