import unittest

from src.scanner.ws_arbitrage_scanner import WSArbitrageScanner


class TestWSArbScannerCosts(unittest.TestCase):
    def test_normalize_rate(self):
        self.assertAlmostEqual(WSArbitrageScanner._normalize_rate(0.1), 0.001)
        self.assertAlmostEqual(WSArbitrageScanner._normalize_rate(0.001), 0.001)
        self.assertAlmostEqual(WSArbitrageScanner._normalize_rate(0.0), 0.0)

    def test_net_calc_sanity(self):
        scanner = WSArbitrageScanner(
            common_assets=["TEST"],
            fee_pct=0.001,
            slippage_rate=0.0002,
            slippage_usd=0.0,
            assume_notional_usd=100.0,
            threshold_bps_major=0.0,
            threshold_bps_other=0.0,
        )
        detail = scanner._estimate_net_quote(buy_ask=100.0, sell_bid=100.5)
        self.assertGreater(detail["gross_quote"], 0.0)
        self.assertGreater(detail["fee_quote"], 0.0)
        self.assertGreater(detail["slippage_quote"], 0.0)
        self.assertGreater(detail["net_quote"], 0.0)


if __name__ == "__main__":
    unittest.main()
