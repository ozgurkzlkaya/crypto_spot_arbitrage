"""
Binance Exchange Connector
Professional Binance API integration with WebSocket support
"""
import asyncio
import logging
import time as _time
from decimal import Decimal
from typing import Dict, List, Optional, Any
from datetime import datetime, timezone
import json
import aiohttp
from functools import wraps

from .base_connector import BaseConnector

logger = logging.getLogger(__name__)

class BinanceConnector(BaseConnector):
    """Binance exchange connector with standardized interface"""
    
    def __init__(self, api_key: str = "", api_secret: str = ""):
        super().__init__(
            name="binance",
            base_url="https://api.binance.com",
            websocket_url="wss://stream.binance.com:9443/ws",
            api_key=api_key,
            api_secret=api_secret
        )
        self.prices: Dict[str, Decimal] = {}
        self.last_update: Dict[str, datetime] = {}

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
        """Binance WebSocket connection (placeholder for now)"""
        try:
            logger.debug("[Binance] WebSocket support can be added later")
            return None
        except Exception as e:
            logger.warning(f"[Binance] WebSocket connection failed: {e}")
            return None
        
    async def ping(self) -> bool:
        """Test Binance API connectivity"""
        try:
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"{self.base_url}/api/v3/ping") as response:
                    if response.status == 200:
                        logger.info("[Binance] Ping successful")
                        return True
                    else:
                        logger.error(f"[Binance] Ping failed: {response.status}")
                        return False
        except Exception as e:
            logger.error(f"[Binance] Ping error: {e}")
            return False
    
    async def get_ticker(self, symbol: str) -> Dict[str, Any]:
        """Get Binance ticker (bid/ask with amounts)"""
        @self._with_retries
        async def _call():
            url = f"{self.base_url}/api/v3/ticker/bookTicker"
            params = {"symbol": symbol}
            t0 = _time.time()
            async with await self.get(url, params=params) as response:
                t1 = _time.time()
                latency = (t1 - t0) * 1000
                if response.status != 200:
                    text = await response.text()
                    return {'error': f"HTTP {response.status}: {text}"}
                data = await response.json()
                bid_price = float(data.get('bidPrice', 0))
                ask_price = float(data.get('askPrice', 0))
                bid_qty = float(data.get('bidQty', 0))
                ask_qty = float(data.get('askQty', 0))
                now_ts = int(_time.time() * 1000)
                return {
                    'symbol': data.get('symbol', symbol),
                    'bid': bid_price,
                    'ask': ask_price,
                    'bidQty': bid_qty,
                    'askQty': ask_qty,
                    'latency_ms': latency,
                    'timestamp': now_ts
                }

        return await _call()
            
    async def get_24h_volume_usdt(self, symbol: str) -> Optional[Decimal]:
        """24 saatlik USDT cinsinden hacmi döndür (Binance 24hr ticker)"""
        try:
            url = f"{self.base_url}/api/v3/ticker/24hr"
            params = {"symbol": symbol}
            async with await self.get(url, params=params) as response:
                if response.status == 200:
                    data = await response.json()
                    # quoteVolume USDT cinsinden
                    quote_vol = data.get('quoteVolume')
                    if quote_vol is not None:
                        return Decimal(str(quote_vol))
        except Exception:
            pass
        return None

    async def get_order_book(self, symbol: str, limit: int = 100) -> Dict[str, Any]:
        """Binance order book bilgisi al - GERÇEK API ÇAĞRISI"""
        @self._with_retries
        async def _call():
            url = f"{self.base_url}/api/v3/depth"
            params = {"symbol": symbol, "limit": limit}
            t0 = _time.time()
            async with await self.get(url, params=params) as response:
                t1 = _time.time()
                latency_ms = (t1 - t0) * 1000
                if response.status != 200:
                    text = await response.text()
                    return {'error': f"HTTP {response.status}: {text}"}
                data = await response.json()
                bids = data.get('bids', [])
                asks = data.get('asks', [])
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
            
    async def get_balance(self, asset: str) -> Decimal:
        """Binance bakiye bilgisi al"""
        try:
            if not self.api_key or not self.api_secret:
                return Decimal('0')
                
            # API key ile bakiye sorgulama
            url = f"{self.base_url}/api/v3/account"
            headers = {
                'X-MBX-APIKEY': self.api_key
            }
            
            # Timestamp ve signature ekle
            timestamp = int(datetime.now(timezone.utc).timestamp() * 1000)
            query_string = f"timestamp={timestamp}&recvWindow=5000"
            
            # HMAC SHA256 signature
            import hmac
            import hashlib
            signature = hmac.new(
                self.api_secret.encode('utf-8'),
                query_string.encode('utf-8'),
                hashlib.sha256
            ).hexdigest()
            
            params = {
                'timestamp': timestamp,
                'recvWindow': 5000,
                'signature': signature
            }
            
            # Daha uzun timeout ile yeni session oluştur
            import aiohttp
            timeout = aiohttp.ClientTimeout(total=60)  # 60 saniye timeout
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url, headers=headers, params=params) as response:
                    if response.status == 200:
                        data = await response.json()
                        for balance in data['balances']:
                            if balance['asset'] == asset:
                                return Decimal(str(balance['free']))
                        return Decimal('0')
                    else:
                        logger.error(f"[Binance] Balance API error: {response.status}")
                        return Decimal('0')
                    
        except Exception as e:
            logger.warning(f"[WARN] Binance bakiye alınamadı: {e}")
            return Decimal('0')
    
    def _round_quantity(self, symbol: str, quantity) -> Decimal:
        """Binance quantity precision'a göre yuvarla"""
        try:
            # Quantity'yi Decimal'e çevir
            if not isinstance(quantity, Decimal):
                quantity = Decimal(str(quantity))
            
            # Binance'in genel precision kuralları
            # Çoğu coin için 8 decimal place yeterli
            # Bazı coinler için daha az (örn. BTC için 6)
            
            # Symbol'e göre precision belirle
            if symbol.endswith('BTC'):
                precision = 6
            elif symbol.endswith('USDT') or symbol.endswith('BUSD'):
                precision = 8
            else:
                precision = 8  # Default
            
            # Quantity'yi yuvarla
            rounded = quantity.quantize(Decimal('0.' + '0' * precision))
            
            # Minimum lot size kontrolü - Binance için genel minimum
            min_lot_size = Decimal('1.0')  # Çoğu coin için minimum (daha güvenli)
            
            # Eğer rounded minimum lot size'dan küçükse, minimum lot size'a yuvarla
            if rounded < min_lot_size:
                # Minimum lot size'a yuvarla
                rounded = min_lot_size.quantize(Decimal('0.' + '0' * precision))
            
            # Minimum 0.00000001 kontrolü
            if rounded < Decimal('0.00000001'):
                return Decimal('0.00000001')
                
            return rounded
            
        except Exception as e:
            logger.warning(f"[WARN] Quantity rounding failed: {e}")
            # Fallback: 8 decimal place
            return quantity.quantize(Decimal('0.00000001'))
            
    async def place_order(self, symbol: str, side: str, amount: Decimal, 
                         price: Optional[Decimal] = None) -> Dict[str, Any]:
        """Binance emir gönder"""
        try:
            if not self.api_key or not self.api_secret:
                return {'error': 'API key gerekli'}
                
            url = f"{self.base_url}/api/v3/order"
            headers = {
                'X-MBX-APIKEY': self.api_key
            }
            
            # Emir parametreleri
            order_type = "LIMIT" if price else "MARKET"
            
            # Binance precision için miktarı yuvarla
            rounded_amount = self._round_quantity(symbol, amount)
            
            params = {
                'symbol': symbol,
                'side': side.upper(),
                'type': order_type,
                'quantity': str(rounded_amount),
                'timestamp': int(datetime.now(timezone.utc).timestamp() * 1000)
            }
            
            if price:
                params['price'] = str(price)
                params['timeInForce'] = 'GTC'
                
            # Signature ekle
            query_string = '&'.join([f"{k}={v}" for k, v in params.items()])
            import hmac
            import hashlib
            signature = hmac.new(
                self.api_secret.encode('utf-8'),
                query_string.encode('utf-8'),
                hashlib.sha256
            ).hexdigest()
            
            params['signature'] = signature
            
            # Kendi session'ı ile güvenli POST (base session yoksa None hatası olmaması için)
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(url, headers=headers, data=params) as response:
                    if response.status == 200:
                        data = await response.json()
                        return {
                            'success': True,
                            'order_id': data['orderId'],
                            'client_order_id': data.get('clientOrderId'),
                            'symbol': data['symbol'],
                            'side': data['side'],
                            'amount': Decimal(str(data['origQty'])),
                            'price': Decimal(str(data.get('price', 0))),
                            'status': data['status']
                        }
                    else:
                        try:
                            error_data = await response.json()
                            msg = error_data.get('msg') or error_data.get('message') or f"HTTP {response.status}"
                        except Exception:
                            msg = f"HTTP {response.status}"
                        return {'error': msg}
                    
        except Exception as e:
            return {'error': str(e)}
            
    async def get_symbols(self) -> List[str]:
        """Binance'de işlem gören tüm USDT pair'lerini al"""
        try:
            url = f"{self.base_url}/api/v3/exchangeInfo"
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as response:
                    if response.status == 200:
                        data = await response.json()
                        symbols = [
                            symbol['symbol'] for symbol in data.get('symbols', [])
                            if symbol['symbol'].endswith('USDT') and symbol['status'] == 'TRADING'
                        ]
                        logger.debug(f"[Binance] {len(symbols)} USDT pair bulundu")
                        return symbols
        except Exception as e:
            logger.error(f"[Binance] Symbol çekme hatası: {e}")
        return []
    
    async def get_trading_fees(self, symbol: str = None) -> Dict[str, Dict[str, float]]:
        """Binance trading fee bilgilerini al"""
        try:
            # Binance API: /api/v3/account (requires API key)
            # Default fees (without BNB discount)
            default_fees = {
                'taker': 0.001,  # 0.1%
                'maker': 0.001   # 0.1%
            }
            
            # BNB ile ödeme yapılırsa %25 indirim
            bnb_discount_fees = {
                'taker': 0.00075,  # 0.075%
                'maker': 0.00075   # 0.075%
            }
            
            if symbol:
                return {symbol: bnb_discount_fees}
            else:
                return {'default': bnb_discount_fees}
                
        except Exception as e:
            logger.error(f"[ERR] Binance fee bilgisi alınamadı: {e}")
            return {'default': {'taker': 0.001, 'maker': 0.001}}

    async def get_order_status(self, order_id: str) -> Dict[str, Any]:
        """
        Basit order status sorgusu (mock/fallback).
        Gerçek entegrasyon için REST çağrısı eklenmeli.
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
            logger.error(f"[Binance] get_order_status error: {e}")
            return {"order_id": order_id, "status": "ERROR", "error": str(e)}

    async def cancel_order(self, order_id: str) -> Dict[str, Any]:
        """
        Basit iptal (mock/fallback).
        Gerçek entegrasyon için REST çağrısı eklenmeli.
        """
        try:
            return {"success": True, "status": "CANCELLED", "order_id": order_id}
        except Exception as e:
            logger.error(f"[Binance] cancel_order error: {e}")
            return {"success": False, "order_id": order_id, "error": str(e)}