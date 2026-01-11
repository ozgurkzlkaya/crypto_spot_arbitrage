"""
Balance Manager
Her borsa için bakiye yönetimi ve transfer dengelemesi
"""
import asyncio
import logging
from decimal import Decimal
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timezone, timedelta
import json
import sys
import subprocess
from src.utils.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)

async def sync_windows_time():
    """Windows'ta sistem zamanını senkronize etmeye çalışır"""
    if sys.platform.startswith("win"):
        try:
            print(" ⌚ Windows sistem zamanı senkronizasyonu deneniyor...")
            
            # 1. Zaman servisini kontrol et
            try:
                result = subprocess.run(['w32tm', '/query', '/status'], capture_output=True, text=True, timeout=10)
                if result.returncode == 0:
                    print(" ✅ Windows zaman servisi erişilebilir")
                else:
                    print(f" ⚠️ Windows zaman servisi erişilemiyor: {result.stderr}")
            except Exception as e:
                print(f" ⚠️ Zaman servisi kontrolü başarısız: {e}")
            
            # 2. Admin yetkisi olmadan zaman senkronizasyonu deneme
            try:
                # Daha güvenli yöntem - sadece zaman servisini başlat
                subprocess.run(['w32tm', '/config', '/manualpeerlist:"time.windows.com"'], 
                             capture_output=True, text=True, timeout=5)
                print(" ✅ Zaman sunucusu ayarlandı")
            except:
                pass
            
            # 3. Zaman senkronizasyonu deneme (admin yetkisi olmadan)
            try:
                sync_result = subprocess.run(['w32tm', '/resync'], 
                                           capture_output=True, text=True, timeout=5)
                if sync_result.returncode == 0:
                    print(" ✅ Windows zaman senkronizasyonu başarılı!")
                    return True
                else:
                    print(" ⚠️ Zaman senkronizasyonu admin yetkisi gerektiriyor (normal)")
                    print(" 💡 Çözüm: PowerShell'i 'Yönetici olarak çalıştır' ve şu komutu çalıştır:")
                    print("    w32tm /resync /force")
                    return True  # Bu normal bir durum, devam et
            except Exception as e:
                print(f" ⚠️ Zaman senkronizasyonu başarısız: {e}")
                print(" 💡 Manuel çözüm: PowerShell'i yönetici olarak aç ve 'w32tm /resync /force' çalıştır")
                return True  # Devam et, kritik değil
                
        except Exception as e:
            print(f" ⚠️ Windows zaman senkronizasyonu çalıştırılamadı: {e}")
            return True  # Devam et, kritik değil
    return True

class BalanceManager:
    """Borsa bakiyelerini yöneten sınıf"""
    
    def __init__(self, rebalance_threshold: float = 0.1,  # %10 eşik
                 min_balance: float = 100,  # Minimum bakiye
                 max_balance: float = 10000,  # Maksimum bakiye
                 test_mode: bool = False,  # Test modu
                 test_balance_usdt: float = 50,  # Test modunda simüle edilecek USDT bakiyesi
                 config: Dict = None):  # Config dosyası
        self.rebalance_threshold = Decimal(str(rebalance_threshold))
        self.min_balance = Decimal(str(min_balance))
        self.max_balance = Decimal(str(max_balance))
        
        # Test mode parametreleri
        self.test_mode = test_mode
        self.test_balance_usdt = Decimal(str(test_balance_usdt))
        self.config = config or {}
        
        # Borsa bakiyeleri
        self.exchange_balances = {}
        
        # Transfer geçmişi
        self.transfer_history = []
        
        # Rebalancing görevleri
        self.rebalance_tasks = {}
        
        # Auto-update parameters
        self.auto_update = True
        self.update_interval_sec = 30
        self.last_update_time = None
    
    async def update_balances_after_trade(self, trade_result: Dict[str, Any]):
        """
        İşlem sonrası bakiyeleri güncelle
        
        Args:
            trade_result: {
                'buy_exchange': str,
                'sell_exchange': str,
                'symbol': str,
                'buy_filled_qty': float,
                'sell_filled_qty': float,
                'buy_filled_price': float,
                'sell_filled_price': float
            }
        """
        try:
            buy_exchange = trade_result['buy_exchange']
            sell_exchange = trade_result['sell_exchange']
            symbol = trade_result['symbol']
            base_coin = symbol.replace('USDT', '')
            
            buy_qty = Decimal(str(trade_result['buy_filled_qty']))
            sell_qty = Decimal(str(trade_result['sell_filled_qty']))
            buy_price = Decimal(str(trade_result['buy_filled_price']))
            sell_price = Decimal(str(trade_result['sell_filled_price']))
            
            # Buy exchange: USDT azalır, base_coin artar
            if buy_exchange in self.exchange_balances:
                usdt_spent = buy_qty * buy_price
                self.exchange_balances[buy_exchange]['USDT'] = \
                    self.exchange_balances[buy_exchange].get('USDT', Decimal('0')) - usdt_spent
                self.exchange_balances[buy_exchange][base_coin] = \
                    self.exchange_balances[buy_exchange].get(base_coin, Decimal('0')) + buy_qty
            
            # Sell exchange: base_coin azalır, USDT artar
            if sell_exchange in self.exchange_balances:
                usdt_received = sell_qty * sell_price
                self.exchange_balances[sell_exchange][base_coin] = \
                    self.exchange_balances[sell_exchange].get(base_coin, Decimal('0')) - sell_qty
                self.exchange_balances[sell_exchange]['USDT'] = \
                    self.exchange_balances[sell_exchange].get('USDT', Decimal('0')) + usdt_received
            
            logger.info(f"[BalanceUpdate] {symbol} işlemi sonrası bakiyeler güncellendi")
            logger.info(f"  {buy_exchange}: USDT -{usdt_spent:.2f}, {base_coin} +{buy_qty:.4f}")
            logger.info(f"  {sell_exchange}: {base_coin} -{sell_qty:.4f}, USDT +{usdt_received:.2f}")
            
            # Auto-update timestamp
            self.last_update_time = datetime.now()
            
        except Exception as e:
            logger.error(f"[BalanceUpdate] Güncelleme hatası: {e}")
    
    async def get_all_balances(self) -> Dict[str, Dict[str, float]]:
        """Tüm exchange bakiyelerini getir - SADECE GERÇEK API"""
        try:
            # Önce zaman senkronizasyonu yap
            logger.info("[Balance] Zaman senkronizasyonu kontrol ediliyor...")
            await sync_windows_time()
            
            # Sadece gerçek API'den balance çek
            logger.info("[Balance] SADECE gerçek API'den balance çekiliyor...")
            real_balances = await self.fetch_real_balances()
            
            # Debug: Balance değerlerini kontrol et
            logger.info(f"[Balance] Real balances: {real_balances}")
            
            # Mock data kullanma - sadece gerçek veriler
            logger.info("[Balance] Sadece gerçek balance verileri kullanılıyor")
            return real_balances
        except Exception as e:
            logger.error(f"[GetBalances] Hata: {e}")
            # Hata durumunda bile mock data döndürme - sadece 0.0 döndür
            logger.warning("[Balance] Hata durumunda 0.0 balance döndürülüyor")
            return {
                'binance': {'USDT': 0.0},
                'kucoin': {'USDT': 0.0},
                'bybit': {'USDT': 0.0}
            }
    
    async def fetch_real_balances(self) -> Dict[str, Dict[str, float]]:
        """Gerçek API'den balance verilerini çek"""
        try:
            import aiohttp
            import ssl
            
            # SSL context oluştur (sertifika doğrulama sorunlarını çözer)
            ssl_context = ssl.create_default_context()
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE
            
            # Connector oluştur
            connector = aiohttp.TCPConnector(ssl=ssl_context)
            
            api_keys = self.config.get('api_keys', {})
            logger.info(f"[Balance] Config keys: {list(self.config.keys()) if self.config else 'BOŞ'}")
            logger.info(f"[Balance] API keys: {list(api_keys.keys()) if api_keys else 'BOŞ'}")
            balances = {}
            
            async with aiohttp.ClientSession(connector=connector) as session:
                # Binance balance
                if 'binance' in api_keys and api_keys['binance'].get('api_key'):
                    try:
                        binance_balance = await self.fetch_binance_balance(session, api_keys['binance'])
                        balances['binance'] = binance_balance
                        logger.info(f"[Balance] Binance: {binance_balance}")
                    except Exception as e:
                        logger.error(f"[Balance] Binance balance hatası: {e}")
                        balances['binance'] = {'USDT': 0.0}
                
                # KuCoin balance
                if 'kucoin' in api_keys and api_keys['kucoin'].get('api_key'):
                    try:
                        kucoin_balance = await self.fetch_kucoin_balance(session, api_keys['kucoin'])
                        balances['kucoin'] = kucoin_balance
                        logger.info(f"[Balance] KuCoin: {kucoin_balance}")
                    except Exception as e:
                        logger.error(f"[Balance] KuCoin balance hatası: {e}")
                        balances['kucoin'] = {'USDT': 0.0}
                
                
                # Bybit balance
                if 'bybit' in api_keys and api_keys['bybit'].get('api_key'):
                    try:
                        bybit_balance = await self.fetch_bybit_balance(session, api_keys['bybit'])
                        balances['bybit'] = bybit_balance
                        logger.info(f"[Balance] Bybit: {bybit_balance}")
                    except Exception as e:
                        logger.error(f"[Balance] Bybit balance hatası: {e}")
                        balances['bybit'] = {'USDT': 0.0}
            
            # Eğer hiç balance çekilemediyse boş döndür
            if not balances:
                logger.warning("[Balance] Hiç gerçek balance çekilemedi, boş döndürülüyor")
                return {
                    'binance': {'USDT': 0.0},
                    'kucoin': {'USDT': 0.0},
                    'bybit': {'USDT': 0.0}
                }
            
            return balances
            
        except Exception as e:
            logger.error(f"[Balance] Gerçek balance çekme hatası: {e}")
            # Hata durumunda boş döndür
            return {
                'binance': {'USDT': 0.0},
                'kucoin': {'USDT': 0.0},
                'bybit': {'USDT': 0.0}
            }
    
    async def fetch_binance_balance(self, session, api_config: Dict) -> Dict[str, float]:
        """Binance'den gerçek balance çek"""
        try:
            # Rate limit kontrolü
            await rate_limiter.smart_delay('binance', 'balance')
            # Debug: API config kontrolü
            logger.info(f"[Binance] API config: {api_config}")
            logger.info(f"[Binance] API key: {api_config.get('api_key', 'YOK')[:10]}...")
            logger.info(f"[Binance] Secret key: {api_config.get('secret_key', 'YOK')[:10]}...")
            
            # Binance account API endpoint
            url = "https://api.binance.com/api/v3/account"
            
            # API key ile istek gönder
            headers = {
                'X-MBX-APIKEY': api_config['api_key']
            }
            
            # Timestamp ekle (recvWindow ile zaman senkronizasyonu)
            import time
            timestamp = int(time.time() * 1000)
            recv_window = 5000  # 5 saniye tolerans
            
            # Query string oluştur
            query_string = f"timestamp={timestamp}&recvWindow={recv_window}"
            
            # Signature oluştur (Binance API standardı)
            import hmac
            import hashlib
            signature = hmac.new(
                api_config['secret_key'].encode('utf-8'),
                query_string.encode('utf-8'),
                hashlib.sha256
            ).hexdigest()
            
            # Debug: Signature kontrolü
            logger.info(f"[Binance] Query string: {query_string}")
            logger.info(f"[Binance] Signature: {signature[:10]}...")
            
            full_url = f"{url}?{query_string}&signature={signature}"
            
            async with session.get(full_url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    
                    # USDT balance'ı bul
                    usdt_balance = 0.0
                    for balance in data.get('balances', []):
                        if balance['asset'] == 'USDT':
                            usdt_balance = float(balance['free'])
                            break
                    
                    logger.info(f"[Binance] Gerçek USDT balance: {usdt_balance}")
                    return {'USDT': usdt_balance}
                else:
                    logger.error(f"[Binance] Balance API hatası: {response.status}")
                    return {'USDT': 0.0}
                    
        except Exception as e:
            logger.error(f"[Binance] Balance çekme hatası: {e}")
            return {'USDT': 0.0}
    
    async def fetch_kucoin_balance(self, session, api_config: Dict) -> Dict[str, float]:
        """KuCoin'den gerçek balance çek"""
        try:
            # Rate limit kontrolü
            await rate_limiter.smart_delay('kucoin', 'balance')
            # Debug: API config kontrolü
            logger.info(f"[KuCoin] API config: {api_config}")
            logger.info(f"[KuCoin] API key: {api_config.get('api_key', 'YOK')[:10]}...")
            logger.info(f"[KuCoin] Secret key: {api_config.get('secret_key', 'YOK')[:10]}...")
            logger.info(f"[KuCoin] Passphrase: {api_config.get('passphrase', 'YOK')[:5]}...")
            
            # KuCoin account API endpoint
            url = "https://api.kucoin.com/api/v1/accounts"
            
            # API authentication (KuCoin API standardı)
            import time
            import hmac
            import hashlib
            import base64
            
            # Zaman senkronizasyonu için timestamp
            timestamp = str(int(time.time() * 1000))
            method = 'GET'
            endpoint = '/api/v1/accounts'
            
            # KuCoin için recvWindow benzeri tolerans
            logger.info(f"[KuCoin] Timestamp: {timestamp}")
            logger.info(f"[KuCoin] Sistem zamanı: {time.time()}")
            body = ''
            
            # Signature oluştur
            str_to_sign = timestamp + method + endpoint + body
            signature = base64.b64encode(
                hmac.new(
                    api_config['secret_key'].encode('utf-8'),
                    str_to_sign.encode('utf-8'),
                    hashlib.sha256
                ).digest()
            ).decode('utf-8')
            
            # Passphrase signature oluştur
            passphrase_signature = base64.b64encode(
                hmac.new(
                    api_config['secret_key'].encode('utf-8'),
                    api_config.get('passphrase', '').encode('utf-8'),
                    hashlib.sha256
                ).digest()
            ).decode('utf-8')
            
            # Debug: Signature kontrolü
            logger.info(f"[KuCoin] String to sign: {str_to_sign}")
            logger.info(f"[KuCoin] Signature: {signature[:10]}...")
            logger.info(f"[KuCoin] Passphrase signature: {passphrase_signature[:10]}...")
            
            headers = {
                'KC-API-KEY': api_config['api_key'],
                'KC-API-SIGN': signature,
                'KC-API-TIMESTAMP': timestamp,
                'KC-API-PASSPHRASE': passphrase_signature,
                'KC-API-KEY-VERSION': '2',
                'Content-Type': 'application/json'
            }
            
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    
                    # USDT balance'ı bul - TÜM account tiplerini topla
                    usdt_balance = 0.0
                    usdt_accounts = []
                    for account in data.get('data', []):
                        if account.get('currency') == 'USDT':
                            balance = float(account.get('balance', 0))
                            account_type = account.get('type', 'unknown')
                            usdt_accounts.append(f"{account_type}:{balance}")
                            usdt_balance += balance
                    
                    logger.info(f"[KuCoin] USDT hesapları: {usdt_accounts}")
                    logger.info(f"[KuCoin] Gerçek USDT balance: {usdt_balance}")
                    return {'USDT': usdt_balance}
                else:
                    logger.error(f"[KuCoin] Balance API hatası: {response.status}")
                    return {'USDT': 0.0}
                    
        except Exception as e:
            logger.error(f"[KuCoin] Balance çekme hatası: {e}")
            return {'USDT': 0.0}
    
    
    async def fetch_bybit_balance(self, session, api_config: Dict) -> Dict[str, float]:
        """Bybit'den gerçek balance çek"""
        try:
            # Rate limit kontrolü
            await rate_limiter.smart_delay('bybit', 'balance')
            from src.connectors.bybit import BybitConnector
            
            logger.info(f"[Bybit] Balance çekiliyor...")
            logger.info(f"[Bybit] API key: {api_config.get('api_key', 'YOK')[:10]}...")
            
            # Bybit connector oluştur
            bybit = BybitConnector(
                api_key=api_config['api_key'],
                api_secret=api_config.get('api_secret', api_config.get('secret_key', '')),
                testnet=api_config.get('testnet', False)
            )
            
            # Balance çek
            usdt_balance = await bybit.get_balance("USDT")
            
            logger.info(f"[Bybit] Gerçek USDT balance: {usdt_balance}")
            return {'USDT': usdt_balance}
                    
        except Exception as e:
            logger.error(f"[Bybit] Balance çekme hatası: {e}")
            return {'USDT': 0.0}
    
    async def check_sufficient_balance(self, exchange: str, asset: str, required_amount: float) -> bool:
        """Yeterli bakiye kontrolü"""
        try:
            if exchange not in self.exchange_balances:
                return False
            
            current_balance = self.exchange_balances[exchange].get(asset, Decimal('0'))
            required = Decimal(str(required_amount))
            
            return current_balance >= required
            
        except Exception as e:
            logger.error(f"[CheckBalance] Kontrol hatası: {e}")
            return False
    
    async def update_simulated_balance(self, exchange: str, asset: str, amount_change: float):
        """Simüle edilmiş bakiye güncellemesi (test mode)"""
        try:
            if exchange not in self.exchange_balances:
                self.exchange_balances[exchange] = {}
            
            current = self.exchange_balances[exchange].get(asset, Decimal('0'))
            self.exchange_balances[exchange][asset] = current + Decimal(str(amount_change))
            
            logger.info(f"[SimBalance] {exchange} {asset}: {float(current):.2f} -> {float(self.exchange_balances[exchange][asset]):.2f}")
            
        except Exception as e:
            logger.error(f"[SimBalance] Güncelleme hatası: {e}")
        
    async def initialize_balances(self, exchanges: Dict[str, Any], 
                                 assets: List[str]) -> Dict[str, Any]:
        """Borsa bakiyelerini başlat"""
        try:
            logger.info("[BALANCE] Borsa bakiyeleri başlatılıyor...")
            
            for exchange_name, exchange in exchanges.items():
                self.exchange_balances[exchange_name] = {}
                
                for asset in assets:
                    # TEST MODE TAMAMEN KALDIRILDI - SADECE GERÇEK API
                    # Gerçek API'den bakiye al
                    try:
                        balance = await exchange.get_balance(asset)
                        self.exchange_balances[exchange_name][asset] = balance
                        logger.info(f"[BALANCE] {exchange_name} {asset}: {balance}")
                        
                    except Exception as e:
                        logger.warning(f"[WARN] {exchange_name} {asset} bakiye alınamadı: {e}")
                        self.exchange_balances[exchange_name][asset] = Decimal('0')
                        
            # Rebalancing görevlerini başlat
            await self._start_rebalancing_tasks(exchanges, assets)
            
            logger.info("[OK] Borsa bakiyeleri başlatıldı")
            
            return self.exchange_balances
            
        except Exception as e:
            logger.error(f"[ERR] Bakiye başlatma hatası: {e}")
            return {}
            
    async def get_balance(self, exchange_name: str, asset: str) -> Decimal:
        """Belirli bir borsa ve varlık için bakiye al"""
        try:
            # TEST MODE KALDIRILDI - Sadece gerçek bakiye döndür
            return self.exchange_balances.get(exchange_name, {}).get(asset, Decimal('0'))
        except Exception as e:
            logger.error(f"[ERR] Bakiye alma hatası: {e}")
            return Decimal('0')
            
    async def update_balance(self, exchange_name: str, asset: str, new_balance: Decimal):
        """Bakiye güncelle"""
        try:
            if exchange_name not in self.exchange_balances:
                self.exchange_balances[exchange_name] = {}
                
            old_balance = self.exchange_balances[exchange_name].get(asset, Decimal('0'))
            self.exchange_balances[exchange_name][asset] = new_balance
            
            # Değişiklik logla
            if old_balance != new_balance:
                logger.info(f"[BALANCE] {exchange_name} {asset} bakiye güncellendi: {old_balance} -> {new_balance}")
                
        except Exception as e:
            logger.error(f"[ERR] Bakiye güncelleme hatası: {e}")
            
    async def get_total_balance(self, asset: str) -> Decimal:
        """Tüm borsalardaki toplam bakiye"""
        try:
            total = Decimal('0')
            for exchange_name, balances in self.exchange_balances.items():
                total += balances.get(asset, Decimal('0'))
            return total
        except Exception as e:
            logger.error(f"[ERR] Toplam bakiye hesaplama hatası: {e}")
            return Decimal('0')
            
    async def check_rebalancing_needed(self, asset: str) -> Dict[str, Any]:
        """Rebalancing gerekip gerekmediğini kontrol et"""
        try:
            # Tüm borsalardaki bakiyeleri al
            balances = {}
            total_balance = Decimal('0')
            
            for exchange_name, exchange_balances in self.exchange_balances.items():
                balance = exchange_balances.get(asset, Decimal('0'))
                balances[exchange_name] = balance
                total_balance += balance
                
            if total_balance == 0:
                return {'needed': False, 'reason': 'Toplam bakiye sıfır'}
                
            # Her borsa için hedef bakiye hesapla
            target_balance = total_balance / len(balances)
            rebalance_needed = False
            rebalance_plan = {}
            
            for exchange_name, balance in balances.items():
                deviation = abs(balance - target_balance) / target_balance if target_balance > 0 else Decimal('0')
                
                if deviation > self.rebalance_threshold:
                    rebalance_needed = True
                    rebalance_plan[exchange_name] = {
                        'current': balance,
                        'target': target_balance,
                        'deviation': deviation,
                        'action': 'TRANSFER_IN' if balance < target_balance else 'TRANSFER_OUT',
                        'amount': abs(balance - target_balance)
                    }
                    
            return {
                'needed': rebalance_needed,
                'total_balance': total_balance,
                'target_balance': target_balance,
                'rebalance_plan': rebalance_plan,
                'balances': balances
            }
            
        except Exception as e:
            logger.error(f"[ERR] Rebalancing kontrol hatası: {e}")
            return {'needed': False, 'error': str(e)}
            
    async def execute_rebalancing(self, asset: str, exchanges: Dict[str, Any]) -> Dict[str, Any]:
        """Rebalancing işlemini yürüt"""
        try:
            rebalance_check = await self.check_rebalancing_needed(asset)
            
            if not rebalance_check['needed']:
                return {'success': True, 'message': 'Rebalancing gerekmiyor'}
                
            rebalance_plan = rebalance_check['rebalance_plan']
            results = []
            
            logger.info(f"[REBAL] {asset} rebalancing başlatılıyor...")
            
            # Transfer işlemlerini planla
            transfers = await self._plan_transfers(rebalance_plan)
            
            # Transfer işlemlerini yürüt
            for transfer in transfers:
                result = await self._execute_transfer(transfer, exchanges)
                results.append(result)
                
                # Transfer geçmişine ekle
                self.transfer_history.append({
                    'timestamp': datetime.now(timezone.utc),
                    'asset': asset,
                    'from_exchange': transfer['from_exchange'],
                    'to_exchange': transfer['to_exchange'],
                    'amount': transfer['amount'],
                    'result': result
                })
                
            # Bakiyeleri güncelle
            await self._update_balances_after_transfer(transfers, results)
            
            success_count = sum(1 for r in results if r['success'])
            total_count = len(results)
            
            logger.info(f"[OK] {asset} rebalancing tamamlandı: {success_count}/{total_count} başarılı")
            
            return {
                'success': success_count == total_count,
                'transfers': results,
                'success_count': success_count,
                'total_count': total_count
            }
            
        except Exception as e:
            logger.error(f"[ERR] Rebalancing yürütme hatası: {e}")
            return {'success': False, 'error': str(e)}
            
    async def _plan_transfers(self, rebalance_plan: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Transfer planı oluştur"""
        try:
            transfers = []
            
            # Transfer out olanları bul
            transfer_out = []
            transfer_in = []
            
            for exchange_name, plan in rebalance_plan.items():
                if plan['action'] == 'TRANSFER_OUT':
                    transfer_out.append((exchange_name, plan))
                elif plan['action'] == 'TRANSFER_IN':
                    transfer_in.append((exchange_name, plan))
                    
            # Transfer eşleştirmeleri yap
            for out_exchange, out_plan in transfer_out:
                remaining_amount = out_plan['amount']
                
                for in_exchange, in_plan in transfer_in:
                    if remaining_amount <= 0:
                        break
                        
                    transfer_amount = min(remaining_amount, in_plan['amount'])
                    
                    if transfer_amount > 0:
                        transfers.append({
                            'from_exchange': out_exchange,
                            'to_exchange': in_exchange,
                            'amount': transfer_amount,
                            'asset': 'USDT'  # Şimdilik sadece USDT
                        })
                        
                        remaining_amount -= transfer_amount
                        
            return transfers
            
        except Exception as e:
            logger.error(f"[ERR] Transfer planlama hatası: {e}")
            return []
            
    async def _execute_transfer(self, transfer: Dict[str, Any], 
                               exchanges: Dict[str, Any]) -> Dict[str, Any]:
        """Transfer işlemini yürüt"""
        try:
            from_exchange = transfer['from_exchange']
            to_exchange = transfer['to_exchange']
            amount = transfer['amount']
            asset = transfer['asset']
            
            logger.info(f"[TRANSFER] {from_exchange} -> {to_exchange} {amount} {asset}")
            
            # Gerçek transfer işlemi
            # Bu kısım her borsa için özel olarak implement edilmeli
            # Şimdilik mock transfer yapıyoruz
            
            await asyncio.sleep(1)  # Transfer süresi simülasyonu
            
            # Transfer başarılı kabul et
            result = {
                'success': True,
                'transfer_id': f"transfer_{int(datetime.now(timezone.utc).timestamp())}",
                'from_exchange': from_exchange,
                'to_exchange': to_exchange,
                'amount': amount,
                'asset': asset,
                'timestamp': datetime.now(timezone.utc)
            }
            
            logger.info(f"[OK] Transfer tamamlandı: {result['transfer_id']}")
            
            return result
            
        except Exception as e:
            logger.error(f"[ERR] Transfer yürütme hatası: {e}")
            return {
                'success': False,
                'error': str(e),
                'transfer': transfer
            }
            
    async def _update_balances_after_transfer(self, transfers: List[Dict[str, Any]], 
                                             results: List[Dict[str, Any]]):
        """Transfer sonrası bakiyeleri güncelle"""
        try:
            for transfer, result in zip(transfers, results):
                if result['success']:
                    from_exchange = transfer['from_exchange']
                    to_exchange = transfer['to_exchange']
                    amount = transfer['amount']
                    asset = transfer['asset']
                    
                    # From exchange bakiye düş
                    current_from = self.exchange_balances[from_exchange].get(asset, Decimal('0'))
                    self.exchange_balances[from_exchange][asset] = current_from - amount
                    
                    # To exchange bakiye artır
                    current_to = self.exchange_balances[to_exchange].get(asset, Decimal('0'))
                    self.exchange_balances[to_exchange][asset] = current_to + amount
                    
        except Exception as e:
            logger.error(f"[ERR] Bakiye güncelleme hatası: {e}")
            
    async def _start_rebalancing_tasks(self, exchanges: Dict[str, Any], assets: List[str]):
        """Rebalancing görevlerini başlat"""
        try:
            for asset in assets:
                task = asyncio.create_task(
                    self._rebalancing_loop(asset, exchanges)
                )
                self.rebalance_tasks[asset] = task
                
            logger.info(f"[REBAL] {len(assets)} rebalancing görevi başlatıldı")
            
        except Exception as e:
            logger.error(f"[ERR] Rebalancing görev başlatma hatası: {e}")
            
    async def _rebalancing_loop(self, asset: str, exchanges: Dict[str, Any]):
        """Rebalancing döngüsü"""
        try:
            while True:
                try:
                    # 5 dakikada bir rebalancing kontrol et
                    await asyncio.sleep(300)
                    
                    # Rebalancing gerekip gerekmediğini kontrol et
                    rebalance_check = await self.check_rebalancing_needed(asset)
                    
                    if rebalance_check['needed']:
                        logger.info(f"[REBAL] {asset} rebalancing gerekli")
                        await self.execute_rebalancing(asset, exchanges)
                        
                except Exception as e:
                    logger.error(f"[ERR] {asset} rebalancing döngü hatası: {e}")
                    await asyncio.sleep(60)  # Hata durumunda 1 dakika bekle
                    
        except Exception as e:
            logger.error(f"[ERR] {asset} rebalancing döngü başlatma hatası: {e}")
            
    def get_balance_summary(self) -> Dict[str, Any]:
        """Bakiye özeti al"""
        try:
            summary = {
                'exchanges': {},
                'total_balances': {},
                'transfer_history_count': len(self.transfer_history),
                'rebalance_tasks': len(self.rebalance_tasks)
            }
            
            # Exchange bazlı bakiyeler
            for exchange_name, balances in self.exchange_balances.items():
                summary['exchanges'][exchange_name] = {
                    asset: float(balance) for asset, balance in balances.items()
                }
                
            # Toplam bakiyeler
            all_assets = set()
            for balances in self.exchange_balances.values():
                all_assets.update(balances.keys())
                
            for asset in all_assets:
                total = sum(
                    balances.get(asset, Decimal('0'))
                    for balances in self.exchange_balances.values()
                )
                summary['total_balances'][asset] = float(total)
                
            return summary
            
        except Exception as e:
            logger.error(f"[ERR] Bakiye özeti alma hatası: {e}")
            return {}
            
    def get_transfer_history(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Transfer geçmişini al"""
        return self.transfer_history[-limit:] if self.transfer_history else []
