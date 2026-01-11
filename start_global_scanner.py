#!/usr/bin/env python3
"""
================================================================================
🚀 GLOBAL ARBITRAGE SCANNER - PRODUCTION READY
================================================================================

Üç borsa arasında GERÇEK ZAMANLı arbitrage fırsatlarını tarar.

FEATURES:
  ✓ Binance, Bybit, KuCoin - 3 borsa WebSocket bağlantısı
  ✓ Tüm ortak spot sembollerini tarama (hacim limiti yok)
  ✓ 6-yönlü spread hesapla:
    - ask_binance - bid_kucoin
    - ask_kucoin - bid_binance
    - ask_bybit - bid_binance
    - ask_binance - bid_bybit
    - ask_bybit - bid_kucoin
    - ask_kucoin - bid_bybit
  ✓ Net kar hesapla: spread - 3×(0.1% fee) - $0.5 slippage
  ✓ Top 10 fırsatı her 3 saniyede göster
  ✓ Top 3'ü 🥇 🥈 🥉 medallerle vurgula
  ✓ Bağlantı kopunca 2s-30s exponential backoff ile yeniden bağlan
  ✓ Ctrl+C'ye kadar sürekli çalış

USAGE:
  python start_global_scanner.py

BEKLENEN OUTPUT:
  =================================================================
  Found N common assets
  ==================================================================
  Top 10 Opportunities:
  ------------------------------------------------------------------
   1. BTC      | Spread: $   12.3456 | Net Profit: $    8.2145
   2. ETH      | Spread: $    5.6789 | Net Profit: $    2.1234
   3. XRP      | Spread: $    0.3456 | Net Profit: $    0.1023
  ...
  ==================================================================
  Top 3 Best Opportunities:
  🥇 BTC      - $8.2145 net profit
  🥈 ETH      - $2.1234 net profit
  🥉 XRP      - $0.1023 net profit
  ==================================================================

3 BORSA STREAM'İ:

  Binance: SPOT USDT/USDT çiftleri (BTCUSDT, ETHUSDT, ...)
  Bybit:   SPOT USDT çiftleri (BTCUSDT, ETHUSDT, ...)
  KuCoin:  SPOT USDT çiftleri (BTC-USDT, ETH-USDT, ...)

================================================================================
"""
import sys
import os
import asyncio
import logging

# Setup path for src module
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Import after path setup
from src.scanner.ws_feed_wiring import main

def main_entry():
    """Entry point."""
    print(__doc__)
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
    )
    
    try:
        print("\n" + "="*80)
        print("🚀 GLOBAL ARBITRAGE SCANNER BAŞLATILIYOR...")
        print("="*80 + "\n")
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n\n" + "="*80)
        print("⏹️  GLOBAL ARBITRAGE SCANNER DURDURULDU")
        print("="*80)
        sys.exit(0)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == '__main__':
    main_entry()
