#!/usr/bin/env python3
"""
Arbitrage Controller Runner
Ana arbitraj kontrol sistemini başlatır
"""
import asyncio
import logging
import io
import sys
import os
from pathlib import Path

# Windows SSL sorunları için environment variables
os.environ['PYTHONHTTPSVERIFY'] = '0'
os.environ['CURL_CA_BUNDLE'] = ''
os.environ['REQUESTS_CA_BUNDLE'] = ''

# Konsol UTF-8 ayarla (Windows cp1254 hatalarını önlemek için)
try:
    os.environ["PYTHONIOENCODING"] = "utf-8"
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# Proje kök dizinini path'e ekle
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from src.arb_controller.arb_controller import ArbitrageController

# Logging konfigürasyonu
utf8_stdout = io.TextIOWrapper(getattr(sys.stdout, 'buffer', sys.stdout), encoding='utf-8', errors='replace')
console_handler = logging.StreamHandler(stream=utf8_stdout)
file_handler = logging.FileHandler('logs/arbitrage_controller.log', encoding='utf-8')

# Non-ASCII karakterleri konsolda filtrele (Windows cp1254 uyumsuzluğunu önler)
class AsciiSanitizer(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            # Sadece konsol için mesajı ASCII'ye daralt
            if isinstance(record.msg, str):
                try:
                    record.msg.encode('cp1254')
                except Exception:
                    record.msg = record.msg.encode('ascii', 'ignore').decode('ascii')
        except Exception:
            pass
        return True

console_handler.addFilter(AsciiSanitizer())

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[console_handler, file_handler],
    force=True
)

logger = logging.getLogger(__name__)

async def main():
    """Ana fonksiyon"""
    try:
        logger.info("[START] Arbitrage Controller başlatılıyor...")
        
        # Controller'ı oluştur
        controller = ArbitrageController("config.yaml")
        
        # Sistemi başlat
        await controller.run()
        
    except KeyboardInterrupt:
        logger.info("[STOP] Kullanıcı tarafından durduruldu")
    except Exception as e:
        logger.error(f"[ERR] Ana fonksiyon hatası: {e}")
        sys.exit(1)

if __name__ == "__main__":
    # Logs dizinini oluştur
    os.makedirs("logs", exist_ok=True)
    
    # Ana döngüyü başlat
    asyncio.run(main())
