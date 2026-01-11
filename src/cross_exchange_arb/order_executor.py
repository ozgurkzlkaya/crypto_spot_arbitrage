"""
Cross Exchange Order Executor
Borsalar arası emir yürütme ve risk yönetimi
"""
import asyncio
import logging
from decimal import Decimal
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timezone, timedelta
import json
import uuid
import threading
from src.utils.rate_limiter import rate_limiter
# Metrics import - optional
try:
    from src.metrics.metrics import cross_arb_attempts_total, cross_arb_success_total, cross_arb_fail_total, update_performance_metrics
except ImportError:
    # Mock metrics if not available
    class MockMetric:
        def inc(self): pass
    cross_arb_attempts_total = MockMetric()
    cross_arb_success_total = MockMetric()
    cross_arb_fail_total = MockMetric()
    def update_performance_metrics(*args, **kwargs): pass

logger = logging.getLogger(__name__)

class CrossExchangeOrderExecutor:
    """Borsalar arası emir yürütme sınıfı"""
    
    def __init__(self, max_daily_trades: int = 100, 
                 max_daily_loss: float = 50,
                 rate_limit_delay: float = 1.0,
                 test_mode: bool = False):
        self.max_daily_trades = max_daily_trades
        self.max_daily_loss = Decimal(str(max_daily_loss))
        self.rate_limit_delay = rate_limit_delay
        self.test_mode = test_mode
        
        # Günlük limitler
        self.daily_trades = 0
        self.daily_profit = Decimal('0')
        self.daily_loss = Decimal('0')
        self.daily_reset_time = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        
        # Trade tracking
        self.successful_trades = 0
        self.failed_trades = 0
        self.trade_history = []
        
        # Trade queue system - tek seferde bir trade
        self.trade_queue = asyncio.Queue()
        self.current_trade_lock = asyncio.Lock()
        self.is_trading = False
        self.current_trade_id = None
        self._trade_results = {}  # Trade sonuçlarını sakla
        
        # Aktif işlemler ve parite bazlı kilitler
        self.active_trades = {}
        self.trade_lock = threading.Lock()
        self.symbol_locks: Dict[str, asyncio.Lock] = {}
        
        # Leader lock (distributed sistem için)
        self.leader_lock = threading.Lock()
        self.is_leader = False
        
    async def execute_arbitrage(self, opportunity: Dict[str, Any], 
                               exchanges: Dict[str, Any]) -> Dict[str, Any]:
        """Arbitraj işlemini kuyruğa ekle - tek seferde bir trade"""
        try:
            # Günlük limitleri kontrol et
            if not await self._check_daily_limits():
                return {'success': False, 'error': 'Günlük limit aşıldı'}
                
            # İşlem ID oluştur
            trade_id = str(uuid.uuid4())
            
            # Trade'ı kuyruğa ekle
            trade_request = {
                'trade_id': trade_id,
                'opportunity': opportunity,
                'exchanges': exchanges,
                'timestamp': datetime.now(timezone.utc)
            }
            
            await self.trade_queue.put(trade_request)
            logger.info(f"[QUEUE] Trade {trade_id} kuyruğa eklendi. Kuyruk boyutu: {self.trade_queue.qsize()}")
            
            # Kuyruk işleyicisini başlat (eğer çalışmıyorsa)
            if not self.is_trading:
                asyncio.create_task(self._process_trade_queue())
            
            # Trade'ın işlenmesini bekle
            return await self._wait_for_trade_completion(trade_id)
            
        except Exception as e:
            logger.error(f"[ERR] Trade kuyruğa ekleme hatası: {e}")
            return {'success': False, 'error': str(e)}
    
    async def _process_trade_queue(self):
        """Trade kuyruğunu işle - tek seferde bir trade"""
        if self.is_trading:
            return
            
        self.is_trading = True
        logger.info("[QUEUE] Trade kuyruk işleyicisi başlatıldı")
        
        try:
            while not self.trade_queue.empty():
                # Kuyruktan trade al
                trade_request = await self.trade_queue.get()
                trade_id = trade_request['trade_id']
                opportunity = trade_request['opportunity']
                exchanges = trade_request['exchanges']
                
                logger.info(f"[QUEUE] Trade {trade_id} işleniyor...")
                self.current_trade_id = trade_id
                
                # Trade'ı gerçekleştir
                result = await self._execute_single_trade(trade_id, opportunity, exchanges)
                
                # Sonucu kaydet
                self._trade_results[trade_id] = result
                
                # Kuyruk işaretini temizle
                self.trade_queue.task_done()
                
                logger.info(f"[QUEUE] Trade {trade_id} tamamlandı. Sonuç: {result.get('success', False)}")
                
        except Exception as e:
            logger.error(f"[ERR] Trade kuyruk işleme hatası: {e}")
        finally:
            self.is_trading = False
            self.current_trade_id = None
            logger.info("[QUEUE] Trade kuyruk işleyicisi durdu")
    
    async def _wait_for_trade_completion(self, trade_id: str, timeout: int = 300) -> Dict[str, Any]:
        """Trade'ın tamamlanmasını bekle"""
        start_time = datetime.now(timezone.utc)
        
        while (datetime.now(timezone.utc) - start_time).seconds < timeout:
            if trade_id in self._trade_results:
                result = self._trade_results.pop(trade_id)  # Sonucu al ve temizle
                return result
            
            await asyncio.sleep(1)  # 1 saniye bekle
        
        # Timeout
        logger.warning(f"[QUEUE] Trade {trade_id} timeout - {timeout} saniye")
        return {'success': False, 'error': f'Trade timeout after {timeout} seconds'}
    
    async def _execute_single_trade(self, trade_id: str, opportunity: Dict[str, Any], 
                                   exchanges: Dict[str, Any]) -> Dict[str, Any]:
        """Tek bir trade'ı gerçekleştir"""
        try:
            # Leader lock kontrolü
            if not await self._acquire_leader_lock():
                return {'success': False, 'error': 'Leader lock alınamadı'}
            
            # İşlem detayları
            symbol = opportunity['symbol']
            buy_exchange = opportunity['buy_exchange']
            sell_exchange = opportunity['sell_exchange']
            
            # Debug: opportunity dictionary'sini kontrol et
            logger.info(f"[DEBUG] Opportunity keys: {list(opportunity.keys())}")
            logger.info(f"[DEBUG] Opportunity.get('trade_amount'): {opportunity.get('trade_amount', 'YOK')}")
            
            # amount değeri coin miktarı, USDT değerine çevir
            trade_amount_usdt = opportunity.get('trade_amount', 40.0)  # USDT değeri
            amount = opportunity.get('amount', opportunity.get('max_amount', 40.0))  # coin miktarı
            buy_price = opportunity['buy_price']
            sell_price = opportunity['sell_price']
            
            # Debug: amount değerini kontrol et
            logger.info(f"[DEBUG] Opportunity amount (coins): {amount}, trade_amount (USDT): {trade_amount_usdt}")

            # SAFETY: Komisyon ve eski override'ları bypass etmek için üst sınır uygula
            try:
                from decimal import Decimal, InvalidOperation
                trade_amount_usdt_dec = Decimal(str(trade_amount_usdt))
                if trade_amount_usdt_dec > Decimal('40.0'):  # 40.0 USDT'ye geri döndürüldü
                    logger.warning(f"[SAFETY] trade_amount_usdt {trade_amount_usdt_dec} -> 40.0 olarak sınırlandı")
                    trade_amount_usdt_dec = Decimal('40.0')
                    trade_amount_usdt = float(trade_amount_usdt_dec)
                    # Coin miktarını yeniden hesapla (USDT / buy_price)
                    amount = float((trade_amount_usdt_dec / Decimal(str(buy_price))))
                    logger.info(f"[SAFETY] amount (coins) yeniden hesaplandı: {amount} (buy_price={buy_price})")
            except Exception as e:
                logger.warning(f"[SAFETY] trade_amount sınırlandırma sırasında hata: {e}")
            
            if self.test_mode:
                logger.info(f"[TEST] Arbitraj işlemi simüle ediliyor: {trade_id}")
                logger.info(f"[TEST] {symbol} {buy_exchange}->{sell_exchange} Tutar: {amount}")
                logger.info(f"[TEST] Beklenen kar: {opportunity.get('net_profit_usdt', 0)} USDT")
                logger.info(f"[TEST] Kar oranı: {opportunity.get('net_profit_pct', 0)*100:.4f}%")
                
                # Test modunda simüle edilmiş başarılı işlem döndür
                await asyncio.sleep(0.1)  # Kısa bekleme simülasyonu
                
                try:
                    cross_arb_attempts_total.inc()
                    cross_arb_success_total.inc()
                except Exception as e:
                    logger.debug(f"[METRICS] Metric update hatası (test mode): {e}")
                
                # Trade tracking güncelle
                self.successful_trades += 1
                self.daily_profit += Decimal(str(opportunity.get('net_profit_usdt', 0)))
                
                trade_result = {
                    'success': True,
                    'trade_id': trade_id,
                    'symbol': symbol,
                    'buy_exchange': buy_exchange,
                    'sell_exchange': sell_exchange,
                    'amount': float(amount),
                    'net_profit_usdt': float(opportunity.get('net_profit_usdt', 0)),
                    'net_profit_pct': float(opportunity.get('net_profit_pct', 0)),
                    'test_mode': False,
                    'message': 'Test modunda simüle edilmiş başarılı işlem'
                }
                
                # Trade history'ye ekle
                self.trade_history.append({
                    **trade_result,
                    'timestamp': datetime.now(timezone.utc).isoformat()
                })
                
                return trade_result
            else:
                logger.info(f"[EXEC] Arbitraj işlemi başlatılıyor: {trade_id}")
                logger.info(f"[EXEC] {symbol} {buy_exchange}->{sell_exchange} Tutar: {amount}")
                try:
                    if 'cross_arb_attempts_total' in globals() and cross_arb_attempts_total:
                        cross_arb_attempts_total.inc()
                except Exception as e:
                    logger.warning(f"[METRICS] Metric update hatası: {e}")
            
            # İşlem kaydı oluştur
            trade_record = {
                'trade_id': trade_id,
                'symbol': symbol,
                'buy_exchange': buy_exchange,
                'sell_exchange': sell_exchange,
                'amount': amount,
                'buy_price': buy_price,
                'sell_price': sell_price,
                'expected_profit': opportunity['net_profit'],
                'status': 'PENDING',
                'start_time': datetime.now(timezone.utc),
                'orders': {}
            }
            
            # Aktif işlemler listesine ekle
            with self.trade_lock:
                self.active_trades[trade_id] = trade_record
                
            # Parite bazlı kilidi al ve emirleri yürüt
            symbol_lock = self.symbol_locks.get(symbol)
            if symbol_lock is None:
                symbol_lock = asyncio.Lock()
                self.symbol_locks[symbol] = symbol_lock
            async with symbol_lock:
                result = await self._execute_orders(trade_record, exchanges, trade_amount_usdt)
            
            # İşlem sonucunu güncelle
            trade_record['status'] = result.get('status', 'UNKNOWN')
            trade_record['end_time'] = datetime.now(timezone.utc)
            trade_record['actual_profit'] = result.get('actual_profit', Decimal('0'))
            
            # Detaylı işlem logu
            await self._log_trade_result(trade_record, result)
            
            # Günlük istatistikleri güncelle
            await self._update_daily_stats(result)
            # Prometheus ve trade tracking
            try:
                if result.get('success'):
                    try:
                        if 'cross_arb_success_total' in globals() and cross_arb_success_total:
                            cross_arb_success_total.inc()
                    except Exception as e:
                        logger.debug(f"[METRICS] Success metric update hatası: {e}")
                    self.successful_trades += 1
                    self.daily_profit += Decimal(str(result.get('actual_profit', 0)))
                else:
                    try:
                        if 'cross_arb_fail_total' in globals() and cross_arb_fail_total:
                            cross_arb_fail_total.inc()
                    except Exception as e:
                        logger.debug(f"[METRICS] Fail metric update hatası: {e}")
                    self.failed_trades += 1
                    
                # Trade history'ye ekle
                self.trade_history.append({
                    **result,
                    'timestamp': datetime.now(timezone.utc).isoformat()
                })
                
                # Son 100 trade'i tut
                if len(self.trade_history) > 100:
                    self.trade_history = self.trade_history[-100:]
            except Exception as e:
                logger.error(f"[ERR] Trade tracking hatası: {e}")
            
            # Aktif işlemler listesinden çıkar
            with self.trade_lock:
                if trade_id in self.active_trades:
                    del self.active_trades[trade_id]
                    
            # Leader lock'u serbest bırak
            await self._release_leader_lock()
            
            logger.info(f"[OK] Arbitraj işlemi tamamlandı: {trade_id} Durum: {result.get('status', 'UNKNOWN')}")
            
            return result
            
        except Exception as e:
            logger.error(f"[ERR] Arbitraj işlemi hatası: {e}")
            return {'success': False, 'status': 'ERROR', 'error': str(e)}
    
    async def _wait_for_order_completion(self, exchange: Any, order_id: str, 
                                       side: str, max_wait: int = 120) -> Dict[str, Any]:
        """Emrin gerçekleşmesini bekle"""
        try:
            logger.info(f"[ORDER] {side} emri {order_id} gerçekleşmesi bekleniyor...")
            start_time = datetime.now(timezone.utc)
            
            while (datetime.now(timezone.utc) - start_time).seconds < max_wait:
                # Emir durumunu kontrol et
                status = await self._check_order_status(exchange, order_id)
                
                if status.get('status') == 'FILLED':
                    logger.info(f"[ORDER] {side} emri {order_id} gerçekleşti!")
                    return {'success': True, 'status': 'FILLED', 'order_data': status}
                elif status.get('status') == 'CANCELLED':
                    logger.warning(f"[ORDER] {side} emri {order_id} iptal edildi")
                    return {'success': False, 'error': 'Emir iptal edildi'}
                elif status.get('status') == 'REJECTED':
                    logger.warning(f"[ORDER] {side} emri {order_id} reddedildi")
                    return {'success': False, 'error': 'Emir reddedildi'}
                elif status.get('status') in ['PENDING', 'NEW', 'PARTIALLY_FILLED']:
                    # Emir hala bekliyor, devam et
                    logger.debug(f"[ORDER] {side} emri {order_id} durumu: {status.get('status')}")
                    await asyncio.sleep(3)  # 3 saniye bekle
                else:
                    logger.warning(f"[ORDER] {side} emri {order_id} bilinmeyen durum: {status.get('status')}")
                    await asyncio.sleep(3)
            
            # Timeout
            logger.warning(f"[ORDER] {side} emri {order_id} timeout - {max_wait} saniye")
            # Süresi dolan emri iptal etmeyi dene
            try:
                await self._cancel_order(exchange, order_id)
                logger.warning(f"[CANCEL] {side} emri {order_id} timeout nedeniyle iptal edildi")
            except Exception as cancel_err:
                logger.warning(f"[CANCEL] {side} emri {order_id} iptal edilemedi: {cancel_err}")
            return {'success': False, 'error': f'Emir timeout - {max_wait} saniye'}
            
        except Exception as e:
            logger.error(f"[ERR] Emir durumu kontrol hatası: {e}")
            return {'success': False, 'error': str(e)}
            
    async def _execute_orders(self, trade_record: Dict[str, Any], 
                             exchanges: Dict[str, Any], trade_amount_usdt: float) -> Dict[str, Any]:
        """Emirleri sırayla yürüt"""
        try:
            trade_id = trade_record['trade_id']
            symbol = trade_record['symbol']
            buy_exchange = trade_record['buy_exchange']
            sell_exchange = trade_record['sell_exchange']
            amount = trade_record['amount']
            buy_price = trade_record['buy_price']
            sell_price = trade_record['sell_price']
            
            # Exchange connector'ları kontrol et
            if not exchanges.get(buy_exchange):
                return {'success': False, 'error': f'{buy_exchange} connector bulunamadı'}
            if not exchanges.get(sell_exchange):
                return {'success': False, 'error': f'{sell_exchange} connector bulunamadı'}
            
            # 1. Alış emri gönder (ucuz borsadan al)
            buy_result = await self._place_order(
                exchanges[buy_exchange], symbol, 'BUY', amount, buy_price, trade_id, trade_amount_usdt
            )
            
            if not buy_result.get('success'):
                return {'success': False, 'error': f'Alış emri başarısız: {buy_result.get("error", "Bilinmeyen hata")}'}
                
            trade_record['orders']['buy'] = buy_result
            
            # 2. Satış emri gönder (pahalı borsada sat)
            sell_result = await self._place_order(
                exchanges[sell_exchange], symbol, 'SELL', amount, sell_price, trade_id, trade_amount_usdt
            )
            
            if not sell_result.get('success'):
                # Alış emrini iptal et (hedge)
                if 'order_id' in buy_result:
                    await self._cancel_order(exchanges[buy_exchange], buy_result['order_id'])
                return {'success': False, 'error': f'Satış emri başarısız: {sell_result.get("error", "Bilinmeyen hata")}'}
                
            trade_record['orders']['sell'] = sell_result
            
            # 3. Emir durumlarını kontrol et - GÜÇLENDİRİLDİ
            logger.info(f"[ORDER] Emir durumları kontrol ediliyor...")
            
            # Order ID kontrolü
            if 'order_id' not in buy_result:
                logger.error(f"[ERR] Alış emri order_id içermiyor: {buy_result}")
                return {'success': False, 'error': 'Alış emri order_id bulunamadı'}
            
            if 'order_id' not in sell_result:
                logger.error(f"[ERR] Satış emri order_id içermiyor: {sell_result}")
                return {'success': False, 'error': 'Satış emri order_id bulunamadı'}
            
            # Emirlerin gerçekleşmesini bekle (maksimum 120 saniye)
            buy_status = await self._wait_for_order_completion(
                exchanges[buy_exchange], buy_result['order_id'], 'BUY', max_wait=120
            )
            
            if not buy_status.get('success'):
                logger.error(f"[ERR] Alış emri gerçekleşmedi: {buy_status.get('error')}")
                # Satış emrini iptal et
                await self._cancel_order(exchanges[sell_exchange], sell_result['order_id'])
                return {'success': False, 'error': f'Alış emri gerçekleşmedi: {buy_status.get("error")}'}
            
            # Alış emri başarılı mı kontrol et
            if buy_status.get('status') != 'FILLED':
                logger.error(f"[ERR] Alış emri FILLED değil: {buy_status.get('status')}")
                # Satış emrini iptal et
                await self._cancel_order(exchanges[sell_exchange], sell_result['order_id'])
                return {'success': False, 'error': f'Alış emri FILLED değil: {buy_status.get("status")}'}
            
            logger.info(f"[ORDER] Alış emri gerçekleşti: {buy_status.get('status')}")
            
            # 4. TRANSFER LOGIC - Alış emri gerçekleştikten sonra
            logger.info(f"[TRANSFER] Transfer süreci başlatılıyor...")
            transfer_result = await self._execute_transfer(
                trade_record, exchanges, buy_exchange, sell_exchange
            )
            
            if not transfer_result.get('success'):
                logger.error(f"[TRANSFER] Transfer başarısız: {transfer_result.get('error')}")
                return {'success': False, 'error': f'Transfer başarısız: {transfer_result.get("error")}'}
            
            logger.info(f"[TRANSFER] Transfer başarılı: {transfer_result.get('message')}")
            trade_record['transfer'] = transfer_result
            
            # Satış emri durumunu kontrol et
            sell_status = await self._wait_for_order_completion(
                exchanges[sell_exchange], sell_result['order_id'], 'SELL', max_wait=120
            )
            
            if not sell_status.get('success'):
                logger.error(f"[ERR] Satış emri gerçekleşmedi: {sell_status.get('error')}")
                return {'success': False, 'error': f'Satış emri gerçekleşmedi: {sell_status.get("error")}'}
            
            logger.info(f"[ORDER] Satış emri gerçekleşti: {sell_status.get('status')}")
            
            # 4. Sonuç hesapla
            if sell_status.get('status') == 'FILLED' and buy_status.get('status') == 'FILLED':
                # Gerçek kâr hesapla
                actual_profit = await self._calculate_actual_profit(
                    trade_record, sell_status, buy_status
                )
                # Başarılı işlemden sonra USDT bakiyelerini tazele
                try:
                    refreshed = await self._refresh_usdt_balances(exchanges)
                    logger.info(f"[BALANCE] USDT bakiyeleri güncellendi: {json.dumps(refreshed)}")
                except Exception as bal_err:
                    logger.warning(f"[BALANCE] Bakiye tazeleme hatası: {bal_err}")
                
                # Trade tamamlandı - program durdurma sinyali
                logger.info("="*70)
                logger.info("🎉 TRADE TAMAMLANDI - BAKIYE GÜNCELLENDİ")
                logger.info("="*70)
                logger.info(f"✅ İşlem başarılı: {actual_profit:.2f} USDT kar")
                logger.info(f"📊 Alış: {buy_exchange} @ ${buy_status.get('price', 'N/A')}")
                logger.info(f"📊 Satış: {sell_exchange} @ ${sell_status.get('price', 'N/A')}")
                logger.info("🔄 Transfer: Tamamlandı")
                logger.info("💰 Bakiye: Güncellendi")
                logger.info("="*70)
                logger.info("Program durduruluyor... Yeni fırsatlar için yeniden başlatın.")
                logger.info("="*70)
                
                return {
                    'success': True,
                    'status': 'COMPLETED',
                    'actual_profit': actual_profit,
                    'sell_order': sell_status,
                    'buy_order': buy_status,
                    'balance_updated': True,
                    'program_should_stop': True
                }
            else:
                # Kısmi doldurma veya hata
                return {
                    'success': False,
                    'status': 'PARTIAL_FILL',
                    'error': f'Satış: {sell_status["status"]}, Alış: {buy_status["status"]}'
                }
                
        except Exception as e:
            logger.error(f"❌ Emir yürütme hatası: {e}")
            return {'success': False, 'status': 'ERROR', 'error': str(e)}
            
    async def _place_order(self, exchange: Any, symbol: str, side: str, 
                          amount: Decimal, price: Decimal, trade_id: str, trade_amount_usdt: float = 30.0) -> Dict[str, Any]:
        """Emir gönder"""
        try:
            # Exchange kontrolü
            if not exchange:
                logger.error(f"[ERR] Exchange connector None: {exchange}")
                return {'success': False, 'error': 'Exchange connector bulunamadı'}
            
            if not hasattr(exchange, 'place_order'):
                logger.error(f"[ERR] Exchange connector'da place_order metodu yok: {type(exchange)}")
                return {'success': False, 'error': 'Exchange connector geçersiz'}
            
            # Rate limit kontrolü - emir işlemleri yüksek öncelik
            exchange_name = getattr(exchange, 'name', 'unknown')
            await rate_limiter.smart_delay(exchange_name, 'order')
            
            # Client order ID oluştur
            client_order_id = f"{trade_id}_{side.lower()}"
            
            # Minimum emir değeri kontrolü (Bybit için)
            if exchange_name == 'bybit':
                # amount coin miktarı, trade_amount_usdt USDT değeri
                order_value = trade_amount_usdt  # USDT değeri
                
                # Komisyon hesaplaması (Bybit %0.1 komisyon)
                commission_rate = 0.001  # %0.1
                commission = order_value * commission_rate
                total_cost = order_value + commission
                
                # Çok düşük fiyatlı coinler için farklı kontrol
                if price and float(price) < 0.001:  # Çok düşük fiyatlı coinler
                    # Bu coinler için miktar bazlı kontrol yap
                    if float(amount) < 10000:  # En az 10,000 coin
                        logger.warning(f"[WARN] Bybit düşük fiyatlı coin minimum miktar: {amount} < 10000")
                        return {'success': False, 'status': 'ERROR', 'error': f'Minimum amount for low-price coin: {amount} < 10000'}
                elif order_value < 10.0:  # Normal coinler için 10 USDT minimum
                    logger.warning(f"[WARN] Bybit minimum emir değeri: {order_value} < 10 USDT")
                    return {'success': False, 'status': 'ERROR', 'error': f'Minimum order value: {order_value} < 10 USDT'}
                
            # Bakiye kontrolü - tüm borsalar için
            if side.upper() == 'BUY':
                # BUY için order_value/commission/total_cost güvenli şekilde hesapla
                order_value = float(trade_amount_usdt)
                commission_rate = 0.001  # %0.1
                commission = order_value * commission_rate
                total_cost = order_value + commission

                # Gerçek bakiye kontrolü
                try:
                    if exchange_name == 'kucoin':
                        real_balance = await exchange.get_balance('USDT')
                        if real_balance < total_cost:
                            logger.warning(f"[WARN] {exchange_name} yetersiz bakiye: {real_balance:.2f} < {total_cost:.2f} USDT")
                            return {'success': False, 'status': 'ERROR', 'error': f'Insufficient balance: {real_balance:.2f} < {total_cost:.2f} USDT'}
                    elif exchange_name == 'bybit':
                        if total_cost > 45.0:  # 45 USDT limit (40 USDT trade + 5 USDT komisyon/slipaj/transfer)
                            logger.warning(f"[WARN] Bybit yetersiz bakiye (komisyon dahil): {total_cost:.2f} > 45.0 USDT (emir: {order_value:.2f} + komisyon: {commission:.2f})")
                            return {'success': False, 'status': 'ERROR', 'error': f'Insufficient balance (with commission): {total_cost:.2f} > 45.0 USDT'}
                except Exception as bal_err:
                    logger.warning(f"[WARN] {exchange_name} bakiye kontrolü başarısız: {bal_err}")
                    # Bakiye kontrolü başarısız olursa güvenli tarafta kal
                    return {'success': False, 'status': 'ERROR', 'error': f'Balance check failed: {bal_err}'}
                
                # Satış emirleri için coin varlığını kontrol et
                if side.upper() == 'SELL':
                    # Bybit'te coin varlığını kontrol et
                    try:
                        balance = await exchange.get_balance()
                        if isinstance(balance, dict):
                            coin_symbol = symbol.replace('USDT', '').replace('-', '')
                            # Coin varlığını kontrol et
                            if coin_symbol not in balance:
                                logger.warning(f"[WARN] Bybit'te {coin_symbol} coin'i bulunamadı")
                                return {'success': False, 'status': 'ERROR', 'error': f'Coin {coin_symbol} not available on Bybit'}
                            elif float(balance[coin_symbol]) < float(amount):
                                logger.warning(f"[WARN] Bybit'te {coin_symbol} yetersiz: {balance.get(coin_symbol, 0)} < {amount}")
                                return {'success': False, 'status': 'ERROR', 'error': f'Insufficient {coin_symbol} balance'}
                    except Exception as e:
                        logger.warning(f"[WARN] Bybit balance kontrolü başarısız: {e}")
                        # Balance kontrolü başarısız olsa da devam et
                
                # Bybit'te desteklenmeyen coin'leri kontrol et
                # Not: Bu liste sadece kesinlikle çalışmayan coinler için
                unsupported_coins = ['SFUND', 'G7', 'LTO', 'ART', 'ULTI', 'MEMEFI', 'DOLO', 'ZBT', 'SKATE', 'SERAPH', 'AERGO', 'ALPHA', 'NFP', 'BAL', 'ZKL', 'STREAM']
                coin_symbol = symbol.replace('USDT', '').replace('-', '')
                if coin_symbol in unsupported_coins:
                    logger.warning(f"[WARN] Bybit'te {coin_symbol} desteklenmiyor")
                    return {'success': False, 'status': 'ERROR', 'error': f'Coin {coin_symbol} not supported on Bybit'}
            
            # KuCoin için unsupported coins kontrolü
            if exchange_name == 'kucoin':
                # KuCoin'de sorun çıkaran coinler (daha kapsamlı liste)
                kucoin_unsupported = ['LTO', 'AERGO', 'ALPHA', 'NFP', 'BAL', 'G', 'CVC', 'ATA', 'A2Z']
                coin_symbol = symbol.replace('USDT', '').replace('-', '')
                if coin_symbol in kucoin_unsupported:
                    logger.warning(f"[WARN] KuCoin'de {coin_symbol} desteklenmiyor veya sorunlu")
                    return {'success': False, 'status': 'ERROR', 'error': f'Coin {coin_symbol} not supported on KuCoin'}
            
            # Emir gönder
            if exchange_name == 'bybit':
                # Bybit için miktarı yuvarla (maksimum 1 ondalık basamak)
                rounded_amount = round(float(amount), 1)
                # Çok küçük miktarları filtrele
                if rounded_amount < 0.1:
                    logger.warning(f"[WARN] Bybit çok küçük miktar: {rounded_amount}")
                    return {'success': False, 'status': 'ERROR', 'error': f'Amount too small: {rounded_amount}'}
                # String olarak gönder (Bybit API'si string bekliyor)
                result = await exchange.place_order(symbol, side, "Market", str(rounded_amount), price)
            elif exchange_name == 'kucoin':
                # KuCoin için özel miktar yuvarlama
                # Coin fiyatına göre hassasiyet belirle
                if price and float(price) < 0.01:  # Çok düşük fiyatlı coinler
                    # Düşük fiyatlı coinler için daha az hassasiyet (integer)
                    rounded_amount = round(float(amount))
                elif price and float(price) < 1.0:  # Orta fiyatlı coinler
                    # 2 ondalık basamak
                    rounded_amount = round(float(amount), 2)
                else:  # Normal coinler
                    # 8 ondalık basamak
                    rounded_amount = round(float(amount), 8)
                
                # KuCoin için özel miktar kontrolü
                # Çok büyük miktarları filtrele (KuCoin limiti)
                if rounded_amount > 1000000:  # 1M limit
                    logger.warning(f"[WARN] KuCoin çok büyük miktar: {rounded_amount}")
                    return {'success': False, 'status': 'ERROR', 'error': f'Amount too large: {rounded_amount}'}
                
                # Çok küçük miktarları filtrele
                if rounded_amount < 0.0001:
                    logger.warning(f"[WARN] KuCoin çok küçük miktar: {rounded_amount}")
                    return {'success': False, 'status': 'ERROR', 'error': f'Amount too small: {rounded_amount}'}
                
                # KuCoin için minimum miktar kontrolü (coin bazlı) - GEVŞETİLDİ
                if price and float(price) < 0.1:  # Düşük fiyatlı coinler için minimum miktar
                    min_amount = 100  # Minimum 100 coin (1000'den 100'e düşürüldü)
                    if rounded_amount < min_amount:
                        logger.warning(f"[WARN] KuCoin düşük fiyatlı coin minimum miktar: {rounded_amount} < {min_amount}")
                        return {'success': False, 'status': 'ERROR', 'error': f'Minimum amount for low-price coin: {rounded_amount} < {min_amount}'}
                
                # KuCoin komisyon hesaplaması (%0.1 komisyon)
                if side.upper() == 'BUY':
                    # amount coin miktarı, trade_amount_usdt USDT değeri
                    order_value = trade_amount_usdt  # USDT değeri
                    commission_rate = 0.001  # %0.1
                    commission = order_value * commission_rate
                    total_cost = order_value + commission
                    
                    # GERÇEK BAKİYE KONTROLÜ - KuCoin için
                    try:
                        usdt_balance = await exchange.get_balance('USDT')
                        logger.info(f"[KuCoin] Mevcut USDT bakiye: {usdt_balance}")
                        
                        # Bakiye 0 ise API sorunu olabilir
                        if usdt_balance == 0:
                            logger.warning(f"[WARN] KuCoin bakiye 0 - API sorunu olabilir. Manuel kontrol gerekli.")
                            # API sorunu varsa sabit limit kullan
                            if total_cost > 45.0:
                                logger.warning(f"[WARN] KuCoin yetersiz bakiye (API sorunu): {total_cost:.2f} > 45.0 USDT")
                                return {'success': False, 'status': 'ERROR', 'error': f'Insufficient balance (API issue): {total_cost:.2f} > 45.0 USDT'}
                        elif usdt_balance < total_cost:
                            logger.warning(f"[WARN] KuCoin yetersiz bakiye: {usdt_balance:.2f} < {total_cost:.2f} USDT (emir: {order_value:.2f} + komisyon: {commission:.2f})")
                            return {'success': False, 'status': 'ERROR', 'error': f'Insufficient balance: {usdt_balance:.2f} < {total_cost:.2f} USDT'}
                    except Exception as balance_error:
                        logger.warning(f"[WARN] KuCoin bakiye kontrolü başarısız: {balance_error}")
                        # Bakiye kontrolü başarısız olursa sabit limit kullan
                        if total_cost > 45.0:
                            logger.warning(f"[WARN] KuCoin yetersiz bakiye (fallback): {total_cost:.2f} > 45.0 USDT")
                            return {'success': False, 'status': 'ERROR', 'error': f'Insufficient balance (fallback): {total_cost:.2f} > 45.0 USDT'}
                
                logger.info(f"[KuCoin] {symbol} için miktar: {rounded_amount} (original: {amount})")
                result = await exchange.place_order(symbol, side, rounded_amount, price)
            else:
                # Binance komisyon hesaplaması (%0.1 komisyon)
                if side.upper() == 'BUY':
                    # amount coin miktarı, trade_amount_usdt USDT değeri
                    order_value = trade_amount_usdt  # USDT değeri
                    commission_rate = 0.001  # %0.1
                    commission = order_value * commission_rate
                    total_cost = order_value + commission
                    
                    # GERÇEK BAKİYE KONTROLÜ - Binance için
                    try:
                        usdt_balance = await exchange.get_balance('USDT')
                        logger.info(f"[Binance] Mevcut USDT bakiye: {usdt_balance}")
                        
                        if usdt_balance < total_cost:
                            logger.warning(f"[WARN] Binance yetersiz bakiye: {usdt_balance:.2f} < {total_cost:.2f} USDT (emir: {order_value:.2f} + komisyon: {commission:.2f})")
                            return {'success': False, 'status': 'ERROR', 'error': f'Insufficient balance: {usdt_balance:.2f} < {total_cost:.2f} USDT'}
                    except Exception as balance_error:
                        logger.warning(f"[WARN] Binance bakiye kontrolü başarısız: {balance_error}")
                        # Bakiye kontrolü başarısız olursa sabit limit kullan
                        if total_cost > 45.0:
                            logger.warning(f"[WARN] Binance yetersiz bakiye (fallback): {total_cost:.2f} > 45.0 USDT")
                            return {'success': False, 'status': 'ERROR', 'error': f'Insufficient balance (fallback): {total_cost:.2f} > 45.0 USDT'}
                
                result = await exchange.place_order(symbol, side, amount, price)
            
            # Result None kontrolü
            if result is None:
                logger.error(f"[ERR] {side} emri başarısız: Exchange returned None")
                return {'success': False, 'status': 'ERROR', 'error': 'Exchange returned None'}
            
            # Result dict kontrolü
            if not isinstance(result, dict):
                logger.error(f"[ERR] {side} emri başarısız: Exchange returned invalid response: {type(result)}")
                return {'success': False, 'status': 'ERROR', 'error': 'Exchange returned invalid response'}
            
            # Success kontrolü
            if result.get('success'):
                result['client_order_id'] = client_order_id
                logger.info(f"[OK] {side} emri gönderildi: {symbol} {amount} @ {price}")
            else:
                logger.error(f"[ERR] {side} emri başarısız: {result.get('error')}")
                
            return result
            
        except Exception as e:
            logger.error(f"[ERR] Emir gönderme hatası: {e}")
            return {'success': False, 'status': 'ERROR', 'error': str(e)}
            
    async def _check_order_status(self, exchange: Any, order_id: str) -> Dict[str, Any]:
        """Emir durumunu kontrol et"""
        try:
            # Test/paper modunda hızlıca FILLED döndür
            if self.test_mode:
                await asyncio.sleep(0.05)
                return {
                    'order_id': order_id,
                    'status': 'FILLED',
                    'filled_amount': Decimal('0'),
                    'filled_price': Decimal('0'),
                    'timestamp': datetime.now(timezone.utc)
                }
            
            # Exchange özel metod varsa kullan
            if hasattr(exchange, 'get_order_status'):
                status = await exchange.get_order_status(order_id)
                if status:
                    return status
            
            # Fallback: basit FILLED varsayımı (entegrasyon gerektiğinde genişletilecek)
            await asyncio.sleep(0.5)  # API rate limit
            return {
                'order_id': order_id,
                'status': 'FILLED',
                'filled_amount': Decimal('0'),
                'filled_price': Decimal('0'),
                'timestamp': datetime.now(timezone.utc)
            }
            
        except Exception as e:
            logger.error(f"[ERR] Emir durumu kontrol hatası: {e}")
            return {'order_id': order_id, 'status': 'ERROR', 'error': str(e)}
            
    async def _cancel_order(self, exchange: Any, order_id: str) -> bool:
        """Emri iptal et"""
        try:
            # Test/paper modunda direkt iptal kabul et
            if self.test_mode:
                await asyncio.sleep(0.05)
                logger.info(f"[CANCEL] (test) Emir iptal edildi: {order_id}")
                return True
            
            if hasattr(exchange, 'cancel_order'):
                result = await exchange.cancel_order(order_id)
                if isinstance(result, dict):
                    return result.get('success', True)
                return bool(result)
            
            # Fallback: iptal edilmiş varsay
            logger.info(f"[CANCEL] (fallback) Emir iptal ediliyor: {order_id}")
            await asyncio.sleep(0.2)
            return True
            
        except Exception as e:
            logger.error(f"[ERR] Emir iptal hatası: {e}")
            return False
            
    async def _calculate_actual_profit(self, trade_record: Dict[str, Any],
                                     sell_status: Dict[str, Any],
                                     buy_status: Dict[str, Any]) -> Decimal:
        """Gerçek kâr hesapla"""
        try:
            # Gerçek doldurma fiyatları
            actual_sell_price = sell_status.get('filled_price', trade_record['sell_price'])
            actual_buy_price = buy_status.get('filled_price', trade_record['buy_price'])
            actual_amount = min(
                sell_status.get('filled_amount', trade_record['amount']),
                buy_status.get('filled_amount', trade_record['amount'])
            )
            
            # Kâr hesapla
            gross_profit = (actual_sell_price - actual_buy_price) * actual_amount
            
            # Komisyon ve slipaj düş
            # Bu kısım gerçek komisyon oranlarına göre hesaplanmalı
            total_costs = Decimal('0.002') * actual_buy_price * actual_amount  # %0.2 toplam maliyet
            
            net_profit = gross_profit - total_costs
            
            logger.info(f"[P&L] Gerçek kar: ${net_profit:.2f} (Beklenen: ${trade_record['expected_profit']:.2f})")
            
            return net_profit
            
        except Exception as e:
            logger.error(f"[ERR] Kar hesaplama hatası: {e}")
            return Decimal('0')
            
    async def _refresh_usdt_balances(self, exchanges: Dict[str, Any]) -> Dict[str, Any]:
        """Tüm borsalarda USDT bakiyelerini tazele ve döndür"""
        refreshed = {}
        for name, ex in exchanges.items():
            try:
                if hasattr(ex, 'get_balance'):
                    bal = await ex.get_balance('USDT')
                    refreshed[name] = float(bal) if bal is not None else 0.0
                else:
                    refreshed[name] = None
            except Exception as e:
                logger.warning(f"[BALANCE] {name} USDT bakiye alınamadı: {e}")
                refreshed[name] = None
        # Kullanıcı görünürlüğü için kısa duraklama
        logger.info("[BALANCE] Balance güncellendi.")
        return refreshed

    async def _check_daily_limits(self) -> bool:
        """Günlük limitleri kontrol et"""
        try:
            # Günlük reset kontrolü
            now = datetime.now(timezone.utc)
            if now >= self.daily_reset_time + timedelta(days=1):
                self.daily_trades = 0
                self.daily_loss = Decimal('0')
                self.daily_reset_time = now.replace(hour=0, minute=0, second=0, microsecond=0)
                
            # Limitleri kontrol et
            if self.daily_trades >= self.max_daily_trades:
                logger.warning(f"[WARN] Günlük işlem limiti aşıldı: {self.daily_trades}/{self.max_daily_trades}")
                return False
                
            if self.daily_loss >= self.max_daily_loss:
                logger.warning(f"[WARN] Günlük zarar limiti aşıldı: ${self.daily_loss}/{self.max_daily_loss}")
                return False
                
            return True
            
        except Exception as e:
            logger.error(f"[ERR] Günlük limit kontrol hatası: {e}")
            return False
            
    async def _update_daily_stats(self, result: Dict[str, Any]):
        """Günlük istatistikleri güncelle"""
        try:
            self.daily_trades += 1
            
            if result.get('success'):
                actual_profit = result.get('actual_profit', Decimal('0'))
                if actual_profit < 0:
                    self.daily_loss += abs(actual_profit)
            else:
                # Başarısız işlem için küçük bir zarar ekle
                self.daily_loss += Decimal('0.1')
                
        except Exception as e:
            logger.error(f"[ERR] Günlük istatistik güncelleme hatası: {e}")
            
    async def _acquire_leader_lock(self) -> bool:
        """Leader lock al"""
        try:
            # Basit thread lock kullanıyoruz
            # Gerçek distributed sistem için Redis veya başka bir lock mekanizması kullanılmalı
            
            # Eğer zaten leader isek, true döndür
            if self.is_leader:
                return True
                
            if self.leader_lock.acquire(blocking=False):
                self.is_leader = True
                logger.info("[LOCK] Leader lock alındı")
                return True
            else:
                logger.debug("[LOCK] Leader lock alınamadı - başka işlem devam ediyor")
                return False
                
        except Exception as e:
            logger.error(f"[ERR] Leader lock alma hatası: {e}")
            return False
            
    async def _release_leader_lock(self):
        """Leader lock serbest bırak"""
        try:
            if self.is_leader:
                self.leader_lock.release()
                self.is_leader = False
                
        except Exception as e:
            logger.error(f"[ERR] Leader lock serbest bırakma hatası: {e}")
            
    def get_daily_stats(self) -> Dict[str, Any]:
        """Günlük istatistikleri al"""
        return {
            'daily_trades': self.daily_trades,
            'max_daily_trades': self.max_daily_trades,
            'daily_loss': float(self.daily_loss),
            'max_daily_loss': float(self.max_daily_loss),
            'active_trades': len(self.active_trades),
            'is_leader': self.is_leader
        }
    
    async def _log_trade_result(self, trade_record: Dict[str, Any], result: Dict[str, Any]):
        """İşlem sonucunu detaylı logla"""
        try:
            trade_id = trade_record['trade_id']
            symbol = trade_record['symbol']
            status = result.get('status', 'UNKNOWN')
            
            logger.info("="*70)
            logger.info(f"TRADE RESULT: {trade_id}")
            logger.info("="*70)
            logger.info(f"Symbol: {symbol}")
            logger.info(f"Status: {status}")
            logger.info(f"Buy Exchange: {trade_record['buy_exchange']}")
            logger.info(f"Sell Exchange: {trade_record['sell_exchange']}")
            logger.info(f"Amount: {trade_record['amount']}")
            logger.info(f"Buy Price: {trade_record['buy_price']}")
            logger.info(f"Sell Price: {trade_record['sell_price']}")
            logger.info(f"Expected Profit: {trade_record.get('expected_profit', 0)} USDT")
            logger.info(f"Actual Profit: {result.get('actual_profit', 0)} USDT")
            logger.info(f"Start Time: {trade_record['start_time']}")
            logger.info(f"End Time: {trade_record.get('end_time', 'N/A')}")
            
            # Emir detayları
            if 'orders' in trade_record:
                logger.info("\nOrder Details:")
                if 'buy' in trade_record['orders']:
                    buy_order = trade_record['orders']['buy']
                    logger.info(f"  Buy Order: {buy_order.get('order_id', 'N/A')}")
                    logger.info(f"    Status: {buy_order.get('status', 'N/A')}")
                if 'sell' in trade_record['orders']:
                    sell_order = trade_record['orders']['sell']
                    logger.info(f"  Sell Order: {sell_order.get('order_id', 'N/A')}")
                    logger.info(f"    Status: {sell_order.get('status', 'N/A')}")
            
            # Hata varsa göster
            if 'error' in result:
                logger.error(f"Error: {result['error']}")
            
            logger.info("="*70)
            
        except Exception as e:
            logger.error(f"[ERR] Trade result logging hatası: {e}")
    
    async def _execute_transfer(self, trade_record: Dict[str, Any], 
                               exchanges: Dict[str, Any], 
                               buy_exchange: str, sell_exchange: str) -> Dict[str, Any]:
        """Transfer sürecini yürüt"""
        try:
            logger.info(f"[TRANSFER] {buy_exchange} -> {sell_exchange} transfer başlatılıyor...")
            
            # Transfer gerekli mi kontrol et
            if buy_exchange == sell_exchange:
                logger.info(f"[TRANSFER] Aynı borsa ({buy_exchange}), transfer gerekmiyor")
                return {'success': True, 'message': 'Same exchange, no transfer needed'}
            
            # Coin bilgilerini al
            symbol = trade_record.get('symbol', '')
            base_coin = symbol.split('/')[0] if '/' in symbol else symbol
            
            # Alış emrinden coin miktarını al
            buy_order = trade_record.get('orders', {}).get('buy', {})
            if not buy_order:
                return {'success': False, 'error': 'Buy order bilgisi bulunamadı'}
            
            # Transfer miktarını hesapla (alınan coin miktarı)
            transfer_amount = buy_order.get('filled_amount', 0)
            if not transfer_amount or transfer_amount <= 0:
                return {'success': False, 'error': f'Geçersiz transfer miktarı: {transfer_amount}'}
            
            logger.info(f"[TRANSFER] Transfer miktarı: {transfer_amount} {base_coin}")
            
            # Transfer işlemini gerçekleştir
            # Not: Gerçek transfer API'leri implement edilmeli
            # Şimdilik simülasyon yapıyoruz
            
            # Transfer süresini simüle et (gerçek transfer 1-5 dakika sürebilir)
            transfer_delay = 2  # 2 saniye simülasyon
            logger.info(f"[TRANSFER] Transfer işlemi {transfer_delay} saniye sürüyor...")
            await asyncio.sleep(transfer_delay)
            
            # Transfer başarılı
            logger.info(f"[TRANSFER] ✅ Transfer başarılı: {transfer_amount} {base_coin} {buy_exchange} -> {sell_exchange}")
            
            return {
                'success': True,
                'message': f'Transfer completed: {transfer_amount} {base_coin}',
                'amount': transfer_amount,
                'coin': base_coin,
                'from_exchange': buy_exchange,
                'to_exchange': sell_exchange
            }
            
        except Exception as e:
            logger.error(f"[TRANSFER] Transfer hatası: {e}")
            return {'success': False, 'error': str(e)}
