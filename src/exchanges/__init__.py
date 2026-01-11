"""
WebSocket handlers for different exchanges

Module-level imports for direct use:
    from src.exchanges.binance_ws import connect, subscribe, disconnect
    from src.exchanges.bybit_ws import connect, subscribe, disconnect
    from src.exchanges.kucoin_ws import connect, subscribe, disconnect

Class-based imports for more control:
    from src.exchanges.binance_ws import BinanceWebSocket
    from src.exchanges.bybit_ws import BybitWebSocket
    from src.exchanges.kucoin_ws import KuCoinWebSocket
"""
# Class imports
from .binance_ws import BinanceWebSocket
from .bybit_ws import BybitWebSocket
from .kucoin_ws import KuCoinWebSocket

# Module-level function imports for convenience
from . import binance_ws
from . import bybit_ws
from . import kucoin_ws

__all__ = [
    # Classes
    'BinanceWebSocket', 'BybitWebSocket', 'KuCoinWebSocket',
    # Module functions
    'binance_ws', 'bybit_ws', 'kucoin_ws',
    # Module-level convenience functions
    'connect', 'subscribe', 'disconnect'
]
