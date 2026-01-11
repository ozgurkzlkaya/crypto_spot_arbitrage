"""
Binance WebSocket Handler
Provides WebSocket connection management for Binance orderbook streaming
"""
import asyncio
import logging
import json
from typing import Optional, Dict, Any, Callable, List

logger = logging.getLogger(__name__)


class BinanceWebSocket:
    """Binance WebSocket handler for orderbook updates"""
    
    def __init__(self):
        self.ws = None
        self.subscriptions: set = set()
        self.message_callback: Optional[Callable] = None
    
    async def connect(self) -> Optional[Any]:
        """
        Connect to Binance WebSocket
        Returns: WebSocket connection object or None if failed
        """
        try:
            import websockets
            import ssl
            
            ssl_context = ssl.create_default_context()
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE
            
            self.ws = await websockets.connect(
                "wss://stream.binance.com:9443/ws",
                ping_interval=20,
                ping_timeout=10,
                ssl=ssl_context,
                open_timeout=10,
                close_timeout=10
            )
            logger.info("[BinanceWS] Connected successfully")
            return self.ws
            
        except Exception as e:
            logger.warning(f"[BinanceWS] Connection failed: {e}")
            return None
    
    async def subscribe(self, symbol: str) -> bool:
        """
        Subscribe to orderbook updates for a symbol
        Args:
            symbol: Trading pair (e.g., 'BTCUSDT')
        Returns:
            True if successful, False otherwise
        """
        if not self.ws:
            return False
        
        try:
            stream = f"{symbol.lower()}@depth"
            msg = {"method": "SUBSCRIBE", "params": [stream], "id": id(symbol)}
            await self.ws.send(json.dumps(msg))
            self.subscriptions.add(symbol)
            logger.debug(f"[BinanceWS] Subscribed to {symbol}")
            return True
        except Exception as e:
            logger.warning(f"[BinanceWS] Subscribe failed for {symbol}: {e}")
            return False

    async def subscribe_many(self, symbols: List[str]) -> int:
        """Subscribe to multiple symbols in a single request."""
        if not self.ws:
            return 0
        if not symbols:
            return 0
        try:
            streams = [f"{symbol.lower()}@depth" for symbol in symbols]
            msg = {"method": "SUBSCRIBE", "params": streams, "id": id(tuple(symbols))}
            await self.ws.send(json.dumps(msg))
            self.subscriptions.update(symbols)
            logger.debug(f"[BinanceWS] Subscribed to {len(symbols)} symbols (batch)")
            return len(symbols)
        except Exception as e:
            logger.warning(f"[BinanceWS] Batch subscribe failed: {e}")
            return 0
    
    async def disconnect(self) -> None:
        """Disconnect WebSocket"""
        try:
            if self.ws:
                await self.ws.close()
                logger.info("[BinanceWS] Disconnected")
        except Exception as e:
            logger.warning(f"[BinanceWS] Disconnect error: {e}")
        finally:
            self.ws = None


# Module-level async connect function
_binance_ws_instance: Optional[BinanceWebSocket] = None


async def connect() -> Optional[Any]:
    """
    Module-level async function to connect to Binance WebSocket
    Creates a module-level instance if needed
    
    Returns:
        WebSocket connection object or None if connection failed
        Never raises exceptions
    """
    global _binance_ws_instance
    try:
        if _binance_ws_instance is None:
            _binance_ws_instance = BinanceWebSocket()
        
        connection = await _binance_ws_instance.connect()
        return connection
    
    except Exception as e:
        logger.error(f"[BinanceWS] Module connect() failed: {e}")
        return None


async def subscribe(symbol: str) -> bool:
    """
    Module-level async function to subscribe to Binance orderbook updates
    
    Args:
        symbol: Trading pair (e.g., 'BTCUSDT')
    
    Returns:
        True if successful, False otherwise
        Never raises exceptions
    """
    global _binance_ws_instance
    try:
        if _binance_ws_instance is None:
            logger.warning("[BinanceWS] Not connected, call connect() first")
            return False
        
        return await _binance_ws_instance.subscribe(symbol)
    
    except Exception as e:
        logger.error(f"[BinanceWS] Module subscribe() failed: {e}")
        return False


async def subscribe_many(symbols: List[str]) -> int:
    """
    Module-level async function to subscribe to multiple Binance orderbook streams.
    Returns number of symbols subscribed (0 on failure).
    """
    global _binance_ws_instance
    try:
        if _binance_ws_instance is None:
            logger.warning("[BinanceWS] Not connected, call connect() first")
            return 0
        return await _binance_ws_instance.subscribe_many(symbols)
    except Exception as e:
        logger.error(f"[BinanceWS] Module subscribe_many() failed: {e}")
        return 0


async def disconnect() -> None:
    """
    Module-level async function to disconnect from Binance WebSocket
    Never raises exceptions
    """
    global _binance_ws_instance
    try:
        if _binance_ws_instance:
            await _binance_ws_instance.disconnect()
            _binance_ws_instance = None
    
    except Exception as e:
        logger.error(f"[BinanceWS] Module disconnect() failed: {e}")
