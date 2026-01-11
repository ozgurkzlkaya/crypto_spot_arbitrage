from dataclasses import dataclass, field
from typing import Set


@dataclass
class ExecutorConfig:
    majors: Set[str] = field(default_factory=lambda: {"BTC", "ETH", "SOL", "XRP", "BNB"})
    price_pad_major: float = 0.0002
    price_pad_other: float = 0.0008
    vwap_slip_major: float = 0.0005
    vwap_slip_other: float = 0.0015
    depth_mult_major: float = 2.0
    depth_mult_other: float = 3.0
    order_timeout_s: int = 60
    cooldown_major_s: int = 10
    cooldown_other_s: int = 30
    cooldown_fail_s: int = 60
    circuit_fail_streak: int = 5
    circuit_pause_s: int = 120
    max_loss_usd_major: float = 5.0
    max_loss_usd_other: float = 10.0
    fees_buffer: float = 0.002
    trade_usd: float = 100.0
    scanner_threshold_bps_major: float = 0.00015
    scanner_threshold_bps_other: float = 0.00030
