"""
Behavior Monitor - Anormal davranış tespiti ve önleme
Bot davranışını insan davranışına benzetmek için
"""
import asyncio
import time
import logging
from typing import Dict, List, Optional, Any
from collections import deque, defaultdict
from dataclasses import dataclass
import random

logger = logging.getLogger(__name__)

@dataclass
class BehaviorPattern:
    """Davranış kalıbı"""
    min_delay: float = 0.5      # Minimum gecikme (saniye)
    max_delay: float = 3.0      # Maksimum gecikme (saniye)
    burst_threshold: int = 5    # Patlama eşiği
    cooldown_time: float = 10.0 # Soğuma süresi

class BehaviorMonitor:
    """Davranış izleme ve kontrol sınıfı"""
    
    def __init__(self):
        # Davranış kalıpları
        self.patterns = {
            'normal': BehaviorPattern(0.5, 3.0, 10, 5.0),  # Daha toleranslı
            'conservative': BehaviorPattern(1.0, 5.0, 5, 10.0),
            'aggressive': BehaviorPattern(0.2, 1.5, 15, 3.0)  # Daha toleranslı
        }
        
        # Mevcut davranış modu
        self.current_mode = 'normal'
        
        # İşlem geçmişi
        self.trade_history: deque = deque(maxlen=100)
        self.api_call_history: Dict[str, deque] = defaultdict(lambda: deque(maxlen=50))
        
        # Anormal davranış sayaçları
        self.burst_count = 0
        self.last_burst_time = 0
        self.cooldown_until = 0
        
        # İnsan davranışı simülasyonu
        self.human_delays = [0.8, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0]
        self.current_delay_index = 0
        
    def record_trade(self, exchange: str, symbol: str, amount: float, side: str):
        """İşlem kaydı"""
        try:
            trade_record = {
                'timestamp': time.time(),
                'exchange': exchange,
                'symbol': symbol,
                'amount': amount,
                'side': side
            }
            self.trade_history.append(trade_record)
            
            # Anormal davranış kontrolü
            self._check_abnormal_behavior()
            
        except Exception as e:
            logger.error(f"[Behavior] Trade kayıt hatası: {e}")
            
    def record_api_call(self, exchange: str, endpoint: str):
        """API çağrısı kaydı"""
        try:
            call_record = {
                'timestamp': time.time(),
                'endpoint': endpoint
            }
            self.api_call_history[exchange].append(call_record)
            
        except Exception as e:
            logger.error(f"[Behavior] API call kayıt hatası: {e}")
            
    def _check_abnormal_behavior(self):
        """Anormal davranış kontrolü"""
        try:
            now = time.time()
            
            # Son 1 dakikadaki işlem sayısı
            recent_trades = sum(1 for trade in self.trade_history 
                              if now - trade['timestamp'] <= 60)
            
            # Son 30 saniyedeki işlem sayısı (daha toleranslı)
            very_recent_trades = sum(1 for trade in self.trade_history 
                                   if now - trade['timestamp'] <= 30)
            
            pattern = self.patterns[self.current_mode]
            
            # Patlama tespiti (daha toleranslı)
            if very_recent_trades >= pattern.burst_threshold:
                self.burst_count += 1
                self.last_burst_time = now
                self.cooldown_until = now + pattern.cooldown_time
                
                logger.warning(f"[Behavior] Patlama tespit edildi: {very_recent_trades} işlem/30s")
                logger.warning(f"[Behavior] Soğuma modu: {pattern.cooldown_time}s")
                
                # Daha konservatif moda geç
                if self.current_mode == 'normal':
                    self.current_mode = 'conservative'
                elif self.current_mode == 'aggressive':
                    self.current_mode = 'normal'
                    
            # Soğuma kontrolü
            if now < self.cooldown_until:
                return True  # Hala soğuma modunda
                
            # Normal moda dön
            if self.current_mode == 'conservative' and now - self.last_burst_time > 300:  # 5 dakika
                self.current_mode = 'normal'
                self.burst_count = 0
                logger.info("[Behavior] Normal moda dönüldü")
                
            return False
            
        except Exception as e:
            logger.error(f"[Behavior] Anormal davranış kontrol hatası: {e}")
            return False
            
    async def get_human_delay(self) -> float:
        """İnsan benzeri gecikme al"""
        try:
            # Soğuma modunda mı?
            if time.time() < self.cooldown_until:
                pattern = self.patterns[self.current_mode]
                delay = random.uniform(pattern.min_delay, pattern.max_delay)
                logger.info(f"[Behavior] Soğuma gecikmesi: {delay:.2f}s")
                return delay
                
            # Normal insan davranışı simülasyonu
            pattern = self.patterns[self.current_mode]
            
            # Rastgele gecikme
            base_delay = random.uniform(pattern.min_delay, pattern.max_delay)
            
            # İnsan davranışı varyasyonu
            if random.random() < 0.3:  # %30 ihtimalle daha uzun bekle
                base_delay *= random.uniform(1.5, 3.0)
                
            # Mevcut moda göre ayarla
            if self.current_mode == 'conservative':
                base_delay *= 1.5
            elif self.current_mode == 'aggressive':
                base_delay *= 0.7
                
            return base_delay
            
        except Exception as e:
            logger.error(f"[Behavior] Delay hesaplama hatası: {e}")
            return 1.0
            
    def get_behavior_stats(self) -> Dict[str, Any]:
        """Davranış istatistikleri"""
        try:
            now = time.time()
            
            # Son 1 dakikadaki işlem sayısı
            recent_trades = sum(1 for trade in self.trade_history 
                              if now - trade['timestamp'] <= 60)
            
            # Son 10 saniyedeki işlem sayısı
            very_recent_trades = sum(1 for trade in self.trade_history 
                                   if now - trade['timestamp'] <= 10)
            
            # API çağrı istatistikleri
            api_stats = {}
            for exchange, history in self.api_call_history.items():
                recent_calls = sum(1 for call in history 
                                 if now - call['timestamp'] <= 60)
                api_stats[exchange] = recent_calls
                
            return {
                'current_mode': self.current_mode,
                'trades_per_minute': recent_trades,
                'trades_per_10s': very_recent_trades,
                'burst_count': self.burst_count,
                'in_cooldown': time.time() < self.cooldown_until,
                'cooldown_remaining': max(0, self.cooldown_until - time.time()),
                'api_calls_per_minute': api_stats,
                'total_trades': len(self.trade_history)
            }
            
        except Exception as e:
            logger.error(f"[Behavior] Stats hatası: {e}")
            return {}
            
    def is_healthy(self) -> bool:
        """Davranış sağlığı kontrolü"""
        try:
            stats = self.get_behavior_stats()
            
            # Çok fazla patlama varsa sağlıksız
            if stats.get('burst_count', 0) > 3:
                return False
                
            # Çok fazla işlem varsa sağlıksız
            if stats.get('trades_per_minute', 0) > 20:
                return False
                
            return True
            
        except Exception as e:
            logger.error(f"[Behavior] Health check hatası: {e}")
            return True
            
    def force_conservative_mode(self, duration: float = 300.0):
        """Zorla konservatif moda geç"""
        try:
            self.current_mode = 'conservative'
            self.cooldown_until = time.time() + duration
            logger.warning(f"[Behavior] Zorla konservatif mod: {duration}s")
            
        except Exception as e:
            logger.error(f"[Behavior] Conservative mode hatası: {e}")

# Global behavior monitor instance
behavior_monitor = BehaviorMonitor()
