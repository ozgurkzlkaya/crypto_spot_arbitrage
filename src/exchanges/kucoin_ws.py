"""
KuCoin WebSocket Handler
Provides WebSocket connection management for KuCoin orderbook streaming
"""
import asyncio
import logging
import time
from uuid import uuid4
from typing import Optional, Dict, Any, Callable, List
import json
import aiohttp

logger = logging.getLogger(__name__)


class KuCoinWebSocket:
    """KuCoin WebSocket handler for orderbook updates"""
    
    def __init__(self):
        self.ws = None
        self.subscriptions: set = set()
        self.message_callback: Optional[Callable] = None
        self.token = None
        self.endpoint = None
        self.ping_interval = None
        self.ping_timeout = None
        self._keepalive_task: Optional[asyncio.Task] = None
        self._pending_acks: Dict[str, asyncio.Future] = {}
        self._ack_lock = asyncio.Lock()
        self._books: Dict[str, Dict[str, Dict[float, float]]] = {}
        self._seq: Dict[str, int] = {}
        self._ready: Dict[str, bool] = {}
        self._last_update: Dict[str, float] = {}
        self._snapshot_tasks: Dict[str, asyncio.Task] = {}
        self._snapshot_lock = asyncio.Semaphore(2)
        self._cleanup_counter = 0
    
    async def get_token(self) -> Optional[str]:
        """
        Get WebSocket token from KuCoin API
        Returns: Token string or None if failed
        """
        try:
            url = "https://api.kucoin.com/api/v1/bullet-public"
            async with aiohttp.ClientSession() as session:
                async with session.post(url) as response:
                    if response.status == 200:
                        data = await response.json()
                        payload = data.get('data', {}) if isinstance(data, dict) else {}
                        token = payload.get('token')
                        servers = payload.get('instanceServers', []) or []
                        endpoint = servers[0].get('endpoint') if servers else None
                        ping_interval = servers[0].get('pingInterval') if servers else None
                        ping_timeout = servers[0].get('pingTimeout') if servers else None
                        if token and endpoint:
                            self.token = token
                            self.endpoint = endpoint
                            self.ping_interval = ping_interval
                            self.ping_timeout = ping_timeout
                            logger.info(
                                "[KuCoinWS] Token obtained (pingInterval=%s, pingTimeout=%s)",
                                ping_interval, ping_timeout
                            )
                            return token
        except Exception as e:
            logger.warning(f"[KuCoinWS] Failed to get token: {e}")
        
        return None
    
    async def connect(self) -> Optional[Any]:
        """
        Connect to KuCoin WebSocket
        Returns: WebSocket connection object or None if failed
        """
        try:
            import websockets
            import ssl
            
            if not self.token or not self.endpoint:
                await self.get_token()
            
            if not self.token or not self.endpoint:
                logger.warning("[KuCoinWS] No token/endpoint available")
                return None
            
            ssl_context = ssl.create_default_context()
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE
            
            connect_id = uuid4().hex
            ws_url = f"{self.endpoint}?token={self.token}&connectId={connect_id}"
            self.ws = await websockets.connect(
                ws_url,
                ping_interval=None,
                ping_timeout=None,
                ssl=ssl_context,
                open_timeout=10,
                close_timeout=10
            )
            logger.info("[KuCoinWS] Connected successfully")
            self._start_keepalive()
            return self.ws
            
        except Exception as e:
            logger.warning(f"[KuCoinWS] Connection failed: {e}")
            return None
    
    async def subscribe(self, symbol: str) -> bool:
        """
        Subscribe to orderbook updates for a symbol
        Args:
            symbol: Trading pair (e.g., 'BTC-USDT')
        Returns:
            True if successful, False otherwise
        """
        if not self.ws:
            return False
        
        try:
            # KuCoin uses different symbol format
            topic = f"/market/level2:{symbol}"
            msg_id = str(id(symbol))
            msg = {
                "id": msg_id,
                "type": "subscribe",
                "topic": topic,
                "response": True
            }
            await self.ws.send(json.dumps(msg))
            self.subscriptions.add(symbol)
            logger.info(f"[KuCoinWS] Subscribe sent: {topic}")

            # Wait for ack to confirm subscription
            future = await self._register_ack(msg_id)
            try:
                await asyncio.wait_for(future, timeout=12.0)
                return True
            except asyncio.TimeoutError:
                await self._remove_ack(msg_id)
                return False
        except Exception as e:
            logger.warning(f"[KuCoinWS] Subscribe failed for {symbol}: {e}")
            return False

    async def _register_ack(self, msg_id: str) -> asyncio.Future:
        async with self._ack_lock:
            loop = asyncio.get_running_loop()
            fut = loop.create_future()
            self._pending_acks[msg_id] = fut
            return fut

    async def _remove_ack(self, msg_id: str) -> None:
        async with self._ack_lock:
            self._pending_acks.pop(msg_id, None)

    async def handle_payload(self, payload: Dict[str, Any]) -> bool:
        """Handle KuCoin control messages. Returns True if handled."""
        if not isinstance(payload, dict):
            return False

        msg_type = payload.get("type")
        if msg_type == "ping":
            await self._send_pong(payload)
            return True
        if msg_type == "pong":
            return True
        if msg_type == "ack":
            msg_id = payload.get("id")
            if msg_id:
                async with self._ack_lock:
                    fut = self._pending_acks.pop(msg_id, None)
                if fut and not fut.done():
                    fut.set_result(True)
            return True
        if msg_type == "error":
            msg_id = payload.get("id")
            if msg_id:
                async with self._ack_lock:
                    fut = self._pending_acks.pop(msg_id, None)
                if fut and not fut.done():
                    fut.set_exception(RuntimeError(str(payload)))
            logger.warning(f"[KuCoinWS] Error payload: {payload}")
            return True
        if msg_type == "welcome":
            return True
        return False

    async def parse_depth(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Parse and merge KuCoin depth deltas with snapshot/sequence handling."""
        if not isinstance(msg, dict) or msg.get("type") != "message":
            return None
        data = msg.get("data")
        if not isinstance(data, dict):
            return None
        symbol = data.get("symbol")
        if not symbol:
            return None

        seq_start = data.get("sequenceStart")
        seq_end = data.get("sequenceEnd")
        if seq_start is None or seq_end is None:
            return None

        if not self._ready.get(symbol):
            ok = await self._ensure_snapshot(symbol)
            if not ok:
                return None

        last_seq = self._seq.get(symbol)
        if last_seq is not None and seq_start > last_seq + 1:
            self._ready[symbol] = False
            ok = await self._ensure_snapshot(symbol)
            if not ok:
                return None
            last_seq = self._seq.get(symbol)

        if last_seq is not None and seq_end <= last_seq:
            return None

        changes = data.get("changes", {})
        self._apply_side(symbol, changes.get("bids", []), "bids")
        self._apply_side(symbol, changes.get("asks", []), "asks")
        self._seq[symbol] = int(seq_end)
        self._last_update[symbol] = time.time()

        self._cleanup_counter += 1
        if self._cleanup_counter % 200 == 0:
            self._cleanup_cache(max_age_seconds=900)

        book = self._books.get(symbol, {})
        bids = sorted(book.get("bids", {}).items(), key=lambda x: x[0], reverse=True)[:20]
        asks = sorted(book.get("asks", {}).items(), key=lambda x: x[0])[:20]
        if not bids or not asks:
            return None

        return {
            "exchange": "kucoin",
            "symbol": symbol,
            "bids": bids,
            "asks": asks,
            "ts": data.get("time"),
        }

    async def _ensure_snapshot(self, symbol: str) -> bool:
        if self._ready.get(symbol):
            return True
        task = self._snapshot_tasks.get(symbol)
        if task:
            await task
            return self._ready.get(symbol, False)
        task = asyncio.create_task(self._fetch_snapshot(symbol))
        self._snapshot_tasks[symbol] = task
        try:
            await task
        finally:
            self._snapshot_tasks.pop(symbol, None)
        return self._ready.get(symbol, False)

    async def _fetch_snapshot(self, symbol: str) -> None:
        async with self._snapshot_lock:
            try:
                url = "https://api.kucoin.com/api/v1/market/orderbook/level2_20"
                async with aiohttp.ClientSession() as session:
                    async with session.get(url, params={"symbol": symbol}) as resp:
                        if resp.status != 200:
                            return
                        payload = await resp.json()
                data = payload.get("data", {}) if isinstance(payload, dict) else {}
                sequence = data.get("sequence")
                bids_raw = data.get("bids", [])
                asks_raw = data.get("asks", [])
                if sequence is None:
                    return

                book = {"bids": {}, "asks": {}}
                for entry in bids_raw:
                    try:
                        p = float(entry[0])
                        q = float(entry[1])
                    except Exception:
                        continue
                    if p <= 0 or q <= 0:
                        continue
                    if abs(p - 0.1) < 1e-12 or q >= 300000:
                        continue
                    book["bids"][p] = q

                for entry in asks_raw:
                    try:
                        p = float(entry[0])
                        q = float(entry[1])
                    except Exception:
                        continue
                    if p <= 0 or q <= 0:
                        continue
                    if abs(p - 0.1) < 1e-12 or q >= 300000:
                        continue
                    book["asks"][p] = q

                if not book["bids"] or not book["asks"]:
                    return

                self._books[symbol] = book
                self._seq[symbol] = int(sequence)
                self._ready[symbol] = True
                self._last_update[symbol] = time.time()
            except Exception:
                return

    def _apply_side(self, symbol: str, updates: List, side: str) -> None:
        if not updates:
            return
        book = self._books.setdefault(symbol, {"bids": {}, "asks": {}})
        side_map = book[side]
        for entry in updates:
            try:
                if len(entry) < 2:
                    continue
                p = float(entry[0])
                q = float(entry[1])
            except Exception:
                continue
            if p <= 0:
                continue
            if abs(p - 0.1) < 1e-12:
                continue
            if q <= 0:
                side_map.pop(p, None)
                continue
            if q >= 300000:
                continue
            side_map[p] = q

    def _cleanup_cache(self, max_age_seconds: int = 900) -> None:
        cutoff = time.time() - max_age_seconds
        stale = [s for s, ts in self._last_update.items() if ts < cutoff]
        for symbol in stale:
            self._books.pop(symbol, None)
            self._seq.pop(symbol, None)
            self._ready.pop(symbol, None)
            self._last_update.pop(symbol, None)

    def _start_keepalive(self) -> None:
        if self._keepalive_task and not self._keepalive_task.done():
            return
        interval_ms = self.ping_interval or 20000
        interval_s = max(1.0, (interval_ms / 1000.0) / 2.0)
        self._keepalive_task = asyncio.create_task(self._keepalive_loop(interval_s))

    async def _keepalive_loop(self, interval_s: float) -> None:
        while self.ws:
            try:
                ping_id = uuid4().hex
                await self.ws.send(json.dumps({"id": ping_id, "type": "ping"}))
            except Exception:
                return
            await asyncio.sleep(interval_s)

    async def _send_pong(self, payload: Dict[str, Any]) -> None:
        if not self.ws:
            return
        try:
            await self.ws.send(json.dumps({"id": payload.get("id"), "type": "pong"}))
        except Exception:
            pass

    async def disconnect(self) -> None:
        """Disconnect WebSocket"""
        try:
            if self.ws:
                await self.ws.close()
                logger.info("[KuCoinWS] Disconnected")
        except Exception as e:
            logger.warning(f"[KuCoinWS] Disconnect error: {e}")
        finally:
            self.ws = None
            self.token = None
            self.endpoint = None
            self.ping_interval = None
            self.ping_timeout = None
            if self._keepalive_task and not self._keepalive_task.done():
                self._keepalive_task.cancel()
            self._keepalive_task = None
            self._books.clear()
            self._seq.clear()
            self._ready.clear()
            self._last_update.clear()
            for task in self._snapshot_tasks.values():
                if not task.done():
                    task.cancel()
            self._snapshot_tasks.clear()
            async def _drain():
                async with self._ack_lock:
                    for _, fut in self._pending_acks.items():
                        if not fut.done():
                            fut.set_exception(RuntimeError("KuCoin WS disconnected"))
                    self._pending_acks.clear()
            try:
                await _drain()
            except Exception:
                pass


# Module-level async connect function
_kucoin_ws_instance: Optional[KuCoinWebSocket] = None


async def connect() -> Optional[Any]:
    """
    Module-level async function to connect to KuCoin WebSocket
    Creates a module-level instance if needed
    
    Returns:
        WebSocket connection object or None if connection failed
        Never raises exceptions
    """
    global _kucoin_ws_instance
    try:
        if _kucoin_ws_instance is None:
            _kucoin_ws_instance = KuCoinWebSocket()
        
        connection = await _kucoin_ws_instance.connect()
        return connection
    
    except Exception as e:
        logger.error(f"[KuCoinWS] Module connect() failed: {e}")
        return None


async def subscribe(symbol: str) -> bool:
    """
    Module-level async function to subscribe to KuCoin orderbook updates
    
    Args:
        symbol: Trading pair (e.g., 'BTC-USDT')
    
    Returns:
        True if successful, False otherwise
        Never raises exceptions
    """
    global _kucoin_ws_instance
    try:
        if _kucoin_ws_instance is None:
            logger.warning("[KuCoinWS] Not connected, call connect() first")
            return False
        
        return await _kucoin_ws_instance.subscribe(symbol)
    
    except Exception as e:
        logger.error(f"[KuCoinWS] Module subscribe() failed: {e}")
        return False


async def disconnect() -> None:
    """
    Module-level async function to disconnect from KuCoin WebSocket
    Never raises exceptions
    """
    global _kucoin_ws_instance
    try:
        if _kucoin_ws_instance:
            await _kucoin_ws_instance.disconnect()
            _kucoin_ws_instance = None
    
    except Exception as e:
        logger.error(f"[KuCoinWS] Module disconnect() failed: {e}")
