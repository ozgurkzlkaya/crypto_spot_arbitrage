import unittest

from app.core.ranker import rank_opportunities
from app.core.types import NetOpportunity


class TestRanker(unittest.TestCase):
    def test_ranker(self):
        a = NetOpportunity(
            base="A",
            quote="USDT",
            symbol="A",
            buy_exchange="binance",
            sell_exchange="bybit",
            buy_bid=1.0,
            buy_ask=1.0,
            sell_bid=1.1,
            sell_ask=1.11,
            notional_usdt=100,
            gross_spread_pct=10.0,
            buy_inside_spread_pct=0.1,
            sell_inside_spread_pct=0.1,
            buy_fee_pct=0.1,
            sell_fee_pct=0.1,
            slip_buy_pct=0.05,
            slip_sell_pct=0.05,
            total_slippage_pct=0.1,
            buy_depth_usdt=20000,
            sell_depth_usdt=20000,
            buy_volume_usdt=1000000,
            sell_volume_usdt=1000000,
            buy_age_ms=100,
            sell_age_ms=100,
            withdraw_fee_usdt=0.0,
            net_profit_usdt=1.0,
            net_profit_pct=1.0,
            flags=[],
        )
        b = NetOpportunity(
            base="B",
            quote="USDT",
            symbol="B",
            buy_exchange="binance",
            sell_exchange="bybit",
            buy_bid=1.0,
            buy_ask=1.0,
            sell_bid=1.05,
            sell_ask=1.06,
            notional_usdt=100,
            gross_spread_pct=5.0,
            buy_inside_spread_pct=0.1,
            sell_inside_spread_pct=0.1,
            buy_fee_pct=0.1,
            sell_fee_pct=0.1,
            slip_buy_pct=0.05,
            slip_sell_pct=0.05,
            total_slippage_pct=0.1,
            buy_depth_usdt=20000,
            sell_depth_usdt=20000,
            buy_volume_usdt=1000000,
            sell_volume_usdt=1000000,
            buy_age_ms=100,
            sell_age_ms=100,
            withdraw_fee_usdt=0.0,
            net_profit_usdt=0.5,
            net_profit_pct=0.5,
            flags=[],
        )
        ranked = rank_opportunities([b, a], {"w1": 1.0, "w2": 0.15, "w3": 0.9, "w4": 0.7, "w5": 0.3})
        self.assertEqual(ranked[0].symbol, "A")


if __name__ == "__main__":
    unittest.main()
