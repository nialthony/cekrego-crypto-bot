# tests/test_heatmap_card.py
"""Offline tests kartu heatmap pasar."""
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_heatmap():
    for name in ("bot", "bot.services"):
        pkg = types.ModuleType(name)
        pkg.__path__ = []
        sys.modules[name] = pkg
    for name, rel in (("bot.services.brand_card", "bot/services/brand_card.py"),
                      ("bot.services.heatmap_card",
                       "bot/services/heatmap_card.py")):
        spec = importlib.util.spec_from_file_location(name, ROOT / rel)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules["bot.services.heatmap_card"]


COINS = [
    {"symbol": sym, "current_price": price,
     "price_change_percentage_24h": change}
    for sym, price, change in [
        ("btc", 97400, 2.15), ("eth", 3412.8, -1.84), ("sol", 210.45, 8.42),
        ("doge", 0.324, 12.67), ("xrp", 2.41, -4.23),
    ]
]


class TestHeatmapCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.heatmap = _load_heatmap()

    def test_breadth_and_tile_color(self):
        green, red, avg = self.heatmap.breadth(COINS)
        self.assertEqual((green, red), (3, 2))
        self.assertAlmostEqual(avg, sum(
            c["price_change_percentage_24h"] for c in COINS) / 5)
        up = self.heatmap.tile_color(10)
        down = self.heatmap.tile_color(-10)
        self.assertGreater(up[1], up[0])    # hijau dominan
        self.assertGreater(down[0], down[1])  # merah dominan

    def test_render_png(self):
        if not self.heatmap.HAS_MPL:
            self.skipTest("matplotlib tidak terinstall")
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "heatmap.png")
            result = self.heatmap.render_heatmap_card(COINS * 6, out)
            self.assertEqual(result, out)
            data = Path(out).read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG"))
            self.assertGreater(len(data), 10_000)


if __name__ == "__main__":
    unittest.main()
