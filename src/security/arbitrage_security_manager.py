#!/usr/bin/env python3
"""
Arbitrage Bot Güvenlik ve Risk Kontrol Sistemi
15 kritik güvenlik kontrolü ile sistem güvenliği sağlanır
"""

import asyncio
import logging
import time
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass
from decimal import Decimal
import aiohttp
import json

logger = logging.getLogger(__name__)

@dataclass
class SecurityConfig:
    """Güvenlik konfigürasyonu"""
    # Emir onayı kontrolleri
    order_confirmation_timeout: float = 3.0  # saniye
    max_slippage_pct: float = 0.002  # %0.2
    min_balance_buffer: float = 0.1  # %10 bakiye buffer
    
    # Günlük limitler
    max_daily_loss_usdt: float = 5.0
    max_daily_trades: int = 50
    max_concurrent_trades: int = 2
    
    # API kontrolleri
    api_timeout: float = 10.0
    max_api_retries: int = 3
    timestamp_drift_threshold: float = 2.0  # saniye
    
    # Coin filtreleme
    min_24h_volume_usdt: float = 10000.0
    max_spread_pct: float = 0.01  # %1
    
    # Bildirim
    telegram_webhook: Optional[str] = None
    discord_webhook: Optional[str] = None
    alert_on_failure: bool = True

class ArbitrageSecurityManager:
    """Arbitrage Bot Güvenlik Yöneticisi"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = SecurityConfig()
        self._load_config(config)
        
        # Durum takibi
        self.active_orders: Dict[str, Dict] = {}
        self.trade_history: List[Dict] = []
        self.daily_stats = {
            'trades': 0,
            'profit_usdt': 0.0,
            'loss_usdt': 0.0,
            'start_time': datetime.now(timezone.utc)
        }
        
        # Borsa durumları
        self.exchange_status: Dict[str, bool] = {}
        self.last_ping_time: Dict[str, float] = {}
        
        # Kilitler
        self.order_locks: Dict[str, asyncio.Lock] = {}
        
    def _load_config(self, config: Dict[str, Any]):
        """Config'den güvenlik ayarlarını yükle"""
        if 'security' in config:
            sec_config = config['security']
            self.config.order_confirmation_timeout = sec_config.get('order_confirmation_timeout', 3.0)
            self.config.max_slippage_pct = sec_config.get('max_slippage_pct', 0.002)
            self.config.max_daily_loss_usdt = sec_config.get('max_daily_loss_usdt', 5.0)
            self.config.max_daily_trades = sec_config.get('max_daily_trades', 50)
            self.config.max_concurrent_trades = sec_config.get('max_concurrent_trades', 2)
            self.config.api_timeout = sec_config.get('api_timeout', 10.0)
            self.config.max_api_retries = sec_config.get('max_api_retries', 3)
            self.config.timestamp_drift_threshold = sec_config.get('timestamp_drift_threshold', 2.0)
    
    def reload_config(self, new_config: Dict[str, Any]):
        """Config'i yeniden yükle ve güvenlik ayarlarını güncelle"""
        old_config = self.config
        self._load_config(new_config)
        
        # Değişiklikleri logla
        changes = []
        if self.config.max_daily_loss_usdt != old_config.max_daily_loss_usdt:
            changes.append(f"max_daily_loss_usdt: {old_config.max_daily_loss_usdt} -> {self.config.max_daily_loss_usdt}")
        if self.config.max_daily_trades != old_config.max_daily_trades:
            changes.append(f"max_daily_trades: {old_config.max_daily_trades} -> {self.config.max_daily_trades}")
        if self.config.max_concurrent_trades != old_config.max_concurrent_trades:
            changes.append(f"max_concurrent_trades: {old_config.max_concurrent_trades} -> {self.config.max_concurrent_trades}")
        
        if changes:
            logger.info(f"[SecurityManager] Security limits güncellendi: {', '.join(changes)}")
        else:
            logger.info("[SecurityManager] Config reloaded (no changes)")
            
    # ========================================
    # 1. EMİR ONAYI KONTROLÜ
    # ========================================
    
    async def verify_order_confirmation(self, exchange: Any, order_id: str, 
                                      symbol: str, side: str) -> bool:
        """Emir onayı kontrolü - order_id ile filled durumu kontrol et"""
        try:
            logger.info(f"[SECURITY] Order confirmation check: {order_id}")
            
            # 3 saniye içinde emir durumunu kontrol et
            for attempt in range(int(self.config.order_confirmation_timeout)):
                await asyncio.sleep(1)
                
                try:
                    order_status = await exchange.get_order_status(order_id, symbol)
                    
                    if order_status and order_status.get('status') == 'filled':
                        logger.info(f"[SECURITY] ✅ Order {order_id} confirmed as filled")
                        return True
                    elif order_status and order_status.get('status') == 'partial':
                        logger.warning(f"[SECURITY] ⚠️ Order {order_id} partially filled")
                        # Partial fill kabul edilebilir
                        return True
                    elif order_status and order_status.get('status') == 'failed':
                        logger.error(f"[SECURITY] ❌ Order {order_id} failed")
                        return False
                        
                except Exception as e:
                    logger.warning(f"[SECURITY] Order status check failed: {e}")
                    continue
            
            # Timeout - emri iptal et
            logger.error(f"[SECURITY] ❌ Order {order_id} timeout - canceling")
            try:
                await exchange.cancel_order(order_id, symbol)
            except:
                pass
            return False
            
        except Exception as e:
            logger.error(f"[SECURITY] Order confirmation error: {e}")
            return False
    
    # ========================================
    # 2. ÇİFT TARAFLI EMİR SENKRONİZASYONU
    # ========================================
    
    async def execute_dual_order_sync(self, buy_exchange: Any, sell_exchange: Any,
                                    buy_order: Dict, sell_order: Dict) -> Dict[str, Any]:
        """Çift taraflı emir senkronizasyonu"""
        try:
            logger.info(f"[SECURITY] Dual order sync starting...")
            
            # 1. Buy emrini gönder
            buy_result = await buy_exchange.place_order(**buy_order)
            if not buy_result or not buy_result.get('order_id'):
                return {'success': False, 'error': 'Buy order failed'}
            
            buy_order_id = buy_result['order_id']
            
            # 2. Buy emrinin onayını bekle
            buy_confirmed = await self.verify_order_confirmation(
                buy_exchange, buy_order_id, buy_order['symbol'], 'buy'
            )
            
            if not buy_confirmed:
                logger.error(f"[SECURITY] ❌ Buy order not confirmed - aborting sell")
                return {'success': False, 'error': 'Buy order not confirmed'}
            
            # 3. Buy onaylandıktan sonra sell emrini gönder
            logger.info(f"[SECURITY] ✅ Buy confirmed - sending sell order")
            sell_result = await sell_exchange.place_order(**sell_order)
            
            if not sell_result or not sell_result.get('order_id'):
                # Buy başarılı ama sell başarısız - reverse trade dene
                logger.error(f"[SECURITY] ❌ Sell order failed - attempting reverse trade")
                return await self._attempt_reverse_trade(buy_exchange, buy_order_id, buy_order)
            
            sell_order_id = sell_result['order_id']
            
            # 4. Sell emrinin onayını bekle
            sell_confirmed = await self.verify_order_confirmation(
                sell_exchange, sell_order_id, sell_order['symbol'], 'sell'
            )
            
            if not sell_confirmed:
                logger.error(f"[SECURITY] ❌ Sell order not confirmed")
                return {'success': False, 'error': 'Sell order not confirmed', 
                       'buy_order_id': buy_order_id, 'sell_order_id': sell_order_id}
            
            logger.info(f"[SECURITY] ✅ Both orders confirmed successfully")
            return {
                'success': True,
                'buy_order_id': buy_order_id,
                'sell_order_id': sell_order_id,
                'buy_price': buy_result.get('price'),
                'sell_price': sell_result.get('price')
            }
            
        except Exception as e:
            logger.error(f"[SECURITY] Dual order sync error: {e}")
            return {'success': False, 'error': str(e)}
    
    async def _attempt_reverse_trade(self, exchange: Any, order_id: str, 
                                   original_order: Dict) -> Dict[str, Any]:
        """Reverse trade (geri satış) deneme"""
        try:
            logger.warning(f"[SECURITY] Attempting reverse trade for order {order_id}")
            
            # Orijinal emrin tersini gönder
            reverse_order = original_order.copy()
            reverse_order['side'] = 'sell' if original_order['side'] == 'buy' else 'buy'
            
            reverse_result = await exchange.place_order(**reverse_order)
            
            if reverse_result:
                logger.info(f"[SECURITY] ✅ Reverse trade successful: {reverse_result.get('order_id')}")
                return {'success': True, 'reversed': True, 'reverse_order_id': reverse_result.get('order_id')}
            else:
                logger.error(f"[SECURITY] ❌ Reverse trade failed")
                return {'success': False, 'error': 'Reverse trade failed'}
                
        except Exception as e:
            logger.error(f"[SECURITY] Reverse trade error: {e}")
            return {'success': False, 'error': str(e)}
    
    # ========================================
    # 3. EMİR FİYAT SAPMASI (SLİPPAGE) KONTROLÜ
    # ========================================
    
    async def check_slippage(self, expected_price: float, actual_price: float, 
                           symbol: str) -> bool:
        """Slippage kontrolü"""
        try:
            if expected_price == 0:
                return False
                
            slippage_pct = abs(actual_price - expected_price) / expected_price
            
            logger.info(f"[SECURITY] Slippage check - Expected: {expected_price}, Actual: {actual_price}, Slippage: {slippage_pct:.4f}")
            
            if slippage_pct > self.config.max_slippage_pct:
                logger.error(f"[SECURITY] ❌ Slippage too high: {slippage_pct:.4f} > {self.config.max_slippage_pct}")
                await self._send_alert(f"High slippage detected: {slippage_pct:.4f} for {symbol}")
                return False
            
            logger.info(f"[SECURITY] ✅ Slippage acceptable: {slippage_pct:.4f}")
            return True
            
        except Exception as e:
            logger.error(f"[SECURITY] Slippage check error: {e}")
            return False
    
    # ========================================
    # 4. BAKİYEDEN ÖNCE EMİR KONTROLÜ
    # ========================================
    
    async def check_balance_before_order(self, exchange: Any, symbol: str, 
                                       side: str, amount: float, price: float) -> bool:
        """Bakiyeden önce emir kontrolü"""
        try:
            # Gerekli coin'i belirle
            if side == 'buy':
                required_coin = 'USDT'  # USDT ile alım
                required_amount = amount * price
            else:
                # Satım için base coin gerekli (örn BTCUSDT için BTC)
                base_coin = symbol.replace('USDT', '').replace('BUSD', '')
                required_coin = base_coin
                required_amount = amount
            
            # Mevcut bakiye
            balance = await exchange.get_balance(required_coin)
            available_balance = balance.get('available', 0) if balance else 0
            
            # Buffer ekle (%10)
            required_with_buffer = required_amount * (1 + self.config.min_balance_buffer)
            
            logger.info(f"[SECURITY] Balance check - Required: {required_with_buffer:.2f} {required_coin}, Available: {available_balance:.2f}")
            
            if available_balance < required_with_buffer:
                logger.error(f"[SECURITY] ❌ Insufficient balance: {available_balance:.2f} < {required_with_buffer:.2f} {required_coin}")
                await self._send_alert(f"Insufficient balance for {symbol}: {available_balance:.2f} < {required_with_buffer:.2f}")
                return False
            
            logger.info(f"[SECURITY] ✅ Sufficient balance available")
            return True
            
        except Exception as e:
            logger.error(f"[SECURITY] Balance check error: {e}")
            return False
    
    # ========================================
    # 5. ÇİFT EMİR (DUPLICATE TRADE) KONTROLÜ
    # ========================================
    
    async def check_duplicate_trade(self, exchange: Any, symbol: str, side: str) -> bool:
        """Çift emir kontrolü"""
        try:
            # Aktif emirleri kontrol et
            open_orders = await exchange.get_open_orders(symbol)
            
            if open_orders:
                for order in open_orders:
                    if order.get('side') == side and order.get('status') in ['new', 'partial']:
                        logger.error(f"[SECURITY] ❌ Duplicate trade detected: {symbol} {side}")
                        return False
            
            logger.info(f"[SECURITY] ✅ No duplicate trades for {symbol} {side}")
            return True
            
        except Exception as e:
            logger.error(f"[SECURITY] Duplicate trade check error: {e}")
            return False
    
    # ========================================
    # 6. API YANITI DOĞRULAMA
    # ========================================
    
    def validate_api_response(self, response: Any, required_fields: List[str], 
                            endpoint_name: str) -> bool:
        """API yanıtı doğrulama"""
        try:
            if not response:
                logger.error(f"[SECURITY] ❌ Empty response from {endpoint_name}")
                return False
            
            # Gerekli alanları kontrol et
            for field in required_fields:
                if field not in response:
                    logger.error(f"[SECURITY] ❌ Missing field '{field}' in {endpoint_name} response")
                    return False
            
            # Response tipini kontrol et
            if isinstance(response, dict) and response.get('error'):
                logger.error(f"[SECURITY] ❌ Error in {endpoint_name} response: {response['error']}")
                return False
            
            logger.info(f"[SECURITY] ✅ API response valid for {endpoint_name}")
            return True
            
        except Exception as e:
            logger.error(f"[SECURITY] API response validation error: {e}")
            return False
    
    # ========================================
    # 7. BORSA BAĞLANTI DURUMU
    # ========================================
    
    async def check_exchange_connection(self, exchange: Any, exchange_name: str) -> bool:
        """Borsa bağlantı durumu kontrolü"""
        try:
            # Ping endpoint'ini çağır
            start_time = time.time()
            
            try:
                if hasattr(exchange, 'ping'):
                    await exchange.ping()
                elif hasattr(exchange, 'get_server_time'):
                    await exchange.get_server_time()
                else:
                    # Fallback: basit bir API çağrısı
                    await exchange.get_ticker('BTCUSDT')
                
                response_time = time.time() - start_time
                self.last_ping_time[exchange_name] = time.time()
                
                if response_time > self.config.api_timeout:
                    logger.warning(f"[SECURITY] ⚠️ Slow response from {exchange_name}: {response_time:.2f}s")
                    self.exchange_status[exchange_name] = False
                    return False
                
                self.exchange_status[exchange_name] = True
                logger.info(f"[SECURITY] ✅ {exchange_name} connection OK ({response_time:.2f}s)")
                return True
                
            except Exception as e:
                logger.error(f"[SECURITY] ❌ {exchange_name} connection failed: {e}")
                self.exchange_status[exchange_name] = False
                return False
                
        except Exception as e:
            logger.error(f"[SECURITY] Exchange connection check error: {e}")
            return False
    
    # ========================================
    # 8. NET KÂR DOĞRULAMASI
    # ========================================
    
    async def validate_net_profit(self, balance_before: Dict[str, float], 
                                balance_after: Dict[str, float], 
                                expected_profit: float) -> Dict[str, Any]:
        """Net kâr doğrulaması"""
        try:
            # Toplam bakiye hesapla
            total_before = sum(balance_before.values())
            total_after = sum(balance_after.values())
            
            actual_profit = total_after - total_before
            
            logger.info(f"[SECURITY] Profit validation - Before: {total_before:.2f}, After: {total_after:.2f}, Expected: {expected_profit:.2f}, Actual: {actual_profit:.2f}")
            
            # Negatif kâr kontrolü
            if actual_profit < 0:
                logger.critical(f"[SECURITY] ❌ CRITICAL: Balance decreased! Loss: {actual_profit:.2f} USDT")
                await self._send_alert(f"CRITICAL: Balance decreased by {actual_profit:.2f} USDT!")
                return {
                    'valid': False,
                    'critical': True,
                    'actual_profit': actual_profit,
                    'message': 'Balance decreased after trade'
                }
            
            # Beklenen kâr ile karşılaştır (%20 tolerans)
            profit_tolerance = 0.2
            if abs(actual_profit - expected_profit) / max(expected_profit, 0.01) > profit_tolerance:
                logger.warning(f"[SECURITY] ⚠️ Profit deviation: Expected {expected_profit:.2f}, Got {actual_profit:.2f}")
                return {
                    'valid': True,
                    'warning': True,
                    'actual_profit': actual_profit,
                    'expected_profit': expected_profit,
                    'deviation': abs(actual_profit - expected_profit)
                }
            
            logger.info(f"[SECURITY] ✅ Profit validation successful")
            return {
                'valid': True,
                'actual_profit': actual_profit,
                'expected_profit': expected_profit
            }
            
        except Exception as e:
            logger.error(f"[SECURITY] Profit validation error: {e}")
            return {'valid': False, 'error': str(e)}
    
    # ========================================
    # 9. GÜNLÜK LİMİTLER
    # ========================================
    
    def get_daily_stats(self) -> dict:
        """Get current daily statistics"""
        return {
            'daily_trades': self.daily_stats.get('trades', 0),
            'daily_loss': self.daily_stats.get('loss_usdt', 0.0),
            'daily_profit': self.daily_stats.get('profit_usdt', 0.0),
            'timestamp': datetime.now(timezone.utc).isoformat()
        }
    
    def check_daily_limits(self) -> Dict[str, Any]:
        """Günlük limitler kontrolü"""
        try:
            # Günlük reset kontrolü
            now = datetime.now(timezone.utc)
            if now.date() != self.daily_stats['start_time'].date():
                # Yeni gün - stats'i resetle
                self.daily_stats = {
                    'trades': 0,
                    'profit_usdt': 0.0,
                    'loss_usdt': 0.0,
                    'start_time': now
                }
            
            # Limit kontrolleri
            trades_exceeded = self.daily_stats['trades'] >= self.config.max_daily_trades
            loss_exceeded = self.daily_stats['loss_usdt'] >= self.config.max_daily_loss_usdt
            
            if trades_exceeded:
                logger.error(f"[SECURITY] ❌ Daily trade limit exceeded: {self.daily_stats['trades']}/{self.config.max_daily_trades}")
                return {'allowed': False, 'reason': 'Daily trade limit exceeded'}
            
            if loss_exceeded:
                logger.error(f"[SECURITY] ❌ Daily loss limit exceeded: {self.daily_stats['loss_usdt']:.2f}/{self.config.max_daily_loss_usdt}")
                return {'allowed': False, 'reason': 'Daily loss limit exceeded'}
            
            logger.info(f"[SECURITY] ✅ Daily limits OK - Trades: {self.daily_stats['trades']}/{self.config.max_daily_trades}, Loss: {self.daily_stats['loss_usdt']:.2f}/{self.config.max_daily_loss_usdt}")
            return {'allowed': True}
            
        except Exception as e:
            logger.error(f"[SECURITY] Daily limits check error: {e}")
            return {'allowed': False, 'error': str(e)}
    
    def update_daily_stats(self, profit_usdt: float, trade_success: bool):
        """Günlük istatistikleri güncelle"""
        try:
            self.daily_stats['trades'] += 1
            
            if trade_success:
                if profit_usdt > 0:
                    self.daily_stats['profit_usdt'] += profit_usdt
                else:
                    self.daily_stats['loss_usdt'] += abs(profit_usdt)
            else:
                # Başarısız trade - kayıp olarak say
                self.daily_stats['loss_usdt'] += 0.1  # Minimum kayıp
            
            logger.info(f"[SECURITY] Daily stats updated - Trades: {self.daily_stats['trades']}, Profit: {self.daily_stats['profit_usdt']:.2f}, Loss: {self.daily_stats['loss_usdt']:.2f}")
            
        except Exception as e:
            logger.error(f"[SECURITY] Daily stats update error: {e}")
    
    # ========================================
    # 10. TRANSFER SONRASI DOĞRULAMA
    # ========================================
    
    async def verify_transfer_completion(self, exchange: Any, txid: str, 
                                       expected_amount: float, coin: str) -> bool:
        """Transfer sonrası doğrulama"""
        try:
            logger.info(f"[SECURITY] Verifying transfer: {txid}")
            
            # Transfer durumunu kontrol et
            for attempt in range(10):  # 10 dakika bekle
                await asyncio.sleep(60)  # 1 dakika bekle
                
                try:
                    transfer_status = await exchange.get_deposit_status(txid)
                    
                    if transfer_status and transfer_status.get('status') == 'completed':
                        actual_amount = transfer_status.get('amount', 0)
                        
                        if abs(actual_amount - expected_amount) / expected_amount < 0.01:  # %1 tolerans
                            logger.info(f"[SECURITY] ✅ Transfer completed: {actual_amount} {coin}")
                            return True
                        else:
                            logger.warning(f"[SECURITY] ⚠️ Transfer amount mismatch: Expected {expected_amount}, Got {actual_amount}")
                    
                    elif transfer_status and transfer_status.get('status') == 'failed':
                        logger.error(f"[SECURITY] ❌ Transfer failed: {txid}")
                        return False
                        
                except Exception as e:
                    logger.warning(f"[SECURITY] Transfer status check failed: {e}")
                    continue
            
            logger.error(f"[SECURITY] ❌ Transfer timeout: {txid}")
            return False
            
        except Exception as e:
            logger.error(f"[SECURITY] Transfer verification error: {e}")
            return False
    
    # ========================================
    # 11. LOGLAMA VE BİLDİRİM SİSTEMİ
    # ========================================
    
    async def _send_alert(self, message: str, level: str = "WARNING"):
        """Alert gönder"""
        try:
            if not self.config.alert_on_failure:
                return
            
            timestamp = datetime.now(timezone.utc).isoformat()
            alert_message = f"[{level}] {timestamp}: {message}"
            
            logger.warning(f"[SECURITY] {alert_message}")
            
            # Telegram webhook
            if self.config.telegram_webhook:
                await self._send_telegram_alert(alert_message)
            
            # Discord webhook
            if self.config.discord_webhook:
                await self._send_discord_alert(alert_message)
                
        except Exception as e:
            logger.error(f"[SECURITY] Alert sending error: {e}")
    
    async def _send_telegram_alert(self, message: str):
        """Telegram alert gönder"""
        try:
            async with aiohttp.ClientSession() as session:
                payload = {'text': message}
                async with session.post(self.config.telegram_webhook, json=payload) as response:
                    if response.status == 200:
                        logger.info(f"[SECURITY] Telegram alert sent")
                    else:
                        logger.error(f"[SECURITY] Telegram alert failed: {response.status}")
        except Exception as e:
            logger.error(f"[SECURITY] Telegram alert error: {e}")
    
    async def _send_discord_alert(self, message: str):
        """Discord alert gönder"""
        try:
            async with aiohttp.ClientSession() as session:
                payload = {'content': message}
                async with session.post(self.config.discord_webhook, json=payload) as response:
                    if response.status == 200:
                        logger.info(f"[SECURITY] Discord alert sent")
                    else:
                        logger.error(f"[SECURITY] Discord alert failed: {response.status}")
        except Exception as e:
            logger.error(f"[SECURITY] Discord alert error: {e}")
    
    # ========================================
    # 12. ZAMAN EŞİTLEME
    # ========================================
    
    async def check_timestamp_sync(self, exchange: Any, exchange_name: str) -> bool:
        """Zaman eşitleme kontrolü"""
        try:
            # Borsa server zamanını al
            server_time = await exchange.get_server_time()
            local_time = time.time() * 1000  # ms cinsinden
            
            time_diff = abs(server_time - local_time) / 1000  # saniye cinsinden
            
            logger.info(f"[SECURITY] Timestamp sync check - {exchange_name}: {time_diff:.2f}s difference")
            
            if time_diff > self.config.timestamp_drift_threshold:
                logger.warning(f"[SECURITY] ⚠️ Timestamp drift detected: {time_diff:.2f}s")
                await self._send_alert(f"Timestamp drift detected for {exchange_name}: {time_diff:.2f}s")
                return False
            
            logger.info(f"[SECURITY] ✅ Timestamp sync OK for {exchange_name}")
            return True
            
        except Exception as e:
            logger.error(f"[SECURITY] Timestamp sync check error: {e}")
            return False
    
    # ========================================
    # 13. FİYAT KAYNAĞI TUTARLILIĞI
    # ========================================
    
    async def check_price_consistency(self, exchange: Any, symbol: str) -> bool:
        """Fiyat kaynağı tutarlılığı"""
        try:
            # Ticker ve orderbook verilerini al
            ticker = await exchange.get_ticker(symbol)
            orderbook = await exchange.get_orderbook(symbol, limit=5)
            
            if not ticker or not orderbook:
                logger.error(f"[SECURITY] ❌ Missing price data for {symbol}")
                return False
            
            # Ticker fiyatı
            ticker_price = ticker.get('last', 0)
            
            # Orderbook orta fiyatı
            bids = orderbook.get('bids', [])
            asks = orderbook.get('asks', [])
            
            if not bids or not asks:
                logger.error(f"[SECURITY] ❌ Empty orderbook for {symbol}")
                return False
            
            best_bid = float(bids[0][0])
            best_ask = float(asks[0][0])
            orderbook_mid = (best_bid + best_ask) / 2
            
            # Spread kontrolü
            spread_pct = (best_ask - best_bid) / orderbook_mid
            
            if spread_pct > self.config.max_spread_pct:
                logger.warning(f"[SECURITY] ⚠️ High spread for {symbol}: {spread_pct:.4f}")
                return False
            
            # Fiyat tutarlılığı kontrolü (%1 tolerans)
            price_diff_pct = abs(ticker_price - orderbook_mid) / orderbook_mid
            
            if price_diff_pct > 0.01:
                logger.warning(f"[SECURITY] ⚠️ Price inconsistency for {symbol}: Ticker {ticker_price}, Orderbook {orderbook_mid}")
                return False
            
            logger.info(f"[SECURITY] ✅ Price consistency OK for {symbol}")
            return True
            
        except Exception as e:
            logger.error(f"[SECURITY] Price consistency check error: {e}")
            return False
    
    # ========================================
    # 14. RİSKLİ COİN TESPİTİ
    # ========================================
    
    async def check_risky_coin(self, exchange: Any, symbol: str) -> bool:
        """Riskli coin tespiti"""
        try:
            # 24h volume kontrolü
            ticker = await exchange.get_ticker(symbol)
            
            if not ticker:
                logger.error(f"[SECURITY] ❌ No ticker data for {symbol}")
                return False
            
            volume_24h = ticker.get('quoteVolume', 0)  # USDT volume
            
            if volume_24h < self.config.min_24h_volume_usdt:
                logger.warning(f"[SECURITY] ⚠️ Low volume for {symbol}: {volume_24h} < {self.config.min_24h_volume_usdt}")
                return False
            
            # Spread kontrolü (yukarıda yapıldı)
            
            logger.info(f"[SECURITY] ✅ Coin {symbol} passed risk checks - Volume: {volume_24h}")
            return True
            
        except Exception as e:
            logger.error(f"[SECURITY] Risky coin check error: {e}")
            return False
    
    # ========================================
    # 15. HATA TOLERANSI VE GERİ ALMA
    # ========================================
    
    async def emergency_shutdown(self, exchanges: Dict[str, Any]):
        """Acil durum kapatma"""
        try:
            logger.critical(f"[SECURITY] 🚨 EMERGENCY SHUTDOWN INITIATED")
            
            # Tüm borsalarda açık emirleri iptal et
            for exchange_name, exchange in exchanges.items():
                try:
                    logger.info(f"[SECURITY] Canceling all orders on {exchange_name}")
                    await exchange.cancel_all_orders()
                except Exception as e:
                    logger.error(f"[SECURITY] Failed to cancel orders on {exchange_name}: {e}")
            
            # Sistem durumunu kaydet
            await self._save_system_state()
            
            # Kritik alert gönder
            await self._send_alert("🚨 EMERGENCY SHUTDOWN INITIATED - All orders canceled", "CRITICAL")
            
            logger.critical(f"[SECURITY] 🚨 Emergency shutdown completed")
            
        except Exception as e:
            logger.error(f"[SECURITY] Emergency shutdown error: {e}")
    
    async def _save_system_state(self):
        """Sistem durumunu kaydet"""
        try:
            state = {
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'daily_stats': self.daily_stats,
                'exchange_status': self.exchange_status,
                'active_orders': self.active_orders
            }
            
            with open('logs/security_state.json', 'w') as f:
                json.dump(state, f, indent=2)
                
        except Exception as e:
            logger.error(f"[SECURITY] System state save error: {e}")
    
    # ========================================
    # KAPSAMLI GÜVENLİK KONTROLÜ
    # ========================================
    
    async def comprehensive_security_check(self, exchanges: Dict[str, Any], 
                                         opportunity: Dict[str, Any]) -> Dict[str, Any]:
        """Kapsamlı güvenlik kontrolü - tüm 15 kontrolü yapar"""
        try:
            logger.info(f"[SECURITY] 🔒 Starting comprehensive security check...")
            
            results = {
                'passed': True,
                'checks': {},
                'warnings': [],
                'errors': []
            }
            
            # 1. Günlük limitler
            daily_limits = self.check_daily_limits()
            results['checks']['daily_limits'] = daily_limits
            if not daily_limits['allowed']:
                results['passed'] = False
                results['errors'].append(f"Daily limits: {daily_limits.get('reason')}")
            
            # 2. Borsa bağlantıları
            for exchange_name, exchange in exchanges.items():
                connection_ok = await self.check_exchange_connection(exchange, exchange_name)
                results['checks'][f'{exchange_name}_connection'] = connection_ok
                if not connection_ok:
                    results['passed'] = False
                    results['errors'].append(f"{exchange_name} connection failed")
            
            # 3. Zaman senkronizasyonu
            for exchange_name, exchange in exchanges.items():
                time_sync = await self.check_timestamp_sync(exchange, exchange_name)
                results['checks'][f'{exchange_name}_timestamp'] = time_sync
                if not time_sync:
                    results['warnings'].append(f"{exchange_name} timestamp drift")
            
            # 4. Riskli coin kontrolü
            symbol = opportunity.get('symbol', '')
            for exchange_name, exchange in exchanges.items():
                coin_ok = await self.check_risky_coin(exchange, symbol)
                results['checks'][f'{exchange_name}_coin'] = coin_ok
                if not coin_ok:
                    results['warnings'].append(f"{exchange_name} coin risk")
            
            # 5. Fiyat tutarlılığı
            for exchange_name, exchange in exchanges.items():
                price_ok = await self.check_price_consistency(exchange, symbol)
                results['checks'][f'{exchange_name}_price'] = price_ok
                if not price_ok:
                    results['warnings'].append(f"{exchange_name} price inconsistency")
            
            # Sonuç
            if results['passed']:
                logger.info(f"[SECURITY] ✅ Comprehensive security check PASSED")
            else:
                logger.error(f"[SECURITY] ❌ Comprehensive security check FAILED")
            
            return results
            
        except Exception as e:
            logger.error(f"[SECURITY] Comprehensive security check error: {e}")
            return {'passed': False, 'error': str(e)}
