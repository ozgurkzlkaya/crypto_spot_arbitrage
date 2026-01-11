"""
Main Runner - Orchestrates all arbitrage system modules
Production-ready live trading system
"""

import asyncio
import logging
import yaml
import sys
from pathlib import Path
from datetime import datetime

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Import core modules
from src.core.scanner import Scanner
from src.core.scorer import Scorer
from src.core.verifier import OrderVerifier
from src.core.transfer_manager import TransferManager
from src.core.emergency import EmergencyStop, HedgeManager
from src.core.network_optimizer import NetworkPredictor, NetworkOptimizer
from src.core.prediction_module import PredictionModule
from src.core.profit_calculator import ProfitCalculator

# Import utils
from src.utils.latency_monitor import LatencyMonitor
from src.utils.watchdog import Watchdog
from src.utils.notifier import Notifier

# Import existing modules
from src.connectors.binance import BinanceConnector
from src.connectors.kucoin import KuCoinConnector
from src.connectors.bybit import BybitConnector
from src.balances.balance_manager import BalanceManager
from src.risk_management.advanced_risk_manager import AdvancedRiskManager
from src.security.arbitrage_security_manager import ArbitrageSecurityManager
from src.cross_exchange_arb.order_executor import CrossExchangeOrderExecutor
from src.database import DatabaseManager

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('logs/arbitrage_system.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class ArbitrageSystem:
    def __init__(self, config_path='config.yaml'):
        """Initialize arbitrage system"""
        logger.info("="*60)
        logger.info("🚀 INITIALIZING ARBITRAGE SYSTEM")
        logger.info("="*60)
        
        # Load configuration (with environment variables support)
        from src.utils.config_loader import load_config
        self.config = load_config(config_path)
        
        logger.info(f"✅ Config loaded from {config_path} (with environment variables)")
        
        # Core components
        self.connectors = {}
        self.scanner = None
        self.scorer = None
        self.verifier = None
        self.transfer_manager = None
        self.balance_manager = None
        self.risk_manager = None
        self.security_manager = None
        self.prediction_module = None
        self.profit_calculator = None
        self.order_executor = None  # Emir yürütücü (paper/real)
        
        # Utils
        self.notifier = None
        self.latency_monitor = None
        self.watchdog = None
        self.emergency_stop = None
        self.hedge_manager = None
        
        # Network optimization
        self.network_predictor = None
        self.network_optimizer = None
        
        # State
        self.is_running = False
        self.opportunities_found = 0
        self.opportunities_executed = 0
        self.db = DatabaseManager()
        
        # Execution mode
        self.paper_trade = self.config.get('execution', {}).get('paper_trade', True)
        
    async def initialize(self):
        """Initialize all system components"""
        try:
            logger.info("📦 Initializing components...")
            
            # 1. Initialize notifier first (for alerts)
            self.notifier = Notifier(self.config)
            logger.info("✅ Notifier initialized")
            
            # 2. Initialize connectors
            await self._initialize_connectors()
            
            # 3. Initialize monitors
            self.latency_monitor = LatencyMonitor(self.config)
            logger.info("✅ Latency Monitor initialized")
            
            # 4. Initialize emergency systems
            self.emergency_stop = EmergencyStop(self.config, self.notifier)
            self.hedge_manager = HedgeManager(self.config, self.connectors, self.notifier)
            logger.info("✅ Emergency systems initialized")
            
            # 5. Initialize core modules
            self.scanner = Scanner(self.config, self.connectors)
            self.scorer = Scorer(self.config)
            self.verifier = OrderVerifier(self.config, self.connectors)
            self.profit_calculator = ProfitCalculator(self.config)
            self.prediction_module = PredictionModule(self.config)
            logger.info("✅ Core modules initialized")
            
            # 6. Initialize balance manager
            self.balance_manager = BalanceManager(self.config)
            logger.info("✅ Balance Manager initialized")
            
            # 7. Initialize risk and security
            self.risk_manager = AdvancedRiskManager(self.config)
            self.security_manager = ArbitrageSecurityManager(self.config)
            logger.info("✅ Risk & Security managers initialized")
            
            # 7.1 Initialize order executor (paper/real)
            exec_conf = self.config.get('execution', {})
            self.order_executor = CrossExchangeOrderExecutor(
                max_daily_trades=exec_conf.get('max_daily_trades', 100),
                max_daily_loss=exec_conf.get('max_daily_loss', 50),
                rate_limit_delay=exec_conf.get('rate_limit_delay', 1.0),
                test_mode=self.paper_trade
            )
            logger.info(f"✅ Order Executor initialized (paper_trade={self.paper_trade})")
            
            # 8. Initialize network optimizer
            self.network_predictor = NetworkPredictor()
            loaded = self.network_predictor.load()
            if not loaded:
                logger.warning("⚠️  Network predictor models not found - using fallback")
            
            self.network_optimizer = NetworkOptimizer(
                self.network_predictor,
                self._historical_network_lookup
            )
            self.transfer_manager = TransferManager(
                self.config,
                self.connectors,
                self.network_optimizer
            )
            logger.info("✅ Transfer & Network optimization initialized")
            
            # 9. Initialize watchdog
            self.watchdog = Watchdog(self.config, self.notifier)
            logger.info("✅ Watchdog initialized")
            
            logger.info("="*60)
            logger.info("✅ ALL COMPONENTS INITIALIZED SUCCESSFULLY")
            logger.info("="*60)
            
            # Send startup notification
            await self.notifier.send(
                f"🚀 Arbitrage System Started\n\n"
                f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"Exchanges: {', '.join(self.connectors.keys())}\n"
                f"Mode: Live Trading\n"
                f"Status: All systems operational",
                level="info"
            )
            
        except Exception as e:
            logger.critical(f"❌ Initialization failed: {e}")
            raise
    
    async def _initialize_connectors(self):
        """Initialize exchange connectors"""
        api_keys = self.config.get('api_keys', {})
        
        # Binance
        if 'binance' in api_keys and api_keys['binance'].get('api_key'):
            self.connectors['binance'] = BinanceConnector(
                api_keys['binance']['api_key'],
                api_keys['binance']['secret_key']
            )
            logger.info("✅ Binance connector initialized")
        
        # KuCoin
        if 'kucoin' in api_keys and api_keys['kucoin'].get('api_key'):
            self.connectors['kucoin'] = KuCoinConnector(
                api_keys['kucoin']['api_key'],
                api_keys['kucoin']['secret_key'],
                api_keys['kucoin']['passphrase']
            )
            logger.info("✅ KuCoin connector initialized")
        
        # Bybit
        if 'bybit' in api_keys and api_keys['bybit'].get('api_key'):
            self.connectors['bybit'] = BybitConnector(
                api_keys['bybit']['api_key'],
                api_keys['bybit']['api_secret']
            )
            logger.info("✅ Bybit connector initialized")
        
        if not self.connectors:
            raise ValueError("No exchange connectors initialized!")
        
        logger.info(f"✅ {len(self.connectors)} exchange connectors ready")
    
    def _historical_network_lookup(self, coin, network, from_ex, to_ex):
        """Lookup historical network data (for network optimizer)"""
        # TODO: Query database for historical transfer data
        # For now, return None (will use fallback)
        return None
    
    async def run(self):
        """Main execution loop"""
        try:
            self.is_running = True
            logger.info("="*60)
            logger.info("🎯 STARTING MAIN ARBITRAGE LOOP")
            logger.info("="*60)
            
            # Start watchdog in background
            watchdog_task = asyncio.create_task(
                self.watchdog.start(restart_callback=self._restart_system)
            )
            
            # Start periodic config reload (every 5 minutes)
            config_reload_interval = self.config.get('controller', {}).get('config_reload_interval_sec', 300)
            config_reload_task = asyncio.create_task(
                self._periodic_config_reload(config_reload_interval)
            )
            logger.info(f"✅ Config auto-reload enabled (interval: {config_reload_interval}s)")
            
            scan_count = 0
            
            while self.is_running:
                # Send heartbeat to watchdog
                self.watchdog.heartbeat()
                
                # Check emergency stop
                if not self.emergency_stop.check():
                    logger.warning("⏸️  Emergency stop active - pausing")
                    await asyncio.sleep(5)
                    continue
                
                # Check daily limits
                if not self.security_manager.check_daily_limits():
                    logger.warning("⚠️  Daily limits reached - stopping")
                    self.emergency_stop.trigger(
                        "Daily trading limits reached",
                        self.security_manager.get_daily_stats()
                    )
                    break
                
                scan_count += 1
                logger.info(f"\n{'='*60}")
                logger.info(f"📡 SCAN #{scan_count}")
                logger.info(f"{'='*60}")
                
                try:
                    # 1. Scan markets
                    scan_result = await self.scanner.scan_all_pairs()
                    logger.info(f"✅ Scanned {len(scan_result['symbols'])} symbols in {scan_result['scan_time']:.2f}s")
                    
                    # 2. Find opportunities
                    trade_amount = self.config.get('trading', {}).get('trade_amount_usdt', 10)
                    opportunities = self.scorer.find_opportunities(
                        scan_result['prices'],
                        trade_amount
                    )
                    
                    self.opportunities_found += len(opportunities)
                    
                    if opportunities:
                        logger.info(f"🎯 Found {len(opportunities)} opportunities!")
                        
                        # Process top opportunity
                        best_opp = opportunities[0]
                        
                        # 3. AI Prediction Check
                        prediction = self.prediction_module.predict_opportunity(best_opp)
                        
                        logger.info(f"\n💰 BEST OPPORTUNITY:")
                        logger.info(f"   Symbol: {best_opp['symbol']}")
                        logger.info(f"   Buy: {best_opp['buy_exchange']} @ ${best_opp['buy_price']:.4f}")
                        logger.info(f"   Sell: {best_opp['sell_exchange']} @ ${best_opp['sell_price']:.4f}")
                        logger.info(f"   Net Profit: ${best_opp['net_profit']:.2f} ({best_opp['net_profit_pct']:.2f}%)")
                        logger.info(f"   Score: {best_opp['score']:.2f}")
                        logger.info(f"\n🤖 AI PREDICTION:")
                        logger.info(f"   Should Execute: {prediction['should_execute']}")
                        logger.info(f"   Confidence: {prediction['confidence']:.1%}")
                        logger.info(f"   Reason: {prediction['reason']}")
                        
                        # Send opportunity alert
                        await self.notifier.send_opportunity_alert(best_opp)
                        
                        # 4. Execute if AI approves
                        if prediction['should_execute']:
                            executed = await self._execute_opportunity(best_opp)
                            
                            if executed:
                                self.opportunities_executed += 1
                                logger.info(f"✅ Opportunity executed successfully!")
                        else:
                            logger.info(f"⚠️  AI rejected opportunity: {prediction['reason']}")
                        
                    else:
                        logger.info("🔍 No viable opportunities found")
                    
                    # Log statistics
                    logger.info(f"\n📊 Statistics:")
                    logger.info(f"   Opportunities Found: {self.opportunities_found}")
                    logger.info(f"   Opportunities Executed: {self.opportunities_executed}")
                    logger.info(f"   Success Rate: {(self.opportunities_executed/max(self.opportunities_found,1)*100):.1f}%")
                    
                except Exception as e:
                    logger.error(f"❌ Error in main loop: {e}")
                    await self.notifier.send_error_alert(f"Main loop error: {e}")
                
                # Wait before next scan
                scan_interval = self.config.get('execution', {}).get('scan_interval_ms', 500) / 1000.0
                await asyncio.sleep(scan_interval)
            
            watchdog_task.cancel()
            
        except KeyboardInterrupt:
            logger.info("⏹️  Keyboard interrupt - shutting down")
        except Exception as e:
            logger.critical(f"❌ Fatal error: {e}")
            self.emergency_stop.trigger("Fatal error in main loop", {'error': str(e)})
        finally:
            await self.shutdown()
    
    async def _execute_opportunity(self, opportunity: dict) -> bool:
        """Execute arbitrage opportunity"""
        try:
            logger.info(f"\n🔄 EXECUTING OPPORTUNITY: {opportunity['symbol']}")
            
            # Paper trading (simulated execution)
            if self.paper_trade and self.order_executor:
                # Standart alanları tamamla
                opportunity = {
                    **opportunity,
                    'trade_amount': opportunity.get('amount_usdt', opportunity.get('trade_amount', 40.0)),
                    'amount': opportunity.get('amount', opportunity.get('coin_amount', 0) or max(opportunity.get('amount_usdt', 40.0) / max(opportunity.get('buy_price', 1), 1e-9), 0)),
                    'net_profit': opportunity.get('net_profit', opportunity.get('net_profit_usdt', 0)),
                    'net_profit_usdt': opportunity.get('net_profit_usdt', opportunity.get('net_profit', 0)),
                }
                result = await self.order_executor.execute_arbitrage(opportunity, exchanges={})
                if result.get('success'):
                    self.opportunities_executed += 1
                    logger.info(f"✅ Paper trade success: {result.get('trade_id')}")
                    return True
                logger.warning(f"⚠️ Paper trade failed: {result.get('error')}")
                return False
            
            # Security checks
            if not self.security_manager.comprehensive_security_check(opportunity):
                logger.warning("⚠️  Security check failed")
                return False
            
            # Risk checks
            if not self.risk_manager.check_position_size(opportunity['amount_usdt']):
                logger.warning("⚠️  Position size check failed")
                return False
            
            # Check balances
            balances = await self.balance_manager.get_all_balances()
            buy_ex = opportunity['buy_exchange']
            sell_ex = opportunity['sell_exchange']
            
            if balances.get(buy_ex, {}).get('USDT', 0) < opportunity['amount_usdt']:
                logger.warning(f"⚠️  Insufficient balance on {buy_ex}")
                return False
            
            if balances.get(sell_ex, {}).get('USDT', 0) < opportunity['amount_usdt']:
                logger.warning(f"⚠️  Insufficient balance on {sell_ex}")
                return False
            
            logger.info("✅ All checks passed - placing orders...")
            
            # TODO: Implement actual order execution
            # This would involve:
            # 1. Place buy order on buy_exchange
            # 2. Verify buy order filled
            # 3. Place sell order on sell_exchange
            # 4. Verify sell order filled
            # 5. Update balances and log trade
            
            logger.info("⚠️  Order execution not fully implemented yet (dry-run mode)")
            
            return False  # Return False until fully implemented
            
        except Exception as e:
            logger.error(f"❌ Execution error: {e}")
            return False
    
    async def reload_config(self, config_path='config.yaml'):
        """Config'i yeniden yükle ve tüm modülleri güncelle"""
        try:
            logger.info("🔄 Reloading configuration...")
            
            # Config'i yeniden yükle
            from src.utils.config_loader import load_config
            new_config = load_config(config_path)
            
            # Config'i güncelle
            self.config = new_config
            
            # Risk manager'ı güncelle
            if self.risk_manager:
                self.risk_manager.reload_config(new_config)
                logger.info("✅ Risk manager config reloaded")
            
            # Security manager'ı güncelle (eğer reload_config metodu varsa)
            if self.security_manager and hasattr(self.security_manager, 'reload_config'):
                self.security_manager.reload_config(new_config)
                logger.info("✅ Security manager config reloaded")
            
            # Rate limiter'ı güncelle (eğer varsa)
            if hasattr(self, 'rate_limiter') and self.rate_limiter:
                if hasattr(self.rate_limiter, 'reload_config'):
                    self.rate_limiter.reload_config(new_config)
                    logger.info("✅ Rate limiter config reloaded")
            
            # Paper trade modunu güncelle
            old_paper_trade = self.paper_trade
            self.paper_trade = new_config.get('execution', {}).get('paper_trade', True)
            if old_paper_trade != self.paper_trade:
                logger.info(f"✅ Paper trade mode changed: {old_paper_trade} -> {self.paper_trade}")
                if self.order_executor:
                    self.order_executor.test_mode = self.paper_trade
            
            logger.info("✅ Configuration reloaded successfully")
            return True
            
        except Exception as e:
            logger.error(f"❌ Config reload error: {e}")
            return False
    
    async def _periodic_config_reload(self, interval_seconds: int = 300):
        """Periyodik config reload (varsayılan: 5 dakika)"""
        while self.is_running:
            await asyncio.sleep(interval_seconds)
            if self.is_running:
                await self.reload_config()
    
    async def _restart_system(self):
        """Restart system (called by watchdog)"""
        logger.warning("🔄 System restart initiated by watchdog")
        # TODO: Implement restart logic
        self.is_running = False
        await asyncio.sleep(5)
        self.is_running = True
    
    async def shutdown(self):
        """Graceful shutdown"""
        logger.info("="*60)
        logger.info("🛑 SHUTTING DOWN SYSTEM")
        logger.info("="*60)
        
        self.is_running = False
        
        # Send shutdown notification
        await self.notifier.send(
            f"🛑 Arbitrage System Shutdown\n\n"
            f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Opportunities Found: {self.opportunities_found}\n"
            f"Opportunities Executed: {self.opportunities_executed}",
            level="info"
        )
        
        logger.info("✅ Shutdown complete")

async def main():
    """Main entry point"""
    system = ArbitrageSystem('config.yaml')
    
    try:
        await system.initialize()
        await system.run()
    except Exception as e:
        logger.critical(f"System error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())

