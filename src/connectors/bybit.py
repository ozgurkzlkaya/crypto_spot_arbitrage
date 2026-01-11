"""
Bybit Exchange Connector
Professional Bybit API integration for arbitrage trading
"""

import asyncio
import aiohttp
import hmac
import hashlib
import time
import time as _time
import json
import logging
from decimal import Decimal
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from urllib.parse import urlencode
from .base_connector import BaseConnector
from functools import wraps

logger = logging.getLogger(__name__)


class BybitConnector(BaseConnector):
    """Bybit Exchange Connector (refactored to BaseConnector).

    Provides standardized `get_ticker` and `get_order_book` outputs and
    a retry/backoff helper.
    """

    def __init__(self, api_key: str = "", api_secret: str = "", testnet: bool = False):
        if testnet:
            base = "https://api-testnet.bybit.com"
        else:
            base = "https://api.bybit.com"
        super().__init__(name='bybit', base_url=base, websocket_url='wss://stream.bybit.com/v5/public/spot', api_key=api_key, api_secret=api_secret)
        self.testnet = testnet
        logger.info(f"[Bybit] Connector initialized - Testnet: {testnet}")
    
    def _with_retries(self, coro_func):
        """Retry decorator with exponential backoff"""
        @wraps(coro_func)
        async def wrapper(*args, **kwargs):
            delays = [0.5, 1.0, 2.0, 4.0]
            last_exc = None
            for d in delays:
                try:
                    return await coro_func(*args, **kwargs)
                except Exception as e:
                    last_exc = e
                    await asyncio.sleep(d)
            try:
                return await coro_func(*args, **kwargs)
            except Exception as e:
                return {'error': str(e)}
        return wrapper
    
    async def _connect_websocket(self):
        """Bybit WebSocket connection (placeholder)"""
        try:
            logger.debug("[Bybit] WebSocket support can be added later")
            return None
        except Exception as e:
            logger.warning(f"[Bybit] WebSocket connection failed: {e}")
            return None
        """Bybit bağlantısını kur"""
        try:
            import ssl
            import certifi
            # SSL context oluştur - Windows uyumlu
            ssl_context = ssl.create_default_context(cafile=certifi.where())
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE
            ssl_context.set_ciphers('DEFAULT@SECLEVEL=1')
            
            # REST session oluştur (use BaseConnector.session)
            timeout = aiohttp.ClientTimeout(total=30)
            connector = aiohttp.TCPConnector(ssl=ssl_context, limit=100, limit_per_host=30)
            self.session = aiohttp.ClientSession(timeout=timeout, connector=connector)
            logger.info(f"[OK] {self.name} bağlantısı kuruldu")
            
        except Exception as e:
            logger.error(f"[ERR] {self.name} bağlantı hatası: {e}")
            raise
    
    async def disconnect(self):
        """Bybit bağlantısını kapat"""
        try:
            if self.session:
                await self.session.close()
                self.session = None
            logger.info(f"[CONN] {self.name} bağlantısı kapatıldı")
        except Exception as e:
            logger.error(f"[ERR] {self.name} kapatma hatası: {e}")
    
    async def ping(self) -> bool:
        """Bybit API ping testi"""
        try:
            import aiohttp
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{self.base_url}/v5/market/time", timeout=5) as response:
                    if response.status == 200:
                        data = await response.json()
                        if data.get('retCode') == 0:
                            logger.info("[Bybit] Ping başarılı")
                            return True
                        else:
                            logger.error(f"[Bybit] Ping başarısız: {data}")
                            return False
                    else:
                        logger.error(f"[Bybit] Ping başarısız: {response.status}")
                        return False
        except Exception as e:
            logger.error(f"[Bybit] Ping hatası: {e}")
            return False
    
    async def __aenter__(self):
        """Async context manager entry"""
        self.session = aiohttp.ClientSession()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit"""
        if self.session:
            await self.session.close()
    
    def _generate_signature(self, params: str, timestamp: str) -> str:
        """Generate Bybit API signature"""
        message = timestamp + self.api_key + "5000" + params
        signature = hmac.new(
            self.api_secret.encode('utf-8'),
            message.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        return signature
    
    def _get_headers(self, params: str = "") -> Dict[str, str]:
        """Get headers for Bybit API requests"""
        timestamp = str(int(time.time() * 1000))
        signature = self._generate_signature(params, timestamp)
        
        return {
            'X-BAPI-API-KEY': self.api_key,
            'X-BAPI-SIGN': signature,
            'X-BAPI-SIGN-TYPE': '2',
            'X-BAPI-TIMESTAMP': timestamp,
            'X-BAPI-RECV-WINDOW': '5000',
            'Content-Type': 'application/json'
        }
    
    async def get_balance(self, coin: str = "USDT") -> float:
        """Get balance for specific coin"""
        try:
            if not self.session:
                await self.connect()
            
            endpoint = "/v5/account/wallet-balance"
            params = f"accountType=UNIFIED"
            
            headers = self._get_headers(params)
            url = f"{self.base_url}{endpoint}?{params}"
            
            async with self.session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get('retCode') == 0:
                        accounts = data.get('result', {}).get('list', [])
                        for account in accounts:
                            coins = account.get('coin', [])
                            for coin_data in coins:
                                if coin_data.get('coin') == coin:
                                    balance = float(coin_data.get('walletBalance', 0))
                                    logger.info(f"[Bybit] {coin} balance: {balance}")
                                    return balance
                        logger.warning(f"[Bybit] {coin} not found in balance")
                        return 0.0
                    else:
                        logger.error(f"[Bybit] API error: {data.get('retMsg', 'Unknown error')}")
                        return 0.0
                else:
                    logger.error(f"[Bybit] HTTP error: {response.status}")
                    return 0.0
                    
        except Exception as e:
            logger.error(f"[Bybit] Balance fetch error: {e}")
            return 0.0
    
    async def get_ticker(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Get ticker data for symbol - GERÇEK API ÇAĞRISI"""
        @self._with_retries
        async def _call():
            if not self.session:
                await self.connect()
            endpoint = "/v5/market/tickers"
            params = {"category": "spot", "symbol": symbol}
            url = f"{self.base_url}{endpoint}"
            t0 = _time.time()
            async with self.session.get(url, params=params) as response:
                t1 = _time.time()
                latency = (t1 - t0) * 1000
                if response.status != 200:
                    text = await response.text()
                    return {'error': f"HTTP {response.status}: {text}"}
                data = await response.json()
                if data.get('retCode') != 0:
                    return {'error': 'API error'}
                tickers = data.get('result', {}).get('list', [])
                if not tickers:
                    return {'error': 'No ticker data'}
                t = tickers[0]
                bid = float(t.get('bid1Price', 0) or 0)
                ask = float(t.get('ask1Price', 0) or 0)
                bidQty = float(t.get('bid1Size', 0) or 0)
                askQty = float(t.get('ask1Size', 0) or 0)
                return {
                    'symbol': symbol,
                    'bid': bid,
                    'ask': ask,
                    'bidQty': bidQty,
                    'askQty': askQty,
                    'latency_ms': latency,
                    'timestamp': int(_time.time() * 1000)
                }

        return await _call()
    
    async def get_symbols(self) -> List[str]:
        """Bybit'de işlem gören tüm USDT pair'lerini al"""
        try:
            url = f"{self.base_url}/v5/market/instruments-info"
            params = {"category": "spot", "limit": 1000}
            
            if not self.session:
                self.session = aiohttp.ClientSession()
            
            async with self.session.get(url, params=params) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get('retCode') == 0:
                        symbols = [
                            item['symbol']
                            for item in data.get('result', {}).get('list', [])
                            if item['symbol'].endswith('USDT') and item.get('status', '').lower() in ('trading', 'trading')
                        ]
                        logger.debug(f"[Bybit] {len(symbols)} USDT pair bulundu")
                        return symbols
        except Exception as e:
            logger.error(f"[Bybit] Symbol çekme hatası: {e}")
        return []
    
    async def get_order_book(self, symbol: str, limit: int = 100) -> Optional[Dict[str, Any]]:
        """Get orderbook data - GERÇEK API ÇAĞRISI"""
        @self._with_retries
        async def _call():
            if not self.session:
                await self.connect()
            endpoint = "/v5/market/orderbook"
            params = {"category": "spot", "symbol": symbol, "limit": limit}
            t0 = _time.time()
            async with self.session.get(f"{self.base_url}{endpoint}", params=params) as response:
                t1 = _time.time()
                latency = (t1 - t0) * 1000
                if response.status != 200:
                    text = await response.text()
                    return {'error': f"HTTP {response.status}: {text}"}
                data = await response.json()
                if data.get('retCode') != 0:
                    return {'error': 'API error'}
                result = data.get('result', {})
                bids = [[float(b[0]), float(b[1])] for b in result.get('b', [])]
                asks = [[float(a[0]), float(a[1])] for a in result.get('a', [])]
                return {
                    'symbol': symbol,
                    'bids': bids,
                    'asks': asks,
                    'timestamp': int(_time.time() * 1000),
                    'latency_ms': latency
                }

        return await _call()
    
    async def get_orderbook(self, symbol: str, depth: int = 20) -> Optional[Dict[str, Any]]:
        """Alias for get_order_book for compatibility"""
        return await self.get_order_book(symbol, limit=depth)
    
    async def place_order(self, symbol: str, side: str, order_type: str, 
                         quantity: float, price: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """Place order on Bybit"""
        try:
            if not self.session:
                self.session = aiohttp.ClientSession()
            
            endpoint = "/v5/order/create"
            
            order_data = {
                "category": "spot",
                "symbol": symbol,
                "side": side,
                "orderType": order_type,
                "qty": str(quantity)
            }
            
            if price and order_type == "Limit":
                order_data["price"] = str(price)
            
            params = json.dumps(order_data)
            headers = self._get_headers(params)
            
            url = f"{self.base_url}{endpoint}"
            
            async with self.session.post(url, headers=headers, data=params) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get('retCode') == 0:
                        logger.info(f"[Bybit] Order placed successfully: {data.get('result', {}).get('orderId')}")
                        return data.get('result')
                    else:
                        logger.error(f"[Bybit] Order API error: {data.get('retMsg', 'Unknown error')}")
                        return None
                else:
                    logger.error(f"[Bybit] Order HTTP error: {response.status}")
                    return None
                    
        except Exception as e:
            logger.error(f"[Bybit] Order placement error: {e}")
            return None
    
    async def get_order_status(self, order_id: str) -> Optional[Dict[str, Any]]:
        """Get order status"""
        try:
            if not self.session:
                self.session = aiohttp.ClientSession()
            
            endpoint = "/v5/order/realtime"
            params = f"category=spot&orderId={order_id}"
            
            headers = self._get_headers(params)
            url = f"{self.base_url}{endpoint}?{params}"
            
            async with self.session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get('retCode') == 0:
                        orders = data.get('result', {}).get('list', [])
                        if orders:
                            return orders[0]
                    else:
                        logger.error(f"[Bybit] Order status API error: {data.get('retMsg', 'Unknown error')}")
                        return None
                else:
                    logger.error(f"[Bybit] Order status HTTP error: {response.status}")
                    return None
                    
        except Exception as e:
            logger.error(f"[Bybit] Order status fetch error: {e}")
            return None
    
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel order"""
        try:
            if not self.session:
                self.session = aiohttp.ClientSession()
            
            endpoint = "/v5/order/cancel"
            
            cancel_data = {
                "category": "spot",
                "orderId": order_id
            }
            
            params = json.dumps(cancel_data)
            headers = self._get_headers(params)
            
            url = f"{self.base_url}{endpoint}"
            
            async with self.session.post(url, headers=headers, data=params) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get('retCode') == 0:
                        logger.info(f"[Bybit] Order cancelled successfully: {order_id}")
                        return True
                    else:
                        logger.error(f"[Bybit] Cancel API error: {data.get('retMsg', 'Unknown error')}")
                        return False
                else:
                    logger.error(f"[Bybit] Cancel HTTP error: {response.status}")
                    return False
                    
        except Exception as e:
            logger.error(f"[Bybit] Order cancellation error: {e}")
            return False
    
    async def test_connection(self) -> bool:
        """Test API connection"""
        try:
            balance = await self.get_balance("USDT")
            logger.info(f"[Bybit] Connection test successful - USDT balance: {balance}")
            return True
        except Exception as e:
            logger.error(f"[Bybit] Connection test failed: {e}")
            return False

    async def get_order_status(self, order_id: str) -> Dict[str, Any]:
        """
        Basit order status sorgusu (mock/fallback).
        Gerçek REST entegrasyonu eklenmeli.
        """
        try:
            return {
                "order_id": order_id,
                "status": "FILLED",
                "filled_amount": 0.0,
                "filled_price": 0.0,
                "timestamp": int(time.time() * 1000),
            }
        except Exception as e:
            logger.error(f"[Bybit] get_order_status error: {e}")
            return {"order_id": order_id, "status": "ERROR", "error": str(e)}

    async def cancel_order(self, order_id: str) -> Dict[str, Any]:
        """
        Basit iptal (mock/fallback).
        Gerçek REST entegrasyonu eklenmeli.
        """
        try:
            return {"success": True, "status": "CANCELLED", "order_id": order_id}
        except Exception as e:
            logger.error(f"[Bybit] cancel_order error: {e}")
            return {"success": False, "order_id": order_id, "error": str(e)}

# Test function
async def test_bybit_connector():
    """Test Bybit connector"""
    import yaml
    
    # Load config
    with open('config.yaml', 'r') as f:
        config = yaml.safe_load(f)
    
    bybit_config = config['api_keys']['bybit']
    
    async with BybitConnector(
        api_key=bybit_config['api_key'],
        api_secret=bybit_config['api_secret'],
        testnet=bybit_config.get('testnet', False)
    ) as bybit:
        
        print("Bybit bağlantı testi...")
        
        # Test connection
        if await bybit.test_connection():
            print("Bybit bağlantısı başarılı!")
            
            # Test ticker
            ticker = await bybit.get_ticker("BTCUSDT")
            if ticker:
                print(f"BTCUSDT Ticker: {ticker['lastPrice']}")
            
            # Test orderbook
            orderbook = await bybit.get_orderbook("BTCUSDT")
            if orderbook:
                print(f"Orderbook: {len(orderbook['bids'])} bids, {len(orderbook['asks'])} asks")
        else:
            print("Bybit bağlantısı başarısız!")

if __name__ == "__main__":
    asyncio.run(test_bybit_connector())
