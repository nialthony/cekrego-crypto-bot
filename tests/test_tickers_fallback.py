# tests/test_tickers_fallback.py
"""Offline tests fallback tickers CoinGecko untuk plan Demo.

Mulai 20 Jan 2027 coins/{id}/tickers hanya untuk Analyst plan ke atas;
plan di bawahnya tetap dapat top 100 tickers dari coins/{id}. Guard:
- Jalur normal tidak berubah: multi-halaman + dedup + cache, tanpa
  menyentuh endpoint fallback.
- Endpoint tickers ditolak (get_json None, mis. 401/403 plan) atau
  membalas payload error: fallback ke coins/{id} tickers=true.
- Tickers kosong yang sah bukan kegagalan: tidak fallback.
- Gagal di halaman lanjutan: data terkumpul dipakai, tidak fallback.
- Fallback ikut gagal: hasil kosong dan tidak di-cache.
"""
import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_coingecko():
    # Test lain bisa lebih dulu memasang stub config/aiohttp seadanya di
    # sys.modules; lengkapi atribut yang dibutuhkan coingecko.py supaya
    # loader ini tetap jalan apa pun urutan discover-nya.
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
        "coingecko_tickers_under_test", ROOT / "bot/services/coingecko.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ticker(market, target="USDT", url=None):
    return {
        "market": {"identifier": market, "name": market.title()},
        "target": target,
        "trade_url": url or f"https://example.com/{market}/{target}",
    }


class TestTickersFallback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cg = _load_coingecko()

    def setUp(self):
        self.cg.TICKERS_CACHE.clear()
        self._orig_get_json = self.cg.get_json
        self.calls = []

    def tearDown(self):
        self.cg.get_json = self._orig_get_json
        self.cg.TICKERS_CACHE.clear()

    def _install(self, handler):
        async def fake_get_json(endpoint, params=None):
            self.calls.append((endpoint, params))
            return handler(endpoint, params)
        self.cg.get_json = fake_get_json

    def test_normal_multipage_dedup_and_cache_no_fallback(self):
        page1 = [_ticker(f"ex{i}") for i in range(100)]
        page2 = [_ticker("ex0"), _ticker("ex100")]  # satu duplikat

        def handler(endpoint, params):
            self.assertEqual(endpoint, "coins/solana/tickers")
            return {"tickers": page1 if params["page"] == 1 else page2}

        self._install(handler)
        result = asyncio.run(self.cg.get_coin_tickers("solana"))
        self.assertEqual(len(result), 101)
        self.assertEqual(len(self.calls), 2)

        # Panggilan kedua dilayani cache, tanpa fetch baru.
        again = asyncio.run(self.cg.get_coin_tickers("solana"))
        self.assertEqual(again, result)
        self.assertEqual(len(self.calls), 2)

    def test_rejected_tickers_endpoint_falls_back_to_coin_top100(self):
        fallback = [_ticker("binance"), _ticker("okx")]

        def handler(endpoint, params):
            if endpoint == "coins/solana/tickers":
                return None  # 401/403 plan: get_json mengembalikan None
            self.assertEqual(endpoint, "coins/solana")
            self.assertEqual(params["tickers"], "true")
            return {"id": "solana", "tickers": fallback}

        self._install(handler)
        result = asyncio.run(self.cg.get_coin_tickers("solana"))
        self.assertEqual(result, fallback)
        self.assertEqual(
            [c[0] for c in self.calls],
            ["coins/solana/tickers", "coins/solana"])

        # Hasil fallback ikut ter-cache 180 detik.
        again = asyncio.run(self.cg.get_coin_tickers("solana"))
        self.assertEqual(again, fallback)
        self.assertEqual(len(self.calls), 2)

    def test_error_payload_falls_back(self):
        def handler(endpoint, params):
            if endpoint.endswith("/tickers"):
                return {"status": {"error_code": 403,
                                   "error_message": "plan access"}}
            return {"tickers": [_ticker("binance")]}

        self._install(handler)
        result = asyncio.run(self.cg.get_coin_tickers("solana"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.calls[-1][0], "coins/solana")

    def test_legit_empty_tickers_no_fallback(self):
        self._install(lambda endpoint, params: {"tickers": []})
        result = asyncio.run(self.cg.get_coin_tickers("solana"))
        self.assertEqual(result, [])
        self.assertEqual(len(self.calls), 1)

    def test_later_page_failure_keeps_collected_no_fallback(self):
        page1 = [_ticker(f"ex{i}") for i in range(100)]

        def handler(endpoint, params):
            self.assertEqual(endpoint, "coins/solana/tickers")
            return {"tickers": page1} if params["page"] == 1 else None

        self._install(handler)
        result = asyncio.run(self.cg.get_coin_tickers("solana"))
        self.assertEqual(len(result), 100)
        self.assertEqual(len(self.calls), 2)

    def test_fallback_also_fails_empty_and_not_cached(self):
        self._install(lambda endpoint, params: None)
        result = asyncio.run(self.cg.get_coin_tickers("solana"))
        self.assertEqual(result, [])
        self.assertNotIn("solana", self.cg.TICKERS_CACHE)

        # Tidak ter-cache: panggilan berikutnya mencoba lagi.
        asyncio.run(self.cg.get_coin_tickers("solana"))
        self.assertEqual(len(self.calls), 4)


if __name__ == "__main__":
    unittest.main()
