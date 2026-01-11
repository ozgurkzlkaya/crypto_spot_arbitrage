"""
Emergency Stop System - Acil Durdurma Sistemi Modülü

Bu modül kritik hatalar durumunda bot'u acil durdurur.
Risk yönetimi ve güvenlik için kritik öneme sahiptir.

Kullanım:
    emergency = EmergencyStop(config, notifier)
    emergency.trigger("Critical error: API key invalid")
    if not emergency.check():
        print("Bot durduruldu!")
"""

import logging
import asyncio
from typing import Dict, Any, Optional
from datetime import datetime

logger = logging.getLogger(__name__)

class EmergencyStop:
    """
    Acil durdurma sınıfı
    
    Kritik hatalar durumunda bot'u durdurur ve bildirim gönderir.
    Manuel reset gerektirir (güvenlik için).
    """
    
    def __init__(self, config, notifier=None):
        """
        Emergency stop sistemini başlat
        
        Args:
            config: Konfigürasyon dictionary'si
            notifier: Bildirim göndermek için notifier instance'ı (opsiyonel)
        
        Özellikler:
            - is_active: Acil durdurma aktif mi?
            - stop_reason: Durdurma nedeni
            - stop_time: Durdurulma zamanı
            - emergency_callbacks: Acil durum callback'leri
        """
        self.config = config
        self.notifier = notifier
        self.is_active = False           # Acil durdurma aktif mi?
        self.stop_reason = None          # Durdurma nedeni
        self.stop_time = None            # Durdurulma zamanı
        self.emergency_callbacks = []    # Acil durum callback'leri (temizlik için)
        
    def trigger(self, reason: str, details: Dict[str, Any] = None):
        """
        Acil durdurma tetikle
        
        Bu fonksiyon çağrıldığında bot durdurulur ve tüm işlemler durur.
        Manuel reset gerektirir (güvenlik için).
        
        Args:
            reason: Durdurma nedeni (örn: "API key invalid", "Balance too low")
            details: Ek detaylar dictionary'si
        
        Örnek:
            emergency.trigger(
                "Critical error: API authentication failed",
                {'exchange': 'binance', 'error_code': 401}
            )
        """
        # Zaten aktifse sadece log'la
        if self.is_active:
            logger.warning(f"[Emergency] Already active, adding reason: {reason}")
            return
        
        # Acil durdurmayı aktif et
        self.is_active = True
        self.stop_reason = reason
        self.stop_time = datetime.now()
        
        logger.critical(f"[Emergency] EMERGENCY STOP TRIGGERED: {reason}")
        
        # Detayları log'la
        if details:
            logger.critical(f"[Emergency] Details: {details}")
        
        # Bildirim gönder (eğer notifier varsa)
        if self.notifier:
            asyncio.create_task(self._send_alert(reason, details))
        
        # Callback'leri çalıştır (temizlik işlemleri için)
        asyncio.create_task(self._execute_callbacks(reason, details))
    
    async def _send_alert(self, reason: str, details: Dict[str, Any] = None):
        """
        Acil durum bildirimi gönder
        
        Kullanıcıya (e-posta, Telegram, vb.) acil durum bildirimi gönderir.
        """
        try:
            message = f"🚨 EMERGENCY STOP 🚨\n\n"
            message += f"Reason: {reason}\n"
            message += f"Time: {self.stop_time.isoformat()}\n"
            
            if details:
                message += f"\nDetails:\n"
                for key, value in details.items():
                    message += f"  {key}: {value}\n"
            
            message += f"\n⚠️ Manual restart required"
            
            await self.notifier.send(message, level="critical")
            
        except Exception as e:
            logger.error(f"[Emergency] Error sending alert: {e}")
    
    async def _execute_callbacks(self, reason: str, details: Dict[str, Any] = None):
        """
        Acil durum callback'lerini çalıştır
        
        Kayıtlı callback fonksiyonları çalıştırılır (açık pozisyonları kapat, vb.)
        """
        for callback in self.emergency_callbacks:
            try:
                # Async veya sync callback'i kontrol et
                if asyncio.iscoroutinefunction(callback):
                    await callback(reason, details)
                else:
                    callback(reason, details)
            except Exception as e:
                logger.error(f"[Emergency] Error in callback: {e}")
    
    def register_callback(self, callback):
        """
        Acil durum callback'i kaydet
        
        Acil durum tetiklendiğinde çağrılacak fonksiyonu kaydeder.
        Örnek: Açık pozisyonları kapat, veritabanını kaydet, vb.
        
        Args:
            callback: Fonksiyon (async veya sync olabilir)
        """
        self.emergency_callbacks.append(callback)
        logger.info(f"[Emergency] Callback registered: {callback.__name__}")
    
    def reset(self, manual: bool = True):
        """
        Acil durdurmayı sıfırla
        
        Güvenlik için manuel reset gerektirir (manuel=False kabul edilmez).
        
        Args:
            manual: Manuel reset mi? (True olmalı, güvenlik için)
        
        Returns:
            bool: Reset başarılı mı?
        """
        if not manual:
            logger.error("[Emergency] Reset requires manual=True for safety")
            return False
        
        logger.warning("[Emergency] Emergency stop RESET")
        self.is_active = False
        self.stop_reason = None
        self.stop_time = None
        return True
    
    def check(self) -> bool:
        """
        Acil durdurma aktif mi kontrol et
        
        Returns:
            bool: True = güvenli, devam edilebilir
                  False = durdurulmuş, işlem yapılmamalı
        """
        if self.is_active:
            logger.debug(f"[Emergency] Stop active: {self.stop_reason}")
            return False
        return True
    
    def get_status(self) -> Dict[str, Any]:
        """
        Acil durdurma durumunu al
        
        Returns:
            Dict: Durum bilgisi
                {
                    'active': True/False,
                    'reason': 'Durdurma nedeni',
                    'time': '2024-01-01T12:00:00'
                }
        """
        return {
            'active': self.is_active,
            'reason': self.stop_reason,
            'time': self.stop_time.isoformat() if self.stop_time else None
        }


class HedgeManager:
    """
    Hedge (Koruma) Yönetimi Sınıfı
    
    İşlemler ters gittiğinde zararı sınırlamak için hedge pozisyonları oluşturur.
    Örnek: Bir arbitraj işleminde bir taraf başarısız olursa, diğer tarafta zararı sınırlamak için.
    """
    
    def __init__(self, config, connectors, notifier=None):
        """
        Hedge manager'ı başlat
        
        Args:
            config: Konfigürasyon dictionary'si
            connectors: Borsa connector'larının dictionary'si
            notifier: Bildirim göndermek için notifier instance'ı (opsiyonel)
        
        Özellikler:
            - open_hedges: Açık hedge pozisyonları listesi
        """
        self.config = config
        self.connectors = connectors
        self.notifier = notifier
        self.open_hedges = []  # Açık hedge pozisyonları
        
    async def create_hedge(
        self,
        exchange: str,
        coin: str,
        amount: float,
        original_price: float,
        reason: str
    ) -> Dict[str, Any]:
        """
        Hedge pozisyonu oluştur - Zararı sınırla
        
        İşlemler ters gittiğinde (örneğin bir arbitraj işleminde bir taraf başarısız oldu),
        pozisyonu hemen satarak zararı sınırlar.
        
        Args:
            exchange: Hedge yapılacak borsa
            coin: Coin sembolü
            amount: Hedge edilecek miktar
            original_price: Orijinal giriş fiyatı
            reason: Hedge nedeni (örn: "Arbitrage buy failed")
        
        Returns:
            Dict: Hedge pozisyonu detayları veya None
        """
        try:
            logger.warning(f"[Hedge] Creating hedge: {amount} {coin} on {exchange}")
            logger.warning(f"[Hedge] Reason: {reason}")
            
            connector = self.connectors.get(exchange)
            if not connector:
                logger.error(f"[Hedge] No connector for {exchange}")
                return None
            
            # Spot trading için: Pozisyonu hemen market fiyatından sat
            # (Futures trading'de karşıt pozisyon açılır)
            
            # Market satış emri ver
            order = await connector.place_order(
                symbol=coin,
                side='sell',
                order_type='market',
                amount=amount
            )
            
            if order and order.get('success'):
                hedge = {
                    'exchange': exchange,
                    'coin': coin,
                    'amount': amount,
                    'original_price': original_price,
                    'hedge_price': order.get('avg_price', 0),  # Hedge satış fiyatı
                    'order_id': order.get('order_id'),
                    'timestamp': datetime.now().isoformat(),
                    'reason': reason,
                    'status': 'active'
                }
                
                self.open_hedges.append(hedge)
                
                # Zararı hesapla
                loss = (original_price - hedge['hedge_price']) * amount
                
                logger.info(f"[Hedge] Hedge created: Loss limited to ${loss:.2f}")
                
                # Bildirim gönder
                if self.notifier:
                    await self.notifier.send(
                        f"⚠️ HEDGE CREATED\n\n"
                        f"Coin: {coin}\n"
                        f"Amount: {amount}\n"
                        f"Entry: ${original_price:.4f}\n"
                        f"Exit: ${hedge['hedge_price']:.4f}\n"
                        f"Loss: ${loss:.2f}\n"
                        f"Reason: {reason}",
                        level="warning"
                    )
                
                return hedge
            else:
                logger.error(f"[Hedge] Failed to create hedge: {order}")
                return None
                
        except Exception as e:
            logger.error(f"[Hedge] Error creating hedge: {e}")
            return None
    
    def get_open_hedges(self) -> list:
        """
        Açık hedge pozisyonlarını al
        
        Returns:
            list: Aktif hedge pozisyonları listesi
        """
        return [h for h in self.open_hedges if h.get('status') == 'active']
    
    def close_hedge(self, hedge_id: int):
        """
        Hedge pozisyonunu kapat (pasif yap)
        
        Args:
            hedge_id: Hedge pozisyonu ID'si (liste indexi)
        """
        if 0 <= hedge_id < len(self.open_hedges):
            self.open_hedges[hedge_id]['status'] = 'closed'
            self.open_hedges[hedge_id]['close_time'] = datetime.now().isoformat()

