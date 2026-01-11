import logging
from prometheus_client import Gauge, Counter, Summary, start_http_server

logger = logging.getLogger(__name__)

# Global metric handles (lazy init)
current_mode_gauge = None
avg_profit_gauge = None
success_rate_gauge = None
avg_latency_ms_gauge = None
active_pairs_gauge = None
cross_arb_attempts_total = None
cross_arb_success_total = None
cross_arb_fail_total = None
execution_latency = None

_INITIALIZED = False

def init_metrics():
    global _INITIALIZED
    global current_mode_gauge, avg_profit_gauge, success_rate_gauge, avg_latency_ms_gauge, active_pairs_gauge
    global cross_arb_attempts_total, cross_arb_success_total, cross_arb_fail_total, execution_latency
    if _INITIALIZED:
        return
    # Gauges
    current_mode_gauge = Gauge('current_mode', 'Active arbitrage mode', ['mode'])
    # Performance gauges
    avg_profit_gauge = Gauge('avg_profit', 'Average profit per trade (USDT)')
    success_rate_gauge = Gauge('success_rate', 'Success rate 0-1')
    avg_latency_ms_gauge = Gauge('avg_latency_ms', 'Average execution latency (ms)')
    active_pairs_gauge = Gauge('active_pairs', 'Number of active pairs')

    # Initialize labels
    current_mode_gauge.labels(mode='triangle').set(0)
    current_mode_gauge.labels(mode='cross').set(0)

    # Counters
    cross_arb_attempts_total = Counter('cross_arb_attempts_total', 'Cross-exchange attempts')
    cross_arb_success_total = Counter('cross_arb_success_total', 'Cross-exchange successes')
    cross_arb_fail_total = Counter('cross_arb_fail_total', 'Cross-exchange failures')
    execution_latency = Summary('execution_latency_seconds', 'Order execution latency')
    _INITIALIZED = True


def start_metrics_server(port: int = 8000) -> None:
    try:
        init_metrics()
        start_http_server(port)
        logger.info(f"[OK] Prometheus metrics server started on port {port}")
    except Exception as e:
        logger.warning(f"[WARN] Failed to start Prometheus server: {e}")


def set_current_mode(mode: str) -> None:
    try:
        if not _INITIALIZED:
            init_metrics()
        current_mode_gauge.labels(mode='triangle').set(1 if mode == 'triangle' else 0)
        current_mode_gauge.labels(mode='cross').set(1 if mode == 'cross' else 0)
    except Exception:
        pass


def update_performance_metrics(avg_profit: float = None,
                               success_rate: float = None,
                               avg_latency_ms: float = None,
                               active_pairs: int = None) -> None:
    try:
        if not _INITIALIZED:
            init_metrics()
        if avg_profit is not None:
            avg_profit_gauge.set(avg_profit)
        if success_rate is not None:
            success_rate_gauge.set(success_rate)
        if avg_latency_ms is not None:
            avg_latency_ms_gauge.set(avg_latency_ms)
        if active_pairs is not None:
            active_pairs_gauge.set(active_pairs)
    except Exception:
        pass


