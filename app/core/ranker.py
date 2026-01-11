from typing import List


def rank_opportunities(opps: List, weights: dict) -> List:
    w1 = float(weights.get("w1", 1.0))
    w2 = float(weights.get("w2", 0.15))
    w3 = float(weights.get("w3", 0.9))
    w4 = float(weights.get("w4", 0.7))
    w5 = float(weights.get("w5", 0.3))

    for op in opps:
        fee_source = getattr(op, "fee_source", "")
        transfer_penalty = 1.0 if "FEE_UNKNOWN" in op.flags and fee_source != "inventory" else 0.0
        fee_source_pen = 0.15 if fee_source == "unknown_penalty" else 0.0
        low_depth_pen = 1.0 if "LOW_DEPTH_WARN" in op.flags else 0.0
        low_vol_pen = 0.5 if "LOW_VOL_WARN" in op.flags else 0.0
        wide_inside_pen = 0.5 if "WIDE_INSIDE_WARN" in op.flags else 0.0
        low_net_pen = 1.0 if "LOW_NET_WARN" in op.flags else 0.0
        unknown_fee_edge_pen = 0.35 if fee_source == "unknown_penalty" and op.net_profit_usdt < 0.10 else 0.0
        op.score = (
            w1 * op.net_profit_pct +
            w2 * op.net_profit_usdt -
            w3 * op.total_slippage_pct -
            w4 * (transfer_penalty + fee_source_pen) -
            w5 * (low_depth_pen + low_vol_pen + wide_inside_pen + low_net_pen + unknown_fee_edge_pen)
        )
    return sorted(opps, key=lambda x: x.score, reverse=True)
