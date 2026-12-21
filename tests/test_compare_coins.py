# tests/test_compare_coins.py
"""Offline tests format /compare."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_compare():
    for name in ("bot", "bot.services", "bot.utils"):
        pkg = types.ModuleType(name)
        pkg.__path__ = []
        sys.modules[name] = pkg
    for name, rel in (("bot.utils.formatters", "bot/utils/formatters.py"),
                      ("bot.services.compare_coins",
                       "bot/services/compare_coins.py")):
        spec = importlib.util.spec_from_file_location(name, ROOT / rel)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules["bot.services.compare_coins"]


class TestCompareCoins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compare = _load_compare()

    def test_build_text_with_flip_price(self):
        text = self.compare.build_compare_text(
            {"symbol": "SOL", "name": "Solana"},
            {"usd": 210.45, "usd_24h_change": 8.42,
             "usd_market_cap": 110_000_000_000, "usd_24h_vol": 4_200_000_000},
            {"symbol": "ETH", "name": "Ethereum"},
            {"usd": 3412.8, "usd_24h_change": -1.84,
             "usd_market_cap": 410_000_000_000, "usd_24h_vol": 18_500_000_000},
        )
        self.assertIn("Solana (SOL) vs Ethereum (ETH)", text)
        self.assertIn("$210.45", text)
        self.assertIn("🏆", text)
        # SOL mcap lebih kecil: harga flip = 210.45 * 410/110 ≈ $784.40
        self.assertIn("$784.40", text)

    def test_missing_data_graceful(self):
        text = self.compare.build_compare_text(
            {"symbol": "AAA", "name": "A"}, {},
            {"symbol": "BBB", "name": "B"}, {})
        self.assertIn("AAA", text)
        self.assertIn("NFA", text)


if __name__ == "__main__":
    unittest.main()
