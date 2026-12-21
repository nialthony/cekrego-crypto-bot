# tests/test_futures_data.py
"""Offline tests funding/OI dengan fetch palsu."""
import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_futures():
    for name in ("bot", "bot.services"):
        pkg = types.ModuleType(name)
        pkg.__path__ = []
        sys.modules[name] = pkg
    spec = importlib.util.spec_from_file_location(
        "bot.services.futures_data", ROOT / "bot/services/futures_data.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestFuturesData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.futures = _load_futures()

    def test_normalize_and_sentiment(self):
        f = self.futures
        self.assertEqual(f.normalize_symbol("sol"), "SOL")
        self.assertEqual(f.normalize_symbol("SOLUSDT"), "SOL")
        self.assertEqual(f.normalize_symbol("btc-usdt"), "BTC")
        self.assertIn("crowded long", f.funding_sentiment(0.08))
        self.assertIn("crowded short", f.funding_sentiment(-0.08))
        self.assertEqual(f.funding_sentiment(0.001), "netral")

    def test_collect_and_cache(self):
        calls = []

        async def fake_fetch(url, params):
            calls.append(url)
            if url.endswith("premiumIndex"):
                return {"symbol": "SOLUSDT", "markPrice": "210.45",
                        "lastFundingRate": "0.00042",
                        "nextFundingTime": 1767225600000}
            if url.endswith("openInterest"):
                return {"symbol": "SOLUSDT", "openInterest": "1234567"}
            return [{"longAccount": "0.62", "shortAccount": "0.38"}]

        async def run():
            data = await self.futures.get_futures_data(
                "sol", fetch_json=fake_fetch)
            self.assertEqual(data["symbol"], "SOL")
            self.assertAlmostEqual(data["funding_rate_pct"], 0.042)
            self.assertAlmostEqual(
                data["open_interest_usd"], 1234567 * 210.45)
            self.assertAlmostEqual(data["long_ratio"], 0.62)
            # Panggilan kedua kena cache, tidak fetch lagi.
            again = await self.futures.get_futures_data(
                "SOLUSDT", fetch_json=fake_fetch)
            self.assertEqual(again, data)
            self.assertEqual(len(calls), 3)
        asyncio.run(run())

    def test_unknown_symbol(self):
        async def fake_fetch(url, params):
            return {"code": -1121, "msg": "Invalid symbol."}
        result = asyncio.run(self.futures.get_futures_data(
            "tidakada", fetch_json=fake_fetch))
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
