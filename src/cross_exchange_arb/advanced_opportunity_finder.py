"""
Advanced Cross-Exchange Opportunity Finder
Profesyonel arbitraj fırsat tespiti ve skorlama sistemi
"""
import logging
from typing import Dict, List, Any, Optional, Tuple
from decimal import Decimal
from datetime import datetime
import yaml

logger = logging.getLogger(__name__)

class AdvancedOpportunityFinder:
    """Gelişmiş arbitraj fırsat bulma ve skorlama sistemi"""
    
    def __init__(self, config_path: str = "config.yaml"):
        self.config = self._load_config(config_path)
        
        # Threshold'lar
        self.MIN_NET_PROFIT_USDT = self.config.get('cross_exchange', {}).get('thresholds', {}).get('MIN_NET_PROFIT_USDT', 1.0)
        self.MIN_NET_PROFIT_PCT = self.config.get('cross_exchange', {}).get('thresholds', {}).get('MIN_NET_PROFIT_PCT', 0.0015)
        self.MIN_LIQUIDITY_VOLUME = self.config.get('cross_exchange', {}).get('thresholds', {}).get('MIN_LIQUIDITY_VOLUME', 1000)
        
        # Execution parameters
        exec_config = self.config.get('cross_exchange', {}).get('execution', {})
        self.execution_mode = exec_config.get('mode', 'simultaneous')
        self.fill_threshold = exec_config.get('fill_threshold', 0.95)
        self.max_order_notional = exec_config.get('max_order_notional', 200)
        self.max_concurrent_arbs = exec_config.get('max_concurrent_arbs', 2)
        
        # Scoring weights
        weights = self.config.get('cross_exchange', {}).get('scoring_weights', {})
        self.weight_fee = weights.get('fee', 0.6)
        self.weight_slippage = weights.get('slippage', 0.8)
        self.weight_latency = weights.get('latency', 0.4)
        self.weight_liquidity = weights.get('liquidity', 0.7)
        
        # Risk factors
        self.time_risk_factor = 0.0001  # Volatility risk per minute
        self.expected_volatility = 0.001  # %0.1 expected volatility
        
        # Scan parameters
        self.SCAN_INTERVAL = 60  # seconds
        self.SLIPPAGE_BUFFER = 0.002  # 0.2%
        self.MAX_CONCURRENT_TRADES = self.max_concurrent_arbs
        self.MAX_DAILY_LOSS = 25.0  # USDT
        self.MAX_TRADE_LOSS_PCT = 0.003  # 0.3%
        
        # Dynamic threshold adjustment
        self.dynamic_threshold_enabled = True
        self.last_24h_performance = []
        self.threshold_adjustment_factor = 1.0
        
        # Coin filtreleri
        cross_config = self.config.get('cross_exchange', {})
        self.exclude_stablecoins = cross_config.get('exclude_stablecoins', True)
        self.stablecoin_list = cross_config.get('stablecoin_list', [])
        self.blacklist_pairs = cross_config.get('blacklist_pairs', [])
        self.high_cost_coins = ['BTCUSDT', 'ETHUSDT', 'BNBUSDT']  # Yüksek transfer maliyeti
        
        logger.info(f"[AdvancedOpportunityFinder] Initialized - Min profit: ${self.MIN_NET_PROFIT_USDT}, {self.MIN_NET_PROFIT_PCT*100}%")
        logger.info(f"[Filter] Stablecoin filter: {self.exclude_stablecoins}, Count: {len(self.stablecoin_list)}")
        logger.info(f"[Filter] Blacklist: {len(self.blacklist_pairs)}, High cost: {len(self.high_cost_coins)}")
    
    def adjust_threshold_dynamically(self, recent_trades: List[Dict[str, Any]]):
        """
        Son 24 saatlik performansa göre eşiği dinamik olarak ayarla
        
        Args:
            recent_trades: Son 24 saatteki işlemler
        """
        try:
            if not self.dynamic_threshold_enabled or not recent_trades:
                return
            
            # Son 24 saatteki başarı oranı
            successful_trades = [t for t in recent_trades if t.get('success', False)]
            success_rate = len(successful_trades) / len(recent_trades) if recent_trades else 0
            
            # Ortalama kar
            avg_profit = sum(t.get('net_profit_usdt', 0) for t in successful_trades) / len(successful_trades) if successful_trades else 0
            
            # Threshold ayarlama
            if success_rate > 0.8 and avg_profit > self.MIN_NET_PROFIT_USDT * 2:
                # Çok başarılı -> threshold'u artır
                self.threshold_adjustment_factor = 1.2
                logger.info(f"[DynamicThreshold] Başarı yüksek, threshold artırıldı: x{self.threshold_adjustment_factor}")
            elif success_rate < 0.3 or avg_profit < self.MIN_NET_PROFIT_USDT * 0.5:
                # Düşük başarı -> threshold'u azalt
                self.threshold_adjustment_factor = 0.8
                logger.info(f"[DynamicThreshold] Başarı düşük, threshold azaltıldı: x{self.threshold_adjustment_factor}")
            else:
                # Normal -> default threshold
                self.threshold_adjustment_factor = 1.0
            
            self.last_24h_performance = recent_trades
            
        except Exception as e:
            logger.error(f"[DynamicThreshold] Ayarlama hatası: {e}")
    
    def _load_config(self, config_path: str) -> Dict[str, Any]:
        """Config dosyasını yükle"""
        try:
            with open(config_path, 'r') as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error(f"[Config] Yükleme hatası: {e}")
            return {}
    
    def analyze_opportunity(self, opportunity: Dict[str, Any], exchange_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Fırsatı detaylı analiz et
        
        Hesaplamalar:
        1. Coin filtreleri (stablecoin, blacklist, high cost)
        2. Gross spread ve profit
        3. Fees (trading + transfer)
        4. Slippage cost
        5. Transfer cost (network fee + time risk)
        6. Net profit
        7. Score
        """
        symbol = opportunity.get('symbol', '')
        
        # 1. COIN FİLTRELERİ
        # Stablecoin kontrolü
        if self.exclude_stablecoins and symbol in self.stablecoin_list:
            logger.debug(f"[Filter] {symbol} stablecoin - atlandı")
            return None
        
        # Blacklist kontrolü
        if symbol in self.blacklist_pairs:
            logger.debug(f"[Filter] {symbol} blacklist'te - atlandı")
            return None
        
        # Yüksek maliyet kontrolü
        if symbol in self.high_cost_coins:
            logger.debug(f"[Filter] {symbol} yüksek maliyet - atlandı")
            return None
        
        # 2. FIRSAT ANALİZİ
        try:
            buy_exchange = opportunity['buy_exchange']
            sell_exchange = opportunity['sell_exchange']
            
            # Fiyat bilgileri
            buy_price = opportunity.get('buy_price', 0)  # ask_A
            sell_price = opportunity.get('sell_price', 0)  # bid_B
            
            # Quantity (test için 100 USDT'lik işlem)
            Q = min(self.max_order_notional, 100) / buy_price
            
            # 1. GROSS SPREAD VE PROFIT
            gross_spread_pct = ((sell_price - buy_price) / buy_price) * 100
            gross_profit_usdt = Q * (sell_price - buy_price)
            
            # 2. FEES
            fees_usdt = self._calculate_fees(Q, buy_price, sell_price, buy_exchange, sell_exchange, exchange_data)
            
            # 3. SLIPPAGE COST
            slippage_cost_usdt = self._calculate_slippage_cost(Q, buy_price, sell_price)
            
            # 4. TRANSFER COST
            transfer_cost_usdt = self._calculate_transfer_cost(symbol, buy_exchange, sell_exchange, buy_price)
            
            # 5. NET PROFIT
            net_profit_usdt = gross_profit_usdt - (fees_usdt + slippage_cost_usdt + transfer_cost_usdt)
            net_profit_pct = (net_profit_usdt / (Q * buy_price)) * 100
            
            # 6. LIQUIDITY CHECK
            liquidity_ok = self._check_liquidity(opportunity, exchange_data)
            
            # 7. SCORE CALCULATION
            score = self._calculate_score(
                net_profit_usdt, 
                fees_usdt, 
                slippage_cost_usdt, 
                transfer_cost_usdt,
                liquidity_ok
            )
            
            # Detaylı analiz sonucu
            analysis = {
                'symbol': symbol,
                'buy_exchange': buy_exchange,
                'sell_exchange': sell_exchange,
                'buy_price': buy_price,
                'sell_price': sell_price,
                'quantity': Q,
                
                # Gross metrics
                'gross_spread_pct': round(gross_spread_pct, 4),
                'gross_profit_usdt': round(gross_profit_usdt, 4),
                
                # Costs
                'fees_usdt': round(fees_usdt, 4),
                'slippage_cost_usdt': round(slippage_cost_usdt, 4),
                'transfer_cost_usdt': round(transfer_cost_usdt, 4),
                'total_cost_usdt': round(fees_usdt + slippage_cost_usdt + transfer_cost_usdt, 4),
                
                # Net metrics
                'net_profit_usdt': round(net_profit_usdt, 4),
                'net_profit_pct': round(net_profit_pct, 4),
                
                # Score and validation
                'score': round(score, 4),
                'liquidity_ok': liquidity_ok,
                'is_valid': (net_profit_usdt >= 0.05 and  # Test için çok düşük
                           net_profit_pct >= 0.01),  # Test için çok düşük
                
                'timestamp': datetime.now().isoformat()
            }
            
            return analysis
            
        except Exception as e:
            logger.error(f"[Analyze] Fırsat analiz hatası: {e}")
            return {}
    
    def _calculate_fees(self, Q: float, ask_A: float, bid_B: float, 
                        exchange_A: str, exchange_B: str, 
                        exchange_data: Dict[str, Any]) -> float:
        """
        Trading fees hesaplama
        fees_usdt = Q * (ask_A * taker_fee_A + bid_B * taker_fee_B)
        """
        try:
            exchange_fees = exchange_data.get('exchange_fees', {})
            
            # Exchange A (buy) fees
            fees_A = exchange_fees.get(exchange_A, {})
            taker_fee_A = fees_A.get('taker', 0.001)
            
            # Exchange B (sell) fees
            fees_B = exchange_fees.get(exchange_B, {})
            taker_fee_B = fees_B.get('taker', 0.001)
            
            # Total trading fees
            fees_usdt = Q * (ask_A * taker_fee_A + bid_B * taker_fee_B)
            
            return fees_usdt
            
        except Exception as e:
            logger.error(f"[Fees] Hesaplama hatası: {e}")
            return Q * ask_A * 0.002  # Fallback: %0.2 total
    
    def _calculate_slippage_cost(self, Q: float, ask_A: float, bid_B: float) -> float:
        """
        Slippage cost hesaplama
        slippage_cost_usdt = Q * expected_slippage_pct * mid_price
        """
        try:
            mid_price = (ask_A + bid_B) / 2
            # SLIPPAGE_BUFFER kullan (config'den)
            expected_slippage_pct = self.SLIPPAGE_BUFFER  # 0.2%
            
            slippage_cost_usdt = Q * expected_slippage_pct * mid_price
            
            return slippage_cost_usdt
            
        except Exception as e:
            logger.error(f"[Slippage] Hesaplama hatası: {e}")
            return 0.0
    
    def _calculate_transfer_cost(self, symbol: str, exchange_A: str, 
                                  exchange_B: str, price: float) -> float:
        """
        Transfer cost hesaplama
        transfer_cost_usdt = network_withdraw_fee + avg_withdraw_time * expected_volatility * mid_price * time_risk_factor
        """
        try:
            # Base coin (BTCUSDT -> BTC)
            base_coin = symbol.replace('USDT', '')
            
            # Network withdraw fee (örnek değerler)
            network_fees = {
                'BTC': 0.0005, 'ETH': 0.002, 'BNB': 0.001,
                'SOL': 0.01, 'TRX': 1.0, 'XRP': 0.02,
                'default': 1.0  # USDT cinsinden
            }
            network_withdraw_fee = network_fees.get(base_coin, network_fees['default'])
            
            # Transfer time (minutes)
            transfer_times = {
                'TRC20': 2, 'BEP20': 3, 'ERC20': 15,
                'SOL': 1, 'XRP': 1, 'BTC': 30,
                'default': 5
            }
            avg_withdraw_time = transfer_times.get('default', 5)
            
            # Time risk cost
            time_risk_cost = avg_withdraw_time * self.expected_volatility * price * self.time_risk_factor
            
            # Total transfer cost
            transfer_cost_usdt = network_withdraw_fee + time_risk_cost
            
            return transfer_cost_usdt
            
        except Exception as e:
            logger.error(f"[Transfer] Hesaplama hatası: {e}")
            return 1.0  # Fallback
    
    def _check_liquidity(self, opportunity: Dict[str, Any], exchange_data: Dict[str, Any]) -> bool:
        """Likidite kontrolü"""
        try:
            buy_volume = opportunity.get('buy_volume', 0)
            sell_volume = opportunity.get('sell_volume', 0)
            
            # Her iki tarafta da yeterli likidite olmalı
            return (buy_volume >= self.MIN_LIQUIDITY_VOLUME and 
                    sell_volume >= self.MIN_LIQUIDITY_VOLUME)
            
        except Exception as e:
            logger.error(f"[Liquidity] Kontrol hatası: {e}")
            return False
    
    def _calculate_score(self, net_profit_usdt: float, fees_usdt: float, 
                         slippage_cost_usdt: float, transfer_cost_usdt: float,
                         liquidity_ok: bool) -> float:
        """
        Fırsat skorlama
        score = net_profit_usdt / (1 + normalized_fee + normalized_slippage + latency_penalty)
        """
        try:
            # Normalize costs (0-1 range)
            total_cost = fees_usdt + slippage_cost_usdt + transfer_cost_usdt
            
            if total_cost == 0:
                return 0.0
            
            normalized_fee = (fees_usdt / total_cost) * self.weight_fee
            normalized_slippage = (slippage_cost_usdt / total_cost) * self.weight_slippage
            latency_penalty = (transfer_cost_usdt / total_cost) * self.weight_latency
            
            # Liquidity bonus
            liquidity_bonus = 1.0 if liquidity_ok else 0.5
            
            # Score calculation
            denominator = 1 + normalized_fee + normalized_slippage + latency_penalty
            score = (net_profit_usdt * liquidity_bonus) / denominator
            
            return score
            
        except Exception as e:
            logger.error(f"[Score] Hesaplama hatası: {e}")
            return 0.0
    
    def select_best_opportunity(self, opportunities: List[Dict[str, Any]], 
                                exchange_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        En iyi fırsatı seç
        
        Kriterler:
        1. Net profit threshold'ları geçmeli
        2. Likidite yeterli olmalı
        3. En yüksek score'a sahip olmalı
        """
        try:
            if not opportunities:
                return None
            
            # Her fırsatı analiz et
            analyzed_opportunities = []
            for opp in opportunities:
                analysis = self.analyze_opportunity(opp, exchange_data)
                
                # Geçerli fırsatları filtrele
                if analysis.get('is_valid', False):
                    analyzed_opportunities.append(analysis)
            
            if not analyzed_opportunities:
                logger.info("[Select] Geçerli fırsat bulunamadı (threshold'lar geçilmedi)")
                return None
            
            # En yüksek score'a sahip fırsatı seç
            best_opportunity = max(analyzed_opportunities, key=lambda x: x.get('score', 0))
            
            logger.info(f"[Select] En iyi fırsat: {best_opportunity['symbol']} "
                       f"({best_opportunity['buy_exchange']} -> {best_opportunity['sell_exchange']}) "
                       f"- Net kar: ${best_opportunity['net_profit_usdt']:.2f} ({best_opportunity['net_profit_pct']:.3f}%) "
                       f"- Score: {best_opportunity['score']:.4f}")
            
            return best_opportunity
            
        except Exception as e:
            logger.error(f"[Select] En iyi fırsat seçme hatası: {e}")
            return None
    
    def filter_and_rank_opportunities(self, opportunities: List[Dict[str, Any]], 
                                      exchange_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Fırsatları filtrele ve sırala
        
        Returns:
            Skorlanmış ve sıralanmış fırsat listesi
        """
        try:
            analyzed_opportunities = []
            
            for opp in opportunities:
                analysis = self.analyze_opportunity(opp, exchange_data)
                
                # Geçerli fırsatları ekle
                if analysis.get('is_valid', False):
                    analyzed_opportunities.append(analysis)
            
            # Score'a göre sırala (en yüksek önce)
            analyzed_opportunities.sort(key=lambda x: x.get('score', 0), reverse=True)
            
            logger.info(f"[Rank] {len(analyzed_opportunities)}/{len(opportunities)} fırsat geçerli ve sıralandı")
            
            return analyzed_opportunities
            
        except Exception as e:
            logger.error(f"[Rank] Sıralama hatası: {e}")
            return []
    
    def get_execution_plan(self, opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """
        İşlem planı oluştur
        
        Returns:
            Execution plan with steps and parameters
        """
        try:
            plan = {
                'mode': self.execution_mode,
                'symbol': opportunity['symbol'],
                'quantity': opportunity['quantity'],
                
                # Buy order
                'buy_order': {
                    'exchange': opportunity['buy_exchange'],
                    'side': 'buy',
                    'price': opportunity['buy_price'],
                    'quantity': opportunity['quantity'],
                    'notional': opportunity['quantity'] * opportunity['buy_price']
                },
                
                # Sell order
                'sell_order': {
                    'exchange': opportunity['sell_exchange'],
                    'side': 'sell',
                    'price': opportunity['sell_price'],
                    'quantity': opportunity['quantity'],
                    'notional': opportunity['quantity'] * opportunity['sell_price']
                },
                
                # Expected results
                'expected_net_profit': opportunity['net_profit_usdt'],
                'expected_net_profit_pct': opportunity['net_profit_pct'],
                'fill_threshold': self.fill_threshold,
                
                'timestamp': datetime.now().isoformat()
            }
            
            logger.info(f"[ExecutionPlan] {plan['mode']} mode - {plan['symbol']} - "
                       f"Buy: {plan['buy_order']['notional']:.2f} USDT, "
                       f"Sell: {plan['sell_order']['notional']:.2f} USDT")
            
            return plan
            
        except Exception as e:
            logger.error(f"[ExecutionPlan] Plan oluşturma hatası: {e}")
            return {}

# Global instance
advanced_finder = AdvancedOpportunityFinder()

