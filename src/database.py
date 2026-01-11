"""
Database Management System
SQLite tabanlı veri saklama sistemi
"""
import sqlite3
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional
from pathlib import Path

logger = logging.getLogger(__name__)

class DatabaseManager:
    """Database yönetim sınıfı"""
    
    def __init__(self, db_path: str = "data/arbitrage.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(exist_ok=True)
        self.init_database()
    
    def init_database(self):
        """Database'i başlat ve tabloları oluştur"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                # Bot durumu tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS bot_status (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        mode TEXT NOT NULL,
                        is_running BOOLEAN NOT NULL,
                        last_update TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        status_data TEXT
                    )
                ''')
                
                # Exchange bakiyeleri tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS exchange_balances (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        exchange TEXT NOT NULL,
                        symbol TEXT NOT NULL,
                        balance REAL NOT NULL,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                
                # Arbitraj fırsatları tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS arbitrage_opportunities (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        symbol TEXT NOT NULL,
                        buy_exchange TEXT NOT NULL,
                        sell_exchange TEXT NOT NULL,
                        buy_price REAL NOT NULL,
                        sell_price REAL NOT NULL,
                        profit_pct REAL NOT NULL,
                        mode TEXT NOT NULL,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                
                # İşlem geçmişi tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS trade_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        exchange TEXT NOT NULL,
                        symbol TEXT NOT NULL,
                        side TEXT NOT NULL,
                        amount REAL NOT NULL,
                        price REAL NOT NULL,
                        profit REAL NOT NULL,
                        mode TEXT NOT NULL,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                
                # Kar geçmişi tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS profit_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        exchange TEXT NOT NULL,
                        symbol TEXT NOT NULL,
                        profit REAL NOT NULL,
                        mode TEXT NOT NULL,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                
                # Günlük kar tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS daily_profits (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        exchange TEXT NOT NULL,
                        date TEXT NOT NULL,
                        profit REAL NOT NULL,
                        trades_count INTEGER NOT NULL,
                        mode TEXT NOT NULL,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                
                # Coin fiyatları tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS coin_prices (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        exchange TEXT NOT NULL,
                        symbol TEXT NOT NULL,
                        price REAL NOT NULL,
                        bid REAL NOT NULL,
                        ask REAL NOT NULL,
                        volume REAL NOT NULL,
                        price_change_pct REAL NOT NULL,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                
                # Performance metrics tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS performance_metrics (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        metric_name TEXT NOT NULL,
                        metric_value REAL NOT NULL,
                        exchange TEXT,
                        symbol TEXT,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                
                # System logs tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS system_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        log_level TEXT NOT NULL,
                        module TEXT NOT NULL,
                        message TEXT NOT NULL,
                        details TEXT,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                
                # API cache tablosu
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS api_cache (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        cache_key TEXT UNIQUE NOT NULL,
                        cache_value TEXT NOT NULL,
                        exchange TEXT,
                        expires_at DATETIME NOT NULL,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                
                conn.commit()
                logger.info("[OK] Database başlatıldı")
                
        except Exception as e:
            logger.error(f"[ERR] Database başlatma hatası: {e}")
            raise
    
    def save_bot_status(self, mode: str, is_running: bool, status_data: Dict[str, Any] = None):
        """Bot durumunu kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO bot_status (mode, is_running, status_data)
                    VALUES (?, ?, ?)
                ''', (mode, is_running, json.dumps(status_data or {})))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] Bot status kaydetme hatası: {e}")
    
    def get_bot_status(self, mode: str = None) -> Dict[str, Any]:
        """Bot durumunu getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                if mode:
                    cursor.execute('''
                        SELECT * FROM bot_status 
                        WHERE mode = ? 
                        ORDER BY timestamp DESC 
                        LIMIT 1
                    ''', (mode,))
                else:
                    cursor.execute('''
                        SELECT * FROM bot_status 
                        ORDER BY timestamp DESC 
                        LIMIT 1
                    ''')
                
                result = cursor.fetchone()
                if result:
                    return {
                        'mode': result[1],
                        'is_running': bool(result[2]),
                        'last_update': result[3],
                        'status_data': json.loads(result[4] or '{}')
                    }
                return {}
        except Exception as e:
            logger.error(f"[ERR] Bot status getirme hatası: {e}")
            return {}
    
    def save_exchange_balance(self, exchange: str, symbol: str, balance: float):
        """Exchange bakiyesini kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO exchange_balances (exchange, symbol, balance)
                    VALUES (?, ?, ?)
                ''', (exchange, symbol, balance))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] Exchange balance kaydetme hatası: {e}")
    
    def get_exchange_balance(self, exchange: str, symbol: str = None) -> Dict[str, float]:
        """Exchange bakiyesini getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                if symbol:
                    cursor.execute('''
                        SELECT symbol, balance FROM exchange_balances 
                        WHERE exchange = ? AND symbol = ?
                        ORDER BY timestamp DESC 
                        LIMIT 1
                    ''', (exchange, symbol))
                    result = cursor.fetchone()
                    return {symbol: result[1]} if result else {}
                else:
                    cursor.execute('''
                        SELECT symbol, balance FROM exchange_balances 
                        WHERE exchange = ?
                        ORDER BY timestamp DESC
                    ''', (exchange,))
                    results = cursor.fetchall()
                    return {symbol: balance for symbol, balance in results}
        except Exception as e:
            logger.error(f"[ERR] Exchange balance getirme hatası: {e}")
            return {}
    
    def save_profit_history(self, exchange: str, symbol: str, profit: float, mode: str):
        """Profit history kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO profit_history (exchange, symbol, profit, mode, timestamp)
                    VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                ''', (exchange, symbol, profit, mode))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] Profit history kaydetme hatası: {e}")
    
    def get_profit_history(self, timeframe: str = '1h') -> List[Dict[str, Any]]:
        """Profit history getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                # Timeframe'e göre filtrele
                if timeframe == '1h':
                    cursor.execute('''
                        SELECT * FROM profit_history 
                        WHERE timestamp >= datetime('now', '-1 hour')
                        ORDER BY timestamp DESC
                    ''')
                elif timeframe == '24h':
                    cursor.execute('''
                        SELECT * FROM profit_history 
                        WHERE timestamp >= datetime('now', '-1 day')
                        ORDER BY timestamp DESC
                    ''')
                else:
                    cursor.execute('''
                        SELECT * FROM profit_history 
                        ORDER BY timestamp DESC
                        LIMIT 100
                    ''')
                
                results = cursor.fetchall()
                columns = [desc[0] for desc in cursor.description]
                
                return [dict(zip(columns, row)) for row in results]
                
        except Exception as e:
            logger.error(f"[ERR] Profit history getirme hatası: {e}")
            return []
    
    def get_trade_history(self, exchange: str = None, limit: int = 100) -> List[Dict[str, Any]]:
        """Trade history getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                if exchange:
                    cursor.execute('''
                        SELECT * FROM trade_history 
                        WHERE exchange = ?
                        ORDER BY timestamp DESC
                        LIMIT ?
                    ''', (exchange, limit))
                else:
                    cursor.execute('''
                        SELECT * FROM trade_history 
                        ORDER BY timestamp DESC
                        LIMIT ?
                    ''', (limit,))
                
                results = cursor.fetchall()
                columns = [desc[0] for desc in cursor.description]
                
                return [dict(zip(columns, row)) for row in results]
                
        except Exception as e:
            logger.error(f"[ERR] Trade history getirme hatası: {e}")
            return []
    
    def save_trade_detailed(self, trade_data: Dict[str, Any]):
        """
        Detaylı trade kaydı
        
        Args:
            trade_data: {
                'symbol', 'buy_exchange', 'sell_exchange',
                'buy_price', 'sell_price', 'quantity',
                'net_profit_usdt', 'net_profit_pct',
                'fees_usdt', 'slippage_cost', 'transfer_cost',
                'buy_fill_ratio', 'sell_fill_ratio',
                'execution_mode', 'execution_time_ms',
                'network_used', 'mode'
            }
        """
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO trade_history (
                        exchange, symbol, side, amount, price, profit, mode, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ''', (
                    trade_data['buy_exchange'],
                    trade_data['symbol'],
                    'buy',
                    trade_data['quantity'],
                    trade_data['buy_price'],
                    trade_data['net_profit_usdt'],
                    trade_data.get('mode', 'cross')
                ))
                
                # Sell side
                cursor.execute('''
                    INSERT INTO trade_history (
                        exchange, symbol, side, amount, price, profit, mode, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ''', (
                    trade_data['sell_exchange'],
                    trade_data['symbol'],
                    'sell',
                    trade_data['quantity'],
                    trade_data['sell_price'],
                    0,  # Profit sadece buy side'da
                    trade_data.get('mode', 'cross')
                ))
                
                conn.commit()
                logger.info(f"[DB] Detaylı trade kaydedildi: {trade_data['symbol']}")
        except Exception as e:
            logger.error(f"[ERR] Detaylı trade kaydetme hatası: {e}")
    
    def save_performance_metric(self, metric_name: str, metric_value: float, 
                               exchange: str = None, symbol: str = None):
        """Performance metriği kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO performance_metrics 
                    (metric_name, metric_value, exchange, symbol)
                    VALUES (?, ?, ?, ?)
                ''', (metric_name, metric_value, exchange, symbol))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] Performance metric kaydetme hatası: {e}")
    
    def get_performance_metrics(self, metric_name: str = None, 
                               timeframe: str = '1h') -> List[Dict[str, Any]]:
        """Performance metriklerini getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                time_filter = {
                    '15m': "datetime('now', '-15 minutes')",
                    '1h': "datetime('now', '-1 hour')",
                    '4h': "datetime('now', '-4 hours')",
                    '24h': "datetime('now', '-1 day')",
                    '7d': "datetime('now', '-7 days')"
                }.get(timeframe, "datetime('now', '-1 hour')")
                
                if metric_name:
                    cursor.execute(f'''
                        SELECT * FROM performance_metrics 
                        WHERE metric_name = ? AND timestamp >= {time_filter}
                        ORDER BY timestamp DESC
                    ''', (metric_name,))
                else:
                    cursor.execute(f'''
                        SELECT * FROM performance_metrics 
                        WHERE timestamp >= {time_filter}
                        ORDER BY timestamp DESC
                    ''')
                
                results = cursor.fetchall()
                columns = [desc[0] for desc in cursor.description]
                return [dict(zip(columns, row)) for row in results]
                
        except Exception as e:
            logger.error(f"[ERR] Performance metrics getirme hatası: {e}")
            return []
    
    def save_system_log(self, log_level: str, module: str, message: str, details: Dict = None):
        """System log kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO system_logs 
                    (log_level, module, message, details)
                    VALUES (?, ?, ?, ?)
                ''', (log_level, module, message, json.dumps(details or {})))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] System log kaydetme hatası: {e}")
    
    def get_system_logs(self, log_level: str = None, module: str = None, 
                       limit: int = 100) -> List[Dict[str, Any]]:
        """System loglarını getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                query = "SELECT * FROM system_logs WHERE 1=1"
                params = []
                
                if log_level:
                    query += " AND log_level = ?"
                    params.append(log_level)
                
                if module:
                    query += " AND module = ?"
                    params.append(module)
                
                query += " ORDER BY timestamp DESC LIMIT ?"
                params.append(limit)
                
                cursor.execute(query, params)
                results = cursor.fetchall()
                columns = [desc[0] for desc in cursor.description]
                
                return [dict(zip(columns, row)) for row in results]
                
        except Exception as e:
            logger.error(f"[ERR] System logs getirme hatası: {e}")
            return []
    
    def save_cache(self, cache_key: str, cache_value: Any, exchange: str = None, 
                   ttl_seconds: int = 60):
        """API cache kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                expires_at = (datetime.now() + timedelta(seconds=ttl_seconds)).isoformat()
                
                cursor.execute('''
                    INSERT OR REPLACE INTO api_cache 
                    (cache_key, cache_value, exchange, expires_at)
                    VALUES (?, ?, ?, ?)
                ''', (cache_key, json.dumps(cache_value), exchange, expires_at))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] Cache kaydetme hatası: {e}")
    
    def get_cache(self, cache_key: str) -> Any:
        """API cache getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT cache_value, expires_at FROM api_cache 
                    WHERE cache_key = ?
                ''', (cache_key,))
                
                result = cursor.fetchone()
                if result:
                    cache_value, expires_at = result
                    if datetime.fromisoformat(expires_at) > datetime.now():
                        return json.loads(cache_value)
                    else:
                        # Expired, delete it
                        cursor.execute('DELETE FROM api_cache WHERE cache_key = ?', (cache_key,))
                        conn.commit()
                
                return None
        except Exception as e:
            logger.error(f"[ERR] Cache getirme hatası: {e}")
            return None
    
    def clear_expired_cache(self):
        """Süresi dolmuş cache'leri temizle"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    DELETE FROM api_cache 
                    WHERE expires_at < datetime('now')
                ''')
                conn.commit()
                logger.info(f"[DB] {cursor.rowcount} expired cache temizlendi")
        except Exception as e:
            logger.error(f"[ERR] Cache temizleme hatası: {e}")
    
    def save_opportunity(self, symbol: str, buy_exchange: str, sell_exchange: str, 
                        buy_price: float, sell_price: float, profit_pct: float, mode: str):
        """Arbitraj fırsatını kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO arbitrage_opportunities 
                    (symbol, buy_exchange, sell_exchange, buy_price, sell_price, profit_pct, mode)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                ''', (symbol, buy_exchange, sell_exchange, buy_price, sell_price, profit_pct, mode))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] Opportunity kaydetme hatası: {e}")
    
    def get_opportunities(self, mode: str = None, exchange: str = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Arbitraj fırsatlarını getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                query = 'SELECT * FROM arbitrage_opportunities WHERE 1=1'
                params = []
                
                if mode:
                    query += ' AND mode = ?'
                    params.append(mode)
                
                if exchange:
                    query += ' AND (buy_exchange = ? OR sell_exchange = ?)'
                    params.extend([exchange, exchange])
                
                query += ' ORDER BY timestamp DESC LIMIT ?'
                params.append(limit)
                
                cursor.execute(query, params)
                results = cursor.fetchall()
                
                return [
                    {
                        'id': row[0],
                        'symbol': row[1],
                        'buy_exchange': row[2],
                        'sell_exchange': row[3],
                        'buy_price': row[4],
                        'sell_price': row[5],
                        'profit_pct': row[6],
                        'mode': row[7],
                        'timestamp': row[8]
                    }
                    for row in results
                ]
        except Exception as e:
            logger.error(f"[ERR] Opportunities getirme hatası: {e}")
            return []
    
    def save_trade(self, exchange: str, symbol: str, side: str, amount: float, 
                   price: float, profit: float, mode: str):
        """İşlem kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO trade_history 
                    (exchange, symbol, side, amount, price, profit, mode)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                ''', (exchange, symbol, side, amount, price, profit, mode))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] Trade kaydetme hatası: {e}")
    
    def get_trades(self, exchange: str = None, mode: str = None, limit: int = 100) -> List[Dict[str, Any]]:
        """İşlem geçmişini getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                query = 'SELECT * FROM trade_history WHERE 1=1'
                params = []
                
                if exchange:
                    query += ' AND exchange = ?'
                    params.append(exchange)
                
                if mode:
                    query += ' AND mode = ?'
                    params.append(mode)
                
                query += ' ORDER BY timestamp DESC LIMIT ?'
                params.append(limit)
                
                cursor.execute(query, params)
                results = cursor.fetchall()
                
                return [
                    {
                        'id': row[0],
                        'exchange': row[1],
                        'symbol': row[2],
                        'side': row[3],
                        'amount': row[4],
                        'price': row[5],
                        'profit': row[6],
                        'mode': row[7],
                        'timestamp': row[8]
                    }
                    for row in results
                ]
        except Exception as e:
            logger.error(f"[ERR] Trades getirme hatası: {e}")
            return []
    
    def save_daily_profit(self, exchange: str, date: str, profit: float, trades_count: int, mode: str):
        """Günlük kar kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT OR REPLACE INTO daily_profits 
                    (exchange, date, profit, trades_count, mode)
                    VALUES (?, ?, ?, ?, ?)
                ''', (exchange, date, profit, trades_count, mode))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] Daily profit kaydetme hatası: {e}")
    
    def get_daily_profit(self, exchange: str, date: str = None, mode: str = None) -> Dict[str, Any]:
        """Günlük kar getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                if date:
                    cursor.execute('''
                        SELECT profit, trades_count FROM daily_profits 
                        WHERE exchange = ? AND date = ?
                        ORDER BY timestamp DESC LIMIT 1
                    ''', (exchange, date))
                else:
                    # Bugünün tarihi
                    today = datetime.now().strftime('%Y-%m-%d')
                    cursor.execute('''
                        SELECT profit, trades_count FROM daily_profits 
                        WHERE exchange = ? AND date = ?
                        ORDER BY timestamp DESC LIMIT 1
                    ''', (exchange, today))
                
                result = cursor.fetchone()
                if result:
                    return {
                        'profit': result[0],
                        'trades_count': result[1]
                    }
                return {'profit': 0.0, 'trades_count': 0}
        except Exception as e:
            logger.error(f"[ERR] Daily profit getirme hatası: {e}")
            return {'profit': 0.0, 'trades_count': 0}
    
    def save_coin_prices(self, exchange: str, coin_data: Dict[str, Dict[str, Any]]):
        """Coin fiyatlarını kaydet"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                for symbol, data in coin_data.items():
                    cursor.execute('''
                        INSERT INTO coin_prices 
                        (exchange, symbol, price, bid, ask, volume, price_change_pct)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    ''', (
                        exchange, symbol, data.get('price', 0),
                        data.get('bid', 0), data.get('ask', 0),
                        data.get('volume', 0), data.get('price_change_pct', 0)
                    ))
                conn.commit()
        except Exception as e:
            logger.error(f"[ERR] Coin prices kaydetme hatası: {e}")
    
    def get_coin_prices(self, exchange: str) -> Dict[str, Dict[str, Any]]:
        """Coin fiyatlarını getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT symbol, price, bid, ask, volume, price_change_pct, timestamp
                    FROM coin_prices 
                    WHERE exchange = ?
                    ORDER BY timestamp DESC
                ''', (exchange,))
                
                results = cursor.fetchall()
                coin_data = {}
                
                for row in results:
                    symbol = row[0]
                    if symbol not in coin_data:  # En son fiyatı al
                        coin_data[symbol] = {
                            'price': row[1],
                            'bid': row[2],
                            'ask': row[3],
                            'volume': row[4],
                            'price_change_pct': row[5],
                            'timestamp': row[6]
                        }
                
                return coin_data
        except Exception as e:
            logger.error(f"[ERR] Coin prices getirme hatası: {e}")
            return {}
    
    def get_stats(self, mode: str = None) -> Dict[str, Any]:
        """Genel istatistikleri getir"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                stats = {}
                
                # Toplam kar
                query = 'SELECT SUM(profit) FROM trade_history WHERE 1=1'
                params = []
                if mode:
                    query += ' AND mode = ?'
                    params.append(mode)
                
                cursor.execute(query, params)
                stats['total_profit'] = cursor.fetchone()[0] or 0.0
                
                # Toplam işlem
                query = 'SELECT COUNT(*) FROM trade_history WHERE 1=1'
                params = []
                if mode:
                    query += ' AND mode = ?'
                    params.append(mode)
                
                cursor.execute(query, params)
                stats['total_trades'] = cursor.fetchone()[0] or 0
                
                # Aktif fırsatlar
                query = 'SELECT COUNT(*) FROM arbitrage_opportunities WHERE 1=1'
                params = []
                if mode:
                    query += ' AND mode = ?'
                    params.append(mode)
                
                cursor.execute(query, params)
                stats['active_opportunities'] = cursor.fetchone()[0] or 0
                
                return stats
        except Exception as e:
            logger.error(f"[ERR] Stats getirme hatası: {e}")
            return {'total_profit': 0.0, 'total_trades': 0, 'active_opportunities': 0}

# Global database instance
db = DatabaseManager()
