"""
Trade Recorder
İşlem detaylarını kaydeder ve raporlar
"""
import logging
from typing import Dict, List, Any
from datetime import datetime
from src.database import DatabaseManager

logger = logging.getLogger(__name__)

class TradeRecorder:
    """İşlem kayıt ve raporlama sistemi"""
    
    def __init__(self):
        self.db = DatabaseManager()
        self.daily_trades = []
        self.daily_profit = 0.0
        
    def log_trade(self, trade_result: Dict[str, Any]):
        """
        İşlemi kaydet
        
        Args:
            trade_result: {
                'success': bool,
                'symbol': str,
                'buy_exchange': str,
                'sell_exchange': str,
                'buy_filled_qty': float,
                'sell_filled_qty': float,
                'buy_filled_price': float,
                'sell_filled_price': float,
                'net_profit_usdt': float,
                'net_profit_pct': float,
                'fees_usdt': float,
                'timestamp': str
            }
        """
        try:
            if trade_result['success']:
                # Database'e kaydet
                self.db.save_opportunity(
                    symbol=trade_result['symbol'],
                    buy_exchange=trade_result['buy_exchange'],
                    sell_exchange=trade_result['sell_exchange'],
                    buy_price=trade_result['buy_filled_price'],
                    sell_price=trade_result['sell_filled_price'],
                    profit_pct=trade_result['net_profit_pct'],
                    mode='cross'
                )
                
                # Profit history'ye kaydet
                self.db.save_profit_history(
                    exchange=trade_result['buy_exchange'],
                    symbol=trade_result['symbol'],
                    profit=trade_result['net_profit_usdt'],
                    mode='cross'
                )
                
                # Daily stats güncelle
                self.daily_trades.append(trade_result)
                self.daily_profit += trade_result['net_profit_usdt']
                
                logger.info(f"[TradeRecorder] İşlem kaydedildi: {trade_result['symbol']} - "
                           f"Net kar: ${trade_result['net_profit_usdt']:.2f} ({trade_result['net_profit_pct']:.3f}%)")
                logger.info(f"[TradeRecorder] Günlük toplam: {len(self.daily_trades)} işlem, "
                           f"${self.daily_profit:.2f} kar")
            else:
                logger.warning(f"[TradeRecorder] Başarısız işlem: {trade_result.get('error', 'Unknown error')}")
                
        except Exception as e:
            logger.error(f"[TradeRecorder] Kayıt hatası: {e}")
    
    def get_daily_report(self) -> Dict[str, Any]:
        """Günlük rapor oluştur"""
        try:
            if not self.daily_trades:
                return {
                    'total_trades': 0,
                    'total_profit_usdt': 0.0,
                    'avg_profit_usdt': 0.0,
                    'avg_profit_pct': 0.0,
                    'best_trade': None,
                    'worst_trade': None
                }
            
            # İstatistikler
            total_trades = len(self.daily_trades)
            total_profit = sum(t['net_profit_usdt'] for t in self.daily_trades)
            avg_profit = total_profit / total_trades
            avg_profit_pct = sum(t['net_profit_pct'] for t in self.daily_trades) / total_trades
            
            # En iyi ve en kötü işlem
            best_trade = max(self.daily_trades, key=lambda x: x['net_profit_usdt'])
            worst_trade = min(self.daily_trades, key=lambda x: x['net_profit_usdt'])
            
            report = {
                'total_trades': total_trades,
                'total_profit_usdt': round(total_profit, 2),
                'avg_profit_usdt': round(avg_profit, 2),
                'avg_profit_pct': round(avg_profit_pct, 3),
                'best_trade': {
                    'symbol': best_trade['symbol'],
                    'profit': best_trade['net_profit_usdt'],
                    'profit_pct': best_trade['net_profit_pct']
                },
                'worst_trade': {
                    'symbol': worst_trade['symbol'],
                    'profit': worst_trade['net_profit_usdt'],
                    'profit_pct': worst_trade['net_profit_pct']
                },
                'timestamp': datetime.now().isoformat()
            }
            
            logger.info(f"[DailyReport] {total_trades} işlem, ${total_profit:.2f} toplam kar")
            
            return report
            
        except Exception as e:
            logger.error(f"[DailyReport] Rapor hatası: {e}")
            return {}
    
    def reset_daily_stats(self):
        """Günlük istatistikleri sıfırla"""
        self.daily_trades = []
        self.daily_profit = 0.0
        logger.info("[TradeRecorder] Günlük istatistikler sıfırlandı")

# Global instance
trade_recorder = TradeRecorder()

