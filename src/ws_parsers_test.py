"""Simple test harness for orderbook_parsers.

Run: python src/ws_parsers_test.py
"""
from src.utils.orderbook_parsers import parse_binance_depth, parse_kucoin_depth

def run_tests():
    # Example Binance message
    binance_msg = {
        "s": "BTCUSDT",
        "b": [["30000.5", "0.5"], ["0.1", "1000000"], ["29999", "1"]],
        "a": [["30001.0", "0.4"], ["30002", "0"]],
        "E": 1670000000000
    }

    # Example KuCoin message
    kucoin_msg = {
        "data": {
            "symbol": "BTC-USDT",
            "time": 1670000001000,
            "changes": {
                "bids": [["29999", "1"], ["0.1", "500000"], ["30000", "0.2"]],
                "asks": [["30001", "0.3"], ["30002", "1000000"]]
            }
        }
    }

    print('--- Binance parse ---')
    res_b = parse_binance_depth(binance_msg)
    print(res_b)

    print('\n--- KuCoin parse ---')
    res_k = parse_kucoin_depth(kucoin_msg)
    print(res_k)


if __name__ == '__main__':
    run_tests()
