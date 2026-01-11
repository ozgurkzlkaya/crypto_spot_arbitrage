from decimal import Decimal
from typing import Dict
from config.loader import load_config, d


def compute_depth_usd_from_orderbook(orderbook: Dict, levels: int = 20) -> Decimal:
    if not orderbook:
        return Decimal(0)
    bids = orderbook.get('bids', [])[:levels]
    asks = orderbook.get('asks', [])[:levels]
    bid_depth = Decimal(0)
    ask_depth = Decimal(0)
    for p, q in bids:
        bid_depth += d(p) * d(q)
    for p, q in asks:
        ask_depth += d(p) * d(q)
    return min(bid_depth, ask_depth)


def validate_liquidity(opportunity: Dict) -> Dict:
    """Validate orderbook liquidity for an opportunity.

    Returns dict with keys: liquidity_depth_usd (Decimal), supports_trade (bool)
    """
    cfg = load_config()
    min_depth = d(cfg.get('ORDERBOOK_MIN_DEPTH_USD', 10000))
    min_trade = d(cfg.get('MIN_TRADE_SIZE_USD', 3000))

    buy_data = opportunity.get('buy_data', {})
    sell_data = opportunity.get('sell_data', {})

    # Prefer raw orderbook if available
    buy_ob = buy_data.get('orderbook') or buy_data.get('orderbook_raw')
    sell_ob = sell_data.get('orderbook') or sell_data.get('orderbook_raw')

    depth_buy = compute_depth_usd_from_orderbook(buy_ob) if buy_ob else d(buy_data.get('orderbook_depth_usdt') or 0)
    depth_sell = compute_depth_usd_from_orderbook(sell_ob) if sell_ob else d(sell_data.get('orderbook_depth_usdt') or 0)

    liquidity_depth = min(d(depth_buy), d(depth_sell))

    # supports trade if depth >= min_depth OR min_trade <= depth
    supports = (liquidity_depth >= min_depth) or (liquidity_depth >= min_trade)

    return {
        'liquidity_depth_usd': liquidity_depth,
        'supports_trade': bool(supports)
    }
