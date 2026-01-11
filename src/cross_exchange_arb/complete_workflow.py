"""
COMPLETE CROSS-EXCHANGE ARBITRAGE WORKFLOW
Tam iş akışı: "tüm coinleri çek, ortakları al, farkları tara, maliyetleri çıkar, 
net karı hesapla, sırala, uygula"

A. Temel İlke:
1. Her borsadan tüm USDT-bazlı pariteleri çek
2. Ortak coin listesi = kesişim (intersection)
3. best_bid, best_ask, volume, depth bilgilerini çek
4. Brüt farkı hesapla, masrafları çıkar
5. Net profit hesapla ve filtrele
6. Score ile sırala
7. En iyi adayı execute et
8. Bakiyeleri güncelle ve logla
"""

import asyncio
import aiohttp
import logging
from typing import Dict, List, Any, Optional, Tuple, Set
from decimal import Decimal, getcontext
from datetime import datetime, timedelta
import json

# Decimal precision
getcontext().prec = 28

logger = logging.getLogger(__name__)

class CompleteWorkflow:
    """Tam arbitraj iş akışı"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        
        # Exchange URLs
        self.exchanges = {
            'binance': 'https://api.binance.com',
            'kucoin': 'https://api.kucoin.com',
            'okx': 'https://www.okx.com'
        }
        
        # Parametreler
        cross_config = config.get('cross_exchange', {})
        thresholds = cross_config.get('thresholds', {})
        
        self.MIN_NET_PROFIT_USDT = Decimal(str(thresholds.get('MIN_NET_PROFIT_USDT', 1.0)))
        self.MIN_NET_PROFIT_PCT = Decimal(str(thresholds.get('MIN_NET_PROFIT_PCT', 0.0015)))
        self.MIN_LIQUIDITY_AT_PRICE_USDT = Decimal(str(thresholds.get('MIN_LIQUIDITY_VOLUME', 1000)))
        self.MIN_VOLUME_24H = Decimal('50000')  # 50k USDT
        
        # Execution
        exec_config = cross_config.get('execution', {})
        self.max_order_notional_usdt = Decimal(str(exec_config.get('max_order_notional', 200)))
        self.fill_threshold = Decimal(str(exec_config.get('fill_threshold', 0.95)))
        self.use_simultaneous_if_hot_balances = True
        
        # Fees
        self.default_taker_fee = Decimal('0.001')  # 0.1%
        self.default_maker_fee = Decimal('0.001')  # 0.1%
        
        # Slippage
        self.base_slippage_buffer_pct = Decimal('0.002')  # 0.2%
        
        # Network preferences (ERC-20 engellendi)
        self.prefer_networks = ['TRC20', 'BEP20', 'SOL', 'XRPL', 'MATIC', 'AVAX', 'ARBITRUM']
        self.blocked_networks = ['ERC20']  # Yüksek gas fee
        
        # Risk
        self.max_concurrent_arbs = exec_config.get('max_concurrent_arbs', 2)
        self.max_daily_loss_usdt = Decimal(str(cross_config.get('max_daily_loss', 25)))
        
        # Scan
        self.tick_interval_ms = cross_config.get('scan_interval_ms', 800)
        self.MAX_DATA_AGE_MS = 800  # Data freshness
        
        # State
        self.common_symbols: Set[str] = set()
        self.symbol_data_cache: Dict[str, Dict] = {}
        self.active_trades: List[str] = []
        self.daily_pnl = Decimal('0')
        self.daily_trades = []
        
        # Scoring weights
        weights = cross_config.get('scoring_weights', {})
        self.alpha = Decimal(str(weights.get('fee', 0.6)))
        self.beta = Decimal(str(weights.get('slippage', 0.8)))
        self.gamma = Decimal(str(weights.get('latency', 0.4)))
        self.delta = Decimal(str(weights.get('liquidity', 0.7)))
        
        logger.info("[CompleteWorkflow] Initialized - Full workflow ready")
    
    async def step_1_fetch_all_symbols(self) -> Dict[str, Set[str]]:
        """
        STEP 1: Her borsadan tüm USDT-bazlı pariteleri çek
        
        Returns:
            {'binance': {symbols}, 'kucoin': {symbols}, 'okx': {symbols}}
        """
        try:
            logger.info("[Step1] Tüm borsalardan USDT pariteleri çekiliyor...")
            
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
                tasks = [
                    self._fetch_binance_usdt_pairs(session),
                    self._fetch_kucoin_usdt_pairs(session),
                    self._fetch_okx_usdt_pairs(session)
                ]
                
                results = await asyncio.gather(*tasks, return_exceptions=True)
                
                symbol_sets = {
                    'binance': results[0] if not isinstance(results[0], Exception) else set(),
                    'kucoin': results[1] if not isinstance(results[1], Exception) else set(),
                    'okx': results[2] if not isinstance(results[2], Exception) else set()
                }
                
                for exchange, symbols in symbol_sets.items():
                    logger.info(f"[Step1] {exchange}: {len(symbols)} USDT pair")
                
                return symbol_sets
                
        except Exception as e:
            logger.error(f"[Step1] Hata: {e}")
            return {}
    
    async def _fetch_binance_usdt_pairs(self, session: aiohttp.ClientSession) -> Set[str]:
        """Binance USDT pairs"""
        try:
            url = f"{self.exchanges['binance']}/api/v3/exchangeInfo"
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    return {
                        s['symbol'] for s in data.get('symbols', [])
                        if s['symbol'].endswith('USDT') and s['status'] == 'TRADING'
                    }
        except Exception as e:
            logger.error(f"[Binance] Symbol fetch error: {e}")
        return set()
    
    async def _fetch_kucoin_usdt_pairs(self, session: aiohttp.ClientSession) -> Set[str]:
        """KuCoin USDT pairs"""
        try:
            url = f"{self.exchanges['kucoin']}/api/v1/symbols"
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    return {
                        s['symbol'].replace('-', '') for s in data.get('data', [])
                        if s['symbol'].endswith('-USDT') and s.get('enableTrading', False)
                    }
        except Exception as e:
            logger.error(f"[KuCoin] Symbol fetch error: {e}")
        return set()
    
    async def _fetch_okx_usdt_pairs(self, session: aiohttp.ClientSession) -> Set[str]:
        """OKX USDT pairs"""
        try:
            url = f"{self.exchanges['okx']}/api/v5/public/instruments?instType=SPOT"
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    return {
                        s['instId'].replace('-', '') for s in data.get('data', [])
                        if s['instId'].endswith('-USDT') and s.get('state', '') == 'live'
                    }
        except Exception as e:
            logger.error(f"[OKX] Symbol fetch error: {e}")
        return set()
    
    def step_2_find_common_symbols(self, symbol_sets: Dict[str, Set[str]]) -> Set[str]:
        """
        STEP 2: Ortak coin listesi = kesişim (intersection)
        Sadece üç borsada da olan coinlere bak
        
        Returns:
            Ortak USDT pair'leri
        """
        try:
            if not symbol_sets or len(symbol_sets) < 3:
                logger.warning("[Step2] Yetersiz exchange data")
                return set()
            
            # Intersection (kesişim)
            common = (symbol_sets.get('binance', set()) & 
                     symbol_sets.get('kucoin', set()) & 
                     symbol_sets.get('okx', set()))
            
            self.common_symbols = common
            
            logger.info(f"[Step2] Ortak coinler: {len(common)} USDT pair")
            
            # Öncelikli coinleri logla
            preferred = ['TRXUSDT', 'XLMUSDT', 'XRPUSDT', 'LTCUSDT', 'SOLUSDT', 'DOGEUSDT', 'AVAXUSDT']
            preferred_in_common = [p for p in preferred if p in common]
            logger.info(f"[Step2] Öncelikli coinler: {len(preferred_in_common)} - {preferred_in_common}")
            
            return common
            
        except Exception as e:
            logger.error(f"[Step2] Hata: {e}")
            return set()
    
    async def step_3_fetch_market_data(self, common_symbols: Set[str]) -> Dict[str, Dict]:
        """
        STEP 3: Her ortak coin için best_bid, best_ask, volume, depth bilgilerini çek
        
        Returns:
            {
                'BTCUSDT': {
                    'binance': {'bid': 45000, 'ask': 45010, 'bid_size': 10, 'ask_size': 8, 'volume_24h': 1000000},
                    'kucoin': {...},
                    'okx': {...}
                },
                ...
            }
        """
        try:
            logger.info(f"[Step3] {len(common_symbols)} coin için market data çekiliyor...")
            
            market_data = {}
            
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
                # Her coin için paralel olarak 3 borsadan veri çek
                tasks = []
                for symbol in list(common_symbols)[:50]:  # İlk 50 coin (rate limit için)
                    tasks.append(self._fetch_symbol_data_all_exchanges(session, symbol))
                
                results = await asyncio.gather(*tasks, return_exceptions=True)
                
                for result in results:
                    if isinstance(result, dict) and result:
                        symbol = result.get('symbol')
                        if symbol:
                            market_data[symbol] = result
            
            logger.info(f"[Step3] {len(market_data)} coin için data toplandı")
            self.symbol_data_cache = market_data
            
            return market_data
            
        except Exception as e:
            logger.error(f"[Step3] Hata: {e}")
            return {}
    
    async def _fetch_symbol_data_all_exchanges(self, session: aiohttp.ClientSession, 
                                               symbol: str) -> Dict[str, Any]:
        """Bir symbol için tüm exchange'lerden data çek"""
        try:
            tasks = [
                self._fetch_binance_ticker(session, symbol),
                self._fetch_kucoin_ticker(session, symbol),
                self._fetch_okx_ticker(session, symbol)
            ]
            
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            data = {'symbol': symbol}
            
            if not isinstance(results[0], Exception):
                data['binance'] = results[0]
            if not isinstance(results[1], Exception):
                data['kucoin'] = results[1]
            if not isinstance(results[2], Exception):
                data['okx'] = results[2]
            
            # En az 2 exchange'den veri gelmeli
            if len([k for k in data.keys() if k != 'symbol']) >= 2:
                return data
            
            return {}
            
        except Exception as e:
            return {}
    
    async def _fetch_binance_ticker(self, session: aiohttp.ClientSession, 
                                    symbol: str) -> Dict[str, Any]:
        """Binance ticker data"""
        try:
            # Ticker
            url = f"{self.exchanges['binance']}/api/v3/ticker/bookTicker?symbol={symbol}"
            async with session.get(url) as response:
                if response.status == 200:
                    ticker = await response.json()
                    
                    # 24h volume
                    vol_url = f"{self.exchanges['binance']}/api/v3/ticker/24hr?symbol={symbol}"
                    async with session.get(vol_url) as vol_response:
                        if vol_response.status == 200:
                            vol_data = await vol_response.json()
                            
                            return {
                                'bid': float(ticker.get('bidPrice', 0)),
                                'ask': float(ticker.get('askPrice', 0)),
                                'bid_size': float(ticker.get('bidQty', 0)),
                                'ask_size': float(ticker.get('askQty', 0)),
                                'volume_24h': float(vol_data.get('quoteVolume', 0)),
                                'timestamp': datetime.now().timestamp()
                            }
        except Exception as e:
            pass
        return {}
    
    async def _fetch_kucoin_ticker(self, session: aiohttp.ClientSession, 
                                   symbol: str) -> Dict[str, Any]:
        """KuCoin ticker data"""
        try:
            # Symbol format: BTC-USDT
            kucoin_symbol = symbol[:-4] + '-' + symbol[-4:]
            
            url = f"{self.exchanges['kucoin']}/api/v1/market/orderbook/level1?symbol={kucoin_symbol}"
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    ticker = data.get('data', {})
                    
                    return {
                        'bid': float(ticker.get('bestBid', 0)),
                        'ask': float(ticker.get('bestAsk', 0)),
                        'bid_size': float(ticker.get('bestBidSize', 0)),
                        'ask_size': float(ticker.get('bestAskSize', 0)),
                        'volume_24h': float(ticker.get('volValue', 0)),
                        'timestamp': datetime.now().timestamp()
                    }
        except Exception as e:
            pass
        return {}
    
    async def _fetch_okx_ticker(self, session: aiohttp.ClientSession, 
                                symbol: str) -> Dict[str, Any]:
        """OKX ticker data"""
        try:
            # Symbol format: BTC-USDT
            okx_symbol = symbol[:-4] + '-' + symbol[-4:]
            
            url = f"{self.exchanges['okx']}/api/v5/market/ticker?instId={okx_symbol}"
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get('data'):
                        ticker = data['data'][0]
                        
                        return {
                            'bid': float(ticker.get('bidPx', 0)),
                            'ask': float(ticker.get('askPx', 0)),
                            'bid_size': float(ticker.get('bidSz', 0)),
                            'ask_size': float(ticker.get('askSz', 0)),
                            'volume_24h': float(ticker.get('volCcy24h', 0)),
                            'timestamp': datetime.now().timestamp()
                        }
        except Exception as e:
            pass
        return {}
    
    def step_4_calculate_opportunities(self, market_data: Dict[str, Dict]) -> List[Dict[str, Any]]:
        """
        STEP 4: Her (buy_exchange A, sell_exchange B, coin, miktar Q) kombinasyonu için
        brüt farkı hesapla, masrafları çıkar, net profit hesapla
        
        Returns:
            Fırsat listesi (henüz filtrelenmemiş)
        """
        try:
            logger.info(f"[Step4] {len(market_data)} coin için fırsatlar hesaplanıyor...")
            
            opportunities = []
            
            for symbol, exchange_data in market_data.items():
                # En az 2 exchange'den veri olmalı
                exchanges_with_data = [k for k in exchange_data.keys() if k != 'symbol']
                if len(exchanges_with_data) < 2:
                    continue
                
                # Hacim kontrolü
                volumes = [exchange_data[ex].get('volume_24h', 0) for ex in exchanges_with_data]
                if max(volumes) < float(self.MIN_VOLUME_24H):
                    continue
                
                # Her exchange kombinasyonu için
                for buy_ex in exchanges_with_data:
                    for sell_ex in exchanges_with_data:
                        if buy_ex == sell_ex:
                            continue
                        
                        buy_data = exchange_data[buy_ex]
                        sell_data = exchange_data[sell_ex]
                        
                        ask_A = Decimal(str(buy_data.get('ask', 0)))
                        bid_B = Decimal(str(sell_data.get('bid', 0)))
                        
                        if ask_A <= 0 or bid_B <= 0:
                            continue
                        
                        # Brüt spread
                        gross_spread_pct = ((bid_B - ask_A) / ask_A) * 100
                        
                        if gross_spread_pct <= 0:
                            continue
                        
                        # Miktar (Q)
                        ask_size = Decimal(str(buy_data.get('ask_size', 0)))
                        bid_size = Decimal(str(sell_data.get('bid_size', 0)))
                        available_liquidity = min(ask_size * ask_A, bid_size * bid_B, self.max_order_notional_usdt)
                        
                        if available_liquidity < 10:  # Minimum 10 USDT
                            continue
                        
                        Q = available_liquidity / ask_A
                        
                        # Brüt profit
                        gross_profit_usdt = Q * (bid_B - ask_A)
                        
                        # Masraflar
                        fees_usdt = self._calculate_fees(Q, ask_A, bid_B, buy_ex, sell_ex)
                        slippage_cost = self._calculate_slippage(Q, ask_A, bid_B)
                        transfer_cost = self._calculate_transfer_cost(symbol, buy_ex, sell_ex, ask_A)
                        
                        # Net profit
                        net_profit_usdt = gross_profit_usdt - (fees_usdt + slippage_cost + transfer_cost)
                        net_profit_pct = (net_profit_usdt / (Q * ask_A)) * 100
                        
                        # Data age check
                        data_age_ms = (datetime.now().timestamp() - buy_data.get('timestamp', 0)) * 1000
                        
                        opportunity = {
                            'symbol': symbol,
                            'buy_exchange': buy_ex,
                            'sell_exchange': sell_ex,
                            'ask_A': float(ask_A),
                            'bid_B': float(bid_B),
                            'quantity': float(Q),
                            'gross_spread_pct': float(gross_spread_pct),
                            'gross_profit_usdt': float(gross_profit_usdt),
                            'fees_usdt': float(fees_usdt),
                            'slippage_cost_usdt': float(slippage_cost),
                            'transfer_cost_usdt': float(transfer_cost),
                            'net_profit_usdt': float(net_profit_usdt),
                            'net_profit_pct': float(net_profit_pct),
                            'bid_size': float(bid_size),
                            'ask_size': float(ask_size),
                            'volume_24h': buy_data.get('volume_24h', 0),
                            'data_age_ms': data_age_ms,
                            'timestamp': datetime.now().isoformat()
                        }
                        
                        opportunities.append(opportunity)
            
            logger.info(f"[Step4] {len(opportunities)} fırsat hesaplandı")
            return opportunities
            
        except Exception as e:
            logger.error(f"[Step4] Hata: {e}")
            return []
    
    def _calculate_fees(self, Q: Decimal, ask_A: Decimal, bid_B: Decimal, 
                       exchange_A: str, exchange_B: str) -> Decimal:
        """Trading fees hesaplama"""
        taker_fee_A = self.default_taker_fee
        taker_fee_B = self.default_taker_fee
        
        fees_usdt = Q * (ask_A * taker_fee_A + bid_B * taker_fee_B)
        return fees_usdt
    
    def _calculate_slippage(self, Q: Decimal, ask_A: Decimal, bid_B: Decimal) -> Decimal:
        """Slippage cost hesaplama"""
        mid_price = (ask_A + bid_B) / 2
        slippage_cost = Q * self.base_slippage_buffer_pct * mid_price
        return slippage_cost
    
    def _calculate_transfer_cost(self, symbol: str, exchange_A: str, 
                                 exchange_B: str, price: Decimal) -> Decimal:
        """Transfer cost hesaplama (ERC-20 engellendi)"""
        base_coin = symbol.replace('USDT', '')
        
        # Network fees (örnek değerler)
        network_fees = {
            'TRX': Decimal('0.1'), 'XLM': Decimal('0.0001'), 'XRP': Decimal('0.1'),
            'LTC': Decimal('0.2'), 'SOL': Decimal('0.01'), 'DOGE': Decimal('0.3'),
            'AVAX': Decimal('0.1'), 'USDT': Decimal('1.0')
        }
        
        network_fee = network_fees.get(base_coin, Decimal('1.0'))
        
        # Time risk (transfer süresi)
        transfer_times = {'TRX': 2, 'XLM': 1, 'XRP': 1, 'LTC': 3, 'SOL': 1, 'DOGE': 3, 'AVAX': 2}
        avg_time_minutes = transfer_times.get(base_coin, 5)
        
        time_risk = Decimal(str(avg_time_minutes)) * Decimal('0.001') * price * Decimal('0.0001')
        
        return network_fee + time_risk
    
    def step_5_filter_and_validate(self, opportunities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        STEP 5: Net profit ve diğer koşulları kontrol et, filtrele
        
        Filtreler:
        - net_profit_usdt >= MIN_NET_PROFIT_USDT
        - net_profit_pct >= MIN_NET_PROFIT_PCT
        - liquidity >= MIN_LIQUIDITY_AT_PRICE_USDT
        - data_age_ms <= MAX_DATA_AGE_MS
        """
        try:
            logger.info(f"[Step5] {len(opportunities)} fırsat filtreleniyor...")
            
            valid_opportunities = []
            
            for opp in opportunities:
                # Net profit thresholds
                if Decimal(str(opp['net_profit_usdt'])) < self.MIN_NET_PROFIT_USDT:
                    continue
                
                if Decimal(str(opp['net_profit_pct'])) < self.MIN_NET_PROFIT_PCT * 100:
                    continue
                
                # Liquidity check
                min_liquidity = min(
                    opp['bid_size'] * opp['bid_B'],
                    opp['ask_size'] * opp['ask_A']
                )
                
                if Decimal(str(min_liquidity)) < self.MIN_LIQUIDITY_AT_PRICE_USDT:
                    continue
                
                # Data freshness
                if opp['data_age_ms'] > self.MAX_DATA_AGE_MS:
                    continue
                
                valid_opportunities.append(opp)
            
            logger.info(f"[Step5] {len(valid_opportunities)} geçerli fırsat")
            return valid_opportunities
            
        except Exception as e:
            logger.error(f"[Step5] Hata: {e}")
            return []
    
    def step_6_score_and_rank(self, opportunities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        STEP 6: Score ile sırala
        
        score = net_profit_usdt / (1 + α*normalized_fee + β*normalized_slippage + 
                                    γ*latency_penalty) * (1 + δ*liquidity_score)
        """
        try:
            logger.info(f"[Step6] {len(opportunities)} fırsat skorlanıyor...")
            
            for opp in opportunities:
                # Normalize
                gross_profit = Decimal(str(opp['gross_profit_usdt']))
                
                if gross_profit <= 0:
                    opp['score'] = 0.0
                    continue
                
                normalized_fee = Decimal(str(opp['fees_usdt'])) / gross_profit
                normalized_slippage = Decimal(str(opp['slippage_cost_usdt'])) / gross_profit
                latency_penalty = Decimal(str(opp['data_age_ms'])) / 1000 * self.gamma
                
                # Liquidity score
                liquidity_ref = self.MIN_LIQUIDITY_AT_PRICE_USDT
                min_liq = min(
                    opp['bid_size'] * opp['bid_B'],
                    opp['ask_size'] * opp['ask_A']
                )
                liquidity_score = min(Decimal(str(min_liq)) / liquidity_ref, Decimal('1.0'))
                
                # Score
                denominator = 1 + self.alpha * normalized_fee + self.beta * normalized_slippage + latency_penalty
                score = (Decimal(str(opp['net_profit_usdt'])) / denominator) * (1 + self.delta * liquidity_score)
                
                opp['score'] = float(score)
            
            # Sırala (en yüksek score önce)
            opportunities.sort(key=lambda x: x['score'], reverse=True)
            
            logger.info(f"[Step6] Fırsatlar skorlandı ve sıralandı")
            
            if opportunities:
                best = opportunities[0]
                logger.info(f"[Step6] En iyi: {best['symbol']} ({best['buy_exchange']} -> {best['sell_exchange']}) "
                           f"- Score: {best['score']:.4f}, Net: ${best['net_profit_usdt']:.2f}")
            
            return opportunities
            
        except Exception as e:
            logger.error(f"[Step6] Hata: {e}")
            return opportunities
    
    async def step_7_execute_best(self, opportunity: Dict[str, Any], 
                                  balance_manager, trade_recorder) -> Dict[str, Any]:
        """
        STEP 7: En iyi adayı execute et
        
        - Ön koşulları kontrol et (hot balance, min_liquidity, fill_threshold)
        - Simultaneous veya sequential mode
        - Fill sonrası reconciliation
        """
        try:
            logger.info(f"[Step7] İşlem başlatılıyor: {opportunity['symbol']}")
            
            # Balance check
            buy_exchange = opportunity['buy_exchange']
            required_usdt = opportunity['quantity'] * opportunity['ask_A']
            
            has_balance = await balance_manager.check_sufficient_balance(
                buy_exchange, 'USDT', required_usdt
            )
            
            if not has_balance:
                logger.warning(f"[Step7] Yetersiz bakiye: {buy_exchange} - ${required_usdt:.2f} USDT")
                return {'success': False, 'error': 'Insufficient balance'}
            
            # Concurrent trade limit
            if len(self.active_trades) >= self.max_concurrent_arbs:
                logger.warning(f"[Step7] Max concurrent limit: {self.max_concurrent_arbs}")
                return {'success': False, 'error': 'Max concurrent trades'}
            
            # Execute (simulated in test mode)
            self.active_trades.append(opportunity['symbol'])
            
            # Simulated execution
            await asyncio.sleep(0.1)
            
            # Simulated fill
            buy_filled_qty = opportunity['quantity'] * 0.98
            sell_filled_qty = opportunity['quantity'] * 0.97
            
            fill_ratio = min(buy_filled_qty / opportunity['quantity'], 
                           sell_filled_qty / opportunity['quantity'])
            
            if fill_ratio < float(self.fill_threshold):
                logger.warning(f"[Step7] Incomplete fill: {fill_ratio:.2%}")
                # Cancel remaining orders
            
            # Trade result
            result = {
                'success': True,
                'symbol': opportunity['symbol'],
                'buy_exchange': buy_exchange,
                'sell_exchange': opportunity['sell_exchange'],
                'buy_filled_qty': buy_filled_qty,
                'sell_filled_qty': sell_filled_qty,
                'buy_filled_price': opportunity['ask_A'],
                'sell_filled_price': opportunity['bid_B'],
                'net_profit_usdt': opportunity['net_profit_usdt'] * fill_ratio,
                'net_profit_pct': opportunity['net_profit_pct'],
                'fees_usdt': opportunity['fees_usdt'],
                'timestamp': datetime.now().isoformat()
            }
            
            # Update balances
            await balance_manager.update_balances_after_trade(result)
            
            # Log trade
            trade_recorder.log_trade(result)
            
            # Update daily PnL
            self.daily_pnl += Decimal(str(result['net_profit_usdt']))
            self.daily_trades.append(result)
            
            # Remove from active
            if opportunity['symbol'] in self.active_trades:
                self.active_trades.remove(opportunity['symbol'])
            
            logger.info(f"[Step7] İşlem tamamlandı: ${result['net_profit_usdt']:.2f} kar")
            
            return result
            
        except Exception as e:
            logger.error(f"[Step7] Execution hatası: {e}")
            if opportunity['symbol'] in self.active_trades:
                self.active_trades.remove(opportunity['symbol'])
            return {'success': False, 'error': str(e)}
    
    async def run_complete_workflow(self, balance_manager, trade_recorder):
        """
        TAM İŞ AKIŞI - Ana döngü
        
        "tüm coinleri çek, ortakları al, farkları tara, maliyetleri çıkar, 
         net karı hesapla, sırala, uygula"
        """
        try:
            logger.info("🚀 TAM İŞ AKIŞI BAŞLADI")
            
            iteration = 0
            
            while True:
                iteration += 1
                logger.info(f"\n{'='*60}")
                logger.info(f"🔄 ITERATION #{iteration}")
                logger.info(f"{'='*60}")
                
                try:
                    # STEP 1: Tüm coinleri çek
                    symbol_sets = await self.step_1_fetch_all_symbols()
                    
                    # STEP 2: Ortakları al (intersection)
                    common_symbols = self.step_2_find_common_symbols(symbol_sets)
                    
                    if not common_symbols:
                        logger.warning("Ortak coin bulunamadı")
                        await asyncio.sleep(self.tick_interval_ms / 1000)
                        continue
                    
                    # STEP 3: Market data çek
                    market_data = await self.step_3_fetch_market_data(common_symbols)
                    
                    if not market_data:
                        logger.warning("Market data alınamadı")
                        await asyncio.sleep(self.tick_interval_ms / 1000)
                        continue
                    
                    # STEP 4: Fırsatları hesapla
                    opportunities = self.step_4_calculate_opportunities(market_data)
                    
                    # STEP 5: Filtrele
                    valid_opportunities = self.step_5_filter_and_validate(opportunities)
                    
                    if not valid_opportunities:
                        logger.info("📉 Geçerli fırsat yok")
                        await asyncio.sleep(self.tick_interval_ms / 1000)
                        continue
                    
                    # STEP 6: Sırala
                    ranked_opportunities = self.step_6_score_and_rank(valid_opportunities)
                    
                    # STEP 7: En iyisini uygula
                    best_opportunity = ranked_opportunities[0]
                    
                    result = await self.step_7_execute_best(
                        best_opportunity, balance_manager, trade_recorder
                    )
                    
                    if result['success']:
                        logger.info(f"✅ İşlem başarılı: ${result['net_profit_usdt']:.2f} kar")
                    
                    # Daily report
                    if len(self.daily_trades) % 10 == 0 and len(self.daily_trades) > 0:
                        self._print_daily_summary()
                    
                except Exception as e:
                    logger.error(f"[Workflow] Iteration hatası: {e}")
                
                # Wait for next tick
                await asyncio.sleep(self.tick_interval_ms / 1000)
                
        except Exception as e:
            logger.error(f"[Workflow] Ana döngü hatası: {e}")
    
    def _print_daily_summary(self):
        """Günlük özet"""
        logger.info("\n" + "="*60)
        logger.info("📊 GÜNLÜK ÖZET")
        logger.info("="*60)
        logger.info(f"Toplam İşlem: {len(self.daily_trades)}")
        logger.info(f"Günlük PnL: ${float(self.daily_pnl):.2f}")
        logger.info(f"Ortalama Kar: ${float(self.daily_pnl) / len(self.daily_trades):.2f}")
        logger.info("="*60 + "\n")

# Global instance
complete_workflow = None

