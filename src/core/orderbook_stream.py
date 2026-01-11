"""Real-time orderbook streaming via WebSocket for Binance, Bybit, KuCoin.

Features:
- Per-exchange WebSocket connection for spot USDT pairs
- In-memory orderbook cache (best 20 bids/asks per symbol)
- Auto-reconnect on connection drop
- Non-blocking async API: get_live_orderbook(symbol, exchange)
- Triggers pipeline updates on new messages
"""
import asyncio
import json
import logging
from typing import Dict, List, Optional, Callable
from decimal import Decimal
from datetime import datetime

logger = logging.getLogger(__name__)


class OrderbookStream:
    """Manages WebSocket orderbook streams for a single exchange."""

    def __init__(
        self,
        exchange_name: str,
        ws_base_url: str,
        stream_builder_func: Callable[[str], str],
        message_parser_func: Callable[[dict], tuple]
    ):
        """Initialize orderbook stream.

        Args:
            exchange_name: 'binance', 'bybit', or 'kucoin'
            ws_base_url: base WebSocket URL (without stream names)
            stream_builder_func: function(symbol) -> stream_name (for subscription)
            message_parser_func: function(msg) -> (symbol, bids, asks) or (None, None, None)
        """
        self.exchange_name = exchange_name
        self.ws_base_url = ws_base_url
        self.stream_builder = stream_builder_func
        self.message_parser = message_parser_func

        self.ws = None
        self.orderbooks: Dict[str, Dict] = {}  # symbol -> {'bids': [...], 'asks': [...], 'timestamp': ...}
        self.subscribed_symbols: List[str] = []
        self.running = False
        self.reconnect_delay = 1.0  # exponential backoff
        self.max_reconnect_delay = 30.0
        self.on_update_callback: Optional[Callable] = None
        self.subscribe_mode = False
        self.subscribe_message_builder: Optional[Callable[[List[str]], List[dict]]] = None
        self.get_ws_url_func: Optional[Callable[[], str]] = None

        logger.info(f"OrderbookStream initialized for {exchange_name}")

    def set_update_callback(self, callback: Callable):
        """Set callback to be called on each orderbook update."""
        self.on_update_callback = callback

    async def subscribe(self, symbols: List[str]):
        """Subscribe to symbols (will reconnect if needed)."""
        self.subscribed_symbols = symbols
        # If already running, try to send subscribe messages on existing connection
        if self.running and self.ws and self.subscribe_mode:
            try:
                topics = [self.stream_builder(sym) for sym in symbols]
                msgs = self.subscribe_message_builder(topics) if self.subscribe_message_builder else []
                for m in msgs:
                    await self.ws.send(json.dumps(m))
                logger.info(f"{self.exchange_name}: subscribed to {len(symbols)} symbols (live)")
                return
            except Exception as e:
                logger.warning(f"{self.exchange_name}: subscribe-on-open failed, reconnecting: {e}")

        # Not running: start connection/listen loop
        if self.running:
            await self.disconnect()
        asyncio.create_task(self.connect_and_listen())

    async def connect_and_listen(self):
        """Connect to WebSocket and listen for messages (with auto-reconnect)."""
        import websockets
        import ssl

        self.running = True

        while self.running:
            try:
                # Build ws URL
                if self.get_ws_url_func:
                    # async or sync function support
                    ws_url = await self.get_ws_url_func() if asyncio.iscoroutinefunction(self.get_ws_url_func) else self.get_ws_url_func()
                else:
                    # default: connect to base url
                    ws_url = self.ws_base_url

                # SSL context
                ssl_context = ssl.create_default_context()
                ssl_context.check_hostname = False
                ssl_context.verify_mode = ssl.CERT_NONE

                logger.info(f"{self.exchange_name}: connecting WS ({len(self.subscribed_symbols)} symbols)")

                # Connect
                async with websockets.connect(
                    ws_url,
                    ping_interval=30,
                    ping_timeout=10,
                    ssl=ssl_context,
                    close_timeout=5
                ) as ws:
                    self.ws = ws
                    self.reconnect_delay = 1.0  # reset on successful connect
                    logger.info(f"{self.exchange_name}: WS connected")

                    # If subscribe_mode, send subscription messages for all topics
                    if self.subscribe_mode and self.subscribed_symbols:
                        try:
                            topics = [self.stream_builder(sym) for sym in self.subscribed_symbols]
                            msgs = self.subscribe_message_builder(topics) if self.subscribe_message_builder else []
                            for m in msgs:
                                await ws.send(json.dumps(m))
                            logger.info(f"{self.exchange_name}: subscribed to {len(self.subscribed_symbols)} symbols")
                        except Exception as e:
                            logger.warning(f"{self.exchange_name}: initial subscribe failed: {e}")

                    # listen for messages
                    async for message in ws:
                        try:
                            data = json.loads(message)
                            symbol, bids, asks = self.message_parser(data)

                            if symbol and bids is not None and asks is not None:
                                # update local orderbook
                                self.orderbooks[symbol] = {
                                    'symbol': symbol,
                                    'bids': bids[:20],  # keep only top 20
                                    'asks': asks[:20],
                                    'timestamp': datetime.utcnow().isoformat()
                                }
                                logger.debug(f"{self.exchange_name}:{symbol} orderbook updated")

                                # trigger callback if set
                                if self.on_update_callback:
                                    try:
                                        await self.on_update_callback(symbol, self.exchange_name)
                                    except Exception as e:
                                        logger.warning(f"Callback error: {e}")

                        except json.JSONDecodeError:
                            logger.debug(f"{self.exchange_name}: invalid JSON message")
                        except Exception as e:
                            logger.warning(f"{self.exchange_name}: message parse error: {e}")

            except asyncio.CancelledError:
                logger.info(f"{self.exchange_name}: stream cancelled")
                self.running = False
                break
            except Exception as e:
                logger.warning(f"{self.exchange_name}: WS error: {e}")
                if self.running:
                    logger.info(f"{self.exchange_name}: reconnecting in {self.reconnect_delay}s")
                    await asyncio.sleep(self.reconnect_delay)
                    self.reconnect_delay = min(self.reconnect_delay * 2, self.max_reconnect_delay)

        self.ws = None

    async def disconnect(self):
        """Stop the stream."""
        self.running = False
        if self.ws:
            await self.ws.close()
        logger.info(f"{self.exchange_name}: stream disconnected")

    def get_orderbook(self, symbol: str) -> Optional[Dict]:
        """Get current cached orderbook for a symbol."""
        return self.orderbooks.get(symbol)


class OrderbookStreamManager:
    """Manages WebSocket streams for all exchanges."""

    def __init__(self):
        self.streams: Dict[str, OrderbookStream] = {}
        logger.info("OrderbookStreamManager initialized")

    def add_stream(self, stream: OrderbookStream):
        """Register a stream."""
        self.streams[stream.exchange_name] = stream

    async def subscribe_all(self, symbols: List[str]):
        """Subscribe all streams to symbols."""
        tasks = [stream.subscribe(symbols) for stream in self.streams.values()]
        await asyncio.gather(*tasks, return_exceptions=True)
        logger.info(f"All streams subscribed to {len(symbols)} symbols")

    def get_live_orderbook(self, symbol: str, exchange: str) -> Optional[Dict]:
        """Get live cached orderbook for symbol on exchange."""
        stream = self.streams.get(exchange)
        if stream:
            return stream.get_orderbook(symbol)
        return None

    async def set_update_callbacks(self, callback: Callable):
        """Set update callback for all streams."""
        for stream in self.streams.values():
            stream.set_update_callback(callback)

    async def disconnect_all(self):
        """Disconnect all streams."""
        tasks = [stream.disconnect() for stream in self.streams.values()]
        await asyncio.gather(*tasks, return_exceptions=True)
        logger.info("All streams disconnected")

    async def start_test_stream(self, symbols: List[str], test_duration_seconds: int = 15):
        """Lightweight WebSocket test mode.

        - Connects to up to 3 symbols: BTCUSDT, ETHUSDT, SOLUSDT
        - Prints incoming message counts per exchange and sample best 3 bids/asks
        - Validates parser returns (symbol, bids, asks) format
        - Runs for `test_duration_seconds` then disconnects
        """
        # enforce allowed test symbols
        allowed = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT']
        requested = [s.upper() for s in symbols or []]
        symbols_to_use = [s for s in requested if s in allowed]
        if not symbols_to_use:
            symbols_to_use = allowed

        print(f"TEST MODE: subscribing to: {symbols_to_use}")

        # counters and samples
        msg_counts = {ex: 0 for ex in self.streams.keys()}
        samples = {ex: {} for ex in self.streams.keys()}
        parse_failures = []

        async def _on_update(symbol: str, exchange: str):
            # increment counter
            msg_counts.setdefault(exchange, 0)
            msg_counts[exchange] += 1

            # fetch orderbook snapshot
            stream = self.streams.get(exchange)
            ob = stream.get_orderbook(symbol) if stream else None
            if ob and isinstance(ob, dict):
                bids = ob.get('bids', [])[:3]
                asks = ob.get('asks', [])[:3]
                # basic validation: lists of lists with numeric-like values
                valid = True
                if not (isinstance(bids, list) and isinstance(asks, list)):
                    valid = False
                for side in (bids + asks):
                    if not (isinstance(side, list) and len(side) >= 2):
                        valid = False
                        break
                if not valid:
                    parse_failures.append((exchange, symbol, ob))
                else:
                    samples[exchange][symbol] = {'bids': bids, 'asks': asks}
            else:
                parse_failures.append((exchange, symbol, ob))

        # set our temporary callback for test (does not trigger pipeline)
        await self.set_update_callbacks(_on_update)

        # subscribe streams
        await self.subscribe_all(symbols_to_use)

        # run for duration with periodic prints
        end_time = asyncio.get_event_loop().time() + float(test_duration_seconds)
        try:
            while asyncio.get_event_loop().time() < end_time:
                # print status
                print("--- TEST MODE STATUS ---")
                for ex in sorted(self.streams.keys()):
                    print(f"{ex}: messages={msg_counts.get(ex,0)}")
                print("Samples:")
                for ex in sorted(self.streams.keys()):
                    for sym in symbols_to_use:
                        s = samples.get(ex, {}).get(sym)
                        if s:
                            print(f"{ex} {sym} -- bids: {s['bids']} asks: {s['asks']}")
                if parse_failures:
                    print("Parse failures (exchange, symbol, sample):")
                    for f in parse_failures[:5]:
                        print(f)
                await asyncio.sleep(3)

        finally:
            print("TEST MODE complete — disconnecting streams")
            await self.disconnect_all()
            # restore no-op async callback
            async def _noop(*a, **k):
                return None
            await self.set_update_callbacks(_noop)
            print("TEST MODE: disconnected")


def create_binance_stream(manager: OrderbookStreamManager):
    """Factory function to create Binance orderbook stream."""

    def stream_builder(symbol: str) -> str:
        # BTCUSDT -> btcusdt@depth20@100ms
        return f"{symbol.lower()}@depth20@100ms"

    def message_parser(msg: dict) -> tuple:
        # Binance format: {s: symbol, bids: [[price, qty], ...], asks: [...]}
        if 'bids' in msg and 'asks' in msg:
            symbol = msg.get('s', '').upper()
            bids = [[Decimal(b[0]), Decimal(b[1])] for b in msg.get('bids', [])]
            asks = [[Decimal(a[0]), Decimal(a[1])] for a in msg.get('asks', [])]
            return symbol, bids, asks
        return None, None, None

    stream = OrderbookStream(
        'binance',
        'wss://stream.binance.com:9443/ws',
        stream_builder,
        message_parser
    )
    manager.add_stream(stream)
    return stream


def create_bybit_stream(manager: OrderbookStreamManager):
    """Factory function to create Bybit orderbook stream."""
    def stream_builder(symbol: str) -> str:
        # Use orderbook.50.{SYMBOL} topic for spot depth 50
        return f"orderbook.50.{symbol}"

    def message_parser(msg: dict) -> tuple:
        # Bybit v5 public push format: {"topic":"orderbook.50.BTCUSDT","data":{...}}
        if isinstance(msg, dict) and msg.get('topic', '').startswith('orderbook') and 'data' in msg:
            data = msg['data']
            # try fields common in Bybit payload
            symbol = (data.get('s') or data.get('symbol') or msg.get('topic').split('.')[-1]).upper()
            bids = [[Decimal(str(b[0])), Decimal(str(b[1]))] for b in data.get('b', [])]
            asks = [[Decimal(str(a[0])), Decimal(str(a[1]))] for a in data.get('a', [])]
            return symbol, bids, asks
        return None, None, None

    stream = OrderbookStream(
        'bybit',
        'wss://stream.bybit.com/v5/public/spot',
        stream_builder,
        message_parser
    )
    # Bybit uses subscription payloads
    stream.subscribe_mode = True
    def bybit_sub_builder(topics: List[str]) -> List[dict]:
        # topics is list of strings like 'orderbook.50.BTCUSDT'
        return [{"op": "subscribe", "args": topics}]
    stream.subscribe_message_builder = bybit_sub_builder
    manager.add_stream(stream)
    return stream


def create_kucoin_stream(manager: OrderbookStreamManager):
    """Factory function to create KuCoin orderbook stream."""
    def stream_builder(symbol: str) -> str:
        # KuCoin topic format: /spotMarket/level2Depth20:BTC-USDT
        formatted = symbol.replace('USDT', '-USDT').upper()
        return f"/spotMarket/level2Depth20:{formatted}"

    def message_parser(msg: dict) -> tuple:
        # KuCoin WebSocket message: {type: 'message', subject: '/spotMarket/level2Depth20:BTC-USDT', data: {...}}
        if isinstance(msg, dict) and msg.get('type') == 'message' and 'data' in msg:
            data = msg['data']
            subject = msg.get('subject', '')
            symbol = None
            if ':' in subject:
                symbol = subject.split(':')[1].replace('-', '')  # BTC-USDT -> BTCUSDT

            if symbol:
                bids = [[Decimal(str(b[0])), Decimal(str(b[1]))] for b in data.get('bids', [])]
                asks = [[Decimal(str(a[0])), Decimal(str(a[1]))] for a in data.get('asks', [])]
                return symbol, bids, asks
        return None, None, None

    stream = OrderbookStream(
        'kucoin',
        'wss://ws-api.kucoin.com/spot',
        stream_builder,
        message_parser
    )

    # KuCoin requires token-based WS subscription. Provide get_ws_url_func to fetch token + endpoint.
    async def kucoin_get_ws_url():
        import aiohttp
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post('https://api.kucoin.com/api/v1/bullet-public') as resp:
                    data = await resp.json()
                    if isinstance(data, dict) and data.get('code') in ('200000', 200000):
                        info = data.get('data', {})
                        token = info.get('token')
                        servers = info.get('instanceServers', [])
                        if servers and token:
                            endpoint = servers[0].get('endpoint')
                            return f"{endpoint}?token={token}"
        except Exception as e:
            logger.warning(f"kucoin: failed to fetch WS token: {e}")
        return 'wss://ws-api.kucoin.com/spot'

    def kucoin_sub_builder(topics: List[str]) -> List[dict]:
        msgs = []
        for t in topics:
            msgs.append({
                'id': f'spot_depth_{t}',
                'type': 'subscribe',
                'topic': t
            })
        return msgs

    stream.subscribe_mode = True
    stream.get_ws_url_func = kucoin_get_ws_url
    stream.subscribe_message_builder = kucoin_sub_builder

    manager.add_stream(stream)
    return stream
