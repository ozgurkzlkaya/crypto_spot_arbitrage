"""
High Spread Validator - Yüksek spread doğrulama ve filtreleme
%10+ spread'leri doğru şekilde analiz eder ve gerçek fırsatları filtreler
"""
import logging
from typing import Dict, List, Optional, Any, Tuple
from decimal import Decimal
from datetime import datetime, timedelta
import statistics

logger = logging.getLogger(__name__)

class HighSpreadValidator:
    """Yüksek spread doğrulama sınıfı"""
    
    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or {}
        
        # Spread eşikleri
        self.high_spread_threshold = 10.0  # %10+
        self.extreme_spread_threshold = 20.0  # %20+ (ignore)
        
        # Likidite gereksinimleri
        self.min_orderbook_depth = 10000.0  # USD
        self.max_slippage_pct = 0.3  # %0.3
        
        # Hacim gereksinimleri
        self.min_1h_volume = 10000.0  # USD
        self.min_24h_volume = 50000.0  # USD
        
        # Fiyat anomali kontrolü
        self.max_price_deviation = 2.0  # 2x ortalama
        
        # Volatilite kontrolü
        self.max_short_term_volatility = 5.0  # %5
        
        # Transfer gereksinimleri
        self.max_transfer_time_minutes = 10  # dakika
        
        # Yüksek spread logları
        self.high_spread_logs = []
        
        logger.info("[HighSpreadValidator] Initialized with:")
        logger.info(f"  High spread threshold: {self.high_spread_threshold}%")
        logger.info(f"  Extreme spread threshold: {self.extreme_spread_threshold}%")
        logger.info(f"  Min orderbook depth: ${self.min_orderbook_depth}")
        logger.info(f"  Min 24h volume: ${self.min_24h_volume}")
        
    def validate_high_spread(self, opportunity: Dict[str, Any], 
                            exchange_data: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Yüksek spread fırsatını doğrula
        
        Returns:
            (is_valid, reason)
        """
        try:
            symbol = opportunity.get('symbol')
            spread_pct = opportunity.get('price_diff_pct', 0)
            buy_exchange = opportunity.get('buy_exchange')
            sell_exchange = opportunity.get('sell_exchange')
            
            # Yüksek spread değil mi?
            if spread_pct < self.high_spread_threshold:
                return True, "Normal spread"
            
            logger.info(f"\n[HIGH SPREAD DETECTED] {symbol}: {spread_pct:.2f}%")
            
            # 1. Extreme spread kontrolü
            if spread_pct > self.extreme_spread_threshold:
                reason = f"Extreme spread (>{self.extreme_spread_threshold}%)"
                self._log_high_spread(opportunity, "REJECTED", reason)
                return False, reason
            
            # 2. Coin ve ağ eşleşmesi kontrolü
            is_valid, reason = self._check_coin_network_match(
                symbol, buy_exchange, sell_exchange, exchange_data
            )
            if not is_valid:
                self._log_high_spread(opportunity, "REJECTED", reason)
                return False, reason
            
            # 3. Likidite ve order book kontrolü
            is_valid, reason = self._check_liquidity_orderbook(
                symbol, buy_exchange, sell_exchange, exchange_data
            )
            if not is_valid:
                self._log_high_spread(opportunity, "REJECTED", reason)
                return False, reason
            
            # 4. Hacim ve slipaj kontrolü
            is_valid, reason = self._check_volume_slippage(
                symbol, buy_exchange, sell_exchange, exchange_data
            )
            if not is_valid:
                self._log_high_spread(opportunity, "REJECTED", reason)
                return False, reason
            
            # 5. Anormal fiyat kontrolü
            is_valid, reason = self._check_price_anomaly(
                symbol, buy_exchange, sell_exchange, exchange_data, spread_pct
            )
            if not is_valid:
                self._log_high_spread(opportunity, "REJECTED", reason)
                return False, reason
            
            # 6. Transfer kontrolü
            is_valid, reason = self._check_transfer_feasibility(opportunity)
            if not is_valid:
                self._log_high_spread(opportunity, "REJECTED", reason)
                return False, reason
            
            # 7. Short-term volatilite kontrolü
            is_valid, reason = self._check_short_term_volatility(
                symbol, exchange_data
            )
            if not is_valid:
                self._log_high_spread(opportunity, "REJECTED", reason)
                return False, reason
            
            # Tüm kontrolleri geçti
            self._log_high_spread(opportunity, "APPROVED", "All checks passed")
            logger.info(f"[HIGH SPREAD APPROVED] {symbol}: {spread_pct:.2f}%")
            return True, "High spread validated"
            
        except Exception as e:
            logger.error(f"[HighSpreadValidator] Validation error: {e}")
            return False, f"Validation error: {e}"
    
    def _check_coin_network_match(self, symbol: str, buy_exchange: str, 
                                   sell_exchange: str, exchange_data: Dict) -> Tuple[bool, str]:
        """Coin ve ağ eşleşmesi kontrolü"""
        try:
            # Exchange verilerini al
            buy_data = exchange_data.get(buy_exchange, {}).get('data', {}).get(symbol, {})
            sell_data = exchange_data.get(sell_exchange, {}).get('data', {}).get(symbol, {})
            
            # Contract address ve token standard kontrolü
            buy_contract = buy_data.get('contract_address', '')
            sell_contract = sell_data.get('contract_address', '')
            buy_standard = buy_data.get('token_standard', '')
            sell_standard = sell_data.get('token_standard', '')
            
            # Eğer contract bilgisi yoksa, symbol kontrolü yeterli
            if not buy_contract or not sell_contract:
                logger.debug(f"[NETWORK] {symbol}: No contract info, assuming same coin")
                return True, "No contract info"
            
            # Contract ve standard eşleşiyor mu?
            if buy_contract != sell_contract or buy_standard != sell_standard:
                reason = f"Network mismatch: {buy_contract}({buy_standard}) vs {sell_contract}({sell_standard})"
                logger.warning(f"[NETWORK] {symbol}: {reason}")
                return False, reason
            
            return True, "Network match OK"
            
        except Exception as e:
            logger.error(f"[NETWORK] Check error for {symbol}: {e}")
            return True, "Network check skipped"  # Default: geç
    
    def _check_liquidity_orderbook(self, symbol: str, buy_exchange: str,
                                   sell_exchange: str, exchange_data: Dict) -> Tuple[bool, str]:
        """Likidite ve order book derinliği kontrolü"""
        try:
            # Exchange verilerini al
            buy_data = exchange_data.get(buy_exchange, {}).get('data', {}).get(symbol, {})
            sell_data = exchange_data.get(sell_exchange, {}).get('data', {}).get(symbol, {})
            
            # Bid/ask volume kontrolü (yaklaşık orderbook derinliği)
            buy_bid_volume = buy_data.get('bidVolume', 0) or buy_data.get('volume', 0)
            sell_ask_volume = sell_data.get('askVolume', 0) or sell_data.get('volume', 0)
            
            buy_price = buy_data.get('price', 0)
            sell_price = sell_data.get('price', 0)
            
            # USD cinsinden hacim tahmini
            buy_liquidity_usd = buy_bid_volume * buy_price if buy_price > 0 else 0
            sell_liquidity_usd = sell_ask_volume * sell_price if sell_price > 0 else 0
            
            min_liquidity = min(buy_liquidity_usd, sell_liquidity_usd)
            
            # Minimum likidite kontrolü
            if min_liquidity > 0 and min_liquidity < self.min_orderbook_depth:
                reason = f"Low liquidity: ${min_liquidity:.2f} < ${self.min_orderbook_depth}"
                logger.warning(f"[LIQUIDITY] {symbol}: {reason}")
                return False, reason
            
            logger.debug(f"[LIQUIDITY] {symbol}: ${min_liquidity:.2f} USD - OK")
            return True, "Liquidity OK"
            
        except Exception as e:
            logger.error(f"[LIQUIDITY] Check error for {symbol}: {e}")
            return True, "Liquidity check skipped"  # Default: geç
    
    def _check_volume_slippage(self, symbol: str, buy_exchange: str,
                               sell_exchange: str, exchange_data: Dict) -> Tuple[bool, str]:
        """Hacim ve slipaj kontrolü"""
        try:
            # Exchange verilerini al
            buy_data = exchange_data.get(buy_exchange, {}).get('data', {}).get(symbol, {})
            sell_data = exchange_data.get(sell_exchange, {}).get('data', {}).get(symbol, {})
            
            # 24h hacim kontrolü
            buy_volume_24h = buy_data.get('volume', 0) * buy_data.get('price', 0)
            sell_volume_24h = sell_data.get('volume', 0) * sell_data.get('price', 0)
            
            min_volume_24h = min(buy_volume_24h, sell_volume_24h) if buy_volume_24h > 0 and sell_volume_24h > 0 else 0
            
            # Minimum hacim kontrolü
            if min_volume_24h > 0 and min_volume_24h < self.min_24h_volume:
                reason = f"Low 24h volume: ${min_volume_24h:.2f} < ${self.min_24h_volume}"
                logger.warning(f"[VOLUME] {symbol}: {reason}")
                return False, reason
            
            logger.debug(f"[VOLUME] {symbol}: 24h ${min_volume_24h:.2f} - OK")
            return True, "Volume OK"
            
        except Exception as e:
            logger.error(f"[VOLUME] Check error for {symbol}: {e}")
            return True, "Volume check skipped"  # Default: geç
    
    def _check_price_anomaly(self, symbol: str, buy_exchange: str, 
                            sell_exchange: str, exchange_data: Dict, 
                            spread_pct: float) -> Tuple[bool, str]:
        """Anormal fiyat kontrolü"""
        try:
            # Tüm borsalardan fiyatları al
            prices = []
            for exchange_name, exchange_info in exchange_data.items():
                coin_data = exchange_info.get('data', {}).get(symbol, {})
                price = coin_data.get('price', 0)
                if price > 0:
                    prices.append(price)
            
            if len(prices) < 2:
                return True, "Not enough prices for comparison"
            
            # Ortalama ve standart sapma
            avg_price = statistics.mean(prices)
            
            # Buy ve sell fiyatlarını kontrol et
            buy_price = exchange_data.get(buy_exchange, {}).get('data', {}).get(symbol, {}).get('price', 0)
            sell_price = exchange_data.get(sell_exchange, {}).get('data', {}).get(symbol, {}).get('price', 0)
            
            # Fiyat sapması kontrolü
            if buy_price > 0 and sell_price > 0:
                buy_deviation = abs(buy_price - avg_price) / avg_price
                sell_deviation = abs(sell_price - avg_price) / avg_price
                
                max_deviation = max(buy_deviation, sell_deviation)
                
                # Anomali var mı?
                if max_deviation > self.max_price_deviation:
                    reason = f"Price anomaly: {max_deviation:.2%} deviation from average"
                    logger.warning(f"[ANOMALY] {symbol}: {reason}")
                    return False, reason
            
            return True, "Price anomaly check OK"
            
        except Exception as e:
            logger.error(f"[ANOMALY] Check error for {symbol}: {e}")
            return True, "Anomaly check skipped"  # Default: geç
    
    def _check_transfer_feasibility(self, opportunity: Dict[str, Any]) -> Tuple[bool, str]:
        """Transfer yapılabilirlik kontrolü"""
        try:
            # Transfer süresi kontrolü
            transfer_time = opportunity.get('estimated_transfer_time', 0)  # saniye
            if transfer_time > self.max_transfer_time_minutes * 60:
                reason = f"Transfer too slow: {transfer_time/60:.1f} min > {self.max_transfer_time_minutes} min"
                logger.warning(f"[TRANSFER] {reason}")
                return False, reason
            
            # Net kar kontrolü
            net_profit = opportunity.get('net_profit_usdt', 0)
            if net_profit <= 0:
                reason = f"Negative net profit after fees: ${net_profit:.2f}"
                logger.warning(f"[TRANSFER] {reason}")
                return False, reason
            
            return True, "Transfer feasibility OK"
            
        except Exception as e:
            logger.error(f"[TRANSFER] Check error: {e}")
            return True, "Transfer check skipped"  # Default: geç
    
    def _check_short_term_volatility(self, symbol: str, 
                                     exchange_data: Dict) -> Tuple[bool, str]:
        """Kısa vadeli volatilite kontrolü"""
        try:
            # Tüm borsalardan fiyat değişimini al
            price_changes = []
            for exchange_name, exchange_info in exchange_data.items():
                coin_data = exchange_info.get('data', {}).get(symbol, {})
                change_pct = coin_data.get('change', 0)  # 24h change
                if change_pct != 0:
                    price_changes.append(abs(change_pct))
            
            if not price_changes:
                return True, "No volatility data"
            
            # Maksimum volatilite kontrolü
            max_volatility = max(price_changes)
            
            # Yüksek volatilite var mı?
            if max_volatility > self.max_short_term_volatility:
                reason = f"High volatility: {max_volatility:.2f}% > {self.max_short_term_volatility}%"
                logger.warning(f"[VOLATILITY] {symbol}: {reason}")
                return False, reason
            
            return True, "Volatility OK"
            
        except Exception as e:
            logger.error(f"[VOLATILITY] Check error for {symbol}: {e}")
            return True, "Volatility check skipped"  # Default: geç
    
    def _log_high_spread(self, opportunity: Dict[str, Any], 
                        status: str, reason: str):
        """Yüksek spread durumunu logla"""
        try:
            log_entry = {
                'timestamp': datetime.now().isoformat(),
                'symbol': opportunity.get('symbol'),
                'spread_pct': opportunity.get('price_diff_pct'),
                'buy_exchange': opportunity.get('buy_exchange'),
                'sell_exchange': opportunity.get('sell_exchange'),
                'buy_price': opportunity.get('buy_price'),
                'sell_price': opportunity.get('sell_price'),
                'net_profit_usdt': opportunity.get('net_profit_usdt'),
                'estimated_transfer_time': opportunity.get('estimated_transfer_time'),
                'best_network': opportunity.get('best_network'),
                'status': status,
                'reason': reason
            }
            
            self.high_spread_logs.append(log_entry)
            
            # Son 100 log'u tut
            if len(self.high_spread_logs) > 100:
                self.high_spread_logs = self.high_spread_logs[-100:]
                
        except Exception as e:
            logger.error(f"[LOG] Logging error: {e}")
    
    def get_high_spread_stats(self) -> Dict[str, Any]:
        """Yüksek spread istatistiklerini döndür"""
        try:
            if not self.high_spread_logs:
                return {
                    'total_high_spreads': 0,
                    'approved': 0,
                    'rejected': 0,
                    'approval_rate': 0.0
                }
            
            total = len(self.high_spread_logs)
            approved = sum(1 for log in self.high_spread_logs if log['status'] == 'APPROVED')
            rejected = sum(1 for log in self.high_spread_logs if log['status'] == 'REJECTED')
            
            return {
                'total_high_spreads': total,
                'approved': approved,
                'rejected': rejected,
                'approval_rate': approved / total * 100 if total > 0 else 0.0,
                'recent_logs': self.high_spread_logs[-10:]  # Son 10 log
            }
            
        except Exception as e:
            logger.error(f"[STATS] Stats error: {e}")
            return {}

