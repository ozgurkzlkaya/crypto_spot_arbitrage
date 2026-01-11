"""
Prometheus Metrics Collection
- Performance metrics
- Trade metrics
- Risk metrics
- System health metrics
"""

import time
import logging
from typing import Dict, Any, Optional
from prometheus_client import Counter, Histogram, Gauge, Summary, CollectorRegistry, generate_latest
import asyncio
from datetime import datetime

logger = logging.getLogger(__name__)

class PrometheusMetrics:
    """Prometheus metrikleri toplama sistemi"""
    
    def __init__(self):
        # Registry oluştur
        self.registry = CollectorRegistry()
        
        # Trade metrikleri
        self.trades_total = Counter(
            'arbitrage_trades_total',
            'Total number of arbitrage trades',
            ['exchange_from', 'exchange_to', 'symbol', 'status'],
            registry=self.registry
        )
        
        self.trade_profit_usdt = Histogram(
            'arbitrage_trade_profit_usdt',
            'Trade profit in USDT',
            ['exchange_from', 'exchange_to', 'symbol'],
            buckets=[0.01, 0.05, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, float('inf')],
            registry=self.registry
        )
        
        self.trade_profit_pct = Histogram(
            'arbitrage_trade_profit_percentage',
            'Trade profit percentage',
            ['exchange_from', 'exchange_to', 'symbol'],
            buckets=[0.001, 0.005, 0.01, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0, float('inf')],
            registry=self.registry
        )
        
        # Performance metrikleri
        self.opportunity_scan_duration = Summary(
            'arbitrage_opportunity_scan_duration_seconds',
            'Time spent scanning for opportunities',
            registry=self.registry
        )
        
        self.api_request_duration = Histogram(
            'arbitrage_api_request_duration_seconds',
            'API request duration',
            ['exchange', 'endpoint'],
            buckets=[0.01, 0.05, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, float('inf')],
            registry=self.registry
        )
        
        self.api_requests_total = Counter(
            'arbitrage_api_requests_total',
            'Total API requests',
            ['exchange', 'endpoint', 'status'],
            registry=self.registry
        )
        
        # Risk metrikleri
        self.daily_pnl = Gauge(
            'arbitrage_daily_pnl_usdt',
            'Daily profit and loss in USDT',
            registry=self.registry
        )
        
        self.daily_pnl_pct = Gauge(
            'arbitrage_daily_pnl_percentage',
            'Daily profit and loss percentage',
            registry=self.registry
        )
        
        self.current_drawdown = Gauge(
            'arbitrage_current_drawdown_percentage',
            'Current drawdown percentage',
            registry=self.registry
        )
        
        self.risk_violations_total = Counter(
            'arbitrage_risk_violations_total',
            'Total risk violations',
            ['violation_type'],
            registry=self.registry
        )
        
        # Balance metrikleri
        self.balance_usdt = Gauge(
            'arbitrage_balance_usdt',
            'Current balance in USDT',
            ['exchange'],
            registry=self.registry
        )
        
        self.total_balance_usdt = Gauge(
            'arbitrage_total_balance_usdt',
            'Total balance across all exchanges',
            registry=self.registry
        )
        
        # System health metrikleri
        self.bot_status = Gauge(
            'arbitrage_bot_status',
            'Bot status (1=running, 0=stopped)',
            registry=self.registry
        )
        
        self.opportunities_found = Gauge(
            'arbitrage_opportunities_found',
            'Number of opportunities found in last scan',
            registry=self.registry
        )
        
        self.opportunities_executed = Gauge(
            'arbitrage_opportunities_executed',
            'Number of opportunities executed in last scan',
            registry=self.registry
        )
        
        # Error metrikleri
        self.errors_total = Counter(
            'arbitrage_errors_total',
            'Total errors',
            ['error_type', 'component'],
            registry=self.registry
        )
        
        # Latency metrikleri
        self.price_latency = Histogram(
            'arbitrage_price_latency_seconds',
            'Price data latency',
            ['exchange', 'symbol'],
            buckets=[0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0, 2.0, 5.0, float('inf')],
            registry=self.registry
        )
        
        logger.info("[PrometheusMetrics] Metrics system initialized")
    
    def record_trade(self, trade_data: Dict[str, Any]):
        """İşlem kaydı"""
        try:
            # Trade counter
            self.trades_total.labels(
                exchange_from=trade_data.get('buy_exchange', 'unknown'),
                exchange_to=trade_data.get('sell_exchange', 'unknown'),
                symbol=trade_data.get('symbol', 'unknown'),
                status='success' if trade_data.get('profit', 0) > 0 else 'loss'
            ).inc()
            
            # Profit metrics
            profit_usdt = trade_data.get('profit', 0)
            profit_pct = trade_data.get('profit_pct', 0)
            
            if profit_usdt > 0:
                self.trade_profit_usdt.labels(
                    exchange_from=trade_data.get('buy_exchange', 'unknown'),
                    exchange_to=trade_data.get('sell_exchange', 'unknown'),
                    symbol=trade_data.get('symbol', 'unknown')
                ).observe(profit_usdt)
            
            if profit_pct > 0:
                self.trade_profit_pct.labels(
                    exchange_from=trade_data.get('buy_exchange', 'unknown'),
                    exchange_to=trade_data.get('sell_exchange', 'unknown'),
                    symbol=trade_data.get('symbol', 'unknown')
                ).observe(profit_pct)
                
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error recording trade: {e}")
    
    def record_api_request(self, exchange: str, endpoint: str, duration: float, status: str = 'success'):
        """API isteği kaydı"""
        try:
            self.api_request_duration.labels(
                exchange=exchange,
                endpoint=endpoint
            ).observe(duration)
            
            self.api_requests_total.labels(
                exchange=exchange,
                endpoint=endpoint,
                status=status
            ).inc()
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error recording API request: {e}")
    
    def record_opportunity_scan(self, duration: float, opportunities_found: int, opportunities_executed: int):
        """Fırsat tarama kaydı"""
        try:
            self.opportunity_scan_duration.observe(duration)
            self.opportunities_found.set(opportunities_found)
            self.opportunities_executed.set(opportunities_executed)
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error recording opportunity scan: {e}")
    
    def update_risk_metrics(self, daily_pnl: float, daily_pnl_pct: float, drawdown: float):
        """Risk metrikleri güncelle"""
        try:
            self.daily_pnl.set(daily_pnl)
            self.daily_pnl_pct.set(daily_pnl_pct)
            self.current_drawdown.set(drawdown)
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error updating risk metrics: {e}")
    
    def update_balance_metrics(self, balances: Dict[str, float]):
        """Bakiye metrikleri güncelle"""
        try:
            total_balance = 0
            
            for exchange, balance in balances.items():
                self.balance_usdt.labels(exchange=exchange).set(balance)
                total_balance += balance
            
            self.total_balance_usdt.set(total_balance)
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error updating balance metrics: {e}")
    
    def update_bot_status(self, is_running: bool):
        """Bot durumu güncelle"""
        try:
            self.bot_status.set(1 if is_running else 0)
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error updating bot status: {e}")
    
    def record_error(self, error_type: str, component: str):
        """Hata kaydı"""
        try:
            self.errors_total.labels(
                error_type=error_type,
                component=component
            ).inc()
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error recording error: {e}")
    
    def record_risk_violation(self, violation_type: str):
        """Risk ihlali kaydı"""
        try:
            self.risk_violations_total.labels(
                violation_type=violation_type
            ).inc()
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error recording risk violation: {e}")
    
    def record_price_latency(self, exchange: str, symbol: str, latency: float):
        """Fiyat gecikmesi kaydı"""
        try:
            self.price_latency.labels(
                exchange=exchange,
                symbol=symbol
            ).observe(latency)
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error recording price latency: {e}")
    
    def get_metrics(self) -> str:
        """Prometheus formatında metrikleri döndür"""
        try:
            return generate_latest(self.registry).decode('utf-8')
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error generating metrics: {e}")
            return ""
    
    def get_metrics_summary(self) -> Dict[str, Any]:
        """Metrik özeti"""
        try:
            # Bu basit bir özet - gerçek uygulamada daha detaylı olabilir
            return {
                'timestamp': datetime.now().isoformat(),
                'registry_size': len(list(self.registry.collect())),
                'status': 'healthy'
            }
            
        except Exception as e:
            logger.error(f"[PrometheusMetrics] Error getting metrics summary: {e}")
            return {'error': str(e)}

# Global metrics instance
metrics = PrometheusMetrics()
