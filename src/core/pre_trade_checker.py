"""
Pre-Trade Checker - İşlem Öncesi Zorunlu Kontroller

Her fırsat için işlem yapmadan önce tüm güvenlik kontrollerini yapar.
Atomic checklist: Tüm kontroller TRUE olmalı, yoksa işlem iptal.
"""

import logging
from typing import Dict, Any, Optional, Tuple
from datetime import datetime

logger = logging.getLogger(__name__)

class PreTradeChecker:
    """
    İşlem öncesi kontrol sınıfı
    
    Her fırsat için işlem yapmadan önce:
    - Fiyat güncelliği kontrolü
    - Orderbook depth kontrolü
    - Net spread kontrolü
    - Rate limit kontrolü
    - Transfer süresi kontrolü
    - Depeg kontrolü (stablecoin)
    - Maintenance kontrolü
    """
    
    def __init__(self, config, connectors, fee_manager, rate_limiter=None):
        """
        PreTradeChecker'ı başlat
        
        Args:
            config: Konfigürasyon dictionary'si
            connectors: Exchange connector'larının dictionary'si
            fee_manager: FeeManager instance
            rate_limiter: RateLimiter instance (opsiyonel)
        """
        self.config = config
        self.connectors = connectors
        self.fee_manager = fee_manager
        self.rate_limiter = rate_limiter
        
        # Kontrol eşikleri
        self.max_price_change_pct = config.get('trading', {}).get('max_price_change_pct', 0.05)  # %0.05
        self.min_orderbook_depth_usdt = config.get('trading', {}).get('min_orderbook_depth_usdt', 100_000)  # 100K USD
        self.max_slippage_pct = config.get('risk', {}).get('max_slippage_pct', 0.10)  # %0.10
        
        # Exchange-specific spread eşikleri
        self.spread_thresholds = {
            ('binance', 'kucoin'): 0.50,   # %0.50
            ('kucoin', 'binance'): 0.50,
            ('binance', 'bybit'): 0.60,    # %0.60
            ('bybit', 'binance'): 0.60,
            ('kucoin', 'bybit'): 0.70,     # %0.70
            ('bybit', 'kucoin'): 0.70,
            ('binance', 'binance'): 0.20,  # Triangular (aynı exchange)
            ('kucoin', 'kucoin'): 0.20,
            ('bybit', 'bybit'): 0.20
        }
        
        # Son fiyat cache'i (fiyat değişim kontrolü için)
        self.price_cache: Dict[Tuple[str, str], Dict] = {}
    
    async def check_all(self, opportunity: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        """
        Tüm kontrolleri çalıştır (atomic checklist)
        
        Args:
            opportunity: Fırsat dictionary'si (symbol, buy_exchange, sell_exchange, buy_price, sell_price, amount_usdt, vb.)
        
        Returns:
            Tuple[bool, Dict]: (Tüm kontroller geçti mi?, Detaylı sonuçlar)
        """
        symbol = opportunity.get('symbol')
        buy_exchange = opportunity.get('buy_exchange')
        sell_exchange = opportunity.get('sell_exchange')
        buy_price = opportunity.get('buy_price')
        sell_price = opportunity.get('sell_price')
        amount_usdt = opportunity.get('amount_usdt', 100.0)
        
        results = {
            'all_passed': False,
            'checks': {}
        }
        
        # 1. Fiyat güncelliği kontrolü
        price_ok, price_details = await self.check_price_freshness(
            symbol, buy_exchange, sell_exchange, buy_price, sell_price
        )
        results['checks']['price_freshness'] = {'passed': price_ok, 'details': price_details}
        
        # 2. Orderbook depth kontrolü
        depth_ok, depth_details = await self.check_orderbook_depth(
            symbol, buy_exchange, sell_exchange, amount_usdt
        )
        results['checks']['orderbook_depth'] = {'passed': depth_ok, 'details': depth_details}
        
        # 3. Net spread kontrolü
        spread_ok, spread_details = await self.check_net_spread(
            symbol, buy_exchange, sell_exchange, buy_price, sell_price, amount_usdt
        )
        results['checks']['net_spread'] = {'passed': spread_ok, 'details': spread_details}
        
        # 4. Rate limit kontrolü
        rate_limit_ok, rate_limit_details = self.check_rate_limit(buy_exchange, sell_exchange)
        results['checks']['rate_limit'] = {'passed': rate_limit_ok, 'details': rate_limit_details}
        
        # 5. Transfer süresi kontrolü (transfer gerekiyorsa)
        transfer_ok, transfer_details = await self.check_transfer_time(
            buy_exchange, sell_exchange, opportunity.get('transfer_time_sec', 0)
        )
        results['checks']['transfer_time'] = {'passed': transfer_ok, 'details': transfer_details}
        
        # 6. Stablecoin depeg kontrolü
        depeg_ok, depeg_details = self.check_stablecoin_depeg(symbol)
        results['checks']['stablecoin_depeg'] = {'passed': depeg_ok, 'details': depeg_details}
        
        # 7. Maintenance kontrolü
        maintenance_ok, maintenance_details = await self.check_maintenance(buy_exchange, sell_exchange)
        results['checks']['maintenance'] = {'passed': maintenance_ok, 'details': maintenance_details}
        
        # Tüm kontroller geçti mi?
        all_passed = (
            price_ok and depth_ok and spread_ok and rate_limit_ok and
            transfer_ok and depeg_ok and maintenance_ok
        )
        
        results['all_passed'] = all_passed
        
        if not all_passed:
            failed_checks = [name for name, check in results['checks'].items() if not check['passed']]
            logger.debug(f"[PreTradeChecker] İşlem reddedildi ({symbol}): {', '.join(failed_checks)}")
        
        return all_passed, results
    
    async def check_price_freshness(
        self, symbol: str, buy_exchange: str, sell_exchange: str,
        original_buy_price: float, original_sell_price: float
    ) -> Tuple[bool, Dict]:
        """
        Fiyat güncelliği kontrolü
        
        Son fiyat değişimi %0.05'ten az olmalı
        """
        try:
            buy_connector = self.connectors.get(buy_exchange)
            sell_connector = self.connectors.get(sell_exchange)
            
            if not buy_connector or not sell_connector:
                return False, {'error': 'Connector bulunamadı'}
            
            # Güncel fiyatları çek
            buy_ticker = await buy_connector.get_ticker(symbol)
            sell_ticker = await sell_connector.get_ticker(symbol)
            
            if not buy_ticker or not sell_ticker:
                return False, {'error': 'Ticker alınamadı'}
            
            # Hata kontrolü
            if isinstance(buy_ticker, dict) and buy_ticker.get('error'):
                return False, {'error': f'Buy ticker error: {buy_ticker.get("error")}'}
            if isinstance(sell_ticker, dict) and sell_ticker.get('error'):
                return False, {'error': f'Sell ticker error: {sell_ticker.get("error")}'}
            
            # Fiyatları çıkar
            current_buy_price = float(buy_ticker.get('ask', buy_ticker.get('askPrice', 0)))
            current_sell_price = float(sell_ticker.get('bid', sell_ticker.get('bidPrice', 0)))
            
            if current_buy_price == 0 or current_sell_price == 0:
                return False, {'error': 'Geçersiz fiyat'}
            
            # Fiyat değişim yüzdelerini hesapla
            buy_change_pct = abs((current_buy_price - original_buy_price) / original_buy_price * 100)
            sell_change_pct = abs((current_sell_price - original_sell_price) / original_sell_price * 100)
            
            max_change = max(buy_change_pct, sell_change_pct)
            
            passed = max_change < self.max_price_change_pct
            
            return passed, {
                'original_buy': original_buy_price,
                'current_buy': current_buy_price,
                'original_sell': original_sell_price,
                'current_sell': current_sell_price,
                'buy_change_pct': buy_change_pct,
                'sell_change_pct': sell_change_pct,
                'max_change_pct': max_change,
                'threshold': self.max_price_change_pct
            }
            
        except Exception as e:
            logger.error(f"[PreTradeChecker] Price freshness check hatası: {e}")
            return False, {'error': str(e)}
    
    async def check_orderbook_depth(
        self, symbol: str, buy_exchange: str, sell_exchange: str, amount_usdt: float
    ) -> Tuple[bool, Dict]:
        """
        Orderbook depth kontrolü
        
        İlk 5 kademenin toplamı >= 100K USD olmalı
        """
        try:
            buy_connector = self.connectors.get(buy_exchange)
            sell_connector = self.connectors.get(sell_exchange)
            
            if not buy_connector or not sell_connector:
                return False, {'error': 'Connector bulunamadı'}
            
            # Orderbook çek (ilk 20 kademe)
            buy_orderbook = await buy_connector.get_order_book(symbol, limit=20)
            sell_orderbook = await sell_connector.get_order_book(symbol, limit=20)
            
            if not buy_orderbook or not sell_orderbook:
                return False, {'error': 'Orderbook alınamadı'}
            
            # Depth hesapla (ask tarafı alış için, bid tarafı satış için)
            buy_depth = self._calculate_depth(buy_orderbook.get('asks', []), amount_usdt)
            sell_depth = self._calculate_depth(sell_orderbook.get('bids', []), amount_usdt)
            
            min_depth = min(buy_depth, sell_depth)
            
            passed = min_depth >= self.min_orderbook_depth_usdt
            
            return passed, {
                'buy_depth_usdt': buy_depth,
                'sell_depth_usdt': sell_depth,
                'min_depth_usdt': min_depth,
                'threshold': self.min_orderbook_depth_usdt,
                'required_amount_usdt': amount_usdt
            }
            
        except Exception as e:
            logger.error(f"[PreTradeChecker] Orderbook depth check hatası: {e}")
            return False, {'error': str(e)}
    
    def _calculate_depth(self, orders: list, amount_usdt: float) -> float:
        """
        Orderbook'dan depth hesapla (ilk 5 kademe, USD cinsinden)
        """
        if not orders:
            return 0.0
        
        depth_usdt = 0.0
        remaining = amount_usdt
        
        # İlk 5 kademe
        for i, order in enumerate(orders[:5]):
            if remaining <= 0:
                break
            
            if isinstance(order, list) and len(order) >= 2:
                price = float(order[0])
                quantity = float(order[1])
                value_usdt = price * quantity
                
                depth_usdt += value_usdt
                remaining -= value_usdt
            elif isinstance(order, dict):
                price = float(order.get('price', order.get('price', 0)))
                quantity = float(order.get('quantity', order.get('qty', 0)))
                value_usdt = price * quantity
                
                depth_usdt += value_usdt
                remaining -= value_usdt
        
        return depth_usdt
    
    async def check_net_spread(
        self, symbol: str, buy_exchange: str, sell_exchange: str,
        buy_price: float, sell_price: float, amount_usdt: float
    ) -> Tuple[bool, Dict]:
        """
        Net spread kontrolü (exchange-specific eşikler)
        """
        try:
            # Maker/taker fee'leri al
            taker_fee_buy = await self.fee_manager.get_taker_fee(buy_exchange, symbol)
            taker_fee_sell = await self.fee_manager.get_taker_fee(sell_exchange, symbol)
            
            # Spread hesapla
            spread_pct = ((sell_price - buy_price) / buy_price) * 100
            
            # Net spread hesapla (fees çıkarılmış)
            net_spread_pct = spread_pct - (taker_fee_buy * 100) - (taker_fee_sell * 100)
            
            # Exchange pair için eşik belirle
            pair_key = (buy_exchange, sell_exchange)
            threshold = self.spread_thresholds.get(pair_key, 0.70)  # Varsayılan %0.70
            
            passed = net_spread_pct >= threshold
            
            return passed, {
                'spread_pct': spread_pct,
                'taker_fee_buy_pct': taker_fee_buy * 100,
                'taker_fee_sell_pct': taker_fee_sell * 100,
                'net_spread_pct': net_spread_pct,
                'threshold': threshold,
                'pair': f"{buy_exchange}-{sell_exchange}"
            }
            
        except Exception as e:
            logger.error(f"[PreTradeChecker] Net spread check hatası: {e}")
            return False, {'error': str(e)}
    
    def check_rate_limit(self, buy_exchange: str, sell_exchange: str) -> Tuple[bool, Dict]:
        """
        Rate limit kontrolü
        """
        if not self.rate_limiter:
            return True, {'skipped': True, 'reason': 'Rate limiter yok'}
        
        try:
            buy_healthy = self.rate_limiter.is_healthy(buy_exchange)
            sell_healthy = self.rate_limiter.is_healthy(sell_exchange)
            
            passed = buy_healthy and sell_healthy
            
            buy_stats = self.rate_limiter.get_usage_stats(buy_exchange)
            sell_stats = self.rate_limiter.get_usage_stats(sell_exchange)
            
            return passed, {
                'buy_exchange_healthy': buy_healthy,
                'sell_exchange_healthy': sell_healthy,
                'buy_stats': buy_stats,
                'sell_stats': sell_stats
            }
            
        except Exception as e:
            logger.error(f"[PreTradeChecker] Rate limit check hatası: {e}")
            return False, {'error': str(e)}
    
    async def check_transfer_time(
        self, buy_exchange: str, sell_exchange: str, estimated_time_sec: float
    ) -> Tuple[bool, Dict]:
        """
        Transfer süresi kontrolü
        
        Eğer transfer gerekmiyorsa (pre-funded accounts) otomatik geçer.
        Transfer gerekiyorsa, süre makul olmalı.
        """
        # Transfer gerekmeyen durum (pre-funded)
        if estimated_time_sec == 0:
            return True, {'transfer_required': False}
        
        # Maksimum transfer süresi (10 dakika)
        max_transfer_time = self.config.get('transfer', {}).get('max_transfer_time_sec', 600)
        
        passed = estimated_time_sec <= max_transfer_time
        
        return passed, {
            'transfer_required': True,
            'estimated_time_sec': estimated_time_sec,
            'max_time_sec': max_transfer_time
        }
    
    def check_stablecoin_depeg(self, symbol: str) -> Tuple[bool, Dict]:
        """
        Stablecoin depeg kontrolü
        
        USDT/USDC gibi stablecoin pair'lerde depeg riski kontrol edilir.
        """
        stablecoins = ['USDT', 'USDC', 'BUSD', 'DAI', 'TUSD']
        
        # Stablecoin pair değilse kontrol gerekmez
        is_stablecoin_pair = any(stable in symbol for stable in stablecoins)
        
        if not is_stablecoin_pair:
            return True, {'not_stablecoin': True}
        
        # Stablecoin pair'lerde depeg kontrolü yapılabilir
        # Şimdilik her zaman geçer (geliştirilebilir)
        return True, {'stablecoin_pair': True, 'depeg_check': 'skipped'}
    
    async def check_maintenance(self, buy_exchange: str, sell_exchange: str) -> Tuple[bool, Dict]:
        """
        Maintenance kontrolü
        
        Exchange'lerin maintenance durumunu kontrol eder.
        Şimdilik her zaman geçer (geliştirilebilir).
        """
        # Maintenance kontrolü implement edilebilir
        # API'den maintenance status çekilebilir
        return True, {'maintenance_check': 'skipped'}

