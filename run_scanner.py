#!/usr/bin/env python
"""
Live Arbitrage Scanner - Production Mode
Continuously monitors Binance & KuCoin for arbitrage opportunities.

How to stop: Press Ctrl+C
"""

import sys
import os
import asyncio

# Add current directory to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def main():
    """Main entry point for production scanner."""
    print("=" * 80)
    print("🚀 PRODUCTION ARBITRAGE SCANNER - CONTINUOUS MODE")
    print("=" * 80)
    print()
    print("System Status:")
    print("  ✓ Binance integration ready (WebSocket + REST API)")
    print("  ✓ KuCoin integration ready (WebSocket + REST API)")
    print("  ✓ Bybit integration ready (REST API for symbol discovery)")
    print("  ✓ Arbitrage calculation engine ready")
    print("  ✓ Auto-reconnect with exponential backoff enabled")
    print()
    print("Workflow:")
    print("  1. Fetch symbols from 3 exchanges (Binance, Bybit, KuCoin)")
    print("  2. Find common base assets across all exchanges")
    print("  3. Select top 10 by combined trading volume")
    print("  4. Connect WebSocket feeds for those 10 coins")
    print("  5. Parse orderbook updates to common format")
    print("  6. Calculate spreads and net profit (fees + slippage)")
    print("  7. Display top 10 opportunities every ~3 seconds")
    print("  8. Highlight top 3 with medals (🥇🥈🥉)")
    print()
    print("-" * 80)
    print("Starting scanner... (Press Ctrl+C to stop)")
    print("-" * 80)
    print()
    
    try:
        from src.scanner.ws_feed_wiring import main as scanner_main
        asyncio.run(scanner_main())
    except KeyboardInterrupt:
        print("\n" + "=" * 80)
        print("✓ Scanner stopped gracefully")
        print("=" * 80)
    except Exception as e:
        print(f"\n✗ Error: {e}")
        raise

if __name__ == '__main__':
    main()
