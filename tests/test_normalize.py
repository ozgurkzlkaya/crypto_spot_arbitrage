import unittest

from app.core.normalize import normalize_pair, exchange_symbol


class TestNormalize(unittest.TestCase):
    def test_normalize_pair(self):
        self.assertEqual(normalize_pair("btc", "usdt"), "BTC/USDT")

    def test_exchange_symbol(self):
        self.assertEqual(exchange_symbol("binance", "BTC", "USDT"), "BTCUSDT")
        self.assertEqual(exchange_symbol("kucoin", "BTC", "USDT"), "BTC-USDT")


if __name__ == "__main__":
    unittest.main()
