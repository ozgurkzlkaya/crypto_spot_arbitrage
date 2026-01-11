import asyncio
from src.exchanges import binance_ws, kucoin_ws

async def test():
    ws1 = await binance_ws.connect()
    print("Binance connected:", ws1 is not None)
    ok1 = await binance_ws.subscribe("BTCUSDT")
    print("Binance subscribed:", ok1)

    ws2 = await kucoin_ws.connect()
    print("KuCoin connected:", ws2 is not None)
    ok2 = await kucoin_ws.subscribe("BTC-USDT")
    print("KuCoin subscribed:", ok2)

    # 5 saniye mesaj dinle
    async def listen(ws, name):
        if ws:
            try:
                async for msg in ws:
                    print(name, "message:", msg)
            except:
                pass

    await asyncio.gather(
        listen(ws1, "Binance"),
        listen(ws2, "KuCoin"),
        asyncio.sleep(5)
    )

asyncio.run(test())
