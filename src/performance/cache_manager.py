"""
Cache Manager
- In-memory caching
- Redis integration
- TTL management
"""

import asyncio
import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
import json
import hashlib

logger = logging.getLogger(__name__)

class CacheManager:
    """Cache yönetim sistemi"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.cache_enabled = config.get('performance', {}).get('cache_enabled', True)
        self.default_ttl = config.get('performance', {}).get('cache_ttl_seconds', 60)
        self.max_cache_size = config.get('performance', {}).get('max_cache_size', 10000)
        
        # In-memory cache
        self.cache = {}
        self.cache_timestamps = {}
        self.cache_hits = 0
        self.cache_misses = 0
        
        # Redis connection (optional)
        self.redis_client = None
        
        logger.info("[CacheManager] Initialized")
        logger.info(f"  Cache enabled: {self.cache_enabled}")
        logger.info(f"  Default TTL: {self.default_ttl}s")
        logger.info(f"  Max cache size: {self.max_cache_size}")
    
    def _generate_cache_key(self, key_parts: Dict[str, Any]) -> str:
        """Cache key oluştur"""
        key_str = json.dumps(key_parts, sort_keys=True)
        return hashlib.md5(key_str.encode()).hexdigest()
    
    async def get(self, key: str) -> Optional[Any]:
        """Cache'den veri al"""
        if not self.cache_enabled:
            return None
        
        # TTL kontrolü
        if key in self.cache_timestamps:
            timestamp = self.cache_timestamps[key]
            age = (datetime.now() - timestamp).total_seconds()
            
            if age > self.default_ttl:
                # Expired
                await self.delete(key)
                self.cache_misses += 1
                return None
        
        # Cache'den al
        if key in self.cache:
            self.cache_hits += 1
            logger.debug(f"[Cache] HIT: {key}")
            return self.cache[key]
        
        self.cache_misses += 1
        logger.debug(f"[Cache] MISS: {key}")
        return None
    
    async def set(self, key: str, value: Any, ttl: Optional[int] = None):
        """Cache'e veri kaydet"""
        if not self.cache_enabled:
            return
        
        # Max size kontrolü
        if len(self.cache) >= self.max_cache_size:
            await self._evict_oldest()
        
        self.cache[key] = value
        self.cache_timestamps[key] = datetime.now()
        
        logger.debug(f"[Cache] SET: {key}")
    
    async def delete(self, key: str):
        """Cache'den sil"""
        if key in self.cache:
            del self.cache[key]
        if key in self.cache_timestamps:
            del self.cache_timestamps[key]
        
        logger.debug(f"[Cache] DELETE: {key}")
    
    async def clear(self):
        """Tüm cache'i temizle"""
        self.cache.clear()
        self.cache_timestamps.clear()
        logger.info("[Cache] Cleared all cache")
    
    async def _evict_oldest(self):
        """En eski cache entry'yi sil (LRU)"""
        if not self.cache_timestamps:
            return
        
        oldest_key = min(self.cache_timestamps, key=self.cache_timestamps.get)
        await self.delete(oldest_key)
        logger.debug(f"[Cache] Evicted oldest: {oldest_key}")
    
    async def get_price_data(self, exchange: str, symbol: str) -> Optional[Dict[str, Any]]:
        """Fiyat verisini cache'den al"""
        key_parts = {'type': 'price', 'exchange': exchange, 'symbol': symbol}
        cache_key = self._generate_cache_key(key_parts)
        return await self.get(cache_key)
    
    async def set_price_data(self, exchange: str, symbol: str, data: Dict[str, Any], ttl: int = 5):
        """Fiyat verisini cache'e kaydet (kısa TTL)"""
        key_parts = {'type': 'price', 'exchange': exchange, 'symbol': symbol}
        cache_key = self._generate_cache_key(key_parts)
        await self.set(cache_key, data, ttl)
    
    async def get_orderbook(self, exchange: str, symbol: str) -> Optional[Dict[str, Any]]:
        """Orderbook'u cache'den al"""
        key_parts = {'type': 'orderbook', 'exchange': exchange, 'symbol': symbol}
        cache_key = self._generate_cache_key(key_parts)
        return await self.get(cache_key)
    
    async def set_orderbook(self, exchange: str, symbol: str, data: Dict[str, Any], ttl: int = 3):
        """Orderbook'u cache'e kaydet (çok kısa TTL)"""
        key_parts = {'type': 'orderbook', 'exchange': exchange, 'symbol': symbol}
        cache_key = self._generate_cache_key(key_parts)
        await self.set(cache_key, data, ttl)
    
    def get_stats(self) -> Dict[str, Any]:
        """Cache istatistikleri"""
        total_requests = self.cache_hits + self.cache_misses
        hit_rate = (self.cache_hits / max(1, total_requests)) * 100
        
        return {
            'cache_enabled': self.cache_enabled,
            'cache_size': len(self.cache),
            'max_cache_size': self.max_cache_size,
            'cache_hits': self.cache_hits,
            'cache_misses': self.cache_misses,
            'hit_rate': hit_rate,
            'total_requests': total_requests
        }
    
    def reset_stats(self):
        """İstatistikleri sıfırla"""
        self.cache_hits = 0
        self.cache_misses = 0
        logger.info("[Cache] Stats reset")
