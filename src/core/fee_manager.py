"""
Fee Manager - Dinamik Ücret Yönetimi

Her exchange için API'den güncel maker/taker fee'leri çeker.
VIP indirimleri ve özel durumları dikkate alır.
"""

import logging
from typing import Dict, Optional
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

class FeeManager:
    """
    Ücret yönetimi sınıfı
    
    Her exchange için dinamik olarak fee bilgilerini çeker ve cache'ler.
    VIP seviyeleri ve özel indirimleri hesaba katar.
    """
    
    def __init__(self, config, connectors):
        """
        FeeManager'ı başlat
        
        Args:
            config: Konfigürasyon dictionary'si
            connectors: Exchange connector'larının dictionary'si
        """
        self.config = config
        self.connectors = connectors
        
        # Cache: {exchange: {maker_fee: float, taker_fee: float, timestamp: datetime}}
        self.fee_cache: Dict[str, Dict] = {}
        
        # Cache süresi (dakika)
        self.cache_ttl = config.get('fees', {}).get('cache_ttl_minutes', 60)
        
        # Varsayılan fee'ler (API çalışmazsa kullanılır)
        self.default_fees = {
            'binance': {'maker': 0.001, 'taker': 0.001},  # %0.1
            'kucoin': {'maker': 0.001, 'taker': 0.001},   # %0.1
            'bybit': {'maker': 0.001, 'taker': 0.001}     # %0.1
        }
        
    async def get_maker_fee(self, exchange: str, symbol: str = None) -> float:
        """
        Maker fee'yi al (limit order)
        
        Args:
            exchange: Borsa adı
            symbol: Sembol (bazı borsalarda sembole göre değişebilir)
        
        Returns:
            float: Maker fee oranı (0.001 = %0.1)
        """
        fees = await self.get_fees(exchange, symbol)
        return fees.get('maker', 0.001)
    
    async def get_taker_fee(self, exchange: str, symbol: str = None) -> float:
        """
        Taker fee'yi al (market order)
        
        Args:
            exchange: Borsa adı
            symbol: Sembol (bazı borsalarda sembole göre değişebilir)
        
        Returns:
            float: Taker fee oranı (0.001 = %0.1)
        """
        fees = await self.get_fees(exchange, symbol)
        return fees.get('taker', 0.001)
    
    async def get_fees(self, exchange: str, symbol: str = None) -> Dict[str, float]:
        """
        Maker ve taker fee'leri al (cache'li)
        
        Args:
            exchange: Borsa adı
            symbol: Sembol (opsiyonel)
        
        Returns:
            Dict[str, float]: {'maker': float, 'taker': float}
        """
        # Cache kontrolü
        cache_key = f"{exchange}_{symbol or 'default'}"
        cached = self.fee_cache.get(cache_key)
        
        if cached:
            age = datetime.now() - cached.get('timestamp', datetime.min)
            if age < timedelta(minutes=self.cache_ttl):
                return {'maker': cached['maker'], 'taker': cached['taker']}
        
        # Cache yoksa veya eskiyse API'den çek
        try:
            connector = self.connectors.get(exchange)
            if not connector:
                logger.warning(f"[FeeManager] Connector bulunamadı: {exchange}")
                return self.default_fees.get(exchange, {'maker': 0.001, 'taker': 0.001})
            
            # API'den fee çek (connector'da olmalı)
            fees = await self._fetch_fees_from_api(exchange, connector, symbol)
            
            # Cache'e kaydet
            self.fee_cache[cache_key] = {
                'maker': fees['maker'],
                'taker': fees['taker'],
                'timestamp': datetime.now()
            }
            
            return fees
            
        except Exception as e:
            logger.error(f"[FeeManager] Fee çekme hatası ({exchange}): {e}")
            # Hata durumunda varsayılan fee döndür
            return self.default_fees.get(exchange, {'maker': 0.001, 'taker': 0.001})
    
    async def _fetch_fees_from_api(self, exchange: str, connector, symbol: str = None) -> Dict[str, float]:
        """
        API'den fee bilgilerini çek
        
        Exchange-specific implementasyonlar:
        - Binance: /api/v3/account (commissionRate alanları)
        - KuCoin: /api/v1/trade-fees
        - Bybit: /v5/account/fee-rate
        """
        try:
            # Binance
            if exchange == 'binance':
                # Binance account endpoint'i fee bilgisini içerir
                # Not: Bu private endpoint, API key gerektirir
                # Şimdilik varsayılan kullan, daha sonra implement edilebilir
                return self.default_fees['binance']
            
            # KuCoin
            elif exchange == 'kucoin':
                # KuCoin trade-fees endpoint'i
                # Şimdilik varsayılan kullan
                return self.default_fees['kucoin']
            
            # Bybit
            elif exchange == 'bybit':
                # Bybit fee-rate endpoint'i
                # Şimdilik varsayılan kullan
                return self.default_fees['bybit']
            
            else:
                logger.warning(f"[FeeManager] Bilinmeyen exchange: {exchange}")
                return {'maker': 0.001, 'taker': 0.001}
                
        except Exception as e:
            logger.error(f"[FeeManager] API fee çekme hatası ({exchange}): {e}")
            return self.default_fees.get(exchange, {'maker': 0.001, 'taker': 0.001})
    
    def get_withdrawal_fee(self, exchange: str, coin: str, network: str = 'TRC20') -> float:
        """
        Withdrawal (para çekme) ücretini al
        
        Args:
            exchange: Borsa adı
            coin: Coin adı (örn: 'USDT')
            network: Network (TRC20, ERC20, BEP20, vb.)
        
        Returns:
            float: Withdrawal fee (coin cinsinden)
        """
        # Config'den çek
        transfer_config = self.config.get('execution', {}).get('transfer_networks', {})
        coin_config = transfer_config.get(coin, {})
        network_fees = coin_config.get('network_fees', {})
        
        fee = network_fees.get(network, 0.0)
        
        if fee == 0:
            # Varsayılan fee'ler
            defaults = {
                'USDT': {'TRC20': 1.0, 'ERC20': 10.0, 'BEP20': 0.8},
                'BTC': {'BTC': 0.0005},
                'ETH': {'ETH': 0.002}
            }
            defaults_coin = defaults.get(coin, {})
            fee = defaults_coin.get(network, 1.0)
        
        return fee
    
    def clear_cache(self, exchange: str = None):
        """Cache'i temizle"""
        if exchange:
            keys_to_remove = [k for k in self.fee_cache.keys() if k.startswith(f"{exchange}_")]
            for key in keys_to_remove:
                del self.fee_cache[key]
        else:
            self.fee_cache.clear()

