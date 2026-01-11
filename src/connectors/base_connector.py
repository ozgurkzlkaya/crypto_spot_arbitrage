"""
Base Exchange Connector
Tüm exchange connector'ları için temel sınıf
"""
import asyncio
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Any
import aiohttp
import json
import time

logger = logging.getLogger(__name__)

class BaseConnector(ABC):
    """Tüm exchange connector'ları için temel sınıf"""
    
    def __init__(self, name: str, base_url: str, websocket_url: str, 
                 api_key: str = "", api_secret: str = ""):
        self.name = name
        self.base_url = base_url
        self.websocket_url = websocket_url
        self.api_key = api_key
        self.api_secret = api_secret
        self.session: Optional[aiohttp.ClientSession] = None
        self.websocket: Optional[websockets.WebSocketServerProtocol] = None
        self.prices: Dict[str, Decimal] = {}
        self.order_books: Dict[str, Dict] = {}
        self.balances: Dict[str, Decimal] = {}
        self.last_update: Dict[str, datetime] = {}
        self.rate_limit_delay = 1.0
        
        # Sembol keşfi cache'i
        self._symbol_support_cache: Dict[str, bool] = {}
        
        # Token-bucket rate limiter (isteğe bağlı)
        self._rate_capacity_per_min = 120  # dakika başına izinli istek
        self._rate_tokens = self._rate_capacity_per_min
        self._rate_last_refill = time.time()
        
    async def __aenter__(self):
        """Async context manager entry"""
        await self.connect()
        return self
        
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit"""
        await self.disconnect()
        
    async def connect(self):
        """REST ve WebSocket bağlantılarını kur"""
        try:
            import ssl
            import certifi
            # SSL context oluştur - Windows uyumlu
            ssl_context = ssl.create_default_context(cafile=certifi.where())
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE
            ssl_context.set_ciphers('DEFAULT@SECLEVEL=1')
            
            # REST session oluştur
            timeout = aiohttp.ClientTimeout(total=30)
            connector = aiohttp.TCPConnector(ssl=ssl_context, limit=100, limit_per_host=30)
            self.session = aiohttp.ClientSession(timeout=timeout, connector=connector)
            
            # WebSocket bağlantısını kur
            await self._connect_websocket()
            
            logger.info(f"[OK] {self.name} bağlantısı kuruldu")
            
        except Exception as e:
            logger.error(f"[ERR] {self.name} bağlantı hatası: {e}")
            raise
            
    async def disconnect(self):
        """Bağlantıları kapat"""
        try:
            if self.websocket:
                await self.websocket.close()
            if self.session:
                await self.session.close()
            logger.info(f"[CONN] {self.name} bağlantısı kapatıldı")
        except Exception as e:
            logger.error(f"[ERR] {self.name} kapatma hatası: {e}")
            
    @abstractmethod
    async def _connect_websocket(self):
        """WebSocket bağlantısını kur - her exchange için özel"""
        pass
        
    @abstractmethod
    async def get_ticker(self, symbol: str) -> Dict[str, Any]:
        """Ticker bilgisi al - her exchange için özel"""
        pass
        
    @abstractmethod
    async def get_order_book(self, symbol: str, limit: int = 100) -> Dict[str, Any]:
        """Order book bilgisi al - her exchange için özel"""
        pass
        
    @abstractmethod
    async def get_balance(self, asset: str) -> Decimal:
        """Bakiye bilgisi al - her exchange için özel"""
        pass
        
    @abstractmethod
    async def place_order(self, symbol: str, side: str, amount: Decimal, 
                         price: Optional[Decimal] = None) -> Dict[str, Any]:
        """Emir gönder - her exchange için özel"""
        pass
        
    @abstractmethod
    async def get_trading_fees(self, symbol: str = None) -> Dict[str, Dict[str, float]]:
        """Trading fee bilgilerini al (taker/maker)"""
        pass
    
    @abstractmethod
    async def get_symbols(self) -> List[str]:
        """Borsada işlem gören tüm sembolleri al"""
        pass
        
    async def get_all_prices(self, symbols: List[str]) -> Dict[str, Decimal]:
        """Tüm semboller için fiyat bilgisi al"""
        prices = {}
        for symbol in symbols:
            try:
                ticker = await self.get_ticker(symbol)
                if 'price' in ticker:
                    prices[symbol] = Decimal(str(ticker['price']))
                    self.last_update[symbol] = datetime.now(timezone.utc)
                await asyncio.sleep(self.rate_limit_delay)
            except Exception as e:
                logger.warning(f"[WARN] {self.name} {symbol} fiyat alınamadı: {e}")
                
        return prices
        
    async def get_all_order_books(self, symbols: List[str]) -> Dict[str, Dict]:
        """Tüm semboller için order book bilgisi al"""
        order_books = {}
        for symbol in symbols:
            try:
                order_book = await self.get_order_book(symbol)
                order_books[symbol] = order_book
                await asyncio.sleep(self.rate_limit_delay)
            except Exception as e:
                logger.warning(f"[WARN] {self.name} {symbol} order book alınamadı: {e}")
                
        return order_books
        
    def get_price(self, symbol: str) -> Optional[Decimal]:
        """Cache'den fiyat bilgisi al"""
        return self.prices.get(symbol)
        
    def get_order_book(self, symbol: str) -> Optional[Dict]:
        """Cache'den order book bilgisi al"""
        return self.order_books.get(symbol)
        
    def is_price_fresh(self, symbol: str, max_age_seconds: int = 30) -> bool:
        """Fiyat bilgisinin güncel olup olmadığını kontrol et"""
        if symbol not in self.last_update:
            return False
        age = (datetime.now(timezone.utc) - self.last_update[symbol]).total_seconds()
        return age <= max_age_seconds

    async def is_symbol_listed(self, symbol: str) -> bool:
        """Varsayılan: bilinmiyor ise True. Borsaya özel sınıflar override edebilir."""
        cached = self._symbol_support_cache.get(symbol)
        if cached is not None:
            return cached
        self._symbol_support_cache[symbol] = True
        return True

    async def _rate_limit(self):
        """Basit token-bucket rate limiter: dakika başına N istek."""
        now = time.time()
        # token yenileme
        elapsed = now - self._rate_last_refill
        if elapsed >= 60:
            refill_count = int(elapsed // 60)
            self._rate_tokens = min(
                self._rate_capacity_per_min,
                self._rate_tokens + refill_count * self._rate_capacity_per_min
            )
            self._rate_last_refill = now
        # token yoksa bekle
        while self._rate_tokens <= 0:
            await asyncio.sleep(0.2)
            return await self._rate_limit()
        self._rate_tokens -= 1

    async def get(self, url: str, **kwargs):
        """Rate limited GET wrapper."""
        await self._rate_limit()
        return await self.session.get(url, **kwargs)

    async def post(self, url: str, **kwargs):
        """Rate limited POST wrapper."""
        await self._rate_limit()
        return await self.session.post(url, **kwargs)
