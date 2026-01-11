"""
Backtesting Framework
Geçmiş verilerle arbitraj stratejilerini test etme
"""
import asyncio
import logging
import pandas as pd
import numpy as np
from decimal import Decimal
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path

logger = logging.getLogger(__name__)

class ArbitrageBacktester:
    """Arbitraj stratejileri için backtesting framework"""
    
    def __init__(self, 
                 initial_balance: float = 10000,
                 fee_rate: float = 0.001,
                 slippage_rate: float = 0.0005,
                 min_profit_threshold: float = 0.003):
        self.initial_balance = Decimal(str(initial_balance))
        self.fee_rate = Decimal(str(fee_rate))
        self.slippage_rate = Decimal(str(slippage_rate))
        self.min_profit_threshold = Decimal(str(min_profit_threshold))
        
        # Backtest state
        self.balance = self.initial_balance
        self.trades = []
        self.equity_curve = []
        self.metrics = {}
        
    async def load_historical_data(self, 
                                   data_path: str,
                                   start_date: Optional[datetime] = None,
                                   end_date: Optional[datetime] = None) -> pd.DataFrame:
        """Geçmiş veriyi yükle"""
        try:
            # CSV veya JSON formatında veri yükle
            if data_path.endswith('.csv'):
                df = pd.read_csv(data_path)
            elif data_path.endswith('.json'):
                df = pd.read_json(data_path)
            else:
                raise ValueError("Desteklenmeyen dosya formatı")
            
            # Timestamp'i datetime'a çevir
            if 'timestamp' in df.columns:
                df['timestamp'] = pd.to_datetime(df['timestamp'])
                df = df.sort_values('timestamp')
            
            # Tarih filtreleme
            if start_date:
                df = df[df['timestamp'] >= start_date]
            if end_date:
                df = df[df['timestamp'] <= end_date]
            
            logger.info(f"[BACKTEST] {len(df)} satır veri yüklendi")
            return df
            
        except Exception as e:
            logger.error(f"[BACKTEST] Veri yükleme hatası: {e}")
            return pd.DataFrame()
    
    async def simulate_opportunity(self, 
                                   row: pd.Series,
                                   strategy_params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Bir fırsatı simüle et"""
        try:
            # Fırsat verilerini al
            symbol = row.get('symbol', 'UNKNOWN')
            buy_price = Decimal(str(row.get('buy_price', 0)))
            sell_price = Decimal(str(row.get('sell_price', 0)))
            liquidity = Decimal(str(row.get('liquidity', 0)))
            
            if buy_price <= 0 or sell_price <= 0:
                return None
            
            # Spread hesapla
            spread = (sell_price - buy_price) / buy_price
            
            # Fee ve slippage
            total_fees = self.fee_rate * 2  # Buy + sell
            total_slippage = self.slippage_rate * 2
            
            # Net profit
            net_profit_pct = spread - total_fees - total_slippage
            
            # Threshold kontrolü
            threshold = Decimal(str(strategy_params.get('min_profit_threshold', self.min_profit_threshold)))
            if net_profit_pct < threshold:
                return None
            
            # Trade size hesapla
            max_trade_size = min(
                self.balance * Decimal('0.1'),  # Max %10 of balance
                liquidity * Decimal('0.5')      # Max %50 of liquidity
            )
            
            if max_trade_size <= 0:
                return None
            
            # Trade simülasyonu
            trade = {
                'timestamp': row.get('timestamp'),
                'symbol': symbol,
                'buy_exchange': row.get('buy_exchange', 'unknown'),
                'sell_exchange': row.get('sell_exchange', 'unknown'),
                'buy_price': float(buy_price),
                'sell_price': float(sell_price),
                'amount': float(max_trade_size / buy_price),
                'cost': float(max_trade_size),
                'revenue': float(max_trade_size * (Decimal('1') + net_profit_pct)),
                'profit': float(max_trade_size * net_profit_pct),
                'profit_pct': float(net_profit_pct * 100),
                'spread': float(spread * 100),
                'fees': float(total_fees * 100),
                'slippage': float(total_slippage * 100)
            }
            
            return trade
            
        except Exception as e:
            logger.error(f"[BACKTEST] Fırsat simülasyonu hatası: {e}")
            return None
    
    async def run_backtest(self,
                          data: pd.DataFrame,
                          strategy_params: Dict[str, Any]) -> Dict[str, Any]:
        """Backtesti çalıştır"""
        try:
            logger.info(f"[BACKTEST] Backtest başlatılıyor...")
            logger.info(f"[BACKTEST] Başlangıç bakiyesi: ${float(self.initial_balance):,.2f}")
            logger.info(f"[BACKTEST] Veri aralığı: {len(data)} satır")
            
            # Reset state
            self.balance = self.initial_balance
            self.trades = []
            self.equity_curve = []
            
            # Her satır için simülasyon
            for idx, row in data.iterrows():
                # Fırsatı simüle et
                trade = await self.simulate_opportunity(row, strategy_params)
                
                if trade:
                    # Trade'i gerçekleştir
                    profit = Decimal(str(trade['profit']))
                    self.balance += profit
                    self.trades.append(trade)
                    
                    # Equity curve güncelle
                    self.equity_curve.append({
                        'timestamp': trade['timestamp'],
                        'balance': float(self.balance),
                        'trade_profit': float(profit)
                    })
                    
                    if len(self.trades) % 100 == 0:
                        logger.info(f"[BACKTEST] {len(self.trades)} trade simüle edildi")
            
            # Metrikleri hesapla
            self.metrics = await self.calculate_metrics()
            
            logger.info(f"[BACKTEST] Backtest tamamlandı")
            logger.info(f"[BACKTEST] Toplam trade: {len(self.trades)}")
            logger.info(f"[BACKTEST] Final bakiye: ${float(self.balance):,.2f}")
            logger.info(f"[BACKTEST] Toplam kar: ${float(self.balance - self.initial_balance):,.2f}")
            
            return {
                'success': True,
                'trades': self.trades,
                'equity_curve': self.equity_curve,
                'metrics': self.metrics
            }
            
        except Exception as e:
            logger.error(f"[BACKTEST] Backtest hatası: {e}")
            return {
                'success': False,
                'error': str(e)
            }
    
    async def calculate_metrics(self) -> Dict[str, Any]:
        """Backtest metriklerini hesapla"""
        try:
            if not self.trades:
                return {}
            
            # DataFrame'e çevir
            trades_df = pd.DataFrame(self.trades)
            
            # Basic metrics
            total_trades = len(self.trades)
            winning_trades = len(trades_df[trades_df['profit'] > 0])
            losing_trades = len(trades_df[trades_df['profit'] < 0])
            
            win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0
            
            total_profit = float(self.balance - self.initial_balance)
            total_return_pct = (total_profit / float(self.initial_balance)) * 100
            
            avg_profit = trades_df['profit'].mean()
            avg_profit_pct = trades_df['profit_pct'].mean()
            
            max_profit = trades_df['profit'].max()
            max_loss = trades_df['profit'].min()
            
            # Sharpe Ratio
            returns = trades_df['profit_pct'].values
            sharpe_ratio = (np.mean(returns) / np.std(returns)) * np.sqrt(252) if len(returns) > 1 else 0
            
            # Maximum Drawdown
            equity_df = pd.DataFrame(self.equity_curve)
            equity_df['cummax'] = equity_df['balance'].cummax()
            equity_df['drawdown'] = (equity_df['balance'] - equity_df['cummax']) / equity_df['cummax'] * 100
            max_drawdown = equity_df['drawdown'].min()
            
            # Profit Factor
            gross_profit = trades_df[trades_df['profit'] > 0]['profit'].sum()
            gross_loss = abs(trades_df[trades_df['profit'] < 0]['profit'].sum())
            profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else float('inf')
            
            # Time metrics
            if 'timestamp' in trades_df.columns:
                first_trade = trades_df['timestamp'].min()
                last_trade = trades_df['timestamp'].max()
                duration_days = (last_trade - first_trade).total_seconds() / 86400
                trades_per_day = total_trades / duration_days if duration_days > 0 else 0
            else:
                duration_days = 0
                trades_per_day = 0
            
            metrics = {
                'total_trades': total_trades,
                'winning_trades': winning_trades,
                'losing_trades': losing_trades,
                'win_rate': round(win_rate, 2),
                'total_profit': round(total_profit, 2),
                'total_return_pct': round(total_return_pct, 2),
                'avg_profit': round(avg_profit, 2),
                'avg_profit_pct': round(avg_profit_pct, 4),
                'max_profit': round(max_profit, 2),
                'max_loss': round(max_loss, 2),
                'sharpe_ratio': round(sharpe_ratio, 2),
                'max_drawdown': round(max_drawdown, 2),
                'profit_factor': round(profit_factor, 2),
                'duration_days': round(duration_days, 2),
                'trades_per_day': round(trades_per_day, 2),
                'initial_balance': float(self.initial_balance),
                'final_balance': float(self.balance)
            }
            
            return metrics
            
        except Exception as e:
            logger.error(f"[BACKTEST] Metrik hesaplama hatası: {e}")
            return {}
    
    def save_results(self, output_path: str):
        """Backtest sonuçlarını kaydet"""
        try:
            results = {
                'metrics': self.metrics,
                'trades': self.trades,
                'equity_curve': self.equity_curve,
                'config': {
                    'initial_balance': float(self.initial_balance),
                    'fee_rate': float(self.fee_rate),
                    'slippage_rate': float(self.slippage_rate),
                    'min_profit_threshold': float(self.min_profit_threshold)
                }
            }
            
            output_file = Path(output_path)
            output_file.parent.mkdir(parents=True, exist_ok=True)
            
            with open(output_file, 'w') as f:
                json.dump(results, f, indent=2, default=str)
            
            logger.info(f"[BACKTEST] Sonuçlar kaydedildi: {output_path}")
            
        except Exception as e:
            logger.error(f"[BACKTEST] Sonuç kaydetme hatası: {e}")
    
    def generate_report(self) -> str:
        """Backtest raporu oluştur"""
        try:
            report = []
            report.append("=" * 60)
            report.append("BACKTEST REPORT")
            report.append("=" * 60)
            report.append("")
            
            # Configuration
            report.append("Configuration:")
            report.append(f"  Initial Balance: ${float(self.initial_balance):,.2f}")
            report.append(f"  Fee Rate: {float(self.fee_rate)*100:.2f}%")
            report.append(f"  Slippage Rate: {float(self.slippage_rate)*100:.2f}%")
            report.append(f"  Min Profit Threshold: {float(self.min_profit_threshold)*100:.2f}%")
            report.append("")
            
            # Performance Metrics
            if self.metrics:
                report.append("Performance Metrics:")
                report.append(f"  Total Trades: {self.metrics.get('total_trades', 0)}")
                report.append(f"  Win Rate: {self.metrics.get('win_rate', 0):.2f}%")
                report.append(f"  Total Return: {self.metrics.get('total_return_pct', 0):.2f}%")
                report.append(f"  Total Profit: ${self.metrics.get('total_profit', 0):,.2f}")
                report.append(f"  Average Profit: ${self.metrics.get('avg_profit', 0):.2f}")
                report.append(f"  Average Profit %: {self.metrics.get('avg_profit_pct', 0):.4f}%")
                report.append(f"  Max Profit: ${self.metrics.get('max_profit', 0):.2f}")
                report.append(f"  Max Loss: ${self.metrics.get('max_loss', 0):.2f}")
                report.append(f"  Sharpe Ratio: {self.metrics.get('sharpe_ratio', 0):.2f}")
                report.append(f"  Max Drawdown: {self.metrics.get('max_drawdown', 0):.2f}%")
                report.append(f"  Profit Factor: {self.metrics.get('profit_factor', 0):.2f}")
                report.append(f"  Duration: {self.metrics.get('duration_days', 0):.2f} days")
                report.append(f"  Trades/Day: {self.metrics.get('trades_per_day', 0):.2f}")
                report.append("")
            
            # Final Balance
            report.append("Final Results:")
            report.append(f"  Initial Balance: ${float(self.initial_balance):,.2f}")
            report.append(f"  Final Balance: ${float(self.balance):,.2f}")
            report.append(f"  Net Profit/Loss: ${float(self.balance - self.initial_balance):,.2f}")
            report.append("")
            
            report.append("=" * 60)
            
            return "\n".join(report)
            
            except Exception as e:
            logger.error(f"[BACKTEST] Rapor oluşturma hatası: {e}")
            return "Report generation failed"


# Example usage
async def example_backtest():
    """Örnek backtest"""
    
    # Backtester oluştur
    backtester = ArbitrageBacktester(
        initial_balance=10000,
        fee_rate=0.001,
        slippage_rate=0.0005,
        min_profit_threshold=0.003
    )
    
    # Örnek veri oluştur (gerçek kullanımda CSV/JSON'dan yüklenecek)
    sample_data = pd.DataFrame({
        'timestamp': pd.date_range(start='2024-01-01', periods=1000, freq='1min'),
        'symbol': ['BTCUSDT'] * 1000,
        'buy_exchange': ['binance'] * 1000,
        'sell_exchange': ['kucoin'] * 1000,
        'buy_price': np.random.uniform(40000, 41000, 1000),
        'sell_price': np.random.uniform(40100, 41100, 1000),
        'liquidity': np.random.uniform(50000, 100000, 1000)
    })
    
    # Strategy parametreleri
    strategy_params = {
        'min_profit_threshold': 0.003,
        'max_position_size_pct': 0.1
    }
    
    # Backtest çalıştır
    results = await backtester.run_backtest(sample_data, strategy_params)
    
    # Rapor yazdır
    print(backtester.generate_report())
    
    # Sonuçları kaydet
    backtester.save_results('backtest_results.json')


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(example_backtest())
