"""
Advanced Trading Executor
- Parallel execution
- Smart routing
- Order splitting
- TWAP/VWAP execution
"""

import asyncio
import logging
from typing import Dict, List, Any, Optional
from datetime import datetime, timedelta
import numpy as np

logger = logging.getLogger(__name__)

class AdvancedExecutor:
    """Gelişmiş işlem yürütücü"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.max_parallel_trades = config.get('execution', {}).get('max_parallel_trades', 3)
        self.order_split_threshold = config.get('execution', {}).get('order_split_threshold', 1000.0)
        self.max_order_chunks = config.get('execution', {}).get('max_order_chunks', 5)
        self.twap_interval_seconds = config.get('execution', {}).get('twap_interval_seconds', 60)
        
        # Active trades tracking
        self.active_trades = {}
        self.trade_queue = asyncio.Queue()
        self.execution_lock = asyncio.Lock()
        
        logger.info("[AdvancedExecutor] Initialized")
        logger.info(f"  Max parallel trades: {self.max_parallel_trades}")
        logger.info(f"  Order split threshold: {self.order_split_threshold} USDT")
    
    async def execute_parallel_opportunities(self, opportunities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Birden fazla fırsatı paralel olarak işle"""
        logger.info(f"[ParallelExec] {len(opportunities)} fırsat paralel işlenecek")
        
        # Fırsatları önceliğe göre sırala
        sorted_opps = sorted(opportunities, key=lambda x: x.get('net_profit_usdt', 0), reverse=True)
        
        # En iyi N fırsatı seç (max_parallel_trades kadar)
        selected_opps = sorted_opps[:self.max_parallel_trades]
        
        # Paralel execution
        tasks = []
        for opp in selected_opps:
            task = asyncio.create_task(self._execute_single_opportunity(opp))
            tasks.append(task)
        
        # Tüm işlemleri bekle
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Sonuçları işle
        successful_trades = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"[ParallelExec] Trade {i+1} failed: {result}")
            else:
                successful_trades.append(result)
        
        logger.info(f"[ParallelExec] {len(successful_trades)}/{len(selected_opps)} işlem başarılı")
        return successful_trades
    
    async def _execute_single_opportunity(self, opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """Tek bir fırsatı işle"""
        symbol = opportunity.get('symbol')
        buy_exchange = opportunity.get('buy_exchange')
        sell_exchange = opportunity.get('sell_exchange')
        trade_amount = opportunity.get('trade_amount', 300.0)
        
        logger.info(f"[SingleExec] {symbol}: {buy_exchange} -> {sell_exchange} ({trade_amount} USDT)")
        
        try:
            # Büyük siparişleri böl
            if trade_amount > self.order_split_threshold:
                result = await self._execute_with_splitting(opportunity)
            else:
                result = await self._execute_atomic(opportunity)
            
            return result
            
        except Exception as e:
            logger.error(f"[SingleExec] Error: {e}")
            raise
    
    async def _execute_atomic(self, opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """Atomik işlem (tek seferde)"""
        symbol = opportunity.get('symbol')
        buy_exchange = opportunity.get('buy_exchange')
        sell_exchange = opportunity.get('sell_exchange')
        trade_amount = opportunity.get('trade_amount', 300.0)
        
        # Simulated execution
        await asyncio.sleep(0.1)  # Simulate network delay
        
        result = {
            'symbol': symbol,
            'buy_exchange': buy_exchange,
            'sell_exchange': sell_exchange,
            'trade_amount': trade_amount,
            'execution_type': 'atomic',
            'status': 'success',
            'timestamp': datetime.now().isoformat()
        }
        
        logger.info(f"[AtomicExec] {symbol} executed successfully")
        return result
    
    async def _execute_with_splitting(self, opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """Sipariş bölme ile işlem"""
        symbol = opportunity.get('symbol')
        trade_amount = opportunity.get('trade_amount', 300.0)
        
        # Siparişi parçalara böl
        num_chunks = min(self.max_order_chunks, int(trade_amount / self.order_split_threshold) + 1)
        chunk_size = trade_amount / num_chunks
        
        logger.info(f"[SplitExec] {symbol}: {trade_amount} USDT -> {num_chunks} chunks ({chunk_size:.2f} USDT each)")
        
        # Her parçayı sırayla işle
        chunks_executed = []
        for i in range(num_chunks):
            chunk_opp = opportunity.copy()
            chunk_opp['trade_amount'] = chunk_size
            chunk_opp['chunk_id'] = i + 1
            chunk_opp['total_chunks'] = num_chunks
            
            chunk_result = await self._execute_atomic(chunk_opp)
            chunks_executed.append(chunk_result)
            
            # Chunks arasında kısa bekleme
            if i < num_chunks - 1:
                await asyncio.sleep(0.5)
        
        result = {
            'symbol': symbol,
            'execution_type': 'split',
            'total_chunks': num_chunks,
            'chunks_executed': len(chunks_executed),
            'status': 'success',
            'timestamp': datetime.now().isoformat()
        }
        
        logger.info(f"[SplitExec] {symbol} completed: {len(chunks_executed)}/{num_chunks} chunks")
        return result
    
    async def execute_twap(self, opportunity: Dict[str, Any], duration_seconds: int) -> Dict[str, Any]:
        """TWAP (Time-Weighted Average Price) execution"""
        symbol = opportunity.get('symbol')
        trade_amount = opportunity.get('trade_amount', 300.0)
        
        # TWAP parametreleri
        num_intervals = max(1, duration_seconds // self.twap_interval_seconds)
        chunk_size = trade_amount / num_intervals
        
        logger.info(f"[TWAP] {symbol}: {trade_amount} USDT over {duration_seconds}s ({num_intervals} intervals)")
        
        chunks_executed = []
        start_time = datetime.now()
        
        for i in range(num_intervals):
            chunk_opp = opportunity.copy()
            chunk_opp['trade_amount'] = chunk_size
            chunk_opp['interval_id'] = i + 1
            chunk_opp['total_intervals'] = num_intervals
            
            chunk_result = await self._execute_atomic(chunk_opp)
            chunks_executed.append(chunk_result)
            
            # Sonraki interval'e kadar bekle
            if i < num_intervals - 1:
                await asyncio.sleep(self.twap_interval_seconds)
        
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        
        result = {
            'symbol': symbol,
            'execution_type': 'twap',
            'total_intervals': num_intervals,
            'intervals_executed': len(chunks_executed),
            'duration_seconds': duration,
            'status': 'success',
            'timestamp': end_time.isoformat()
        }
        
        logger.info(f"[TWAP] {symbol} completed in {duration:.1f}s")
        return result
    
    async def execute_vwap(self, opportunity: Dict[str, Any], orderbook: Dict[str, Any]) -> Dict[str, Any]:
        """VWAP (Volume-Weighted Average Price) execution"""
        symbol = opportunity.get('symbol')
        trade_amount = opportunity.get('trade_amount', 300.0)
        
        # Orderbook'tan volume dağılımını al
        bids = orderbook.get('bids', [])
        asks = orderbook.get('asks', [])
        
        # Volume-weighted chunks hesapla
        total_volume = sum([level[1] for level in bids[:10]])
        
        if total_volume == 0:
            logger.warning(f"[VWAP] {symbol}: No volume data, falling back to atomic execution")
            return await self._execute_atomic(opportunity)
        
        # Her seviyeye göre sipariş dağıt
        chunks = []
        for price, volume in bids[:5]:
            weight = volume / total_volume
            chunk_amount = trade_amount * weight
            if chunk_amount > 10:  # Minimum chunk size
                chunks.append({
                    'price': price,
                    'amount': chunk_amount,
                    'weight': weight
                })
        
        logger.info(f"[VWAP] {symbol}: {len(chunks)} volume-weighted chunks")
        
        # Chunks'ları işle
        chunks_executed = []
        for i, chunk in enumerate(chunks):
            chunk_opp = opportunity.copy()
            chunk_opp['trade_amount'] = chunk['amount']
            chunk_opp['target_price'] = chunk['price']
            chunk_opp['chunk_id'] = i + 1
            
            chunk_result = await self._execute_atomic(chunk_opp)
            chunks_executed.append(chunk_result)
            
            await asyncio.sleep(0.2)
        
        result = {
            'symbol': symbol,
            'execution_type': 'vwap',
            'total_chunks': len(chunks),
            'chunks_executed': len(chunks_executed),
            'status': 'success',
            'timestamp': datetime.now().isoformat()
        }
        
        logger.info(f"[VWAP] {symbol} completed: {len(chunks_executed)} chunks")
        return result
    
    def get_smart_routing_strategy(self, opportunity: Dict[str, Any]) -> str:
        """En uygun execution stratejisini belirle"""
        trade_amount = opportunity.get('trade_amount', 300.0)
        volatility = opportunity.get('volatility', 0.01)
        liquidity = opportunity.get('liquidity', 1000.0)
        
        # Küçük işlemler için atomic
        if trade_amount < self.order_split_threshold:
            return 'atomic'
        
        # Yüksek volatilite için TWAP
        if volatility > 0.05:
            return 'twap'
        
        # Düşük likidite için VWAP
        if liquidity < trade_amount * 2:
            return 'vwap'
        
        # Büyük işlemler için split
        return 'split'
    
    async def execute_with_smart_routing(self, opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """Smart routing ile işlem"""
        strategy = self.get_smart_routing_strategy(opportunity)
        
        logger.info(f"[SmartRouting] Strategy selected: {strategy}")
        
        if strategy == 'atomic':
            return await self._execute_atomic(opportunity)
        elif strategy == 'split':
            return await self._execute_with_splitting(opportunity)
        elif strategy == 'twap':
            return await self.execute_twap(opportunity, duration_seconds=300)
        elif strategy == 'vwap':
            # Mock orderbook for testing
            mock_orderbook = {
                'bids': [[100, 10], [99.5, 15], [99, 20], [98.5, 25], [98, 30]],
                'asks': [[101, 10], [101.5, 15], [102, 20], [102.5, 25], [103, 30]]
            }
            return await self.execute_vwap(opportunity, mock_orderbook)
        else:
            return await self._execute_atomic(opportunity)
    
    def get_execution_stats(self) -> Dict[str, Any]:
        """Execution istatistikleri"""
        return {
            'active_trades': len(self.active_trades),
            'max_parallel_trades': self.max_parallel_trades,
            'order_split_threshold': self.order_split_threshold,
            'max_order_chunks': self.max_order_chunks
        }
