import asyncio
import aiohttp
import json
import logging
import csv
import os
from datetime import datetime
from decimal import Decimal, getcontext
from typing import List, Dict, Any
import time

# Decimal hassasiyetini ayarla
getcontext().prec = 10

# Logger ayarları
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class PublicAPIArbitrageBot:
    def __init__(self, initial_balance: float = 1000.0, max_trades: int = 10):
        self.initial_balance = Decimal(str(initial_balance))
        self.current_balance = self.initial_balance
        self.trades = []
        self.trade_counter = 0
        self.max_trades = max_trades
        self.total_profit = Decimal('0')
        self.successful_trades = 0
        self.failed_trades = 0
        
        # Binance Public API endpoints (API key gerektirmez)
        self.base_url = "https://api.binance.com/api/v3"
        
        # Arbitraj sembolleri
        self.symbols = [
            'BTCUSDT', 'ETHUSDT', 'BNBUSDT', 'ADAUSDT', 'DOTUSDT',
            'XRPUSDT', 'SOLUSDT', 'AVAXUSDT', 'DOGEUSDT',
            # Stablecoin çiftleri (mevcut olanlar filtrelenecek)
            'USDCUSDT', 'TUSDUSDT', 'FDUSDUSDT'
        ]
        self.current_prices: Dict[str, Decimal] = {}
        
        # Arbitraj üçgenleri
        self.triangles = [
            ['USDT', 'BTC', 'ETH', 'USDT'],
            ['USDT', 'BNB', 'BTC', 'USDT'],
            ['USDT', 'ADA', 'BTC', 'USDT'],
            ['USDT', 'DOT', 'ETH', 'USDT'],
            ['USDT', 'XRP', 'BNB', 'USDT'],
            ['USDT', 'SOL', 'ETH', 'USDT'],
            ['USDT', 'AVAX', 'BTC', 'USDT'],
            ['USDT', 'DOGE', 'BNB', 'USDT']
        ]
        
        # Trading parametreleri - Dinamik Profit Factor Sistemi
        self.base_profit_threshold = Decimal('0.004')  # %0.4 temel kar eşiği
        self.min_profit_threshold = Decimal('0.0015')  # %0.15 minimum kar eşiği
        self.price_variation_threshold = Decimal('0.001')  # %0.1-0.15 kar varyasyonu
        
        # Dinamik Profit Factor ayarları
        self.dynamic_profit_factor = True  # Dinamik sistem aktif
        self.base_profit_factor = Decimal('1.004')  # %0.4 temel profit factor
        self.high_liquidity_threshold = Decimal('500000')  # Yüksek likidite eşiği (USDT)
        self.low_fee_threshold = Decimal('0.001')  # Düşük komisyon eşiği
        self.high_risk_profit_factor = Decimal('1.008')  # Yüksek risk durumunda
        self.low_risk_profit_factor = Decimal('1.002')  # Düşük risk durumunda

        # Volatilite tabanlı adaptif eşik ayarları
        self.volatility_low_filter = Decimal('0.003')  # %0.3 altı çok durağan → atla
        self.volatility_pf_low = Decimal('1.005')      # düşük vol → daha yüksek PF eşiği
        self.volatility_pf_high = Decimal('1.002')     # yüksek vol → daha düşük PF eşiği
        self.volatility_high_threshold = Decimal('0.02')  # %2 ve üzeri yüksek volatilite
        
        # Komisyon oranları (parite bazlı)
        self.fee_rates = {
            'BNB_pairs': Decimal('0.00075'),  # %0.075 BNB indirimi
            'stablecoin_pairs': Decimal('0.0008'),  # %0.08 stablecoin
            'standard': Decimal('0.001')  # %0.1 standart
        }
        
        self.test_amount = Decimal('100.0')  # Test miktarı
        
        # Rate limiting - Optimize edilmiş
        self.request_interval = 1.2  # 1-1.5 saniye bekle (rate limit koruması)
        
        # Hacim ve slipaj kontrolü
        self.min_volume_threshold = Decimal('1000.0')  # Minimum hacim (USDT)
        self.max_slippage = Decimal('0.001')  # %0.1 maksimum slipaj
        self.last_request_time = 0
        
        # İşlem geçmişi
        self.trade_history_file = "public_api_trades.csv"
        self.init_trade_history_file()
        
        logger.info(f"🚀 Public API Arbitraj Botu başlatıldı")
        logger.info(f"💰 Başlangıç bakiyesi: ${self.initial_balance}")
        logger.info(f"📊 Kar eşiği: %{self.base_profit_threshold * 100:.2f} (min: %{self.min_profit_threshold * 100:.2f})")
        logger.info(f"📈 Dinamik Profit Factor: {self.base_profit_factor:.3f} (Yüksek likidite: {self.low_risk_profit_factor:.3f}, Düşük likidite: {self.high_risk_profit_factor:.3f})")
        logger.info(f"📊 Likidite eşiği: {self.high_liquidity_threshold:,.0f} USDT, Komisyon eşiği: %{self.low_fee_threshold * 100:.3f}")
        logger.info(f"💳 Komisyon oranları: BNB %{self.fee_rates['BNB_pairs'] * 100:.3f}, Stable %{self.fee_rates['stablecoin_pairs'] * 100:.3f}, Standart %{self.fee_rates['standard'] * 100:.3f}")
        logger.info(f"⏱️ İstek aralığı: {self.request_interval} saniye (rate limit koruması)")
        logger.info(f"📊 Hacim eşiği: ${self.min_volume_threshold}, Maks slipaj: %{self.max_slippage * 100:.2f}")
        logger.info(f"🌪️ Volatilite: düşük filtresi %{float(self.volatility_low_filter)*100:.2f}, PF(low) {self.volatility_pf_low}, PF(high) {self.volatility_pf_high}")

    def get_commission_rate(self, triangle: List[str]) -> Decimal:
        """Üçgen tipine göre komisyon oranını belirle"""
        # BNB içeren üçgenler
        bnb_triangles = [
            ['USDT', 'BNB', 'BTC', 'USDT'],
            ['USDT', 'XRP', 'BNB', 'USDT'],
            ['USDT', 'DOGE', 'BNB', 'USDT']
        ]
        
        # Stablecoin üçgenleri
        stablecoin_triangles = [
            ['USDT', 'BUSD', 'USDC', 'USDT']
        ]
        
        if triangle in bnb_triangles:
            return self.fee_rates['BNB_pairs']
        elif triangle in stablecoin_triangles:
            return self.fee_rates['stablecoin_pairs']
        else:
            return self.fee_rates['standard']

    def init_trade_history_file(self):
        """İşlem geçmişi dosyasını başlat"""
        if not os.path.exists(self.trade_history_file):
            with open(self.trade_history_file, 'w', newline='') as f:
                writer = csv.writer(f)
                writer.writerow([
                    'timestamp', 'triangle', 'start_amount', 'final_amount',
                    'profit', 'profit_pct', 'success', 'reason', 'btc_price', 'eth_price'
                ])
            logger.info(f"📝 İşlem geçmişi dosyası: {self.trade_history_file}")

    async def rate_limit(self):
        """Rate limiting için bekle"""
        current_time = time.time()
        time_since_last = current_time - self.last_request_time
        
        if time_since_last < self.request_interval:
            wait_time = self.request_interval - time_since_last
            await asyncio.sleep(wait_time)
        
        self.last_request_time = time.time()
    
    def calculate_dynamic_profit_factor(self, triangle_parts: List[str], total_volume: Decimal, avg_fee_rate: Decimal) -> Decimal:
        """Dinamik profit factor hesapla - likidite, hacim ve komisyon oranlarına göre"""
        if not self.dynamic_profit_factor:
            return self.base_profit_factor
        
        # Temel profit factor
        profit_factor = self.base_profit_factor
        
        # Likidite analizi
        if total_volume >= self.high_liquidity_threshold:
            # Yüksek likidite - daha düşük profit factor (daha fazla işlem)
            profit_factor = self.low_risk_profit_factor
            logger.info(f"📊 Yüksek likidite tespit edildi: {total_volume:,.0f} USDT - PF: {profit_factor}")
        else:
            # Düşük likidite - daha yüksek profit factor (daha az işlem, daha güvenli)
            profit_factor = self.high_risk_profit_factor
            logger.info(f"⚠️ Düşük likidite tespit edildi: {total_volume:,.0f} USDT - PF: {profit_factor}")
        
        # Komisyon analizi
        if avg_fee_rate <= self.low_fee_threshold:
            # Düşük komisyon - profit factor'ü biraz düşür
            profit_factor = profit_factor - Decimal('0.001')
            logger.info(f"💳 Düşük komisyon: %{avg_fee_rate * 100:.3f} - PF ayarlandı: {profit_factor}")
        else:
            # Yüksek komisyon - profit factor'ü biraz artır
            profit_factor = profit_factor + Decimal('0.001')
            logger.info(f"💳 Yüksek komisyon: %{avg_fee_rate * 100:.3f} - PF ayarlandı: {profit_factor}")
        
        # Minimum ve maksimum sınırlar
        min_pf = Decimal('1.001')  # %0.1 minimum
        max_pf = Decimal('1.015')  # %1.5 maksimum
        
        if profit_factor < min_pf:
            profit_factor = min_pf
        elif profit_factor > max_pf:
            profit_factor = max_pf
        
        logger.info(f"🎯 Dinamik Profit Factor: {profit_factor} (Kar: %{(profit_factor - 1) * 100:.3f})")
        return profit_factor

    async def fetch_all_prices(self) -> bool:
        """Tüm sembollerin fiyatlarını çek - GET /api/v3/ticker/price"""
        await self.rate_limit()
        
        # Farklı bağlantı yöntemleri dene
        try:
            import requests
            import urllib3
            from urllib3.exceptions import InsecureRequestWarning
            
            # SSL uyarılarını kapat
            urllib3.disable_warnings(InsecureRequestWarning)
            
            # Farklı endpoint'ler ve yöntemler
            endpoints = [
                "https://api.binance.com/api/v3/ticker/price",
                "https://api1.binance.com/api/v3/ticker/price", 
                "https://api2.binance.com/api/v3/ticker/price",
                "https://api3.binance.com/api/v3/ticker/price",
                "https://data-api.binance.vision/api/v3/ticker/price"
            ]
            
            # Farklı session ayarları dene
            session_configs = [
                # Config 1: SSL doğrulaması kapalı
                {
                    'verify': False,
                    'timeout': 15,
                    'headers': {
                        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                        'Accept': 'application/json',
                        'Connection': 'keep-alive'
                    }
                },
                # Config 2: Farklı SSL ayarları
                {
                    'verify': True,
                    'timeout': 20,
                    'headers': {
                        'User-Agent': 'Python-requests/2.31.0',
                        'Accept': '*/*'
                    }
                },
                # Config 3: Minimal ayarlar
                {
                    'verify': False,
                    'timeout': 30,
                    'headers': {}
                }
            ]
            
            for config_idx, config in enumerate(session_configs):
                logger.info(f"🔧 Bağlantı yöntemi #{config_idx + 1} deneniyor...")
                
                for endpoint in endpoints:
                    try:
                        logger.info(f"🌐 Fiyatlar çekiliyor: {endpoint}")
                        
                        # requests ile bağlantı
                        response = requests.get(
                            endpoint, 
                            verify=config['verify'],
                            timeout=config['timeout'],
                            headers=config['headers']
                        )
                        
                        if response.status_code == 200:
                            data = response.json()
                            
                            # İlgili sembolleri filtrele
                            for item in data:
                                symbol = item['symbol']
                                if symbol in self.symbols:
                                    price = Decimal(item['price'])
                                    self.current_prices[symbol] = price
                            
                            logger.info(f"✅ {len(self.current_prices)}/{len(self.symbols)} fiyat alındı ({endpoint})")
                            
                            # Fiyatları göster
                            for symbol in self.symbols:
                                if symbol in self.current_prices:
                                    logger.info(f"📊 {symbol}: ${self.current_prices[symbol]}")
                            
                            return True
                        else:
                            logger.error(f"❌ HTTP {response.status_code}: {endpoint}")
                            
                    except requests.exceptions.SSLError as e:
                        logger.error(f"❌ SSL hatası {endpoint}: {e}")
                    except requests.exceptions.ConnectionError as e:
                        logger.error(f"❌ Bağlantı hatası {endpoint}: {e}")
                    except requests.exceptions.Timeout as e:
                        logger.error(f"❌ Timeout hatası {endpoint}: {e}")
                    except requests.exceptions.RequestException as e:
                        logger.error(f"❌ Request hatası {endpoint}: {e}")
                    except Exception as e:
                        logger.error(f"❌ Genel hata {endpoint}: {e}")
                    
                    # Bir sonraki endpoint'i dene
                    await asyncio.sleep(0.5)
            
            logger.error("❌ Tüm bağlantı yöntemleri başarısız oldu")
            return False
            
        except ImportError as e:
            logger.error(f"❌ Gerekli kütüphane bulunamadı: {e}")
            return False

    async def fetch_orderbook_depth(self, symbol: str) -> Dict[str, Any]:
        """Order book derinliğini çek - GET /api/v3/depth?symbol=BTCUSDT&limit=5"""
        await self.rate_limit()
        
        try:
            connector = aiohttp.TCPConnector(ssl=False)
            timeout = aiohttp.ClientTimeout(total=10, connect=5)
            
            async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
                url = f"{self.base_url}/depth?symbol={symbol}&limit=5"
                
                async with session.get(url) as response:
                    if response.status == 200:
                        data = await response.json()
                        
                        # Bid/Ask volume analizi
                        bid_volume = sum(float(order[1]) for order in data['bids'][:3])
                        ask_volume = sum(float(order[1]) for order in data['asks'][:3])
                        
                        return {
                            'symbol': symbol,
                            'bid_volume': bid_volume,
                            'ask_volume': ask_volume,
                            'volume_ratio': bid_volume / ask_volume if ask_volume > 0 else 0,
                            'sufficient_liquidity': min(bid_volume, ask_volume) > 1.0
                        }
                    else:
                        return {'error': f'HTTP {response.status}'}
                        
        except Exception as e:
            logger.error(f"❌ Order book hatası {symbol}: {e}")
            return {'error': str(e)}

    async def fetch_24hr_stats(self, symbol: str) -> Dict[str, Any]:
        """24 saatlik istatistikleri çek - GET /api/v3/ticker/24hr"""
        await self.rate_limit()
        
        try:
            connector = aiohttp.TCPConnector(ssl=False)
            timeout = aiohttp.ClientTimeout(total=10, connect=5)
            
            async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
                url = f"{self.base_url}/ticker/24hr?symbol={symbol}"
                
                async with session.get(url) as response:
                    if response.status == 200:
                        data = await response.json()
                        
                        return {
                            'symbol': symbol,
                            'price_change': float(data['priceChange']),
                            'price_change_percent': float(data['priceChangePercent']),
                            'volume': float(data['volume']),
                            'count': int(data['count'])
                        }
                    else:
                        return {'error': f'HTTP {response.status}'}
                        
        except Exception as e:
            logger.error(f"❌ 24hr stats hatası {symbol}: {e}")
            return {'error': str(e)}
    
    async def get_triangle_volume_data(self, triangle_parts: List[str]) -> Dict[str, Any]:
        """Üçgen için hacim verilerini topla"""
        volume_data = {}
        total_quote_volume = Decimal('0')
        
        # Üçgen parçalarından sembolleri çıkar - Doğru format
        symbols = []
        for i in range(len(triangle_parts) - 1):
            # Binance format: BASEQUOTE (örn: BTCUSDT, ETHUSDT)
            base = triangle_parts[i]
            quote = triangle_parts[i+1]
            
            # Eğer USDT varsa, USDT her zaman quote olmalı
            if base == 'USDT':
                symbol = f"{quote}USDT"
            elif quote == 'USDT':
                symbol = f"{base}USDT"
            else:
                # Cross pair'ler için doğru sıralama
                # Binance'de genellikle: ETHBTC, BNBETH, BNBETH vs.
                if base == 'BTC' and quote == 'ETH':
                    symbol = 'ETHBTC'  # BTCETH değil, ETHBTC
                elif base == 'ETH' and quote == 'BTC':
                    symbol = 'ETHBTC'
                elif base == 'BNB' and quote == 'BTC':
                    symbol = 'BNBBTC'
                elif base == 'BTC' and quote == 'BNB':
                    symbol = 'BNBBTC'  # BTCBNB değil, BNBBTC
                elif base == 'BNB' and quote == 'ETH':
                    symbol = 'BNBETH'
                elif base == 'ETH' and quote == 'BNB':
                    symbol = 'BNBETH'  # ETHBNB değil, BNBETH
                else:
                    # Diğer durumlar için varsayılan format
                    symbol = f"{base}{quote}"
            
            symbols.append(symbol)
        
        logger.info(f"🔍 Üçgen sembolleri: {symbols}")
        
        # Her sembol için 24h hacim verilerini çek
        for symbol in symbols:
            stats = await self.fetch_24hr_stats(symbol)
            if 'error' not in stats:
                quote_volume = Decimal(str(stats['volume']))  # Base volume kullan
                volume_data[symbol] = {
                    'quote_volume': quote_volume,
                    'volume': Decimal(str(stats['volume'])),
                    'price_change_percent': stats['price_change_percent']
                }
                total_quote_volume += quote_volume
            else:
                logger.warning(f"⚠️ {symbol} hacim verisi alınamadı: {stats['error']}")
                # Varsayılan değer
                volume_data[symbol] = {
                    'quote_volume': Decimal('100000'),  # Varsayılan hacim
                    'volume': Decimal('1000'),
                    'price_change_percent': 0.0
                }
                total_quote_volume += Decimal('100000')
        
        return {
            'symbols': symbols,
            'volume_data': volume_data,
            'total_quote_volume': total_quote_volume,
            'avg_volume': total_quote_volume / len(symbols) if symbols else Decimal('0')
        }

    async def calculate_triangle_profit(self, triangle: List[str], amount: Decimal) -> Dict[str, Any]:
        """Üçgen arbitraj karını hesapla - Dinamik Profit Factor ile"""
        try:
            # Komisyon oranını belirle
            fee_rate = self.get_commission_rate(triangle)
            
            # Hacim ve volatilite verilerini al
            volume_data = await self.get_triangle_volume_data(triangle)
            total_volume = volume_data['total_quote_volume']
            # Volatiliteyi hesapla (sembollerin 24h yüzde değişimlerinin mutlak ortalaması)
            vol_values = []
            for s in volume_data['volume_data'].values():
                try:
                    vol_values.append(abs(Decimal(str(s.get('price_change_percent', 0.0)))) / Decimal('100'))
                except Exception:
                    continue
            avg_volatility = (sum(vol_values) / Decimal(str(len(vol_values)))) if vol_values else Decimal('0')
            
            # Düşük volatilite filtresi
            if avg_volatility < self.volatility_low_filter:
                logger.info(f"🧊 Düşük volatilite nedeniyle atlandı: {avg_volatility:.4f}")
                return {
                    'success': False,
                    'reason': 'low_volatility',
                    'volume_data': volume_data,
                    'volatility': float(avg_volatility)
                }
            
            # Dinamik profit factor hesapla ve volatiliteye göre adapte et
            dynamic_pf = self.calculate_dynamic_profit_factor(triangle, total_volume, fee_rate)
            if avg_volatility >= self.volatility_high_threshold:
                # yüksek volatilite → daha düşük PF eşiği kabul edilebilir
                dynamic_pf = min(dynamic_pf, self.volatility_pf_high)
            else:
                # düşük-orta volatilite → daha temkinli PF eşiği
                dynamic_pf = max(dynamic_pf, self.volatility_pf_low)
            
            # Fiyatları Decimal olarak al
            prices = {}
            for asset in ['USDT', 'BTC', 'ETH', 'BNB', 'ADA', 'DOT', 'XRP', 'SOL', 'AVAX', 'DOGE']:
                if asset == 'USDT':
                    prices[asset] = Decimal('1.0')
                else:
                    price_key = f"{asset}USDT"
                    if price_key in self.current_prices:
                        prices[asset] = self.current_prices[price_key]
                    else:
                        return {'success': False, 'reason': f'{asset} fiyatı bulunamadı'}
            
            logger.info(f"🔍 Hesaplama başlıyor: {' -> '.join(triangle)}")
            logger.info(f"💰 Başlangıç miktarı: ${amount}")
            logger.info(f"💳 Komisyon oranı: %{fee_rate * 100:.3f}")
            
            # Adım adım hesaplama
            current_amount = amount
            steps = []
            
            if triangle == ['USDT', 'BTC', 'ETH', 'USDT']:
                # Adım 1: USDT -> BTC
                btc_price = prices['BTC']
                btc_amount = current_amount / btc_price
                fee_1 = btc_amount * fee_rate
                btc_amount_after_fee = btc_amount - fee_1
                
                steps.append({
                    'step': 1,
                    'from': 'USDT',
                    'to': 'BTC',
                    'amount_in': float(current_amount),
                    'price': float(btc_price),
                    'amount_out': float(btc_amount),
                    'fee': float(fee_1),
                    'amount_after_fee': float(btc_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 1: ${current_amount:.2f} USDT -> {btc_amount:.8f} BTC (${btc_price})")
                logger.info(f"     💳 Komisyon: {fee_1:.8f} BTC, Net: {btc_amount_after_fee:.8f} BTC")
                
                current_amount = btc_amount_after_fee
                
                # Adım 2: BTC -> ETH
                eth_price = prices['ETH']
                eth_btc_ratio = eth_price / btc_price
                eth_amount = current_amount / eth_btc_ratio
                fee_2 = eth_amount * fee_rate
                eth_amount_after_fee = eth_amount - fee_2
                
                steps.append({
                    'step': 2,
                    'from': 'BTC',
                    'to': 'ETH',
                    'amount_in': float(current_amount),
                    'price': float(eth_btc_ratio),
                    'amount_out': float(eth_amount),
                    'fee': float(fee_2),
                    'amount_after_fee': float(eth_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 2: {current_amount:.8f} BTC -> {eth_amount:.8f} ETH (1 BTC = {eth_btc_ratio:.8f} ETH)")
                logger.info(f"     💳 Komisyon: {fee_2:.8f} ETH, Net: {eth_amount_after_fee:.8f} ETH")
                
                current_amount = eth_amount_after_fee
                
                # Adım 3: ETH -> USDT
                final_usdt = current_amount * eth_price
                fee_3 = final_usdt * fee_rate
                final_amount = final_usdt - fee_3
                
                steps.append({
                    'step': 3,
                    'from': 'ETH',
                    'to': 'USDT',
                    'amount_in': float(current_amount),
                    'price': float(eth_price),
                    'amount_out': float(final_usdt),
                    'fee': float(fee_3),
                    'amount_after_fee': float(final_amount)
                })
                
                logger.info(f"  📊 Adım 3: {current_amount:.8f} ETH -> ${final_usdt:.2f} USDT (${eth_price})")
                logger.info(f"     💳 Komisyon: ${fee_3:.2f}, Net: ${final_amount:.2f}")
                
            elif triangle == ['USDT', 'BNB', 'BTC', 'USDT']:
                # Adım 1: USDT -> BNB
                bnb_price = prices['BNB']
                bnb_amount = current_amount / bnb_price
                fee_1 = bnb_amount * fee_rate
                bnb_amount_after_fee = bnb_amount - fee_1
                
                steps.append({
                    'step': 1,
                    'from': 'USDT',
                    'to': 'BNB',
                    'amount_in': float(current_amount),
                    'price': float(bnb_price),
                    'amount_out': float(bnb_amount),
                    'fee': float(fee_1),
                    'amount_after_fee': float(bnb_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 1: ${current_amount:.2f} USDT -> {bnb_amount:.8f} BNB (${bnb_price})")
                logger.info(f"     💳 Komisyon: {fee_1:.8f} BNB, Net: {bnb_amount_after_fee:.8f} BNB")
                
                current_amount = bnb_amount_after_fee
                
                # Adım 2: BNB -> BTC (BNB/BTC oranı = BNBUSDT / BTCUSDT)
                btc_price = prices['BTC']
                bnb_btc_ratio = bnb_price / btc_price  # 1 BNB = kaç BTC
                btc_amount = current_amount * bnb_btc_ratio  # BNB miktarını BTC'ye çevir
                fee_2 = btc_amount * fee_rate
                btc_amount_after_fee = btc_amount - fee_2
                
                steps.append({
                    'step': 2,
                    'from': 'BNB',
                    'to': 'BTC',
                    'amount_in': float(current_amount),
                    'price': float(bnb_btc_ratio),
                    'amount_out': float(btc_amount),
                    'fee': float(fee_2),
                    'amount_after_fee': float(btc_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 2: {current_amount:.8f} BNB -> {btc_amount:.8f} BTC (1 BNB = {bnb_btc_ratio:.8f} BTC)")
                logger.info(f"     💳 Komisyon: {fee_2:.8f} BTC, Net: {btc_amount_after_fee:.8f} BTC")
                
                current_amount = btc_amount_after_fee
                
                # Adım 3: BTC -> USDT
                final_usdt = current_amount * btc_price
                fee_3 = final_usdt * fee_rate
                final_amount = final_usdt - fee_3
                
                steps.append({
                    'step': 3,
                    'from': 'BTC',
                    'to': 'USDT',
                    'amount_in': float(current_amount),
                    'price': float(btc_price),
                    'amount_out': float(final_usdt),
                    'fee': float(fee_3),
                    'amount_after_fee': float(final_amount)
                })
                
                logger.info(f"  📊 Adım 3: {current_amount:.8f} BTC -> ${final_usdt:.2f} USDT (${btc_price})")
                logger.info(f"     💳 Komisyon: ${fee_3:.2f}, Net: ${final_amount:.2f}")
                
            elif triangle == ['USDT', 'ADA', 'BTC', 'USDT']:
                # Adım 1: USDT -> ADA
                ada_price = prices['ADA']
                ada_amount = current_amount / ada_price
                fee_1 = ada_amount * fee_rate
                ada_amount_after_fee = ada_amount - fee_1
                
                steps.append({
                    'step': 1,
                    'from': 'USDT',
                    'to': 'ADA',
                    'amount_in': float(current_amount),
                    'price': float(ada_price),
                    'amount_out': float(ada_amount),
                    'fee': float(fee_1),
                    'amount_after_fee': float(ada_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 1: ${current_amount:.2f} USDT -> {ada_amount:.8f} ADA (${ada_price})")
                logger.info(f"     💳 Komisyon: {fee_1:.8f} ADA, Net: {ada_amount_after_fee:.8f} ADA")
                
                current_amount = ada_amount_after_fee
                
                # Adım 2: ADA -> BTC
                btc_price = prices['BTC']
                ada_btc_ratio = ada_price / btc_price
                btc_amount = current_amount * ada_btc_ratio
                fee_2 = btc_amount * fee_rate
                btc_amount_after_fee = btc_amount - fee_2
                
                steps.append({
                    'step': 2,
                    'from': 'ADA',
                    'to': 'BTC',
                    'amount_in': float(current_amount),
                    'price': float(ada_btc_ratio),
                    'amount_out': float(btc_amount),
                    'fee': float(fee_2),
                    'amount_after_fee': float(btc_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 2: {current_amount:.8f} ADA -> {btc_amount:.8f} BTC (1 ADA = {ada_btc_ratio:.8f} BTC)")
                logger.info(f"     💳 Komisyon: {fee_2:.8f} BTC, Net: {btc_amount_after_fee:.8f} BTC")
                
                current_amount = btc_amount_after_fee
                
                # Adım 3: BTC -> USDT
                final_usdt = current_amount * btc_price
                fee_3 = final_usdt * fee_rate
                final_amount = final_usdt - fee_3
                
                steps.append({
                    'step': 3,
                    'from': 'BTC',
                    'to': 'USDT',
                    'amount_in': float(current_amount),
                    'price': float(btc_price),
                    'amount_out': float(final_usdt),
                    'fee': float(fee_3),
                    'amount_after_fee': float(final_amount)
                })
                
                logger.info(f"  📊 Adım 3: {current_amount:.8f} BTC -> ${final_usdt:.2f} USDT (${btc_price})")
                logger.info(f"     💳 Komisyon: ${fee_3:.2f}, Net: ${final_amount:.2f}")
                
            elif triangle == ['USDT', 'DOT', 'ETH', 'USDT']:
                # Adım 1: USDT -> DOT
                dot_price = prices['DOT']
                dot_amount = current_amount / dot_price
                fee_1 = dot_amount * fee_rate
                dot_amount_after_fee = dot_amount - fee_1
                
                steps.append({
                    'step': 1,
                    'from': 'USDT',
                    'to': 'DOT',
                    'amount_in': float(current_amount),
                    'price': float(dot_price),
                    'amount_out': float(dot_amount),
                    'fee': float(fee_1),
                    'amount_after_fee': float(dot_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 1: ${current_amount:.2f} USDT -> {dot_amount:.8f} DOT (${dot_price})")
                logger.info(f"     💳 Komisyon: {fee_1:.8f} DOT, Net: {dot_amount_after_fee:.8f} DOT")
                
                current_amount = dot_amount_after_fee
                
                # Adım 2: DOT -> ETH
                eth_price = prices['ETH']
                dot_eth_ratio = dot_price / eth_price
                eth_amount = current_amount * dot_eth_ratio
                fee_2 = eth_amount * fee_rate
                eth_amount_after_fee = eth_amount - fee_2
                
                steps.append({
                    'step': 2,
                    'from': 'DOT',
                    'to': 'ETH',
                    'amount_in': float(current_amount),
                    'price': float(dot_eth_ratio),
                    'amount_out': float(eth_amount),
                    'fee': float(fee_2),
                    'amount_after_fee': float(eth_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 2: {current_amount:.8f} DOT -> {eth_amount:.8f} ETH (1 DOT = {dot_eth_ratio:.8f} ETH)")
                logger.info(f"     💳 Komisyon: {fee_2:.8f} ETH, Net: {eth_amount_after_fee:.8f} ETH")
                
                current_amount = eth_amount_after_fee
                
                # Adım 3: ETH -> USDT
                final_usdt = current_amount * eth_price
                fee_3 = final_usdt * fee_rate
                final_amount = final_usdt - fee_3
                
                steps.append({
                    'step': 3,
                    'from': 'ETH',
                    'to': 'USDT',
                    'amount_in': float(current_amount),
                    'price': float(eth_price),
                    'amount_out': float(final_usdt),
                    'fee': float(fee_3),
                    'amount_after_fee': float(final_amount)
                })
                
                logger.info(f"  📊 Adım 3: {current_amount:.8f} ETH -> ${final_usdt:.2f} USDT (${eth_price})")
                logger.info(f"     💳 Komisyon: ${fee_3:.2f}, Net: ${final_amount:.2f}")
                
            elif triangle == ['USDT', 'XRP', 'BNB', 'USDT']:
                # Adım 1: USDT -> XRP
                xrp_price = prices['XRP']
                xrp_amount = current_amount / xrp_price
                fee_1 = xrp_amount * fee_rate
                xrp_amount_after_fee = xrp_amount - fee_1
                
                steps.append({
                    'step': 1,
                    'from': 'USDT',
                    'to': 'XRP',
                    'amount_in': float(current_amount),
                    'price': float(xrp_price),
                    'amount_out': float(xrp_amount),
                    'fee': float(fee_1),
                    'amount_after_fee': float(xrp_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 1: ${current_amount:.2f} USDT -> {xrp_amount:.8f} XRP (${xrp_price})")
                logger.info(f"     💳 Komisyon: {fee_1:.8f} XRP, Net: {xrp_amount_after_fee:.8f} XRP")
                
                current_amount = xrp_amount_after_fee
                
                # Adım 2: XRP -> BNB
                bnb_price = prices['BNB']
                xrp_bnb_ratio = xrp_price / bnb_price
                bnb_amount = current_amount * xrp_bnb_ratio
                fee_2 = bnb_amount * fee_rate
                bnb_amount_after_fee = bnb_amount - fee_2
                
                steps.append({
                    'step': 2,
                    'from': 'XRP',
                    'to': 'BNB',
                    'amount_in': float(current_amount),
                    'price': float(xrp_bnb_ratio),
                    'amount_out': float(bnb_amount),
                    'fee': float(fee_2),
                    'amount_after_fee': float(bnb_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 2: {current_amount:.8f} XRP -> {bnb_amount:.8f} BNB (1 XRP = {xrp_bnb_ratio:.8f} BNB)")
                logger.info(f"     💳 Komisyon: {fee_2:.8f} BNB, Net: {bnb_amount_after_fee:.8f} BNB")
                
                current_amount = bnb_amount_after_fee
                
                # Adım 3: BNB -> USDT
                final_usdt = current_amount * bnb_price
                fee_3 = final_usdt * fee_rate
                final_amount = final_usdt - fee_3
                
                steps.append({
                    'step': 3,
                    'from': 'BNB',
                    'to': 'USDT',
                    'amount_in': float(current_amount),
                    'price': float(bnb_price),
                    'amount_out': float(final_usdt),
                    'fee': float(fee_3),
                    'amount_after_fee': float(final_amount)
                })
                
                logger.info(f"  📊 Adım 3: {current_amount:.8f} BNB -> ${final_usdt:.2f} USDT (${bnb_price})")
                logger.info(f"     💳 Komisyon: ${fee_3:.2f}, Net: ${final_amount:.2f}")
                
            elif triangle == ['USDT', 'SOL', 'ETH', 'USDT']:
                # Adım 1: USDT -> SOL
                sol_price = prices['SOL']
                sol_amount = current_amount / sol_price
                fee_1 = sol_amount * fee_rate
                sol_amount_after_fee = sol_amount - fee_1
                
                steps.append({
                    'step': 1,
                    'from': 'USDT',
                    'to': 'SOL',
                    'amount_in': float(current_amount),
                    'price': float(sol_price),
                    'amount_out': float(sol_amount),
                    'fee': float(fee_1),
                    'amount_after_fee': float(sol_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 1: ${current_amount:.2f} USDT -> {sol_amount:.8f} SOL (${sol_price})")
                logger.info(f"     💳 Komisyon: {fee_1:.8f} SOL, Net: {sol_amount_after_fee:.8f} SOL")
                
                current_amount = sol_amount_after_fee
                
                # Adım 2: SOL -> ETH
                eth_price = prices['ETH']
                sol_eth_ratio = sol_price / eth_price
                eth_amount = current_amount * sol_eth_ratio
                fee_2 = eth_amount * fee_rate
                eth_amount_after_fee = eth_amount - fee_2
                
                steps.append({
                    'step': 2,
                    'from': 'SOL',
                    'to': 'ETH',
                    'amount_in': float(current_amount),
                    'price': float(sol_eth_ratio),
                    'amount_out': float(eth_amount),
                    'fee': float(fee_2),
                    'amount_after_fee': float(eth_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 2: {current_amount:.8f} SOL -> {eth_amount:.8f} ETH (1 SOL = {sol_eth_ratio:.8f} ETH)")
                logger.info(f"     💳 Komisyon: {fee_2:.8f} ETH, Net: {eth_amount_after_fee:.8f} ETH")
                
                current_amount = eth_amount_after_fee
                
                # Adım 3: ETH -> USDT
                final_usdt = current_amount * eth_price
                fee_3 = final_usdt * fee_rate
                final_amount = final_usdt - fee_3
                
                steps.append({
                    'step': 3,
                    'from': 'ETH',
                    'to': 'USDT',
                    'amount_in': float(current_amount),
                    'price': float(eth_price),
                    'amount_out': float(final_usdt),
                    'fee': float(fee_3),
                    'amount_after_fee': float(final_amount)
                })
                
                logger.info(f"  📊 Adım 3: {current_amount:.8f} ETH -> ${final_usdt:.2f} USDT (${eth_price})")
                logger.info(f"     💳 Komisyon: ${fee_3:.2f}, Net: ${final_amount:.2f}")
                
            elif triangle == ['USDT', 'AVAX', 'BTC', 'USDT']:
                # Adım 1: USDT -> AVAX
                avax_price = prices['AVAX']
                avax_amount = current_amount / avax_price
                fee_1 = avax_amount * fee_rate
                avax_amount_after_fee = avax_amount - fee_1
                
                steps.append({
                    'step': 1,
                    'from': 'USDT',
                    'to': 'AVAX',
                    'amount_in': float(current_amount),
                    'price': float(avax_price),
                    'amount_out': float(avax_amount),
                    'fee': float(fee_1),
                    'amount_after_fee': float(avax_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 1: ${current_amount:.2f} USDT -> {avax_amount:.8f} AVAX (${avax_price})")
                logger.info(f"     💳 Komisyon: {fee_1:.8f} AVAX, Net: {avax_amount_after_fee:.8f} AVAX")
                
                current_amount = avax_amount_after_fee
                
                # Adım 2: AVAX -> BTC
                btc_price = prices['BTC']
                avax_btc_ratio = avax_price / btc_price
                btc_amount = current_amount * avax_btc_ratio
                fee_2 = btc_amount * fee_rate
                btc_amount_after_fee = btc_amount - fee_2
                
                steps.append({
                    'step': 2,
                    'from': 'AVAX',
                    'to': 'BTC',
                    'amount_in': float(current_amount),
                    'price': float(avax_btc_ratio),
                    'amount_out': float(btc_amount),
                    'fee': float(fee_2),
                    'amount_after_fee': float(btc_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 2: {current_amount:.8f} AVAX -> {btc_amount:.8f} BTC (1 AVAX = {avax_btc_ratio:.8f} BTC)")
                logger.info(f"     💳 Komisyon: {fee_2:.8f} BTC, Net: {btc_amount_after_fee:.8f} BTC")
                
                current_amount = btc_amount_after_fee
                
                # Adım 3: BTC -> USDT
                final_usdt = current_amount * btc_price
                fee_3 = final_usdt * fee_rate
                final_amount = final_usdt - fee_3
                
                steps.append({
                    'step': 3,
                    'from': 'BTC',
                    'to': 'USDT',
                    'amount_in': float(current_amount),
                    'price': float(btc_price),
                    'amount_out': float(final_usdt),
                    'fee': float(fee_3),
                    'amount_after_fee': float(final_amount)
                })
                
                logger.info(f"  📊 Adım 3: {current_amount:.8f} BTC -> ${final_usdt:.2f} USDT (${btc_price})")
                logger.info(f"     💳 Komisyon: ${fee_3:.2f}, Net: ${final_amount:.2f}")
                
            elif triangle == ['USDT', 'DOGE', 'BNB', 'USDT']:
                # Adım 1: USDT -> DOGE
                doge_price = prices['DOGE']
                doge_amount = current_amount / doge_price
                fee_1 = doge_amount * fee_rate
                doge_amount_after_fee = doge_amount - fee_1
                
                steps.append({
                    'step': 1,
                    'from': 'USDT',
                    'to': 'DOGE',
                    'amount_in': float(current_amount),
                    'price': float(doge_price),
                    'amount_out': float(doge_amount),
                    'fee': float(fee_1),
                    'amount_after_fee': float(doge_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 1: ${current_amount:.2f} USDT -> {doge_amount:.8f} DOGE (${doge_price})")
                logger.info(f"     💳 Komisyon: {fee_1:.8f} DOGE, Net: {doge_amount_after_fee:.8f} DOGE")
                
                current_amount = doge_amount_after_fee
                
                # Adım 2: DOGE -> BNB
                bnb_price = prices['BNB']
                doge_bnb_ratio = doge_price / bnb_price
                bnb_amount = current_amount * doge_bnb_ratio
                fee_2 = bnb_amount * fee_rate
                bnb_amount_after_fee = bnb_amount - fee_2
                
                steps.append({
                    'step': 2,
                    'from': 'DOGE',
                    'to': 'BNB',
                    'amount_in': float(current_amount),
                    'price': float(doge_bnb_ratio),
                    'amount_out': float(bnb_amount),
                    'fee': float(fee_2),
                    'amount_after_fee': float(bnb_amount_after_fee)
                })
                
                logger.info(f"  📊 Adım 2: {current_amount:.8f} DOGE -> {bnb_amount:.8f} BNB (1 DOGE = {doge_bnb_ratio:.8f} BNB)")
                logger.info(f"     💳 Komisyon: {fee_2:.8f} BNB, Net: {bnb_amount_after_fee:.8f} BNB")
                
                current_amount = bnb_amount_after_fee
                
                # Adım 3: BNB -> USDT
                final_usdt = current_amount * bnb_price
                fee_3 = final_usdt * fee_rate
                final_amount = final_usdt - fee_3
                
                steps.append({
                    'step': 3,
                    'from': 'BNB',
                    'to': 'USDT',
                    'amount_in': float(current_amount),
                    'price': float(bnb_price),
                    'amount_out': float(final_usdt),
                    'fee': float(fee_3),
                    'amount_after_fee': float(final_amount)
                })
                
                logger.info(f"  📊 Adım 3: {current_amount:.8f} BNB -> ${final_usdt:.2f} USDT (${bnb_price})")
                logger.info(f"     💳 Komisyon: ${fee_3:.2f}, Net: ${final_amount:.2f}")
                
            else:
                return {'success': False, 'reason': 'Bu üçgen henüz implement edilmedi'}
            
            # Kar hesaplama
            profit = final_amount - amount
            profit_pct = (profit / amount) * 100
            
            # Dinamik kar eşiği kontrolü
            is_profitable = profit > (amount * self.base_profit_threshold)
            is_min_profitable = profit > (amount * self.min_profit_threshold)
            
            # Profit faktörü kontrolü (karın komisyonu karşılaması)
            total_fees = amount * fee_rate * 3  # 3 adımda toplam komisyon
            profit_factor = profit / total_fees if total_fees > 0 else 0
            
            logger.info(f"📈 SONUÇ: ${amount:.2f} -> ${final_amount:.2f}")
            logger.info(f"💰 Kar: ${profit:.4f} (%{profit_pct:.3f})")
            logger.info(f"📊 Profit Faktörü: {profit_factor:.2f} (Dinamik Min: {dynamic_pf})")
            logger.info(f"💳 Toplam Komisyon: ${total_fees:.4f}")
            
            # Dinamik kar eşiği kontrolü
            is_profitable = profit_pct >= self.base_profit_threshold
            profit_factor_ok = profit_factor >= dynamic_pf
            
            return {
                'success': True,
                'triangle': ' -> '.join(triangle),
                'start_amount': amount,
                'final_amount': final_amount,
                'profit': profit,
                'profit_pct': profit_pct,
                'is_profitable': is_profitable,
                'is_min_profitable': is_min_profitable,
                'profit_factor': profit_factor,
                'dynamic_profit_factor': dynamic_pf,
                'profit_factor_ok': profit_factor_ok,
                'total_fees': total_fees,
                'volume_data': volume_data,
                'volatility': float(avg_volatility),
                'steps': steps,
                'fee_rate': fee_rate
            }
            
        except Exception as e:
            logger.error(f"❌ Hesaplama hatası: {e}")
            return {'success': False, 'reason': f'Hesaplama hatası: {str(e)}'}

    async def find_arbitrage_opportunities(self) -> List[Dict[str, Any]]:
        """Arbitraj fırsatlarını bul"""
        opportunities = []
        
        logger.info("🔍 Arbitraj fırsatları aranıyor...")
        
        for triangle in self.triangles:
            result = await self.calculate_triangle_profit(triangle, self.test_amount)
            
            if result.get('success'):
                # Dinamik profit faktörü kontrolü
                profit_factor_ok = result.get('profit_factor_ok', False)
                
                if result.get('is_profitable') and profit_factor_ok:
                    # Yüksek kaliteli fırsat
                    # Likidite ve slipaj ile ağırlıklı skor
                    vol = Decimal(str(result.get('volatility', 0)))
                    vol_weight = float(1 + min(max(vol, Decimal('0')), Decimal('0.05')))  # 0-5% arası ek ağırlık
                    slippage = float(self.max_slippage)
                    liquidity = float(result['volume_data'].get('total_quote_volume', Decimal('0')))
                    base_score = float(result['profit_pct']) * float(result.get('profit_factor', 1))
                    score = (base_score * (1 + liquidity/1_000_000)) / (1 + slippage)
                    score *= vol_weight
                    opportunities.append({
                        'triangle': result['triangle'],
                        'profit': result['profit'],
                        'profit_pct': result['profit_pct'],
                        'start_amount': result['start_amount'],
                        'final_amount': result['final_amount'],
                        'profit_factor': result.get('profit_factor', 0),
                        'score': score  # Likidite ve volatilite ile ağırlıklandırılmış skor
                    })
                    logger.info(f"💰 YÜKSEK KALİTE Fırsat: {result['triangle']} - Kar: %{result['profit_pct']:.3f}, PF: {result.get('profit_factor', 0):.2f}, Dinamik PF: {result.get('dynamic_profit_factor', 0):.3f}")
                elif result.get('is_min_profitable'):
                    # Düşük kaliteli fırsat (minimum eşik)
                    opportunities.append({
                        'triangle': result['triangle'],
                        'profit': result['profit'],
                        'profit_pct': result['profit_pct'],
                        'start_amount': result['start_amount'],
                        'final_amount': result['final_amount'],
                        'profit_factor': result.get('profit_factor', 0),
                        'score': float(result['profit_pct']) * 0.5  # Düşük ağırlık
                    })
                    logger.info(f"⚠️ DÜŞÜK KALİTE Fırsat: {result['triangle']} - Kar: %{result['profit_pct']:.3f}, PF: {result.get('profit_factor', 0):.2f}, Dinamik PF: {result.get('dynamic_profit_factor', 0):.3f}")
                else:
                    logger.info(f"❌ Fırsat yok: {result['triangle']} - Kar: %{result['profit_pct']:.3f}, PF: {result.get('profit_factor', 0):.2f}, Dinamik PF: {result.get('dynamic_profit_factor', 0):.3f}")
            else:
                logger.warning(f"⚠️ Hesaplama hatası: {result.get('reason')}")
        
        # Skora göre sırala
        opportunities.sort(key=lambda x: x['score'], reverse=True)
        return opportunities

    async def simulate_arbitrage_trade(self, opportunity: Dict[str, Any]):
        """Arbitraj işlemini simüle et (gerçek emir göndermez)"""
        self.trade_counter += 1
        
        # Gerçek işlem miktarı (mevcut bakiyenin %10'u)
        trade_amount = self.current_balance * Decimal('0.1')
        
        # Gerçek hesaplama
        triangle_parts = opportunity['triangle'].split(' -> ')
        result = await self.calculate_triangle_profit(triangle_parts, trade_amount)
        
        if result.get('success'):
            # Bakiyeyi güncelle (final_amount kullan)
            profit = result['profit']
            self.current_balance = result['final_amount']  # Final tutar = başlangıç + kar/zarar
            self.total_profit += profit
            
            # İşlem kaydı
            trade = {
                'trade_id': self.trade_counter,
                'timestamp': datetime.now().isoformat(),
                'triangle': result['triangle'],
                'start_amount': float(result['start_amount']),
                'final_amount': float(result['final_amount']),
                'profit': float(result['profit']),
                'profit_pct': float(result['profit_pct']),
                'success': True,
                'reason': 'Arbitraj simülasyonu başarılı',
                'btc_price': float(self.current_prices.get('BTCUSDT', 0)),
                'eth_price': float(self.current_prices.get('ETHUSDT', 0))
            }
            
            self.trades.append(trade)
            
            # CSV'ye kaydet
            with open(self.trade_history_file, 'a', newline='') as f:
                writer = csv.writer(f)
                writer.writerow([
                    trade['timestamp'], trade['triangle'], trade['start_amount'],
                    trade['final_amount'], trade['profit'], trade['profit_pct'],
                    trade['success'], trade['reason'], trade['btc_price'], trade['eth_price']
                ])
            
            logger.info(f"✅ İşlem #{self.trade_counter} simülasyonu başarılı!")
            logger.info(f"🔄 {result['triangle']}")
            logger.info(f"💰 ${result['start_amount']:.2f} → ${result['final_amount']:.2f}")
            logger.info(f"📈 Kar: ${result['profit']:.4f} (%{result['profit_pct']:.3f})")
            logger.info(f"💳 Yeni bakiye: ${self.current_balance:.2f}")
            
        else:
            # Başarısız işlem kaydı
            trade = {
                'trade_id': self.trade_counter,
                'timestamp': datetime.now().isoformat(),
                'triangle': opportunity['triangle'],
                'start_amount': float(trade_amount),
                'final_amount': float(trade_amount),
                'profit': 0.0,
                'profit_pct': 0.0,
                'success': False,
                'reason': result.get('reason', 'Bilinmeyen hata'),
                'btc_price': float(self.current_prices.get('BTCUSDT', 0)),
                'eth_price': float(self.current_prices.get('ETHUSDT', 0))
            }
            
            self.trades.append(trade)
            self.failed_trades += 1
            
            logger.warning(f"❌ İşlem #{self.trade_counter} simülasyonu başarısız: {result.get('reason')}")

    async def run_bot(self, max_trades: int = None):
        """Bot'u çalıştır"""
        if max_trades is None:
            max_trades = self.max_trades
            
        logger.info("🚀 Public API Arbitraj Botu başlatılıyor...")
        logger.info(f"💰 Başlangıç Bakiyesi: ${self.initial_balance:.2f}")
        logger.info(f"🎯 Hedef İşlem Sayısı: {max_trades}")
        
        try:
            # İlk fiyatları çek
            logger.info("🔄 Real data bağlantısı test ediliyor...")
            if not await self.fetch_all_prices():
                logger.error("❌ Real data bağlantısı başarısız!")
                logger.error("❌ Bot durduruluyor - Mock data kullanılmayacak")
                raise Exception("Real data bağlantısı kurulamadı")
            
            logger.info("✅ Real data bağlantısı başarılı!")
            
            # Order book derinliğini kontrol et
            logger.info("📊 Order book derinliği kontrol ediliyor...")
            btc_depth = await self.fetch_orderbook_depth('BTCUSDT')
            if 'error' not in btc_depth:
                logger.info(f"📈 BTC Order Book: Bid {btc_depth['bid_volume']:.2f}, Ask {btc_depth['ask_volume']:.2f}")
            
            # 24 saatlik istatistikleri kontrol et
            logger.info("📊 24 saatlik istatistikler kontrol ediliyor...")
            btc_stats = await self.fetch_24hr_stats('BTCUSDT')
            if 'error' not in btc_stats:
                logger.info(f"📈 BTC 24h: %{btc_stats['price_change_percent']:.2f}, Volume: {btc_stats['volume']:.0f}")
            
            trade_count = 0
            
            while trade_count < max_trades:
                logger.info(f"\n🔍 Fırsat aranıyor... (İşlem #{trade_count + 1}/{max_trades})")
                
                # Fırsatları bul
                opportunities = await self.find_arbitrage_opportunities()
                
                if opportunities:
                    # En iyi fırsatı simüle et
                    best_opportunity = opportunities[0]
                    await self.simulate_arbitrage_trade(best_opportunity)
                    trade_count += 1
                    logger.info(f"✅ İşlem #{trade_count} tamamlandı")
                else:
                    logger.info("❌ Fırsat bulunamadı - Bir sonraki işleme geçiliyor")
                    # Fırsat bulunamasa bile işlem sayısını artır (simülasyon için)
                    trade_count += 1
                
                # Yeni fiyatları çek
                logger.info("🔄 Fiyatlar güncelleniyor...")
                if not await self.fetch_all_prices():
                    logger.error("❌ Fiyat güncelleme başarısız - Bot durduruluyor")
                    break
                
                # Rate limiting
                await asyncio.sleep(1)
            
            # Sonuçları hesapla ve yazdır
            self.successful_trades = len([t for t in self.trades if t['success']])
            self.failed_trades = len([t for t in self.trades if not t['success']])
            self.total_profit = sum([t['profit'] for t in self.trades if t['success']])
            success_rate = (self.successful_trades / len(self.trades)) * 100 if self.trades else 0
            final_balance = self.current_balance  # Güncel bakiye
            
            logger.info(f"\n" + "="*60)
            logger.info(f"📊 BOT TAMAMLANDI - SONUÇLAR")
            logger.info(f"="*60)
            logger.info(f"💰 Başlangıç Bakiyesi: ${self.initial_balance:.2f}")
            logger.info(f"💰 Final Bakiyesi: ${final_balance:.2f}")
            logger.info(f"📈 Toplam Kar/Zarar: ${self.total_profit:.4f}")
            logger.info(f"✅ Başarılı İşlemler: {self.successful_trades}")
            logger.info(f"❌ Başarısız İşlemler: {self.failed_trades}")
            logger.info(f"📊 Başarı Oranı: %{success_rate:.1f}")
            logger.info(f"📝 İşlem Detayları: {self.trade_history_file}")
            logger.info(f"="*60)
            
        except Exception as e:
            logger.error(f"❌ Bot hatası: {e}")
            raise

async def main():
    """Ana fonksiyon"""
    bot = PublicAPIArbitrageBot(initial_balance=1000.0, max_trades=10)
    
    try:
        await bot.run_bot()
    except Exception as e:
        logger.error(f"❌ Program hatası: {e}")

if __name__ == "__main__":
    asyncio.run(main())
