# tests/test_ai_reasoning.py
"""Offline tests penguatan reasoning /ai (batch 1+2+3+4).

- Skor confluence deterministik dari MTF + indikator + futures.
- Prompt menerima change_24h/volume (key mismatch lama), Fear&Greed,
  sentimen, stochastic, Bollinger, tabel MTF, funding, confluence.
- Validasi geometri entry/SL/TP + RRR di _refine_ai_signal.
- Fallback MTF bila simbol tidak ada / fetch gagal.
Tanpa network; dependensi berat di-shim seperti pola test lain.
"""
import asyncio
import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("TELEGRAM_API_TOKEN", "123456:dummy")


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# --- shim package bot.* supaya tidak menarik __init__ berat ---
_bot = types.ModuleType("bot"); _bot.__path__ = [str(ROOT / "bot")]
_services = types.ModuleType("bot.services")
_services.__path__ = [str(ROOT / "bot" / "services")]
_handlers = types.ModuleType("bot.handlers")
_handlers.__path__ = [str(ROOT / "bot" / "handlers")]
sys.modules.update({"bot": _bot, "bot.services": _services,
                    "bot.handlers": _handlers})

ai_reasoning = _load("bot.services.ai_reasoning",
                     "bot/services/ai_reasoning.py")

# futures_data murni stdlib, aman dimuat asli (dipakai format block).
_load("bot.services.futures_data", "bot/services/futures_data.py")

# daytrade_setup menarik config + okx; stub okx_symbol-nya saja,
# dipasang sementara saat fetch test (patch.dict) supaya tidak
# meracuni sys.modules untuk test lain di suite yang sama.
_daytrade = types.ModuleType("bot.services.daytrade_setup")
_daytrade.okx_symbol = lambda s: (s.strip().upper() + "USDT"
                                  if s and s.strip().isalnum() else None)


def make_candles(start=100.0, step=0.5, n=120, vol=1000.0, last_vol=None):
    candles = []
    price = start
    for i in range(n):
        v = last_vol if (last_vol is not None and i == n - 1) else vol
        candles.append((i * 900_000, price, price + 0.4, price - 0.4,
                        price + step, v))
        price += step
    return candles


BULL_TECH = {"macd_hist": 0.5, "stoch_k": 60, "stoch_d": 50,
             "bb_position": "Normal", "atr": 2.0, "last_price": 100.0}
BULL_MARKET = {"change_24h": 3.2, "sentiment_up": 72,
               "fng_index": "55 (Greed)"}


class TestSummarizeTimeframe(unittest.TestCase):
    def test_uptrend_and_rel_volume(self):
        tf = ai_reasoning.summarize_timeframe(
            make_candles(step=0.5, last_vol=3000.0))
        self.assertEqual(tf["trend"], "UPTREND")
        self.assertTrue(tf["above_ema50"])
        self.assertAlmostEqual(tf["rel_volume"], 3.0)
        self.assertGreater(tf["rsi"], 70)

    def test_downtrend(self):
        tf = ai_reasoning.summarize_timeframe(
            make_candles(start=200.0, step=-0.5))
        self.assertEqual(tf["trend"], "DOWNTREND")
        self.assertFalse(tf["above_ema50"])

    def test_too_few_candles_none(self):
        self.assertIsNone(ai_reasoning.summarize_timeframe(
            make_candles(n=10)))
        self.assertIsNone(ai_reasoning.summarize_timeframe([]))


class TestConfluence(unittest.TestCase):
    def _mtf(self, step):
        return {label: ai_reasoning.summarize_timeframe(
            make_candles(start=100.0 if step > 0 else 200.0, step=step,
                         last_vol=2000.0))
            for label in ("15m", "1H", "4H")}

    def test_bullish_confluence_long(self):
        # step moderat supaya RSI tidak ekstrem di semua TF
        mtf = {}
        for label in ("15m", "1H", "4H"):
            closes = [100 + i * 0.3 + (1.5 if i % 3 == 0 else -0.8)
                      for i in range(120)]
            candles = [(i * 900_000, c, c + 0.4, c - 0.4, c, 1000.0)
                       for i, c in enumerate(closes)]
            mtf[label] = ai_reasoning.summarize_timeframe(candles)
        score = ai_reasoning.score_confluence(
            mtf, BULL_TECH, BULL_MARKET,
            {"funding_rate_pct": 0.005, "long_ratio": 0.55})
        self.assertEqual(score["action"], "LONG")
        self.assertGreaterEqual(score["long_points"], 5)
        self.assertGreaterEqual(
            score["long_points"] - score["short_points"], 3)
        self.assertTrue(score["has_mtf"])

    def test_crowded_long_funding_adds_short_points(self):
        base = ai_reasoning.score_confluence(None, {}, {}, None)
        crowded = ai_reasoning.score_confluence(
            None, {}, {}, {"funding_rate_pct": 0.08, "long_ratio": 0.72})
        self.assertEqual(crowded["short_points"] - base["short_points"], 3)
        self.assertTrue(any("squeeze" in r for r in crowded["reasons"]))

    def test_no_data_is_wait_zero(self):
        score = ai_reasoning.score_confluence(None, {}, {}, None)
        self.assertEqual((score["long_points"], score["short_points"],
                          score["action"]), (0, 0, "WAIT"))
        self.assertEqual(score["tag"], "L0/S0")

    def test_conflict_is_wait(self):
        score = ai_reasoning.score_confluence(
            None, BULL_TECH,
            {"change_24h": -4.0, "sentiment_up": 30,
             "fng_index": "80 (Extreme Greed)"},
            {"funding_rate_pct": 0.02, "long_ratio": 0.6})
        self.assertEqual(score["action"], "WAIT")


class TestFetchFallback(unittest.TestCase):
    def test_invalid_symbol_none(self):
        with patch.dict(sys.modules,
                        {"bot.services.daytrade_setup": _daytrade}):
            result = asyncio.run(ai_reasoning.fetch_mtf_context("!!!"))
        self.assertIsNone(result)

    def test_fetch_failure_none_not_raise(self):
        class BoomClient:
            async def get_klines(self, *a, **kw):
                raise RuntimeError("network down")

            async def close(self):
                pass
        ai_reasoning._mtf_cache.clear()
        with patch.dict(sys.modules,
                        {"bot.services.daytrade_setup": _daytrade}):
            result = asyncio.run(ai_reasoning.fetch_mtf_context(
                "SOL", client=BoomClient()))
        self.assertIsNone(result)

    def test_fetch_success_and_cache(self):
        calls = {"n": 0}

        class FakeClient:
            async def get_klines(self, symbol, interval="5", limit=200,
                                 with_volume=False):
                calls["n"] += 1
                assert with_volume
                return make_candles(step=0.4)

            async def close(self):
                pass
        ai_reasoning._mtf_cache.clear()
        with patch.dict(sys.modules,
                        {"bot.services.daytrade_setup": _daytrade}):
            mtf = asyncio.run(ai_reasoning.fetch_mtf_context(
                "ETH", client=FakeClient()))
            again = asyncio.run(ai_reasoning.fetch_mtf_context(
                "ETH", client=FakeClient()))
        self.assertEqual(set(mtf), {"15m", "1H", "4H"})
        self.assertEqual(calls["n"], 3)
        self.assertEqual(calls["n"], 3)  # cache 60 detik
        self.assertEqual(again, mtf)


# --- prompt (gemini_ai) dengan shim dependensi ---
# Stub hanya bila dependensi asli tidak terpasang (di CI terpasang);
# jangan meracuni sys.modules untuk test sesudahnya.
try:
    import aiohttp  # noqa: F401
except ImportError:
    _aio = types.ModuleType("aiohttp")
    _aio.ClientTimeout = lambda **kw: None
    sys.modules["aiohttp"] = _aio
try:
    from google import genai  # noqa: F401
except ImportError:
    for _name in ("google", "google.genai", "google.genai.types"):
        sys.modules.setdefault(_name, types.ModuleType(_name))
    sys.modules["google"].genai = sys.modules["google.genai"]
    sys.modules["google.genai"].types = sys.modules["google.genai.types"]

_prior_modules = {k: sys.modules.get(k) for k in
                  ("config", "bot.services.coingecko", "bot.utils")}
_coingecko = types.ModuleType("bot.services.coingecko")
_coingecko.get_json = None
_coingecko.init_session = None
sys.modules["bot.services.coingecko"] = _coingecko

_config = types.ModuleType("config")
for _k in ("AI_API_KEY", "AI_MODEL", "AI_BASE_URL",
          "OPENROUTER_API_KEY", "OPENROUTER_MODEL", "OPENROUTER_BASE_URL",
           "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_MODEL_ASK",
           "GEMINI_ASK_PERSONA", "GEMINI_ASK_STYLE"):
    setattr(_config, _k, "test")
_config.GEMINI_ASK_TEMPERATURE = 0.6
_config.AI_REASONING_EFFORT = ""
sys.modules["config"] = _config

gemini_ai = _load("bot.services.gemini_ai", "bot/services/gemini_ai.py")


class TestPromptData(unittest.TestCase):
    def _prompt(self):
        captured = {}

        async def fake_call(messages, temperature=0.2, max_tokens=400,
                            reasoning_effort=""):
            captured["prompt"] = messages[-1]["content"]
            return {"text": '{"action":"WAIT"}', "sources": []}

        mtf = {label: ai_reasoning.summarize_timeframe(
            make_candles(step=0.4)) for label in ("15m", "1H", "4H")}
        futures = {"source": "OKX", "funding_rate_pct": 0.08,
                   "open_interest_usd": 123_000_000, "long_ratio": 0.72}
        market = {"price": 100.0, "change_24h": 3.25, "volume": 5_000_000,
                  "market_cap": 50_000_000, "high_24h": 105.0,
                  "low_24h": 95.0, "sentiment_up": 72,
                  "sentiment_down": 28, "fng_index": "55 (Greed)"}
        tech = {"close": 100.0, "rsi": 58.0, "ema_9": 101, "ema_21": 100,
                "ema_50": 99, "ema_200": 95, "macd": 1, "macd_signal": 0.5,
                "macd_hist": 0.5, "stoch_k": 63, "stoch_d": 55,
                "bb_upper": 108, "bb_lower": 92, "bb_position": "Normal",
                "atr": 2.0, "atr_pct": 2.0, "global_bias": "BULLISH",
                "trend": "UPTREND",
                "pivot": {"R1": 104, "S1": 96, "R2": 106, "S2": 94}}
        confluence = ai_reasoning.score_confluence(mtf, tech, market, futures)
        with patch.object(gemini_ai, "_call_ai_async", fake_call):
            asyncio.run(gemini_ai.get_gemini_analysis(
                "Solana", "SOL", market, tech, "Konsolidasi", 0.5,
                ai_context={"mtf": mtf, "futures": futures,
                            "confluence": confluence}))
        return captured["prompt"]

    def test_key_mismatch_fixed(self):
        prompt = self._prompt()
        self.assertIn("24h Change: 3.25%", prompt)
        self.assertIn("24h Volume USD: 5000000.00", prompt)
        self.assertIn("Volume/MarketCap: 10.00%", prompt)

    def test_wasted_data_now_in_prompt(self):
        prompt = self._prompt()
        for needle in ("24h High/Low: 105.000000 / 95.000000",
                       "72% up / 28% down",
                       "Fear & Greed Index: 55 (Greed)",
                       "Stochastic %K/%D: 63.0 / 55.0",
                       "Bollinger Bands: upper 108.000000"):
            self.assertIn(needle, prompt)

    def test_mtf_futures_confluence_blocks(self):
        prompt = self._prompt()
        for needle in ("MULTI-TIMEFRAME", "- 15m:", "- 1H:", "- 4H:",
                       "FUTURES CONTEXT", "crowded long",
                       "DETERMINISTIC CONFLUENCE SCORE", "verdict kode:"):
            self.assertIn(needle, prompt)


# --- geometri _refine_ai_signal ---
_utils = types.ModuleType("bot.utils")
_utils.escape_md = lambda s: str(s)
_utils._safe_float = lambda v, d=0.0: float(v) if v not in (None, "") else d
_utils._fit_cell = lambda s, w: str(s)[:w]
_utils._fmt_ago_short = lambda ts: "-"
sys.modules["bot.utils"] = _utils
ai_helpers = _load("bot.handlers.ai_helpers", "bot/handlers/ai_helpers.py")

# Kembalikan modul asli (atau ketiadaannya) supaya test lain di suite
# yang sama tidak mewarisi stub file ini.
for _k, _v in _prior_modules.items():
    if _v is None:
        sys.modules.pop(_k, None)
    else:
        sys.modules[_k] = _v

COIN = {"current_price": 100.0}
TECH = {"atr": 2.0, "last_price": 100.0,
        "summary": {"long_points": 9, "short_points": 2}}


class TestRefineGeometry(unittest.TestCase):
    def test_valid_long_rrr_recomputed(self):
        out = ai_helpers._refine_ai_signal(
            {"action": "LONG", "entry": 100, "takeProfit": 110,
             "stopLoss": 95, "rrr": 99, "reasoning": "ok"}, TECH, COIN)
        self.assertEqual(out["signal"]["action"], "LONG")
        self.assertEqual(out["signal"]["rrr"], 2.0)  # bukan 99 dari LLM
        self.assertEqual(out["tech_points"], "L9/S2")
        self.assertEqual(out["tech_action"], "LONG")

    def test_swapped_tp_sl_repaired(self):
        out = ai_helpers._refine_ai_signal(
            {"action": "LONG", "entry": 100, "takeProfit": 95,
             "stopLoss": 110, "reasoning": "ok"}, TECH, COIN)
        self.assertEqual(out["signal"]["action"], "LONG")
        self.assertEqual(out["signal"]["takeProfit"], 110)
        self.assertEqual(out["signal"]["stopLoss"], 95)

    def test_invalid_geometry_forced_wait(self):
        out = ai_helpers._refine_ai_signal(
            {"action": "LONG", "entry": 100, "takeProfit": 90,
             "stopLoss": 80, "reasoning": "ok"}, TECH, COIN)
        self.assertEqual(out["signal"]["action"], "WAIT")
        self.assertEqual(out["signal"]["entry"], "N/A")
        self.assertIn("geometri", out["signal"]["reasoning"])

    def test_low_rrr_forced_wait(self):
        out = ai_helpers._refine_ai_signal(
            {"action": "SHORT", "entry": 100, "takeProfit": 98,
             "stopLoss": 105, "reasoning": "ok"}, TECH, COIN)
        self.assertEqual(out["signal"]["action"], "WAIT")
        self.assertIn("RRR", out["signal"]["reasoning"])

    def test_far_entry_snapped_to_price(self):
        out = ai_helpers._refine_ai_signal(
            {"action": "LONG", "entry": 130, "takeProfit": 140,
             "stopLoss": 95, "reasoning": "ok"}, TECH, COIN)
        self.assertEqual(out["signal"]["entry"], 100.0)
        self.assertEqual(out["signal"]["action"], "LONG")

    def test_wait_levels_cleared(self):
        out = ai_helpers._refine_ai_signal(
            {"action": "WAIT", "entry": 100, "takeProfit": 110,
             "stopLoss": 95, "reasoning": "tunggu"}, TECH, COIN)
        self.assertEqual(out["signal"]["entry"], "N/A")
        self.assertEqual(out["signal"]["reasoning"], "tunggu")


if __name__ == "__main__":
    unittest.main()
