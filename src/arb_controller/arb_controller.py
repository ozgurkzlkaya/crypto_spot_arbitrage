"""
Arbitrage Controller
Ana kontrol sistemi - triangle ve cross-exchange modları arasında geçiş
"""
import asyncio
import logging
import yaml
from decimal import Decimal
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timezone
import json
import sys
import os
from aiohttp import web

# Modül importları
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from connectors.binance import BinanceConnector
from connectors.kucoin import KuCoinConnector
from cross_exchange_arb.opportunity_finder import CrossExchangeOpportunityFinder
from cross_exchange_arb.order_executor import CrossExchangeOrderExecutor
from cross_exchange_arb.risk_manager import CrossExchangeRiskManager
from balances.balance_manager import BalanceManager
from metrics.metrics import start_metrics_server, set_current_mode
from database import DatabaseManager
from cross_exchange_arb.advanced_opportunity_finder import AdvancedOpportunityFinder
from cross_exchange_arb.trade_recorder import TradeRecorder
from cross_exchange_arb.advanced_executor import AdvancedExecutor
from backtest.comprehensive_arbitrage_tester import run_batch_test, get_frontend_metrics
from cross_exchange_arb.simplified_opportunity_finder import SimplifiedOpportunityFinder
from risk_management.advanced_risk_manager import AdvancedRiskManager
from monitoring.prometheus_metrics import metrics
from security.arbitrage_security_manager import ArbitrageSecurityManager

logger = logging.getLogger(__name__)

class ArbitrageController:
    """Ana arbitraj kontrol sistemi"""
    
    def __init__(self, config_path: str = "config.yaml"):
        self.config_path = config_path
        self.config = {}
        self.current_mode = "triangle"  # triangle veya cross
        
        # Exchange connector'ları
        self.exchanges = {}
        
        # Modüller
        self.triangle_module = None  # Mevcut triangle modülü
        self.cross_exchange_module = None
        self.opportunity_finder = None
        self.order_executor = None
        self.risk_manager = None
        self.balance_manager = None
        self.database = DatabaseManager()
        
        # Advanced modüller
        self.advanced_finder = None
        self.trade_recorder = None
        self.advanced_executor = None
        
        # Data fetcher
        self.data_fetcher = None
        
        # Simplified finder (yeni temiz sistem)
        self.simplified_finder = None
        
        # Risk management
        self.risk_manager = None
        
        # Security management
        self.security_manager = None
        
        # Metrics tracking
        self.initial_balance = 100.0  # Total initial balance (50 + 50 = 100 USDT)
        
        # Durum
        self.is_running = False
        self._current_trade_in_progress = False  # İşlem devam ediyor mu?
        
        # Otomatik karar verme
        self.auto_trading_enabled = False
        self.min_profit_threshold = 0.1  # Minimum %0.1 kar
        self.max_risk_per_trade = 100.0  # Maksimum 100 USDT risk per trade
        self.active_tasks = []
        self.http_app = None
        self.http_runner = None
        
        # Komut sistemi
        self.command_handlers = {
            'set_mode': self._handle_set_mode,
            'status': self._handle_status,
            'balance': self._handle_balance,
            'risk': self._handle_risk,
            'enable_auto_trading': self._handle_enable_auto_trading,
            'disable_auto_trading': self._handle_disable_auto_trading,
            'stop': self._handle_stop,
            'start': self._handle_start,
            'help': self._handle_help
        }
        
    async def enable_auto_trading(self, min_profit: float = 0.1, max_risk: float = 100.0):
        """Otomatik trading'i etkinleştir"""
        self.auto_trading_enabled = True
        self.min_profit_threshold = min_profit
        self.max_risk_per_trade = max_risk
        logger.info(f"[Controller] Otomatik trading etkinleştirildi - Min kar: {min_profit}%, Max risk: {max_risk} USDT")
    
    async def disable_auto_trading(self):
        """Otomatik trading'i devre dışı bırak"""
        self.auto_trading_enabled = False
        logger.info("[Controller] Otomatik trading devre dışı bırakıldı")
    
    async def analyze_and_execute_best_opportunity(self):
        """En iyi fırsatı analiz et ve otomatik olarak işlem yap"""
        try:
            if not self.auto_trading_enabled or not self.is_running:
                return
            
            # Fırsatları çek
            opportunities = await self.find_all_opportunities()
            
            if not opportunities:
                return
            
            # En iyi fırsatı seç
            best_opportunity = self.select_best_opportunity(opportunities)
            
            if not best_opportunity:
                return
            
            # Risk kontrolü
            if not await self.risk_manager.check_opportunity_risk(best_opportunity):
                logger.warning(f"[Controller] Risk kontrolü başarısız: {best_opportunity['symbol']}")
                return
            
            # İşlemi gerçekleştir
            await self.execute_opportunity(best_opportunity)
            
        except Exception as e:
            logger.error(f"[Controller] Otomatik işlem hatası: {e}")
    
    def select_best_opportunity(self, opportunities: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """En iyi fırsatı seç"""
        try:
            # Minimum kar threshold'unu geçen fırsatları filtrele
            profitable_opportunities = [
                opp for opp in opportunities 
                if opp.get('net_profit_pct', 0) >= self.min_profit_threshold
            ]
            
            if not profitable_opportunities:
                return None
            
            # En yüksek net kar'a sahip fırsatı seç
            best_opportunity = max(profitable_opportunities, key=lambda x: x.get('net_profit_pct', 0))
            
            # Risk limitini kontrol et
            trade_amount = best_opportunity.get('buy_price', 0) * 100  # 100 USDT'lik işlem varsayımı
            if trade_amount > self.max_risk_per_trade:
                logger.warning(f"[Controller] İşlem tutarı risk limitini aşıyor: {trade_amount} > {self.max_risk_per_trade}")
                return None
            
            logger.info(f"[Controller] En iyi fırsat seçildi: {best_opportunity['symbol']} - {best_opportunity['net_profit_pct']}% kar")
            return best_opportunity
            
        except Exception as e:
            logger.error(f"[Controller] En iyi fırsat seçme hatası: {e}")
            return None
    
    async def execute_opportunity(self, opportunity: Dict[str, Any]):
        """Fırsatı gerçekleştir"""
        try:
            symbol = opportunity['symbol']
            buy_exchange = opportunity['buy_exchange']
            sell_exchange = opportunity['sell_exchange']
            buy_price = opportunity['buy_price']
            sell_price = opportunity['sell_price']
            
            logger.info(f"[Controller] İşlem başlatılıyor: {symbol} - {buy_exchange} -> {sell_exchange}")
            
            # Test modunda gerçek işlem yapma, sadece simüle et
            if self.config.get('test_mode', False):
                await self.simulate_trade(opportunity)
            else:
                # Gerçek işlem (production mode)
                await self.execute_real_trade(opportunity)
                
        except Exception as e:
            logger.error(f"[Controller] İşlem gerçekleştirme hatası: {e}")
    
    async def simulate_trade(self, opportunity: Dict[str, Any]):
        """Test modunda işlemi simüle et"""
        try:
            symbol = opportunity['symbol']
            net_profit = opportunity.get('net_profit', 0)
            
            # Simüle edilmiş işlem sonucu
            logger.info(f"[Controller] Simüle edilmiş işlem: {symbol} - {net_profit} USDT kar")
            
            # Bakiye güncelle (simülasyon)
            await self.balance_manager.update_simulated_balance(
                opportunity['buy_exchange'], 
                'USDT', 
                net_profit
            )
            
        except Exception as e:
            logger.error(f"[Controller] Simülasyon hatası: {e}")
    
    async def execute_real_trade(self, opportunity: Dict[str, Any]):
        """Gerçek işlemi gerçekleştir (production mode)"""
        try:
            # Bu fonksiyon production mode için implement edilecek
            logger.info("[Controller] Gerçek işlem modu henüz aktif değil")
            
        except Exception as e:
            logger.error(f"[Controller] Gerçek işlem hatası: {e}")
    
    async def find_all_opportunities(self) -> List[Dict[str, Any]]:
        """Tüm fırsatları bul"""
        try:
            if self.current_mode == "cross":
                return await self.cross_exchange_module.find_opportunities()
            else:
                return await self.triangle_module.find_opportunities()
        except Exception as e:
            logger.error(f"[Controller] Fırsat bulma hatası: {e}")
            return []
        self.command_handlers = {
            'set_mode': self._handle_set_mode,
            'status': self._handle_status,
            'balance': self._handle_balance,
            'risk': self._handle_risk,
            'enable_auto_trading': self._handle_enable_auto_trading,
            'disable_auto_trading': self._handle_disable_auto_trading,
            'stop': self._handle_stop,
            'start': self._handle_start,
            'help': self._handle_help
        }
        
    async def initialize(self):
        """Sistemi başlat"""
        try:
            # Konfigürasyonu yükle
            await self._load_config()
            # Metrics server
            port = self.config.get('monitoring', {}).get('prometheus_port', 8000)
            start_metrics_server(port)
            
            # Exchange connector'ları başlat
            await self._initialize_exchanges()
            
            # Modülleri başlat
            await self._initialize_modules()
            
            # Mevcut modu yükle
            await self._load_current_mode()
            
            logger.info(f"[START] Arbitrage Controller başlatıldı - Mod: {self.current_mode}")
            try:
                set_current_mode(self.current_mode)
            except Exception:
                pass
            
        except Exception as e:
            logger.error(f"[ERR] Controller başlatma hatası: {e}")
            raise
            
    async def _load_config(self):
        """Konfigürasyonu yükle (environment variables desteği ile)"""
        try:
            from src.utils.config_loader import load_config
            self.config = load_config(self.config_path)
            logger.info("[OK] Konfigürasyon yüklendi (environment variables desteği ile)")
            
        except Exception as e:
            logger.error(f"[ERR] Konfigürasyon yükleme hatası: {e}")
            raise
            
    async def _initialize_exchanges(self):
        """Exchange connector'ları başlat"""
        try:
            logger.info("[CONN] Exchange connector'ları başlatılıyor...")
            
            for exchange_config in self.config.get('exchanges', []):
                if not exchange_config.get('enabled', False):
                    continue
                    
                exchange_name = exchange_config['name']
                api_key = exchange_config.get('api_key', '')
                api_secret = exchange_config.get('api_secret', '')
                
                if exchange_name == 'binance':
                    connector = BinanceConnector(api_key, api_secret)
                elif exchange_name == 'kucoin':
                    connector = KuCoinConnector(api_key, api_secret)
                # OKX kaldırıldı
                else:
                    logger.warning(f"[WARN] Bilinmeyen exchange: {exchange_name}")
                    continue
                    
                # Bağlantıyı kur (WebSocket hatası olursa REST API ile devam et)
                try:
                    await connector.connect()
                except Exception as ws_error:
                    logger.warning(f"[WARN] {exchange_name} WebSocket hatası: {ws_error}")
                    logger.info(f"[INFO] {exchange_name} REST API ile devam ediliyor")
                
                self.exchanges[exchange_name] = connector
                logger.info(f"[OK] {exchange_name} bağlantısı kuruldu")
                
        except Exception as e:
            logger.error(f"[ERR] Exchange başlatma hatası: {e}")
            raise
            
    async def _initialize_modules(self):
        """Modülleri başlat"""
        try:
            logger.info("[MOD] Modüller başlatılıyor...")
            
            # Data fetcher'ı başlat
            from data_fetcher import ExchangeDataFetcher
            logger.info(f"[DEBUG] Controller config keys: {list(self.config.keys()) if self.config else 'BOŞ'}")
            logger.info(f"[DEBUG] API keys in config: {bool(self.config.get('api_keys', {}))}")
            self.data_fetcher = ExchangeDataFetcher(test_mode=False, config=self.config)
            logger.info("[OK] DataFetcher başlatıldı")
            
            # Cross-exchange modülleri
            cross_config = self.config.get('cross_exchange', {})
            self.opportunity_finder = CrossExchangeOpportunityFinder(
                min_profit_after_fees=cross_config.get('min_profit_after_fees', 0.003),
                max_notional=cross_config.get('max_notional', 200),
                preferred_pairs=cross_config.get('preferred_pairs', ['BTCUSDT', 'ETHUSDT', 'BNBUSDT']),
                liquidity_threshold=cross_config.get('liquidity_threshold', 100000),
                test_mode=False,  # Test modunu aktifleştir
                blacklist_pairs=cross_config.get('blacklist_pairs', []),
                min_volume_24h_usdt=cross_config.get('min_volume_24h_usdt'),
                min_volatility_10m=cross_config.get('min_volatility_10m'),
                dynamic_profit=cross_config.get('dynamic_profit'),
                confirm_snapshots=cross_config.get('confirm_snapshots', 1),
                top_opportunities=cross_config.get('top_opportunities', 10),
                dynamic_volume_filter=cross_config.get('dynamic_volume_filter', False),
                min_volume_multiplier=cross_config.get('min_volume_multiplier', 0.25),
                min_orderbook_depth_usdt=cross_config.get('min_orderbook_depth_usdt', 10000),
                max_spread_percent=cross_config.get('max_spread_percent', 0.1)
            )
            
            self.order_executor = CrossExchangeOrderExecutor(
                max_daily_trades=cross_config.get('max_daily_trades', 100),
                max_daily_loss=cross_config.get('max_daily_loss', 50),
                rate_limit_delay=cross_config.get('rate_limit_delay', 1.0),
                test_mode=False  # Test modunu aktifleştir
            )
            
            risk_config = self.config.get('risk', {})
            self.risk_manager = CrossExchangeRiskManager(
                max_open_arbitrages=risk_config.get('max_open_arbitrages', 5),
                max_position_size=risk_config.get('max_position_size', 1000),
                stop_loss_percent=risk_config.get('stop_loss_percent', 0.02),
                max_daily_trades=cross_config.get('max_daily_trades', 100),
                max_daily_loss=cross_config.get('max_daily_loss', 50),
                test_mode=False  # Test modunda risk kontrollerini bypass et
            )
            
            self.balance_manager = BalanceManager(
                rebalance_threshold=0.1,
                min_balance=100,
                max_balance=10000,
                test_mode=False,  # Gerçek API'den balance çek
                test_balance_usdt=50,  # Fallback için
                config=self.config  # Config'i geç
            )
            
            # Balance manager'ı başlat
            assets = ['USDT', 'BTC', 'ETH', 'BNB']
            await self.balance_manager.initialize_balances(self.exchanges, assets)
            
            # Advanced modüller
            self.advanced_finder = AdvancedOpportunityFinder(self.config_path)
            self.trade_recorder = TradeRecorder()
            self.advanced_executor = AdvancedExecutor(
                exchanges=self.exchanges,
                balance_manager=self.balance_manager,
                trade_recorder=self.trade_recorder,
                execution_mode=cross_config.get('execution', {}).get('mode', 'simultaneous'),
                fill_threshold=cross_config.get('execution', {}).get('fill_threshold', 0.95),
                test_mode=False
            )
            
            # Simplified finder (yeni temiz sistem)
            self.simplified_finder = SimplifiedOpportunityFinder(self.config)
            logger.info("[OK] SimplifiedOpportunityFinder başlatıldı")
            
            # Risk manager başlat
            self.risk_manager = AdvancedRiskManager(self.config)
            logger.info("[OK] AdvancedRiskManager başlatıldı")
            
            # Security manager başlat
            self.security_manager = ArbitrageSecurityManager(self.config)
            logger.info("[OK] ArbitrageSecurityManager başlatıldı")
            
            logger.info("[OK] Tüm modüller (advanced + simplified + security dahil) başlatıldı")
            
        except Exception as e:
            logger.error(f"[ERR] Modül başlatma hatası: {e}")
            raise
            
    async def _load_current_mode(self):
        """Mevcut modu yükle"""
        try:
            allowed_modes = self.config.get('allowed_modes', ['triangle', 'cross'])
            self.current_mode = self.config.get('mode', self.config.get('default_mode', 'triangle'))
            if self.current_mode not in allowed_modes:
                logger.warning(f"[WARN] Bilinmeyen mod: {self.current_mode}. 'triangle' kullanılacak")
                self.current_mode = 'triangle'
            
            if self.current_mode == 'triangle':
                await self._load_triangle_module()
            elif self.current_mode == 'cross':
                await self._load_cross_exchange_module()
            else:
                logger.warning(f"[WARN] Bilinmeyen mod: {self.current_mode}")
                self.current_mode = 'triangle'
                await self._load_triangle_module()
                
        except Exception as e:
            logger.error(f"[ERR] Mod yükleme hatası: {e}")
            
    async def _load_triangle_module(self):
        """Triangle modülünü yükle"""
        try:
            # Mevcut triangle modülünü kullan
            # public_api_arbitrage_bot.py'den import et
            sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            
            # Triangle modülü için gerekli ayarları yap
            triangle_config = self.config.get('triangle', {})
            
            logger.info("[TRIANGLE] Triangle modülü yüklendi")
            
        except Exception as e:
            logger.error(f"[ERR] Triangle modül yükleme hatası: {e}")
            
    async def _load_cross_exchange_module(self):
        """Cross-exchange modülünü yükle"""
        try:
            # Cross-exchange modülü zaten yüklendi
            logger.info("[CROSS] Cross-exchange modülü yüklendi")
            
        except Exception as e:
            logger.error(f"[ERR] Cross-exchange modül yükleme hatası: {e}")
            
    async def start(self):
        """Sistemi başlat"""
        try:
            if self.is_running:
                logger.warning("[WARN] Sistem zaten çalışıyor")
                return
                
            self.is_running = True
            
            # Mevcut moda göre görevleri başlat
            if self.current_mode == 'triangle':
                await self._start_triangle_mode()
            elif self.current_mode == 'cross':
                await self._start_cross_exchange_mode()
                
            # Komut dinleyiciyi ve HTTP sunucuyu başlat
            command_task = asyncio.create_task(self._command_listener())
            self.active_tasks.append(command_task)
            http_task = asyncio.create_task(self._start_http_server())
            self.active_tasks.append(http_task)
            
            logger.info(f"[START] Sistem başlatıldı - Mod: {self.current_mode}")
            
        except Exception as e:
            logger.error(f"[ERR] Sistem başlatma hatası: {e}")
            self.is_running = False
            
    async def _start_triangle_mode(self):
        """Triangle modunu başlat"""
        try:
            # Mevcut triangle bot'u çalıştır
            # Bu kısım public_api_arbitrage_bot.py'den çağrılacak
            
            logger.info("[TRIANGLE] Triangle modu başlatıldı")
            set_current_mode('triangle')
            
        except Exception as e:
            logger.error(f"[ERR] Triangle mod başlatma hatası: {e}")
            
    async def _start_cross_exchange_mode(self):
        """Cross-exchange modunu başlat"""
        try:
            # İşlem sırasında transfer riskinden kaçınmak için rebalancer'ı durdur
            if self.balance_manager and self.balance_manager.rebalance_tasks:
                for t in list(self.balance_manager.rebalance_tasks.values()):
                    try:
                        if not t.done():
                            t.cancel()
                    except Exception:
                        pass
            # Cross-exchange arbitraj döngüsünü başlat
            # NOT: _cross_exchange_loop devre dışı - run() fonksiyonunda simplified_finder kullanılıyor
            # cross_task = asyncio.create_task(self._cross_exchange_loop())
            # self.active_tasks.append(cross_task)
            
            logger.info("[CROSS] Cross-exchange modu başlatıldı (simplified_finder kullanılıyor)")
            set_current_mode('cross')
            
        except Exception as e:
            logger.error(f"[ERR] Cross-exchange mod başlatma hatası: {e}")
            
    async def _cross_exchange_loop(self):
        """Cross-exchange arbitraj döngüsü - DEVRE DIŞI"""
        logger.info("[CROSS] _cross_exchange_loop devre dışı bırakıldı - run() fonksiyonu kullanılıyor")
        return
        try:
            while self.is_running:
                try:
                    # Fırsatları bul
                    symbols = self.config.get('cross_exchange', {}).get('preferred_pairs', ['BTCUSDT', 'ETHUSDT'])
                    opportunities = await self.opportunity_finder.find_opportunities(self.exchanges, symbols)
                    
                    if opportunities:
                        # En iyi fırsatı seç
                        best_opportunity = opportunities[0]
                        
                        # Risk kontrolü
                        risk_result = await self.risk_manager.check_opportunity_risk(best_opportunity)
                        
                        # Debug logging for test mode
                        if hasattr(self.risk_manager, 'test_mode') and self.risk_manager.test_mode:
                            logger.info(f"[TEST] Risk manager test mode: {self.risk_manager.test_mode}")
                            logger.info(f"[TEST] Risk result: {risk_result}")
                        
                        if risk_result['approved']:
                            # Arbitraj işlemini yürüt
                            result = await self.order_executor.execute_arbitrage(best_opportunity, self.exchanges)
                            
                            if result['success']:
                                logger.info(f"[OK] Cross-exchange arbitraj başarılı: {result['actual_profit']}")
                            else:
                                logger.warning(f"[WARN] Cross-exchange arbitraj başarısız: {result.get('error')}")
                        else:
                            logger.info(f"[WARN] Risk onayı reddedildi: {risk_result['risk_level']} - Test mode: {getattr(self.risk_manager, 'test_mode', False)}")
                    else:
                        # Test modunda daha detaylı log
                        if hasattr(self.opportunity_finder, 'test_mode') and self.opportunity_finder.test_mode:
                            logger.info("[INFO] Cross-exchange fırsat bulunamadı (test modu aktif)")
                        else:
                            logger.info("[INFO] Cross-exchange fırsat bulunamadı")
                        
                    # Rate limit - use configurable scan interval
                    scan_interval = self.config.get('cross_exchange', {}).get('scan_interval_ms', 400) / 1000.0
                    await asyncio.sleep(scan_interval)
                    
                except Exception as e:
                    logger.error(f"[ERR] Cross-exchange döngü hatası: {e}")
                    await asyncio.sleep(10)
                    
        except Exception as e:
            logger.error(f"[ERR] Cross-exchange döngü başlatma hatası: {e}")
        
        finally:
            # Kill switch kontrolü (her iterasyonda da yapılabilir)
            try:
                if self.risk_manager and self.risk_manager.kill_switch_triggered():
                    logger.warning("[KILL] Kill switch tetiklendi, yeni emirler durduruluyor")
                    await self.stop()
            except Exception:
                pass
            
    async def _command_listener(self):
        """Komut dinleyici"""
        try:
            while self.is_running:
                try:
                    # Basit komut girişi (stdin)
                    command = await self._get_user_input()
                    
                    if command:
                        await self._process_command(command)
                        
                except Exception as e:
                    logger.error(f"[ERR] Komut işleme hatası: {e}")
                    await asyncio.sleep(1)
                    
        except Exception as e:
            logger.error(f"[ERR] Komut dinleyici hatası: {e}")
            
    async def _get_user_input(self):
        """Kullanıcı girişi al (mock)"""
        # stdin'den non-blocking satır oku
        loop = asyncio.get_running_loop()
        try:
            line = await loop.run_in_executor(None, sys.stdin.readline)
            return line
        except Exception:
            await asyncio.sleep(1)
            return None

    async def _start_http_server(self):
        """Basit HTTP komut sunucusu"""
        try:
            async def handle_set_mode(request: web.Request):
                try:
                    data = await request.json()
                except Exception:
                    data = {}
                mode = (data.get('mode') or '').strip()
                await self._handle_set_mode([mode])
                return web.json_response({'ok': True, 'mode': self.current_mode})

            async def handle_status(request: web.Request):
                await self._handle_status([])
                return web.json_response({'ok': True})

            async def handle_start(request: web.Request):
                await self._handle_start([])
                return web.json_response({'ok': True})

            async def handle_stop(request: web.Request):
                await self._handle_stop([])
                return web.json_response({'ok': True})

            self.http_app = web.Application()
            self.http_app.router.add_post('/set_mode', handle_set_mode)
            self.http_app.router.add_get('/status', handle_status)
            self.http_app.router.add_post('/start', handle_start)
            self.http_app.router.add_post('/stop', handle_stop)

            self.http_runner = web.AppRunner(self.http_app)
            await self.http_runner.setup()
            port = self.config.get('controller', {}).get('http_port', 8765)
            site = web.TCPSite(self.http_runner, '0.0.0.0', port)
            await site.start()
            logger.info(f"[OK] HTTP komut sunucusu 0.0.0.0:{port} üzerinde")
        except Exception as e:
            logger.warning(f"[WARN] HTTP komut sunucusu başlatılamadı: {e}")
        
    async def _process_command(self, command: str):
        """Komutu işle"""
        try:
            parts = command.strip().split()
            if not parts:
                return
                
            cmd = parts[0].lower()
            args = parts[1:] if len(parts) > 1 else []
            
            if cmd in self.command_handlers:
                await self.command_handlers[cmd](args)
            else:
                logger.warning(f"[WARN] Bilinmeyen komut: {cmd}")
                
        except Exception as e:
            logger.error(f"[ERR] Komut işleme hatası: {e}")
            
    async def _handle_set_mode(self, args: List[str]):
        """Mod değiştirme komutu"""
        try:
            if not args:
                logger.info(f"[STATUS] Mevcut mod: {self.current_mode}")
                return
                
            new_mode = args[0].lower()
            
            if new_mode not in ['triangle', 'cross']:
                logger.warning("[WARN] Geçersiz mod. Kullanılabilir modlar: triangle, cross")
                return
                
            if new_mode == self.current_mode:
                logger.info(f"[STATUS] Zaten {new_mode} modunda")
                return
                
            # Eski modu durdur
            await self._stop_current_mode()
            
            # Yeni modu yükle
            self.current_mode = new_mode
            await self._load_current_mode()
            
            # Yeni modu başlat
            if self.is_running:
                if new_mode == 'triangle':
                    await self._start_triangle_mode()
                elif new_mode == 'cross':
                    await self._start_cross_exchange_mode()
                    
            logger.info(f"[MODE] Mod değiştirildi: {new_mode}")
            
        except Exception as e:
            logger.error(f"[ERR] Mod değiştirme hatası: {e}")
            
    async def _handle_status(self, args: List[str]):
        """Durum komutu"""
        try:
            status = {
                'mode': self.current_mode,
                'is_running': self.is_running,
                'active_tasks': len(self.active_tasks),
                'exchanges': list(self.exchanges.keys()),
                'timestamp': datetime.now(timezone.utc).isoformat()
            }
            
            if self.current_mode == 'cross':
                status['risk_metrics'] = self.risk_manager.get_risk_metrics()
                status['balance_summary'] = self.balance_manager.get_balance_summary()
                
            logger.info(f"[STATUS] Sistem Durumu: {json.dumps(status, indent=2)}")
            
        except Exception as e:
            logger.error(f"[ERR] Durum alma hatası: {e}")
            
    async def _handle_balance(self, args: List[str]):
        """Bakiye komutu"""
        try:
            balance_summary = self.balance_manager.get_balance_summary()
            logger.info(f"[BALANCE] Bakiye Özeti: {json.dumps(balance_summary, indent=2)}")
            
        except Exception as e:
            logger.error(f"[ERR] Bakiye alma hatası: {e}")
            
    async def _handle_risk(self, args: List[str]):
        """Risk komutu"""
        try:
            risk_metrics = self.risk_manager.get_risk_metrics()
            risk_events = self.risk_manager.get_risk_events(10)
            
            logger.info(f"[RISK] Risk Metrikleri: {json.dumps(risk_metrics, indent=2)}")
            logger.info(f"[RISK] Son Risk Olayları: {json.dumps(risk_events, indent=2)}")
            
        except Exception as e:
            logger.error(f"[ERR] Risk bilgisi alma hatası: {e}")
            
    async def _handle_stop(self, args: List[str]):
        """Durdurma komutu"""
        try:
            await self.stop()
            logger.info("[STOP] Sistem durduruldu")
            
        except Exception as e:
            logger.error(f"[ERR] Durdurma hatası: {e}")
            
    async def _handle_start(self, args: List[str]):
        """Başlatma komutu"""
        try:
            await self.start()
            logger.info("[START] Sistem başlatıldı")
            
        except Exception as e:
            logger.error(f"[ERR] Başlatma hatası: {e}")
            
    async def _handle_help(self, args: List[str]):
        """Yardım komutu"""
        try:
            help_text = """
[HELP] Kullanılabilir Komutlar:
- set_mode <triangle|cross> : Mod değiştir
- status : Sistem durumu
- balance : Bakiye özeti
- risk : Risk metrikleri
- enable_auto_trading [min_profit] [max_risk] : Otomatik trading etkinleştir
- disable_auto_trading : Otomatik trading devre dışı bırak
- start : Sistemi başlat
- stop : Sistemi durdur
- help : Bu yardım metni
            """
            logger.info(help_text)
            
        except Exception as e:
            logger.error(f"[ERR] Yardım hatası: {e}")
    
    async def _handle_enable_auto_trading(self, args: List[str]):
        """Otomatik trading'i etkinleştir"""
        try:
            min_profit = 0.1
            max_risk = 100.0
            
            if len(args) >= 1:
                try:
                    min_profit = float(args[0])
                except ValueError:
                    logger.warning("Geçersiz min_profit değeri, varsayılan kullanılıyor")
            
            if len(args) >= 2:
                try:
                    max_risk = float(args[1])
                except ValueError:
                    logger.warning("Geçersiz max_risk değeri, varsayılan kullanılıyor")
            
            await self.enable_auto_trading(min_profit, max_risk)
            logger.info(f"[AUTO] Otomatik trading etkinleştirildi - Min kar: {min_profit}%, Max risk: {max_risk} USDT")
            
        except Exception as e:
            logger.error(f"[ERR] Otomatik trading etkinleştirme hatası: {e}")
    
    async def _handle_disable_auto_trading(self, args: List[str]):
        """Otomatik trading'i devre dışı bırak"""
        try:
            await self.disable_auto_trading()
            logger.info("[AUTO] Otomatik trading devre dışı bırakıldı")
            
        except Exception as e:
            logger.error(f"[ERR] Otomatik trading devre dışı bırakma hatası: {e}")
    
    async def _handle_set_mode(self, args: List[str]):
        """Mod değiştirme komutu"""
        try:
            if len(args) >= 1:
                mode = args[0]
                if mode in ['triangle', 'cross']:
                    self.current_mode = mode
                    logger.info(f"[SET] Mode değiştirildi: {mode}")
                    return f"Mode {mode} olarak ayarlandı"
                else:
                    return "Geçersiz mode. Kullanılabilir: triangle, cross"
            else:
                return "Mode belirtilmedi"
        except Exception as e:
            logger.error(f"[ERR] Mode değiştirme hatası: {e}")
            return f"Mode değiştirme hatası: {e}"
    
    async def _handle_status(self, args: List[str]):
        """Durum komutu"""
        try:
            status = {
                "mode": self.current_mode,
                "running": self.is_running,
                "auto_trading": self.auto_trading_enabled,
                "exchanges": list(self.exchanges.keys()) if self.exchanges else []
            }
            logger.info(f"[STATUS] {status}")
            return status
        except Exception as e:
            logger.error(f"[ERR] Status hatası: {e}")
            return {"error": str(e)}
    
    async def _handle_balance(self, args: List[str]):
        """Bakiye komutu"""
        try:
            if self.balance_manager:
                balances = await self.balance_manager.get_all_balances()
                logger.info(f"[BALANCE] {balances}")
                return balances
            else:
                return {"error": "Balance manager not initialized"}
        except Exception as e:
            logger.error(f"[ERR] Balance hatası: {e}")
            return {"error": str(e)}
    
    async def _handle_risk(self, args: List[str]):
        """Risk komutu"""
        try:
            if self.risk_manager:
                risk_info = await self.risk_manager.get_risk_status()
                logger.info(f"[RISK] {risk_info}")
                return risk_info
            else:
                return {"error": "Risk manager not initialized"}
        except Exception as e:
            logger.error(f"[ERR] Risk hatası: {e}")
            return {"error": str(e)}
    
    async def _handle_start(self, args: List[str]):
        """Başlat komutu"""
        try:
            await self.start()
            return "Sistem başlatıldı"
        except Exception as e:
            logger.error(f"[ERR] Start hatası: {e}")
            return f"Başlatma hatası: {e}"
    
    async def _handle_stop(self, args: List[str]):
        """Durdur komutu"""
        try:
            await self.stop()
            return "Sistem durduruldu"
        except Exception as e:
            logger.error(f"[ERR] Stop hatası: {e}")
            return f"Durdurma hatası: {e}"
    
    async def _process_command(self, command: str, args: List[str] = None):
        """Komut işleme"""
        try:
            if args is None:
                args = []
            
            if command in self.command_handlers:
                handler = self.command_handlers[command]
                result = await handler(args)
                logger.info(f"[CMD] {command} executed: {result}")
                return result
            else:
                logger.warning(f"[CMD] Unknown command: {command}")
                return f"Bilinmeyen komut: {command}"
                
        except Exception as e:
            logger.error(f"[ERR] Komut işleme hatası: {e}")
            return f"Komut işleme hatası: {e}"
    
    async def _stop_current_mode(self):
        """Mevcut modu durdur"""
        try:
            # Aktif görevleri durdur
            for task in self.active_tasks:
                if not task.done():
                    task.cancel()
                    
            self.active_tasks.clear()
            
        except Exception as e:
            logger.error(f"[ERR] Mod durdurma hatası: {e}")
            
    async def stop(self):
        """Sistemi durdur"""
        try:
            self.is_running = False
            
            # Final raporu göster (simplified finder varsa)
            if self.simplified_finder:
                self.simplified_finder.display_final_report()
            
            # Aktif görevleri durdur
            await self._stop_current_mode()
            
            # Exchange bağlantılarını kapat
            for exchange_name, exchange in self.exchanges.items():
                try:
                    await exchange.disconnect()
                    logger.info(f"[CONN] {exchange_name} bağlantısı kapatıldı")
                except Exception as e:
                    logger.error(f"[ERR] {exchange_name} kapatma hatası: {e}")
                    
            logger.info("[STOP] Sistem durduruldu")
            
        except Exception as e:
            logger.error(f"[ERR] Sistem durdurma hatası: {e}")
            
    async def run(self):
        """Ana çalışma döngüsü"""
        try:
            await self.initialize()
            await self.start()
            
            # Sistem çalışırken bekle ve otomatik trading kontrol et
            while self.is_running:
                try:
                    # Açık emir var mı? Varsa yeni fırsat aramayı durdur ve bekle
                    if await self._has_open_orders():
                        logger.info("[ORDER] Açık emir(ler) tespit edildi – yeni fırsat aranmayacak. 10s bekleniyor...")
                        await asyncio.sleep(10)
                        continue
                    
                    # İşlem devam ediyor mu? Varsa yeni fırsat aramayı durdur
                    if hasattr(self, '_current_trade_in_progress') and self._current_trade_in_progress:
                        logger.info("[TRADE] İşlem devam ediyor – yeni fırsat aranmayacak. 5s bekleniyor...")
                        await asyncio.sleep(5)
                        continue
                    # Debug: current_mode ve simplified_finder kontrolü
                    logger.info(f"[DEBUG RUN LOOP] current_mode = {self.current_mode}, simplified_finder = {self.simplified_finder is not None}")
                    
                    # Simplified finder ile temiz workflow
                    if self.current_mode == 'cross' and self.simplified_finder:
                        # GÜVENLİK KONTROLÜ: Günlük limitler
                        if self.security_manager:
                            daily_limits = self.security_manager.check_daily_limits()
                            if not daily_limits['allowed']:
                                logger.warning(f"[SECURITY] Daily limits exceeded: {daily_limits.get('reason')}")
                                await asyncio.sleep(60)  # 1 dakika bekle
                                continue
                        
                        # Data fetcher'dan veri al
                        if self.data_fetcher:
                            exchange_data = await self.data_fetcher.fetch_all_data()
                        else:
                            logger.error("[ERR] DataFetcher başlatılmamış")
                            continue
                        
                        # Fırsatları bul (temiz workflow)
                        opportunities = self.simplified_finder.find_opportunities(exchange_data.get('exchanges', {}))
                        
                        if opportunities:
                            # GÜVENLİK KONTROLÜ: Kapsamlı güvenlik kontrolü
                            if self.security_manager:
                                security_check = await self.security_manager.comprehensive_security_check(
                                    self.exchanges, opportunities[0]
                                )
                                if not security_check['passed']:
                                    logger.warning(f"[SECURITY] Security check failed: {security_check.get('errors', [])}")
                                    continue
                            
                            # Sadece EN İYİ 1 fırsatı işle (race condition önleme)
                            opp = opportunities[0]
                            logger.info(f"\n  --------------------------------------------------------------------")
                            logger.info(f"  #1: {opp['symbol']}")
                            logger.info(f"      Buy:  {opp['buy_exchange']:12} @ ${opp['buy_price']:.4f}")
                            logger.info(f"      Sell: {opp['sell_exchange']:12} @ ${opp['sell_price']:.4f}")
                            logger.info(f"      Kar:  ${opp['net_profit_usdt']:.2f} ({opp['net_profit_pct']:.2f}%)")
                            logger.info(f"      [AI] [OK] Confidence=60%")
                            logger.info(f"      [NET] Network: {opp.get('best_network', 'POLYGON')} (${opp.get('transfer_fee_usdt', 0):.2f})")

                            # Risk kontrolü
                            risk_result = await self.risk_manager.check_opportunity_risk(opp)
                            if risk_result['approved']:
                                logger.info(f"      [SEC] Security: PASS")
                                logger.info(f"      [EXEC] Islem baslat iliyor...")

                                # İşlem başlatıldı flag'i set et (try/finally ile güvenceye al)
                                self._current_trade_in_progress = True
                                logger.info("[TRADE] İşlem başlatıldı - yeni fırsat aranmayacak")
                                try:
                                    # Gerçek işlemi yürüt
                                    result = await self.order_executor.execute_arbitrage(opp, self.exchanges)

                                    if result['success']:
                                        logger.info(f"      [OK] Islem BASARILI: {result.get('actual_profit', 0)} USDT kar")

                                        # Program durdurma sinyali kontrolü
                                        if result.get('program_should_stop', False):
                                            logger.info("🛑 Program durdurma sinyali alındı - Trade tamamlandı")
                                            self.is_running = False
                                            return  # Ana döngüden çık
                                    else:
                                        logger.info(f"      [FAIL] Islem basarisiz: {result.get('error', 'Unknown')}")
                                finally:
                                    # İşlem bitti - flag'i temizle
                                    self._current_trade_in_progress = False
                                    logger.info("[TRADE] İşlem bitti - yeni fırsat aranabilir")
                            else:
                                logger.info(f"      [RISK] Risk check failed: {risk_result.get('reason', 'Unknown')}")
                    
                    # Otomatik trading aktifse en iyi fırsatı analiz et ve işlem yap
                    elif self.auto_trading_enabled:
                        await self.analyze_and_execute_best_opportunity()
                    
                    await asyncio.sleep(5)  # 5 saniye bekle
                except Exception as e:
                    logger.error(f"[ERR] Ana döngü içi hata: {e}")
                    await asyncio.sleep(1)
                
        except KeyboardInterrupt:
            logger.info("[STOP] Kullanıcı tarafından durduruldu")
        except Exception as e:
            logger.error(f"[ERR] Ana döngü hatası: {e}")
        finally:
            await self.stop()

    async def _has_open_orders(self) -> bool:
        """Tüm borsalarda açık emir var mı kontrol et (varsa True)."""
        try:
            open_orders_found = False
            for name, ex in self.exchanges.items():
                try:
                    if hasattr(ex, 'get_open_orders'):
                        # Sembol parametresi opsiyonel olabilir – iki yolu da dene
                        try:
                            orders = await ex.get_open_orders()
                        except TypeError:
                            orders = await ex.get_open_orders(None)
                        except Exception as api_err:
                            logger.warning(f"[ORDER] {name} API hatası: {api_err}")
                            # API hatası durumunda güvenli tarafta kal - açık emir var gibi davran
                            logger.warning(f"[ORDER] {name} API hatası nedeniyle açık emir var varsayılıyor")
                            return True
                        
                        if orders and len(orders) > 0:
                            logger.info(f"[ORDER] {name} açık emir sayısı: {len(orders)}")
                            open_orders_found = True
                        else:
                            logger.debug(f"[ORDER] {name} açık emir yok")
                    else:
                        logger.debug(f"[ORDER] {name} get_open_orders metodu yok")
                except Exception as inner:
                    logger.warning(f"[ORDER] {name} açık emir kontrolü başarısız: {inner}")
                    # Hata durumunda güvenli tarafta kal
                    logger.warning(f"[ORDER] {name} hata nedeniyle açık emir var varsayılıyor")
                    return True
            
            if open_orders_found:
                logger.info("[ORDER] Açık emir(ler) bulundu - yeni fırsat aranmayacak")
                return True
            else:
                logger.debug("[ORDER] Hiçbir borsada açık emir yok")
                return False
                
        except Exception as e:
            logger.warning(f"[ORDER] Açık emir kontrol hatası: {e}")
            # Genel hata durumunda güvenli tarafta kal
            logger.warning("[ORDER] Genel hata nedeniyle açık emir var varsayılıyor")
            return True
    
    async def cancel_all_open_orders(self) -> Dict[str, Any]:
        """Tüm borsalardaki açık emirleri listele ve iptal et"""
        try:
            results = {}
            for name, ex in self.exchanges.items():
                try:
                    if hasattr(ex, 'get_open_orders') and hasattr(ex, 'cancel_order'):
                        # Açık emirleri getir
                        try:
                            orders = await ex.get_open_orders()
                        except TypeError:
                            orders = await ex.get_open_orders(None)
                        
                        if orders and len(orders) > 0:
                            logger.info(f"[CANCEL] {name} - {len(orders)} açık emir bulundu")
                            cancelled = []
                            for order in orders:
                                order_id = order.get('id') or order.get('orderId') or order.get('order_id')
                                if order_id:
                                    try:
                                        success = await ex.cancel_order(order_id)
                                        if success:
                                            cancelled.append(order_id)
                                            logger.info(f"[CANCEL] {name} - Emir iptal edildi: {order_id}")
                                        else:
                                            logger.warning(f"[CANCEL] {name} - Emir iptal edilemedi: {order_id}")
                                    except Exception as cancel_err:
                                        logger.error(f"[CANCEL] {name} - Emir iptal hatası {order_id}: {cancel_err}")
                            results[name] = {'total': len(orders), 'cancelled': len(cancelled), 'order_ids': cancelled}
                        else:
                            results[name] = {'total': 0, 'cancelled': 0, 'order_ids': []}
                    else:
                        results[name] = {'error': 'get_open_orders veya cancel_order metodu yok'}
                except Exception as e:
                    results[name] = {'error': str(e)}
                    logger.error(f"[CANCEL] {name} - Hata: {e}")
            
            return results
        except Exception as e:
            logger.error(f"[CANCEL] Genel hata: {e}")
            return {'error': str(e)}

# CLI için basit arayüz
async def main():
    """Ana fonksiyon"""
    try:
        controller = ArbitrageController()
        await controller.run()
    except Exception as e:
        logger.error(f"[ERR] Ana fonksiyon hatası: {e}")

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    asyncio.run(main())
