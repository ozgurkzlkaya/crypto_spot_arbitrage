"""
Rate Limiter - API çağrı limitlerini yönetir
Borsa başına farklı limitler ve throttling mekanizması
"""
import asyncio
import time
import logging
from typing import Dict, Optional
from collections import defaultdict, deque
from dataclasses import dataclass
from .behavior_monitor import behavior_monitor

logger = logging.getLogger(__name__)

@dataclass
class RateLimit:
    """Rate limit konfigürasyonu"""
    requests_per_minute: int
    requests_per_second: int
    burst_limit: int = 10  # Ani patlama limiti
    
class RateLimiter:
    """API çağrı limitlerini yöneten sınıf"""
    
    def __init__(self):
        # Borsa başına rate limitler
        self.limits = {
            'binance': RateLimit(
                requests_per_minute=1200,  # 1200 request / dakika
                requests_per_second=20,    # 20 request / saniye
                burst_limit=30
            ),
            'kucoin': RateLimit(
                requests_per_minute=6000,  # 100 request / saniye = 6000 / dakika
                requests_per_second=100,   # 100 request / saniye
                burst_limit=150
            ),
            'bybit': RateLimit(
                requests_per_minute=3000,  # 50 request / saniye = 3000 / dakika
                requests_per_second=50,    # 50 request / saniye
                burst_limit=75
            )
        }
        
        # Her borsa için çağrı geçmişi
        self.call_history: Dict[str, deque] = defaultdict(lambda: deque())
        
        # Bekleme süreleri
        self.wait_times: Dict[str, float] = defaultdict(float)
        
        # API çağrı öncelikleri
        self.priorities = {
            'balance': 1,      # En yüksek öncelik
            'orderbook': 2,    # Orta öncelik
            'ticker': 3,       # Düşük öncelik
            'order': 1,        # En yüksek öncelik (işlem)
            'history': 4       # En düşük öncelik
        }
        
        # Bekleyen istekler
        self.pending_requests: Dict[str, asyncio.Queue] = defaultdict(asyncio.Queue)
        
    async def wait_if_needed(self, exchange: str, request_type: str = 'ticker') -> bool:
        """Gerekirse API çağrısı için bekle"""
        try:
            limit = self.limits.get(exchange)
            if not limit:
                logger.warning(f"[RateLimit] Bilinmeyen exchange: {exchange}")
                return True
                
            now = time.time()
            history = self.call_history[exchange]
            
            # Eski kayıtları temizle (1 dakikadan eski)
            while history and now - history[0] > 60:
                history.popleft()
                
            # Son 1 saniyedeki çağrıları say
            recent_calls = sum(1 for timestamp in history if now - timestamp <= 1.0)
            
            # Rate limit kontrolü
            if recent_calls >= limit.requests_per_second:
                wait_time = 1.0 - (now - history[0]) if history else 1.0
                if wait_time > 0:
                    logger.info(f"[RateLimit] {exchange} rate limit - {wait_time:.2f}s bekleniyor")
                    await asyncio.sleep(wait_time)
                    return True
                    
            # Dakikalık limit kontrolü
            if len(history) >= limit.requests_per_minute:
                oldest_call = history[0]
                wait_time = 60.0 - (now - oldest_call)
                if wait_time > 0:
                    logger.warning(f"[RateLimit] {exchange} dakikalık limit - {wait_time:.2f}s bekleniyor")
                    await asyncio.sleep(wait_time)
                    return True
                    
            # Çağrıyı kaydet
            history.append(now)
            
            # Öncelik bazlı ek bekleme
            priority = self.priorities.get(request_type, 3)
            if priority > 2:  # Düşük öncelikli istekler için ek bekleme
                await asyncio.sleep(0.1)
                
            return True
            
        except Exception as e:
            logger.error(f"[RateLimit] Hata: {e}")
            return False
            
    def get_usage_stats(self, exchange: str) -> Dict[str, float]:
        """Exchange kullanım istatistiklerini al"""
        try:
            limit = self.limits.get(exchange)
            if not limit:
                return {}
                
            now = time.time()
            history = self.call_history[exchange]
            
            # Son 1 dakikadaki çağrı sayısı
            recent_calls = sum(1 for timestamp in history if now - timestamp <= 60)
            
            # Son 1 saniyedeki çağrı sayısı
            very_recent_calls = sum(1 for timestamp in history if now - timestamp <= 1.0)
            
            return {
                'calls_per_minute': recent_calls,
                'calls_per_second': very_recent_calls,
                'minute_limit': limit.requests_per_minute,
                'second_limit': limit.requests_per_second,
                'minute_usage_pct': (recent_calls / limit.requests_per_minute) * 100,
                'second_usage_pct': (very_recent_calls / limit.requests_per_second) * 100
            }
            
        except Exception as e:
            logger.error(f"[RateLimit] Stats hatası: {e}")
            return {}
            
    def is_healthy(self, exchange: str) -> bool:
        """Exchange rate limit sağlığını kontrol et"""
        try:
            stats = self.get_usage_stats(exchange)
            if not stats:
                return True
                
            # %80'den fazla kullanım varsa sağlıksız
            return stats.get('minute_usage_pct', 0) < 80 and stats.get('second_usage_pct', 0) < 80
            
        except Exception as e:
            logger.error(f"[RateLimit] Health check hatası: {e}")
            return True
            
    async def smart_delay(self, exchange: str, request_type: str = 'ticker') -> None:
        """Akıllı gecikme - insan davranışını taklit eder"""
        try:
            # Exchange adını kontrol et
            if exchange not in ['binance', 'kucoin', 'bybit']:
                logger.warning(f"[RateLimit] Bilinmeyen exchange: {exchange}")
                exchange = 'binance'  # Default olarak binance kullan
            
            # Temel rate limit kontrolü
            await self.wait_if_needed(exchange, request_type)
            
            # Behavior monitor'dan insan benzeri gecikme al
            human_delay = await behavior_monitor.get_human_delay()
            
            # İstek tipine göre gecikme ayarla
            if request_type == 'balance':
                # Bakiye kontrolü - daha sık yapılabilir
                delay = human_delay * 0.5
            elif request_type == 'order':
                # Emir işlemleri - daha dikkatli
                delay = human_delay * 1.5
            elif request_type == 'orderbook':
                # Orderbook - orta gecikme
                delay = human_delay * 1.0
            else:
                # Ticker ve diğerleri - normal gecikme
                delay = human_delay * 0.8
                
            # API çağrısını kaydet
            behavior_monitor.record_api_call(exchange, request_type)
            
            if delay > 0:
                await asyncio.sleep(delay)
                
        except Exception as e:
            logger.error(f"[RateLimit] Smart delay hatası: {e}")
            
    def log_usage(self, exchange: str) -> None:
        """Kullanım istatistiklerini logla"""
        try:
            stats = self.get_usage_stats(exchange)
            if stats:
                logger.info(f"[RateLimit] {exchange.upper()}: "
                          f"{stats['calls_per_minute']}/{stats['minute_limit']} "
                          f"({stats['minute_usage_pct']:.1f}%) "
                          f"| {stats['calls_per_second']}/{stats['second_limit']} "
                          f"({stats['second_usage_pct']:.1f}%)")
        except Exception as e:
            logger.error(f"[RateLimit] Log hatası: {e}")

# Global rate limiter instance
rate_limiter = RateLimiter()
