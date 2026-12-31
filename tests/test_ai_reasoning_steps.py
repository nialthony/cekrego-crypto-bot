"""Offline tests opsi 5+6+7 penguatan reasoning /ai.

5. Prompt reasoning bertahap (analysis_steps sebelum action).
6. reasoning_effort opsional via env: hanya terkirim bila diset,
   gateway yang menolak di-retry tanpanya.
7. News marketfeed diperingkat per koin (relevansi + recency),
   fallback generik bila tidak ada yang relevan.
Tanpa network; dependensi berat di-shim seperti pola test lain.
"""
import asyncio
import importlib.util
import json
import os
import sys
import time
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


for _name in ("aiohttp", "google", "google.genai", "google.genai.types",
              "telethon", "telethon.errors"):
    sys.modules.setdefault(_name, types.ModuleType(_name))
sys.modules["aiohttp"].ClientTimeout = lambda **kw: None
sys.modules["google"].genai = sys.modules["google.genai"]
sys.modules["google.genai"].types = sys.modules["google.genai.types"]
sys.modules["telethon"].TelegramClient = object
sys.modules["telethon"].events = types.ModuleType("events")
sys.modules["telethon.errors"].FloodWaitError = type(
    "FloodWaitError", (Exception,), {})

# Simpan modul asli supaya stub file ini bisa dikembalikan sesudah
# load; tanpa ini stub config (tanpa COINGECKO_API_KEY) meracuni
# test lain di suite yang sama, mis. test_cache.
_prior_modules = {k: sys.modules.get(k) for k in
                  ("config", "bot.services.coingecko", "bot.database")}

_bot = types.ModuleType("bot"); _bot.__path__ = [str(ROOT / "bot")]
_services = types.ModuleType("bot.services")
_services.__path__ = [str(ROOT / "bot" / "services")]
_coingecko = types.ModuleType("bot.services.coingecko")
_coingecko.get_json = None
_coingecko.init_session = None
_database = types.ModuleType("bot.database")
sys.modules.update({"bot": _bot, "bot.services": _services,
                    "bot.services.coingecko": _coingecko,
                    "bot.database": _database})

_config = types.ModuleType("config")
for _k in ("AI_API_KEY", "AI_MODEL", "AI_BASE_URL",
          "OPENROUTER_API_KEY", "OPENROUTER_MODEL", "OPENROUTER_BASE_URL",
           "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_MODEL_ASK",
           "GEMINI_ASK_PERSONA", "GEMINI_ASK_STYLE",
           "TELETHON_API_HASH", "TELETHON_SESSION_NAME",
           "TELETHON_CHANNELS", "MARKETFEED_CHANNELS"):
    setattr(_config, _k, "test")
_config.GEMINI_ASK_TEMPERATURE = 0.6
_config.AI_REASONING_EFFORT = ""
_config.TELETHON_API_ID = 0
_config.TELETHON_FETCH_LIMIT = 50
_config.TELETHON_POLL_SEC = 120
_config.TELETHON_ENABLED = True
_config.MARKETFEED_CONTEXT_MAX_ITEMS = 8
_config.MARKETFEED_CONTEXT_MAX_AGE_HOURS = 24
sys.modules["config"] = _config

gemini_ai = _load("bot.services.gemini_ai", "bot/services/gemini_ai.py")
telethon_feed = _load("bot.services.telethon_feed",
                      "bot/services/telethon_feed.py")

# Kembalikan modul asli (atau ketiadaannya) supaya test lain di suite
# yang sama tidak mewarisi stub file ini.
for _k, _v in _prior_modules.items():
    if _v is None:
        sys.modules.pop(_k, None)
    else:
        sys.modules[_k] = _v


class FakeResp:
    def __init__(self, status, body):
        self.status = status
        self._body = body if isinstance(body, str) else json.dumps(body)

    async def text(self):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    """Antrean respons; mencatat payload tiap POST."""
    def __init__(self, resps):
        self._resps = list(resps)
        self.payloads = []

    def post(self, *args, **kwargs):
        self.payloads.append(dict(kwargs.get("json") or {}))
        return self._resps.pop(0)


OK_BODY = {"choices": [{"message": {"content": '{"action":"WAIT"}'}}]}


def call_openrouter(resps, **kwargs):
    session = FakeSession(resps)

    async def run():
        with patch.object(gemini_ai, "AI_API_KEY", "sk-test"), \
             patch.object(gemini_ai, "init_session",
                          new=AsyncMock(return_value=session)):
            return await gemini_ai._call_ai_async(
                [{"role": "user", "content": "hi"}], **kwargs)
    return asyncio.run(run()), session


class TestReasoningEffort(unittest.TestCase):
    def test_not_sent_when_unset(self):
        res, session = call_openrouter([FakeResp(200, OK_BODY)])
        self.assertEqual(res["text"], '{"action":"WAIT"}')
        self.assertNotIn("reasoning_effort", session.payloads[0])

    def test_sent_when_set(self):
        res, session = call_openrouter(
            [FakeResp(200, OK_BODY)], reasoning_effort="high")
        self.assertEqual(session.payloads[0]["reasoning_effort"], "high")

    def test_invalid_value_not_sent(self):
        _, session = call_openrouter(
            [FakeResp(200, OK_BODY)], reasoning_effort="turbo")
        self.assertNotIn("reasoning_effort", session.payloads[0])

    def test_gateway_rejects_effort_retries_without(self):
        res, session = call_openrouter(
            [FakeResp(400, {"error": "unknown field reasoning_effort"}),
             FakeResp(200, OK_BODY)],
            reasoning_effort="high")
        self.assertEqual(res["text"], '{"action":"WAIT"}')
        self.assertEqual(len(session.payloads), 2)
        self.assertIn("reasoning_effort", session.payloads[0])
        self.assertNotIn("reasoning_effort", session.payloads[1])


class TestStructuredPrompt(unittest.TestCase):
    def _capture(self):
        captured = {}

        async def fake_call(messages, temperature=0.2, max_tokens=400,
                            reasoning_effort=""):
            captured["prompt"] = messages[-1]["content"]
            captured["max_tokens"] = max_tokens
            captured["reasoning_effort"] = reasoning_effort
            return {"text": '{"action":"WAIT"}', "sources": []}

        market = {"price": 100.0, "change_24h": 1.0, "volume": 1_000_000,
                  "market_cap": 10_000_000, "high_24h": 105.0,
                  "low_24h": 95.0, "sentiment_up": 60,
                  "sentiment_down": 40, "fng_index": "55 (Greed)"}
        tech = {"close": 100.0, "rsi": 55.0, "ema_9": 101, "ema_21": 100,
                "ema_50": 99, "ema_200": 95, "atr": 2.0, "atr_pct": 2.0,
                "pivot": {"R1": 104, "S1": 96, "R2": 106, "S2": 94}}
        with patch.object(gemini_ai, "_call_ai_async", fake_call), \
             patch.object(gemini_ai, "AI_API_KEY", "sk-test"), \
             patch.object(gemini_ai, "AI_REASONING_EFFORT", "medium"):
            asyncio.run(gemini_ai.get_gemini_analysis(
                "Solana", "SOL", market, tech, "Konsolidasi", 0.5,
                marketfeed_context="- [relevansi 3.0] $SOL ETF inflow"))
        return captured

    def test_analysis_steps_before_action(self):
        prompt = self._capture()["prompt"]
        self.assertIn('"analysis_steps"', prompt)
        for step in ("market_structure", "confluence", "risk", "verdict"):
            self.assertIn(step, prompt)
        # Langkah mikir muncul sebelum verdict action di skema output.
        self.assertLess(prompt.index('"analysis_steps"'),
                        prompt.index('"action"'))
        self.assertIn("reasoning <= 35 words", prompt)

    def test_max_tokens_and_effort_wired(self):
        captured = self._capture()
        self.assertEqual(captured["max_tokens"], 2000)
        self.assertEqual(captured["reasoning_effort"], "medium")

    def test_marketfeed_relevance_weighting_in_prompt(self):
        prompt = self._capture()["prompt"]
        self.assertIn("[relevansi", prompt)
        self.assertIn("macro context only", prompt)


class TestMarketfeedRelevance(unittest.TestCase):
    NOW = 1_800_000_000

    def score(self, text, symbol="SOL", name="Solana", age_hours=0):
        return telethon_feed.score_marketfeed_relevance(
            text, symbol, name, self.NOW - age_hours * 3600, now=self.NOW)

    def test_cashtag_and_name_score_high(self):
        self.assertGreaterEqual(self.score("$SOL ETF inflow besar"), 3.0)
        self.assertGreaterEqual(self.score("Solana upgrade mainnet"), 2.5)

    def test_generic_scores_zero(self):
        self.assertEqual(self.score("Fed holds rates, market flat"), 0.0)
        self.assertEqual(self.score(""), 0.0)

    def test_ambiguous_symbol_needs_cashtag_or_caps(self):
        # "sol" kata umum (matahari) tidak boleh jadi relevansi Solana.
        self.assertEqual(self.score("el sol sale por la manana"), 0.0)
        self.assertGreater(self.score("SOL breakout resistance"), 0.0)
        self.assertEqual(
            self.score("one more day of sideways", "ONE", "Harmony"), 0.0)

    def test_risk_keyword_boosts_relevant(self):
        plain = self.score("$SOL price action today")
        risky = self.score("$SOL exploit drains vault")
        self.assertGreater(risky, plain)

    def test_recency_decay(self):
        fresh = self.score("$SOL ETF inflow", age_hours=0)
        old = self.score("$SOL ETF inflow", age_hours=24)
        self.assertGreater(fresh, old)
        self.assertAlmostEqual(old, fresh / 3.0, places=2)

    def test_rank_relevant_first_generic_fills(self):
        rows = [
            {"text": "Fed holds rates", "date_ts": self.NOW},
            {"text": "$SOL ETF inflow", "date_ts": self.NOW - 3600},
            {"text": "Bitcoin dominance naik", "date_ts": self.NOW - 60},
        ]
        ranked = telethon_feed.rank_marketfeed_rows(
            rows, "SOL", "Solana", max_items=2, now=self.NOW)
        self.assertIn("$SOL", ranked[0][0]["text"])
        self.assertGreaterEqual(ranked[0][1], 1.0)
        self.assertLess(ranked[1][1], 1.0)

    def test_rank_fallback_generic_when_none_relevant(self):
        rows = [{"text": "Fed holds rates", "date_ts": self.NOW},
                {"text": "CPI in line", "date_ts": self.NOW - 60}]
        ranked = telethon_feed.rank_marketfeed_rows(
            rows, "SOL", "Solana", max_items=6, now=self.NOW)
        self.assertEqual(len(ranked), 2)
        self.assertTrue(all(s < 1.0 for _, s in ranked))

    def test_context_tags_and_pool(self):
        now = int(time.time())
        rows = [{"text": "Fed holds rates", "date_ts": now},
                {"text": "$SOL ETF inflow", "date_ts": now - 3600}]
        calls = {}

        async def fake_recent(limit, max_age_hours):
            calls["limit"] = limit
            return rows

        with patch.object(telethon_feed.database,
                          "get_market_feed_recent", fake_recent,
                          create=True):
            ctx = asyncio.run(telethon_feed.get_marketfeed_context(
                max_items=6, max_age_hours=24,
                symbol="SOL", coin_name="Solana"))
        self.assertGreater(calls["limit"], 6)  # pool lebih besar
        lines = ctx.splitlines()
        self.assertIn("relevansi", lines[0])
        self.assertIn("$SOL", lines[0])
        self.assertIn("umum", lines[1])


if __name__ == "__main__":
    unittest.main()
