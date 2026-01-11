#!/usr/bin/env python3
"""
KuCoin açık emirleri kontrol et
"""
import asyncio
import json
from src.connectors.kucoin import KuCoinConnector

async def main():
    print("=== KuCoin Open Orders Check ===")
    
    try:
        # KuCoin connector oluştur
        kucoin = KuCoinConnector()
        print("OK KuCoin connector created")
        
        # Bağlantı kur
        await kucoin.connect()
        print("OK Connected to KuCoin")
        
        # Açık emirleri getir
        orders = await kucoin.get_open_orders()
        print(f"OK Found {len(orders)} open orders")
        
        if orders:
            print("\n=== ACIK EMIRLER ===")
            for i, order in enumerate(orders, 1):
                print(f"{i}. Order ID: {order.get('id', 'N/A')}")
                print(f"   Symbol: {order.get('symbol', 'N/A')}")
                print(f"   Side: {order.get('side', 'N/A')}")
                print(f"   Size: {order.get('size', 'N/A')}")
                print(f"   Price: {order.get('price', 'N/A')}")
                print(f"   Status: {order.get('status', 'N/A')}")
                print(f"   Time: {order.get('time', 'N/A')}")
                print("---")
        else:
            print("OK No open orders found")
        
        # Bağlantıyı kapat
        await kucoin.disconnect()
        print("OK Disconnected from KuCoin")
        
    except Exception as e:
        print(f"ERROR: {e}")

if __name__ == "__main__":
    asyncio.run(main())
