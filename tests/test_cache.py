# tests/test_cache.py
"""Offline tests cache sat-set: single-flight + stale-while-revalidate.

- Request harga bersamaan untuk koin sama = satu panggilan API.
- Cache stale (60-300 dtk) langsung dikembalikan sambil refresh background.
- Sesudah 429, get_json cooldown dan tidak menghantam API.
- Trending ter-cache, tidak fetch ulang tiap command.
"""
import asyncio
import importlib.util
import sys
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_coingecko():
    # Test lain bisa lebih dulu memasang stub config seadanya di
    # sys.modules; lengkapi atribut yang dibutuhkan coingecko.py
    # supaya loader ini tetap jalan apa pun urutan discover-nya
    # (pola sama seperti test_tickers_fallback).
    config = sys.modules.get("config")
    if config is None:
        config = types.ModuleType("config")
        sys.modules["config"] = config
    if not hasattr(config, "COINGECKO_API_KEY"):
        config.COINGECKO_API_KEY = ""
    try:
        import aiohttp  # noqa: F401
    except ImportError:
        stub = types.ModuleType("aiohttp")
        stub.ClientSession = object
        stub.ClientTimeout = lambda **kw: None
        sys.modules["aiohttp"] = stub
    spec = importlib.util.spec_from_file_location(
        "coingecko_under_test", ROOT / "bot/services/coingecko.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestSatSetCache(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cg = _load_coingecko()

    def setUp(self):
        cg = self.cg
        cg.PRICE_CACHE.clear()
        cg.SEARCH_CACHE.clear()
        cg.TOP_COINS_CACHE.clear()
        cg.TRENDING_CACHE.update({"data": None, "time": 0})
        cg._inflight.clear()
        cg._cg_cooldown_until = 0.0
        self._orig_get_json = cg.get_json

    def tearDown(self):
        self.cg.get_json = self._orig_get_json
        self.cg._cg_cooldown_until = 0.0

    def test_concurrent_price_requests_share_one_fetch(self):
        cg = self.cg
        calls = []

        async def fake_get_json(endpoint, params=None):
            calls.append(endpoint)
            await asyncio.sleep(0.05)
            return {"solana": {"usd": 170.0}}

        cg.get_json = fake_get_json

        async def run():
            return await asyncio.gather(
                *(cg.get_price("solana") for _ in range(5)))

        results = asyncio.run(run())
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(r["solana"]["usd"] == 170.0 for r in results))

    def test_stale_price_returned_instantly_then_refreshed(self):
        cg = self.cg
        cg.PRICE_CACHE["solana_usd"] = {
            "data": {"solana": {"usd": 100.0}}, "time": time.time() - 120}

        async def fake_get_json(endpoint, params=None):
            await asyncio.sleep(0.05)
            return {"solana": {"usd": 170.0}}

        cg.get_json = fake_get_json

        async def run():
            first = await cg.get_price("solana")
            await asyncio.sleep(0.15)  # beri waktu refresh background
            second = await cg.get_price("solana")
            return first, second

        first, second = asyncio.run(run())
        self.assertEqual(first["solana"]["usd"], 100.0)   # stale, instan
        self.assertEqual(second["solana"]["usd"], 170.0)  # sudah ter-refresh

    def test_cooldown_blocks_api_calls_after_429(self):
        cg = self.cg
        cg._cg_cooldown_until = time.time() + 30
        result = asyncio.run(cg.get_json("simple/price", {"ids": "solana"}))
        self.assertIsNone(result)

    def test_trending_is_cached(self):
        cg = self.cg
        calls = []

        async def fake_get_json(endpoint, params=None):
            calls.append(endpoint)
            return {"coins": [{"item": {"symbol": "SOL"}}]}

        cg.get_json = fake_get_json

        async def run():
            first = await cg.get_trending()
            second = await cg.get_trending()
            return first, second

        first, second = asyncio.run(run())
        self.assertEqual(len(calls), 1)
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
