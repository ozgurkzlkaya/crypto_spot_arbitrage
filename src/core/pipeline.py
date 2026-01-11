from decimal import Decimal
from typing import List
from src.config.loader import load_config, d
from src.core.arbitrage import find_opportunities
from src.core.cost import compute_taker_fee_pct, estimate_slippage_pct_from_orderbook
from src.core.liquidity import validate_liquidity
from src.core.scoring import score_opportunity
from src.core.ui_terminal import print_top_lists
from src.core.opportunity_logger import OpportunityLogger


def process_scan_result(scan_result: dict, stream_manager=None) -> None:
    """Process scan result and generate arbitrage opportunities.

    Args:
        scan_result: dict with 'prices' mapping symbol -> exchange -> market data
        stream_manager: optional OrderbookStreamManager for live orderbook access
    """
    cfg = load_config()
    prices = scan_result.get('prices', {})

    trade_size = d(cfg['TRADE_DEFAULT_SIZE_USD'])

    opp_logger = OpportunityLogger(log_dir='logs', max_entries=5000)

    ops = find_opportunities(prices, trade_size_usd=trade_size)

    valid_ops: List[dict] = []
    for op in ops:
        fee_buy_pct = d(compute_taker_fee_pct(op['buy_exchange']))
        fee_sell_pct = d(compute_taker_fee_pct(op['sell_exchange']))

        transfer_fee_usd = d(op.get('sell_data', {}).get('withdrawal_fee_usd') or cfg['MAX_TRANSFER_FEE_USD'])

        # Try to get live orderbooks from WebSocket streams first
        buy_ob = op['buy_data'].get('orderbook_raw', {})
        sell_ob = op['sell_data'].get('orderbook_raw', {})

        if stream_manager:
            live_buy_ob = stream_manager.get_live_orderbook(op['symbol'], op['buy_exchange'])
            live_sell_ob = stream_manager.get_live_orderbook(op['symbol'], op['sell_exchange'])
            if live_buy_ob:
                buy_ob = live_buy_ob
            if live_sell_ob:
                sell_ob = live_sell_ob

        sl_buy = estimate_slippage_pct_from_orderbook(
            buy_ob, 'buy', trade_size
        )
        sl_sell = estimate_slippage_pct_from_orderbook(
            sell_ob, 'sell', trade_size
        )
        slippage_pct = max(d(sl_buy), d(sl_sell))

        withdrawal_cost_pct = (transfer_fee_usd / trade_size) * Decimal(100)

        total_costs_pct = fee_buy_pct + fee_sell_pct + withdrawal_cost_pct + slippage_pct
        net_profit_pct = d(op['gross_spread_pct']) - total_costs_pct

        op.update({
            'total_costs_pct': total_costs_pct,
            'net_profit_pct': net_profit_pct,
            'transfer_fee_usd': transfer_fee_usd,
            'slippage_pct': slippage_pct,
            'fee_buy_pct': fee_buy_pct,
            'fee_sell_pct': fee_sell_pct,
            'withdrawal_cost_pct': withdrawal_cost_pct,
        })

        liq = validate_liquidity(op)
        op.update(liq)

        if d(op['gross_spread_pct']) < d(cfg['MIN_GROSS_SPREAD']):
            continue
        if net_profit_pct < d(cfg['MIN_NET_PROFIT']):
            continue
        if not op.get('supports_trade'):
            continue

        op['score'] = float(score_opportunity(op))
        op['network'] = op.get('sell_data', {}).get('preferred_network') or 'BSC'

        valid_ops.append(op)

    top10 = sorted(valid_ops, key=lambda x: x.get('score', 0), reverse=True)[:10]
    top3 = sorted(valid_ops, key=lambda x: x.get('net_profit_pct', Decimal(0)), reverse=True)[:3]

    print_top_lists(top10, top3)

    logged = opp_logger.log_batch(valid_ops)
    if logged > 0:
        print(f"\n[LOG] {logged} fırsat kaydedildi → logs/opportunities.json\n")
