"""
Scheduled Test Runner
====================

Otomatik test çalıştırma sistemi
Periyodik comprehensive test'ler
"""

import asyncio
import logging
import schedule
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import json
import os

from src.backtest.comprehensive_arbitrage_tester import run_batch_test, get_frontend_metrics
from src.analytics.dynamic_commission_calculator import commission_calculator
from src.database import DatabaseManager

logger = logging.getLogger(__name__)

class ScheduledTestRunner:
    """Otomatik test çalıştırıcı"""
    
    def __init__(self):
        self.db = DatabaseManager()
        self.is_running = False
        self.test_schedules = {
            "hourly": {"interval": 60, "samples": 10, "enabled": True},
            "daily": {"interval": 1440, "samples": 50, "enabled": True},
            "weekly": {"interval": 10080, "samples": 100, "enabled": False}
        }
        self.last_results = {}
        self.performance_history = []
        
    def start_scheduler(self):
        """Scheduler'ı başlat"""
        logger.info("🕐 Scheduled Test Runner başlatılıyor...")
        
        # Testleri zamanla
        self._schedule_tests()
        
        self.is_running = True
        
        # Ana döngüyü başlat
        asyncio.create_task(self._run_scheduler())
        
        logger.info("✅ Scheduler başlatıldı")
    
    def stop_scheduler(self):
        """Scheduler'ı durdur"""
        logger.info("🛑 Scheduled Test Runner durduruluyor...")
        self.is_running = False
        schedule.clear()
        logger.info("✅ Scheduler durduruldu")
    
    def _schedule_tests(self):
        """Testleri zamanla"""
        # Saatlik test
        if self.test_schedules["hourly"]["enabled"]:
            schedule.every().hour.do(self._run_hourly_test)
            logger.info("📅 Saatlik test zamanlandı")
        
        # Günlük test
        if self.test_schedules["daily"]["enabled"]:
            schedule.every().day.at("02:00").do(self._run_daily_test)
            logger.info("📅 Günlük test zamanlandı (02:00)")
        
        # Haftalık test
        if self.test_schedules["weekly"]["enabled"]:
            schedule.every().sunday.at("01:00").do(self._run_weekly_test)
            logger.info("📅 Haftalık test zamanlandı (Pazar 01:00)")
    
    async def _run_scheduler(self):
        """Ana scheduler döngüsü"""
        while self.is_running:
            try:
                schedule.run_pending()
                await asyncio.sleep(60)  # Her dakika kontrol et
            except Exception as e:
                logger.error(f"Scheduler döngü hatası: {e}")
                await asyncio.sleep(60)
    
    def _run_hourly_test(self):
        """Saatlik test çalıştır"""
        logger.info("🕐 Saatlik comprehensive test başlatılıyor...")
        asyncio.create_task(self._execute_test("hourly", 10))
    
    def _run_daily_test(self):
        """Günlük test çalıştır"""
        logger.info("📅 Günlük comprehensive test başlatılıyor...")
        asyncio.create_task(self._execute_test("daily", 50))
    
    def _run_weekly_test(self):
        """Haftalık test çalıştır"""
        logger.info("📊 Haftalık comprehensive test başlatılıyor...")
        asyncio.create_task(self._execute_test("weekly", 100))
    
    async def _execute_test(self, test_type: str, samples: int):
        """Test çalıştır ve sonuçları kaydet"""
        try:
            start_time = datetime.now()
            
            # Comprehensive test çalıştır
            test_results = run_batch_test(samples)
            frontend_metrics = get_frontend_metrics(test_results['results'])
            
            # Commission analizi
            commission_analysis = self._run_commission_analysis(test_results['results'])
            
            # Sonuçları işle
            processed_results = self._process_test_results(
                test_type, test_results, frontend_metrics, commission_analysis, start_time
            )
            
            # Veritabanına kaydet
            await self._save_test_results(processed_results)
            
            # Geçmişe ekle
            self.last_results[test_type] = processed_results
            self.performance_history.append(processed_results)
            
            # Son 100 kaydı tut
            if len(self.performance_history) > 100:
                self.performance_history = self.performance_history[-100:]
            
            logger.info(f"✅ {test_type.capitalize()} test tamamlandı - "
                       f"{processed_results['summary']['success_rate']:.1f}% başarı")
            
        except Exception as e:
            logger.error(f"Test çalıştırma hatası ({test_type}): {e}")
    
    def _run_commission_analysis(self, results: List[Dict]) -> Dict:
        """Komisyon analizi çalıştır"""
        try:
            # Test sonuçlarından volume bilgilerini çıkar
            volumes = [result.get('amount', 350) for result in results]
            avg_volume = sum(volumes) / len(volumes) if volumes else 350
            
            # Optimal strateji hesapla
            optimal_strategy = commission_calculator.calculate_optimal_strategy(
                ['binance', 'kucoin', 'okx'], avg_volume
            )
            
            # VIP önerileri
            vip_recommendations = commission_calculator.get_vip_recommendations(avg_volume)
            
            return {
                "avg_volume": avg_volume,
                "optimal_strategy": optimal_strategy,
                "vip_recommendations": vip_recommendations
            }
            
        except Exception as e:
            logger.error(f"Komisyon analizi hatası: {e}")
            return {}
    
    def _process_test_results(self, test_type: str, test_results: Dict, 
                            frontend_metrics: Dict, commission_analysis: Dict, 
                            start_time: datetime) -> Dict:
        """Test sonuçlarını işle"""
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        
        return {
            "test_type": test_type,
            "timestamp": start_time.isoformat(),
            "duration_seconds": duration,
            "test_results": test_results,
            "frontend_metrics": frontend_metrics,
            "commission_analysis": commission_analysis,
            "summary": {
                "total_tests": frontend_metrics.get('overall', {}).get('total_tests', 0),
                "success_rate": frontend_metrics.get('overall', {}).get('success_rate', 0),
                "avg_profit": frontend_metrics.get('overall', {}).get('avg_profit', 0),
                "avg_time": frontend_metrics.get('overall', {}).get('avg_time', 0),
                "total_profit": frontend_metrics.get('overall', {}).get('total_profit', 0)
            },
            "performance_metrics": {
                "execution_time": duration,
                "tests_per_second": test_results['summary']['total_tests'] / duration if duration > 0 else 0,
                "efficiency_score": self._calculate_efficiency_score(frontend_metrics)
            }
        }
    
    def _calculate_efficiency_score(self, frontend_metrics: Dict) -> float:
        """Verimlilik skoru hesapla"""
        try:
            overall = frontend_metrics.get('overall', {})
            success_rate = overall.get('success_rate', 0) / 100
            avg_profit = overall.get('avg_profit', 0)
            avg_time = overall.get('avg_time', 0)
            
            # Normalize değerler
            profit_score = min(avg_profit / 2.0, 1.0)  # Max 2 USDT = 1.0
            time_score = max(0, 1.0 - (avg_time / 120.0))  # Max 120 sn = 0.0
            
            # Ağırlıklı ortalama
            efficiency = (success_rate * 0.4) + (profit_score * 0.4) + (time_score * 0.2)
            return min(max(efficiency, 0), 1) * 100  # 0-100 arası
            
        except Exception as e:
            logger.error(f"Efficiency score hesaplama hatası: {e}")
            return 0
    
    async def _save_test_results(self, results: Dict):
        """Test sonuçlarını veritabanına kaydet"""
        try:
            # Test sonuçlarını JSON olarak kaydet
            await self.db.save_performance_metric(
                metric_name=f"scheduled_test_{results['test_type']}",
                metric_value=results['summary']['success_rate'],
                metric_data=results,
                timestamp=datetime.now()
            )
            
            logger.debug(f"Test sonuçları kaydedildi: {results['test_type']}")
            
        except Exception as e:
            logger.error(f"Test sonuçları kaydetme hatası: {e}")
    
    def get_test_schedule_status(self) -> Dict:
        """Test zamanlama durumunu getir"""
        return {
            "is_running": self.is_running,
            "schedules": self.test_schedules,
            "last_results": {
                test_type: {
                    "timestamp": result.get("timestamp"),
                    "success_rate": result.get("summary", {}).get("success_rate", 0),
                    "total_profit": result.get("summary", {}).get("total_profit", 0)
                }
                for test_type, result in self.last_results.items()
            },
            "performance_trend": self._calculate_performance_trend()
        }
    
    def _calculate_performance_trend(self) -> Dict:
        """Performans trendini hesapla"""
        if len(self.performance_history) < 2:
            return {"trend": "insufficient_data"}
        
        recent_results = self.performance_history[-5:]  # Son 5 test
        success_rates = [r['summary']['success_rate'] for r in recent_results]
        
        if len(success_rates) < 2:
            return {"trend": "stable"}
        
        # Trend hesapla
        first_half = success_rates[:len(success_rates)//2]
        second_half = success_rates[len(success_rates)//2:]
        
        avg_first = sum(first_half) / len(first_half)
        avg_second = sum(second_half) / len(second_half)
        
        difference = avg_second - avg_first
        percentage_change = (difference / avg_first * 100) if avg_first > 0 else 0
        
        if percentage_change > 5:
            trend = "improving"
        elif percentage_change < -5:
            trend = "declining"
        else:
            trend = "stable"
        
        return {
            "trend": trend,
            "percentage_change": percentage_change,
            "recent_avg": sum(success_rates) / len(success_rates),
            "data_points": len(success_rates)
        }
    
    def run_manual_test(self, test_type: str = "manual", samples: int = 20):
        """Manuel test çalıştır"""
        logger.info(f"🔧 Manuel test başlatılıyor ({samples} örnek)...")
        asyncio.create_task(self._execute_test(test_type, samples))
    
    def update_schedule(self, schedule_config: Dict):
        """Test zamanlamasını güncelle"""
        try:
            self.test_schedules.update(schedule_config)
            schedule.clear()
            self._schedule_tests()
            logger.info("✅ Test zamanlaması güncellendi")
        except Exception as e:
            logger.error(f"Zamanlama güncelleme hatası: {e}")
    
    def get_performance_report(self, days: int = 7) -> Dict:
        """Performans raporu oluştur"""
        cutoff_date = datetime.now() - timedelta(days=days)
        
        recent_tests = [
            test for test in self.performance_history
            if datetime.fromisoformat(test['timestamp']) > cutoff_date
        ]
        
        if not recent_tests:
            return {"error": "No recent test data"}
        
        # İstatistikleri hesapla
        success_rates = [test['summary']['success_rate'] for test in recent_tests]
        profits = [test['summary']['total_profit'] for test in recent_tests]
        execution_times = [test['duration_seconds'] for test in recent_tests]
        
        return {
            "period_days": days,
            "total_tests": len(recent_tests),
            "avg_success_rate": sum(success_rates) / len(success_rates) if success_rates else 0,
            "total_profit": sum(profits),
            "avg_execution_time": sum(execution_times) / len(execution_times) if execution_times else 0,
            "best_performance": max(recent_tests, key=lambda x: x['summary']['success_rate']) if recent_tests else {},
            "worst_performance": min(recent_tests, key=lambda x: x['summary']['success_rate']) if recent_tests else {},
            "trend_analysis": self._calculate_performance_trend()
        }

# Global instance
scheduled_test_runner = ScheduledTestRunner()
