from decimal import Decimal
from typing import List


def _fmt_price(v: Decimal) -> str:
    return f"${v:.6f}" if v < 1 else f"${v:.2f}"


def _fmt_usd(v: Decimal) -> str:
    return f"${v:,.2f}"


def _fmt_pct(v: Decimal) -> str:
    return f"{v:.2f}%"


def print_opportunity(op: dict):
    coin = op.get('base') or op.get('symbol')
    route = f"{op.get('buy_exchange')} → {op.get('sell_exchange')}"
    buy_price = op.get('buy_price')
    sell_price = op.get('sell_price')
    gross = op.get('gross_spread_pct')
    total_costs = op.get('total_costs_pct')
    net = op.get('net_profit_pct')
    trade_size = op.get('trade_size_usd')
    network = op.get('network') or op.get('preferred_network') or 'N/A'
    transfer_fee = op.get('transfer_fee_usd')
    liquidity = op.get('liquidity_depth_usd')
    score = op.get('score')
    status = op.get('status','EXECUTABLE' if (net and net > 0) else 'REJECTED')

    print(f"Coin: {coin}")
    print(f"Route: {route}")
    print(f"Buy:  {op.get('buy_exchange')} Ask  {_fmt_price(Decimal(buy_price))}")
    print(f"Sell: {op.get('sell_exchange')}  Bid  {_fmt_price(Decimal(sell_price))}")
    print(f"Gross Spread: {_fmt_pct(Decimal(gross))}")
    print(f"Total Costs: {_fmt_pct(Decimal(total_costs))}")
    print(f"Net Profit: {_fmt_pct(Decimal(net))}")
    print(f"Trade Size: {_fmt_usd(Decimal(trade_size))}")
    print(f"Network: {network}")
    print(f"Transfer Fee: {_fmt_usd(Decimal(transfer_fee))}")
    print(f"Liquidity Depth: {_fmt_usd(Decimal(liquidity))} (Top 20 levels)")
    print(f"Score: {score}/10")
    print(f"Status: {status}")
    print("----------------------------------")


def print_top_lists(top10: List[dict], top3: List[dict]):
    print("\n=== TOP 10 OPPORTUNITIES ===")
    for op in top10:
        print_opportunity(op)

    print("\n=== TOP 3 (BY NET PROFIT) ===")
    for op in top3:
        print_opportunity(op)
