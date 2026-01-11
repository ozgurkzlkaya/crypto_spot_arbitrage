"""
Scanner Module - Piyasa Tarama Modülü

Bu modül tüm borsalardan fiyat ve order book verilerini çeker.
Ana görevi arbitraj fırsatlarını bulmak için gerekli verileri toplamaktır.

Kullanım:
    scanner = Scanner(config, connectors)
    scan_result = await scanner.scan_all_pairs()
"""

import asyncio
import aiohttp
import logging
from typing import Dict, List, Any
from datetime import datetime
from collections import defaultdict

logger = logging.getLogger(__name__)

class Scanner:
    """
    Piyasa tarama sınıfı
    
    Tüm borsalardan fiyat verilerini paralel olarak çeker ve
    ortak coin'leri tespit eder.
    """
    
    def __init__(self, config, connectors):
        """
        Scanner'ı başlat
        
        Args:
            config: Konfigürasyon dictionary'si (config.yaml içeriği)
            connectors: Borsa connector'larının dictionary'si
                       Örnek: {'binance': BinanceConnector(), 'kucoin': KuCoinConnector()}
        
        Özellikler:
            - stablecoins: Stablecoin listesi (USDT, USDC, vb.) - arbitraj için kullanılmaz
            - scan_interval: Tarama aralığı (saniye cinsinden, default: 0.5s)
            - common_symbols: Tüm borsalarda ortak olan coin çiftleri
            - last_scan_time: Son tarama süresi
        """
        self.config = config
        self.connectors = connectors
        # Stablecoin listesi - arbitraj için kullanılmaz çünkü fiyat farkı çok küçük
        self.stablecoins = config.get('trading', {}).get('stablecoins', ['USDT', 'USDC', 'BUSD', 'DAI'])
        # Tarama aralığı - config'den alınır (milisaniye -> saniye)
        self.scan_interval = config.get('execution', {}).get('scan_interval_ms', 500) / 1000.0
        # Ortak semboller - ilk taramada belirlenir
        self.common_symbols = None
        # Son tarama süresi (performans metrikleri için)
        self.last_scan_time = 0
        
        # Performans optimizasyonu: Batch processing ve rate limiting
        self.batch_size = config.get('execution', {}).get('batch_size', 50)  # Her batch'te 50 coin
        self.max_concurrent = config.get('execution', {}).get('max_concurrent_requests', 100)  # Maksimum eşzamanlı istek
        self.semaphore = asyncio.Semaphore(self.max_concurrent)
        
        # Volume filtreleme kriterleri
        self.min_volume_24h_usdt = config.get('trading', {}).get('min_volume_24h_usdt', 10_000_000)  # 10M USD
        
    async def fetch_all_symbols(self):
        """
        Tüm borsalardan sembolleri çek ve ortak olanları bul
        
        Bu fonksiyon:
        1. Her borsadan mevcut coin çiftlerini çeker
        2. Stablecoin'leri filtreler (arbitraj için uygun değil)
        3. Tüm borsalarda ortak olan coin çiftlerini bulur
        
        Returns:
            List[str]: Ortak coin çiftlerinin listesi (örn: ['BTCUSDT', 'ETHUSDT', ...])
        
        Örnek:
            symbols = await scanner.fetch_all_symbols()
            # ['BTCUSDT', 'ETHUSDT', 'BNBUSDT', ...]
        """
        try:
            symbols_by_exchange = {}
            
            # Her borsadan sembolleri çek
            for exchange_name, connector in self.connectors.items():
                try:
                    # Borsanın desteklediği tüm coin çiftlerini al
                    symbols = await connector.get_symbols()
                    
                    # Stablecoin'leri filtrele (fiyat farkı çok küçük olduğu için arbitraj yapılamaz)
                    filtered = [s for s in symbols if not any(stable in s for stable in self.stablecoins)]
                    symbols_by_exchange[exchange_name] = set(filtered)
                    logger.debug(f"[Scanner] {exchange_name}: {len(filtered)} symbols")
                    
                except Exception as e:
                    # Bir borsada hata olursa, diğerlerine devam et
                    logger.error(f"[Scanner] Error fetching symbols from {exchange_name}: {e}")
                    symbols_by_exchange[exchange_name] = set()
            
            # Kesişim kümesini bul (tüm borsalarda ortak olan coin çiftleri)
            # Arbitraj için coin çiftinin tüm borsalarda olması gerekir
            if symbols_by_exchange:
                # Set.intersection() ile ortak elemanları bul
                self.common_symbols = set.intersection(*symbols_by_exchange.values())
                logger.info(f"[Scanner] Found {len(self.common_symbols)} common symbols across exchanges")
            else:
                self.common_symbols = set()
                
            return list(self.common_symbols)
            
        except Exception as e:
            logger.error(f"[Scanner] Error in fetch_all_symbols: {e}")
            return []
    
    async def get_prices(self, symbols: List[str] = None) -> Dict[str, Dict[str, Any]]:
        """
        Belirtilen coin çiftleri için tüm borsalardan güncel fiyatları çek
        
        Bu fonksiyon:
        1. Tüm borsalardan paralel olarak fiyat verilerini çeker (asenkron)
        2. Verileri sembol ve borsa bazında organize eder
        3. Her coin çifti için bid, ask, volume bilgilerini döner
        
        Args:
            symbols: Coin çiftlerinin listesi (None ise tüm ortak semboller kullanılır)
                    Örnek: ['BTCUSDT', 'ETHUSDT']
        
        Returns:
            Dict[str, Dict[str, Dict]]: İç içe dictionary yapısı
                {
                    'BTCUSDT': {
                        'binance': {
                            'bid': 43500.0,      # Alış fiyatı
                            'ask': 43501.0,      # Satış fiyatı
                            'last': 43500.5,     # Son işlem fiyatı
                            'volume': 1234.56,   # 24h işlem hacmi
                            'timestamp': '2024-01-01T12:00:00'
                        },
                        'kucoin': {
                            'bid': 43498.0,
                            'ask': 43499.0,
                            ...
                        }
                    },
                    'ETHUSDT': { ... }
                }
        
        Not:
            - Tüm fiyat çekme işlemleri paralel yapılır (hız için)
            - Bir borsa/bir coin'de hata olsa bile diğerleri çalışmaya devam eder
        """
        # Eğer sembol listesi verilmemişse, ortak sembolleri kullan
        if symbols is None:
            # İlk kez çağrılıyorsa, ortak sembolleri çek
            if self.common_symbols is None:
                await self.fetch_all_symbols()
            symbols = list(self.common_symbols)
        
        prices = {}
        
        # Batch processing ile performans optimizasyonu
        # Semaphore ile rate limiting - çok fazla eşzamanlı istek yapmayı önle
        tasks = []
        for exchange_name, connector in self.connectors.items():
            for symbol in symbols:
                # Her coin çifti için her borsadan fiyat çekme görevi oluştur (semaphore ile)
                tasks.append(self._fetch_single_price_with_limit(exchange_name, connector, symbol))
        
        # Batch'ler halinde işle (tüm istekleri aynı anda yapma)
        batch_tasks = []
        for i in range(0, len(tasks), self.batch_size):
            batch = tasks[i:i + self.batch_size]
            batch_tasks.append(batch)
        
        # Batch'leri sırayla işle ama her batch içinde paralel çalıştır
        all_results = []
        for batch in batch_tasks:
            # Her batch'i paralel çalıştır
            batch_results = await asyncio.gather(*batch, return_exceptions=True)
            all_results.extend(batch_results)
        
        results = all_results
        
        # Sonuçları organize et
        for result in results:
            # Hata durumunda log'la ve devam et
            if isinstance(result, Exception):
                logger.debug(f"[Scanner] Price fetch error: {result}")
                continue
            
            # Başarılı sonuç varsa, veriyi organize et
            if result:
                exchange, symbol, price_data = result
                # İlk kez görülen coin çifti için dictionary oluştur
                if symbol not in prices:
                    prices[symbol] = {}
                # Borsa verilerini ekle
                prices[symbol][exchange] = price_data
        
        logger.info(f"[Scanner] Fetched prices for {len(prices)} symbols across {len(self.connectors)} exchanges")
        
        # Volume filtreleme uygula (24h volume > 10M USD)
        filtered_prices = self._filter_by_volume(prices)
        logger.info(f"[Scanner] Volume filtered: {len(prices)} -> {len(filtered_prices)} symbols (min: ${self.min_volume_24h_usdt:,.0f})")
        
        return filtered_prices
    
    async def _fetch_single_price_with_limit(self, exchange_name: str, connector, symbol: str):
        """Semaphore ile rate limited fiyat çekme"""
        async with self.semaphore:
            return await self._fetch_single_price(exchange_name, connector, symbol)
    
    def _filter_by_volume(self, prices: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """
        Volume filtreleme - 24h volume > min_volume_24h_usdt olanları tut
        
        En az bir borsada minimum volume'ü geçen coin'ler tutulur
        """
        filtered = {}
        
        for symbol, exchange_prices in prices.items():
            # En yüksek volume'ü bul (herhangi bir borsadan)
            max_volume = 0.0
            
            for exchange_name, price_data in exchange_prices.items():
                volume = price_data.get('volume', 0.0)
                if isinstance(volume, (int, float)):
                    max_volume = max(max_volume, float(volume))
            
            # Minimum volume eşiğini geçen coin'leri tut
            if max_volume >= self.min_volume_24h_usdt:
                filtered[symbol] = exchange_prices
        
        return filtered
    
    async def _fetch_single_price(self, exchange_name: str, connector, symbol: str):
        """
        Tek bir coin çifti için tek bir borsadan fiyat çek (yardımcı fonksiyon)
        
        Bu fonksiyon get_prices() tarafından paralel olarak çağrılır.
        Her borsa için her coin çifti için ayrı ayrı çalışır.
        
        Args:
            exchange_name: Borsa adı (örn: 'binance', 'kucoin')
            connector: Borsa connector instance'ı
            symbol: Coin çifti (örn: 'BTCUSDT')
        
        Returns:
            Tuple[str, str, Dict] veya None:
                - (exchange_name, symbol, price_data) başarılı ise
                - None hata durumunda
        
        Örnek Dönüş:
            ('binance', 'BTCUSDT', {
                'bid': 43500.0,
                'ask': 43501.0,
                'last': 43500.5,
                'volume': 1234.56,
                'timestamp': '2024-01-01T12:00:00'
            })
        """
        try:
            # Önce ticker'dan bid/ask al (daha hızlı - tüm connector'lar artık bid/ask döndürüyor)
            ticker = await connector.get_ticker(symbol)
            
            # None ve error kontrolü
            if ticker is None:
                logger.debug(f"[Scanner] Ticker None for {symbol} from {exchange_name}")
                ticker = None
            elif isinstance(ticker, dict) and ticker.get('error'):
                logger.debug(f"[Scanner] Ticker error for {symbol} from {exchange_name}: {ticker.get('error')}")
                ticker = None
            
            if ticker and isinstance(ticker, dict):
                # Ticker'dan bid/ask bilgilerini al
                bid_price = 0.0
                ask_price = 0.0
                last_price = 0.0
                volume = 0.0
                
                # Bid/ask fiyatlarını al (tüm connector'lar artık bu formatı destekliyor)
                if 'bid' in ticker:
                    bid_price = float(ticker['bid'])
                elif 'bidPrice' in ticker:
                    bid_price = float(ticker['bidPrice'])
                
                if 'ask' in ticker:
                    ask_price = float(ticker['ask'])
                elif 'askPrice' in ticker:
                    ask_price = float(ticker['askPrice'])
                
                # Last price
                if 'last' in ticker:
                    last_price = float(ticker['last'])
                elif 'lastPrice' in ticker:
                    last_price = float(ticker['lastPrice'])
                elif 'price' in ticker:
                    last_price = float(ticker['price'])
                
                # Volume
                if 'volume' in ticker:
                    volume = float(ticker['volume'])
                elif 'volume24h' in ticker:
                    volume = float(ticker['volume24h'])
                
                # Eğer bid/ask yoksa, last price'dan tahmin et
                if bid_price == 0 and last_price > 0:
                    bid_price = last_price * 0.9999  # %0.01 spread tahmini
                if ask_price == 0 and last_price > 0:
                    ask_price = last_price * 1.0001  # %0.01 spread tahmini
                
                # Eğer hala fiyat yoksa, None döndür
                if bid_price == 0 and ask_price == 0 and last_price == 0:
                    logger.debug(f"[Scanner] No valid price data for {symbol} from {exchange_name}")
                    return None
                
                # Orderbook depth ve price impact hesaplamalarını ekle
                orderbook_depth = None
                price_impact_01 = None
                price_impact_05 = None
                price_impact_10 = None
                
                try:
                    # Orderbook çek (ilk 20 kademe - depth için)
                    orderbook = await connector.get_order_book(symbol, limit=20)
                    if orderbook:
                        orderbook_depth = self._calculate_orderbook_depth(orderbook)
                        # Price impact hesapla (0.1%, 0.5%, 1.0% miktarlar için)
                        mid_price = (bid_price + ask_price) / 2
                        price_impact_01 = self._calculate_price_impact(orderbook, mid_price, 0.001)  # 0.1%
                        price_impact_05 = self._calculate_price_impact(orderbook, mid_price, 0.005)  # 0.5%
                        price_impact_10 = self._calculate_price_impact(orderbook, mid_price, 0.010)  # 1.0%
                except Exception as e:
                    logger.debug(f"[Scanner] Orderbook depth/impact hesaplama hatası ({symbol}, {exchange_name}): {e}")
                
                return (exchange_name, symbol, {
                    'bid': bid_price,
                    'ask': ask_price,
                    'last': last_price if last_price > 0 else (bid_price + ask_price) / 2,
                    'volume': volume,
                    'timestamp': datetime.now().isoformat(),
                    'orderbook_depth_usdt': orderbook_depth,
                    'price_impact_01_pct': price_impact_01,
                    'price_impact_05_pct': price_impact_05,
                    'price_impact_10_pct': price_impact_10
                })
            else:
                # Ticker başarısız olursa, orderbook'a düş (fallback)
                logger.debug(f"[Scanner] Ticker failed for {symbol} from {exchange_name}, trying orderbook...")
                orderbook = await connector.get_order_book(symbol, limit=1)
                
                if orderbook and 'bids' in orderbook and 'asks' in orderbook:
                    bids = orderbook.get('bids', [])
                    asks = orderbook.get('asks', [])
                    
                    bid_price = 0.0
                    ask_price = 0.0
                    
                    if bids and len(bids) > 0:
                        bid_val = bids[0]
                        if isinstance(bid_val, list) and len(bid_val) > 0:
                            bid_price = float(bid_val[0])
                    
                    if asks and len(asks) > 0:
                        ask_val = asks[0]
                        if isinstance(ask_val, list) and len(ask_val) > 0:
                            ask_price = float(ask_val[0])
                    
                    if bid_price > 0 and ask_price > 0:
                        # Orderbook depth ve price impact hesapla
                        orderbook_depth = self._calculate_orderbook_depth(orderbook)
                        mid_price = (bid_price + ask_price) / 2
                        price_impact_01 = self._calculate_price_impact(orderbook, mid_price, 0.001)
                        price_impact_05 = self._calculate_price_impact(orderbook, mid_price, 0.005)
                        price_impact_10 = self._calculate_price_impact(orderbook, mid_price, 0.010)
                        
                        return (exchange_name, symbol, {
                            'bid': bid_price,
                            'ask': ask_price,
                            'last': (bid_price + ask_price) / 2,
                            'volume': 0.0,
                            'timestamp': datetime.now().isoformat(),
                            'orderbook_depth_usdt': orderbook_depth,
                            'price_impact_01_pct': price_impact_01,
                            'price_impact_05_pct': price_impact_05,
                            'price_impact_10_pct': price_impact_10
                        })
                
        except Exception as e:
            # Hata durumunda None döner (üst seviye fonksiyon bunu handle eder)
            logger.debug(f"[Scanner] Error fetching {symbol} from {exchange_name}: {e}")
        
        return None
    
    async def get_orderbook(self, exchange_name: str, symbol: str, depth: int = 5) -> Dict[str, Any]:
        """
        Belirli bir borsa ve coin çifti için order book (emir defteri) verilerini çek
        
        Order book, piyasadaki tüm alış ve satış emirlerinin listesidir.
        Bu veri likidite kontrolü için kullanılır (yeterli emir var mı?).
        
        Args:
            exchange_name: Borsa adı (örn: 'binance')
            symbol: Coin çifti (örn: 'BTCUSDT')
            depth: Çekilecek emir derinliği (default: 5)
                  Örnek: depth=5 -> en iyi 5 alış ve 5 satış emri
        
        Returns:
            Dict[str, Any] veya None:
                {
                    'bids': [        # Alış emirleri (fiyat, miktar çiftleri)
                        [43500.0, 0.5],   # 43500$'dan 0.5 BTC almak isteyen
                        [43499.0, 1.2],   # 43499$'dan 1.2 BTC almak isteyen
                        ...
                    ],
                    'asks': [        # Satış emirleri
                        [43501.0, 0.3],   # 43501$'dan 0.3 BTC satmak isteyen
                        [43502.0, 0.8],   # 43502$'dan 0.8 BTC satmak isteyen
                        ...
                    ],
                    'timestamp': '2024-01-01T12:00:00'
                }
        
        Kullanım:
            orderbook = await scanner.get_orderbook('binance', 'BTCUSDT', depth=10)
            # Likidite kontrolü: Toplam bid/ask volume'ü hesapla
        """
        try:
            # Borsa connector'ını al
            connector = self.connectors.get(exchange_name)
            if not connector:
                logger.warning(f"[Scanner] No connector found for {exchange_name}")
                return None
            
            # Order book verisini çek
            orderbook = await connector.get_order_book(symbol, limit=depth)
            
            if orderbook:
                # Sadece belirtilen derinliğe kadar veri döndür
                return {
                    'bids': orderbook.get('bids', [])[:depth],  # Alış emirleri
                    'asks': orderbook.get('asks', [])[:depth],  # Satış emirleri
                    'timestamp': datetime.now().isoformat()
                }
                
        except Exception as e:
            logger.error(f"[Scanner] Error fetching orderbook for {symbol} from {exchange_name}: {e}")
        
        return None
    
    async def scan_all_pairs(self) -> Dict[str, Any]:
        """
        Ana tarama fonksiyonu - Arbitraj tespiti için gerekli tüm verileri çeker
        
        Bu fonksiyon arbitraj bot'unun ana döngüsünde periyodik olarak çağrılır.
        Tüm borsalardan tüm coin çiftlerinin fiyat verilerini toplar.
        
        İşlem Adımları:
        1. Ortak sembolleri belirle (eğer yoksa)
        2. Tüm borsalardan paralel olarak fiyat verilerini çek
        3. Tarama süresini ölç ve kaydet
        4. Sonuçları organize et ve döndür
        
        Returns:
            Dict[str, Any]: Tarama sonuçları
                {
                    'prices': {                    # Fiyat verileri
                        'BTCUSDT': {
                            'binance': {...},
                            'kucoin': {...}
                        },
                        ...
                    },
                    'symbols': ['BTCUSDT', ...],   # Taranan coin çiftleri
                    'scan_time': 1.23,             # Tarama süresi (saniye)
                    'exchanges': ['binance', ...], # Taranan borsalar
                    'timestamp': '2024-01-01T12:00:00'
                }
        
        Performans:
            - Tarama süresi genellikle 0.5-2 saniye arası
            - Coin sayısı ve borsa sayısına göre değişir
            - Paralel çalışma sayesinde hızlıdır
        
        Kullanım:
            scan_result = await scanner.scan_all_pairs()
            prices = scan_result['prices']
            # prices['BTCUSDT']['binance']['bid'] -> Binance'de BTC alış fiyatı
        """
        start_time = datetime.now()
        
        # Ortak semboller yoksa çek (ilk tarama veya cache temizlenmiş)
        if self.common_symbols is None or len(self.common_symbols) == 0:
            await self.fetch_all_symbols()
        
        # Tüm fiyat verilerini çek (paralel olarak)
        prices = await self.get_prices()
        
        # Tarama süresini hesapla
        scan_duration = (datetime.now() - start_time).total_seconds()
        self.last_scan_time = scan_duration
        
        # Sonuçları organize et
        result = {
            'prices': prices,                          # Fiyat verileri
            'symbols': list(self.common_symbols),      # Coin çiftleri listesi
            'scan_time': scan_duration,                # Tarama süresi (metrik için)
            'exchanges': list(self.connectors.keys()), # Borsalar listesi
            'timestamp': datetime.now().isoformat()    # Zaman damgası
        }
        
        logger.info(f"[Scanner] Scan completed in {scan_duration:.2f}s - {len(prices)} symbols")
        return result
    
    async def continuous_scan(self, callback=None):
        """
        Sürekli tarama döngüsü - Arka planda sürekli piyasa taraması yapar
        
        Bu fonksiyon arka planda çalışır ve belirli aralıklarla (scan_interval)
        piyasa taraması yapar. Her tarama sonucu callback fonksiyonuna gönderilir.
        
        Args:
            callback: Async fonksiyon - Her tarama sonucu bu fonksiyona gönderilir
                     Callback signature: async def callback(scan_result: Dict)
        
        Çalışma Mantığı:
            1. scan_all_pairs() ile tarama yap
            2. Sonucu callback'e gönder
            3. scan_interval kadar bekle
            4. Tekrar et (sonsuz döngü)
        
        Hata Yönetimi:
            - Bir taramada hata olsa bile döngü devam eder
            - Hata durumunda 5 saniye bekleyip tekrar dener
        
        Örnek Kullanım:
            async def process_scan_results(scan_result):
                opportunities = finder.find_opportunities(scan_result['prices'])
                # Fırsatları işle...
            
            # Arka planda sürekli tarama başlat
            asyncio.create_task(scanner.continuous_scan(callback=process_scan_results))
        
        Not:
            Bu fonksiyon sonsuz döngü içerir, genellikle arka plan task'ı olarak çalıştırılır
        """
        logger.info(f"[Scanner] Starting continuous scan (interval: {self.scan_interval}s)")
        
        while True:
            try:
                # Tüm coin çiftlerini tara
                scan_result = await self.scan_all_pairs()
                
                # Eğer callback verilmişse, sonucu callback'e gönder
                # Callback genellikle fırsat bulma veya işlem yapma fonksiyonudur
                if callback:
                    await callback(scan_result)
                
                # Sonraki taramaya kadar bekle (genellikle 0.5 saniye)
                # Bu süre ne çok kısa olmalı (rate limit) ne de çok uzun (fırsat kaçırma)
                await asyncio.sleep(self.scan_interval)
                
            except Exception as e:
                # Hata durumunda log'la ve kısa bir süre bekle
                logger.error(f"[Scanner] Error in continuous scan: {e}")
                await asyncio.sleep(5)  # 5 saniye bekle, sonra tekrar dene
    
    def _calculate_orderbook_depth(self, orderbook: Dict[str, Any], levels: int = 5) -> float:
        """
        Orderbook depth hesapla (ilk N kademe, USD cinsinden)
        
        Args:
            orderbook: Orderbook dictionary'si (bids ve asks içerir)
            levels: Hesaplanacak kademe sayısı (default: 5)
        
        Returns:
            float: Depth (USD cinsinden)
        """
        try:
            bids = orderbook.get('bids', [])
            asks = orderbook.get('asks', [])
            
            bid_depth = 0.0
            ask_depth = 0.0
            
            # Bid tarafı (alış için)
            for i, bid in enumerate(bids[:levels]):
                if isinstance(bid, list) and len(bid) >= 2:
                    price = float(bid[0])
                    quantity = float(bid[1])
                    bid_depth += price * quantity
                elif isinstance(bid, dict):
                    price = float(bid.get('price', 0))
                    quantity = float(bid.get('quantity', bid.get('qty', 0)))
                    bid_depth += price * quantity
            
            # Ask tarafı (satış için)
            for i, ask in enumerate(asks[:levels]):
                if isinstance(ask, list) and len(ask) >= 2:
                    price = float(ask[0])
                    quantity = float(ask[1])
                    ask_depth += price * quantity
                elif isinstance(ask, dict):
                    price = float(ask.get('price', 0))
                    quantity = float(ask.get('quantity', ask.get('qty', 0)))
                    ask_depth += price * quantity
            
            # Minimum depth'i döndür (iki taraftan daha düşük olan)
            return min(bid_depth, ask_depth)
            
        except Exception as e:
            logger.debug(f"[Scanner] Orderbook depth hesaplama hatası: {e}")
            return 0.0
    
    def _calculate_price_impact(self, orderbook: Dict[str, Any], mid_price: float, trade_size_pct: float) -> float:
        """
        Price impact hesapla (belirli bir miktar işlem için fiyat etkisi)
        
        Args:
            orderbook: Orderbook dictionary'si
            mid_price: Mid price (bid + ask) / 2
            trade_size_pct: İşlem miktarı (mid price'a göre yüzde, örn: 0.001 = %0.1)
        
        Returns:
            float: Price impact yüzdesi (örn: 0.05 = %0.05)
        """
        try:
            if mid_price <= 0 or trade_size_pct <= 0:
                return 0.0
            
            # İşlem miktarı (USD cinsinden)
            trade_size_usd = mid_price * trade_size_pct
            
            # Ask tarafından (alış işlemi için) price impact hesapla
            asks = orderbook.get('asks', [])
            total_cost = 0.0
            remaining = trade_size_usd
            
            if not asks:
                return 100.0  # Orderbook boşsa, çok yüksek impact
            
            avg_price = 0.0
            total_quantity = 0.0
            
            for ask in asks:
                if remaining <= 0:
                    break
                
                if isinstance(ask, list) and len(ask) >= 2:
                    price = float(ask[0])
                    quantity = float(ask[1])
                    value_usd = price * quantity
                    
                    if remaining >= value_usd:
                        # Tüm bu kademeyi tüket
                        total_cost += value_usd
                        remaining -= value_usd
                        total_quantity += quantity
                    else:
                        # Kısmi tüket
                        partial_quantity = remaining / price
                        total_cost += remaining
                        total_quantity += partial_quantity
                        remaining = 0
                elif isinstance(ask, dict):
                    price = float(ask.get('price', 0))
                    quantity = float(ask.get('quantity', ask.get('qty', 0)))
                    value_usd = price * quantity
                    
                    if remaining >= value_usd:
                        total_cost += value_usd
                        remaining -= value_usd
                        total_quantity += quantity
                    else:
                        partial_quantity = remaining / price
                        total_cost += remaining
                        total_quantity += partial_quantity
                        remaining = 0
            
            if total_quantity > 0:
                avg_price = total_cost / total_quantity
            else:
                return 100.0
            
            # Price impact = (ortalama fiyat - mid price) / mid price
            price_impact = ((avg_price - mid_price) / mid_price) * 100
            
            return max(0.0, price_impact)
            
        except Exception as e:
            logger.debug(f"[Scanner] Price impact hesaplama hatası: {e}")
            return 0.0

