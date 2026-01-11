from decimal import Decimal
from itertools import permutations
from typing import Dict, List
from config.loader import load_config, d


def find_opportunities(prices: Dict[str, Dict[str, dict]], trade_size_usd: Decimal = None) -> List[dict]:
    """Scan prices mapping and produce candidate arbitrage opportunities.

    prices: {
      'XRPUSDT': {'binance': {...}, 'kucoin': {...}, 'bybit': {...}},
      ...
    }
    Returns a list of opportunity dicts with keys used by downstream modules.
    """
    cfg = load_config()
    default_trade = d(cfg.get('TRADE_DEFAULT_SIZE_USD', 12000))
    trade_size = trade_size_usd or default_trade

    opportunities = []

    for symbol, exch_map in prices.items():
        exchanges = list(exch_map.keys())
        # need at least two exchanges to form a route
        if len(exchanges) < 2:
            continue

        # examine all buy/sell permutations
        for buy_ex, sell_ex in permutations(exchanges, 2):
            buy_data = exch_map.get(buy_ex)
            sell_data = exch_map.get(sell_ex)
            if not buy_data or not sell_data:
                continue

            try:
                buy_price = Decimal(str(buy_data.get('ask') or buy_data.get('last')))
                sell_price = Decimal(str(sell_data.get('bid') or sell_data.get('last')))
            except Exception:
                continue

            if buy_price <= 0:
                continue

            gross_spread_pct = (sell_price - buy_price) / buy_price * Decimal(100)

            op = {
                'symbol': symbol,
                'base': symbol.replace('USDT','').replace('/USDT',''),
                'buy_exchange': buy_ex,
                'sell_exchange': sell_ex,
                'buy_price': buy_price,
                'sell_price': sell_price,
                'gross_spread_pct': gross_spread_pct,
                'trade_size_usd': trade_size,
                'buy_data': buy_data,
                'sell_data': sell_data,
            }

            opportunities.append(op)

    return opportunities
