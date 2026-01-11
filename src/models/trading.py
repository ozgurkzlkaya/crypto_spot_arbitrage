from dataclasses import dataclass
from typing import Any, Optional

STATUS_NEW = "NEW"
STATUS_PARTIALLY_FILLED = "PARTIALLY_FILLED"
STATUS_FILLED = "FILLED"
STATUS_CANCELED = "CANCELED"
STATUS_REJECTED = "REJECTED"
STATUS_EXPIRED = "EXPIRED"

REASON_STALE_BOOK = "STALE_BOOK"
REASON_NO_BOOK = "NO_BOOK"
REASON_NO_BALANCE = "NO_BALANCE"
REASON_NO_INVENTORY = "NO_INVENTORY"
REASON_MIN_NOTIONAL = "MIN_NOTIONAL"
REASON_VWAP_SLIPPAGE = "VWAP_SLIPPAGE"
REASON_TOPQTY_LOW = "TOPQTY_LOW"
REASON_BUY_TIMEOUT = "BUY_TIMEOUT"
REASON_SELL_TIMEOUT = "SELL_TIMEOUT"
REASON_RISK_OFF_DONE = "RISK_OFF_DONE"
REASON_MAX_LOSS_GUARD = "MAX_LOSS_GUARD"


@dataclass
class OrderRequest:
    exchange: str
    symbol: str
    side: str
    qty: float
    price: float
    tif: str
    client_id: str
    reduce_only: bool = False


@dataclass
class OrderResult:
    order_id: str
    status: str
    filled_qty: float
    avg_price: float
    raw: Any


@dataclass
class OrderStatus:
    order_id: str
    status: str
    filled_qty: float
    remaining_qty: float
    avg_price: float
    raw: Any


@dataclass
class Opportunity:
    base: str
    direction: str
    buy_exchange: str
    sell_exchange: str
    buy_ask: float
    sell_bid: float
    best_spread: float
    reference_price: float
    net_profit_est: float
    ts: float


@dataclass
class ExecReport:
    base: str
    direction: str
    status: str
    reason: str
    buy_filled: float
    sell_filled: float
    pnl_est: float
    duration_ms: int
