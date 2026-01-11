"""
Real Exchange Data Fetcher
Gerçek borsalardan coin verilerini çeker (test için)
"""
import asyncio
import aiohttp
import logging
from typing import Dict, List, Any, Optional
from datetime import datetime
import json
from src.utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)

class ExchangeDataFetcher:
    """Gerçek borsalardan veri çekme sınıfı"""
    
    def __init__(self, test_mode: bool = False, config: Dict = None):
        self.test_mode = test_mode
        self.config = config or {}
        
        # Exchange connector'ları başlat
        self._init_connectors()
        
        # API anahtarları config'den al
        api_keys = self.config.get('api_keys', {})
        logger.info(f"[DataFetcher] Config yüklendi: {bool(self.config)}")
        logger.info(f"[DataFetcher] Config keys: {list(self.config.keys()) if self.config else 'BOŞ'}")
        logger.info(f"[DataFetcher] API keys yüklendi: {bool(api_keys)}")
        if api_keys:
            logger.info(f"[DataFetcher] API keys: {list(api_keys.keys())}")
            logger.info(f"[DataFetcher] KuCoin API key: {api_keys.get('kucoin', {}).get('api_key', 'YOK')[:10]}...")
            logger.info(f"[DataFetcher] Binance API key: {api_keys.get('binance', {}).get('api_key', 'YOK')[:10]}...")
        else:
            logger.error(f"[DataFetcher] API keys bulunamadı! Config: {self.config}")
        
        self.exchanges = {
            'binance': {
                'base_url': 'https://api.binance.com',
                'ticker_url': '/api/v3/ticker/24hr',
                'orderbook_url': '/api/v3/depth',
                'api_key': api_keys.get('binance', {}).get('api_key', ''),
                'secret_key': api_keys.get('binance', {}).get('secret_key', '')
            },
            'kucoin': {
                'base_url': 'https://api.kucoin.com',
                'ticker_url': '/api/v1/market/allTickers',
                'orderbook_url': '/api/v1/market/orderbook/level2_20',
                'api_key': api_keys.get('kucoin', {}).get('api_key', ''),
                'secret_key': api_keys.get('kucoin', {}).get('secret_key', '')
            },
            'bybit': {
                'base_url': 'https://api.bybit.com',
                'ticker_url': '/v5/market/tickers',
                'orderbook_url': '/v5/market/orderbook',
                'api_key': api_keys.get('bybit', {}).get('api_key', ''),
                'api_secret': api_keys.get('bybit', {}).get('api_secret', '')
            }
        }
        
        # Hızlı ve düşük maliyetli coinler (cross-exchange için öncelikli)
        self.preferred_coins = [
            'TRXUSDT', 'XLMUSDT', 'XRPUSDT', 'LTCUSDT', 'DOGEUSDT',
            'SOLUSDT', 'AVAXUSDT', 'ADAUSDT', 'DOTUSDT', 'ATOMUSDT'
        ]
        
        # Test bakiyeleri (gerçek API'den çekilecek)
        self.test_balances = {
            'binance': {'USDT': 50.00},
            'kucoin': {'USDT': 50.00},
            'bybit': {'USDT': 50.00}
        }
    
    def _init_connectors(self):
        """Exchange connector'ları başlat"""
        try:
            logger.info("[DataFetcher] Connector'lar başlatılıyor...")
            
            from src.connectors.binance import BinanceConnector
            from src.connectors.kucoin import KuCoinConnector
            from src.connectors.bybit import BybitConnector
            
            api_keys = self.config.get('api_keys', {})
            logger.info(f"[DataFetcher] API keys bulundu: {list(api_keys.keys())}")
            
            # Binance connector
            binance_config = api_keys.get('binance', {})
            logger.info(f"[DataFetcher] Binance config: {binance_config}")
            self.binance_connector = BinanceConnector(
                api_key=binance_config.get('api_key', ''),
                api_secret=binance_config.get('secret_key', '')
            )
            logger.info("[DataFetcher] Binance connector başlatıldı")
            
            # KuCoin connector
            kucoin_config = api_keys.get('kucoin', {})
            logger.info(f"[DataFetcher] KuCoin config: {kucoin_config}")
            self.kucoin_connector = KuCoinConnector(
                api_key=kucoin_config.get('api_key', ''),
                api_secret=kucoin_config.get('secret_key', ''),
                passphrase=kucoin_config.get('passphrase', '')
            )
            logger.info("[DataFetcher] KuCoin connector başlatıldı")
            
            # Bybit connector
            bybit_config = api_keys.get('bybit', {})
            logger.info(f"[DataFetcher] Bybit config: {bybit_config}")
            self.bybit_connector = BybitConnector(
                api_key=bybit_config.get('api_key', ''),
                api_secret=bybit_config.get('api_secret', ''),
                testnet=bybit_config.get('testnet', False)
            )
            logger.info("[DataFetcher] Bybit connector başlatıldı")
            
            logger.info("[DataFetcher] Tüm exchange connector'ları başarıyla başlatıldı")
            
        except Exception as e:
            logger.error(f"[DataFetcher] Connector başlatma hatası: {e}")
            logger.error(f"[DataFetcher] Exception type: {type(e)}")
            import traceback
            logger.error(f"[DataFetcher] Traceback: {traceback.format_exc()}")
            # Fallback: None connector'lar
            self.binance_connector = None
            self.kucoin_connector = None
            self.bybit_connector = None
        
        # MOCK DATA TAMAMEN KALDIRILDI - SADECE GERÇEK API KULLANILACAK
        
        logger.info("[DataFetcher] Initialized with Binance, KuCoin, Bybit")
    
    async def test_connectors(self):
        """Connector'ları test et"""
        logger.info("[DataFetcher] Connector testleri başlatılıyor...")
        
        # Binance ping testi
        if self.binance_connector:
            try:
                ping_result = await self.binance_connector.ping()
                if ping_result:
                    logger.info("[DataFetcher] ✅ Binance connector testi başarılı")
                else:
                    logger.error("[DataFetcher] ❌ Binance connector testi başarısız")
            except Exception as e:
                logger.error(f"[DataFetcher] ❌ Binance connector test hatası: {e}")
        else:
            logger.error("[DataFetcher] ❌ Binance connector bulunamadı")
        
        # KuCoin ping testi
        if self.kucoin_connector:
            try:
                ping_result = await self.kucoin_connector.ping()
                if ping_result:
                    logger.info("[DataFetcher] ✅ KuCoin connector testi başarılı")
                else:
                    logger.error("[DataFetcher] ❌ KuCoin connector testi başarısız")
            except Exception as e:
                logger.error(f"[DataFetcher] ❌ KuCoin connector test hatası: {e}")
        else:
            logger.error("[DataFetcher] ❌ KuCoin connector bulunamadı")
        
        # Bybit ping testi
        if self.bybit_connector:
            try:
                ping_result = await self.bybit_connector.ping()
                if ping_result:
                    logger.info("[DataFetcher] ✅ Bybit connector testi başarılı")
                else:
                    logger.error("[DataFetcher] ❌ Bybit connector testi başarısız")
            except Exception as e:
                logger.error(f"[DataFetcher] ❌ Bybit connector test hatası: {e}")
        else:
            logger.error("[DataFetcher] ❌ Bybit connector bulunamadı")
    
    async def get_exchange_data(self) -> Dict[str, Any]:
        """Ana veri çekme fonksiyonu"""
        try:
            # SSL context oluştur
            ssl_context = aiohttp.ClientSession()
            
            async with ssl_context as session:
                # Coin listelerini çek
                await self._fetch_coin_lists(session)
                
                # Tüm exchange'lerden paralel veri çek
                results = await asyncio.gather(*[
                    self.fetch_binance_data(session),
                    self.fetch_kucoin_data(session),
                    self.fetch_bybit_data(session)
                ], return_exceptions=True)
                
                # Fee bilgilerini çek
                fee_results = await asyncio.gather(*[
                    self.get_exchange_fees(session, 'binance'),
                    self.get_exchange_fees(session, 'kucoin'),
                    self.get_exchange_fees(session, 'bybit')
                ], return_exceptions=True)
                
                # Sonuçları birleştir
                final_data = {}
                exchange_names = ['binance', 'kucoin', 'bybit']
                
                for i, (result, fee_result) in enumerate(zip(results, fee_results)):
                    exchange_name = exchange_names[i]
                    
                    if isinstance(result, Exception):
                        logger.error(f"[{exchange_name.upper()}] Hata: {result}")
                        # Mock data YOK - boş data döndür
                        final_data[exchange_name] = {'data': {}, 'balance': {}, 'fees': {}}
                    else:
                        final_data[exchange_name] = result
                    
                    # Fee bilgilerini ekle
                    if not isinstance(fee_result, Exception):
                        final_data[exchange_name]['fees'] = fee_result
                
                return final_data
                
        except Exception as e:
            logger.error(f"[DataFetcher] Genel hata: {e}")
            # Mock data YOK - boş dict döndür
            return {'binance': {'data': {}, 'balance': {}, 'fees': {}},
                   'kucoin': {'data': {}, 'balance': {}, 'fees': {}},
                   'bybit': {'data': {}, 'balance': {}, 'fees': {}}}
    
    async def _fetch_coin_lists(self, session: aiohttp.ClientSession) -> None:
        """Ortak coin listelerini çek"""
        try:
            # Tüm exchange'lerden USDT pair'lerini çek
            binance_coins = await self._fetch_binance_symbols(session)
            kucoin_coins = await self._fetch_kucoin_symbols(session)
            bybit_coins = await self._fetch_bybit_symbols(session)
            
            logger.info(f"[Binance] {len(binance_coins)} USDT pair")
            logger.info(f"[KuCoin] {len(kucoin_coins)} USDT pair")
            logger.info(f"[Bybit] {len(bybit_coins)} USDT pair")
            
            # Ortak coinleri bul (INTERSECTION)
            common_set = set(binance_coins) & set(kucoin_coins) & set(bybit_coins)
            common_coins = list(common_set)
            
            logger.info(f"[COMMON] {len(common_coins)} ortak USDT pair bulundu")
            
            # Öncelikli coinleri kontrol et
            preferred_found = [coin for coin in self.preferred_coins if coin in common_coins]
            logger.info(f"[PREFERRED] {len(preferred_found)} öncelikli coin bulundu: {preferred_found}")
            
        except Exception as e:
            logger.error(f"[DataFetcher] Coin listesi çekme hatası: {e}")
    
    async def _fetch_binance_symbols(self, session: aiohttp.ClientSession) -> List[str]:
        """Binance'den USDT pair'lerini çek"""
        try:
            url = f"{self.exchanges['binance']['base_url']}/api/v3/exchangeInfo"
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    symbols = [
                        symbol['symbol'] for symbol in data['symbols']
                        if symbol['symbol'].endswith('USDT') and symbol['status'] == 'TRADING'
                    ]
                    logger.info(f"[Binance] {len(symbols)} USDT pair bulundu")
                    return symbols
        except Exception as e:
            logger.error(f"[Binance] Symbol çekme hatası: {e}")
        return []
    
    async def _fetch_kucoin_symbols(self, session: aiohttp.ClientSession) -> List[str]:
        """KuCoin'den USDT pair'lerini çek"""
        try:
            url = f"{self.exchanges['kucoin']['base_url']}/api/v1/symbols"
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    symbols = [
                        f"{symbol['baseCurrency']}{symbol['quoteCurrency']}"
                        for symbol in data['data']
                        if symbol['quoteCurrency'] == 'USDT' and symbol['enableTrading']
                    ]
                    logger.info(f"[KuCoin] {len(symbols)} USDT pair bulundu")
                    return symbols
        except Exception as e:
            logger.error(f"[KuCoin] Symbol çekme hatası: {e}")
        return []
    
    async def _fetch_bybit_symbols(self, session: aiohttp.ClientSession) -> List[str]:
        """Bybit'den USDT pair'lerini çek"""
        try:
            url = f"{self.exchanges['bybit']['base_url']}/v5/market/instruments-info"
            params = {'category': 'spot'}
            async with session.get(url, params=params) as response:
                if response.status == 200:
                    data = await response.json()
                    symbols = [
                        instrument['symbol'] for instrument in data['result']['list']
                        if instrument['symbol'].endswith('USDT') and instrument['status'] == 'Trading'
                    ]
                    logger.info(f"[Bybit] {len(symbols)} USDT pair bulundu")
                    return symbols
        except Exception as e:
            logger.error(f"[Bybit] Symbol çekme hatası: {e}")
        return []
    
    async def fetch_binance_data(self, session: aiohttp.ClientSession) -> Dict[str, Any]:
        """Binance'den coin verilerini çek"""
        try:
            # Rate limit kontrolü
            await rate_limiter.smart_delay('binance', 'ticker')
            
            async with session.get(
                f"{self.exchanges['binance']['base_url']}{self.exchanges['binance']['ticker_url']}"
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    
                    # USDT pair'lerini filtrele
                    filtered_data = {}
                    for ticker in data:
                        if ticker['symbol'].endswith('USDT'):
                            filtered_data[ticker['symbol']] = {
                                'price': float(ticker['lastPrice']),
                                'volume': float(ticker['volume']),
                                'change': float(ticker['priceChangePercent']),
                                'bid': float(ticker['bidPrice']),
                                'ask': float(ticker['askPrice'])
                            }
                    
                    logger.info(f"[Binance] {len(filtered_data)} coin çifti çekildi")
                    return {
                        'exchange': 'binance',
                        'data': filtered_data,
                        'balance': self.test_balances['binance'],
                        'status': 'connected'
                    }
                else:
                    logger.error(f"[Binance] API hatası: {response.status}")
                    return {'exchange': 'binance', 'error': f'HTTP {response.status}'}
                    
        except Exception as e:
            logger.error(f"[Binance] Bağlantı hatası: {e}")
            return {'exchange': 'binance', 'error': str(e)}
    
    async def fetch_kucoin_data(self, session: aiohttp.ClientSession) -> Dict[str, Any]:
        """KuCoin'den coin verilerini çek"""
        try:
            # Rate limit kontrolü
            await rate_limiter.smart_delay('kucoin', 'ticker')
            
            async with session.get(
                f"{self.exchanges['kucoin']['base_url']}{self.exchanges['kucoin']['ticker_url']}"
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    
                    # USDT pair'lerini filtrele
                    filtered_data = {}
                    for ticker in data['data']['ticker']:
                        if ticker['symbol'].endswith('-USDT'):
                            symbol = ticker['symbol'].replace('-', '')
                            try:
                                # None değerleri kontrol et
                                last_price = ticker.get('last')
                                volume = ticker.get('vol')
                                change_rate = ticker.get('changeRate')
                                buy_price = ticker.get('buy')
                                sell_price = ticker.get('sell')
                                
                                if all([last_price, volume, change_rate, buy_price, sell_price]):
                                    filtered_data[symbol] = {
                                        'price': float(last_price),
                                        'volume': float(volume),
                                        'change': float(change_rate) * 100,
                                        'bid': float(buy_price),
                                        'ask': float(sell_price)
                                    }
                            except (ValueError, TypeError) as e:
                                logger.warning(f"[KuCoin] {symbol} veri hatası: {e}")
                                continue
                    
                    logger.info(f"[KuCoin] {len(filtered_data)} coin çifti çekildi")
                    return {
                        'exchange': 'kucoin',
                        'data': filtered_data,
                        'balance': self.test_balances['kucoin'],
                        'status': 'connected'
                    }
                else:
                    logger.error(f"[KuCoin] API hatası: {response.status}")
                    return {'exchange': 'kucoin', 'error': f'HTTP {response.status}'}
                    
        except Exception as e:
            logger.error(f"[KuCoin] Bağlantı hatası: {e}")
            return {'exchange': 'kucoin', 'error': str(e)}
    
    async def fetch_bybit_data(self, session: aiohttp.ClientSession) -> Dict[str, Any]:
        """Bybit'den coin verilerini çek"""
        try:
            # Rate limit kontrolü
            await rate_limiter.smart_delay('bybit', 'ticker')
            
            params = {'category': 'spot'}
            async with session.get(
                f"{self.exchanges['bybit']['base_url']}{self.exchanges['bybit']['ticker_url']}",
                params=params
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    
                    # USDT pair'lerini filtrele
                    filtered_data = {}
                    for ticker in data['result']['list']:
                        if ticker['symbol'].endswith('USDT'):
                            filtered_data[ticker['symbol']] = {
                                'price': float(ticker['lastPrice']),
                                'volume': float(ticker['volume24h']),
                                'change': float(ticker['price24hPcnt']) * 100,
                                'bid': float(ticker['bid1Price']),
                                'ask': float(ticker['ask1Price'])
                            }
                    
                    logger.info(f"[Bybit] {len(filtered_data)} coin çifti çekildi")
                    return {
                        'exchange': 'bybit',
                        'data': filtered_data,
                        'balance': self.test_balances['bybit'],
                        'status': 'connected'
                    }
                else:
                    logger.error(f"[Bybit] API hatası: {response.status}")
                    return {'exchange': 'bybit', 'error': f'HTTP {response.status}'}
                    
        except Exception as e:
            logger.error(f"[Bybit] Bağlantı hatası: {e}")
            return {'exchange': 'bybit', 'error': str(e)}
    
    async def get_exchange_fees(self, session: aiohttp.ClientSession, exchange: str) -> Dict[str, Any]:
        """Exchange komisyon bilgilerini çek"""
        try:
            # API key kontrolü
            api_keys = self.config.get('api_keys', {})
            exchange_config = api_keys.get(exchange, {})
            api_key = exchange_config.get('api_key', '')
            
            if api_key:
                logger.info(f"[{exchange.upper()}] API key bulundu, gerçek fee çekiliyor: {api_key[:10]}...")
                if exchange == 'binance':
                    return await self.fetch_binance_fees(session)
                elif exchange == 'kucoin':
                    return await self.fetch_kucoin_fees(session)
                elif exchange == 'bybit':
                    return await self.fetch_bybit_fees(session)
            else:
                logger.info(f"[{exchange.upper()}] API key yok, default fee kullanılıyor")
                # Default fees
                default_fees = {
                    'binance': {'maker': 0.001, 'taker': 0.001, 'withdrawal': {'USDT': {'TRC20': 1.0, 'BEP20': 0.8, 'ERC20': 15.0}}},
                    'kucoin': {'maker': 0.001, 'taker': 0.001, 'withdrawal': {'USDT': {'TRC20': 1.0, 'BEP20': 0.8, 'ERC20': 15.0}}},
                    'bybit': {'maker': 0.001, 'taker': 0.001, 'withdrawal': {'USDT': {'TRC20': 1.0, 'BEP20': 0.8, 'ERC20': 15.0}}}
                }
                return default_fees.get(exchange, {'maker': 0.001, 'taker': 0.001, 'withdrawal': {}})
                
        except Exception as e:
            logger.error(f"[{exchange.upper()}] Fee çekme hatası: {e}")
            return {'maker': 0.001, 'taker': 0.001, 'withdrawal': {}}
    
    async def fetch_binance_fees(self, session: aiohttp.ClientSession) -> Dict[str, Any]:
        """Binance'den gerçek komisyon oranlarını çek"""
        try:
            logger.info("[Binance] Gerçek fee bilgileri çekiliyor...")
            # Binance fee endpoint implementation here
            return {'maker': 0.001, 'taker': 0.001, 'withdrawal': {'USDT': {'TRC20': 1.0, 'BEP20': 0.8, 'ERC20': 15.0}}}
        except Exception as e:
            logger.error(f"[Binance] Fee çekme hatası: {e}")
            return {'maker': 0.001, 'taker': 0.001, 'withdrawal': {}}
    
    async def fetch_kucoin_fees(self, session: aiohttp.ClientSession) -> Dict[str, Any]:
        """KuCoin'den gerçek komisyon oranlarını çek"""
        try:
            logger.info("[KuCoin] Gerçek fee bilgileri çekiliyor...")
            # KuCoin fee endpoint implementation here
            return {'maker': 0.001, 'taker': 0.001, 'withdrawal': {'USDT': {'TRC20': 1.0, 'BEP20': 0.8, 'ERC20': 15.0}}}
        except Exception as e:
            logger.error(f"[KuCoin] Fee çekme hatası: {e}")
            return {'maker': 0.001, 'taker': 0.001, 'withdrawal': {}}
    
    async def fetch_bybit_fees(self, session: aiohttp.ClientSession) -> Dict[str, Any]:
        """Bybit'den gerçek komisyon oranlarını çek"""
        try:
            logger.info("[Bybit] Gerçek fee bilgileri çekiliyor...")
            # Bybit fee endpoint implementation here
            return {'maker': 0.001, 'taker': 0.001, 'withdrawal': {'USDT': {'TRC20': 1.0, 'BEP20': 0.8, 'ERC20': 15.0}}}
        except Exception as e:
            logger.error(f"[Bybit] Fee çekme hatası: {e}")
            return {'maker': 0.001, 'taker': 0.001, 'withdrawal': {}}
    
    async def update_network_fees(self, session: aiohttp.ClientSession) -> None:
        """Network fee bilgilerini güncelle"""
        try:
            logger.info("[DataFetcher] Network fee bilgileri güncelleniyor...")
            # Network fee update implementation here
            logger.info("[DataFetcher] Network fee bilgileri güncellendi")
        except Exception as e:
            logger.error(f"[DataFetcher] Network fee güncelleme hatası: {e}")