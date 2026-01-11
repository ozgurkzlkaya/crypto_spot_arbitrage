"""
Simplified Opportunity Finder
Kullanıcının istediği basit ve net workflow
"""
import logging
from typing import Dict, List, Any, Tuple
from datetime import datetime
from src.filters.high_spread_validator import HighSpreadValidator

logger = logging.getLogger(__name__)

class SimplifiedOpportunityFinder:
    """Basitleştirilmiş fırsat bulma sistemi"""
    
    def __init__(self, config: Dict = None):
        self.config = config or {}
        
        # Filtreler
        cross_config = self.config.get('cross_exchange', {})
        self.exclude_stablecoins = cross_config.get('exclude_stablecoins', True)
        self.stablecoin_list = cross_config.get('stablecoin_list', [])
        self.blacklist_pairs = cross_config.get('blacklist_pairs', [])
        
        # Yüksek maliyet coinleri (BTC, ETH sadece büyük işlemlerde filtrelenecek)
        # SOL, AVAX, BNB filtreyi kaldırdık - daha fazla fırsat için
        self.high_cost_coins = []  # Boş - tüm coinler taranacak
        self.very_high_cost = ['BTCUSDT', 'ETHUSDT']  # Sadece bunlar her zaman filtrelenecek
        
        # Unsupported coin'ler - işlem yapılamayan coinler
        self.unsupported_coins = {
            'binance': [],  # Binance'de genelde sorun yok
            'kucoin': ['LTO', 'AERGO', 'ALPHA', 'NFP', 'BAL', 'G', 'CVC', 'ATA', 'A2Z'],
            'bybit': ['SFUND', 'G7', 'LTO', 'ART', 'ULTI', 'MEMEFI', 'DOLO', 'ZBT', 'SKATE', 'SERAPH', 'AERGO', 'ALPHA', 'NFP', 'BAL']
        }
        
        # Gerçek bakiyeler - API'den çekilecek
        self.balances = {
            'binance': 0.0,
            'kucoin': 0.0,
            'bybit': 0.0
        }
        
        # İşlem miktarı (optimize edildi)
        self.trade_amount = 40  # 40 USDT per trade (kullanıcı isteği)
        
        # İstatistikler
        self.total_trades = 0
        self.successful_trades = 0
        self.total_profit_usdt = 0
        self.trade_history = []
        
        # Yüksek spread validator
        self.high_spread_validator = HighSpreadValidator(config)
        
        logger.info("[SimplifiedFinder] Initialized")
        logger.info(f"[Filter] Stablecoin: {len(self.stablecoin_list)}, High cost: {len(self.high_cost_coins)}")
        logger.info(f"[Config] Trade amount: {self.trade_amount} USDT per trade")
    
    def _is_coin_supported(self, coin_symbol: str, exchange: str) -> bool:
        """Coin'in belirtilen exchange'de desteklenip desteklenmediğini kontrol et"""
        if exchange in self.unsupported_coins:
            return coin_symbol not in self.unsupported_coins[exchange]
        return True
    
    def find_opportunities(self, exchange_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Ana fırsat bulma fonksiyonu
        
        Workflow:
        1. Ortak coinleri bul (intersection)
        2. Filtreleme uygula
        3. Fiyat farkı analizi (% bazlı)
        4. Top 10 fırsatı bul
        5. Detaylı filtre (komisyon, transfer, slipaj)
        6. Top 3 fırsatı seç
        """
        logger.info("\n" + "="*60)
        logger.info("ARBİTRAJ FIRSAT TARAMASI BAŞLIYOR")
        logger.info("="*60)
        
        # 1. Ortak coinleri bul
        common_coins = self._find_common_coins(exchange_data)
        logger.info(f"\n[1] ORTAK COİNLER: {len(common_coins)} coin")
        
        # Debug: Her borsadan kaç coin geldiğini göster
        binance_count = len(exchange_data.get('binance', {}).get('data', {}))
        kucoin_count = len(exchange_data.get('kucoin', {}).get('data', {}))
        bybit_count = len(exchange_data.get('bybit', {}).get('data', {}))
        logger.info(f"    Binance: {binance_count} coin")
        logger.info(f"    KuCoin: {kucoin_count} coin")
        logger.info(f"    Bybit: {bybit_count} coin")
        
        # 1a. Contract address kontrolü
        valid_coins = self._check_contract_addresses(common_coins, exchange_data)
        logger.info(f"[1a] CONTRACT KONTROLÜ SONRASI: {len(valid_coins)} coin")
        
        # 2. Filtreleme
        filtered_coins = self._apply_filters(valid_coins)
        logger.info(f"[2] FİLTRELEME SONRASI: {len(filtered_coins)} coin")
        
        # 3. Fiyat farkı analizi
        price_diffs = self._analyze_price_differences(filtered_coins, exchange_data)
        logger.info(f"[3] FİYAT FARKI ANALİZİ: {len(price_diffs)} fırsat")
        
        # 4. Top 10 fırsatı göster
        top_10 = sorted(price_diffs, key=lambda x: x['price_diff_pct'], reverse=True)[:10]
        self._display_top_10(top_10)
        
        # 5. Detaylı filtre uygula
        detailed_opps = self._apply_detailed_filter(top_10, exchange_data)
        logger.info(f"\n[5] DETAYLI FİLTRE SONRASI: {len(detailed_opps)} fırsat")
        
        # 6. Top 3 seç
        top_3 = sorted(detailed_opps, key=lambda x: x['net_profit_pct'], reverse=True)[:3]
        
        # Debug: trade_amount değerlerini kontrol et
        for i, opp in enumerate(top_3, 1):
            logger.info(f"[DEBUG] Top {i} - {opp['symbol']}: trade_amount = {opp.get('trade_amount', 'YOK')} USDT")
            logger.info(f"[DEBUG] Top {i} - {opp['symbol']}: amount (coins) = {opp.get('amount', 'YOK')}")
            logger.info(f"[DEBUG] Top {i} - {opp['symbol']}: ALL KEYS = {list(opp.keys())}")
        
        self._display_top_3(top_3)
        
        return top_3
    
    def _find_common_coins(self, exchange_data: Dict[str, Any]) -> List[str]:
        """3 borsada ortak coinleri bul (intersection)"""
        binance_coins = set(exchange_data.get('binance', {}).get('data', {}).keys())
        kucoin_coins = set(exchange_data.get('kucoin', {}).get('data', {}).keys())
        bybit_coins = set(exchange_data.get('bybit', {}).get('data', {}).keys())
        
        # En az 2 borsada bulunan coinleri al
        common = (binance_coins & kucoin_coins) | (binance_coins & bybit_coins) | (kucoin_coins & bybit_coins)
        return list(common)
    
    def _apply_filters(self, coins: List[str]) -> List[str]:
        """Stablecoin ve çok yüksek maliyet filtresi (gevşetilmiş)"""
        filtered = []
        
        for coin in coins:
            # Stablecoin kontrolü
            if self.exclude_stablecoins and coin in self.stablecoin_list:
                continue
            
            # Blacklist kontrolü
            if coin in self.blacklist_pairs:
                continue
            
            # Sadece çok yüksek maliyet kontrolü (BTC, ETH)
            if coin in self.very_high_cost:
                continue
            
            filtered.append(coin)
        
        stablecoin_count = len([c for c in coins if c in self.stablecoin_list])
        very_high_cost_count = len([c for c in coins if c in self.very_high_cost])
        blacklist_count = len([c for c in coins if c in self.blacklist_pairs])
        
        logger.info(f"    Stablecoin filtrelendi: {stablecoin_count}")
        logger.info(f"    Çok yüksek maliyet filtrelendi (BTC/ETH): {very_high_cost_count}")
        logger.info(f"    Blacklist filtrelendi: {blacklist_count}")
        logger.info(f"    SOL, AVAX, BNB dahil edildi (daha fazla fırsat için)")
        
        return filtered
    
    def _check_contract_addresses(self, coins: List[str], exchange_data: Dict[str, Any]) -> List[str]:
        """1a. Unique Coin / Contract Address Kontrolü"""
        valid_coins = []
        contract_mismatches = 0
        
        for coin in coins:
            # Her borsadan coin bilgilerini al
            binance_info = exchange_data.get('binance', {}).get('data', {}).get(coin, {})
            kucoin_info = exchange_data.get('kucoin', {}).get('data', {}).get(coin, {})
            bybit_info = exchange_data.get('bybit', {}).get('data', {}).get(coin, {})
            
            # Contract address veya token standardı kontrolü
            binance_contract = binance_info.get('contract_address', '')
            kucoin_contract = kucoin_info.get('contract_address', '')
            bybit_contract = bybit_info.get('contract_address', '')
            
            # Eğer contract address bilgisi varsa kontrol et
            contracts = [c for c in [binance_contract, kucoin_contract, bybit_contract] if c]
            
            if len(contracts) > 1:
                # Farklı contract address'ler varsa bu coin'i ignore et
                if len(set(contracts)) > 1:
                    contract_mismatches += 1
                    logger.debug(f"    Contract mismatch: {coin} - {contracts}")
                    continue
            
            # Token standardı kontrolü (ERC20, BEP20, TRC20 vb.)
            binance_standard = binance_info.get('token_standard', '')
            kucoin_standard = kucoin_info.get('token_standard', '')
            bybit_standard = bybit_info.get('token_standard', '')
            
            standards = [s for s in [binance_standard, kucoin_standard, bybit_standard] if s]
            
            if len(standards) > 1:
                # Farklı token standardları varsa bu coin'i ignore et
                if len(set(standards)) > 1:
                    contract_mismatches += 1
                    logger.debug(f"    Token standard mismatch: {coin} - {standards}")
                    continue
            
            # Coin geçerli
            valid_coins.append(coin)
        
        logger.info(f"    Contract address mismatch filtrelendi: {contract_mismatches}")
        logger.info(f"    Geçerli coin sayısı: {len(valid_coins)}")
        
        return valid_coins
    
    def _analyze_price_differences(self, coins: List[str], exchange_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """% bazlı fiyat farkı analizi"""
        opportunities = []
        anomaly_count = 0  # Anormal fiyat farkı sayacı
        
        for coin in coins:
            # Her borsadan fiyatları al
            binance_price = self._get_price(exchange_data, 'binance', coin)
            kucoin_price = self._get_price(exchange_data, 'kucoin', coin)
            bybit_price = self._get_price(exchange_data, 'bybit', coin)
            
            # En az 2 borsada fiyat varsa devam et
            prices = {'binance': binance_price, 'kucoin': kucoin_price, 'bybit': bybit_price}
            available_prices = {k: v for k, v in prices.items() if v is not None}
            
            if len(available_prices) < 2:
                continue
            
            # Tüm kombinasyonları kontrol et
            pairs = []
            exchanges = list(available_prices.keys())
            for i in range(len(exchanges)):
                for j in range(i + 1, len(exchanges)):
                    ex1, ex2 = exchanges[i], exchanges[j]
                    pairs.append((ex1, available_prices[ex1], ex2, available_prices[ex2]))
            
            for buy_ex, buy_price, sell_ex, sell_price in pairs:
                # Sıfır fiyat kontrolü
                if buy_price <= 0 or sell_price <= 0:
                    continue
                
                # Unsupported coin kontrolü
                coin_symbol = coin.replace('USDT', '').replace('-', '')
                if not self._is_coin_supported(coin_symbol, buy_ex) or not self._is_coin_supported(coin_symbol, sell_ex):
                    logger.debug(f"    Unsupported coin ignore edildi: {coin} - {buy_ex}→{sell_ex}")
                    continue
                    
                # Fiyat farkı % hesapla
                price_diff_pct = ((sell_price - buy_price) / buy_price) * 100
                
                # 🔹 Anormal fiyat farkı filtresi (API hatası veya yanlış eşleşme)
                # Spread > %20 veya fiyat > 2x diğer borsalar → anormal → ignore
                if price_diff_pct > 20.0:  # %20'den fazla fark anormal
                    anomaly_count += 1
                    logger.debug(f"    Anormal fiyat farkı ignore edildi: {coin} - {buy_ex}→{sell_ex} ({price_diff_pct:.2f}%)")
                    continue
                
                # Fiyat oranı kontrolü (bir fiyat diğerinin 2 katından fazla olamaz)
                price_ratio = sell_price / buy_price
                if price_ratio > 2.0:  # Satış fiyatı alış fiyatının 2 katından fazla
                    anomaly_count += 1
                    logger.debug(f"    Anormal fiyat oranı ignore edildi: {coin} - {buy_ex}→{sell_ex} (ratio: {price_ratio:.2f}x)")
                    continue
                
                if price_diff_pct > 0:  # Sadece pozitif farklar
                    opportunities.append({
                        'symbol': coin,
                        'buy_exchange': buy_ex,
                        'sell_exchange': sell_ex,
                        'buy_price': buy_price,
                        'sell_price': sell_price,
                        'price_diff_pct': price_diff_pct
                    })
        
        if anomaly_count > 0:
            logger.info(f"    Anormal fiyat farkları filtrelendi: {anomaly_count}")
        
        return opportunities
    
    def _check_transfer_path(self, opp: Dict[str, Any], exchange_data: Dict[str, Any]) -> bool:
        """6. Transfer Yolu ve Ağ Ücreti Analizi"""
        symbol = opp['symbol']
        buy_ex = opp['buy_exchange']
        sell_ex = opp['sell_exchange']
        
        # 1. Token desteği kontrolü - Coin Polygon üzerinde mevcut mu?
        polygon_supported = self._check_polygon_support(symbol)
        if not polygon_supported:
            logger.debug(f"    Polygon desteği yok: {symbol}")
            return False
        
        # 2. Transfer süresi ve mempool gecikmesi kontrolü
        network_congestion = self._check_network_congestion()
        if network_congestion > 0.8:  # %80+ tıkanıklık
            logger.debug(f"    Ağ tıkanıklığı yüksek: {network_congestion:.1%}")
            return False
        
        # 3. Alternatif ağlar analizi
        best_network = self._select_best_network(symbol, buy_ex, sell_ex)
        if not best_network:
            logger.debug(f"    Uygun ağ bulunamadı: {symbol}")
            return False
        
        # 4. Transfer süresi < 10 dakika kontrolü
        estimated_transfer_time = self._estimate_transfer_time(best_network, network_congestion)
        if estimated_transfer_time > 600:  # 10 dakika = 600 saniye
            logger.debug(f"    Transfer süresi çok uzun: {estimated_transfer_time:.0f}s")
            return False
        
        # 5. En düşük ücret ve en hızlı ağı seç
        opp['best_network'] = best_network
        opp['estimated_transfer_time'] = estimated_transfer_time
        opp['network_congestion'] = network_congestion
        
        return True
    
    def _check_polygon_support(self, symbol: str) -> bool:
        """Token desteği kontrolü - Coin Polygon üzerinde mevcut mu?"""
        # Polygon destekli tokenler listesi (gerçek uygulamada API'den çekilecek)
        polygon_tokens = {
            'USDT', 'USDC', 'WETH', 'WBTC', 'MATIC', 'DAI', 'LINK', 'UNI', 'AAVE', 'CRV',
            'SUSHI', 'COMP', 'MKR', 'SNX', 'YFI', '1INCH', 'BAL', 'LRC', 'BAT', 'ZRX',
            'LTOUSDT', 'DEFIUSDT', 'AERGOUSDT', 'SFUNDUSDT', 'G7USDT', 'SLPUSDT'
        }
        
        # Symbol'ı temizle (USDT ekle)
        clean_symbol = symbol.replace('USDT', '') + 'USDT'
        return clean_symbol in polygon_tokens
    
    def _check_network_congestion(self) -> float:
        """Transfer süresi ve mempool gecikmesi kontrolü"""
        # Gerçek uygulamada Polygon mempool API'sinden çekilecek
        # Şimdilik rastgele değer (0.0 = boş, 1.0 = tam dolu)
        import random
        congestion = random.uniform(0.1, 0.7)  # Normal durumda %10-70 arası
        return congestion
    
    def _select_best_network(self, symbol: str, buy_ex: str, sell_ex: str) -> str:
        """Alternatif ağlar analizi - En iyi ağı seç"""
        # Desteklenen ağlar ve özellikleri
        networks = {
            'POLYGON': {
                'fee': 0.02,  # USDT
                'speed': 2,   # saniye
                'reliability': 0.95
            },
            'TRON': {
                'fee': 0.1,   # USDT
                'speed': 3,   # saniye
                'reliability': 0.90
            },
            'BSC': {
                'fee': 0.05,  # USDT
                'speed': 3,   # saniye
                'reliability': 0.92
            }
        }
        
        # En iyi ağı seç (düşük ücret + hızlı + güvenilir)
        best_network = None
        best_score = float('inf')
        
        for network, specs in networks.items():
            # Skor hesapla (düşük skor = daha iyi)
            score = (specs['fee'] * 100) + (specs['speed'] * 10) + ((1 - specs['reliability']) * 1000)
            
            if score < best_score:
                best_score = score
                best_network = network
        
        return best_network
    
    def _estimate_transfer_time(self, network: str, congestion: float) -> float:
        """Transfer süresi tahmini"""
        base_times = {
            'POLYGON': 2,   # saniye
            'TRON': 3,      # saniye
            'BSC': 3        # saniye
        }
        
        base_time = base_times.get(network, 5)
        
        # Tıkanıklık faktörü (1.0 = normal, 2.0 = 2x yavaş)
        congestion_factor = 1.0 + congestion
        
        return base_time * congestion_factor
    
    def _check_short_term_volatility(self, opp: Dict[str, Any], exchange_data: Dict[str, Any]) -> bool:
        """5. Short-Term Volatilite Kontrolü"""
        symbol = opp['symbol']
        buy_ex = opp['buy_exchange']
        sell_ex = opp['sell_exchange']
        
        # 1-5 dakikalık fiyat değişimi kontrolü
        # Gerçek uygulamada geçmiş fiyat verilerinden hesaplanacak
        # Şimdilik simüle ediyoruz
        
        # Fiyat değişim oranını hesapla
        price_change_pct = self._calculate_price_volatility(symbol, buy_ex, sell_ex, exchange_data)
        
        # 1-5 dakikalık fiyat değişimi ≥ %5 ise işlem başlatma
        if price_change_pct >= 5.0:
            logger.debug(f"    Yüksek volatilite ignore edildi: {symbol} - {price_change_pct:.2f}%")
            return False
        
        # Volatilite bilgisini kaydet
        opp['price_volatility_pct'] = price_change_pct
        
        return True
    
    def _calculate_price_volatility(self, symbol: str, buy_ex: str, sell_ex: str, exchange_data: Dict[str, Any]) -> float:
        """1-5 dakikalık fiyat volatilitesini hesapla"""
        # Gerçek uygulamada geçmiş fiyat verilerinden hesaplanacak
        # Şimdilik rastgele değer (0-10% arası)
        import random
        
        # Normal durumda düşük volatilite
        base_volatility = random.uniform(0.1, 2.0)  # %0.1 - %2.0
        
        # Bazı coinlerde yüksek volatilite simüle et
        high_volatility_coins = ['LTOUSDT', 'DEFIUSDT', 'AERGOUSDT']
        if symbol in high_volatility_coins:
            base_volatility = random.uniform(1.0, 8.0)  # %1.0 - %8.0
        
        return base_volatility
    
    def _get_network_fee(self, network: str) -> float:
        """Ağ bazlı transfer ücreti (kullanıcı önerisi - optimize edildi)"""
        network_fees = {
            'POLYGON': 0.02,   # USDT (en ucuz)
            'TRC20': 0.1,      # USDT (Tron)
            'ARBITRUM': 0.05,  # USDT (Arbitrum One)
            'BSC': 0.05,       # USDT (Binance Smart Chain)
            'ERC20': 3.0       # USDT (Ethereum - çok pahalı, tercih edilmez)
        }
        return network_fees.get(network, 0.3)  # Varsayılan 0.3 USDT (kullanıcı önerisi)
    
    def _get_price(self, exchange_data: Dict[str, Any], exchange: str, symbol: str) -> float:
        """Borsadan coin fiyatını al"""
        try:
            coin_data = exchange_data.get(exchange, {}).get('data', {}).get(symbol, {})
            price = float(coin_data.get('price', 0))
            
            # Sıfır veya negatif fiyatları filtrele
            if price <= 0:
                return None
                
            return price
        except:
            return None
    
    def _display_top_10(self, top_10: List[Dict[str, Any]]):
        """Top 10 fırsatı terminalde göster"""
        logger.info("\n[4] TOP 10 FIRSATLAR (Fiyat Farkı %):")
        logger.info("+----+----------+--------+-------------+--------------+------------+")
        logger.info("| #  | Coin     | Fark % | Buy From    | Sell To      | Buy Price  |")
        logger.info("+----+----------+--------+-------------+--------------+------------+")
        
        for i, opp in enumerate(top_10, 1):
            logger.info(
                f"| {i:<2} | {opp['symbol']:<8} | {opp['price_diff_pct']:>6.2f} | "
                f"{opp['buy_exchange']:<11} | {opp['sell_exchange']:<12} | {opp['buy_price']:>10.4f} |"
            )
        
        logger.info("+----+----------+--------+-------------+--------------+------------+")
    
    def _apply_detailed_filter(self, opportunities: List[Dict[str, Any]], 
                               exchange_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Detaylı filtre: komisyon, transfer, slipaj - Diyagrama göre"""
        logger.info(f"[DEBUG] _apply_detailed_filter başladı - {len(opportunities)} fırsat")
        detailed_opps = []
        
        # 🧮 DİNAMİK FİLTRE SİSTEMİ
        # Fırsat sayısına göre filtreleri otomatik ayarla
        initial_opp_count = len(opportunities)
        
        # Kullanıcının verdiği kurallar (detaylı rehberden)
        TRADE_PORTION = 0.80                # Bakiyenin %80'i kullanılacak
        MIN_TRADE_AMOUNT_USDT = 20          # Minimum işlem tutarı (USDT)
        MIN_LIQUIDITY_24H = 10_000         # 24h hacim en az 10k USD
        MIN_LIQUIDITY_1H = 3_000           # 1h hacim en az 3k USD
        MIN_ORDERBOOK_DEPTH_USD = 5_000    # order book depth en az 5k USD
        NET_PROFIT_THRESHOLD = 0.001        # net kâr >= %0.1 (0.001)
        MIN_PROFIT_USDT = 0.05              # net kâr >= 0.05 USDT
        MAX_SLIPPAGE_PCT = 0.15 / 100       # %0.15
        MAX_TRANSFER_FEE_USDT = 0.30        # Transfer ücreti en fazla 0.3 USDT
        MAX_TRANSFER_TIME_S = 90            # Transfer süresi en fazla 90 saniye
        
        # Kullanıcı kurallarına göre sabit değerler
        volume_24h_min = MIN_LIQUIDITY_24H
        liquidity_min = MIN_ORDERBOOK_DEPTH_USD
        net_profit_threshold_pct = NET_PROFIT_THRESHOLD * 100  # 0.001 -> 0.1%
        net_profit_threshold_usdt = MIN_PROFIT_USDT
        
        logger.info(f"[KULLANICI KURALLARI] Sabit filtreler aktif - {initial_opp_count} fırsat")
        
        logger.info("\n[5] DETAYLI FİLTRE (Komisyon, Transfer, Slipaj):")
        logger.info(f"    Volume 24h min: {volume_24h_min:,.0f} USD")
        logger.info(f"    Likidite min: {liquidity_min:,.0f} USD")
        logger.info(f"    Net kar min: {net_profit_threshold_pct}% / {net_profit_threshold_usdt} USDT")
        
        for i, opp in enumerate(opportunities):
            symbol = opp['symbol']
            logger.info(f"[DEBUG {i+1}/10] {symbol} filtresi başlıyor - price_diff: {opp['price_diff_pct']:.2f}%")
            
            # 1. Likidite Kontrolü (Dinamik) - GEÇİCİ OLARAK DEVRE DIŞI (volume verisi yok)
            # if not self._check_liquidity_dynamic(opp, exchange_data, liquidity_min):
            #     logger.debug(f"    Likidite yetersiz: {opp['symbol']}")
            #     continue
                
            # 2. Hacim Kontrolü (Dinamik) - GEÇİCİ OLARAK DEVRE DIŞI (volume verisi yok)
            # if not self._check_volume_dynamic(opp, exchange_data, volume_24h_min):
            #     logger.debug(f"    Hacim yetersiz: {opp['symbol']}")
            #     continue
                
            # 3. Minimum arbitraj fırsatı: %0.3 (kullanıcı kuralları - daha liberal)
            if opp['price_diff_pct'] < 0.3:
                logger.info(f"[DEBUG {i+1}] {symbol} ELENDİ - Fiyat farkı düşük: {opp['price_diff_pct']:.2f}% < 0.3%")
                continue
            
            logger.info(f"[DEBUG {i+1}] {symbol} geçti - Fiyat farkı yeterli: {opp['price_diff_pct']:.2f}%")
            
            # 4. Transfer Yolu ve Ağ Ücreti Analizi (geçici olarak devre dışı)
            # if not self._check_transfer_path(opp, exchange_data):
            #     continue
            
            # 5. Short-Term Volatilite Kontrolü (geçici olarak devre dışı)
            # if not self._check_short_term_volatility(opp, exchange_data):
            #     continue
            
            # 5.5 Yüksek Spread Doğrulama (geçici olarak devre dışı)
            # is_valid, reason = self.high_spread_validator.validate_high_spread(opp, exchange_data)
            # if not is_valid:
            #     logger.debug(f"[HIGH SPREAD REJECTED] {opp['symbol']}: {reason}")
            #     continue
                
            # 6. Komisyonları al (gerçek API'den çekilecek, şimdilik varsayılan)
            buy_commission = self._get_commission(opp['buy_exchange'])
            sell_commission = self._get_commission(opp['sell_exchange'])
            
            # 6. Transfer ücreti (seçilen ağa göre)
            best_network = opp.get('best_network', 'POLYGON')
            transfer_fee_usdt = self._get_network_fee(best_network)
            logger.info(f"[DEBUG {i+1}] {symbol} - Transfer ücreti: {transfer_fee_usdt:.2f} USDT ({best_network})")
            
            # 6.0 Transfer ücreti kontrolü (kullanıcı kuralları - MAX_TRANSFER_FEE_USDT)
            if transfer_fee_usdt > MAX_TRANSFER_FEE_USDT:
                logger.info(f"[DEBUG {i+1}] {symbol} ELENDİ - Transfer ücreti yüksek: {transfer_fee_usdt:.2f} USDT > {MAX_TRANSFER_FEE_USDT} USDT")
                continue
            
            # 6.1 Transfer süresi sınırı kontrolü (kullanıcı kuralları - MAX_TRANSFER_TIME_S)
            estimated_transfer_time = opp.get('estimated_transfer_time', 60)  # varsayılan 60 saniye
            if estimated_transfer_time > MAX_TRANSFER_TIME_S:
                logger.info(f"[DEBUG {i+1}] {symbol} ELENDİ - Uzun transfer süresi: {estimated_transfer_time}s > {MAX_TRANSFER_TIME_S}s")
                continue
            
            # 6. Slipaj tahmini (order book + emir büyüklüğü)
            slippage_pct = self._estimate_slippage(opp, exchange_data)
            logger.info(f"[DEBUG {i+1}] {symbol} - Slipaj tahmini: {slippage_pct:.2f}%")
            
            # 6.5 Slipaj toleransı kontrolü (kullanıcı kuralları - MAX_SLIPPAGE_PCT)
            if slippage_pct > MAX_SLIPPAGE_PCT * 100:  # 0.15/100 -> 0.15%
                logger.info(f"[DEBUG {i+1}] {symbol} ELENDİ - Yüksek slipaj: {slippage_pct:.2f}% > {MAX_SLIPPAGE_PCT*100}%")
                continue
            
            # 7. Net kar hesapla - Kullanıcı kurallarına göre bakiye bazlı hesaplama
            # Kullanıcı: Toplam 150 USDT bakiye (50+50+50), trade için 40 USDT kullanılacak
            buy_exchange = opp['buy_exchange']
            # Manuel bakiye ayarlama - her borsada 50 USDT var
            available_balance = 50.0  # Her borsada 50 USDT bakiye
            usable_usdt = 40.0  # Trade için 40 USDT kullanılacak
            logger.info(f"[DEBUG {i+1}] {symbol} - Manuel bakiye: {available_balance:.2f} USDT, Trade amount: {usable_usdt:.2f} USDT")
            
            # Minimum işlem kontrolü (kullanıcı kuralları - MIN_TRADE_AMOUNT_USDT)
            if usable_usdt < MIN_TRADE_AMOUNT_USDT:
                logger.info(f"[DEBUG {i+1}] {symbol} ELENDİ - Yetersiz bakiye: {usable_usdt:.2f} USDT < {MIN_TRADE_AMOUNT_USDT} USDT")
                continue
            
            # Trade amount - kullanıcı belirttiği: 40 USDT
            trade_amount = usable_usdt  # 40 USDT
            logger.info(f"[DEBUG {i+1}] {symbol} - Trade amount: {trade_amount:.2f} USDT")
            
            # Çok düşük fiyatlı coinler için miktar sınırı
            buy_price = opp['buy_price']
            if buy_price < 0.001:  # Çok düşük fiyatlı coinler
                # Bu coinler için maksimum 100,000 coin al
                max_coins = 100000
                max_usdt_amount = max_coins * buy_price
                if max_usdt_amount < trade_amount:
                    trade_amount = max_usdt_amount
                    logger.info(f"[DEBUG {i+1}] {symbol} - Düşük fiyatlı coin için trade_amount düşürüldü: {trade_amount:.2f} USDT")
            
            # Debug: trade_amount değerini kontrol et
            logger.info(f"[DEBUG] {opp['symbol']} için trade_amount: {trade_amount:.2f} USDT (balance: {available_balance:.2f}, usable: {usable_usdt:.2f})")
            
            # DOĞRU KAR HESAPLAMA (Komisyon ve Slipaj Dahil):
            # 1. Efektif alış fiyatı (komisyon + slipaj dahil)
            buy_price = opp['buy_price']
            sell_price = opp['sell_price']
            
            buy_fee_rate = buy_commission / 100  # %0.1 -> 0.001
            sell_fee_rate = sell_commission / 100
            slippage_rate = slippage_pct / 100
            
            buy_effective_price = buy_price * (1 + buy_fee_rate + slippage_rate)
            
            # 2. Bu miktar USDT ile kaç coin alabiliriz (komisyon dahil)
            coins_bought = trade_amount / buy_effective_price
            
            # 3. Efektif satış fiyatı (komisyon + slipaj dahil)
            sell_effective_price = sell_price * (1 - sell_fee_rate - slippage_rate)
            
            # 4. Satış geliri (efektif fiyat ile)
            gross_sell_usdt = coins_bought * sell_effective_price
            
            # 5. Toplam alış maliyeti
            total_buy_usdt = trade_amount
            
            # 6. Net kar = satış geliri - alış maliyeti - transfer ücreti
            net_profit_usdt = gross_sell_usdt - total_buy_usdt - transfer_fee_usdt
            net_profit_pct = (net_profit_usdt / total_buy_usdt) * 100
            
            # 8. Net kâr kontrolü (Dinamik threshold)
            logger.info(f"[DEBUG {i+1}] {symbol} - Net kar: {net_profit_usdt:.3f} USDT ({net_profit_pct:.3f}%)")
            if net_profit_pct < net_profit_threshold_pct:
                logger.info(f"[DEBUG {i+1}] {symbol} ELENDİ - Net kar yetersiz: {net_profit_pct:.3f}% < {net_profit_threshold_pct}%")
                continue
            
            opp['buy_commission'] = buy_commission
            opp['sell_commission'] = sell_commission
            opp['transfer_fee_usdt'] = transfer_fee_usdt
            opp['slippage_pct'] = slippage_pct
            opp['net_profit_pct'] = net_profit_pct
            opp['net_profit_usdt'] = net_profit_usdt
            opp['trade_amount'] = trade_amount  # USDT değeri
            opp['amount'] = coins_bought  # order_executor.py için - coin miktarı
            opp['best_network'] = best_network
            opp['estimated_transfer_time'] = opp.get('estimated_transfer_time', 0)
            opp['network_congestion'] = opp.get('network_congestion', 0)
            opp['price_volatility_pct'] = opp.get('price_volatility_pct', 0)
            
            # Net kar pozitifse ekle (Dinamik threshold)
            if net_profit_usdt > net_profit_threshold_usdt:
                logger.info(f"[DEBUG {i+1}] {symbol} ✅ KABUL EDİLDİ - Net kar: {net_profit_usdt:.3f} USDT > {net_profit_threshold_usdt} USDT")
                detailed_opps.append(opp)
            else:
                logger.info(f"[DEBUG {i+1}] {symbol} ELENDİ - Net kar USDT yetersiz: {net_profit_usdt:.3f} USDT < {net_profit_threshold_usdt} USDT")
                
                # Terminalde göster
                logger.info(f"\n    {opp['symbol']}:")
                logger.info(f"      Fiyat Farkı: {opp['price_diff_pct']:.3f}%")
                logger.info(f"      Alış Komisyon ({opp['buy_exchange']}): {buy_commission:.2f}%")
                logger.info(f"      Satış Komisyon ({opp['sell_exchange']}): {sell_commission:.2f}%")
                logger.info(f"      Transfer Ücret: {transfer_fee_usdt:.2f} USDT")
                logger.info(f"      Slipaj: {slippage_pct:.2f}%")
                logger.info(f"      İşlem Miktarı: {trade_amount} USDT")
                logger.info(f"      En İyi Ağ: {best_network}")
                logger.info(f"      Transfer Süresi: {opp.get('estimated_transfer_time', 0):.1f}s")
                logger.info(f"      Ağ Tıkanıklığı: {opp.get('network_congestion', 0):.1%}")
                logger.info(f"      Volatilite: {opp.get('price_volatility_pct', 0):.2f}%")
                logger.info(f"      ─────────────────────────────")
                logger.info(f"      NET KAR: {net_profit_usdt:.2f} USDT ({net_profit_pct:.3f}%) ✅")
        
        return detailed_opps
    
    def _check_liquidity(self, opp: Dict[str, Any], exchange_data: Dict[str, Any]) -> bool:
        """Likidite kontrolü - Statik (eski metod)"""
        return self._check_liquidity_dynamic(opp, exchange_data, 5000.0)
    
    def _check_liquidity_dynamic(self, opp: Dict[str, Any], exchange_data: Dict[str, Any], min_volume: float) -> bool:
        """Likidite kontrolü - Dinamik threshold ile"""
        try:
            # Basit likidite kontrolü - volume bazlı
            symbol = opp['symbol']
            buy_ex = opp['buy_exchange']
            sell_ex = opp['sell_exchange']
            
            # Her iki borsadan da volume kontrol et
            buy_volume = exchange_data.get(buy_ex, {}).get('data', {}).get(symbol, {}).get('volume', 0)
            sell_volume = exchange_data.get(sell_ex, {}).get('data', {}).get(symbol, {}).get('volume', 0)
            
            return buy_volume >= min_volume and sell_volume >= min_volume
        except:
            return False
    
    def _check_volume(self, opp: Dict[str, Any], exchange_data: Dict[str, Any]) -> bool:
        """Hacim kontrolü - Statik (eski metod)"""
        return self._check_volume_dynamic(opp, exchange_data, 20000.0)
    
    def _check_volume_dynamic(self, opp: Dict[str, Any], exchange_data: Dict[str, Any], min_24h_volume: float) -> bool:
        """Hacim kontrolü - Dinamik threshold ile"""
        try:
            symbol = opp['symbol']
            buy_ex = opp['buy_exchange']
            sell_ex = opp['sell_exchange']
            
            # 24h volume kontrol et
            buy_volume = exchange_data.get(buy_ex, {}).get('data', {}).get(symbol, {}).get('volume', 0)
            sell_volume = exchange_data.get(sell_ex, {}).get('data', {}).get(symbol, {}).get('volume', 0)
            
            return buy_volume >= min_24h_volume and sell_volume >= min_24h_volume
        except:
            return False
    
    def _estimate_slippage(self, opp: Dict[str, Any], exchange_data: Dict[str, Any]) -> float:
        """Slipaj tahmini - order book depth + emir büyüklüğü"""
        try:
            # Basit slipaj tahmini
            symbol = opp['symbol']
            trade_amount = 40.0  # USDT
            
            # Volume'a göre slipaj tahmini
            buy_volume = exchange_data.get(opp['buy_exchange'], {}).get('data', {}).get(symbol, {}).get('volume', 0)
            sell_volume = exchange_data.get(opp['sell_exchange'], {}).get('data', {}).get(symbol, {}).get('volume', 0)
            
            # Düşük volume = yüksek slipaj
            avg_volume = (buy_volume + sell_volume) / 2
            if avg_volume < 100000:  # 100k USD altı
                return 0.3  # %0.3
            elif avg_volume < 500000:  # 500k USD altı
                return 0.15  # %0.15
            else:
                return 0.05  # %0.05
        except:
            return 0.1  # Varsayılan %0.1
    
    def _get_commission(self, exchange: str) -> float:
        """Borsa komisyonu (gerçek API'den çekilecek)"""
        commissions = {
            'binance': 0.10,  # %0.10
            'kucoin': 0.15,   # %0.15
            # OKX kaldırıldı
        }
        return commissions.get(exchange, 0.10)
    
    def _get_transfer_fee(self, symbol: str) -> float:
        """Transfer ücreti USDT cinsinden (gerçek API'den çekilecek)"""
        # Gerçekçi transfer ücretleri (USDT cinsinden)
        fees = {
            'XRPUSDT': 0.02,    # XRP düşük fee
            'TRXUSDT': 0.01,    # TRX çok düşük fee
            'DOGEUSDT': 0.05,   # DOGE orta fee
            'ADAUSDT': 0.02,    # ADA düşük fee
            'XLMUSDT': 0.01,    # XLM çok düşük fee
            'LTCUSDT': 0.001,   # LTC çok düşük fee
            'LINKUSDT': 0.05,   # LINK orta fee
            'DOTUSDT': 0.05,    # DOT orta fee
            'ATOMUSDT': 0.01,   # ATOM düşük fee
            'NEARUSDT': 0.01,   # NEAR düşük fee
            'BTCUSDT': 0.0005,  # BTC çok düşük fee
            'ETHUSDT': 0.005,   # ETH düşük fee
            'BNBUSDT': 0.0005,  # BNB çok düşük fee
            'SOLUSDT': 0.01,    # SOL düşük fee
            'AVAXUSDT': 0.01,   # AVAX düşük fee
        }
        return fees.get(symbol, 0.02)  # Varsayılan 0.02 USDT
    
    def _display_top_3(self, top_3: List[Dict[str, Any]]):
        """Top 3 fırsatı terminalde göster"""
        logger.info("\n[6] EN İYİ 3 FIRSAT SEÇİLDİ:")
        
        for i, opp in enumerate(top_3, 1):
            net_usdt = opp.get('net_profit_usdt', 0)
            net_pct = opp.get('net_profit_pct', 0)
            logger.info(f"    ✅ {i}. {opp['symbol']}: {net_usdt:.2f} USDT ({net_pct:.3f}%) net kar")
    
    def display_balances_before(self):
        """İşlem öncesi bakiyeleri göster"""
        logger.info("\n[7] İŞLEM ÖNCESİ BAKİYE:")
        logger.info(f"    Binance: {self.balances['binance']:.2f} USDT")
        logger.info(f"    KuCoin: {self.balances['kucoin']:.2f} USDT")
        logger.info(f"    ─────────────────────────────")
        total = sum(self.balances.values())
        logger.info(f"    TOPLAM: {total:.2f} USDT")
    
    def execute_opportunities(self, opportunities: List[Dict[str, Any]]) -> Dict[str, float]:
        """Fırsatları execute et (simulated)"""
        logger.info("\n[8] İŞLEMLER YAPILIYOR...")
        
        total_profit = 0
        
        for i, opp in enumerate(opportunities, 1):
            trade_amount = self.trade_amount  # 200 USDT (optimize edilmiş)
            
            # Buy
            buy_qty = trade_amount / opp['buy_price']
            logger.info(f"\n    İŞLEM {i}/{len(opportunities)}: {opp['symbol']}")
            logger.info(f"    ├─ Buy: {trade_amount} USDT @ {opp['buy_exchange']} ({opp['buy_price']:.4f}) → {buy_qty:.2f} {opp['symbol'][:-4]}")
            
            # Transfer
            transfer_time = "30s"  # Varsayılan
            logger.info(f"    ├─ Transfer: {buy_qty:.2f} {opp['symbol'][:-4]} → {opp['sell_exchange']} ({transfer_time}, {opp['transfer_fee_usdt']:.2f} USDT)")
            
            # Sell
            sell_qty = buy_qty * (1 - opp['transfer_fee_pct'] / 100)
            sell_usdt = sell_qty * opp['sell_price']
            profit = sell_usdt - trade_amount
            
            logger.info(f"    ├─ Sell: {sell_qty:.2f} {opp['symbol'][:-4]} @ {opp['sell_exchange']} ({opp['sell_price']:.4f}) → {sell_usdt:.2f} USDT")
            logger.info(f"    └─ NET KAR: {profit:+.2f} USDT ({opp['net_profit_pct']:.2f}%) ✅")
            
            # Bakiyeleri güncelle
            self.balances[opp['buy_exchange']] -= trade_amount
            self.balances[opp['sell_exchange']] += sell_usdt
            
            total_profit += profit
            
            # İstatistikleri güncelle
            self.total_trades += 1
            if profit > 0:
                self.successful_trades += 1
            self.total_profit_usdt += profit
            
            # Trade history'ye ekle
            self.trade_history.append({
                'timestamp': datetime.now().isoformat(),
                'symbol': opp['symbol'],
                'buy_exchange': opp['buy_exchange'],
                'sell_exchange': opp['sell_exchange'],
                'trade_amount': trade_amount,
                'profit_usdt': profit,
                'profit_pct': opp['net_profit_pct']
            })
        
        return {'total_profit': total_profit}
    
    def display_balances_after(self, initial_balances: Dict[str, float]):
        """İşlem sonrası bakiyeleri göster"""
        logger.info("\n[9] İŞLEM SONRASI BAKİYE:")
        
        for exchange in ['binance', 'kucoin']:
            current = self.balances[exchange]
            initial = initial_balances[exchange]
            diff = current - initial
            logger.info(f"    {exchange.capitalize()}: {current:.2f} USDT ({diff:+.2f})")
        
        logger.info(f"    ─────────────────────────────")
        total_current = sum(self.balances.values())
        total_initial = sum(initial_balances.values())
        total_diff = total_current - total_initial
        total_pct = (total_diff / total_initial) * 100
        
        logger.info(f"    TOPLAM: {total_current:.2f} USDT ({total_diff:+.2f})")
        logger.info(f"\n    TOPLAM NET KAR: {total_diff:+.2f} USDT ({total_pct:+.3f}%)")
        
        logger.info("\n" + "="*60)
        logger.info("DÖNGÜ TAMAMLANDI - 5 SANİYE SONRA YENİ TARAMA")
        logger.info("="*60 + "\n")
    
    def display_final_report(self):
        """Bot durdurulduğunda final rapor göster"""
        logger.info("\n" + "="*60)
        logger.info("BOT DURDURULDU - FINAL RAPOR")
        logger.info("="*60)
        
        # Genel istatistikler
        logger.info("\n📊 GENEL İSTATİSTİKLER:")
        logger.info(f"    Toplam İşlem: {self.total_trades}")
        logger.info(f"    Başarılı İşlem: {self.successful_trades}")
        success_rate = (self.successful_trades / self.total_trades * 100) if self.total_trades > 0 else 0
        logger.info(f"    Başarı Oranı: {success_rate:.1f}%")
        logger.info(f"    Toplam Net Kar: {self.total_profit_usdt:+.2f} USDT")
        
        # Güncel bakiyeler
        logger.info("\n💰 GÜNCEL BAKİYELER:")
        for exchange, balance in self.balances.items():
            # Gerçek başlangıç bakiyelerini kullan (50 USDT her borsa için)
            initial = 50.0 if exchange in ['binance', 'kucoin', 'bybit'] else 0.0
            diff = balance - initial
            logger.info(f"    {exchange.capitalize()}: {balance:.2f} USDT ({diff:+.2f})")
        
        total_balance = sum(self.balances.values())
        initial_total = 150.0  # Gerçek başlangıç: 50 + 50 + 50 = 150 USDT
        total_diff = total_balance - initial_total
        total_roi = (total_diff / initial_total) * 100 if initial_total > 0 else 0.0
        
        logger.info(f"    ─────────────────────────────")
        logger.info(f"    TOPLAM: {total_balance:.2f} USDT ({total_diff:+.2f})")
        logger.info(f"    ROI: {total_roi:+.3f}%")
        
        # İşlem geçmişi
        if self.trade_history:
            logger.info("\n📋 İŞLEM GEÇMİŞİ (Son 10):")
            for i, trade in enumerate(self.trade_history[-10:], 1):
                logger.info(
                    f"    {i}. {trade['symbol']}: {trade['buy_exchange']} → {trade['sell_exchange']} | "
                    f"{trade['profit_usdt']:+.2f} USDT ({trade['profit_pct']:.2f}%)"
                )
        
        # En karlı işlemler
        if self.trade_history:
            sorted_trades = sorted(self.trade_history, key=lambda x: x['profit_usdt'], reverse=True)
            logger.info("\n🏆 EN KARLI 3 İŞLEM:")
            for i, trade in enumerate(sorted_trades[:3], 1):
                logger.info(
                    f"    {i}. {trade['symbol']}: {trade['profit_usdt']:+.2f} USDT ({trade['profit_pct']:.2f}%)"
                )
        
        # Performans metrikleri
        if self.total_trades > 0:
            avg_profit = self.total_profit_usdt / self.total_trades
            logger.info("\n📈 PERFORMANS METRİKLERİ:")
            logger.info(f"    Ortalama Kar/İşlem: {avg_profit:.2f} USDT")
            logger.info(f"    Toplam İşlem Hacmi: {self.total_trades * self.trade_amount} USDT")
        
        logger.info("\n" + "="*60)
        logger.info("SİSTEM DURDURULDU")
        logger.info("="*60 + "\n")

