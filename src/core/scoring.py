from decimal import Decimal
from typing import Dict
from config.loader import load_config, d


def _norm_netprofit(netprofit_pct: Decimal) -> Decimal:
    # Map net profit percent (0%..5%+) to 0..10
    cap = Decimal('5')
    val = min(max(netprofit_pct, Decimal(0)), cap)
    return (val / cap) * Decimal(10)


def _norm_liquidity(depth_usd: Decimal) -> Decimal:
    # Map liquidity 10k..150k to 0..10
    low = Decimal(10000)
    high = Decimal(150000)
    if depth_usd <= low:
        return Decimal(0)
    val = min(depth_usd, high)
    return ((val - low) / (high - low)) * Decimal(10)


def _norm_inverse_cost(cost_usd: Decimal) -> Decimal:
    # Map transfer cost 0..50 USD to 0..10 inverse (lower cost -> higher score)
    cap = Decimal(50)
    val = min(max(cost_usd, Decimal(0)), cap)
    inv = (cap - val) / cap
    return inv * Decimal(10)


def score_opportunity(op: Dict) -> Decimal:
    cfg = load_config()
    netprofit = d(op.get('net_profit_pct') or 0)
    liquidity = d(op.get('liquidity_depth_usd') or 0)
    transfer_fee = d(op.get('transfer_fee_usd') or 0)
    slippage = d(op.get('slippage_pct') or 0)
    # transfer speed and exchange reliability placeholders
    transfer_speed_score = d(op.get('transfer_speed_score') or 1)
    exchange_reliability = d(op.get('exchange_reliability') or 1)

    # normalize components
    np_score = _norm_netprofit(netprofit)  # 0..10
    liq_score = _norm_liquidity(liquidity)
    cost_score = _norm_inverse_cost(transfer_fee)
    # slippage inverse: lower slippage -> higher score
    slippage_score = Decimal(0)
    if slippage > 0:
        slippage_score = min((Decimal(1) / slippage) * Decimal(100), Decimal(10))
    else:
        slippage_score = Decimal(10)

    # weights per spec
    w_net = Decimal('0.35')
    w_liq = Decimal('0.25')
    w_cost = Decimal('0.15')
    w_speed = Decimal('0.10')
    w_slip = Decimal('0.10')
    w_rel = Decimal('0.05')

    raw = (np_score * w_net + liq_score * w_liq + cost_score * w_cost +
           transfer_speed_score * Decimal(10) * w_speed + slippage_score * w_slip +
           exchange_reliability * Decimal(10) * w_rel)

    # raw is on 0..10 scale approximately; clamp
    final = max(Decimal(0), min(raw, Decimal(10)))
    return final.quantize(Decimal('0.1'))
