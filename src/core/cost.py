from decimal import Decimal
from typing import Dict, List
from config.loader import load_config, d


def compute_taker_fee_usd(trade_size_usd: Decimal, exchange_name: str) -> Decimal:
    cfg = load_config()
    exch = cfg.get('EXCHANGES', {}).get(exchange_name, {})
    taker_pct = d(exch.get('taker_fee_pct', 0.10)) / Decimal(100)
    return (trade_size_usd * taker_pct).quantize(Decimal('0.0001'))


def compute_taker_fee_pct(exchange_name: str) -> Decimal:
    cfg = load_config()
    exch = cfg.get('EXCHANGES', {}).get(exchange_name, {})
    return d(exch.get('taker_fee_pct', 0.10))


def compute_withdrawal_cost_usd(withdrawal_fee_asset: Decimal, asset_price_usd: Decimal) -> Decimal:
    """Compute withdrawal fee in USD given asset withdrawal fee (in asset units) and asset price."""
    return (d(withdrawal_fee_asset) * d(asset_price_usd)).quantize(Decimal('0.0001'))


def estimate_slippage_pct_from_orderbook(orderbook: Dict[str, List], side: str, trade_size_usd: Decimal) -> Decimal:
    """Estimate slippage percent by simulating consuming orderbook levels.

    orderbook: {'bids': [[price,qty],...], 'asks': [[price,qty],...]} where qty is base asset.
    side: 'buy' or 'sell' (buy consumes asks)
    Returns percent value (e.g., 0.25 for 0.25%).
    """
    if not orderbook:
        return Decimal('100')

    levels = orderbook.get('asks' if side == 'buy' else 'bids', [])
    remaining = d(trade_size_usd)
    total_cost = Decimal(0)
    total_qty = Decimal(0)
    for lvl in levels:
        try:
            price = d(lvl[0])
            qty = d(lvl[1])
        except Exception:
            continue
        value = price * qty
        if remaining >= value:
            total_cost += value
            total_qty += qty
            remaining -= value
        else:
            take_qty = (remaining / price) if price > 0 else Decimal(0)
            total_cost += remaining
            total_qty += take_qty
            remaining = Decimal(0)
            break

    if total_qty == 0:
        return Decimal('100')

    vwap = total_cost / total_qty
    best_price = d(levels[0][0]) if levels else vwap
    slippage_pct = ((vwap - best_price) / best_price) * Decimal(100)
    return slippage_pct.quantize(Decimal('0.0001'))
