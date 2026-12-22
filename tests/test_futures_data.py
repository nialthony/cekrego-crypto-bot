# tests/test_futures_data.py
"""Offline tests funding/OI dengan fetch palsu (OKX utama, Binance fallback)."""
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


def _okx_ok(url, params):
    if url.endswith("public/funding-rate"):
        return {"code": "0", "data": [{
            "instId": "SOL-USDT-SWAP", "fundingRate": "0.00042",
            "nextFundingTime": "1767225600000"}]}
    if url.endswith("public/open-interest"):
        return {"code": "0", "data": [{
            "instId": "SOL-USDT-SWAP", "oi": "1234567",
            "oiCcy": "5900.5", "oiUsd": "259876543.21"}]}
    if url.endswith("public/mark-price"):
        return {"code": "0", "data": [{
            "instId": "SOL-USDT-SWAP", "markPx": "210.45"}]}
    if url.endswith("long-short-account-ratio"):
        return {"code": "0", "data": [["1767222000000", "1.5"],
                                        ["1767225600000", "1.6316"]]}
    return None


def _binance_ok(url, params):
    if url.endswith("premiumIndex"):
        return {"symbol": "ETHUSDT", "markPrice": "3200.5",
                "lastFundingRate": "-0.0001",
                "nextFundingTime": 1767225600000}
    if url.endswith("openInterest"):
        return {"symbol": "ETHUSDT", "openInterest": "500000"}
    return [{"longAccount": "0.45", "shortAccount": "0.55"}]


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

    def test_okx_primary_and_cache(self):
        calls = []

        async def fake_fetch(url, params):
            calls.append(url)
            self.assertIn("okx.com", url)
            return _okx_ok(url, params)

        async def run():
            data = await self.futures.get_futures_data(
                "sol", fetch_json=fake_fetch)
            self.assertEqual(data["symbol"], "SOL")
            self.assertEqual(data["source"], "OKX")
            self.assertAlmostEqual(data["funding_rate_pct"], 0.042)
            self.assertAlmostEqual(data["mark_price"], 210.45)
            self.assertAlmostEqual(data["open_interest_usd"], 259876543.21)
            self.assertAlmostEqual(data["long_ratio"], 0.62, places=2)
            self.assertEqual(data["next_funding_time"], 1767225600000)
            # Panggilan kedua kena cache, tidak fetch lagi.
            again = await self.futures.get_futures_data(
                "SOLUSDT", fetch_json=fake_fetch)
            self.assertEqual(again, data)
            self.assertEqual(len(calls), 4)
        asyncio.run(run())

    def test_fallback_binance_when_okx_fails(self):
        async def fake_fetch(url, params):
            if "okx.com" in url:
                return None  # mis. HTTP 451/500 dari OKX
            return _binance_ok(url, params)

        data = asyncio.run(self.futures.get_futures_data(
            "eth", fetch_json=fake_fetch))
        self.assertEqual(data["source"], "Binance")
        self.assertAlmostEqual(data["funding_rate_pct"], -0.01)
        self.assertAlmostEqual(data["open_interest_usd"], 500000 * 3200.5)
        self.assertAlmostEqual(data["long_ratio"], 0.45)

    def test_both_fail_returns_none(self):
        async def fake_fetch(url, params):
            if "okx.com" in url:
                return {"code": "51001", "msg": "Instrument ID does not exist",
                        "data": []}
            return {"code": -1121, "msg": "Invalid symbol."}
        result = asyncio.run(self.futures.get_futures_data(
            "tidakada", fetch_json=fake_fetch))
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
