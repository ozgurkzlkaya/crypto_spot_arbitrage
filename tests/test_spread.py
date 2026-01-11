import unittest

from app.core.types import GrossOpportunity


class TestSpread(unittest.TestCase):
    def test_gross_spread_positive(self):
        op = GrossOpportunity(
            base="TEST",
            quote="USDT",
            symbol="TESTUSDT",
            buy_exchange="binance",
            sell_exchange="bybit",
            buy_bid=99.9,
            buy_ask=100.0,
            sell_bid=100.5,
            sell_ask=100.6,
            gross_spread_pct=((100.5 - 100.0) / 100.0) * 100,
            buy_age_ms=100,
            sell_age_ms=100,
            buy_volume_usdt=1000000.0,
            sell_volume_usdt=1000000.0,
        )
        self.assertGreater(op.gross_spread_pct, 0)


if __name__ == "__main__":
    unittest.main()
