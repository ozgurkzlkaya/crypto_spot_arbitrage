from typing import Optional, Dict, Any
import time
from src.models.trading import Opportunity


def pick_best(opportunities: Dict[str, Dict]) -> Optional[Opportunity]:
    if not opportunities:
        return None
    best = None
    for op in opportunities.values():
        try:
            if time.time() - float(op.get("ts", 0)) > 5.0:
                continue
            if best is None or op.get("net_profit_est", 0.0) > best.net_profit_est:
                best = Opportunity(
                    base=op["base"],
                    direction=op["direction"],
                    buy_exchange=op["buy_exchange"],
                    sell_exchange=op["sell_exchange"],
                    buy_ask=op["buy_ask"],
                    sell_bid=op["sell_bid"],
                    best_spread=op["best_spread"],
                    reference_price=op["reference_price"],
                    net_profit_est=op["net_profit_est"],
                    ts=op["ts"],
                )
        except Exception:
            continue
    return best


def to_opportunity(best: Any) -> Optional[Opportunity]:
    if best is None:
        return None
    if isinstance(best, Opportunity):
        return best
    if not isinstance(best, dict):
        return None
    try:
        return Opportunity(
            base=best.get("base", ""),
            direction=best.get("direction", ""),
            buy_exchange=best.get("buy_exchange", ""),
            sell_exchange=best.get("sell_exchange", ""),
            buy_ask=float(best.get("buy_ask", 0.0) or 0.0),
            sell_bid=float(best.get("sell_bid", 0.0) or 0.0),
            best_spread=float(best.get("best_spread", 0.0) or 0.0),
            reference_price=float(best.get("reference_price", 0.0) or 0.0),
            net_profit_est=float(best.get("net_profit_est", 0.0) or 0.0),
            ts=float(best.get("ts", 0.0) or 0.0),
        )
    except Exception:
        return None
