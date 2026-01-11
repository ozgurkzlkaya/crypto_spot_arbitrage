"""
ADAPTIVE ARBITRAGE SYSTEM
7 Gelişmiş Özellik:
1. Dinamik Threshold ve Adaptif Net Kâr
2. Likidite Skoru
3. Network/Blockchain Durumu Kontrolü
4. Rate-Limit ve Backoff Mekanizması
5. Multi-Thread / Async İşlem
6. Logging ve Monitoring
7. Dry-Run ve Simülasyon Modu
"""

import asyncio
import aiohttp
import logging
from typing import Dict, List, Any, Optional
from decimal import Decimal
from datetime import datetime, timedelta
import time
from collections import deque

logger = logging.getLogger(__name__)

class AdaptiveSystem:
    """Adaptif arbitraj sistemi - 7 gelişmiş özellik"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        
        # 1. Dinamik Threshold
        self.base_threshold_usdt = Decimal('1.0')
        self.current_threshold_usdt = self.base_threshold_usdt
        self.volatility_window = deque(maxlen=100)  # Son 100 fiyat
        self.threshold_adjustment_history = []
        
        # 2. Likidite Skoru
        self.min_depth_score = 50  # 0-100 scale
        self.liquidity_weight = 0.3
        
        # 3. Network Durumu
        self.network_status = {
            'TRC20': {'congestion': 0.0, 'last_check': None},
            'BEP20': {'congestion': 0.0, 'last_check': None},
            'ERC20': {'congestion': 0.0, 'last_check': None},
            'SOL': {'congestion': 0.0, 'last_check': None},
            'XRPL': {'congestion': 0.0, 'last_check': None}
        }
        self.network_check_interval = 300  # 5 dakika
        
        # 4. Rate-Limit
        self.rate_limiters = {
            'binance': {'requests': deque(maxlen=100), 'limit': 1200, 'window': 60},
            'kucoin': {'requests': deque(maxlen=100), 'limit': 100, 'window': 10},
            'okx': {'requests': deque(maxlen=100), 'limit': 20, 'window': 2}
        }
        self.backoff_state = {
            'binance': {'backoff': 0, 'last_429': None},
            'kucoin': {'backoff': 0, 'last_429': None},
            'okx': {'backoff': 0, 'last_429': None}
        }
        
        # 5. Async işlem
        self.async_tasks = []
        self.task_semaphore = asyncio.Semaphore(10)  # Max 10 concurrent
        
        # 6. Logging
        self.detailed_log_enabled = True
        self.performance_metrics = {
            'total_scans': 0,
            'opportunities_found': 0,
            'trades_executed': 0,
            'avg_execution_time_ms': 0
        }
        
        # 7. Dry-Run
        self.dry_run_mode = config.get('dry_run', False)
        
        logger.info("[AdaptiveSystem] 7 gelişmiş özellik aktif")
    
    # ========================================================================
    # 1️⃣ DİNAMİK THRESHOLD VE ADAPTİF NET KÂR
    # ========================================================================
    
    async def update_dynamic_threshold(self, recent_prices: List[float], 
                                      recent_trades: List[Dict[str, Any]]):
        """
        Dinamik threshold güncelleme
        
        Volatilite yüksek → Threshold artır
        Volatilite düşük → Threshold azalt
        """
        try:
            if not recent_prices or len(recent_prices) < 10:
                return
            
            # Volatilite hesapla (standard deviation)
            prices = [Decimal(str(p)) for p in recent_prices]
            mean = sum(prices) / len(prices)
            variance = sum((p - mean) ** 2 for p in prices) / len(prices)
            std_dev = variance ** Decimal('0.5')
            volatility_pct = (std_dev / mean) * 100
            
            # Threshold ayarlama
            if volatility_pct > 2.0:  # Yüksek volatilite
                adjustment = Decimal('1.3')
                reason = "Yuksek volatilite"
            elif volatility_pct > 1.0:  # Orta volatilite
                adjustment = Decimal('1.1')
                reason = "Orta volatilite"
            elif volatility_pct < 0.3:  # Düşük volatilite
                adjustment = Decimal('0.8')
                reason = "Dusuk volatilite"
            else:  # Normal
                adjustment = Decimal('1.0')
                reason = "Normal volatilite"
            
            # Yeni threshold
            new_threshold = self.base_threshold_usdt * adjustment
            
            if new_threshold != self.current_threshold_usdt:
                logger.info(f"[DynamicThreshold] {reason} - "
                           f"${float(self.current_threshold_usdt):.2f} -> ${float(new_threshold):.2f} "
                           f"(Volatilite: {float(volatility_pct):.2f}%)")
                
                self.current_threshold_usdt = new_threshold
                self.threshold_adjustment_history.append({
                    'timestamp': datetime.now().isoformat(),
                    'old_threshold': float(self.current_threshold_usdt),
                    'new_threshold': float(new_threshold),
                    'volatility_pct': float(volatility_pct),
                    'reason': reason
                })
            
        except Exception as e:
            logger.error(f"[DynamicThreshold] Hata: {e}")
    
    def get_adaptive_threshold(self) -> float:
        """Güncel adaptif threshold'u getir"""
        return float(self.current_threshold_usdt)
    
    # ========================================================================
    # 2️⃣ LİKİDİTE SKORU
    # ========================================================================
    
    def calculate_liquidity_score(self, opportunity: Dict[str, Any]) -> float:
        """
        Likidite skoru hesapla (0-100)
        
        Faktörler:
        - Bid/Ask size
        - 24h volume
        - Orderbook depth
        """
        try:
            # Bid/Ask size
            bid_size = opportunity.get('bid_size', 0)
            ask_size = opportunity.get('ask_size', 0)
            min_size = min(bid_size * opportunity.get('bid_B', 1), 
                          ask_size * opportunity.get('ask_A', 1))
            
            # 24h volume
            volume_24h = opportunity.get('volume_24h', 0)
            
            # Size score (0-40 points)
            if min_size >= 10000:
                size_score = 40
            elif min_size >= 5000:
                size_score = 30
            elif min_size >= 1000:
                size_score = 20
            else:
                size_score = 10
            
            # Volume score (0-40 points)
            if volume_24h >= 1000000:
                volume_score = 40
            elif volume_24h >= 500000:
                volume_score = 30
            elif volume_24h >= 100000:
                volume_score = 20
            else:
                volume_score = 10
            
            # Depth score (0-20 points) - Simulated
            depth_score = 15  # Default
            
            total_score = size_score + volume_score + depth_score
            
            return total_score
            
        except Exception as e:
            logger.error(f"[LiquidityScore] Hata: {e}")
            return 0.0
    
    def is_liquidity_sufficient(self, liquidity_score: float) -> bool:
        """Likidite yeterli mi?"""
        return liquidity_score >= self.min_depth_score
    
    # ========================================================================
    # 3️⃣ NETWORK/BLOCKCHAIN DURUMU KONTROLÜ
    # ========================================================================
    
    async def check_network_status(self, network: str) -> Dict[str, Any]:
        """
        Network durumu kontrolü
        
        Returns:
            {
                'network': str,
                'congestion': float (0-1),
                'recommended': bool,
                'estimated_time_multiplier': float
            }
        """
        try:
            # Cache check
            if network in self.network_status:
                last_check = self.network_status[network].get('last_check')
                if last_check:
                    elapsed = (datetime.now() - last_check).total_seconds()
                    if elapsed < self.network_check_interval:
                        # Cache'den dön
                        return {
                            'network': network,
                            'congestion': self.network_status[network]['congestion'],
                            'recommended': self.network_status[network]['congestion'] < 0.5,
                            'estimated_time_multiplier': 1.0 + self.network_status[network]['congestion']
                        }
            
            # Yeni check (simulated - gerçek API'lerden çekilecek)
            # Ethereum gas tracker, Solana TPS, etc.
            congestion = 0.2  # Simulated: 20% congestion
            
            # Update cache
            self.network_status[network] = {
                'congestion': congestion,
                'last_check': datetime.now()
            }
            
            return {
                'network': network,
                'congestion': congestion,
                'recommended': congestion < 0.5,
                'estimated_time_multiplier': 1.0 + congestion
            }
            
        except Exception as e:
            logger.error(f"[NetworkStatus] {network} kontrol hatası: {e}")
            return {
                'network': network,
                'congestion': 0.5,
                'recommended': True,
                'estimated_time_multiplier': 1.5
            }
    
    async def get_best_network_for_coin(self, coin: str) -> str:
        """Coin için en iyi network'ü seç"""
        try:
            # Coin'in desteklediği network'ler
            coin_networks = {
                'TRX': ['TRC20'],
                'XLM': ['XLM'],
                'XRP': ['XRPL'],
                'SOL': ['SOL'],
                'USDT': ['TRC20', 'BEP20', 'ERC20'],
                'BTC': ['BTC', 'BEP20'],
                'ETH': ['ETH', 'BEP20']
            }
            
            available_networks = coin_networks.get(coin, ['BEP20'])
            
            # Her network'ü kontrol et
            network_scores = []
            for network in available_networks:
                status = await self.check_network_status(network)
                
                # Score: düşük congestion = yüksek score
                score = 100 - (status['congestion'] * 100)
                
                network_scores.append({
                    'network': network,
                    'score': score,
                    'congestion': status['congestion']
                })
            
            # En iyi network'ü seç
            best = max(network_scores, key=lambda x: x['score'])
            
            logger.info(f"[BestNetwork] {coin} için {best['network']} seçildi (score: {best['score']:.1f})")
            
            return best['network']
            
        except Exception as e:
            logger.error(f"[BestNetwork] Hata: {e}")
            return 'TRC20'  # Default
    
    # ========================================================================
    # 4️⃣ RATE-LIMIT VE BACKOFF MEKANİZMASI
    # ========================================================================
    
    async def check_rate_limit(self, exchange: str) -> bool:
        """
        Rate limit kontrolü
        
        Returns:
            True: İstek yapılabilir
            False: Rate limit aşıldı, bekle
        """
        try:
            limiter = self.rate_limiters.get(exchange)
            if not limiter:
                return True
            
            now = time.time()
            requests = limiter['requests']
            window = limiter['window']
            limit = limiter['limit']
            
            # Eski istekleri temizle
            while requests and now - requests[0] > window:
                requests.popleft()
            
            # Limit kontrolü
            if len(requests) >= limit:
                logger.warning(f"[RateLimit] {exchange} rate limit aşıldı ({len(requests)}/{limit})")
                return False
            
            # İsteği kaydet
            requests.append(now)
            return True
            
        except Exception as e:
            logger.error(f"[RateLimit] Hata: {e}")
            return True  # Hata durumunda izin ver
    
    async def handle_rate_limit_error(self, exchange: str):
        """
        429 hatası durumunda exponential backoff
        """
        try:
            backoff_state = self.backoff_state[exchange]
            
            # Backoff süresini artır
            backoff_state['backoff'] = min(backoff_state['backoff'] + 1, 5)
            backoff_state['last_429'] = datetime.now()
            
            # Exponential backoff
            wait_time = 2 ** backoff_state['backoff']
            
            logger.warning(f"[Backoff] {exchange} - 429 hatası, {wait_time}s bekleniyor")
            
            await asyncio.sleep(wait_time)
            
        except Exception as e:
            logger.error(f"[Backoff] Hata: {e}")
    
    async def api_call_with_retry(self, exchange: str, url: str, 
                                  max_retries: int = 3) -> Optional[Dict]:
        """
        API çağrısı retry ve backoff ile
        """
        for attempt in range(max_retries):
            try:
                # Rate limit check
                if not await self.check_rate_limit(exchange):
                    await asyncio.sleep(1)
                    continue
                
                # API call
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
                    async with session.get(url) as response:
                        if response.status == 200:
                            # Backoff'u sıfırla
                            self.backoff_state[exchange]['backoff'] = 0
                            return await response.json()
                        
                        elif response.status == 429:
                            # Rate limit
                            await self.handle_rate_limit_error(exchange)
                            continue
                        
                        elif response.status >= 500:
                            # Server error
                            logger.warning(f"[API] {exchange} server error {response.status}")
                            await asyncio.sleep(2 ** attempt)
                            continue
                        
                        else:
                            logger.error(f"[API] {exchange} HTTP {response.status}")
                            return None
                            
            except asyncio.TimeoutError:
                logger.warning(f"[API] {exchange} timeout, attempt {attempt + 1}/{max_retries}")
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            
            except Exception as e:
                logger.error(f"[API] {exchange} error: {e}")
                await asyncio.sleep(1)
                continue
        
        return None  # All retries failed
    
    # ========================================================================
    # 5️⃣ MULTI-THREAD / ASYNC İŞLEM
    # ========================================================================
    
    async def parallel_fetch(self, tasks: List[asyncio.Task]) -> List[Any]:
        """
        Paralel veri çekme
        
        Semaphore ile concurrent limit kontrolü
        """
        try:
            async def limited_task(task):
                async with self.task_semaphore:
                    return await task
            
            # Tüm task'ları paralel çalıştır
            results = await asyncio.gather(
                *[limited_task(task) for task in tasks],
                return_exceptions=True
            )
            
            return results
            
        except Exception as e:
            logger.error(f"[ParallelFetch] Hata: {e}")
            return []
    
    async def async_opportunity_scan(self, symbols: List[str], 
                                    fetch_func) -> List[Dict[str, Any]]:
        """
        Async fırsat tarama
        
        Tüm coinleri paralel olarak tara
        """
        try:
            start_time = time.time()
            
            # Her symbol için task oluştur
            tasks = [fetch_func(symbol) for symbol in symbols]
            
            # Paralel çalıştır
            results = await self.parallel_fetch(tasks)
            
            # Başarılı sonuçları filtrele
            valid_results = [r for r in results if r and not isinstance(r, Exception)]
            
            elapsed_ms = (time.time() - start_time) * 1000
            
            logger.info(f"[AsyncScan] {len(valid_results)}/{len(symbols)} coin tarandı ({elapsed_ms:.0f}ms)")
            
            return valid_results
            
        except Exception as e:
            logger.error(f"[AsyncScan] Hata: {e}")
            return []
    
    # ========================================================================
    # 6️⃣ LOGGING VE MONITORING
    # ========================================================================
    
    def log_trade_detailed(self, trade: Dict[str, Any]):
        """
        Detaylı trade logging
        
        Her işlem için:
        - Coin, fiyat, borsa
        - Net kâr, fill oranları
        - Transfer süresi
        - Execution time
        - Network kullanılan
        """
        try:
            if not self.detailed_log_enabled:
                return
            
            log_entry = {
                'timestamp': trade.get('timestamp', datetime.now().isoformat()),
                'symbol': trade['symbol'],
                'buy_exchange': trade['buy_exchange'],
                'sell_exchange': trade['sell_exchange'],
                'buy_price': trade.get('buy_filled_price', 0),
                'sell_price': trade.get('sell_filled_price', 0),
                'quantity': trade.get('buy_filled_qty', 0),
                'net_profit_usdt': trade.get('net_profit_usdt', 0),
                'net_profit_pct': trade.get('net_profit_pct', 0),
                'fees_usdt': trade.get('fees_usdt', 0),
                'fill_ratios': {
                    'buy': trade.get('buy_fill_ratio', 1.0),
                    'sell': trade.get('sell_fill_ratio', 1.0)
                },
                'execution_mode': trade.get('execution_mode', 'unknown'),
                'execution_time_ms': trade.get('execution_time_ms', 0),
                'network_used': trade.get('network_used', 'unknown'),
                'threshold_at_time': float(self.current_threshold_usdt),
                'success': trade.get('success', False)
            }
            
            # Detaylı log
            logger.info(f"[TradeDetail] {log_entry['symbol']} - "
                       f"{log_entry['buy_exchange']} -> {log_entry['sell_exchange']}")
            logger.info(f"  Buy: ${log_entry['buy_price']:.4f} x {log_entry['quantity']:.2f}")
            logger.info(f"  Sell: ${log_entry['sell_price']:.4f} x {log_entry['quantity']:.2f}")
            logger.info(f"  Net Profit: ${log_entry['net_profit_usdt']:.2f} ({log_entry['net_profit_pct']:.3f}%)")
            logger.info(f"  Fees: ${log_entry['fees_usdt']:.2f}")
            logger.info(f"  Fill: Buy {log_entry['fill_ratios']['buy']:.2%}, Sell {log_entry['fill_ratios']['sell']:.2%}")
            logger.info(f"  Execution: {log_entry['execution_time_ms']:.0f}ms")
            logger.info(f"  Network: {log_entry['network_used']}")
            
            # Performance metrics güncelle
            self.performance_metrics['trades_executed'] += 1
            
        except Exception as e:
            logger.error(f"[TradeDetail] Loglama hatası: {e}")
    
    def log_error_detailed(self, error_type: str, details: Dict[str, Any]):
        """Detaylı hata loglama"""
        try:
            logger.error(f"[ErrorDetail] Type: {error_type}")
            for key, value in details.items():
                logger.error(f"  {key}: {value}")
            
        except Exception as e:
            logger.error(f"[ErrorDetail] Loglama hatası: {e}")
    
    def get_performance_metrics(self) -> Dict[str, Any]:
        """Performance metrics getir"""
        return {
            **self.performance_metrics,
            'current_threshold': float(self.current_threshold_usdt),
            'threshold_adjustments': len(self.threshold_adjustment_history),
            'timestamp': datetime.now().isoformat()
        }
    
    # ========================================================================
    # 7️⃣ DRY-RUN VE SİMÜLASYON MODU
    # ========================================================================
    
    def is_dry_run(self) -> bool:
        """Dry-run modu aktif mi?"""
        return self.dry_run_mode
    
    async def dry_run_execute(self, opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """
        Dry-run execution
        
        Gerçek işlem yapmadan simüle et
        """
        try:
            logger.info(f"[DryRun] Simulating trade: {opportunity['symbol']}")
            logger.info(f"  Route: {opportunity['buy_exchange']} -> {opportunity['sell_exchange']}")
            logger.info(f"  Expected profit: ${opportunity['net_profit_usdt']:.2f}")
            
            # Simulated execution
            await asyncio.sleep(0.1)
            
            # Simulated result
            result = {
                'success': True,
                'dry_run': True,
                'symbol': opportunity['symbol'],
                'buy_exchange': opportunity['buy_exchange'],
                'sell_exchange': opportunity['sell_exchange'],
                'expected_profit': opportunity['net_profit_usdt'],
                'note': 'Dry-run mode - No real trade executed'
            }
            
            logger.info(f"[DryRun] Simulation complete - No real trade")
            
            return result
            
        except Exception as e:
            logger.error(f"[DryRun] Simülasyon hatası: {e}")
            return {'success': False, 'dry_run': True, 'error': str(e)}
    
    def enable_dry_run(self):
        """Dry-run modunu aktif et"""
        self.dry_run_mode = True
        logger.info("[DryRun] Dry-run mode ENABLED - No real trades will be executed")
    
    def disable_dry_run(self):
        """Dry-run modunu devre dışı bırak"""
        self.dry_run_mode = False
        logger.info("[DryRun] Dry-run mode DISABLED - Real trades will be executed")

# Global instance
adaptive_system = None

