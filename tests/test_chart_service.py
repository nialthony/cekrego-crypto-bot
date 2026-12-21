# tests/test_chart_service.py
"""Offline tests watermark logo di chart /c.

Chart harus membawa logo resmi Radar Falcon Shield sebagai watermark
transparan di panel harga (plus lockup kecil CEKREGO), bukan cuma teks.
"""
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    import mplfinance  # noqa: F401
    import numpy as np
    import pandas as pd
    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False


def _load_chart_service():
    # Stub package + coingecko supaya modul bisa dimuat tanpa bot/__init__
    # (yang menarik dependency network/DB) dan tanpa network.
    bot = types.ModuleType("bot")
    bot.__path__ = []
    services = types.ModuleType("bot.services")
    services.__path__ = []
    coingecko = types.ModuleType("bot.services.coingecko")
    coingecko.get_json = None
    coingecko.get_json_url = None
    sys.modules.update({
        "bot": bot,
        "bot.services": services,
        "bot.services.coingecko": coingecko,
    })

    def load(name, relpath):
        spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    brand_card = load("bot.services.brand_card", "bot/services/brand_card.py")
    chart_service = load(
        "bot.services.chart_service", "bot/services/chart_service.py")
    return brand_card, chart_service


@unittest.skipUnless(HAS_DEPS, "mplfinance/numpy/pandas tidak terinstall")
class TestChartWatermark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.brand_card, cls.chart_service = _load_chart_service()

    def test_logo_image_alpha_is_scaled_for_watermark(self):
        image = self.brand_card.logo_image(0.15)
        self.assertIsNotNone(image)
        self.assertEqual(image.shape[2], 4)
        self.assertLessEqual(float(image[:, :, 3].max()), 0.151)

    def test_chart_renders_png_with_watermark(self):
        rng = np.random.default_rng(7)
        n = 96
        dates = pd.date_range("2026-12-20", periods=n, freq="15min")
        close = 170 + np.cumsum(rng.normal(0.12, 1.1, n))
        open_ = close + rng.normal(0, 0.5, n)
        df = pd.DataFrame({
            "Open": open_,
            "High": np.maximum(open_, close) + rng.uniform(0.2, 1.2, n),
            "Low": np.minimum(open_, close) - rng.uniform(0.2, 1.2, n),
            "Close": close,
            "Volume": rng.uniform(800, 3000, n),
        }, index=dates)

        for has_volume in (True, False):
            buf = self.chart_service._create_chart_image(
                "SOL", df, "24H (15m)", has_volume)
            self.assertIsNotNone(buf)
            data = buf.getvalue()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertGreater(len(data), 20_000)


if __name__ == "__main__":
    unittest.main()
