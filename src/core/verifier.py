"""
Verifier Module - Emir Doğrulama Modülü

Bu modül gönderilen emirlerin durumunu kontrol eder ve
dolu olup olmadığını doğrular. Arbitraj işlemlerinde kritik öneme sahiptir.

Kullanım:
    verifier = OrderVerifier(config, connectors)
    result = await verifier.verify_order('binance', order_id, required_amount=0.5)
    if result['success']:
        print("Emir başarıyla dolduruldu")
"""

import asyncio
import logging
from typing import Dict, Any, Optional
from datetime import datetime

logger = logging.getLogger(__name__)

class OrderVerifier:
    """
    Emir doğrulama sınıfı
    
    Gönderilen emirlerin durumunu kontrol eder, dolu olup olmadığını
    doğrular ve fill oranlarını takip eder.
    """
    
    def __init__(self, config, connectors):
        """
        Order verifier'ı başlat
        
        Args:
            config: Konfigürasyon dictionary'si
            connectors: Borsa connector'larının dictionary'si
        
        Özellikler:
            - order_verify_timeout: Emir doğrulama timeout süresi (saniye)
            - fill_threshold: Minimum fill oranı (örn: 0.95 = %95)
        """
        self.config = config
        self.connectors = connectors
        
        # Emir doğrulama timeout'u (default: 30 saniye)
        # Bu süre içinde emir dolu olmazsa timeout
        self.order_verify_timeout = config.get('execution', {}).get('order_verify_timeout', 30)
        
        # Minimum fill oranı (default: 0.95 = %95)
        # Emrin en az %95'i dolmuşsa başarılı sayılır
        self.fill_threshold = config.get('cross_exchange', {}).get('execution', {}).get('fill_threshold', 0.95)
        
    async def verify_order(
        self,
        exchange: str,
        order_id: str,
        required_amount: float = None,
        timeout: int = None,
        retry_interval: float = 0.5
    ) -> Dict[str, Any]:
        """
        Emir durumunu doğrula - Emrin dolu olup olmadığını kontrol et
        
        Bu fonksiyon periyodik olarak emir durumunu kontrol eder.
        Emir dolu olana kadar veya timeout olana kadar bekler.
        
        İşlem Adımları:
        1. Borsadan emir durumunu sorgula
        2. Duruma göre:
           - 'filled' veya 'closed': Başarılı
           - 'canceled': İptal edilmiş
           - 'partial': Kısmen dolu (fill_threshold kontrolü)
        3. required_amount verilmişse, yeterli miktar dolmuş mu kontrol et
        
        Args:
            exchange: Borsa adı (örn: 'binance')
            order_id: Doğrulanacak emir ID'si
            required_amount: Minimum gerekli dolu miktar
                           None ise %100 dolu olması gerekir
                           Örnek: 0.5 BTC (0.5 BTC'den fazla dolu olmalı)
            timeout: Maksimum bekleme süresi (saniye, None ise varsayılan kullanılır)
            retry_interval: Durum kontrolü arası bekleme süresi (saniye, default: 0.5)
        
        Returns:
            Dict[str, Any]: Doğrulama sonucu
                {
                    'status': 'filled',            # 'filled' | 'partial' | 'canceled' | 'timeout' | 'error'
                    'filled_amount': 0.5,          # Dolu miktar
                    'avg_fill_price': 43000.0,     # Ortalama doldurma fiyatı
                    'order_id': '12345',           # Emir ID'si
                    'timestamp': '2024-01-01T12:00:00',
                    'success': True                 # Başarılı mı?
                }
        
        Örnek:
            # 0.5 BTC emri gönderildi, doğrula
            result = await verifier.verify_order(
                'binance', 
                order_id='12345',
                required_amount=0.5
            )
            
            if result['success']:
                print(f"Emir dolu: {result['filled_amount']} @ {result['avg_fill_price']}")
            else:
                print(f"Emir başarısız: {result['status']}")
        
        Not:
            - Emir timeout olursa success=False döner
            - Partial fill durumunda fill_threshold kontrolü yapılır
        """
        # Timeout belirlenmemişse varsayılan değeri kullan
        if timeout is None:
            timeout = self.order_verify_timeout
            
        # Borsa connector'ını al
        connector = self.connectors.get(exchange)
        if not connector:
            logger.error(f"[Verifier] No connector for exchange: {exchange}")
            return {
                'status': 'error',
                'success': False,
                'error': f'No connector for {exchange}'
            }
        
        # Zaman takibi
        start_time = datetime.now()
        elapsed = 0
        
        # Timeout'a kadar döngüde kal
        while elapsed < timeout:
            try:
                # Borsadan emir durumunu sorgula
                order_info = await connector.get_order_status(order_id)
                
                # Emir bilgisi yoksa bekle ve tekrar dene
                if not order_info:
                    logger.warning(f"[Verifier] No order info for {order_id} on {exchange}")
                    await asyncio.sleep(retry_interval)
                    elapsed = (datetime.now() - start_time).total_seconds()
                    continue
                
                # Emir bilgilerini al
                status = order_info.get('status', '').lower()      # Emir durumu
                filled_amount = float(order_info.get('filled', 0))  # Dolu miktar
                avg_price = float(order_info.get('average', 0))     # Ortalama fiyat
                
                # Durum kontrolü: Emir tamamen dolu mu?
                if status == 'filled' or status == 'closed':
                    logger.info(f"[Verifier] Order {order_id} FILLED on {exchange}: "
                               f"{filled_amount} @ {avg_price}")
                    return {
                        'status': 'filled',
                        'filled_amount': filled_amount,
                        'avg_fill_price': avg_price,
                        'order_id': order_id,
                        'timestamp': datetime.now().isoformat(),
                        'success': True
                    }
                
                # Durum kontrolü: Emir iptal edilmiş mi?
                if status == 'canceled' or status == 'cancelled':
                    logger.warning(f"[Verifier] Order {order_id} CANCELED on {exchange}")
                    return {
                        'status': 'canceled',
                        'filled_amount': filled_amount,
                        'avg_fill_price': avg_price,
                        'order_id': order_id,
                        'timestamp': datetime.now().isoformat(),
                        'success': False
                    }
                
                # Kısmi doldurma kontrolü
                # Eğer required_amount belirtilmişse ve yeterli miktar dolmuşsa
                if required_amount and filled_amount >= required_amount:
                    fill_ratio = filled_amount / required_amount if required_amount > 0 else 0
                    # Fill oranı threshold'u geçiyorsa başarılı say
                    if fill_ratio >= self.fill_threshold:
                        logger.info(f"[Verifier] Order {order_id} SUFFICIENTLY FILLED on {exchange}: "
                                   f"{filled_amount}/{required_amount} ({fill_ratio:.1%})")
                        return {
                            'status': 'filled',
                            'filled_amount': filled_amount,
                            'avg_fill_price': avg_price,
                            'order_id': order_id,
                            'timestamp': datetime.now().isoformat(),
                            'success': True
                        }
                
                # Emir henüz dolu değil, beklemeye devam et
                logger.debug(f"[Verifier] Order {order_id} status: {status}, "
                           f"filled: {filled_amount}, waiting...")
                
            except Exception as e:
                logger.error(f"[Verifier] Error checking order {order_id} on {exchange}: {e}")
            
            # Bekle ve tekrar kontrol et
            await asyncio.sleep(retry_interval)
            elapsed = (datetime.now() - start_time).total_seconds()
        
        # Timeout'a ulaşıldı - emir dolu olmadı
        logger.warning(f"[Verifier] Verification TIMEOUT for order {order_id} on {exchange}")
        return {
            'status': 'timeout',
            'order_id': order_id,
            'timestamp': datetime.now().isoformat(),
            'success': False,
            'error': 'Verification timeout'
        }
    
    async def verify_dual_orders(
        self,
        buy_exchange: str,
        buy_order_id: str,
        sell_exchange: str,
        sell_order_id: str,
        amount: float,
        timeout: int = None
    ) -> Dict[str, Any]:
        """
        İki emri paralel olarak doğrula (cross-exchange arbitraj için)
        
        Cross-exchange arbitraj işlemlerinde hem alış hem satış emri
        aynı anda gönderilir. Bu fonksiyon her ikisini de paralel olarak
        doğrular ve her ikisinin de dolu olup olmadığını kontrol eder.
        
        Args:
            buy_exchange: Alış yapılan borsa
            buy_order_id: Alış emri ID'si
            sell_exchange: Satış yapılan borsa
            sell_order_id: Satış emri ID'si
            amount: Gerekli miktar
            timeout: Timeout süresi (saniye)
        
        Returns:
            Dict[str, Any]: Her iki emrin doğrulama sonucu
                {
                    'buy_result': {              # Alış emri sonucu
                        'status': 'filled',
                        'success': True,
                        ...
                    },
                    'sell_result': {             # Satış emri sonucu
                        'status': 'filled',
                        'success': True,
                        ...
                    },
                    'both_filled': True,         # Her ikisi de dolu mu?
                    'success': True              # Genel başarı durumu
                }
        
        Örnek:
            # Binance'de alış, KuCoin'de satış emri gönderildi
            result = await verifier.verify_dual_orders(
                'binance', buy_order_id='123',
                'kucoin', sell_order_id='456',
                amount=0.5
            )
            
            if result['success']:
                print("Her iki emir de başarılı!")
            else:
                print(f"Alış: {result['buy_result']['status']}")
                print(f"Satış: {result['sell_result']['status']}")
        
        Not:
            - Her iki emir paralel olarak doğrulanır (hız için)
            - Sadece her ikisi de başarılıysa success=True
        """
        # Her iki emri paralel olarak doğrula (asenkron)
        buy_task = self.verify_order(buy_exchange, buy_order_id, amount, timeout)
        sell_task = self.verify_order(sell_exchange, sell_order_id, amount, timeout)
        
        # Her ikisini birlikte bekle
        buy_result, sell_result = await asyncio.gather(buy_task, sell_task)
        
        # Her ikisi de başarılı mı kontrol et
        both_filled = buy_result.get('success', False) and sell_result.get('success', False)
        
        if both_filled:
            logger.info(f"[Verifier] DUAL ORDER SUCCESS: Buy on {buy_exchange}, Sell on {sell_exchange}")
        else:
            logger.warning(f"[Verifier] DUAL ORDER INCOMPLETE: "
                          f"Buy={buy_result.get('status')}, Sell={sell_result.get('status')}")
        
        return {
            'buy_result': buy_result,          # Alış emri sonucu
            'sell_result': sell_result,        # Satış emri sonucu
            'both_filled': both_filled,        # Her ikisi de dolu mu?
            'success': both_filled             # Genel başarı durumu
        }
    
    async def cancel_order(self, exchange: str, order_id: str) -> bool:
        """
        Bir emri iptal et
        
        Args:
            exchange: Borsa adı
            order_id: İptal edilecek emir ID'si
        
        Returns:
            bool: İptal başarılı mı?
        
        Örnek:
            success = await verifier.cancel_order('binance', '12345')
            if success:
                print("Emir iptal edildi")
        """
        try:
            connector = self.connectors.get(exchange)
            if not connector:
                return False
            
            # Borsa connector'ı üzerinden emri iptal et
            result = await connector.cancel_order(order_id)
            logger.info(f"[Verifier] Order {order_id} canceled on {exchange}")
            return True
            
        except Exception as e:
            logger.error(f"[Verifier] Error canceling order {order_id} on {exchange}: {e}")
            return False

