"""
Transfer Manager - Cross-Exchange Transfer Yönetimi Modülü

Bu modül borsalar arası coin transferlerini yönetir.
Transfer başlatır, deposit'i izler ve tamamlanmayı doğrular.

Kullanım:
    manager = TransferManager(config, connectors, network_optimizer)
    result = await manager.withdraw_and_monitor(
        from_exchange='binance',
        to_exchange='kucoin',
        coin='USDT',
        amount=100.0,
        network='TRC20'
    )
"""

import asyncio
import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

class TransferManager:
    """
    Transfer yönetim sınıfı
    
    Borsalar arası coin transferlerini başlatır, izler ve doğrular.
    Deposit onayını bekler ve transfer loglarını tutar (ML eğitimi için).
    """
    
    def __init__(self, config, connectors, network_optimizer=None):
        """
        Transfer manager'ı başlat
        
        Args:
            config: Konfigürasyon dictionary'si
            connectors: Borsa connector'larının dictionary'si
            network_optimizer: NetworkOptimizer instance (opsiyonel)
                             En iyi network'ü seçmek için kullanılır
        
        Özellikler:
            - transfer_logs: Transfer geçmişi (ML eğitimi için saklanır)
        """
        self.config = config
        self.connectors = connectors
        self.network_optimizer = network_optimizer
        # Transfer logları - ML eğitimi için geçmiş transfer verileri
        self.transfer_logs = []
        
    async def withdraw_and_monitor(
        self,
        from_exchange: str,
        to_exchange: str,
        coin: str,
        amount: float,
        network: str = None,
        max_wait_time: int = 600
    ) -> Dict[str, Any]:
        """
        Withdrawal başlat ve deposit onaylanana kadar izle
        
        Bu fonksiyon arbitraj işlemleri için kritiktir:
        1. Bir borsadan coin çeker (withdraw)
        2. Diğer borsaya yatırır (deposit address'e gönderir)
        3. Deposit onaylanana kadar bekler ve izler
        
        İşlem Adımları:
        1. Hedef borsadan deposit adresini al
        2. Kaynak borsadan withdrawal başlat
        3. Deposit history'yi periyodik kontrol et
        4. Onaylanana kadar bekle (max_wait_time kadar)
        
        Args:
            from_exchange: Kaynak borsa (coin çekilecek borsa)
            to_exchange: Hedef borsa (coin yatırılacak borsa)
            coin: Coin sembolü (örn: 'USDT', 'BTC')
            amount: Transfer miktarı
            network: Blockchain network (None ise otomatik seçilir)
                    Örnek: 'TRC20', 'ERC20', 'BEP20'
            max_wait_time: Maksimum bekleme süresi (saniye, default: 600 = 10 dakika)
        
        Returns:
            Dict[str, Any]: Transfer sonucu
                {
                    'success': True,                    # Başarılı mı?
                    'txid': '0x1234...',               # Blockchain transaction ID
                    'network': 'TRC20',                # Kullanılan network
                    'amount': 100.0,                   # Transfer miktarı
                    'fee': 1.0,                        # Transfer ücreti (USDT)
                    'start_time': '2024-01-01T12:00:00',
                    'end_time': '2024-01-01T12:02:30',
                    'duration_sec': 150.0,             # Toplam süre (saniye)
                    'status': 'completed',             # 'completed' | 'timeout' | 'error'
                    'from_exchange': 'binance',
                    'to_exchange': 'kucoin',
                    'coin': 'USDT'
                }
        
        Örnek:
            # Binance'den KuCoin'e 100 USDT transfer et
            result = await manager.withdraw_and_monitor(
                'binance', 'kucoin', 'USDT', 100.0, 'TRC20'
            )
            
            if result['success']:
                print(f"Transfer başarılı: {result['duration_sec']:.1f} saniye")
            else:
                print(f"Transfer başarısız: {result['status']}")
        
        Not:
            - Network None ise, network_optimizer ile en iyi network seçilir
            - Timeout süresince deposit onaylanmazsa success=False döner
        """
        start_time = datetime.now()
        
        try:
            # Get connectors
            from_connector = self.connectors.get(from_exchange)
            to_connector = self.connectors.get(to_exchange)
            
            if not from_connector or not to_connector:
                return {
                    'success': False,
                    'status': 'error',
                    'error': 'Connector not found'
                }
            
            # Select network if not specified
            if not network and self.network_optimizer:
                network_info = await self._select_best_network(coin, from_exchange, to_exchange, amount)
                network = network_info.get('network')
                logger.info(f"[TransferManager] Auto-selected network: {network}")
            elif not network:
                network = self.config.get('transfer', {}).get('network', 'TRC20')
                logger.info(f"[TransferManager] Using default network: {network}")
            
            # Get deposit address
            deposit_address = await to_connector.get_deposit_address(coin, network)
            if not deposit_address:
                return {
                    'success': False,
                    'status': 'error',
                    'error': 'Could not get deposit address'
                }
            
            logger.info(f"[TransferManager] Initiating withdrawal: {amount} {coin} from {from_exchange} to {to_exchange} via {network}")
            
            # Initiate withdrawal
            withdrawal_result = await from_connector.withdraw(
                coin=coin,
                amount=amount,
                address=deposit_address,
                network=network
            )
            
            if not withdrawal_result or not withdrawal_result.get('success'):
                return {
                    'success': False,
                    'status': 'error',
                    'error': 'Withdrawal failed',
                    'details': withdrawal_result
                }
            
            txid = withdrawal_result.get('txid')
            fee = withdrawal_result.get('fee', 0)
            
            logger.info(f"[TransferManager] Withdrawal initiated: TXID={txid}, Fee={fee}")
            
            # Monitor deposit
            deposit_confirmed = await self._monitor_deposit(
                to_connector, coin, txid, amount, max_wait_time
            )
            
            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds()
            
            result = {
                'success': deposit_confirmed,
                'txid': txid,
                'network': network,
                'amount': amount,
                'fee': fee,
                'start_time': start_time.isoformat(),
                'end_time': end_time.isoformat(),
                'duration_sec': duration,
                'status': 'completed' if deposit_confirmed else 'timeout',
                'from_exchange': from_exchange,
                'to_exchange': to_exchange,
                'coin': coin
            }
            
            # Log for ML training
            self._log_transfer(result)
            
            return result
            
        except Exception as e:
            logger.error(f"[TransferManager] Transfer error: {e}")
            return {
                'success': False,
                'status': 'error',
                'error': str(e),
                'start_time': start_time.isoformat()
            }
    
    async def _monitor_deposit(
        self,
        connector,
        coin: str,
        txid: str,
        expected_amount: float,
        max_wait_time: int
    ) -> bool:
        """
        Deposit onayını izle - Transfer tamamlanana kadar bekle
        
        Bu fonksiyon hedef borsada deposit'in onaylanmasını bekler.
        Deposit history'yi periyodik olarak kontrol eder.
        
        Args:
            connector: Hedef borsa connector'ı
            coin: Coin sembolü
            txid: Blockchain transaction ID
            expected_amount: Beklenen miktar
            max_wait_time: Maksimum bekleme süresi (saniye)
        
        Returns:
            bool: Deposit onaylandı mı?
        """
        start = datetime.now()
        check_interval = 5  # Her 5 saniyede bir kontrol et
        
        # Timeout'a kadar döngüde kal
        while (datetime.now() - start).total_seconds() < max_wait_time:
            try:
                # Deposit geçmişini kontrol et
                deposits = await connector.get_deposit_history(coin, limit=10)
                
                # Transaction ID ile eşleşen deposit'i bul
                for deposit in deposits:
                    if deposit.get('txid') == txid or deposit.get('tx_id') == txid:
                        status = deposit.get('status', '').lower()
                        amount = float(deposit.get('amount', 0))
                        
                        # Deposit onaylandı ve miktar yeterli mi?
                        # %99 tolerans (network ücreti nedeniyle küçük fark olabilir)
                        if status in ['success', 'completed', 'confirmed'] and amount >= expected_amount * 0.99:
                            logger.info(f"[TransferManager] Deposit CONFIRMED: {amount} {coin}")
                            return True
                
                # Henüz onaylanmadı, bekle ve tekrar kontrol et
                logger.debug(f"[TransferManager] Waiting for deposit confirmation (TXID: {txid})")
                await asyncio.sleep(check_interval)
                
            except Exception as e:
                logger.error(f"[TransferManager] Error monitoring deposit: {e}")
                await asyncio.sleep(check_interval)
        
        # Timeout - deposit onaylanmadı
        logger.warning(f"[TransferManager] Deposit monitoring TIMEOUT (TXID: {txid})")
        return False
    
    async def _select_best_network(
        self,
        coin: str,
        from_exchange: str,
        to_exchange: str,
        amount: float
    ) -> Dict[str, Any]:
        """
        En iyi network'ü seç (network_optimizer kullanarak)
        
        Args:
            coin: Coin sembolü
            from_exchange: Kaynak borsa
            to_exchange: Hedef borsa
            amount: Transfer miktarı
        
        Returns:
            Dict: Seçilen network bilgisi
        """
        try:
            # Borsadan mevcut network'leri al
            from_connector = self.connectors.get(from_exchange)
            networks_info = await from_connector.get_withdraw_networks(coin)
            
            # Network yoksa varsayılan TRC20
            if not networks_info or len(networks_info) == 0:
                return {'network': 'TRC20'}  # Default fallback
            
            # Optimizer ile en iyi network'ü seç
            best = self.network_optimizer.get_best_network(
                coin, networks_info, amount, from_exchange, to_exchange
            )
            
            return best
            
        except Exception as e:
            logger.error(f"[TransferManager] Network selection error: {e}")
            return {'network': 'TRC20'}  # Default fallback
    
    def _log_transfer(self, transfer_data: Dict[str, Any]):
        """
        Transfer verilerini logla (ML eğitimi için)
        
        Bu fonksiyon transfer geçmişini kaydeder.
        Kaydedilen veriler ML modeli eğitmek için kullanılabilir.
        """
        # ML eğitimi için uygun formata dönüştür
        log_entry = {
            'timestamp': transfer_data.get('start_time'),
            'coin': transfer_data.get('coin'),
            'from_exchange': transfer_data.get('from_exchange'),
            'to_exchange': transfer_data.get('to_exchange'),
            'network': transfer_data.get('network'),
            'amount': transfer_data.get('amount'),
            'fee_usdt': transfer_data.get('fee', 0),
            'start_ts': int(datetime.fromisoformat(transfer_data.get('start_time')).timestamp() * 1000),
            'end_ts': int(datetime.fromisoformat(transfer_data.get('end_time', transfer_data.get('start_time'))).timestamp() * 1000),
            'success': 1 if transfer_data.get('success') else 0,
            'confirmations_required': 1,  # TODO: Get from network info
            'note': transfer_data.get('status', '')
        }
        
        self.transfer_logs.append(log_entry)
        logger.debug(f"[TransferManager] Transfer logged for ML training")
    
    def get_transfer_logs(self) -> list:
        """
        Transfer loglarını al (ML eğitimi için)
        
        Returns:
            list: Transfer geçmişi listesi
        """
        return self.transfer_logs
    
    async def estimate_transfer_time(
        self,
        coin: str,
        network: str,
        from_exchange: str,
        to_exchange: str
    ) -> float:
        """
        Transfer süresini tahmin et
        
        Args:
            coin: Coin sembolü
            network: Blockchain network
            from_exchange: Kaynak borsa
            to_exchange: Hedef borsa
        
        Returns:
            float: Tahmini transfer süresi (saniye)
        """
        # Varsayılan transfer süreleri (network bazlı)
        default_times = {
            'TRC20': 30,    # Tron - Hızlı
            'BEP20': 20,    # Binance Smart Chain - Çok hızlı
            'ERC20': 180,   # Ethereum - Yavaş
            'SOL': 15,      # Solana - Çok hızlı
            'BSC': 20       # BEP20 ile aynı
        }
        
        return default_times.get(network, 60)  # Bilinmeyen network için 60 saniye

