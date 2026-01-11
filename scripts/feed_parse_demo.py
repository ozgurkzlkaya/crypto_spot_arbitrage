from src.utils.symbols import normalize_symbol, base_from_symbol


def parse_bybit_sample(payload):
    data = payload.get("data")
    items = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = [data]
    else:
        return []

    topic = payload.get("topic", "")
    topic_symbol = topic.split("tickers.")[-1] if "tickers." in topic else ""
    ts = payload.get("ts") or 0

    out = []
    for item in items:
        symbol = item.get("symbol") or topic_symbol
        bid = float(item.get("bid1Price", item.get("bp", item.get("bestBidPrice", 0.0))) or 0.0)
        ask = float(item.get("ask1Price", item.get("ap", item.get("bestAskPrice", 0.0))) or 0.0)
        if not symbol or bid <= 0 or ask <= 0:
            continue
        symbol = normalize_symbol(symbol)
        base = base_from_symbol(symbol)
        out.append({"symbol": symbol, "base": base, "bid": bid, "ask": ask, "ts": ts})
    return out


def parse_kucoin_sample(payload):
    data = payload.get("data") or {}
    symbol = data.get("symbol")
    if not symbol:
        topic = payload.get("topic") or ""
        if ":" in topic:
            symbol = topic.split(":", 1)[1]
    bid = float(data.get("bestBid", data.get("bid", 0.0)) or 0.0)
    ask = float(data.get("bestAsk", data.get("ask", 0.0)) or 0.0)
    ts = data.get("time") or 0
    if not symbol or bid <= 0 or ask <= 0:
        return []
    symbol = normalize_symbol(symbol)
    base = base_from_symbol(symbol)
    return [{"symbol": symbol, "base": base, "bid": bid, "ask": ask, "ts": ts}]


def main():
    bybit_payload = {
        "topic": "tickers.BTCUSDT",
        "type": "snapshot",
        "data": [{"symbol": "BTCUSDT", "bid1Price": "30000", "ask1Price": "30001"}],
        "ts": 1700000000000,
    }
    kucoin_payload = {
        "type": "message",
        "topic": "/market/ticker:BTC-USDT",
        "data": {"symbol": "BTC-USDT", "bestBid": "29999", "bestAsk": "30001", "time": 1700000000000},
    }

    bybit = parse_bybit_sample(bybit_payload)
    kucoin = parse_kucoin_sample(kucoin_payload)

    assert bybit and bybit[0]["base"] == "BTC" and bybit[0]["bid"] > 0 and bybit[0]["ask"] > 0
    assert kucoin and kucoin[0]["base"] == "BTC" and kucoin[0]["bid"] > 0 and kucoin[0]["ask"] > 0

    print("Bybit sample ok:", bybit)
    print("KuCoin sample ok:", kucoin)


if __name__ == "__main__":
    main()
