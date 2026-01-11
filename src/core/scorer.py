"""
Scorer Module - Fırsat Skorlama Modülü

Bu modül arbitraj fırsatlarını skorlar ve sıralar.
Net kar, likidite, transfer süresi gibi faktörleri dikkate alır.

Kullanım:
    scorer = Scorer(config)
    opportunities = scorer.find_opportunities(prices, amount_usdt=100.0)
    # opportunities listesi skora göre sıralanmış fırsatlar
"""

import logging
from typing import Dict, Any, List, Tuple

logger = logging.getLogger(__name__)

class Scorer:
    """
    Fırsat skorlama sınıfı
    
    Arbitraj fırsatlarını bulur, skorlar ve sıralar.
    Minimum kar eşiklerini kontrol eder ve en iyi fırsatları seçer.
    """
    
    def __init__(self, config):
        """
        Scorer'ı başlat
        
        Args:
            config: Konfigürasyon dictionary'si (config.yaml içeriği)
        
        Özellikler:
            - min_profit_usdt: Minimum kar eşiği (USDT cinsinden)
            - min_spread_percent: Minimum fiyat farkı yüzdesi
            - max_slippage_percent: Maksimum slippage yüzdesi
            - fees: Borsa komisyon oranları
        """
        self.config = config
        
        # Minimum kar eşikleri (config'den al, yoksa varsayılan)
        # Cross-exchange arbitrage için minimum spread: 0.70% (kullanıcı gereksinimi)
        self.min_profit_usdt = config.get('trading', {}).get('min_profit_usdt', 0.3)
        self.min_spread_percent = config.get('trading', {}).get('min_spread_percent', 0.70)  # 0.70% minimum
        self.max_slippage_percent = config.get('risk', {}).get('max_slippage_percent', 0.1)  # %0.10 slippage
        
        # Likidite ve volume kriterleri
        self.min_volume_24h_usdt = config.get('trading', {}).get('min_volume_24h_usdt', 10_000_000)  # 10M USD
        self.min_liquidity_usdt = config.get('trading', {}).get('min_liquidity_usdt', 5_000)  # 5K USD orderbook depth
        
        # Transfer süresi kriterleri
        self.max_transfer_time_sec = config.get('transfer', {}).get('max_transfer_time_sec', 600)  # 10 dakika max
        
        # Borsa komisyon konfigürasyonu
        self.fees = config.get('fees', {})
        
        # Transfer network bilgisi (varsayılan TRC20)
        self.transfer_networks = config.get('transfer', {}).get('network', 'TRC20')
        
        # Exchange-specific spread eşikleri (kullanıcı gereksinimi)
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
        
        # Config'den override edilebilir
        custom_thresholds = config.get('trading', {}).get('spread_thresholds', {})
        for pair_str, threshold in custom_thresholds.items():
            if '-' in pair_str:
                parts = pair_str.split('-')
                if len(parts) == 2:
                    self.spread_thresholds[(parts[0], parts[1])] = threshold
        
    def get_exchange_fee(self, exchange: str) -> float:
        """
        Borsa için trading komisyon oranını al
        
        Args:
            exchange: Borsa adı (örn: 'binance')
        
        Returns:
            float: Komisyon oranı (0.001 = %0.1)
        """
        # Config'den al, yoksa varsayılan %0.1
        return self.fees.get(exchange, 0.001)  # Default 0.1%
    
    def compute_spread(self, buy_price: float, sell_price: float) -> float:
        """
        Fiyat farkı (spread) yüzdesini hesapla
        
        Spread: Alış ve satış fiyatları arasındaki farkın yüzdesi
        
        Args:
            buy_price: Alış fiyatı
            sell_price: Satış fiyatı
        
        Returns:
            float: Spread yüzdesi
                  Örnek: 0.5 = %0.5 fiyat farkı
        
        Formül:
            spread = ((sell_price - buy_price) / buy_price) * 100
        
        Örnek:
            spread = compute_spread(43000.0, 43050.0)
            # 0.116 döner (%0.116 fiyat farkı)
        """
        if buy_price <= 0:
            return 0.0
        
        # Fiyat farkını yüzde olarak hesapla
        return ((sell_price - buy_price) / buy_price) * 100
    
    def compute_net_profit(
        self,
        buy_exchange: str,
        sell_exchange: str,
        buy_price: float,
        sell_price: float,
        amount_usdt: float,
        transfer_fee_usdt: float = 0.0,
        slippage_estimate: float = None
    ) -> Dict[str, Any]:
        """
        Tüm maliyetleri dikkate alarak net karı hesapla
        
        Bu fonksiyon basit bir net kar hesaplaması yapar.
        ProfitCalculator'dan daha basit ama daha hızlıdır.
        
        Args:
            buy_exchange: Alış yapılacak borsa
            sell_exchange: Satış yapılacak borsa
            buy_price: Alış fiyatı
            sell_price: Satış fiyatı
            amount_usdt: İşlem tutarı (USDT)
            transfer_fee_usdt: Transfer ücreti (USDT, default: 0.0)
            slippage_estimate: Slippage tahmini (0-1 arası, None ise varsayılan kullanılır)
        
        Returns:
            Dict[str, Any]: Net kar hesaplama sonucu
                {
                    'gross_profit': 0.12,          # Brüt kar
                    'trade_fees': 0.2,             # Komisyonlar
                    'transfer_fee': 1.0,           # Transfer ücreti
                    'slippage_loss': 0.01,         # Slippage kaybı
                    'net_profit': -1.09,           # Net kar (sonuç)
                    'net_profit_pct': -1.09,       # Net kar %
                    'spread_pct': 0.12             # Fiyat farkı %
                }
        """
        # Fiyat farkı yüzdesini hesapla
        spread_pct = self.compute_spread(buy_price, sell_price)
        
        # Brüt kar: (Satış fiyatı - Alış fiyatı) * Alınan coin miktarı
        # Alınan coin miktarı = amount_usdt / buy_price
        gross_profit = (sell_price - buy_price) * (amount_usdt / buy_price)
        
        # Trading komisyonlarını hesapla
        buy_fee = self.get_exchange_fee(buy_exchange)      # Alış komisyon oranı
        sell_fee = self.get_exchange_fee(sell_exchange)    # Satış komisyon oranı
        # Toplam komisyon: İşlem tutarının komisyon oranı kadar
        trade_fees = amount_usdt * (buy_fee + sell_fee)
        
        # Slippage kaybını tahmin et
        # Slippage: Emir verildiğinde fiyatın değişmesi
        if slippage_estimate is None:
            # Varsayılan slippage: max_slippage_percent / 100
            slippage_estimate = self.max_slippage_percent / 100
        # Slippage kaybı = Brüt karın bir kısmı
        slippage_loss = gross_profit * slippage_estimate
        
        # Net kar = Brüt kar - Tüm maliyetler
        net_profit = gross_profit - trade_fees - transfer_fee_usdt - slippage_loss
        
        # Net kar yüzdesi
        net_profit_pct = (net_profit / amount_usdt) * 100 if amount_usdt > 0 else 0
        
        return {
            'gross_profit': gross_profit,           # Brüt kar
            'trade_fees': trade_fees,               # Trading komisyonları
            'transfer_fee': transfer_fee_usdt,      # Transfer ücreti
            'slippage_loss': slippage_loss,         # Slippage kaybı
            'net_profit': net_profit,               # Net kar (sonuç)
            'net_profit_pct': net_profit_pct,       # Net kar yüzdesi
            'spread_pct': spread_pct                # Fiyat farkı yüzdesi
        }
    
    def score_opportunity(
        self,
        symbol: str,
        buy_exchange: str,
        sell_exchange: str,
        buy_price: float,
        sell_price: float,
        amount_usdt: float,
        liquidity_score: float = 1.0,
        transfer_time_sec: float = 30.0
    ) -> Dict[str, Any]:
        """
        Bir arbitraj fırsatını skorla ve değerlendir
        
        Bu fonksiyon bir arbitraj fırsatının kalitesini ölçer.
        Sadece kar değil, likidite ve transfer süresi de dikkate alınır.
        
        Skorlama Faktörleri:
        1. Net kar: Daha yüksek kar = daha yüksek skor
        2. Likidite: Yeterli likidite var mı? (0-1 arası skor)
        3. Transfer süresi: Daha hızlı transfer = daha yüksek skor
        
        Args:
            symbol: Coin çifti (örn: 'BTCUSDT')
            buy_exchange: Alış yapılacak borsa
            sell_exchange: Satış yapılacak borsa
            buy_price: Alış fiyatı
            sell_price: Satış fiyatı
            amount_usdt: İşlem tutarı
            liquidity_score: Likidite skoru (0-1 arası, 1.0 = mükemmel)
            transfer_time_sec: Transfer süresi (saniye)
        
        Returns:
            Dict[str, Any]: Skorlanmış fırsat bilgisi
                {
                    'symbol': 'BTCUSDT',
                    'buy_exchange': 'binance',
                    'sell_exchange': 'kucoin',
                    'buy_price': 43000.0,
                    'sell_price': 43100.0,
                    'amount_usdt': 100.0,
                    'net_profit': 0.5,              # Net kar (USDT)
                    'net_profit_pct': 0.5,          # Net kar %
                    'spread_pct': 0.23,             # Fiyat farkı %
                    'score': 0.45,                  # Genel skor (yüksek = iyi)
                    'viable': True,                 # İşlem yapılabilir mi?
                    'details': {...},               # Detaylı kar hesaplaması
                    'liquidity_score': 0.9,         # Likidite skoru
                    'transfer_time_sec': 30.0       # Transfer süresi
                }
        
        Viable Kontrolü:
            - net_profit >= min_profit_usdt (örn: >= 0.3 USDT)
            - spread_pct >= min_spread_percent (örn: >= %0.4)
        
        Skor Hesaplama:
            score = net_profit * liquidity_score * time_penalty
            - time_penalty: 30 saniye altı transferler için 1.0, üstü için azalır
        """
        # Net karı hesapla (tüm maliyetleri dikkate alarak)
        profit_details = self.compute_net_profit(
            buy_exchange, sell_exchange,
            buy_price, sell_price,
            amount_usdt
        )
        
        # İşlem yapılabilirlik kontrolü - Gelişmiş kriterler
        # Kullanıcı gereksinimlerine göre:
        # - Spread >= 0.70% (cross-exchange arbitrage için minimum)
        # - Net kar >= minimum
        # - Likidite yeterli
        # - Transfer süresi kabul edilebilir
        
        spread_ok = profit_details['spread_pct'] >= self.min_spread_percent
        profit_ok = profit_details['net_profit'] >= self.min_profit_usdt
        liquidity_ok = liquidity_score >= 0.5  # En az %50 likidite skoru
        transfer_ok = transfer_time_sec <= self.max_transfer_time_sec
        
        # Gerçek spread doğrulaması: Fiyat farkı - (2 × taker fee) - transfer fee - slippage
        # Formül: Gerçek spread = Spread % - (2 × taker fee %) - (transfer fee / amount × 100) - slippage %
        taker_fee_buy = self.get_exchange_fee(buy_exchange)
        taker_fee_sell = self.get_exchange_fee(sell_exchange)
        # Transfer fee tahmini (TRC20 = 1 USD)
        estimated_transfer_fee = 1.0  # TRC20 USDT
        # Slippage tahmini (%0.10)
        slippage_pct = self.max_slippage_percent
        
        # Gerçek spread = Fiyat farkı % - (taker fees %) - (transfer fee %) - slippage %
        # taker_fee zaten 0.001 gibi bir oran, %0.1 demek
        real_spread = profit_details['spread_pct'] - (taker_fee_buy * 100) - (taker_fee_sell * 100) - (estimated_transfer_fee / amount_usdt * 100) - slippage_pct
        
        # Gerçek spread >= 0.35% olmalı (kullanıcı gereksinimi: %0.35 altı işlem yapma)
        real_spread_ok = real_spread >= 0.35
        
        viable = spread_ok and profit_ok and liquidity_ok and transfer_ok and real_spread_ok
        
        # Genel skor hesapla (yüksek = daha iyi)
        # Faktörler: Net kar, likidite, transfer süresi
        # Transfer süresi cezası: 30 saniye altı = tam puan, üstü = azalan puan
        time_penalty = min(1.0, 30.0 / max(transfer_time_sec, 1.0))  # Hızlı transfer = yüksek skor
        
        # Skor = Net kar * Likidite * Transfer hızı
        score = (
            profit_details['net_profit'] *    # Daha yüksek kar = daha yüksek skor
            liquidity_score *                  # Yüksek likidite = yüksek skor
            time_penalty                       # Hızlı transfer = yüksek skor
        )
        
        return {
            'symbol': symbol,
            'buy_exchange': buy_exchange,
            'sell_exchange': sell_exchange,
            'buy_price': buy_price,
            'sell_price': sell_price,
            'amount_usdt': amount_usdt,
            'net_profit': profit_details['net_profit'],          # Net kar
            'net_profit_pct': profit_details['net_profit_pct'],  # Net kar %
            'spread_pct': profit_details['spread_pct'],          # Fiyat farkı %
            'score': score,                                       # Genel skor (sıralama için)
            'viable': viable,                                     # İşlem yapılabilir mi?
            'details': profit_details,                           # Detaylı hesaplama
            'liquidity_score': liquidity_score,                  # Likidite skoru
            'transfer_time_sec': transfer_time_sec               # Transfer süresi
        }
    
    def find_opportunities(self, prices: Dict[str, Dict[str, Any]], amount_usdt: float) -> List[Dict[str, Any]]:
        """
        Fiyat verilerinden arbitraj fırsatlarını bul
        
        Bu fonksiyon tüm coin çiftleri ve borsaları karşılaştırarak
        arbitraj fırsatlarını bulur. Her fırsatı skorlar ve sıralar.
        
        İşlem Adımları:
        1. Her coin çifti için tüm borsaları kontrol et
        2. Her borsa çifti için iki yönü kontrol et:
           - ex1'den al, ex2'ye sat
           - ex2'den al, ex1'e sat
        3. Her fırsatı skorla
        4. Viable olanları filtrele
        5. Skora göre sırala (en iyi önce)
        
        Args:
            prices: Fiyat verileri dictionary'si
                   Format: {
                       'BTCUSDT': {
                           'binance': {'bid': 43000, 'ask': 43001, ...},
                           'kucoin': {'bid': 42998, 'ask': 42999, ...}
                       },
                       ...
                   }
            amount_usdt: İşlem tutarı (USDT cinsinden)
        
        Returns:
            List[Dict[str, Any]]: Skorlanmış ve sıralanmış fırsat listesi
                [{
                    'symbol': 'BTCUSDT',
                    'buy_exchange': 'binance',
                    'sell_exchange': 'kucoin',
                    'score': 0.5,
                    'viable': True,
                    ...
                }, ...]
                Liste skora göre sıralanmış (en yüksek skor önce)
        
        Örnek:
            # Scanner'dan gelen fiyat verileri
            prices = {
                'BTCUSDT': {
                    'binance': {'bid': 43000, 'ask': 43001},
                    'kucoin': {'bid': 43050, 'ask': 43051}
                }
            }
            
            # Fırsatları bul
            opportunities = scorer.find_opportunities(prices, amount_usdt=100.0)
            
            # En iyi fırsat
            if opportunities:
                best = opportunities[0]
                print(f"En iyi: {best['symbol']} - Kar: ${best['net_profit']:.2f}")
        
        Not:
            - En az 2 borsa gereklidir (arbitraj için)
            - Sadece viable=True olan fırsatlar döner
            - Liste skora göre sıralanmıştır (en iyi önce)
        """
        opportunities = []
        
        # Her coin çifti için
        for symbol, exchange_prices in prices.items():
            # En az 2 borsa gerekli (arbitraj için)
            if len(exchange_prices) < 2:
                continue
            
            exchanges = list(exchange_prices.keys())
            
            # Tüm borsa çiftlerini karşılaştır
            # Örnek: binance-kucoin, binance-bybit, kucoin-bybit
            for i in range(len(exchanges)):
                for j in range(i + 1, len(exchanges)):
                    ex1, ex2 = exchanges[i], exchanges[j]
                    price1 = exchange_prices[ex1]
                    price2 = exchange_prices[ex2]
                    
                    # Bid (alış) ve ask (satış) fiyatlarını al
                    bid1 = price1.get('bid', 0)  # ex1'deki en yüksek alış fiyatı
                    ask1 = price1.get('ask', 0)  # ex1'deki en düşük satış fiyatı
                    bid2 = price2.get('bid', 0)  # ex2'deki en yüksek alış fiyatı
                    ask2 = price2.get('ask', 0)  # ex2'deki en düşük satış fiyatı
                    
                    # Likidite skoru hesapla (basit: volume bazlı)
                    volume1 = price1.get('volume', 0.0)
                    volume2 = price2.get('volume', 0.0)
                    # Likidite skoru: min volume / max volume (0-1 arası)
                    max_vol = max(volume1, volume2) if (volume1 > 0 or volume2 > 0) else 1.0
                    min_vol = min(volume1, volume2) if (volume1 > 0 and volume2 > 0) else 0.0
                    liquidity_score = min_vol / max_vol if max_vol > 0 else 0.0
                    # Minimum volume kontrolü
                    if max_vol < self.min_volume_24h_usdt:
                        continue  # Volume yetersiz, skip
                    
                    # Transfer süresi tahmini (TRC20 = 30-120 saniye, default 60)
                    transfer_time_sec = 60.0  # TRC20 USDT için varsayılan
                    
                    # Yön 1: ex1'den al, ex2'ye sat
                    # Koşul: ex2'deki alış fiyatı > ex1'deki satış fiyatı
                    if ask1 > 0 and bid2 > 0 and bid2 > ask1:
                        # Fırsatı skorla
                        opp = self.score_opportunity(
                            symbol, ex1, ex2,
                            ask1, bid2, amount_usdt,
                            liquidity_score=liquidity_score,
                            transfer_time_sec=transfer_time_sec
                        )
                        # Volume bilgilerini ekle
                        opp['buy_volume'] = volume1
                        opp['sell_volume'] = volume2
                        # Viable ise (minimum eşikleri geçiyorsa) listeye ekle
                        if opp['viable']:
                            opportunities.append(opp)
                    
                    # Yön 2: ex2'den al, ex1'e sat
                    # Koşul: ex1'deki alış fiyatı > ex2'deki satış fiyatı
                    if ask2 > 0 and bid1 > 0 and bid1 > ask2:
                        # Fırsatı skorla
                        opp = self.score_opportunity(
                            symbol, ex2, ex1,
                            ask2, bid1, amount_usdt,
                            liquidity_score=liquidity_score,
                            transfer_time_sec=transfer_time_sec
                        )
                        # Volume bilgilerini ekle
                        opp['buy_volume'] = volume2
                        opp['sell_volume'] = volume1
                        # Viable ise listeye ekle
                        if opp['viable']:
                            opportunities.append(opp)
        
        # Skora göre sırala (en yüksek skor önce - reverse=True)
        opportunities.sort(key=lambda x: x['score'], reverse=True)
        
        logger.info(f"[Scorer] Found {len(opportunities)} viable opportunities")
        
        return opportunities

