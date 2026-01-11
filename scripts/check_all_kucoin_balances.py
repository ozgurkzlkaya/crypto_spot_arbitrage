#!/usr/bin/env python3
"""
KuCoin tüm coin bakiyelerini kontrol et
"""
import asyncio
from src.connectors.kucoin import KuCoinConnector

async def main():
    print("=== KuCoin All Balances Check ===")
    
    try:
        # KuCoin connector oluştur
        kucoin = KuCoinConnector()
        print("OK KuCoin connector created")
        
        # Bağlantı kur
        await kucoin.connect()
        print("OK Connected to KuCoin")
        
        # Tüm bakiyeleri getir
        try:
            # KuCoin API'den tüm hesapları getir
            url = f"{kucoin.base_url}/api/v1/accounts"
            params = {'type': 'trade'}
            
            # API imzası oluştur
            import hmac
            import hashlib
            import base64
            import time
            
            timestamp = str(int(time.time() * 1000))
            query_string = '&'.join([f"{k}={v}" for k, v in sorted(params.items())])
            str_to_sign = f"{timestamp}GET{url}?{query_string}"
            signature = base64.b64encode(hmac.new(
                kucoin.api_secret.encode('utf-8'),
                str_to_sign.encode('utf-8'),
                hashlib.sha256
            ).digest()).decode('utf-8')
            
            headers = {
                'KC-API-KEY': kucoin.api_key,
                'KC-API-SIGN': signature,
                'KC-API-TIMESTAMP': timestamp,
                'KC-API-PASSPHRASE': kucoin.passphrase,
                'KC-API-KEY-VERSION': '2',
                'Content-Type': 'application/json'
            }
            
            response = await kucoin.get(f"{url}?{query_string}", headers=headers)
            
            if response and response.get('code') == '200000':
                accounts = response.get('data', [])
                print(f"OK Found {len(accounts)} accounts")
                
                # Sadece bakiye > 0 olanları göster
                non_zero_balances = []
                for account in accounts:
                    balance = float(account.get('available', 0))
                    if balance > 0:
                        non_zero_balances.append({
                            'currency': account.get('currency'),
                            'balance': balance,
                            'type': account.get('type')
                        })
                
                if non_zero_balances:
                    print("\n=== NON-ZERO BALANCES ===")
                    for bal in non_zero_balances:
                        print(f"{bal['currency']}: {bal['balance']} ({bal['type']})")
                else:
                    print("OK No non-zero balances found")
                    
            else:
                print(f"ERROR: API response: {response}")
                
        except Exception as api_err:
            print(f"ERROR: API call failed: {api_err}")
        
        # Bağlantıyı kapat
        await kucoin.disconnect()
        print("OK Disconnected from KuCoin")
        
    except Exception as e:
        print(f"ERROR: {e}")

if __name__ == "__main__":
    asyncio.run(main())

