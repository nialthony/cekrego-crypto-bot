# tests/test_daily_card.py
"""Offline tests kartu Daily Market Report."""
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_daily():
    for name in ("bot", "bot.services"):
        if name not in sys.modules or not hasattr(sys.modules[name], "__path__"):
            pkg = types.ModuleType(name)
            pkg.__path__ = []
            sys.modules[name] = pkg
    for name, rel in (("bot.services.brand_card", "bot/services/brand_card.py"),
                      ("bot.services.daily_card", "bot/services/daily_card.py")):
        spec = importlib.util.spec_from_file_location(name, ROOT / rel)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules["bot.services.daily_card"]


COINS = [
    {"symbol": "sol", "name": "Solana", "current_price": 210.45,
     "price_change_percentage_24h": 8.42, "total_volume": 4_200_000_000},
    {"symbol": "eth", "name": "Ethereum", "current_price": 3412.8,
     "price_change_percentage_24h": -1.84, "total_volume": 18_500_000_000},
]
TRENDING = [{"item": {"name": "Solana", "symbol": "SOL",
                      "market_cap_rank": 5}}]


class TestDailyCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.daily = _load_daily()

    def test_render_full_and_without_trending(self):
        if not self.daily.HAS_MPL:
            self.skipTest("matplotlib tidak terinstall")
        with tempfile.TemporaryDirectory() as tmp:
            for name, trending in (("full.png", TRENDING), ("short.png", [])):
                out = str(Path(tmp) / name)
                result = self.daily.render_daily_card(
                    "Senin, 21 Dec 2026 · 23:00 WIB", COINS, trending, out)
                self.assertEqual(result, out)
                data = Path(out).read_bytes()
                self.assertTrue(data.startswith(b"\x89PNG"))
                self.assertGreater(len(data), 10_000)

    def test_formatters(self):
        self.assertEqual(self.daily._fmt_price(97400), "$97,400")
        self.assertEqual(self.daily._fmt_price(0.324), "$0.324")
        self.assertEqual(self.daily._fmt_compact(4_200_000_000), "4.20B")
        self.assertEqual(self.daily._fmt_compact(890_000_000), "890.00M")


if __name__ == "__main__":
    unittest.main()
