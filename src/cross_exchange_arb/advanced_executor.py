"""
Advanced Cross-Exchange Executor
Simultaneous ve Sequential execution modes
"""
import asyncio
import logging
from typing import Dict, List, Any, Optional, Tuple
from decimal import Decimal
from datetime import datetime

logger = logging.getLogger(__name__)

class AdvancedExecutor:
    """Gelişmiş arbitraj işlem yürütme sistemi"""
    
    def __init__(self, exchanges: Dict[str, Any], balance_manager: Any, 
                 trade_recorder: Any, execution_mode: str = 'simultaneous',
                 fill_threshold: float = 0.95, test_mode: bool = False):
        self.exchanges = exchanges
        self.balance_manager = balance_manager
        self.trade_recorder = trade_recorder
        self.execution_mode = execution_mode
        self.fill_threshold = fill_threshold
        self.test_mode = test_mode
        
        self.active_trades = []
        self.max_concurrent = 2
        
        logger.info(f"[AdvancedExecutor] Initialized - Mode: {execution_mode}, Test: {test_mode}")
    
    async def execute_opportunity(self, opportunity: Dict[str, Any], 
                                  execution_plan: Dict[str, Any]) -> Dict[str, Any]:
        """
        Fırsatı gerçekleştir
        
        Args:
            opportunity: Analyzed opportunity
            execution_plan: Execution plan from advanced_finder
        
        Returns:
            Trade result with filled quantities and prices
        """
        try:
            if len(self.active_trades) >= self.max_concurrent:
                logger.warning("[Execute] Maksimum eşzamanlı işlem sayısına ulaşıldı")
                return {'success': False, 'error': 'Max concurrent trades reached'}
            
            # Balance kontrolü
            balance_ok = await self._check_balances(execution_plan)
            if not balance_ok:
                logger.warning(f"[Execute] Yetersiz bakiye: {opportunity['symbol']}")
                return {'success': False, 'error': 'Insufficient balance'}
            
            # Execution mode'a göre işlem yap
            if self.execution_mode == 'simultaneous':
                result = await self._execute_simultaneous(execution_plan)
            else:
                result = await self._execute_sequential(execution_plan)
            
            # İşlem sonrası bakiye güncelle
            if result['success']:
                await self.balance_manager.update_balances_after_trade(result)
                self.trade_recorder.log_trade(result)
            
            return result
            
        except Exception as e:
            logger.error(f"[Execute] İşlem hatası: {e}")
            return {'success': False, 'error': str(e)}
    
    async def _check_balances(self, execution_plan: Dict[str, Any]) -> bool:
        """
        Bakiye kontrolü
        check_balances(exchangeA, exchangeB)
        """
        try:
            buy_order = execution_plan['buy_order']
            sell_order = execution_plan['sell_order']
            
            # Buy exchange'de yeterli USDT var mı?
            buy_notional = buy_order['notional']
            buy_balance_ok = await self.balance_manager.check_sufficient_balance(
                buy_order['exchange'], 'USDT', buy_notional
            )
            
            # Sell exchange'de yeterli base coin var mı?
            # Test modunda bu kontrolü bypass edebiliriz
            if self.test_mode:
                sell_balance_ok = True
            else:
                base_coin = execution_plan['symbol'].replace('USDT', '')
                sell_balance_ok = await self.balance_manager.check_sufficient_balance(
                    sell_order['exchange'], base_coin, sell_order['quantity']
                )
            
            balance_ok = buy_balance_ok and sell_balance_ok
            
            if not balance_ok:
                logger.warning(f"[CheckBalance] Yetersiz bakiye - Buy: {buy_balance_ok}, Sell: {sell_balance_ok}")
            
            return balance_ok
            
        except Exception as e:
            logger.error(f"[CheckBalance] Hata: {e}")
            return False
    
    async def _execute_simultaneous(self, execution_plan: Dict[str, Any]) -> Dict[str, Any]:
        """
        Simultaneous mode: Her iki işlemi aynı anda başlat
        buy on Exchange A @ ask_A, sell on Exchange B @ bid_B
        """
        try:
            buy_order = execution_plan['buy_order']
            sell_order = execution_plan['sell_order']
            
            logger.info(f"[Simultaneous] {execution_plan['symbol']} işlemi başlatılıyor...")
            logger.info(f"  Buy: {buy_order['exchange']} @ ${buy_order['price']:.2f}")
            logger.info(f"  Sell: {sell_order['exchange']} @ ${sell_order['price']:.2f}")
            
            # Test modunda simüle et
            if self.test_mode:
                # Simulated fill
                await asyncio.sleep(0.1)  # Simulated execution time
                
                # Simulated fill results
                buy_filled_qty = buy_order['quantity'] * 0.98  # %98 fill
                sell_filled_qty = sell_order['quantity'] * 0.97  # %97 fill
                
                buy_filled_price = buy_order['price']
                sell_filled_price = sell_order['price']
                
                # Fill ratio kontrolü
                buy_fill_ratio = buy_filled_qty / buy_order['quantity']
                sell_fill_ratio = sell_filled_qty / sell_order['quantity']
                
                if buy_fill_ratio < self.fill_threshold or sell_fill_ratio < self.fill_threshold:
                    logger.warning(f"[Simultaneous] Incomplete fill - Buy: {buy_fill_ratio:.2%}, Sell: {sell_fill_ratio:.2%}")
                    # Kalan emirleri iptal et (simulated)
                    await self._cancel_remaining_orders(execution_plan)
                
                # Net profit hesapla
                gross_profit = (sell_filled_price * sell_filled_qty) - (buy_filled_price * buy_filled_qty)
                fees = execution_plan.get('expected_net_profit', 0) * 0.2  # Simulated fees
                net_profit = gross_profit - fees
                net_profit_pct = (net_profit / (buy_filled_price * buy_filled_qty)) * 100
                
                result = {
                    'success': True,
                    'symbol': execution_plan['symbol'],
                    'buy_exchange': buy_order['exchange'],
                    'sell_exchange': sell_order['exchange'],
                    'buy_filled_qty': buy_filled_qty,
                    'sell_filled_qty': sell_filled_qty,
                    'buy_filled_price': buy_filled_price,
                    'sell_filled_price': sell_filled_price,
                    'buy_fill_ratio': buy_fill_ratio,
                    'sell_fill_ratio': sell_fill_ratio,
                    'net_profit_usdt': net_profit,
                    'net_profit_pct': net_profit_pct,
                    'fees_usdt': fees,
                    'execution_mode': 'simultaneous',
                    'timestamp': datetime.now().isoformat()
                }
                
                logger.info(f"[Simultaneous] İşlem tamamlandı - Net kar: ${net_profit:.2f} ({net_profit_pct:.3f}%)")
                
                return result
            
            else:
                # Gerçek API çağrıları (production mode)
                logger.info("[Simultaneous] Gerçek işlem modu henüz aktif değil")
                return {'success': False, 'error': 'Production mode not implemented'}
                
        except Exception as e:
            logger.error(f"[Simultaneous] İşlem hatası: {e}")
            return {'success': False, 'error': str(e)}
    
    async def _execute_sequential(self, execution_plan: Dict[str, Any]) -> Dict[str, Any]:
        """
        Sequential mode: Önce al, sonra sat
        İlk emir tamamlandıktan sonra hedge pozisyonu oluştur
        """
        try:
            buy_order = execution_plan['buy_order']
            sell_order = execution_plan['sell_order']
            
            logger.info(f"[Sequential] {execution_plan['symbol']} işlemi başlatılıyor...")
            
            # Test modunda simüle et
            if self.test_mode:
                # 1. Buy order
                await asyncio.sleep(0.05)
                buy_filled_qty = buy_order['quantity'] * 0.98
                buy_filled_price = buy_order['price']
                
                logger.info(f"[Sequential] Buy tamamlandı: {buy_filled_qty:.4f} @ ${buy_filled_price:.2f}")
                
                # 2. Hedge position (opsiyonel)
                # await self._create_hedge_position(...)
                
                # 3. Sell order
                await asyncio.sleep(0.05)
                sell_filled_qty = sell_order['quantity'] * 0.97
                sell_filled_price = sell_order['price']
                
                logger.info(f"[Sequential] Sell tamamlandı: {sell_filled_qty:.4f} @ ${sell_filled_price:.2f}")
                
                # Net profit
                gross_profit = (sell_filled_price * sell_filled_qty) - (buy_filled_price * buy_filled_qty)
                fees = execution_plan.get('expected_net_profit', 0) * 0.2
                net_profit = gross_profit - fees
                net_profit_pct = (net_profit / (buy_filled_price * buy_filled_qty)) * 100
                
                result = {
                    'success': True,
                    'symbol': execution_plan['symbol'],
                    'buy_exchange': buy_order['exchange'],
                    'sell_exchange': sell_order['exchange'],
                    'buy_filled_qty': buy_filled_qty,
                    'sell_filled_qty': sell_filled_qty,
                    'buy_filled_price': buy_filled_price,
                    'sell_filled_price': sell_filled_price,
                    'net_profit_usdt': net_profit,
                    'net_profit_pct': net_profit_pct,
                    'fees_usdt': fees,
                    'execution_mode': 'sequential',
                    'timestamp': datetime.now().isoformat()
                }
                
                logger.info(f"[Sequential] İşlem tamamlandı - Net kar: ${net_profit:.2f} ({net_profit_pct:.3f}%)")
                
                return result
            
            else:
                logger.info("[Sequential] Gerçek işlem modu henüz aktif değil")
                return {'success': False, 'error': 'Production mode not implemented'}
                
        except Exception as e:
            logger.error(f"[Sequential] İşlem hatası: {e}")
            return {'success': False, 'error': str(e)}
    
    async def _cancel_remaining_orders(self, execution_plan: Dict[str, Any]):
        """Kalan emirleri iptal et"""
        try:
            if self.test_mode:
                logger.info("[CancelOrders] Simulated cancel - Kalan emirler iptal edildi")
            else:
                # Gerçek cancel işlemleri
                pass
        except Exception as e:
            logger.error(f"[CancelOrders] İptal hatası: {e}")
    
    async def get_active_trades_count(self) -> int:
        """Aktif işlem sayısı"""
        return len(self.active_trades)

# Global instance (will be initialized with proper parameters)
advanced_executor = None

