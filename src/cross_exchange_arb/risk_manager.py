"""
Cross Exchange Risk Manager
Risk yönetimi ve güvenlik kontrolleri
"""
import asyncio
import logging
from decimal import Decimal
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timezone, timedelta
import json

logger = logging.getLogger(__name__)

class CrossExchangeRiskManager:
    """Borsalar arası risk yönetimi sınıfı"""
    
    def __init__(self, max_open_arbitrages: int = 5,
                 max_position_size: float = 1000,
                 stop_loss_percent: float = 0.02,
                 max_daily_trades: int = 100,
                 max_daily_loss: float = 50,
                 test_mode: bool = False):
        self.max_open_arbitrages = max_open_arbitrages
        self.max_position_size = Decimal(str(max_position_size))
        self.stop_loss_percent = Decimal(str(stop_loss_percent))
        self.max_daily_trades = max_daily_trades
        self.max_daily_loss = Decimal(str(max_daily_loss))
        self.test_mode = test_mode
        
        # Risk metrikleri
        self.open_arbitrages = {}
        self.daily_trades = 0
        self.daily_loss = Decimal('0')
        self.daily_reset_time = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        
        # Exchange bazlı rate limitler
        self.exchange_rate_limits = {
            'binance': {'requests_per_minute': 1200, 'last_request': None},
            'kucoin': {'requests_per_minute': 600, 'last_request': None},
            'okx': {'requests_per_minute': 1000, 'last_request': None}
        }
        
        # Risk olayları
        self.risk_events = []
        
        # Alert callbacks
        self.alert_callbacks = []
        
        # Alert thresholds
        self.alert_thresholds = {
            'high_failure_rate': 0.5,  # 50% failure rate
            'low_success_rate': 50,     # 50% success rate
            'high_latency': 1000,       # 1000ms
            'negative_profit': 0,       # Negative profit
            'max_daily_loss_pct': 0.8   # 80% of max daily loss
        }
        
    async def check_opportunity_risk(self, opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """Fırsat riskini değerlendir"""
        try:
            risk_checks = {
                'position_size_ok': await self._check_position_size(opportunity),
                'daily_limits_ok': await self._check_daily_limits(),
                'open_arbitrages_ok': await self._check_open_arbitrages(),
                'exchange_rate_limits_ok': await self._check_exchange_rate_limits(opportunity),
                'liquidity_ok': await self._check_liquidity(opportunity),
                'volatility_ok': await self._check_volatility(opportunity)
            }
            
            # Genel risk skoru
            risk_score = sum(1 for check in risk_checks.values() if not check)
            risk_level = 'LOW' if risk_score == 0 else 'MEDIUM' if risk_score <= 2 else 'HIGH'
            
            # Risk onayı - test modunda tüm kontrolleri bypass et
            if self.test_mode:
                approved = True
                logger.info(f"[TEST] Risk onayı bypass edildi (test mode): {opportunity['symbol']} - Risk score: {risk_score}")
            else:
                approved = risk_score <= 2 and risk_checks['position_size_ok'] and risk_checks['daily_limits_ok']
                logger.info(f"[RISK] Normal mode - Risk score: {risk_score}, Position OK: {risk_checks['position_size_ok']}, Daily OK: {risk_checks['daily_limits_ok']}")
            
            result = {
                'approved': approved,
                'risk_level': risk_level,
                'risk_score': risk_score,
                'checks': risk_checks,
                'recommendations': await self._get_risk_recommendations(risk_checks)
            }
            
            if not approved:
                logger.warning(f"⚠️ Risk onayı reddedildi: {opportunity['symbol']} Risk: {risk_level}")
                await self._log_risk_event('OPPORTUNITY_REJECTED', opportunity, result)
                
            return result
            
        except Exception as e:
            logger.error(f"❌ Risk kontrolü hatası: {e}")
            return {
                'approved': False,
                'risk_level': 'HIGH',
                'risk_score': 999,
                'checks': {},
                'error': str(e)
            }
            
    async def _check_position_size(self, opportunity: Dict[str, Any]) -> bool:
        """Pozisyon büyüklüğünü kontrol et"""
        try:
            amount = opportunity.get('max_amount', Decimal('0'))
            price = opportunity.get('buy_price', Decimal('1'))
            position_value = amount * price
            
            if position_value > self.max_position_size:
                logger.warning(f"⚠️ Pozisyon büyüklüğü limiti aşıldı: ${position_value} > ${self.max_position_size}")
                return False
                
            return True
            
        except Exception as e:
            logger.error(f"❌ Pozisyon büyüklüğü kontrol hatası: {e}")
            return False
            
    async def _check_daily_limits(self) -> bool:
        """Günlük limitleri kontrol et"""
        try:
            # Günlük reset kontrolü
            now = datetime.now(timezone.utc)
            if now >= self.daily_reset_time + timedelta(days=1):
                self.daily_trades = 0
                self.daily_loss = Decimal('0')
                self.daily_reset_time = now.replace(hour=0, minute=0, second=0, microsecond=0)
                
            # İşlem sayısı kontrolü
            if self.daily_trades >= self.max_daily_trades:
                logger.warning(f"⚠️ Günlük işlem limiti aşıldı: {self.daily_trades}/{self.max_daily_trades}")
                return False
                
            # Zarar limiti kontrolü
            if self.daily_loss >= self.max_daily_loss:
                logger.warning(f"⚠️ Günlük zarar limiti aşıldı: ${self.daily_loss}/{self.max_daily_loss}")
                return False
                
            return True
            
        except Exception as e:
            logger.error(f"❌ Günlük limit kontrol hatası: {e}")
            return False
            
    async def _check_open_arbitrages(self) -> bool:
        """Açık arbitraj sayısını kontrol et"""
        try:
            # Tamamlanmamış arbitrajları temizle
            await self._cleanup_completed_arbitrages()
            
            if len(self.open_arbitrages) >= self.max_open_arbitrages:
                logger.warning(f"⚠️ Maksimum açık arbitraj sayısı aşıldı: {len(self.open_arbitrages)}/{self.max_open_arbitrages}")
                return False
                
            return True
            
        except Exception as e:
            logger.error(f"❌ Açık arbitraj kontrol hatası: {e}")
            return False
            
    async def _check_exchange_rate_limits(self, opportunity: Dict[str, Any]) -> bool:
        """Exchange rate limitlerini kontrol et"""
        try:
            exchanges = [opportunity['buy_exchange'], opportunity['sell_exchange']]
            
            for exchange in exchanges:
                if exchange in self.exchange_rate_limits:
                    rate_limit = self.exchange_rate_limits[exchange]
                    last_request = rate_limit['last_request']
                    
                    if last_request:
                        time_since_last = (datetime.now(timezone.utc) - last_request).total_seconds()
                        if time_since_last < 60 / rate_limit['requests_per_minute']:
                            logger.warning(f"⚠️ {exchange} rate limit aşıldı")
                            return False
                            
            return True
            
        except Exception as e:
            logger.error(f"❌ Exchange rate limit kontrol hatası: {e}")
            return False
            
    async def _check_liquidity(self, opportunity: Dict[str, Any]) -> bool:
        """Likidite kontrolü"""
        try:
            liquidity = opportunity.get('liquidity', Decimal('0'))
            min_liquidity = Decimal('10000')  # Minimum likidite
            
            if liquidity < min_liquidity:
                logger.warning(f"⚠️ Düşük likidite: {liquidity} < {min_liquidity}")
                return False
                
            return True
            
        except Exception as e:
            logger.error(f"❌ Likidite kontrol hatası: {e}")
            return False
            
    async def _check_volatility(self, opportunity: Dict[str, Any]) -> bool:
        """Volatilite kontrolü"""
        try:
            spread_pct = opportunity.get('spread_pct', 0)
            max_spread = 5.0  # Maksimum %5 spread
            
            if spread_pct > max_spread:
                logger.warning(f"⚠️ Yüksek volatilite: %{spread_pct} > %{max_spread}")
                return False
                
            return True
            
        except Exception as e:
            logger.error(f"❌ Volatilite kontrol hatası: {e}")
            return False
            
    async def _get_risk_recommendations(self, risk_checks: Dict[str, bool]) -> List[str]:
        """Risk önerileri oluştur"""
        recommendations = []
        
        if not risk_checks.get('position_size_ok'):
            recommendations.append("Pozisyon büyüklüğünü azaltın")
            
        if not risk_checks.get('daily_limits_ok'):
            recommendations.append("Günlük limitleri kontrol edin")
            
        if not risk_checks.get('open_arbitrages_ok'):
            recommendations.append("Açık arbitraj sayısını azaltın")
            
        if not risk_checks.get('exchange_rate_limits_ok'):
            recommendations.append("Exchange rate limitlerini kontrol edin")
            
        if not risk_checks.get('liquidity_ok'):
            recommendations.append("Daha likit çiftleri tercih edin")
            
        if not risk_checks.get('volatility_ok'):
            recommendations.append("Volatilite düşük olduğunda işlem yapın")
            
        return recommendations
        
    async def _cleanup_completed_arbitrages(self):
        """Tamamlanmış arbitrajları temizle"""
        try:
            now = datetime.now(timezone.utc)
            completed_arbitrages = []
            
            for trade_id, arbitrage in self.open_arbitrages.items():
                # 30 dakikadan eski arbitrajları temizle
                if (now - arbitrage['start_time']).total_seconds() > 1800:
                    completed_arbitrages.append(trade_id)
                    
            for trade_id in completed_arbitrages:
                del self.open_arbitrages[trade_id]
                
        except Exception as e:
            logger.error(f"❌ Arbitraj temizleme hatası: {e}")
            
    async def _log_risk_event(self, event_type: str, opportunity: Dict[str, Any], 
                             risk_result: Dict[str, Any]):
        """Risk olayını logla"""
        try:
            event = {
                'timestamp': datetime.now(timezone.utc),
                'event_type': event_type,
                'symbol': opportunity.get('symbol'),
                'risk_level': risk_result.get('risk_level'),
                'risk_score': risk_result.get('risk_score'),
                'checks': risk_result.get('checks', {}),
                'recommendations': risk_result.get('recommendations', [])
            }
            
            self.risk_events.append(event)
            
            # Son 1000 olayı tut
            if len(self.risk_events) > 1000:
                self.risk_events = self.risk_events[-1000:]
                
        except Exception as e:
            logger.error(f"❌ Risk olayı loglama hatası: {e}")
            
    async def start_arbitrage(self, trade_id: str, opportunity: Dict[str, Any]):
        """Arbitraj başlat"""
        try:
            self.open_arbitrages[trade_id] = {
                'start_time': datetime.now(timezone.utc),
                'symbol': opportunity['symbol'],
                'buy_exchange': opportunity['buy_exchange'],
                'sell_exchange': opportunity['sell_exchange'],
                'amount': opportunity['max_amount'],
                'expected_profit': opportunity['net_profit']
            }
            
            logger.info(f"🚀 Arbitraj başlatıldı: {trade_id}")
            
        except Exception as e:
            logger.error(f"❌ Arbitraj başlatma hatası: {e}")
            
    async def complete_arbitrage(self, trade_id: str, result: Dict[str, Any]):
        """Arbitraj tamamla"""
        try:
            if trade_id in self.open_arbitrages:
                arbitrage = self.open_arbitrages[trade_id]
                arbitrage['end_time'] = datetime.now(timezone.utc)
                arbitrage['result'] = result
                
                # Günlük istatistikleri güncelle
                self.daily_trades += 1
                
                if result.get('success'):
                    actual_profit = result.get('actual_profit', Decimal('0'))
                    if actual_profit < 0:
                        self.daily_loss += abs(actual_profit)
                else:
                    # Başarısız işlem için küçük bir zarar ekle
                    self.daily_loss += Decimal('0.1')
                    
                # Açık arbitrajlar listesinden çıkar
                del self.open_arbitrages[trade_id]
                
                logger.info(f"✅ Arbitraj tamamlandı: {trade_id}")
                
        except Exception as e:
            logger.error(f"❌ Arbitraj tamamlama hatası: {e}")
            
    def get_risk_metrics(self) -> Dict[str, Any]:
        """Risk metriklerini al"""
        return {
            'open_arbitrages': len(self.open_arbitrages),
            'max_open_arbitrages': self.max_open_arbitrages,
            'daily_trades': self.daily_trades,
            'max_daily_trades': self.max_daily_trades,
            'daily_loss': float(self.daily_loss),
            'max_daily_loss': float(self.max_daily_loss),
            'risk_events_count': len(self.risk_events),
            'exchange_rate_limits': self.exchange_rate_limits
        }
    
    def kill_switch_triggered(self) -> bool:
        """Kill switch tetikleyici (basit eşikler)."""
        try:
            if self.daily_loss <= -abs(self.max_daily_loss):
                return True
            # Gelecekte: partial_fill_rate, avg_latency_ms, api_429_rate entegre edilecek
            return False
        except Exception:
            return False
        
    def get_risk_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Risk olaylarını al"""
        return self.risk_events[-limit:] if self.risk_events else []
    
    def register_alert_callback(self, callback):
        """Alert callback fonksiyonu kaydet"""
        self.alert_callbacks.append(callback)
        logger.info(f"[ALERT] Callback kaydedildi: {callback.__name__}")
    
    async def trigger_alert(self, alert_type: str, severity: str, message: str, data: Dict[str, Any] = None):
        """Alert tetikle"""
        try:
            alert = {
                'type': alert_type,
                'severity': severity,  # 'info', 'warning', 'critical'
                'message': message,
                'data': data or {},
                'timestamp': datetime.now(timezone.utc).isoformat()
            }
            
            # Log alert
            log_msg = f"[ALERT-{severity.upper()}] {alert_type}: {message}"
            if severity == 'critical':
                logger.critical(log_msg)
            elif severity == 'warning':
                logger.warning(log_msg)
            else:
                logger.info(log_msg)
            
            # Risk events'e ekle
            await self._log_risk_event(alert_type, data or {}, alert)
            
            # Callback'leri çağır
            for callback in self.alert_callbacks:
                try:
                    if asyncio.iscoroutinefunction(callback):
                        await callback(alert)
                    else:
                        callback(alert)
                except Exception as e:
                    logger.error(f"[ERR] Alert callback hatası: {e}")
                    
        except Exception as e:
            logger.error(f"[ERR] Alert tetikleme hatası: {e}")
    
    async def check_and_trigger_alerts(self, metrics: Dict[str, Any]):
        """Metrikleri kontrol et ve gerekirse alert tetikle"""
        try:
            # High failure rate
            failure_rate = metrics.get('failure_rate', 0)
            if failure_rate > self.alert_thresholds['high_failure_rate']:
                await self.trigger_alert(
                    'HIGH_FAILURE_RATE',
                    'warning',
                    f"Yüksek başarısızlık oranı: {failure_rate*100:.1f}%",
                    {'failure_rate': failure_rate}
                )
            
            # Low success rate
            success_rate = metrics.get('success_rate', 100)
            if success_rate < self.alert_thresholds['low_success_rate']:
                await self.trigger_alert(
                    'LOW_SUCCESS_RATE',
                    'critical',
                    f"Düşük başarı oranı: {success_rate:.1f}%",
                    {'success_rate': success_rate}
                )
            
            # High latency
            avg_latency = metrics.get('avg_latency_ms', 0)
            if avg_latency > self.alert_thresholds['high_latency']:
                await self.trigger_alert(
                    'HIGH_LATENCY',
                    'warning',
                    f"Yüksek latency: {avg_latency:.0f}ms",
                    {'avg_latency_ms': avg_latency}
                )
            
            # Negative profit
            avg_profit = metrics.get('avg_profit_pct', 0)
            if avg_profit < self.alert_thresholds['negative_profit']:
                await self.trigger_alert(
                    'NEGATIVE_PROFIT',
                    'critical',
                    f"Negatif ortalama kar: {avg_profit:.2f}%",
                    {'avg_profit_pct': avg_profit}
                )
            
            # Daily loss threshold
            daily_loss_pct = abs(float(self.daily_loss)) / float(self.max_daily_loss)
            if daily_loss_pct > self.alert_thresholds['max_daily_loss_pct']:
                await self.trigger_alert(
                    'HIGH_DAILY_LOSS',
                    'critical',
                    f"Günlük zarar limiti yaklaşıldı: {daily_loss_pct*100:.1f}%",
                    {
                        'daily_loss': float(self.daily_loss),
                        'max_daily_loss': float(self.max_daily_loss),
                        'percentage': daily_loss_pct * 100
                    }
                )
            
            # Kill switch triggered
            if self.kill_switch_triggered():
                await self.trigger_alert(
                    'KILL_SWITCH_TRIGGERED',
                    'critical',
                    'Kill switch tetiklendi! Tüm işlemler durduruldu.',
                    {
                        'daily_loss': float(self.daily_loss),
                        'max_daily_loss': float(self.max_daily_loss)
                    }
                )
                
        except Exception as e:
            logger.error(f"[ERR] Alert kontrolü hatası: {e}")
    
    def get_alert_summary(self) -> Dict[str, Any]:
        """Alert özetini al"""
        try:
            # Son 24 saatteki alertleri say
            now = datetime.now(timezone.utc)
            last_24h = now - timedelta(hours=24)
            
            recent_alerts = [
                event for event in self.risk_events
                if event.get('timestamp') and 
                datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00')) > last_24h
            ]
            
            alert_counts = {
                'critical': sum(1 for a in recent_alerts if a.get('severity') == 'critical'),
                'warning': sum(1 for a in recent_alerts if a.get('severity') == 'warning'),
                'info': sum(1 for a in recent_alerts if a.get('severity') == 'info')
            }
            
            return {
                'total_alerts_24h': len(recent_alerts),
                'alert_counts': alert_counts,
                'last_alert': recent_alerts[-1] if recent_alerts else None,
                'active_callbacks': len(self.alert_callbacks)
            }
            
        except Exception as e:
            logger.error(f"[ERR] Alert özeti hatası: {e}")
            return {
                'total_alerts_24h': 0,
                'alert_counts': {'critical': 0, 'warning': 0, 'info': 0},
                'last_alert': None,
                'active_callbacks': len(self.alert_callbacks)
            }
