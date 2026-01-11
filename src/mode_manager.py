"""
Mode Manager - Triangle vs Cross-Exchange Modları
Her mod için farklı veri yapıları ve işlemler
"""
import logging
from typing import Dict, List, Any, Optional
from datetime import datetime
from src.database import DatabaseManager
db = DatabaseManager()
from src.data_fetcher import ExchangeDataFetcher

logger = logging.getLogger(__name__)

class ModeManager:
    """Bot modlarını yöneten sınıf"""
    
    def __init__(self):
        self.current_mode = "cross"  # Default mode
        self.data_fetcher = ExchangeDataFetcher()
        self.exchanges = ['binance', 'kucoin', 'okx']
        
        # Başlangıç bakiyeleri kaldırıldı - gerçek API'den çekilecek
        self.initial_balances = {
            'binance': {'USDT': 0.00},
            'kucoin': {'USDT': 0.00},
            'okx': {'USDT': 0.00}
        }
    
    def set_mode(self, mode: str):
        """Bot modunu değiştir"""
        if mode in ['triangle', 'cross']:
            self.current_mode = mode
            logger.info(f"[ModeManager] Mode değiştirildi: {mode}")
            return True
        return False
    
    def get_status(self):
        """Bot durumunu getir"""
        return {
            "current_mode": self.current_mode,
            "exchanges": self.exchanges,
            "is_running": False,  # Bu değer controller'dan gelecek
            "timestamp": datetime.now().isoformat()
        }
    
    def get_mode(self) -> str:
        """Mevcut modu getir"""
        return self.current_mode
    
    async def get_triangle_data(self) -> Dict[str, Any]:
        """Triangle arbitraj verilerini getir (tek borsa içi)"""
        try:
            # Triangle arbitraj için tek borsa içi coin çiftleri
            triangle_pairs = [
                'BTCUSDT', 'ETHUSDT', 'BNBUSDT',  # Ana coinler
                'ADAUSDT', 'DOTUSDT', 'LINKUSDT',  # Alt coinler
                'XRPUSDT', 'LTCUSDT', 'BCHUSDT'   # Popüler coinler
            ]
            
            # Her borsa için triangle fırsatları
            triangle_data = {}
            
            for exchange in self.exchanges:
                # Exchange bakiyesini al
                balance = db.get_exchange_balance(exchange, 'USDT')
                if not balance:
                    balance = {'USDT': self.initial_balances[exchange]['USDT']}
                
                # Exchange coin fiyatlarını al
                coin_prices = db.get_coin_prices(exchange)
                
                # Triangle fırsatları hesapla (basit simülasyon)
                triangle_opportunities = self._find_triangle_opportunities(exchange, triangle_pairs, coin_prices)
                
                # Günlük kar ve işlem sayısını al
                daily_stats = db.get_daily_profit(exchange)
                
                triangle_data[exchange] = {
                    'balance': balance,
                    'daily_profit': daily_stats.get('profit', 0.0),
                    'total_trades': daily_stats.get('trades_count', 0),
                    'opportunities': triangle_opportunities,
                    'coin_data': coin_prices,
                    'mode': 'triangle',
                    'status': 'connected'
                }
            
            return {
                'mode': 'triangle',
                'exchanges': triangle_data,
                'total_balance': sum(data['balance'].get('USDT', 0) for data in triangle_data.values()),
                'total_profit': sum(data['daily_profit'] for data in triangle_data.values()),
                'total_trades': sum(data['total_trades'] for data in triangle_data.values()),
                'total_opportunities': sum(len(data['opportunities']) for data in triangle_data.values()),
                'timestamp': datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"[ModeManager] Triangle data hatası: {e}")
            return {}
    
    async def get_cross_exchange_data(self) -> Dict[str, Any]:
        """Cross-exchange arbitraj verilerini getir (borsalar arası)"""
        try:
            # Gerçek borsa verilerini çek
            exchange_data = await self.data_fetcher.fetch_all_data()
            
            # Cross-exchange fırsatları bul
            opportunities = await self.data_fetcher.find_arbitrage_opportunities(exchange_data)
            
            # Her exchange için verileri organize et
            cross_data = {}
            
            for exchange in self.exchanges:
                # Exchange bilgilerini al
                exchange_info = exchange_data.get('exchanges', {}).get(exchange, {})
                
                # Bakiye bilgilerini al
                balance = db.get_exchange_balance(exchange, 'USDT')
                if not balance:
                    balance = {'USDT': self.initial_balances[exchange]['USDT']}
                
                # Bu exchange ile ilgili fırsatları filtrele
                exchange_opportunities = [
                    opp for opp in opportunities
                    if opp.get('buy_exchange', '').lower() == exchange.lower() or 
                       opp.get('sell_exchange', '').lower() == exchange.lower()
                ]
                
                # Günlük kar ve işlem sayısını al
                daily_stats = db.get_daily_profit(exchange)
                
                cross_data[exchange] = {
                    'balance': balance,
                    'daily_profit': daily_stats.get('profit', 0.0),
                    'total_trades': daily_stats.get('trades_count', 0),
                    'opportunities': exchange_opportunities,
                    'coin_data': exchange_info.get('data', {}),
                    'mode': 'cross',
                    'status': exchange_info.get('status', 'connected')
                }
            
            return {
                'mode': 'cross',
                'exchanges': cross_data,
                'total_balance': sum(data['balance'].get('USDT', 0) for data in cross_data.values()),
                'total_profit': sum(data['daily_profit'] for data in cross_data.values()),
                'total_trades': sum(data['total_trades'] for data in cross_data.values()),
                'total_opportunities': len(opportunities),
                'timestamp': datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"[ModeManager] Cross-exchange data hatası: {e}")
            return {}
    
    def _find_triangle_opportunities(self, exchange: str, pairs: List[str], coin_prices: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Triangle arbitraj fırsatlarını bul (simülasyon)"""
        opportunities = []
        
        # Triangle arbitraj için basit simülasyon
        # Gerçek implementasyonda: A->B->C->A döngüsü analizi
        
        for i, pair1 in enumerate(pairs[:3]):  # İlk 3 çift için
            if pair1 in coin_prices:
                # Basit triangle fırsatı simülasyonu
                profit_pct = 0.1 + (i * 0.05)  # %0.1-0.2 kar
                
                opportunities.append({
                    'symbol': f"{pair1}_TRIANGLE",
                    'buy_exchange': exchange,
                    'sell_exchange': exchange,  # Aynı borsa içi
                    'buy_price': coin_prices[pair1]['price'] * 0.999,
                    'sell_price': coin_prices[pair1]['price'] * 1.001,
                    'profit_pct': profit_pct,
                    'timestamp': datetime.now().isoformat(),
                    'type': 'triangle'
                })
        
        return opportunities
    
    async def get_current_mode_data(self) -> Dict[str, Any]:
        """Mevcut moda göre veri getir"""
        if self.current_mode == 'triangle':
            return await self.get_triangle_data()
        else:
            return await self.get_cross_exchange_data()
    
    async def get_exchange_summary(self, exchange: str) -> Dict[str, Any]:
        """Belirli bir exchange'in özetini getir - Gerçek API verileri ile"""
        try:
            # Gerçek borsa verilerini çek
            exchange_data = await self.data_fetcher.fetch_all_data()
            exchange_info = exchange_data.get('exchanges', {}).get(exchange, {})
            
            # Bakiye bilgilerini al
            balance = exchange_info.get('balance', {'USDT': 0.0})
            balance_usdt = balance.get('USDT', 0.0)
            
            # Günlük kar ve işlem sayısını al
            daily_stats = {'profit': 0.0, 'trades_count': 0}
            
            # Exchange'e ait fırsatları al (sadece bu exchange'i içeren)
            opportunities = await self.get_exchange_opportunities(exchange)
            
            # Gerçek coin fiyatları - sadece gerçek API verileri
            coin_data = exchange_info.get('data', {})
            
            # Gerçek veri yoksa boş döndür, mock data kullanma
            if not coin_data:
                logger.warning(f"[ModeManager] {exchange} için gerçek veri bulunamadı, boş döndürülüyor")
                coin_data = {}
            
            return {
                'name': exchange,
                'balance': balance_usdt,
                'daily_profit': daily_stats.get('profit', 0.0),
                'total_trades': daily_stats.get('trades_count', 0),
                'opportunities': opportunities,
                'coin_data': coin_data,
                'mode': self.current_mode,
                'status': exchange_info.get('status', 'connected'),
                'fees': exchange_info.get('fees', {}),
                'last_update': datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"[ModeManager] Exchange summary hatası: {e}")
            # Hata durumunda boş veri döndür
            return {
                'name': exchange,
                'balance': 0.0,
                'daily_profit': 0.0,
                'total_trades': 0,
                'opportunities': [],
                'coin_data': {},
                'mode': self.current_mode,
                'status': 'error',
                'fees': {},
                'last_update': datetime.now().isoformat()
            }
    
    async def get_exchange_opportunities(self, exchange: str) -> List[Dict[str, Any]]:
        """Belirli exchange için fırsatları filtrele"""
        try:
            # Tüm fırsatları çek
            exchange_data = await self.data_fetcher.fetch_all_data()
            all_opportunities = await self.data_fetcher.find_arbitrage_opportunities(exchange_data)
            
            # Exchange-specific fırsatları filtrele
            exchange_opportunities = []
            for opp in all_opportunities:
                if (opp.get('buy_exchange', '').lower() == exchange.lower() or 
                    opp.get('sell_exchange', '').lower() == exchange.lower()):
                    exchange_opportunities.append(opp)
            
            logger.info(f"[ModeManager] {exchange} için {len(exchange_opportunities)} fırsat bulundu")
            return exchange_opportunities
            
        except Exception as e:
            logger.error(f"[ModeManager] {exchange} exchange opportunities hatası: {e}")
            return []
    
    async def get_profit_history(self, timeframe: str) -> List[Dict[str, Any]]:
        """Profit history verilerini getir"""
        try:
            # Database'den profit history al
            # Şimdilik simüle edilmiş veri döndür
            return self.generate_profit_history_data(timeframe)
        except Exception as e:
            logger.error(f"[ModeManager] Profit history hatası: {e}")
            return []
    
    def generate_profit_history_data(self, timeframe: str) -> List[Dict[str, Any]]:
        """Simüle edilmiş profit history verisi oluştur"""
        import random
        from datetime import datetime, timedelta
        
        now = datetime.now()
        data = []
        
        # Timeframe'e göre veri noktası sayısı
        count_map = {
            '15m': 60,   # 15 saat
            '1h': 24,    # 24 saat
            '4h': 42,    # 7 gün
            '24h': 30,   # 30 gün
            '7d': 7      # 7 gün
        }
        
        count = count_map.get(timeframe, 30)
        interval_map = {
            '15m': timedelta(minutes=15),
            '1h': timedelta(hours=1),
            '4h': timedelta(hours=4),
            '24h': timedelta(days=1),
            '7d': timedelta(days=1)
        }
        
        interval = interval_map.get(timeframe, timedelta(hours=1))
        
        # Simüle edilmiş profit verisi oluştur
        base_profit = 0.0
        for i in range(count):
            timestamp = now - (interval * (count - i))
            
            # Realistic profit fluctuations
            profit_change = random.uniform(-0.5, 0.8)  # -0.5% to +0.8%
            base_profit += profit_change
            base_profit = max(0, base_profit)  # Profit can't go negative
            
            data.append({
                'timestamp': timestamp.isoformat(),
                'profit': round(base_profit, 2),
                'profit_pct': round(profit_change, 2),
                'cumulative_profit': round(base_profit, 2)
            })
        
        return data

    def simulate_trade(self, exchange: str, symbol: str, side: str, amount: float, price: float, profit: float):
        """İşlem simülasyonu (test mode)"""
        try:
            # İşlemi database'e kaydet
            db.save_trade(exchange, symbol, side, amount, price, profit, self.current_mode)
            
            # Günlük karı güncelle
            daily_stats = db.get_daily_profit(exchange)
            new_profit = daily_stats.get('profit', 0.0) + profit
            new_trades_count = daily_stats.get('trades_count', 0) + 1
            
            today = datetime.now().strftime('%Y-%m-%d')
            db.save_daily_profit(exchange, today, new_profit, new_trades_count, self.current_mode)
            
            logger.info(f"[ModeManager] Trade simulated: {exchange} {symbol} {side} {amount} @ {price}")
            
        except Exception as e:
            logger.error(f"[ModeManager] Trade simulation hatası: {e}")
    
    def get_mode_stats(self) -> Dict[str, Any]:
        """Mod bazlı istatistikleri getir"""
        try:
            stats = db.get_stats(mode=self.current_mode)
            
            return {
                'mode': self.current_mode,
                'total_profit': stats.get('total_profit', 0.0),
                'total_trades': stats.get('total_trades', 0),
                'active_opportunities': stats.get('active_opportunities', 0),
                'success_rate': self._calculate_success_rate(),
                'timestamp': datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"[ModeManager] Mode stats hatası: {e}")
            return {}
    
    def _calculate_success_rate(self) -> float:
        """Başarı oranını hesapla"""
        try:
            trades = db.get_trades(mode=self.current_mode, limit=1000)
            if not trades:
                return 0.0
            
            profitable_trades = sum(1 for trade in trades if trade['profit'] > 0)
            return (profitable_trades / len(trades)) * 100
            
        except Exception as e:
            logger.error(f"[ModeManager] Success rate hesaplama hatası: {e}")
            return 0.0
    
    def get_mode_stats(self) -> Dict[str, Any]:
        """Mevcut mod için istatistikleri döndürür."""
        try:
            # Database'den istatistikleri çek
            opportunities = db.get_opportunities(mode=self.current_mode, limit=100)
            trade_history = db.get_trade_history(mode=self.current_mode, limit=100)
            
            # Basit hesaplamalar
            total_profit = sum(float(trade.get('profit', 0)) for trade in trade_history)
            successful_trades = len([t for t in trade_history if t.get('status') == 'success'])
            total_trades = len(trade_history)
            success_rate = (successful_trades / total_trades * 100) if total_trades > 0 else 0
            
            return {
                "total_profit": total_profit,
                "total_trades": total_trades,
                "success_rate": success_rate,
                "active_opportunities": len(opportunities),
                "mode": self.current_mode
            }
        except Exception as e:
            logger.error(f"[ModeManager] Stats hatası: {e}")
            return {
                "total_profit": 0.0,
                "total_trades": 0,
                "success_rate": 0.0,
                "active_opportunities": 0,
                "mode": self.current_mode
            }

# Global mode manager instance
mode_manager = ModeManager()
