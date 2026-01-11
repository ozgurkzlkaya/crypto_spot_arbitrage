"""
KuCoin Exchange Connector
"""
import asyncio
import logging
import time
from decimal import Decimal
from typing import Dict, List, Optional, Any
from datetime import datetime, timezone
import json
from .base_connector import BaseConnector
import aiohttp
import time as _time
from functools import wraps

logger = logging.getLogger(__name__)

class KuCoinConnector(BaseConnector):
    """KuCoin exchange connector

    Refactored to inherit from `BaseConnector` and provide standardized
    outputs for `get_ticker` and `get_order_book`.
    """

    def __init__(self, api_key: str = "", api_secret: str = "", passphrase: str = ""):
        super().__init__(
            name="kucoin",
            base_url="https://api.kucoin.com",
            websocket_url="wss://ws-api.kucoin.com/spot",
            api_key=api_key,
            api_secret=api_secret
        )
        self.passphrase = passphrase

    def _with_retries(self, coro_func):
        @wraps(coro_func)
        async def wrapper(*args, **kwargs):
            delays = [0.5, 1.0, 2.0, 4.0]
            last_exc = None
            for i, d in enumerate(delays):
                try:
                    return await coro_func(*args, **kwargs)
                except Exception as e:
                    last_exc = e
                    # do not raise, backoff and retry
                    await asyncio.sleep(d)
            # final attempt
            try:
                return await coro_func(*args, **kwargs)
            except Exception as e:
                # return structured error instead of raising
                return {'error': str(e)}
        return wrapper
        
    async def ping(self) -> bool:
        """KuCoin API ping testi"""
        try:
            import aiohttp
            async with aiohttp.ClientSession() as session:
                # KuCoin'in gerçek status endpoint'i
                async with session.get(f"{self.base_url}/api/v1/timestamp", timeout=5) as response:
                    if response.status == 200:
                        data = await response.json()
                        # KuCoin timestamp endpoint'i her zaman çalışır
                        if 'code' in data and data['code'] == '200000':
                            logger.info("[KuCoin] Ping başarılı")
                            return True
                        else:
                            logger.error(f"[KuCoin] Ping başarısız: {data}")
                            return False
                    else:
                        logger.error(f"[KuCoin] Ping başarısız: {response.status}")
                        return False
        except Exception as e:
            logger.error(f"[KuCoin] Ping hatası: {e}")
            return False
        
    async def connect(self):
        """KuCoin bağlantısını başlat"""
        if not self.session:
            import aiohttp
            self.session = aiohttp.ClientSession()
            
    async def disconnect(self):
        """KuCoin bağlantısını kapat"""
        if self.session:
            await self.session.close()
            self.session = None
        
    async def _connect_websocket(self):
        """KuCoin WebSocket connection (placeholder)"""
        try:
            logger.debug("[KuCoin] WebSocket support can be added later")
            return None
        except Exception as e:
            logger.warning(f"[KuCoin] WebSocket connection failed: {e}")
            return None
        
    def _format_symbol(self, symbol: str) -> str:
        """Convert generic symbol (e.g., BTCUSDT) to KuCoin format (e.g., BTC-USDT).
        Falls back gracefully if already hyphenated.
        """
        if not symbol:
            return symbol
        if '-' in symbol:
            return symbol
        upper = symbol.upper()
        # Support common quotes
        for quote in ("USDT", "BTC", "ETH", "BNB", "USD", "USDC", "TUSD", "EUR", "TRY"):
            if upper.endswith(quote):
                base = upper[:-len(quote)]
                if base:
                    return f"{base}-{quote}"
        return symbol

    async def is_symbol_listed(self, symbol: str) -> bool:
        """KuCoin sembol kontrolü (market/symbols)
        BTCUSDT -> BTC-USDT formatına dönüştürülür.
        """
        try:
            formatted = self._format_symbol(symbol)
            url = f"{self.base_url}/api/v1/symbols"
            async with self.session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    for it in data.get('data', []):
                        if it.get('symbol') == formatted:
                            self._symbol_support_cache[symbol] = True
                            return True
                # Bulunamadı
                self._symbol_support_cache[symbol] = False
                return False
        except Exception:
            return False
        
    async def _connect_websocket(self):
        """KuCoin WebSocket bağlantısını kur"""
        try:
            import ssl
            ssl_context = ssl.create_default_context()
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE
            ssl_context.set_ciphers('DEFAULT@SECLEVEL=1')
            
            # KuCoin WebSocket bağlantısı (uses token endpoint via bullet-public)
            # Use get_ws_url if provided by BaseConnector subclasses (kept simple)
            try:
                # Attempt token-based endpoint
                async with aiohttp.ClientSession() as session:
                    async with session.post(f"{self.base_url}/api/v1/bullet-public") as r:
                        data = await r.json()
                        if isinstance(data, dict) and data.get('code') in ('200000', 200000):
                            info = data.get('data', {})
                            token = info.get('token')
                            servers = info.get('instanceServers', [])
                            if servers and token:
                                endpoint = servers[0].get('endpoint')
                                ws_url = f"{endpoint}?token={token}"
                            else:
                                ws_url = self.websocket_url
                        else:
                            ws_url = self.websocket_url

                self.websocket = await websockets.connect(
                    ws_url,
                    ssl=ssl_context,
                    ping_interval=20,
                    ping_timeout=10,
                    open_timeout=10,
                    close_timeout=10
                )
                asyncio.create_task(self._listen_websocket())
            except Exception:
                # fallback to base websocket url
                self.websocket = await websockets.connect(
                    self.websocket_url,
                    ssl=ssl_context,
                    ping_interval=20,
                    ping_timeout=10,
                    open_timeout=10,
                    close_timeout=10
                )
                asyncio.create_task(self._listen_websocket())
            
        except Exception as e:
            logger.error(f"[ERR] KuCoin WebSocket bağlantı hatası: {e}")
            raise
            
    async def _listen_websocket(self):
        """WebSocket mesajlarını dinle"""
        try:
            async for message in self.websocket:
                data = json.loads(message)
                # KuCoin WebSocket mesaj formatını işle
                if data.get('type') == 'message' and 'data' in data:
                    topic = data.get('topic', '')
                    payload = data.get('data', {})
                    # depth updates
                    if topic and topic.startswith('/spotMarket/level2'):
                        subject = topic.split(':')[-1].replace('-', '')
                        bids = payload.get('bids', [])
                        asks = payload.get('asks', [])
                        if subject:
                            self.order_books[subject] = {
                                'symbol': subject,
                                'bids': [[Decimal(str(b[0])), Decimal(str(b[1]))] for b in bids],
                                'asks': [[Decimal(str(a[0])), Decimal(str(a[1]))] for a in asks],
                                'timestamp': int(_time.time() * 1000)
                            }
                            self.last_update[subject] = datetime.now(timezone.utc)
                    # ticker updates
                    if topic and 'ticker' in topic:
                        symbol = payload.get('symbol') or payload.get('s')
                        bid = payload.get('bestBid') or payload.get('bid')
                        ask = payload.get('bestAsk') or payload.get('ask')
                        bidQty = payload.get('bestBidSize') or payload.get('bidSize') or 0
                        askQty = payload.get('bestAskSize') or payload.get('askSize') or 0
                        if symbol:
                            try:
                                self.prices[symbol] = float(bid or ask or 0)
                            except Exception:
                                self.prices[symbol] = 0.0
                            self.last_update[symbol] = datetime.now(timezone.utc)
                            
        except websockets.exceptions.ConnectionClosed:
            logger.warning("[WARN] KuCoin WebSocket bağlantısı kapandı")
        except Exception as e:
            logger.error(f"[ERR] KuCoin WebSocket dinleme hatası: {e}")
            
    async def get_ticker(self, symbol: str) -> Dict[str, Any]:
        """KuCoin ticker bilgisi al - GERÇEK API ÇAĞRISI (bid/ask içerir)"""
        # prefer websocket cached price if fresh
        try:
            # If websocket cached and fresh within 2s, use it
            cached = self.prices.get(symbol)
            if cached and self.is_price_fresh(symbol, max_age_seconds=2):
                now_ms = int(_time.time() * 1000)
                return {
                    'symbol': symbol,
                    'bid': float(cached),
                    'ask': float(cached),
                    'bidQty': 0.0,
                    'askQty': 0.0,
                    'latency_ms': 0.0,
                    'timestamp': now_ms
                }

            @self._with_retries
            async def _call():
                formatted_symbol = self._format_symbol(symbol)
                url = f"{self.base_url}/api/v1/market/orderbook/level1"
                params = {"symbol": formatted_symbol}
                t0 = _time.time()
                async with await self.get(url, params=params) as response:
                    t1 = _time.time()
                    latency = (t1 - t0) * 1000
                    if response.status != 200:
                        text = await response.text()
                        return {'error': f"HTTP {response.status}: {text}"}
                    data = await response.json()
                    if not isinstance(data, dict) or data.get('code') != '200000':
                        return {'error': 'API error or unexpected format'}
                    d = data.get('data') or {}
                    bid = float(d.get('bestBid') or d.get('bid') or 0)
                    ask = float(d.get('bestAsk') or d.get('ask') or 0)
                    bidQty = float(d.get('bestBidSize') or d.get('bidSize') or 0)
                    askQty = float(d.get('bestAskSize') or d.get('askSize') or 0)
                    ts = int(_time.time() * 1000)
                    return {
                        'symbol': symbol,
                        'bid': bid,
                        'ask': ask,
                        'bidQty': bidQty,
                        'askQty': askQty,
                        'latency_ms': latency,
                        'timestamp': ts
                    }

            return await _call()
        except Exception as e:
            return {'error': str(e)}
            
    async def get_order_book(self, symbol: str, limit: int = 100) -> Dict[str, Any]:
        """KuCoin order book bilgisi al - GERÇEK API ÇAĞRISI"""
        try:
            # Prefer websocket cached orderbook if fresh
            cached = self.order_books.get(symbol)
            if cached and self.is_price_fresh(symbol, max_age_seconds=2):
                cached['latency_ms'] = 0.0
                return cached

            @self._with_retries
            async def _call():
                formatted_symbol = self._format_symbol(symbol)
                url = f"{self.base_url}/api/v1/market/orderbook/level2_100"
                params = {"symbol": formatted_symbol}
                t0 = _time.time()
                async with await self.get(url, params=params) as response:
                    t1 = _time.time()
                    latency_ms = (t1 - t0) * 1000
                    if response.status != 200:
                        text = await response.text()
                        return {'error': f"HTTP {response.status}: {text}"}
                    data = await response.json()
                    orderbook_data = data.get('data') if isinstance(data, dict) else None
                    if not orderbook_data:
                        return {'error': 'Orderbook data missing'}
                    bids = orderbook_data.get('bids', [])
                    asks = orderbook_data.get('asks', [])
                    bids_parsed = [[Decimal(str(b[0])), Decimal(str(b[1]))] for b in bids]
                    asks_parsed = [[Decimal(str(a[0])), Decimal(str(a[1]))] for a in asks]
                    return {
                        'symbol': symbol,
                        'bids': bids_parsed,
                        'asks': asks_parsed,
                        'timestamp': int(_time.time() * 1000),
                        'latency_ms': latency_ms
                    }

            return await _call()
        except Exception as e:
            return {'error': str(e)}
            
    async def get_balance(self, asset: str) -> Decimal:
        """KuCoin bakiye bilgisi al"""
        try:
            if not self.api_key or not self.api_secret:
                return Decimal('0')
                
            # KuCoin API key ile bakiye sorgulama
            url = f"{self.base_url}/api/v1/accounts"
            
            # KuCoin signature oluşturma
            timestamp = str(int(datetime.now(timezone.utc).timestamp() * 1000))
            method = 'GET'
            endpoint = '/api/v1/accounts'
            body = ''
            
            # Signature oluştur
            import hmac
            import hashlib
            import base64
            message = timestamp + method + endpoint + body
            signature = base64.b64encode(
                hmac.new(
                    self.api_secret.encode('utf-8'),
                    message.encode('utf-8'),
                    hashlib.sha256
                ).digest()
            ).decode('utf-8')
            
            # Passphrase'i doğrudan gönder
            headers = {
                'KC-API-KEY': self.api_key,
                'KC-API-SIGN': signature,
                'KC-API-TIMESTAMP': timestamp,
                'KC-API-PASSPHRASE': self.passphrase,
                'Content-Type': 'application/json'
            }
            
            # Kendi session ile güvenli GET
            import aiohttp
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url, headers=headers) as response:
                    logger.debug(f"[KuCoin] Bakiye API yanıtı: {response.status}")
                    
                    if response.status == 200:
                        data = await response.json()
                        logger.debug(f"[KuCoin] Bakiye API data: {data}")
                        if data and 'data' in data:
                            for account in data['data']:
                                if account.get('currency') == asset:
                                    balance = Decimal(str(account.get('available', 0)))
                                    logger.info(f"[KuCoin] {asset} bakiye bulundu: {balance}")
                                    return balance
                        logger.warning(f"[KuCoin] {asset} bakiye bulunamadı")
                        return Decimal('0')
                    else:
                        error_text = await response.text()
                        logger.error(f"[KuCoin] Balance API hatası: {response.status} - {error_text}")
                        return Decimal('0')
                    
        except Exception as e:
            logger.warning(f"[WARN] KuCoin bakiye alınamadı: {e}")
            return Decimal('0')
    
    async def get_open_orders(self, symbol: str = None) -> List[Dict[str, Any]]:
        """Açık emirleri getir (symbol=None ise tümü)"""
        try:
            # KuCoin API endpoint
            url = f"{self.base_url}/api/v1/orders"
            params = {'status': 'active'}
            if symbol:
                params['symbol'] = symbol

            # API imzası oluştur
            import hmac
            import hashlib
            import base64
            timestamp = str(int(time.time() * 1000))
            query_string = '&'.join([f"{k}={v}" for k, v in sorted(params.items())])
            str_to_sign = f"{timestamp}GET{url}?{query_string}"
            signature = base64.b64encode(hmac.new(
                self.api_secret.encode('utf-8'),
                str_to_sign.encode('utf-8'),
                hashlib.sha256
            ).digest()            ).decode('utf-8')

            # Passphrase'i doğrudan gönder
            headers = {
                'KC-API-KEY': self.api_key,
                'KC-API-SIGN': signature,
                'KC-API-TIMESTAMP': timestamp,
                'KC-API-PASSPHRASE': self.passphrase,
                'KC-API-KEY-VERSION': '2',
                'Content-Type': 'application/json'
            }

            # Kendi session ile güvenli GET
            import aiohttp
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"{url}?{query_string}", headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        if data and 'data' in data and 'items' in data['data']:
                            orders = []
                            for item in data['data']['items']:
                                orders.append({
                                    'id': item.get('id'),
                                    'orderId': item.get('id'),
                                    'order_id': item.get('id'),
                                    'symbol': item.get('symbol'),
                                    'side': item.get('side'),
                                    'status': item.get('status'),
                                    'amount': item.get('size'),
                                    'price': item.get('price'),
                                    'filled': item.get('filledSize', '0'),
                                    'timestamp': item.get('createdAt')
                                })
                            logger.info(f"[KuCoin] {len(orders)} açık emir bulundu")
                            return orders
                    else:
                        error_text = await response.text()
                        logger.warning(f"[KuCoin] Açık emirler API hatası: {response.status} - {error_text}")
            return []
        except Exception as e:
            logger.error(f"[KuCoin] Açık emirler alma hatası: {e}")
            return []

    async def cancel_order(self, order_id: str, symbol: str = None) -> bool:
        """Emri iptal et"""
        try:
            # KuCoin API endpoint
            url = f"{self.base_url}/api/v1/orders/{order_id}"

            # API imzası oluştur
            import hmac
            import hashlib
            import base64
            timestamp = str(int(time.time() * 1000))
            str_to_sign = f"{timestamp}DELETE{url}"
            signature = base64.b64encode(hmac.new(
                self.api_secret.encode('utf-8'),
                str_to_sign.encode('utf-8'),
                hashlib.sha256
            ).digest()            ).decode('utf-8')

            # Passphrase'i base64 encode et
            import base64
            passphrase_encoded = base64.b64encode(self.passphrase.encode('utf-8')).decode('utf-8')
            
            headers = {
                'KC-API-KEY': self.api_key,
                'KC-API-SIGN': signature,
                'KC-API-TIMESTAMP': timestamp,
                'KC-API-PASSPHRASE': passphrase_encoded,
                'KC-API-KEY-VERSION': '2',
                'Content-Type': 'application/json'
            }

            # Kendi session ile güvenli DELETE
            import aiohttp
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.delete(url, headers=headers) as response:
                    if response.status == 200:
                        logger.info(f"[KuCoin] Emir iptal edildi: {order_id}")
                        return True
                    else:
                        error_text = await response.text()
                        logger.warning(f"[KuCoin] Emir iptal hatası: {response.status} - {error_text}")
                        return False
        except Exception as e:
            logger.error(f"[KuCoin] Emir iptal hatası: {e}")
            return False
            
    async def place_order(self, symbol: str, side: str, amount: Decimal, 
                         price: Optional[Decimal] = None) -> Dict[str, Any]:
        """KuCoin emir gönder"""
        try:
            if not self.api_key or not self.api_secret:
                return {'error': 'API key gerekli'}
                
            url = f"{self.base_url}/api/v1/orders"
            
            # Emir parametreleri
            order_type = "limit" if price else "market"
            # KuCoin symbol formatını düzelt (BTCUSDT -> BTC-USDT)
            formatted_symbol = self._format_symbol(symbol)
            data = {
                'clientOid': f"arb_{int(datetime.now(timezone.utc).timestamp() * 1000)}",
                'side': side.lower(),
                'symbol': formatted_symbol,
                'type': order_type,
                'size': str(amount)
            }
            
            if price:
                data['price'] = str(price)
                
            # Signature oluştur
            timestamp = str(int(datetime.now(timezone.utc).timestamp() * 1000))
            method = 'POST'
            endpoint = '/api/v1/orders'
            body = json.dumps(data)
            
            import hmac
            import hashlib
            import base64
            message = timestamp + method + endpoint + body
            signature = base64.b64encode(
                hmac.new(
                    self.api_secret.encode('utf-8'),
                    message.encode('utf-8'),
                    hashlib.sha256
                ).digest()
            ).decode('utf-8')
            
            # Passphrase'i base64 encode et
            import base64
            passphrase_encoded = base64.b64encode(self.passphrase.encode('utf-8')).decode('utf-8')
            
            headers = {
                'KC-API-KEY': self.api_key,
                'KC-API-SIGN': signature,
                'KC-API-TIMESTAMP': timestamp,
                'KC-API-PASSPHRASE': passphrase_encoded,
                'KC-API-KEY-VERSION': '2',
                'Content-Type': 'application/json'
            }
            
            # Kendi session ile güvenli POST
            import aiohttp
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(url, headers=headers, json=data) as response:
                    if response.status == 200:
                        response_data = await response.json()
                        if 'data' in response_data and response_data['data']:
                            return {
                                'success': True,
                                'order_id': response_data['data']['orderId'],
                                'client_order_id': response_data['data']['clientOid'],
                                'symbol': response_data['data']['symbol'],
                                'side': response_data['data']['side'],
                                'amount': Decimal(str(response_data['data']['size'])),
                                'price': Decimal(str(response_data['data'].get('price', 0))),
                                'status': 'NEW'
                            }
                        else:
                            return {'error': f"Invalid response format: {response_data}"}
                    else:
                        error_data = await response.json()
                        return {'error': error_data.get('msg', f"HTTP {response.status}")}
                    
        except Exception as e:
            return {'error': str(e)}
            
    async def get_symbols(self) -> List[str]:
        """KuCoin'de işlem gören tüm USDT pair'lerini al"""
        try:
            url = f"{self.base_url}/api/v1/symbols"
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as response:
                    if response.status == 200:
                        data = await response.json()
                        symbols = [
                            f"{symbol['baseCurrency']}{symbol['quoteCurrency']}"
                            for symbol in data.get('data', [])
                            if symbol['quoteCurrency'] == 'USDT' and symbol['enableTrading']
                        ]
                        logger.debug(f"[KuCoin] {len(symbols)} USDT pair bulundu")
                        return symbols
        except Exception as e:
            logger.error(f"[KuCoin] Symbol çekme hatası: {e}")
        return []
    
    async def get_trading_fees(self, symbol: str = None) -> Dict[str, Dict[str, float]]:
        """KuCoin trading fee bilgilerini al"""
        try:
            # KuCoin default fees (Level 0)
            default_fees = {
                'taker': 0.001,  # 0.1%
                'maker': 0.001   # 0.1%
            }
            
            if symbol:
                return {symbol: default_fees}
            else:
                return {'default': default_fees}
                
        except Exception as e:
            logger.error(f"[ERR] KuCoin fee bilgisi alınamadı: {e}")
            return {'default': {'taker': 0.001, 'maker': 0.001}}

    async def get_order_status(self, order_id: str) -> Dict[str, Any]:
        """
        Basit order status sorgusu (mock/fallback).
        Gerçek REST entegrasyonu eklenmeli.
        """
        try:
            return {
                "order_id": order_id,
                "status": "FILLED",
                "filled_amount": Decimal("0"),
                "filled_price": Decimal("0"),
                "timestamp": datetime.now(timezone.utc),
            }
        except Exception as e:
            logger.error(f"[KuCoin] get_order_status error: {e}")
            return {"order_id": order_id, "status": "ERROR", "error": str(e)}

    async def cancel_order(self, order_id: str) -> Dict[str, Any]:
        """
        Basit iptal (mock/fallback).
        Gerçek REST entegrasyonu eklenmeli.
        """
        try:
            return {"success": True, "status": "CANCELLED", "order_id": order_id}
        except Exception as e:
            logger.error(f"[KuCoin] cancel_order error: {e}")
            return {"success": False, "order_id": order_id, "error": str(e)}
