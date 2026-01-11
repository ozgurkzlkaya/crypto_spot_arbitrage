"""
Cross Exchange Opportunity Finder
Borsalar arası arbitraj fırsatlarını bulur
"""
import asyncio
import logging
from decimal import Decimal
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timezone
import json
from collections import deque

logger = logging.getLogger(__name__)

class CrossExchangeOpportunityFinder:
    """Borsalar arası arbitraj fırsatlarını bulan sınıf"""
    
    def __init__(self, min_profit_after_fees: float = 0.003, 
                 max_notional: float = 200,
                 preferred_pairs: List[str] = None,
                 liquidity_threshold: float = 100000,
                 test_mode: bool = False,
                 blacklist_pairs: Optional[List[str]] = None,
                 min_volume_24h_usdt: Optional[float] = None,
                 min_volatility_10m: Optional[float] = None,
                 dynamic_profit: Optional[Dict[str, float]] = None,
                 confirm_snapshots: int = 1,
                 top_opportunities: int = 10,
                 flash_threshold_pct: float = 0.02,
                 dynamic_volume_filter: bool = False,
                 min_volume_multiplier: float = 0.25,
                 min_orderbook_depth_usdt: float = 10000,
                 max_spread_percent: float = 0.1):
        self.min_profit_after_fees = Decimal(str(min_profit_after_fees))
        self.max_notional = Decimal(str(max_notional))
        self.preferred_pairs = preferred_pairs or ['BTCUSDT', 'ETHUSDT', 'BNBUSDT']
        self.liquidity_threshold = Decimal(str(liquidity_threshold))
        self.test_mode = test_mode
        self.blacklist_pairs = set((blacklist_pairs or []))
        self.min_volume_24h_usdt = Decimal(str(min_volume_24h_usdt)) if min_volume_24h_usdt is not None else None
        self.min_volatility_10m = Decimal(str(min_volatility_10m)) if min_volatility_10m is not None else None
        self.confirm_snapshots = max(1, int(confirm_snapshots))
        self.top_opportunities = max(1, int(top_opportunities))
        # Son 10 dakikalık fiyat penceresi (saniyelik örneklem varsayımıyla ~600)
        self._price_window: Dict[Tuple[str,str], deque] = {}
        self._price_window_size = 600
        self.flash_threshold = Decimal(str(flash_threshold_pct))
        
        # Dinamik volume filter parametreleri
        self.dynamic_volume_filter = dynamic_volume_filter
        self.min_volume_multiplier = Decimal(str(min_volume_multiplier))
        self.min_orderbook_depth_usdt = Decimal(str(min_orderbook_depth_usdt))
        self.max_spread_percent = Decimal(str(max_spread_percent))
        self.exchange_avg_volume = None  # Runtime'da hesaplanacak
        
        # Fee rates - optimize edilmiş değerler
        self.fee_rates = {
            'binance': {'taker': Decimal('0.0012'), 'maker': Decimal('0.0012')},  # 0.12% (BNB ile ödeme)
            'kucoin': {'taker': Decimal('0.0015'), 'maker': Decimal('0.0015')},  # 0.15%
            'okx': {'taker': Decimal('0.0012'), 'maker': Decimal('0.0012')}      # 0.12%
        }
        
        # Slippage rates - optimize edilmiş değerler
        self.slippage_rates = {
            'binance': Decimal('0.0008'),  # 0.08% slippage
            'kucoin': Decimal('0.0010'),   # 0.10% slippage
            'okx': Decimal('0.0008')       # 0.08% slippage
        }
        
        # Dynamic profit thresholds - test için sabit değerler
        self.dynamic_profit = dynamic_profit or {
            'majors_threshold': Decimal('0.001'),  # Major coins için %0.1
            'default_threshold': Decimal('0.002')  # Diğerleri için %0.2
        }
        
        # Snapshot confirmation tracking
        self._snapshot_counts = {}
        
        # Dashboard için son fırsatları sakla
        self.last_opportunities = []

    def _update_price_window(self, exchange: str, symbol: str, price: Decimal):
        key = (exchange, symbol)
        dq = self._price_window.get(key)
        if dq is None:
            dq = deque(maxlen=self._price_window_size)
            self._price_window[key] = dq
        dq.append(float(price))

    def _calc_volatility(self, exchange: str, symbol: str) -> Optional[Decimal]:
        key = (exchange, symbol)
        dq = self._price_window.get(key)
        if not dq or len(dq) < 10:
            return None
        avg = sum(dq) / len(dq)
        if avg == 0:
            return None
        var = sum((p - avg) ** 2 for p in dq) / len(dq)
        std = var ** 0.5
        return Decimal(str(std / avg))

    def _avg_price(self, exchange: str, symbol: str) -> Optional[Decimal]:
        key = (exchange, symbol)
        dq = self._price_window.get(key)
        if not dq:
            return None
        return Decimal(str(sum(dq) / len(dq)))

    async def _get_24h_volume_usdt(self, exchanges: Dict[str, Any], symbol: str) -> Optional[Decimal]:
        """Tüm exchange'lerden 24h volume verisi al"""
        # Tüm exchange'leri dene
        for exchange_name, exchange in exchanges.items():
            if hasattr(exchange, 'get_24h_volume_usdt'):
                try:
                    v = await exchange.get_24h_volume_usdt(symbol)
                    if v is not None and v > 0:
                        return v
                except Exception as e:
                    if self.test_mode:
                        logger.debug(f"[TEST] {exchange_name} volume hatası: {e}")
                    continue
                    
        # Hiçbirinden alamadıysak None döndür
        if self.test_mode:
            logger.debug(f"[TEST] {symbol} için hiçbir exchange'den volume alınamadı")
        return None
        
        # Exchange fee rates (maker/taker)
        self.fee_rates = {
            'binance': {'maker': Decimal('0.001'), 'taker': Decimal('0.001')},
            'kucoin': {'maker': Decimal('0.001'), 'taker': Decimal('0.001')},
            'okx': {'maker': Decimal('0.0008'), 'taker': Decimal('0.001')}
        }
        
    async def find_opportunities(self, exchanges: Dict[str, Any], 
                               symbols: List[str]) -> List[Dict[str, Any]]:
        """Borsalar arası arbitraj fırsatlarını bul"""
        opportunities = []
        
        try:
            # Her sembol için fırsat ara
            active_symbols: List[str] = []
            for symbol in symbols:
                if symbol not in self.preferred_pairs:
                    continue
                if symbol in self.blacklist_pairs:
                    if self.test_mode:
                        logger.info(f"[TEST] {symbol} blacklist nedeniyle atlandı")
                    continue
                    
                # Test modunda volume filter'ı bypass et
                if self.test_mode:
                    # Test modunda volume kontrolü yapma, direkt devam et
                    logger.info(f"[TEST] {symbol} volume filter bypass edildi (test mode)")
                else:
                    # Gerçek modda volume kontrolü yap
                    vol24 = await self._get_24h_volume_usdt(exchanges, symbol)
                    
                    # Dinamik volume threshold hesapla
                    if self.dynamic_volume_filter and hasattr(self, 'exchange_avg_volume') and self.exchange_avg_volume is not None:
                        # Exchange ortalaması * multiplier kullan
                        dynamic_threshold = self.exchange_avg_volume * self.min_volume_multiplier
                        min_volume_threshold = max(dynamic_threshold, self.min_volume_24h_usdt)
                    else:
                        # Statik threshold kullan
                        min_volume_threshold = self.min_volume_24h_usdt
                    
                    if vol24 is None:
                        logger.warning(f"[WARN] {symbol} volume verisi alınamadı")
                        continue
                        
                    # min_volume_threshold None olabilir, kontrol et
                    if min_volume_threshold is not None and vol24 < min_volume_threshold:
                        logger.info(f"[INFO] {symbol} volume yetersiz: {vol24} < {min_volume_threshold}")
                        continue

                active_symbols.append(symbol)

                # Exchange'ler arası fiyat karşılaştırması
                symbol_opportunities = await self._find_symbol_opportunities(
                    exchanges, symbol
                )
                opportunities.extend(symbol_opportunities)
                
        except Exception as e:
            logger.error(f"[ERR] Fırsat arama hatası: {e}")
            
        # Fırsatları güven puanına ve kâra göre sırala; ilk N tanesini döndür
        opportunities.sort(key=lambda x: (x.get('confidence', 0), x['net_profit_pct']), reverse=True)
        
        # Dashboard için son fırsatları sakla
        self.last_opportunities = opportunities[: self.top_opportunities]
        
        return self.last_opportunities
        
    async def _find_symbol_opportunities(self, exchanges: Dict[str, Any], 
                                       symbol: str) -> List[Dict[str, Any]]:
        """Belirli bir sembol için fırsatları bul"""
        opportunities = []
        
        try:
            # Tüm exchange'lerden fiyat bilgisi al
            prices = {}
            order_books = {}
            
            for exchange_name, exchange in exchanges.items():
                try:
                    # Sembol bu borsada listeleniyor mu?
                    listed = await exchange.is_symbol_listed(symbol)
                    if not listed:
                        if self.test_mode:
                            logger.info(f"[TEST] {exchange_name} {symbol} listede yok, atlandı")
                        continue
                    # Fiyat bilgisi al
                    price = exchange.get_price(symbol)
                    if price and exchange.is_price_fresh(symbol, 30):
                        prices[exchange_name] = price
                        
                    # Order book bilgisi al
                    order_book = await exchange.get_order_book(symbol)
                    if order_book and 'bids' in order_book and 'asks' in order_book:
                        order_books[exchange_name] = order_book
                    elif order_book and 'error' in order_book and self.test_mode:
                        logger.info(f"[TEST] {exchange_name} {symbol} order book hata: {order_book['error']}")
                        
                except Exception as e:
                    logger.warning(f"[WARN] {exchange_name} {symbol} verisi alınamadı: {e}")
                    
            # En az 2 exchange'den sipariş defteri varsa fırsat ara (fiyat olmasa bile)
            if len(order_books) >= 2:
                if self.test_mode:
                    logger.info(f"[TEST] {symbol} için {len(order_books)} exchange'den order book alındı: {list(order_books.keys())}")
                opportunities = await self._calculate_arbitrage_opportunities(
                    symbol, order_books
                )
            elif self.test_mode:
                logger.info(f"[TEST] {symbol} için yeterli order book yok: {len(order_books)} exchange")
                
        except Exception as e:
            logger.error(f"[ERR] {symbol} fırsat arama hatası: {e}")
            
        return opportunities
        
    async def _calculate_arbitrage_opportunities(self, symbol: str, 
                                               order_books: Dict[str, Dict]) -> List[Dict[str, Any]]:
        """Arbitraj fırsatlarını hesapla"""
        opportunities = []
        
        try:
            # Tüm exchange çiftleri için fırsat ara (sipariş defteri olan borsalar)
            exchange_names = list(order_books.keys())
            
            for i in range(len(exchange_names)):
                for j in range(i + 1, len(exchange_names)):
                    exchange1 = exchange_names[i]
                    exchange2 = exchange_names[j]
                    
                    # Her iki yönde arbitraj kontrolü
                    opportunities.extend(
                        await self._check_arbitrage_direction(
                            symbol, exchange1, exchange2, order_books
                        )
                    )
                    
        except Exception as e:
            logger.error(f"[ERR] Arbitraj hesaplama hatası: {e}")
            
        return opportunities
        
    async def _check_arbitrage_direction(self, symbol: str, 
                                       buy_exchange: str, sell_exchange: str,
                                       order_books: Dict[str, Dict]) -> List[Dict[str, Any]]:
        """Belirli bir yönde arbitraj kontrolü"""
        opportunities = []
        
        try:
            # Order book bilgileri
            buy_order_book = order_books.get(buy_exchange)
            sell_order_book = order_books.get(sell_exchange)
            
            if not buy_order_book or not sell_order_book:
                return opportunities
                
            # En iyi fiyatları al - güvenli erişim
            if not buy_order_book.get('asks') or len(buy_order_book['asks']) == 0:
                if self.test_mode:
                    logger.info(f"[TEST] {buy_exchange} {symbol} için ask verisi yok")
                return opportunities
                
            if not sell_order_book.get('bids') or len(sell_order_book['bids']) == 0:
                if self.test_mode:
                    logger.info(f"[TEST] {sell_exchange} {symbol} için bid verisi yok")
                return opportunities
            
            best_buy_price = Decimal(str(buy_order_book['asks'][0][0]))  # En düşük ask
            best_sell_price = Decimal(str(sell_order_book['bids'][0][0]))  # En yüksek bid
            # Volatilite penceresini güncelle ve flash-arb sapması için temel
            self._update_price_window(buy_exchange, symbol, best_buy_price)
            self._update_price_window(sell_exchange, symbol, best_sell_price)
            
            # Spread hesapla
            spread = (best_sell_price - best_buy_price) / best_buy_price
            
            # Komisyon ve slipaj hesapla
            buy_fee = self.fee_rates[buy_exchange]['taker']
            sell_fee = self.fee_rates[sell_exchange]['taker']
            buy_slippage = self.slippage_rates[buy_exchange]
            sell_slippage = self.slippage_rates[sell_exchange]
            
            total_fees = buy_fee + sell_fee
            total_slippage = buy_slippage + sell_slippage
            
            # Anomali (flash arbitrage) tespiti: hareketli ortalamadan sapma
            avg_buy = self._avg_price(buy_exchange, symbol)
            avg_sell = self._avg_price(sell_exchange, symbol)
            flash_flag = False
            if avg_buy and avg_buy > 0:
                dev_buy = abs(best_buy_price - avg_buy) / avg_buy
                if dev_buy >= self.flash_threshold:
                    flash_flag = True
                    logger.warning(f"[FLASH] {symbol} {buy_exchange} alış fiyatı anomali: sapma %{float(dev_buy*100):.2f}")
            if avg_sell and avg_sell > 0:
                dev_sell = abs(best_sell_price - avg_sell) / avg_sell
                if dev_sell >= self.flash_threshold:
                    flash_flag = True
                    logger.warning(f"[FLASH] {symbol} {sell_exchange} satış fiyatı anomali: sapma %{float(dev_sell*100):.2f}")

            # Net kâr hesapla
            net_profit_pct = spread - total_fees - total_slippage
            
            # Stablecoin arbitrajı için özel kontrol
            stablecoins = {'USDCUSDT', 'DAIUSDT', 'BUSDUSDT', 'TUSDUSDT', 'FDUSDUSDT', 'USDTUSDT'}
            if symbol.upper() in stablecoins:
                # Stablecoin arbitrajında spread çok küçük olabilir, slippage ve fee düşük tut
                total_slippage = total_slippage * Decimal('0.3')  # %70 düşür (stablecoin'de çok düşük slippage)
                total_fees = total_fees * Decimal('0.9')  # %10 düşür (maker fee kullanılabilir)
                net_profit_pct = spread - total_fees - total_slippage
                
            # Market depth analysis - 5 seviye derinlik kontrolü
            depth_score = await self._calculate_market_depth(buy_order_book, sell_order_book, best_buy_price, best_sell_price)
            if depth_score < Decimal('0.7'):  # %70'den az derinlik
                if self.test_mode:
                    logger.info(f"[DEPTH] {symbol} {buy_exchange}->{sell_exchange} yetersiz derinlik: {depth_score:.2f}")
                return opportunities
            
            # Dinamik kâr eşiği (coin tipine göre) - önce hesapla
            symbol_upper = symbol.upper()
            
            # Coin kategorilerini belirle
            stablecoins = {'USDCUSDT', 'DAIUSDT', 'BUSDUSDT', 'TUSDUSDT', 'FDUSDUSDT'}
            fast_transfer = {'TRXUSDT', 'SOLUSDT', 'XRPUSDT', 'LTCUSDT', 'XLMUSDT', 'DOGEUSDT'}
            majors = {'BTCUSDT', 'ETHUSDT', 'BNBUSDT'}
            
            # Threshold seç
            if symbol_upper in stablecoins:
                base_threshold = Decimal(str(self.dynamic_profit.get('stablecoin_threshold', 0.0005)))
            elif symbol_upper in fast_transfer:
                base_threshold = Decimal(str(self.dynamic_profit.get('fast_transfer_threshold', 0.001)))
            elif symbol_upper in majors:
                base_threshold = Decimal(str(self.dynamic_profit.get('majors_threshold', 0.002)))
            else:
                base_threshold = Decimal(str(self.dynamic_profit.get('default_threshold', 0.0015)))
            # Volatilite düşükse eşiği düşür, yüksekse yükselt
            vol_buy = self._calc_volatility(buy_exchange, symbol)
            adj = Decimal('0')
            if vol_buy is not None and self.min_volatility_10m is not None:
                if vol_buy < self.min_volatility_10m:
                    adj = Decimal('-0.0015')  # ~0.15% düşür
                elif vol_buy > (self.min_volatility_10m * 2):
                    adj = Decimal('0.0015')   # ~0.15% artır
            # Test modunda min_profit_after_fees'ı direkt kullan (optimize edilmiş)
            if self.test_mode:
                # Test modunda daha agresif threshold kullan
                base_threshold = self.min_profit_after_fees
            else:
                # Normal modda dinamik threshold
                base_threshold = max(self.min_profit_after_fees, base_threshold + adj)
                
            # Zaman bazlı threshold multiplier uygula
            time_multiplier = self._get_time_based_threshold_multiplier(datetime.now(timezone.utc))
            min_profit_threshold = base_threshold * time_multiplier
            
            # Test modunda tüm fırsatları logla - detaylı profit calc trace
            if self.test_mode:
                current_time = datetime.now(timezone.utc)
                # Coin kategorisini belirle
                coin_category = "default"
                if symbol_upper in stablecoins:
                    coin_category = "stablecoin"
                elif symbol_upper in fast_transfer:
                    coin_category = "fast_transfer"
                elif symbol_upper in majors:
                    coin_category = "major"
                    
                logger.info(f"[PROFIT_TRACE] {symbol} {buy_exchange}->{sell_exchange} ({coin_category}):")
                logger.info(f"  Buy Price: {best_buy_price} (from {buy_exchange})")
                logger.info(f"  Sell Price: {best_sell_price} (from {sell_exchange})")
                logger.info(f"  Raw Spread: {float(spread*100):.4f}%")
                logger.info(f"  Buy Fee: {float(buy_fee*100):.4f}%")
                logger.info(f"  Sell Fee: {float(sell_fee*100):.4f}%")
                logger.info(f"  Total Fees: {float(total_fees*100):.4f}%")
                logger.info(f"  Buy Slippage: {float(buy_slippage*100):.4f}%")
                logger.info(f"  Sell Slippage: {float(sell_slippage*100):.4f}%")
                logger.info(f"  Total Slippage: {float(total_slippage*100):.4f}%")
                logger.info(f"  Net Profit: {float(net_profit_pct*100):.4f}%")
                logger.info(f"  Base Threshold: {float(base_threshold*100):.4f}%")
                logger.info(f"  Time Multiplier: {float(time_multiplier):.2f}x")
                logger.info(f"  Min Threshold: {float(min_profit_threshold*100):.4f}%")
                logger.info(f"  Current Time: {current_time.strftime('%H:%M:%S')} UTC")
                logger.info(f"  Flash Flag: {flash_flag}")
                logger.info(f"  Passes Threshold: {net_profit_pct >= min_profit_threshold}")
            
            # Minimum kâr eşiğini kontrol et (flash tespit edilirse işlem yapma)
            if self.test_mode:
                logger.info(f"[THRESHOLD_TRACE] {symbol} {buy_exchange}->{sell_exchange}:")
                logger.info(f"  Flash Flag: {flash_flag}")
                logger.info(f"  Net Profit: {float(net_profit_pct*100):.4f}%")
                logger.info(f"  Min Threshold: {float(min_profit_threshold*100):.4f}%")
                logger.info(f"  Passes Threshold: {net_profit_pct >= min_profit_threshold}")
                if flash_flag:
                    logger.info(f"  REJECTED: Flash arbitrage detected")
                elif net_profit_pct < min_profit_threshold:
                    logger.info(f"  REJECTED: Net profit {float(net_profit_pct*100):.4f}% < threshold {float(min_profit_threshold*100):.4f}%")
                else:
                    logger.info(f"  PASSED: All threshold checks passed")
            
            if (not flash_flag) and net_profit_pct >= min_profit_threshold:
                # Likidite kontrolü
                buy_liquidity = Decimal(str(buy_order_book['asks'][0][1]))  # miktar (base)
                sell_liquidity = Decimal(str(sell_order_book['bids'][0][1]))  # miktar (base)
                min_liquidity = min(buy_liquidity, sell_liquidity)
                # Notional likidite (USDT): base miktar * alış fiyatı
                min_liquidity_notional = min_liquidity * best_buy_price
                
                # Test modunda likidite detaylarını logla
                if self.test_mode:
                    logger.info(f"[LIQUIDITY_TRACE] {symbol} {buy_exchange}->{sell_exchange}:")
                    logger.info(f"  Buy Liquidity: {buy_liquidity} {symbol.replace('USDT', '')}")
                    logger.info(f"  Sell Liquidity: {sell_liquidity} {symbol.replace('USDT', '')}")
                    logger.info(f"  Min Liquidity: {min_liquidity} {symbol.replace('USDT', '')}")
                    logger.info(f"  Min Liquidity Notional: {min_liquidity_notional} USDT")
                    logger.info(f"  Liquidity Threshold: {self.liquidity_threshold} USDT")
                    logger.info(f"  Passes Liquidity: {min_liquidity_notional >= self.liquidity_threshold}")
                
                if min_liquidity_notional >= self.liquidity_threshold:
                    # Snapshot doğrulama
                    key = (buy_exchange, sell_exchange, symbol)
                    self._snapshot_counts[key] = self._snapshot_counts.get(key, 0) + 1
                    
                    # Test modunda snapshot confirmation'ı bypass et
                    if not self.test_mode and self._snapshot_counts[key] < self.confirm_snapshots:
                        logger.info(f"[INFO] {symbol} {buy_exchange}->{sell_exchange} snapshot {self._snapshot_counts[key]}/{self.confirm_snapshots}")
                        return opportunities
                    elif self.test_mode:
                        logger.info(f"[TEST] {symbol} {buy_exchange}->{sell_exchange} snapshot {self._snapshot_counts[key]}/{self.confirm_snapshots} (test mode - bypass)")
                    # Güven puanı: süreklilik (snapshot), likidite ve slipaj riski
                    liquidity_score = min(Decimal('1'), (min_liquidity_notional / (self.liquidity_threshold * 2)))
                    slippage_risk = min(Decimal('1'), total_slippage / Decimal('0.005'))  # 0.5% referans
                    persistence = Decimal(str(self._snapshot_counts.get((buy_exchange, sell_exchange, symbol), 1))) / Decimal(str(self.confirm_snapshots))
                    confidence = float(max(Decimal('0'), min(Decimal('1'), liquidity_score * (Decimal('1') - slippage_risk) * persistence)))

                    # Maksimum işlem tutarını belirle
                    max_amount = min(
                        min_liquidity,
                        self.max_notional / best_buy_price
                    )
                    
                    # Kâr hesapla
                    gross_profit = (best_sell_price - best_buy_price) * max_amount
                    total_costs = (total_fees + total_slippage) * best_buy_price * max_amount
                    net_profit = gross_profit - total_costs
                    
                    # Gelişmiş scoring sistemi
                    # 1. Profit Score (40%): Net profit percentage
                    profit_score = float(net_profit_pct * 100) * 40
                    
                    # 2. Liquidity Score (25%): Likidite ne kadar yüksekse o kadar iyi
                    liquidity_score = min(float(min_liquidity_notional / (self.liquidity_threshold * 5)), 1.0) * 25
                    
                    # 3. Confidence Score (20%): Fırsat güvenilirliği
                    confidence_score = confidence * 20
                    
                    # 4. Volume Score (10%): İşlem hacmi
                    volume_score = min(float(max_amount * best_buy_price / 100), 1.0) * 10
                    
                    # 5. Speed Score (5%): Transfer hızı (stablecoin ve fast transfer coinler bonus)
                    speed_score = 0
                    if symbol_upper in stablecoins:
                        speed_score = 5  # Stablecoin: en hızlı
                    elif symbol_upper in fast_transfer:
                        speed_score = 4  # Fast transfer: hızlı
                    elif symbol_upper in majors:
                        speed_score = 3  # Major: orta
                    else:
                        speed_score = 2  # Default: yavaş
                    
                    # Toplam score
                    total_score = profit_score + liquidity_score + confidence_score + volume_score + speed_score
                    
                    # Trade amount - kullanıcı isteği: 40 USDT
                    trade_amount_usdt = Decimal('40.0')  # 40 USDT
                    trade_amount_coins = trade_amount_usdt / best_buy_price
                    
                    opportunity = {
                        'symbol': symbol,
                        'buy_exchange': buy_exchange,
                        'sell_exchange': sell_exchange,
                        'buy_price': best_buy_price,
                        'sell_price': best_sell_price,
                        'spread_pct': float(spread * 100),
                        'net_profit_pct': float(net_profit_pct * 100),
                        'max_amount': max_amount,
                        'trade_amount': float(trade_amount_usdt),  # USDT değeri
                        'amount': float(trade_amount_coins),  # coin miktarı
                        'gross_profit': gross_profit,
                        'net_profit': net_profit,
                        'net_profit_usdt': float(net_profit),
                        'total_fees': total_fees,
                        'total_slippage': total_slippage,
                        'liquidity': min_liquidity,
                        'timestamp': datetime.now(timezone.utc),
                        'score': total_score,
                        'confidence': confidence,
                        'coin_category': coin_category,
                        'scores': {
                            'profit': profit_score,
                            'liquidity': liquidity_score,
                            'confidence': confidence_score,
                            'volume': volume_score,
                            'speed': speed_score
                        }
                    }
                    
                    opportunities.append(opportunity)
                    
                    logger.info(
                        f"[OPP] Cross-Exchange: {symbol} "
                        f"{buy_exchange}->{sell_exchange} "
                        f"Kar: %{net_profit_pct * 100:.3f} "
                        f"Tutar: {max_amount:.4f} "
                        f"Net Kar: ${net_profit:.2f}"
                    )
                else:
                    # Likidite yetersiz
                    if self.test_mode:
                        logger.info(f"[REJECTED] {symbol} {buy_exchange}->{sell_exchange} - Insufficient liquidity: {min_liquidity_notional} < {self.liquidity_threshold}")
            else:
                # Threshold veya flash check başarısız
                if self.test_mode and not flash_flag:
                    logger.info(f"[REJECTED] {symbol} {buy_exchange}->{sell_exchange} - Profit threshold not met")
                    
        except Exception as e:
            logger.error(f"[ERR] Arbitraj yön kontrolü hatası: {e}")
            
        return opportunities
        
    def get_opportunity_summary(self, opportunities: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Fırsat özeti oluştur"""
        if not opportunities:
            return {
                'total_opportunities': 0,
                'total_potential_profit': Decimal('0'),
                'best_opportunity': None,
                'symbols': [],
                'exchanges': []
            }
            
        total_profit = sum(Decimal(str(opp['net_profit'])) for opp in opportunities)
        best_opportunity = max(opportunities, key=lambda x: x['score'])
        
        symbols = list(set(opp['symbol'] for opp in opportunities))
        exchanges = list(set(
            opp['buy_exchange'] for opp in opportunities
        ) | set(
            opp['sell_exchange'] for opp in opportunities
        ))
        
        return {
            'total_opportunities': len(opportunities),
            'total_potential_profit': total_profit,
            'best_opportunity': best_opportunity,
            'symbols': symbols,
            'exchanges': exchanges,
            'avg_profit_pct': sum(opp['net_profit_pct'] for opp in opportunities) / len(opportunities)
        }
        
    async def _calculate_market_depth(self, buy_order_book: Dict, sell_order_book: Dict, 
                                    best_buy_price: Decimal, best_sell_price: Decimal) -> Decimal:
        """Market depth analysis - 5 seviye derinlik kontrolü"""
        try:
            # Buy side depth (5 seviye)
            buy_depth_score = Decimal('0')
            if buy_order_book.get('asks') and len(buy_order_book['asks']) >= 5:
                total_volume = Decimal('0')
                target_volume = self.max_notional / best_buy_price  # Hedef volume
                
                for i in range(min(5, len(buy_order_book['asks']))):
                    price = Decimal(str(buy_order_book['asks'][i][0]))
                    volume = Decimal(str(buy_order_book['asks'][i][1]))
                    total_volume += volume
                    
                    if total_volume >= target_volume:
                        buy_depth_score = Decimal('1.0')
                        break
                        
                if buy_depth_score == Decimal('0'):
                    buy_depth_score = min(Decimal('1.0'), total_volume / target_volume)
            
            # Sell side depth (5 seviye)
            sell_depth_score = Decimal('0')
            if sell_order_book.get('bids') and len(sell_order_book['bids']) >= 5:
                total_volume = Decimal('0')
                target_volume = self.max_notional / best_sell_price  # Hedef volume
                
                for i in range(min(5, len(sell_order_book['bids']))):
                    price = Decimal(str(sell_order_book['bids'][i][0]))
                    volume = Decimal(str(sell_order_book['bids'][i][1]))
                    total_volume += volume
                    
                    if total_volume >= target_volume:
                        sell_depth_score = Decimal('1.0')
                        break
                        
                if sell_depth_score == Decimal('0'):
                    sell_depth_score = min(Decimal('1.0'), total_volume / target_volume)
            
            # Ortalama depth score
            return (buy_depth_score + sell_depth_score) / Decimal('2')
            
        except Exception as e:
            logger.error(f"[ERR] Market depth hesaplama hatası: {e}")
            return Decimal('0.5')  # Varsayılan orta değer
            
    def _get_time_based_threshold_multiplier(self, current_time: datetime) -> Decimal:
        """Zaman bazlı threshold multiplier hesapla"""
        try:
            # Config'den zaman bazlı strateji ayarlarını al
            time_config = {
                'enabled': True,
                'high_volatility_hours': {'start': '09:30', 'end': '11:30', 'multiplier': 0.6},
                'low_volatility_hours': {'start': '22:00', 'end': '06:00', 'multiplier': 1.5},
                'default_multiplier': 1.0
            }
            
            if not time_config.get('enabled', False):
                return Decimal('1.0')
                
            current_hour = current_time.hour
            current_minute = current_time.minute
            current_time_str = f"{current_hour:02d}:{current_minute:02d}"
            
            # High volatility hours (09:30-11:30)
            if self._is_time_in_range(current_time_str, time_config['high_volatility_hours']['start'], 
                                    time_config['high_volatility_hours']['end']):
                return Decimal(str(time_config['high_volatility_hours']['multiplier']))
                
            # Low volatility hours (22:00-06:00)
            if self._is_time_in_range(current_time_str, time_config['low_volatility_hours']['start'], 
                                    time_config['low_volatility_hours']['end']):
                return Decimal(str(time_config['low_volatility_hours']['multiplier']))
                
            return Decimal(str(time_config['default_multiplier']))
            
        except Exception as e:
            logger.error(f"[ERR] Zaman bazlı threshold hesaplama hatası: {e}")
            return Decimal('1.0')
            
    def _is_time_in_range(self, current_time: str, start_time: str, end_time: str) -> bool:
        """Zaman aralığında olup olmadığını kontrol et"""
        try:
            current = datetime.strptime(current_time, "%H:%M").time()
            start = datetime.strptime(start_time, "%H:%M").time()
            end = datetime.strptime(end_time, "%H:%M").time()
            
            # Gece yarısını geçen aralıklar için özel kontrol (22:00-06:00)
            if start > end:
                return current >= start or current <= end
            else:
                return start <= current <= end
                
        except Exception as e:
            logger.error(f"[ERR] Zaman aralığı kontrol hatası: {e}")
            return False
