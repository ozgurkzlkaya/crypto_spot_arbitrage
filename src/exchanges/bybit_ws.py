"""
Bybit WebSocket Handler
Provides WebSocket connection management for Bybit orderbook streaming
"""
import asyncio
import logging
from typing import Optional, Dict, Any, Callable, List
import json
from uuid import uuid4

logger = logging.getLogger(__name__)


class BybitWebSocket:
    """Bybit WebSocket handler for orderbook updates"""
    
    def __init__(self):
        self.ws = None
        self.subscriptions: set = set()
        self.message_callback: Optional[Callable] = None
        self.base_url = "wss://stream.bybit.com/v5/public/spot"
        self._pending_acks: Dict[str, asyncio.Future] = {}
        self._ack_lock = asyncio.Lock()
    
    async def connect(self) -> Optional[Any]:
        """
        Connect to Bybit WebSocket
        Returns: WebSocket connection object or None if failed
        """
        try:
            import websockets
            import ssl
            
            ssl_context = ssl.create_default_context()
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE
            
            self.ws = await websockets.connect(
                self.base_url,
                ping_interval=20,
                ping_timeout=10,
                ssl=ssl_context,
                open_timeout=10,
                close_timeout=10
            )
            logger.info("[BybitWS] Connected successfully")
            return self.ws
            
        except Exception as e:
            logger.warning(f"[BybitWS] Connection failed: {e}")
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
            norm_symbol = symbol.upper()
            topic = f"orderbook.50.{norm_symbol}"
            req_id = uuid4().hex
            msg = {
                "op": "subscribe",
                "args": [topic],
                "req_id": req_id,
            }
            future = await self._register_ack(req_id)
            await self.ws.send(json.dumps(msg))
            try:
                await asyncio.wait_for(future, timeout=3.0)
                self.subscriptions.add(norm_symbol)
                logger.debug(f"[BybitWS] Subscribed to {norm_symbol}")
                return True
            except asyncio.TimeoutError:
                await self._remove_ack(req_id)
                return False
            except Exception:
                await self._remove_ack(req_id)
                return False
        except Exception as e:
            logger.warning(f"[BybitWS] Subscribe failed for {symbol}: {e}")
            return False

    async def subscribe_many(self, symbols: List[str]) -> bool:
        """Subscribe to multiple symbols in a single request."""
        if not self.ws:
            return False
        if not symbols:
            return False
        try:
            topics = [f"orderbook.50.{symbol.upper()}" for symbol in symbols]
            req_id = uuid4().hex
            msg = {
                "op": "subscribe",
                "args": topics,
                "req_id": req_id,
            }
            future = await self._register_ack(req_id)
            await self.ws.send(json.dumps(msg))
            try:
                await asyncio.wait_for(future, timeout=3.0)
                self.subscriptions.update([s.upper() for s in symbols])
                logger.debug(f"[BybitWS] Subscribed to {len(symbols)} symbols (batch)")
                return True
            except asyncio.TimeoutError:
                await self._remove_ack(req_id)
                return False
            except Exception:
                await self._remove_ack(req_id)
                return False
        except Exception as e:
            logger.warning(f"[BybitWS] Batch subscribe failed: {e}")
            return False

    async def _register_ack(self, req_id: str) -> asyncio.Future:
        async with self._ack_lock:
            loop = asyncio.get_running_loop()
            fut = loop.create_future()
            self._pending_acks[req_id] = fut
            return fut

    async def _remove_ack(self, req_id: str) -> None:
        async with self._ack_lock:
            self._pending_acks.pop(req_id, None)

    async def handle_payload(self, payload: Dict[str, Any]) -> bool:
        """Handle Bybit control messages. Returns True if handled."""
        if not isinstance(payload, dict):
            return False
        op = payload.get("op")
        if op == "subscribe":
            req_id = payload.get("req_id")
            success = payload.get("success")
            async with self._ack_lock:
                fut = self._pending_acks.pop(req_id, None)
            if fut and not fut.done():
                if success is True:
                    fut.set_result(True)
                else:
                    fut.set_exception(RuntimeError(str(payload.get("ret_msg"))))
            return True
        if payload.get("type") in ("pong", "ping"):
            return True
        return False
    
    async def disconnect(self) -> None:
        """Disconnect WebSocket"""
        try:
            if self.ws:
                await self.ws.close()
                logger.info("[BybitWS] Disconnected")
        except Exception as e:
            logger.warning(f"[BybitWS] Disconnect error: {e}")
        finally:
            self.ws = None
            async def _drain():
                async with self._ack_lock:
                    for _, fut in self._pending_acks.items():
                        if not fut.done():
                            fut.set_exception(RuntimeError("Bybit WS disconnected"))
                    self._pending_acks.clear()
            try:
                await _drain()
            except Exception:
                pass


# Module-level async connect function
_bybit_ws_instance: Optional[BybitWebSocket] = None


async def connect() -> Optional[Any]:
    """
    Module-level async function to connect to Bybit WebSocket
    Creates a module-level instance if needed
    
    Returns:
        WebSocket connection object or None if connection failed
        Never raises exceptions
    """
    global _bybit_ws_instance
    try:
        if _bybit_ws_instance is None:
            _bybit_ws_instance = BybitWebSocket()
        
        connection = await _bybit_ws_instance.connect()
        return connection
    
    except Exception as e:
        logger.error(f"[BybitWS] Module connect() failed: {e}")
        return None


async def subscribe(symbol: str) -> bool:
    """
    Module-level async function to subscribe to Bybit orderbook updates
    
    Args:
        symbol: Trading pair (e.g., 'BTCUSDT')
    
    Returns:
        True if successful, False otherwise
        Never raises exceptions
    """
    global _bybit_ws_instance
    try:
        if _bybit_ws_instance is None:
            logger.warning("[BybitWS] Not connected, call connect() first")
            return False
        
        return await _bybit_ws_instance.subscribe(symbol)
    
    except Exception as e:
        logger.error(f"[BybitWS] Module subscribe() failed: {e}")
        return False


async def subscribe_many(symbols: List[str]) -> bool:
    """
    Module-level async function to subscribe to multiple Bybit orderbook streams.
    Returns True if the request is sent successfully.
    """
    global _bybit_ws_instance
    try:
        if _bybit_ws_instance is None:
            logger.warning("[BybitWS] Not connected, call connect() first")
            return False
        return await _bybit_ws_instance.subscribe_many(symbols)
    except Exception as e:
        logger.error(f"[BybitWS] Module subscribe_many() failed: {e}")
        return False


async def disconnect() -> None:
    """
    Module-level async function to disconnect from Bybit WebSocket
    Never raises exceptions
    """
    global _bybit_ws_instance
    try:
        if _bybit_ws_instance:
            await _bybit_ws_instance.disconnect()
            _bybit_ws_instance = None
    
    except Exception as e:
        logger.error(f"[BybitWS] Module disconnect() failed: {e}")

