#!/usr/bin/env python3
"""
KuCoin bakiye kontrolü
"""
import asyncio
from src.connectors.kucoin import KuCoinConnector

async def main():
    print("=== KuCoin Balance Check ===")
    
    try:
        # KuCoin connector oluştur
        kucoin = KuCoinConnector()
        print("OK KuCoin connector created")
        
        # Bağlantı kur
        await kucoin.connect()
        print("OK Connected to KuCoin")
        
        # USDT bakiye kontrolü
        usdt_balance = await kucoin.get_balance('USDT')
        print(f"OK USDT Balance: {usdt_balance}")
        
        # DEFI bakiye kontrolü
        defi_balance = await kucoin.get_balance('DEFI')
        print(f"OK DEFI Balance: {defi_balance}")
        
        # Bağlantıyı kapat
        await kucoin.disconnect()
        print("OK Disconnected from KuCoin")
        
    except Exception as e:
        print(f"ERROR: {e}")

if __name__ == "__main__":
    asyncio.run(main())
