"""
Latency Monitor - Tracks and monitors exchange API latency
"""

import logging
import time
from typing import Dict, List
from collections import deque
from datetime import datetime

logger = logging.getLogger(__name__)

class LatencyMonitor:
    def __init__(self, config):
        """
        Initialize latency monitor
        
        Args:
            config: Configuration dict
        """
        self.config = config
        self.stats = {}  # {exchange: {event: deque([latencies])}}
        self.max_samples = 100  # Keep last 100 samples per event
        self.healthy_threshold = 1.5  # seconds
        self.warning_threshold = 3.0  # seconds
        
    def record(self, exchange: str, event: str, duration: float):
        """
        Record latency measurement
        
        Args:
            exchange: Exchange name
            event: Event type (e.g., 'order_place', 'ticker_fetch')
            duration: Duration in seconds
        """
        if exchange not in self.stats:
            self.stats[exchange] = {}
        
        if event not in self.stats[exchange]:
            self.stats[exchange][event] = deque(maxlen=self.max_samples)
        
        self.stats[exchange][event].append(duration)
        
        # Log if slow
        if duration > self.warning_threshold:
            logger.warning(f"[Latency] SLOW {event} on {exchange}: {duration:.2f}s")
        elif duration > self.healthy_threshold:
            logger.debug(f"[Latency] High {event} on {exchange}: {duration:.2f}s")
    
    def average(self, exchange: str, event: str) -> float:
        """Get average latency for exchange/event"""
        samples = self.stats.get(exchange, {}).get(event, [])
        if not samples:
            return None
        return sum(samples) / len(samples)
    
    def p95(self, exchange: str, event: str) -> float:
        """Get 95th percentile latency"""
        samples = self.stats.get(exchange, {}).get(event, [])
        if not samples:
            return None
        sorted_samples = sorted(samples)
        idx = int(len(sorted_samples) * 0.95)
        return sorted_samples[min(idx, len(sorted_samples) - 1)]
    
    def healthy(self, exchange: str, event: str = None) -> bool:
        """
        Check if exchange is healthy (low latency)
        
        Args:
            exchange: Exchange name
            event: Specific event to check (if None, checks all events)
            
        Returns:
            True if healthy, False if high latency
        """
        if event:
            avg = self.average(exchange, event)
            return avg is None or avg < self.healthy_threshold
        else:
            # Check all events for this exchange
            if exchange not in self.stats:
                return True  # No data yet, assume healthy
            
            for event_type in self.stats[exchange].keys():
                avg = self.average(exchange, event_type)
                if avg and avg >= self.healthy_threshold:
                    return False
            
            return True
    
    def get_stats(self, exchange: str = None) -> Dict:
        """
        Get latency statistics
        
        Args:
            exchange: Exchange name (if None, returns all)
            
        Returns:
            Dict of statistics
        """
        if exchange:
            stats = {}
            for event, samples in self.stats.get(exchange, {}).items():
                if samples:
                    stats[event] = {
                        'avg': sum(samples) / len(samples),
                        'min': min(samples),
                        'max': max(samples),
                        'p95': self.p95(exchange, event),
                        'samples': len(samples)
                    }
            return stats
        else:
            all_stats = {}
            for ex in self.stats.keys():
                all_stats[ex] = self.get_stats(ex)
            return all_stats
    
    def get_health_report(self) -> Dict:
        """Generate health report for all exchanges"""
        report = {
            'timestamp': datetime.now().isoformat(),
            'exchanges': {}
        }
        
        for exchange in self.stats.keys():
            is_healthy = self.healthy(exchange)
            stats = self.get_stats(exchange)
            
            report['exchanges'][exchange] = {
                'healthy': is_healthy,
                'stats': stats
            }
        
        return report
    
    def reset(self, exchange: str = None, event: str = None):
        """Reset statistics"""
        if exchange and event:
            if exchange in self.stats and event in self.stats[exchange]:
                self.stats[exchange][event].clear()
        elif exchange:
            if exchange in self.stats:
                self.stats[exchange].clear()
        else:
            self.stats.clear()
        
        logger.info(f"[Latency] Stats reset")


class LatencyDecorator:
    """Decorator to measure function latency"""
    
    def __init__(self, monitor: LatencyMonitor, exchange: str, event: str):
        self.monitor = monitor
        self.exchange = exchange
        self.event = event
    
    def __call__(self, func):
        async def wrapper(*args, **kwargs):
            start = time.time()
            try:
                result = await func(*args, **kwargs)
                return result
            finally:
                duration = time.time() - start
                self.monitor.record(self.exchange, self.event, duration)
        
        return wrapper

