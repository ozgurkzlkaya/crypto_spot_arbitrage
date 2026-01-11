"""
Rate Limiter
- Token bucket algorithm
- Per-exchange rate limiting
- Adaptive rate limiting
"""

import asyncio
import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
from collections import deque

logger = logging.getLogger(__name__)

class RateLimiter:
    """Rate limiting sistemi"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        
        # Rate limits per exchange (requests per second)
        self.rate_limits = {
            'binance': config.get('rate_limits', {}).get('binance', 10),
            'kucoin': config.get('rate_limits', {}).get('kucoin', 10),
            'okx': config.get('rate_limits', {}).get('okx', 10)
        }
        
        # Token buckets per exchange
        self.buckets = {}
        self.last_refill = {}
        
        # Request history for adaptive limiting
        self.request_history = {}
        self.error_history = {}
        
        # Initialize buckets
        for exchange, limit in self.rate_limits.items():
            self.buckets[exchange] = limit
            self.last_refill[exchange] = datetime.now()
            self.request_history[exchange] = deque(maxlen=100)
            self.error_history[exchange] = deque(maxlen=50)
        
        logger.info("[RateLimiter] Initialized")
        for exchange, limit in self.rate_limits.items():
            logger.info(f"  {exchange}: {limit} req/s")
    
    async def acquire(self, exchange: str, cost: int = 1) -> bool:
        """Rate limit token al"""
        if exchange not in self.buckets:
            logger.warning(f"[RateLimiter] Unknown exchange: {exchange}")
            return True
        
        # Bucket'ı refill et
        await self._refill_bucket(exchange)
        
        # Token var mı kontrol et
        if self.buckets[exchange] >= cost:
            self.buckets[exchange] -= cost
            self.request_history[exchange].append(datetime.now())
            return True
        
        # Token yok, bekle
        wait_time = self._calculate_wait_time(exchange, cost)
        logger.debug(f"[RateLimiter] {exchange}: Rate limit reached, waiting {wait_time:.2f}s")
        await asyncio.sleep(wait_time)
        
        # Tekrar dene
        return await self.acquire(exchange, cost)
    
    async def _refill_bucket(self, exchange: str):
        """Bucket'ı refill et (token bucket algorithm)"""
        now = datetime.now()
        time_passed = (now - self.last_refill[exchange]).total_seconds()
        
        if time_passed >= 1.0:
            # Her saniye bucket'ı doldur
            refill_amount = int(time_passed * self.rate_limits[exchange])
            self.buckets[exchange] = min(
                self.buckets[exchange] + refill_amount,
                self.rate_limits[exchange]
            )
            self.last_refill[exchange] = now
    
    def _calculate_wait_time(self, exchange: str, cost: int) -> float:
        """Bekleme süresini hesapla"""
        # Basit hesaplama: eksik token sayısı / rate limit
        missing_tokens = cost - self.buckets[exchange]
        wait_time = missing_tokens / self.rate_limits[exchange]
        return max(0.1, wait_time)
    
    def record_error(self, exchange: str, error_type: str):
        """Hata kaydı (adaptive limiting için)"""
        self.error_history[exchange].append({
            'timestamp': datetime.now(),
            'error_type': error_type
        })
        
        # Son 10 saniyede çok fazla hata varsa rate limit'i düşür
        recent_errors = [
            e for e in self.error_history[exchange]
            if (datetime.now() - e['timestamp']).total_seconds() < 10
        ]
        
        if len(recent_errors) > 5:
            self._reduce_rate_limit(exchange)
    
    def _reduce_rate_limit(self, exchange: str):
        """Rate limit'i geçici olarak düşür"""
        old_limit = self.rate_limits[exchange]
        new_limit = max(1, int(old_limit * 0.5))
        
        if new_limit != old_limit:
            self.rate_limits[exchange] = new_limit
            self.buckets[exchange] = new_limit
            logger.warning(f"[RateLimiter] {exchange}: Rate limit reduced to {new_limit} req/s due to errors")
    
    def _increase_rate_limit(self, exchange: str):
        """Rate limit'i artır (başarılı performans sonrası)"""
        original_limit = self.config.get('rate_limits', {}).get(exchange, 10)
        current_limit = self.rate_limits[exchange]
        
        if current_limit < original_limit:
            new_limit = min(original_limit, int(current_limit * 1.2))
            self.rate_limits[exchange] = new_limit
            logger.info(f"[RateLimiter] {exchange}: Rate limit increased to {new_limit} req/s")
    
    async def adaptive_adjustment(self):
        """Adaptive rate limit ayarlaması (periyodik)"""
        for exchange in self.rate_limits.keys():
            # Son 60 saniyedeki error rate'i kontrol et
            recent_errors = [
                e for e in self.error_history[exchange]
                if (datetime.now() - e['timestamp']).total_seconds() < 60
            ]
            
            recent_requests = [
                r for r in self.request_history[exchange]
                if (datetime.now() - r).total_seconds() < 60
            ]
            
            if len(recent_requests) > 0:
                error_rate = len(recent_errors) / len(recent_requests)
                
                if error_rate > 0.1:  # %10'dan fazla hata
                    self._reduce_rate_limit(exchange)
                elif error_rate < 0.01:  # %1'den az hata
                    self._increase_rate_limit(exchange)
    
    def get_stats(self) -> Dict[str, Any]:
        """Rate limiter istatistikleri"""
        stats = {}
        
        for exchange in self.rate_limits.keys():
            recent_requests = [
                r for r in self.request_history[exchange]
                if (datetime.now() - r).total_seconds() < 60
            ]
            
            recent_errors = [
                e for e in self.error_history[exchange]
                if (datetime.now() - e['timestamp']).total_seconds() < 60
            ]
            
            stats[exchange] = {
                'rate_limit': self.rate_limits[exchange],
                'available_tokens': self.buckets[exchange],
                'requests_last_60s': len(recent_requests),
                'errors_last_60s': len(recent_errors),
                'error_rate': len(recent_errors) / max(1, len(recent_requests))
            }
        
        return stats
    
    def reset_limits(self, exchange: Optional[str] = None):
        """Rate limit'leri sıfırla"""
        if exchange:
            original_limit = self.config.get('rate_limits', {}).get(exchange, 10)
            self.rate_limits[exchange] = original_limit
            self.buckets[exchange] = original_limit
            logger.info(f"[RateLimiter] {exchange}: Limits reset")
        else:
            for exch in self.rate_limits.keys():
                self.reset_limits(exch)
            logger.info("[RateLimiter] All limits reset")
    
    def reload_config(self, new_config: Dict[str, Any]):
        """Config'i yeniden yükle ve rate limit'leri güncelle"""
        self.config = new_config
        
        # Yeni rate limit'leri yükle
        new_rate_limits = {
            'binance': new_config.get('rate_limits', {}).get('binance', 10),
            'kucoin': new_config.get('rate_limits', {}).get('kucoin', 10),
            'okx': new_config.get('rate_limits', {}).get('okx', 10)
        }
        
        # Mevcut limitleri güncelle
        for exchange, new_limit in new_rate_limits.items():
            old_limit = self.rate_limits.get(exchange, 10)
            if new_limit != old_limit:
                self.rate_limits[exchange] = new_limit
                # Bucket'ı da güncelle (mevcut token sayısını koru, max'ı güncelle)
                self.buckets[exchange] = min(self.buckets.get(exchange, new_limit), new_limit)
                logger.info(f"[RateLimiter] {exchange}: Rate limit güncellendi {old_limit} -> {new_limit} req/s")
        
        logger.info("[RateLimiter] Config reloaded successfully")