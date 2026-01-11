"""
Advanced Risk Management System
- Alert sistemi (Slack/Telegram)
- Risk limitleri ve stop-loss
- Position sizing
- Daily loss limits
- Drawdown protection
"""

import asyncio
import logging
import json
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
import aiohttp
import yaml

logger = logging.getLogger(__name__)

@dataclass
class RiskLimits:
    """Risk limit konfigürasyonu"""
    max_daily_loss_usdt: float = 100.0
    max_daily_loss_pct: float = 5.0
    max_position_size_usdt: float = 1000.0
    max_position_size_pct: float = 10.0
    max_concurrent_trades: int = 5
    stop_loss_pct: float = 2.0
    max_drawdown_pct: float = 10.0
    alert_threshold_pct: float = 3.0

@dataclass
class AlertConfig:
    """Alert konfigürasyonu"""
    slack_webhook: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    email_smtp_server: Optional[str] = None
    email_username: Optional[str] = None
    email_password: Optional[str] = None
    email_to: Optional[str] = None

class AdvancedRiskManager:
    """Gelişmiş Risk Yönetim Sistemi"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        
        # Risk limitleri
        risk_config = config.get('risk_management', {})
        self.limits = RiskLimits(
            max_daily_loss_usdt=risk_config.get('max_daily_loss_usdt', 100.0),
            max_daily_loss_pct=risk_config.get('max_daily_loss_pct', 5.0),
            max_position_size_usdt=risk_config.get('max_position_size_usdt', 1000.0),
            max_position_size_pct=risk_config.get('max_position_size_pct', 10.0),
            max_concurrent_trades=risk_config.get('max_concurrent_trades', 5),
            stop_loss_pct=risk_config.get('stop_loss_pct', 2.0),
            max_drawdown_pct=risk_config.get('max_drawdown_pct', 10.0),
            alert_threshold_pct=risk_config.get('alert_threshold_pct', 3.0)
        )
        
        # Alert konfigürasyonu
        alert_config = config.get('alerts', {})
        self.alert_config = AlertConfig(
            slack_webhook=alert_config.get('slack_webhook'),
            telegram_bot_token=alert_config.get('telegram_bot_token'),
            telegram_chat_id=alert_config.get('telegram_chat_id'),
            email_smtp_server=alert_config.get('email_smtp_server'),
            email_username=alert_config.get('email_username'),
            email_password=alert_config.get('email_password'),
            email_to=alert_config.get('email_to')
        )
        
        # Risk tracking
        self.daily_pnl = 0.0
        self.daily_trades = 0
        self.current_positions = {}
        self.position_history = []
        self.peak_balance = 0.0
        self.max_drawdown = 0.0
        self.risk_violations = []
        self.last_alert_time = {}
        
        # Alert cooldown (5 dakika)
        self.alert_cooldown = 300
        
        logger.info("[RiskManager] Advanced risk management initialized")
        logger.info(f"[RiskManager] Daily loss limit: {self.limits.max_daily_loss_usdt} USDT ({self.limits.max_daily_loss_pct}%)")
        logger.info(f"[RiskManager] Position size limit: {self.limits.max_position_size_usdt} USDT ({self.limits.max_position_size_pct}%)")
    
    def reload_config(self, new_config: Dict[str, Any]):
        """Config'i yeniden yükle ve risk limit'lerini güncelle"""
        self.config = new_config
        
        # Yeni risk limitlerini yükle
        risk_config = new_config.get('risk_management', {})
        old_limits = self.limits
        
        self.limits = RiskLimits(
            max_daily_loss_usdt=risk_config.get('max_daily_loss_usdt', 100.0),
            max_daily_loss_pct=risk_config.get('max_daily_loss_pct', 5.0),
            max_position_size_usdt=risk_config.get('max_position_size_usdt', 1000.0),
            max_position_size_pct=risk_config.get('max_position_size_pct', 10.0),
            max_concurrent_trades=risk_config.get('max_concurrent_trades', 5),
            stop_loss_pct=risk_config.get('stop_loss_pct', 2.0),
            max_drawdown_pct=risk_config.get('max_drawdown_pct', 10.0),
            alert_threshold_pct=risk_config.get('alert_threshold_pct', 3.0)
        )
        
        # Değişiklikleri logla
        changes = []
        if self.limits.max_daily_loss_usdt != old_limits.max_daily_loss_usdt:
            changes.append(f"max_daily_loss_usdt: {old_limits.max_daily_loss_usdt} -> {self.limits.max_daily_loss_usdt}")
        if self.limits.max_position_size_usdt != old_limits.max_position_size_usdt:
            changes.append(f"max_position_size_usdt: {old_limits.max_position_size_usdt} -> {self.limits.max_position_size_usdt}")
        if self.limits.max_concurrent_trades != old_limits.max_concurrent_trades:
            changes.append(f"max_concurrent_trades: {old_limits.max_concurrent_trades} -> {self.limits.max_concurrent_trades}")
        
        if changes:
            logger.info(f"[RiskManager] Risk limits güncellendi: {', '.join(changes)}")
        else:
            logger.info("[RiskManager] Config reloaded (no changes)")
        
        # Alert config'i de güncelle
        alert_config = new_config.get('alerts', {})
        self.alert_config = AlertConfig(
            slack_webhook=alert_config.get('slack_webhook'),
            telegram_bot_token=alert_config.get('telegram_bot_token'),
            telegram_chat_id=alert_config.get('telegram_chat_id'),
            email_smtp_server=alert_config.get('email_smtp_server'),
            email_username=alert_config.get('email_username'),
            email_password=alert_config.get('email_password'),
            email_to=alert_config.get('email_to')
        )
    
    def check_position_size(self, trade_amount: float, total_balance: float) -> Dict[str, Any]:
        """Position size kontrolü"""
        size_pct = (trade_amount / total_balance) * 100
        
        violations = []
        
        if trade_amount > self.limits.max_position_size_usdt:
            violations.append(f"Position size {trade_amount} USDT > limit {self.limits.max_position_size_usdt} USDT")
        
        if size_pct > self.limits.max_position_size_pct:
            violations.append(f"Position size {size_pct:.2f}% > limit {self.limits.max_position_size_pct}%")
        
        return {
            'approved': len(violations) == 0,
            'violations': violations,
            'size_pct': size_pct,
            'recommended_size': min(trade_amount, self.limits.max_position_size_usdt)
        }
    
    def check_daily_limits(self, current_balance: float, initial_balance: float) -> Dict[str, Any]:
        """Günlük limit kontrolü"""
        daily_pnl = current_balance - initial_balance
        daily_pnl_pct = (daily_pnl / initial_balance) * 100
        
        violations = []
        
        if daily_pnl < -self.limits.max_daily_loss_usdt:
            violations.append(f"Daily loss {abs(daily_pnl):.2f} USDT > limit {self.limits.max_daily_loss_usdt} USDT")
        
        if daily_pnl_pct < -self.limits.max_daily_loss_pct:
            violations.append(f"Daily loss {abs(daily_pnl_pct):.2f}% > limit {self.limits.max_daily_loss_pct}%")
        
        # Drawdown kontrolü
        if current_balance > self.peak_balance:
            self.peak_balance = current_balance
        
        current_drawdown = ((self.peak_balance - current_balance) / self.peak_balance) * 100
        if current_drawdown > self.max_drawdown:
            self.max_drawdown = current_drawdown
        
        if current_drawdown > self.limits.max_drawdown_pct:
            violations.append(f"Drawdown {current_drawdown:.2f}% > limit {self.limits.max_drawdown_pct}%")
        
        return {
            'approved': len(violations) == 0,
            'violations': violations,
            'daily_pnl': daily_pnl,
            'daily_pnl_pct': daily_pnl_pct,
            'current_drawdown': current_drawdown,
            'max_drawdown': self.max_drawdown
        }
    
    def check_concurrent_trades(self, current_trades: int) -> Dict[str, Any]:
        """Eşzamanlı işlem kontrolü"""
        approved = current_trades < self.limits.max_concurrent_trades
        
        return {
            'approved': approved,
            'current_trades': current_trades,
            'max_trades': self.limits.max_concurrent_trades,
            'violation': f"Current trades {current_trades} > limit {self.limits.max_concurrent_trades}" if not approved else None
        }
    
    def calculate_stop_loss(self, entry_price: float, position_type: str = 'long') -> float:
        """Stop loss fiyatı hesapla"""
        if position_type == 'long':
            return entry_price * (1 - self.limits.stop_loss_pct / 100)
        else:
            return entry_price * (1 + self.limits.stop_loss_pct / 100)
    
    def check_stop_loss(self, entry_price: float, current_price: float, position_type: str = 'long') -> Dict[str, Any]:
        """Stop loss kontrolü"""
        stop_loss_price = self.calculate_stop_loss(entry_price, position_type)
        
        if position_type == 'long':
            triggered = current_price <= stop_loss_price
        else:
            triggered = current_price >= stop_loss_price
        
        return {
            'triggered': triggered,
            'stop_loss_price': stop_loss_price,
            'current_price': current_price,
            'entry_price': entry_price,
            'loss_pct': abs((current_price - entry_price) / entry_price) * 100
        }
    
    def record_trade(self, trade_data: Dict[str, Any]):
        """İşlem kaydı"""
        self.current_positions[trade_data['id']] = trade_data
        self.position_history.append({
            'timestamp': datetime.now().isoformat(),
            'data': trade_data
        })
        self.daily_trades += 1
    
    def close_position(self, position_id: str, exit_data: Dict[str, Any]):
        """Pozisyon kapatma"""
        if position_id in self.current_positions:
            position = self.current_positions[position_id]
            pnl = exit_data['exit_value'] - position['entry_value']
            
            # PnL güncelle
            self.daily_pnl += pnl
            
            # Pozisyonu kaldır
            del self.current_positions[position_id]
            
            logger.info(f"[RiskManager] Position {position_id} closed. PnL: {pnl:.2f} USDT")
    
    async def send_alert(self, alert_type: str, message: str, severity: str = 'warning'):
        """Alert gönderme"""
        current_time = datetime.now()
        alert_key = f"{alert_type}_{severity}"
        
        # Cooldown kontrolü
        if alert_key in self.last_alert_time:
            time_diff = (current_time - self.last_alert_time[alert_key]).total_seconds()
            if time_diff < self.alert_cooldown:
                logger.debug(f"[RiskManager] Alert {alert_key} in cooldown ({self.alert_cooldown - time_diff:.0f}s remaining)")
                return
        
        self.last_alert_time[alert_key] = current_time
        
        # Alert mesajı formatla
        alert_message = f"🚨 **{alert_type.upper()}** - {severity.upper()}\n\n{message}\n\n⏰ {current_time.strftime('%Y-%m-%d %H:%M:%S')}"
        
        # Slack alert
        if self.alert_config.slack_webhook:
            await self._send_slack_alert(alert_message)
        
        # Telegram alert
        if self.alert_config.telegram_bot_token and self.alert_config.telegram_chat_id:
            await self._send_telegram_alert(alert_message)
        
        # Email alert (kritik durumlar için)
        if severity == 'critical' and self.alert_config.email_to:
            await self._send_email_alert(alert_type, alert_message)
        
        logger.warning(f"[RiskManager] Alert sent: {alert_type} - {severity}")
    
    async def _send_slack_alert(self, message: str):
        """Slack alert gönder"""
        try:
            async with aiohttp.ClientSession() as session:
                payload = {
                    'text': message,
                    'username': 'ArbitrageBot',
                    'icon_emoji': ':robot_face:'
                }
                
                async with session.post(self.alert_config.slack_webhook, json=payload) as response:
                    if response.status == 200:
                        logger.info("[RiskManager] Slack alert sent successfully")
                    else:
                        logger.error(f"[RiskManager] Slack alert failed: {response.status}")
        
        except Exception as e:
            logger.error(f"[RiskManager] Slack alert error: {e}")
    
    async def _send_telegram_alert(self, message: str):
        """Telegram alert gönder"""
        try:
            async with aiohttp.ClientSession() as session:
                url = f"https://api.telegram.org/bot{self.alert_config.telegram_bot_token}/sendMessage"
                payload = {
                    'chat_id': self.alert_config.telegram_chat_id,
                    'text': message,
                    'parse_mode': 'Markdown'
                }
                
                async with session.post(url, json=payload) as response:
                    if response.status == 200:
                        logger.info("[RiskManager] Telegram alert sent successfully")
                    else:
                        logger.error(f"[RiskManager] Telegram alert failed: {response.status}")
        
        except Exception as e:
            logger.error(f"[RiskManager] Telegram alert error: {e}")
    
    async def _send_email_alert(self, subject: str, message: str):
        """Email alert gönder"""
        # Email gönderme implementasyonu (smtplib kullanarak)
        # Şimdilik sadece log
        logger.warning(f"[RiskManager] EMAIL ALERT: {subject} - {message}")
    
    def get_risk_summary(self) -> Dict[str, Any]:
        """Risk özeti"""
        return {
            'daily_pnl': self.daily_pnl,
            'daily_trades': self.daily_trades,
            'current_positions': len(self.current_positions),
            'max_drawdown': self.max_drawdown,
            'risk_violations': len(self.risk_violations),
            'limits': {
                'max_daily_loss_usdt': self.limits.max_daily_loss_usdt,
                'max_position_size_usdt': self.limits.max_position_size_usdt,
                'max_concurrent_trades': self.limits.max_concurrent_trades,
                'stop_loss_pct': self.limits.stop_loss_pct,
                'max_drawdown_pct': self.limits.max_drawdown_pct
            }
        }
    
    def reset_daily_metrics(self):
        """Günlük metrikleri sıfırla"""
        self.daily_pnl = 0.0
        self.daily_trades = 0
        self.risk_violations = []
        logger.info("[RiskManager] Daily metrics reset")
