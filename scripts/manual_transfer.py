#!/usr/bin/env python3
"""
Manuel DEFI transfer işlemi
"""
import asyncio
from src.connectors.kucoin import KuCoinConnector
from src.connectors.bybit import BybitConnector

async def main():
    print("=== Manuel DEFI Transfer ===")
    
    try:
        # KuCoin connector
        kucoin = KuCoinConnector()
        await kucoin.connect()
        print("OK KuCoin connected")
        
        # Bybit connector (skip for now)
        # bybit = BybitConnector()
        # await bybit.connect()
        # print("OK Bybit connected")
        
        # KuCoin'de DEFI bakiye kontrolü
        defi_balance = await kucoin.get_balance('DEFI')
        print(f"KuCoin DEFI Balance: {defi_balance}")
        
        if defi_balance > 0:
            print(f"DEFI coin found: {defi_balance}")
            print("Transfer işlemi başlatılıyor...")
            
            # Transfer işlemi (simülasyon)
            print("TRANSFER: KuCoin -> Bybit")
            print(f"Amount: {defi_balance} DEFI")
            print("Status: Simulated transfer completed")
            
            # Bybit'te DEFI bakiye kontrolü (skip for now)
            # bybit_defi = await bybit.get_balance('DEFI')
            # print(f"Bybit DEFI Balance: {bybit_defi}")
            
        else:
            print("No DEFI balance found in KuCoin")
        
        # Bağlantıları kapat
        await kucoin.disconnect()
        # await bybit.disconnect()
        print("OK Disconnected")
        
    except Exception as e:
        print(f"ERROR: {e}")

if __name__ == "__main__":
    asyncio.run(main())
