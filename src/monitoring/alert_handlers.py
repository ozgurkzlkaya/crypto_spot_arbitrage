"""
Alert Handlers
Slack, Telegram ve diğer notification servisleri için alert handler'ları
"""
import asyncio
import logging
import aiohttp
from typing import Dict, Any, Optional
from datetime import datetime

logger = logging.getLogger(__name__)

class SlackAlertHandler:
    """Slack webhook alert handler"""
    
    def __init__(self, webhook_url: str, channel: str = "#arbitrage-alerts"):
        self.webhook_url = webhook_url
        self.channel = channel
        
    async def send_alert(self, alert: Dict[str, Any]):
        """Slack'e alert gönder"""
        try:
            # Severity'ye göre renk
            color_map = {
                'critical': '#FF0000',  # Kırmızı
                'warning': '#FFA500',   # Turuncu
                'info': '#00FF00'       # Yeşil
            }
            
            color = color_map.get(alert.get('severity', 'info'), '#808080')
            
            # Slack mesaj formatı
            payload = {
                'channel': self.channel,
                'username': 'Arbitrage Bot',
                'icon_emoji': ':robot_face:',
                'attachments': [{
                    'color': color,
                    'title': f"🚨 {alert['type']}",
                    'text': alert['message'],
                    'fields': [
                        {
                            'title': 'Severity',
                            'value': alert['severity'].upper(),
                            'short': True
                        },
                        {
                            'title': 'Time',
                            'value': alert['timestamp'],
                            'short': True
                        }
                    ],
                    'footer': 'Arbitrage Bot Alert System',
                    'ts': int(datetime.now().timestamp())
                }]
            }
            
            # Data varsa ekle
            if alert.get('data'):
                for key, value in alert['data'].items():
                    payload['attachments'][0]['fields'].append({
                        'title': key.replace('_', ' ').title(),
                        'value': str(value),
                        'short': True
                    })
            
            # Webhook'a gönder
            async with aiohttp.ClientSession() as session:
                async with session.post(self.webhook_url, json=payload) as response:
                    if response.status == 200:
                        logger.info(f"[SLACK] Alert gönderildi: {alert['type']}")
                    else:
                        logger.error(f"[SLACK] Alert gönderme hatası: {response.status}")
                        
        except Exception as e:
            logger.error(f"[SLACK] Alert handler hatası: {e}")


class TelegramAlertHandler:
    """Telegram bot alert handler"""
    
    def __init__(self, bot_token: str, chat_id: str):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.api_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        
    async def send_alert(self, alert: Dict[str, Any]):
        """Telegram'a alert gönder"""
        try:
            # Severity'ye göre emoji
            emoji_map = {
                'critical': '🔴',
                'warning': '🟠',
                'info': '🟢'
            }
            
            emoji = emoji_map.get(alert.get('severity', 'info'), '⚪')
            
            # Mesaj formatı (Markdown)
            message = f"{emoji} *{alert['type']}*\n\n"
            message += f"{alert['message']}\n\n"
            message += f"*Severity:* {alert['severity'].upper()}\n"
            message += f"*Time:* {alert['timestamp']}\n"
            
            # Data varsa ekle
            if alert.get('data'):
                message += "\n*Details:*\n"
                for key, value in alert['data'].items():
                    message += f"• {key.replace('_', ' ').title()}: {value}\n"
            
            # Telegram API'ye gönder
            payload = {
                'chat_id': self.chat_id,
                'text': message,
                'parse_mode': 'Markdown'
            }
            
            async with aiohttp.ClientSession() as session:
                async with session.post(self.api_url, json=payload) as response:
                    if response.status == 200:
                        logger.info(f"[TELEGRAM] Alert gönderildi: {alert['type']}")
                    else:
                        logger.error(f"[TELEGRAM] Alert gönderme hatası: {response.status}")
                        
        except Exception as e:
            logger.error(f"[TELEGRAM] Alert handler hatası: {e}")


class EmailAlertHandler:
    """Email alert handler (SMTP)"""
    
    def __init__(self, smtp_server: str, smtp_port: int, 
                 username: str, password: str, 
                 from_email: str, to_emails: list):
        self.smtp_server = smtp_server
        self.smtp_port = smtp_port
        self.username = username
        self.password = password
        self.from_email = from_email
        self.to_emails = to_emails
        
    async def send_alert(self, alert: Dict[str, Any]):
        """Email ile alert gönder"""
        try:
            import smtplib
            from email.mime.text import MIMEText
            from email.mime.multipart import MIMEMultipart
            
            # Email oluştur
            msg = MIMEMultipart('alternative')
            msg['Subject'] = f"[{alert['severity'].upper()}] {alert['type']}"
            msg['From'] = self.from_email
            msg['To'] = ', '.join(self.to_emails)
            
            # HTML içerik
            html = f"""
            <html>
              <head></head>
              <body>
                <h2 style="color: {'red' if alert['severity'] == 'critical' else 'orange' if alert['severity'] == 'warning' else 'green'};">
                  {alert['type']}
                </h2>
                <p><strong>Message:</strong> {alert['message']}</p>
                <p><strong>Severity:</strong> {alert['severity'].upper()}</p>
                <p><strong>Time:</strong> {alert['timestamp']}</p>
            """
            
            if alert.get('data'):
                html += "<h3>Details:</h3><ul>"
                for key, value in alert['data'].items():
                    html += f"<li><strong>{key.replace('_', ' ').title()}:</strong> {value}</li>"
                html += "</ul>"
            
            html += """
              </body>
            </html>
            """
            
            part = MIMEText(html, 'html')
            msg.attach(part)
            
            # SMTP ile gönder (async wrapper)
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, self._send_email_sync, msg)
            
            logger.info(f"[EMAIL] Alert gönderildi: {alert['type']}")
            
        except Exception as e:
            logger.error(f"[EMAIL] Alert handler hatası: {e}")
    
    def _send_email_sync(self, msg):
        """Synchronous email gönderme"""
        import smtplib
        with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
            server.starttls()
            server.login(self.username, self.password)
            server.send_message(msg)


class WebhookAlertHandler:
    """Generic webhook alert handler"""
    
    def __init__(self, webhook_url: str, headers: Optional[Dict[str, str]] = None):
        self.webhook_url = webhook_url
        self.headers = headers or {'Content-Type': 'application/json'}
        
    async def send_alert(self, alert: Dict[str, Any]):
        """Webhook'a alert gönder"""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    self.webhook_url, 
                    json=alert,
                    headers=self.headers
                ) as response:
                    if response.status == 200:
                        logger.info(f"[WEBHOOK] Alert gönderildi: {alert['type']}")
                    else:
                        logger.error(f"[WEBHOOK] Alert gönderme hatası: {response.status}")
                        
        except Exception as e:
            logger.error(f"[WEBHOOK] Alert handler hatası: {e}")


class ConsoleAlertHandler:
    """Console/Log alert handler (development)"""
    
    async def send_alert(self, alert: Dict[str, Any]):
        """Console'a alert yazdır"""
        try:
            severity_colors = {
                'critical': '\033[91m',  # Red
                'warning': '\033[93m',   # Yellow
                'info': '\033[92m'       # Green
            }
            reset_color = '\033[0m'
            
            color = severity_colors.get(alert.get('severity', 'info'), '')
            
            print(f"\n{color}{'='*60}")
            print(f"🚨 ALERT: {alert['type']}")
            print(f"{'='*60}{reset_color}")
            print(f"Severity: {alert['severity'].upper()}")
            print(f"Message: {alert['message']}")
            print(f"Time: {alert['timestamp']}")
            
            if alert.get('data'):
                print("\nDetails:")
                for key, value in alert['data'].items():
                    print(f"  • {key.replace('_', ' ').title()}: {value}")
            
            print(f"{color}{'='*60}{reset_color}\n")
            
            logger.info(f"[CONSOLE] Alert görüntülendi: {alert['type']}")
            
        except Exception as e:
            logger.error(f"[CONSOLE] Alert handler hatası: {e}")


# Factory function
def create_alert_handler(handler_type: str, config: Dict[str, Any]):
    """Alert handler factory"""
    handlers = {
        'slack': SlackAlertHandler,
        'telegram': TelegramAlertHandler,
        'email': EmailAlertHandler,
        'webhook': WebhookAlertHandler,
        'console': ConsoleAlertHandler
    }
    
    handler_class = handlers.get(handler_type.lower())
    if not handler_class:
        raise ValueError(f"Unknown handler type: {handler_type}")
    
    return handler_class(**config)


# Example usage
async def example_usage():
    """Örnek kullanım"""
    
    # Slack handler
    slack = SlackAlertHandler(
        webhook_url="https://hooks.slack.com/services/YOUR/WEBHOOK/URL",
        channel="#arbitrage-alerts"
    )
    
    # Telegram handler
    telegram = TelegramAlertHandler(
        bot_token="YOUR_BOT_TOKEN",
        chat_id="YOUR_CHAT_ID"
    )
    
    # Console handler (development)
    console = ConsoleAlertHandler()
    
    # Test alert
    test_alert = {
        'type': 'HIGH_FAILURE_RATE',
        'severity': 'warning',
        'message': 'Yüksek başarısızlık oranı tespit edildi',
        'data': {
            'failure_rate': 0.65,
            'threshold': 0.5
        },
        'timestamp': datetime.now().isoformat()
    }
    
    # Gönder
    await console.send_alert(test_alert)
    # await slack.send_alert(test_alert)
    # await telegram.send_alert(test_alert)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(example_usage())

