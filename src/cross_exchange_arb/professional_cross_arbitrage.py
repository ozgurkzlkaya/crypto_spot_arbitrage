"""
PROFESSIONAL CROSS-EXCHANGE ARBITRAGE MODULE
- Binance, OKX ve KuCoin üzerinde çalışır
- USDT tabanlı tüm pariteleri tarar
- Net kâr eşiğini geçen fırsatları işleme alır
- Üçgen arbitraj modülünden bağımsız
- Manuel komut ile çalıştırılır
"""

import asyncio
import logging
from typing import Dict, List, Any, Optional
from decimal import Decimal
from datetime import datetime, timedelta
import json
from pathlib import Path

logger = logging.getLogger(__name__)

class ProfessionalCrossArbitrage:
    """
    Profesyonel Cross-Exchange Arbitraj Sistemi
    
    Özellikler:
    - Dinamik kar eşiği
    - Fırsat sıralama ve önceliklendirme
    - Detaylı loglama ve analiz
    - Risk yönetimi ve limitler
    - Otomatik bakiye güncelleme
    - Portföy optimizasyonu
    """
    
    def __init__(self, data_fetcher, balance_manager, trade_recorder, 
                 advanced_finder, advanced_executor, config: Dict[str, Any]):
        self.data_fetcher = data_fetcher
        self.balance_manager = balance_manager
        self.trade_recorder = trade_recorder
        self.advanced_finder = advanced_finder
        self.advanced_executor = advanced_executor
        self.config = config
        
        # Parametreler
        cross_config = config.get('cross_exchange', {})
        self.PROFIT_THRESHOLD = cross_config.get('thresholds', {}).get('MIN_NET_PROFIT_PCT', 0.01) * 100  # %
        self.SLIPPAGE_BUFFER = 0.2  # %
        self.MIN_VOLUME = cross_config.get('thresholds', {}).get('MIN_LIQUIDITY_VOLUME', 50000)
        self.SCAN_INTERVAL = cross_config.get('scan_interval_ms', 60000) / 1000  # seconds
        
        # Risk yönetimi
        self.MAX_DAILY_LOSS = cross_config.get('max_daily_loss', 25.0)
        self.MAX_TRADE_LOSS_PCT = 0.3  # %0.3
        self.MAX_CONCURRENT_TRADES = cross_config.get('execution', {}).get('max_concurrent_arbs', 2)
        
        # Öncelikli coinler (hızlı ve düşük maliyetli)
        self.PREFERRED_COINS = [
            'TRX', 'XLM', 'XRP', 'LTC', 'DOGE', 'SOL', 'AVAX', 'USDT',
            'ADA', 'DOT', 'ATOM', 'NEAR', 'ALGO', 'APT'
        ]
        
        # Uygun olmayan coinler (yüksek maliyet)
        self.EXCLUDED_COINS = ['BTC', 'ETH', 'BNB']
        
        # Transfer bilgileri
        self.TRANSFER_INFO = {
            'TRX': {'fee': 0.1, 'time_minutes': 2, 'network': 'TRC20'},
            'XLM': {'fee': 0.0001, 'time_minutes': 1, 'network': 'XLM'},
            'XRP': {'fee': 0.1, 'time_minutes': 1, 'network': 'XRP'},
            'LTC': {'fee': 0.2, 'time_minutes': 3, 'network': 'LTC'},
            'SOL': {'fee': 0.01, 'time_minutes': 1, 'network': 'SOL'},
            'DOGE': {'fee': 0.3, 'time_minutes': 3, 'network': 'DOGE'},
            'AVAX': {'fee': 0.1, 'time_minutes': 2, 'network': 'AVAX'},
            'USDT': {'fee': 1.0, 'time_minutes': 2, 'network': 'TRC20'},
            'ADA': {'fee': 1.0, 'time_minutes': 5, 'network': 'ADA'},
            'DOT': {'fee': 0.1, 'time_minutes': 3, 'network': 'DOT'},
            'ATOM': {'fee': 0.01, 'time_minutes': 2, 'network': 'ATOM'}
        }
        
        # Durum
        self.is_running = False
        self.daily_trades = []
        self.daily_profit = 0.0
        self.daily_loss = 0.0
        self.active_trades = []
        
        # Dinamik threshold
        self.dynamic_threshold_factor = 1.0
        self.last_24h_trades = []
        
        # Loglama
        self.log_file = Path("logs/cross_arbitrage_detailed.log")
        self.log_file.parent.mkdir(exist_ok=True)
        
        logger.info("[ProfessionalCrossArbitrage] Initialized")
    
    async def run_cross_arbitrage(self):
        """
        Ana arbitraj döngüsü - Manuel komutla başlatılır
        """
        try:
            self.is_running = True
            logger.info("🔍 Cross-Exchange Arbitraj Taraması Başladı...")
            
            while self.is_running:
                try:
                    # 1. Ortak coinleri çek (test modunda zaten var)
                    if not self.data_fetcher.test_mode:
                        await self.data_fetcher.fetch_common_coins_from_api()
                    
                    # 2. Tüm borsalardan veri çek
                    exchange_data = await self.data_fetcher.fetch_all_data()
                    
                    # 3. Fırsatları tespit et
                    opportunities = await self.data_fetcher.find_arbitrage_opportunities(exchange_data)
                    
                    if not opportunities:
                        logger.info("📉 Kârlı fırsat bulunamadı, tarama devam ediyor...")
                        await asyncio.sleep(self.SCAN_INTERVAL)
                        continue
                    
                    # 4. Fırsatları filtrele ve sırala
                    ranked_opportunities = self.advanced_finder.filter_and_rank_opportunities(
                        opportunities, exchange_data
                    )
                    
                    if not ranked_opportunities:
                        logger.info("📉 Geçerli fırsat yok (threshold'lar geçilmedi)")
                        await asyncio.sleep(self.SCAN_INTERVAL)
                        continue
                    
                    # 5. En iyi fırsatı seç
                    best_opportunity = ranked_opportunities[0]
                    
                    # 6. Risk kontrolü
                    if not await self._check_risk_limits(best_opportunity):
                        logger.warning("⚠️ Risk limitleri aşıldı, işlem atlandı")
                        await asyncio.sleep(self.SCAN_INTERVAL)
                        continue
                    
                    # 7. Eşzamanlı işlem kontrolü
                    if len(self.active_trades) >= self.MAX_CONCURRENT_TRADES:
                        logger.warning(f"⚠️ Maksimum eşzamanlı işlem sayısına ulaşıldı ({self.MAX_CONCURRENT_TRADES})")
                        await asyncio.sleep(self.SCAN_INTERVAL)
                        continue
                    
                    # 8. İşlemi gerçekleştir
                    await self._execute_best_opportunity(best_opportunity, exchange_data)
                    
                    # 9. Dinamik threshold güncelle
                    self._update_dynamic_threshold()
                    
                    # 10. Günlük rapor
                    if len(self.daily_trades) % 10 == 0 and len(self.daily_trades) > 0:
                        self._print_daily_report()
                    
                    # Tarama aralığı kadar bekle
                    await asyncio.sleep(self.SCAN_INTERVAL)
                    
                except Exception as e:
                    logger.error(f"[CrossArbitrage] Döngü hatası: {e}")
                    await asyncio.sleep(self.SCAN_INTERVAL)
                    
        except Exception as e:
            logger.error(f"[CrossArbitrage] Ana döngü hatası: {e}")
        finally:
            self.is_running = False
            logger.info("🛑 Cross-Exchange Arbitraj Taraması Durduruldu")
    
    async def _execute_best_opportunity(self, opportunity: Dict[str, Any], 
                                       exchange_data: Dict[str, Any]):
        """En iyi fırsatı gerçekleştir"""
        try:
            # Execution plan oluştur
            execution_plan = self.advanced_finder.get_execution_plan(opportunity)
            
            # İşlemi gerçekleştir
            self.active_trades.append(opportunity['symbol'])
            
            result = await self.advanced_executor.execute_opportunity(
                opportunity, execution_plan
            )
            
            # İşlem tamamlandı
            if opportunity['symbol'] in self.active_trades:
                self.active_trades.remove(opportunity['symbol'])
            
            if result['success']:
                # Başarılı işlem
                self.daily_trades.append(result)
                self.daily_profit += result['net_profit_usdt']
                
                # Detaylı log
                self._log_trade_details(result)
                
                logger.info(f"💰 İşlem Başarılı: {result['symbol']} - "
                           f"Net Kar: ${result['net_profit_usdt']:.2f} ({result['net_profit_pct']:.3f}%)")
            else:
                # Başarısız işlem
                logger.warning(f"❌ İşlem Başarısız: {opportunity['symbol']} - {result.get('error', 'Unknown')}")
                
        except Exception as e:
            logger.error(f"[Execute] İşlem hatası: {e}")
            if opportunity['symbol'] in self.active_trades:
                self.active_trades.remove(opportunity['symbol'])
    
    async def _check_risk_limits(self, opportunity: Dict[str, Any]) -> bool:
        """Risk limitlerini kontrol et"""
        try:
            # Günlük kayıp limiti
            if abs(self.daily_loss) >= self.MAX_DAILY_LOSS:
                logger.warning(f"[Risk] Günlük kayıp limiti aşıldı: ${abs(self.daily_loss):.2f}")
                return False
            
            # Tek işlem kayıp limiti
            potential_loss = opportunity.get('net_profit_usdt', 0)
            if potential_loss < 0 and abs(potential_loss) > self.MAX_TRADE_LOSS_PCT * 100:
                logger.warning(f"[Risk] Tek işlem kayıp limiti aşılabilir: ${abs(potential_loss):.2f}")
                return False
            
            # Bakiye kontrolü
            buy_exchange = opportunity['buy_exchange']
            required_usdt = opportunity['quantity'] * opportunity['buy_price']
            
            has_balance = await self.balance_manager.check_sufficient_balance(
                buy_exchange, 'USDT', required_usdt
            )
            
            if not has_balance:
                logger.warning(f"[Risk] Yetersiz bakiye: {buy_exchange} - ${required_usdt:.2f} USDT gerekli")
                return False
            
            return True
            
        except Exception as e:
            logger.error(f"[Risk] Kontrol hatası: {e}")
            return False
    
    def _update_dynamic_threshold(self):
        """Dinamik kar eşiğini güncelle"""
        try:
            # Son 24 saatlik işlemleri filtrele
            now = datetime.now()
            cutoff_time = now - timedelta(hours=24)
            
            recent_trades = [
                t for t in self.daily_trades
                if datetime.fromisoformat(t['timestamp']) > cutoff_time
            ]
            
            if len(recent_trades) < 5:
                # Yeterli veri yok
                return
            
            # Başarı oranı
            successful = [t for t in recent_trades if t.get('net_profit_usdt', 0) > 0]
            success_rate = len(successful) / len(recent_trades)
            
            # Ortalama kar
            avg_profit = sum(t['net_profit_usdt'] for t in successful) / len(successful) if successful else 0
            
            # Threshold ayarlama
            if success_rate > 0.8 and avg_profit > 1.0:
                # Çok başarılı -> threshold'u artır
                self.dynamic_threshold_factor = 1.2
                self.PROFIT_THRESHOLD = self.PROFIT_THRESHOLD * 1.1
                logger.info(f"[DynamicThreshold] Başarı yüksek -> Threshold artırıldı: {self.PROFIT_THRESHOLD:.2f}%")
            elif success_rate < 0.3 or avg_profit < 0.3:
                # Düşük başarı -> threshold'u azalt
                self.dynamic_threshold_factor = 0.8
                self.PROFIT_THRESHOLD = max(0.5, self.PROFIT_THRESHOLD * 0.9)
                logger.info(f"[DynamicThreshold] Başarı düşük -> Threshold azaltıldı: {self.PROFIT_THRESHOLD:.2f}%")
            
            # Advanced finder'ı da güncelle
            self.advanced_finder.adjust_threshold_dynamically(recent_trades)
            
        except Exception as e:
            logger.error(f"[DynamicThreshold] Güncelleme hatası: {e}")
    
    def _log_trade_details(self, trade_result: Dict[str, Any]):
        """Detaylı işlem loglama"""
        try:
            log_entry = {
                'timestamp': trade_result['timestamp'],
                'symbol': trade_result['symbol'],
                'buy_exchange': trade_result['buy_exchange'],
                'sell_exchange': trade_result['sell_exchange'],
                'buy_price': trade_result['buy_filled_price'],
                'sell_price': trade_result['sell_filled_price'],
                'quantity': trade_result['buy_filled_qty'],
                'net_profit_usdt': trade_result['net_profit_usdt'],
                'net_profit_pct': trade_result['net_profit_pct'],
                'fees_usdt': trade_result['fees_usdt'],
                'execution_mode': trade_result['execution_mode'],
                'fill_ratios': {
                    'buy': trade_result.get('buy_fill_ratio', 1.0),
                    'sell': trade_result.get('sell_fill_ratio', 1.0)
                }
            }
            
            # JSON log dosyasına yaz
            log_file = Path("logs/cross_arbitrage_trades.json")
            
            # Mevcut logları oku
            if log_file.exists():
                with open(log_file, 'r') as f:
                    logs = json.load(f)
            else:
                logs = []
            
            # Yeni log ekle
            logs.append(log_entry)
            
            # Kaydet
            with open(log_file, 'w') as f:
                json.dump(logs, f, indent=2)
            
            logger.info(f"[TradeLog] İşlem detayları kaydedildi: {trade_result['symbol']}")
            
        except Exception as e:
            logger.error(f"[TradeLog] Loglama hatası: {e}")
    
    def _print_daily_report(self):
        """Günlük rapor yazdır"""
        try:
            report = self.trade_recorder.get_daily_report()
            
            logger.info("\n" + "="*60)
            logger.info("📊 GÜNLÜK PERFORMANS RAPORU")
            logger.info("="*60)
            logger.info(f"Toplam İşlem: {report['total_trades']}")
            logger.info(f"Toplam Kar: ${report['total_profit_usdt']:.2f}")
            logger.info(f"Ortalama Kar: ${report['avg_profit_usdt']:.2f} ({report['avg_profit_pct']:.3f}%)")
            
            if report.get('best_trade'):
                logger.info(f"En İyi İşlem: {report['best_trade']['symbol']} - "
                           f"${report['best_trade']['profit']:.2f} ({report['best_trade']['profit_pct']:.3f}%)")
            
            if report.get('worst_trade'):
                logger.info(f"En Kötü İşlem: {report['worst_trade']['symbol']} - "
                           f"${report['worst_trade']['profit']:.2f} ({report['worst_trade']['profit_pct']:.3f}%)")
            
            logger.info("="*60 + "\n")
            
        except Exception as e:
            logger.error(f"[DailyReport] Rapor hatası: {e}")
    
    def get_system_status(self) -> Dict[str, Any]:
        """Sistem durumunu getir"""
        return {
            'is_running': self.is_running,
            'active_trades': len(self.active_trades),
            'daily_trades': len(self.daily_trades),
            'daily_profit': round(self.daily_profit, 2),
            'daily_loss': round(self.daily_loss, 2),
            'current_threshold': round(self.PROFIT_THRESHOLD, 3),
            'dynamic_factor': round(self.dynamic_threshold_factor, 2),
            'scan_interval': self.SCAN_INTERVAL,
            'max_concurrent': self.MAX_CONCURRENT_TRADES
        }
    
    def stop(self):
        """Arbitraj sistemini durdur"""
        self.is_running = False
        logger.info("🛑 Cross-Exchange Arbitraj Durdurma komutu alındı")
    
    async def get_coin_suitability_score(self, coin: str, volume: float, 
                                         price_diff_pct: float) -> float:
        """
        Coin uygunluk skoru hesapla
        
        Kriterler:
        - Öncelikli coinlerde bonus
        - Transfer hızı ve ücreti
        - Hacim yeterliliği
        - Fiyat farkı
        """
        try:
            score = 0.0
            
            # Öncelikli coin bonusu
            if coin in self.PREFERRED_COINS:
                score += 10.0
            
            # Excluded coin penalty
            if coin in self.EXCLUDED_COINS:
                score -= 20.0
            
            # Transfer bilgisi
            transfer_info = self.TRANSFER_INFO.get(coin, {'fee': 1.0, 'time_minutes': 10})
            
            # Transfer hızı bonusu (hızlı = yüksek skor)
            transfer_time = transfer_info['time_minutes']
            if transfer_time <= 2:
                score += 5.0
            elif transfer_time <= 5:
                score += 2.0
            
            # Transfer ücreti (düşük = yüksek skor)
            transfer_fee = transfer_info['fee']
            if transfer_fee <= 0.1:
                score += 5.0
            elif transfer_fee <= 1.0:
                score += 2.0
            
            # Hacim bonusu
            if volume >= self.MIN_VOLUME * 2:
                score += 3.0
            elif volume >= self.MIN_VOLUME:
                score += 1.0
            
            # Fiyat farkı bonusu
            if price_diff_pct >= 0.5:
                score += 5.0
            elif price_diff_pct >= 0.3:
                score += 3.0
            elif price_diff_pct >= 0.2:
                score += 1.0
            
            return score
            
        except Exception as e:
            logger.error(f"[CoinScore] Hesaplama hatası: {e}")
            return 0.0
    
    async def optimize_portfolio(self):
        """
        Portföy optimizasyonu
        Fazla bakiyeleri düşük ücretli borsalara transfer et
        """
        try:
            logger.info("[Portfolio] Portföy optimizasyonu başlatılıyor...")
            
            # Tüm bakiyeleri al
            balances = await self.balance_manager.get_all_balances()
            
            # Her asset için dengesizlikleri tespit et
            for asset in ['USDT', 'BTC', 'ETH']:
                asset_balances = {
                    exchange: balance.get(asset, 0) 
                    for exchange, balance in balances.items()
                }
                
                if not asset_balances:
                    continue
                
                total = sum(asset_balances.values())
                avg = total / len(asset_balances)
                
                # Dengesizlik varsa
                for exchange, balance in asset_balances.items():
                    if balance > avg * 1.5:
                        # Fazla bakiye var
                        excess = balance - avg
                        logger.info(f"[Portfolio] {exchange} üzerinde fazla {asset}: {excess:.2f}")
                        # Transfer planı oluştur (manuel onay gerekli)
            
        except Exception as e:
            logger.error(f"[Portfolio] Optimizasyon hatası: {e}")
    
    def get_performance_analytics(self) -> Dict[str, Any]:
        """Performans analitiği"""
        try:
            if not self.daily_trades:
                return {
                    'total_trades': 0,
                    'success_rate': 0.0,
                    'avg_profit': 0.0,
                    'total_profit': 0.0
                }
            
            successful = [t for t in self.daily_trades if t.get('net_profit_usdt', 0) > 0]
            
            analytics = {
                'total_trades': len(self.daily_trades),
                'successful_trades': len(successful),
                'success_rate': len(successful) / len(self.daily_trades) * 100,
                'avg_profit': sum(t['net_profit_usdt'] for t in successful) / len(successful) if successful else 0,
                'total_profit': self.daily_profit,
                'total_loss': self.daily_loss,
                'net_pnl': self.daily_profit - self.daily_loss,
                'best_coin': max(self.daily_trades, key=lambda x: x['net_profit_usdt'])['symbol'] if self.daily_trades else None,
                'most_traded_exchange': self._get_most_traded_exchange()
            }
            
            return analytics
            
        except Exception as e:
            logger.error(f"[Analytics] Hesaplama hatası: {e}")
            return {}
    
    def _get_most_traded_exchange(self) -> str:
        """En çok işlem yapılan borsayı bul"""
        try:
            if not self.daily_trades:
                return "N/A"
            
            exchange_counts = {}
            for trade in self.daily_trades:
                buy_ex = trade['buy_exchange']
                sell_ex = trade['sell_exchange']
                exchange_counts[buy_ex] = exchange_counts.get(buy_ex, 0) + 1
                exchange_counts[sell_ex] = exchange_counts.get(sell_ex, 0) + 1
            
            return max(exchange_counts, key=exchange_counts.get)
            
        except Exception as e:
            return "N/A"

# Global instance (will be initialized by controller)
professional_cross_arbitrage = None

