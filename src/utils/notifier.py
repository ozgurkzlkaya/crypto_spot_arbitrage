"""
Notifier - Sends alerts via Telegram, Discord, Email, etc.
"""

import asyncio
import aiohttp
import logging
from typing import Optional
from datetime import datetime

logger = logging.getLogger(__name__)

class Notifier:
    def __init__(self, config):
        """
        Initialize notifier with config
        
        Args:
            config: Configuration dict containing alert settings
        """
        self.config = config
        alerts_config = config.get('alerts', {})
        
        # Telegram
        self.telegram_enabled = bool(alerts_config.get('telegram_bot_token'))
        self.telegram_token = alerts_config.get('telegram_bot_token')
        self.telegram_chat_id = alerts_config.get('telegram_chat_id')
        
        # Discord
        self.discord_enabled = bool(alerts_config.get('slack_webhook'))  # Using slack_webhook for Discord
        self.discord_webhook = alerts_config.get('slack_webhook')
        
        # Email
        self.email_enabled = bool(alerts_config.get('email_username'))
        self.email_config = alerts_config
        
        logger.info(f"[Notifier] Initialized - Telegram: {self.telegram_enabled}, "
                   f"Discord: {self.discord_enabled}, Email: {self.email_enabled}")
    
    async def send(self, message: str, level: str = "info"):
        """
        Send notification via all enabled channels
        
        Args:
            message: Message to send
            level: Severity level (info, warning, error, critical)
        """
        tasks = []
        
        if self.telegram_enabled:
            tasks.append(self._send_telegram(message, level))
        
        if self.discord_enabled:
            tasks.append(self._send_discord(message, level))
        
        if self.email_enabled and level in ['error', 'critical']:
            tasks.append(self._send_email(message, level))
        
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        else:
            logger.warning("[Notifier] No notification channels enabled")
    
    async def _send_telegram(self, message: str, level: str):
        """Send Telegram message"""
        try:
            # Add emoji based on level
            emojis = {
                'info': 'ℹ️',
                'warning': '⚠️',
                'error': '❌',
                'critical': '🚨'
            }
            emoji = emojis.get(level, 'ℹ️')
            
            formatted_message = f"{emoji} {message}"
            
            url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
            payload = {
                'chat_id': self.telegram_chat_id,
                'text': formatted_message,
                'parse_mode': 'HTML'
            }
            
            async with aiohttp.ClientSession() as session:
                async with session.post(url, json=payload) as response:
                    if response.status == 200:
                        logger.debug(f"[Notifier] Telegram message sent ({level})")
                    else:
                        logger.error(f"[Notifier] Telegram error: {response.status}")
                        
        except Exception as e:
            logger.error(f"[Notifier] Telegram send error: {e}")
    
    async def _send_discord(self, message: str, level: str):
        """Send Discord webhook message"""
        try:
            # Color based on level
            colors = {
                'info': 3447003,      # Blue
                'warning': 16776960,  # Yellow
                'error': 15158332,    # Red
                'critical': 10038562  # Dark red
            }
            color = colors.get(level, 3447003)
            
            payload = {
                'embeds': [{
                    'title': f'Arbitrage Bot - {level.upper()}',
                    'description': message,
                    'color': color,
                    'timestamp': datetime.now().isoformat()
                }]
            }
            
            async with aiohttp.ClientSession() as session:
                async with session.post(self.discord_webhook, json=payload) as response:
                    if response.status in [200, 204]:
                        logger.debug(f"[Notifier] Discord message sent ({level})")
                    else:
                        logger.error(f"[Notifier] Discord error: {response.status}")
                        
        except Exception as e:
            logger.error(f"[Notifier] Discord send error: {e}")
    
    async def _send_email(self, message: str, level: str):
        """Send email (for critical alerts)"""
        try:
            # TODO: Implement email sending using aiosmtplib
            logger.info(f"[Notifier] Email notification (not implemented): {level}")
            pass
            
        except Exception as e:
            logger.error(f"[Notifier] Email send error: {e}")
    
    async def send_trade_alert(self, trade_data: dict):
        """Send trade execution alert"""
        message = (
            f"💰 TRADE EXECUTED\n\n"
            f"Symbol: {trade_data.get('symbol')}\n"
            f"Buy: {trade_data.get('buy_exchange')} @ ${trade_data.get('buy_price'):.4f}\n"
            f"Sell: {trade_data.get('sell_exchange')} @ ${trade_data.get('sell_price'):.4f}\n"
            f"Amount: {trade_data.get('amount')} USDT\n"
            f"Net Profit: ${trade_data.get('net_profit', 0):.2f} ({trade_data.get('net_profit_pct', 0):.2f}%)\n"
            f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        await self.send(message, level="info")
    
    async def send_opportunity_alert(self, opportunity: dict):
        """Send opportunity found alert"""
        message = (
            f"🔍 OPPORTUNITY FOUND\n\n"
            f"Symbol: {opportunity.get('symbol')}\n"
            f"Buy: {opportunity.get('buy_exchange')} @ ${opportunity.get('buy_price'):.4f}\n"
            f"Sell: {opportunity.get('sell_exchange')} @ ${opportunity.get('sell_price'):.4f}\n"
            f"Expected Profit: ${opportunity.get('net_profit', 0):.2f} ({opportunity.get('net_profit_pct', 0):.2f}%)\n"
            f"Score: {opportunity.get('score', 0):.2f}"
        )
        await self.send(message, level="info")
    
    async def send_error_alert(self, error: str, details: dict = None):
        """Send error alert"""
        message = f"❌ ERROR\n\n{error}"
        if details:
            message += f"\n\nDetails:\n"
            for key, value in details.items():
                message += f"  {key}: {value}\n"
        await self.send(message, level="error")
    
    async def send_daily_report(self, report_data: dict):
        """Send daily performance report"""
        message = (
            f"📊 DAILY REPORT\n\n"
            f"Date: {datetime.now().strftime('%Y-%m-%d')}\n"
            f"Total Trades: {report_data.get('total_trades', 0)}\n"
            f"Successful: {report_data.get('successful_trades', 0)}\n"
            f"Failed: {report_data.get('failed_trades', 0)}\n"
            f"Net Profit: ${report_data.get('net_profit', 0):.2f}\n"
            f"Success Rate: {report_data.get('success_rate', 0):.1f}%\n"
            f"Avg Profit per Trade: ${report_data.get('avg_profit', 0):.2f}"
        )
        await self.send(message, level="info")

