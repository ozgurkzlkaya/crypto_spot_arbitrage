from dataclasses import dataclass, field
from typing import List


@dataclass
class BookTop:
    bid: float
    ask: float
    bid_qty: float
    ask_qty: float
    ts: float


@dataclass
class GrossOpportunity:
    base: str
    quote: str
    symbol: str
    buy_exchange: str
    sell_exchange: str
    buy_bid: float
    buy_ask: float
    sell_bid: float
    sell_ask: float
    gross_spread_pct: float
    buy_age_ms: int
    sell_age_ms: int
    buy_volume_usdt: float
    sell_volume_usdt: float


@dataclass
class NetOpportunity:
    base: str
    quote: str
    symbol: str
    buy_exchange: str
    sell_exchange: str
    buy_bid: float
    buy_ask: float
    sell_bid: float
    sell_ask: float
    notional_usdt: float
    gross_spread_pct: float
    buy_inside_spread_pct: float
    sell_inside_spread_pct: float
    buy_fee_pct: float
    sell_fee_pct: float
    slip_buy_pct: float
    slip_sell_pct: float
    total_slippage_pct: float
    gross_usdt: float
    fee_total_usdt: float
    slip_total_usdt: float
    buy_best_ask: float
    buy_avg_price: float
    buy_levels_used: int
    buy_filled_usdt: float
    buy_fill_pct: float
    buy_slip_pct: float
    sell_best_bid: float
    sell_avg_price: float
    sell_levels_used: int
    sell_filled_usdt: float
    sell_fill_pct: float
    sell_slip_pct: float
    buy_depth_usdt: float
    sell_depth_usdt: float
    depth_fill_pct: float
    buy_volume_usdt: float
    sell_volume_usdt: float
    buy_age_ms: int
    sell_age_ms: int
    withdraw_fee_usdt: float
    net_profit_usdt: float
    net_profit_pct: float
    withdraw_ratio_pct: float = 0.0
    required_gross_pct: float = 0.0
    headroom_pct: float = 0.0
    net_before_withdraw_usdt: float = 0.0
    fee_source: str = "cached"
    fee_chain: str = ""
    decision_reason: str = ""
    flags: List[str] = field(default_factory=list)
    score: float = 0.0
