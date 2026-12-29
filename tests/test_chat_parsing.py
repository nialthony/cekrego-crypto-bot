"""Parsing respons chat-completions harus tahan bentuk gateway non-OpenRouter.

Regresi: setelah ganti provider ke Hollow, log menunjukkan
"'str' object has no attribute 'get'" karena error/content berbentuk string.
"""
import asyncio
import json
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
os.environ.setdefault("TELEGRAM_API_TOKEN", "123456:dummy")

# Shim dependensi berat supaya test jalan tanpa venv lengkap (pola test lain).
import types as _types
import importlib.util as _ilu

for _name in ("aiohttp", "google", "google.genai", "google.genai.types"):
    sys.modules.setdefault(_name, _types.ModuleType(_name))
sys.modules["aiohttp"].ClientTimeout = lambda **kw: None
sys.modules["google"].genai = sys.modules["google.genai"]
sys.modules["google.genai"].types = sys.modules["google.genai.types"]

_bot = _types.ModuleType("bot"); _bot.__path__ = []
_services = _types.ModuleType("bot.services"); _services.__path__ = []
_coingecko = _types.ModuleType("bot.services.coingecko")
_coingecko.get_json = None
_coingecko.init_session = None
sys.modules.update({"bot": _bot, "bot.services": _services,
                    "bot.services.coingecko": _coingecko})

_config = _types.ModuleType("config")
for _k in ("AI_API_KEY", "AI_MODEL", "AI_BASE_URL",
          "OPENROUTER_API_KEY", "OPENROUTER_MODEL", "OPENROUTER_BASE_URL",
           "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_MODEL_ASK",
           "GEMINI_ASK_PERSONA", "GEMINI_ASK_STYLE"):
    setattr(_config, _k, "test")
_config.GEMINI_ASK_TEMPERATURE = 0.6
_config.AI_REASONING_EFFORT = ""
sys.modules["config"] = _config

_spec = _ilu.spec_from_file_location(
    "bot.services.gemini_ai", os.path.join(ROOT, "bot/services/gemini_ai.py"))
gemini_ai = _ilu.module_from_spec(_spec)
sys.modules["bot.services.gemini_ai"] = gemini_ai
_spec.loader.exec_module(gemini_ai)
_extract_chat_text = gemini_ai._extract_chat_text
_chat_error_message = gemini_ai._chat_error_message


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
    def __init__(self, resp):
        self._resp = resp

    def post(self, *args, **kwargs):
        return self._resp


def call_with(resp):
    async def run():
        with patch.object(gemini_ai, "AI_API_KEY", "sk-test"), \
             patch.object(gemini_ai, "init_session",
                          new=AsyncMock(return_value=FakeSession(resp))):
            return await gemini_ai._call_ai_async(
                [{"role": "user", "content": "hi"}])
    return asyncio.run(run())


class ExtractTextTests(unittest.TestCase):
    def test_normal_openrouter_shape(self):
        data = {"choices": [{"message": {"content": "halo"}}]}
        self.assertEqual(_extract_chat_text(data), "halo")

    def test_content_list_of_parts(self):
        data = {"choices": [{"message": {"content": [
            {"type": "text", "text": "ha"}, {"type": "text", "text": "lo"}]}}]}
        self.assertEqual(_extract_chat_text(data), "halo")

    def test_data_string(self):
        self.assertEqual(_extract_chat_text("halo"), "halo")

    def test_unknown_shapes_return_none(self):
        for data in (None, 42, {}, {"choices": []}, {"choices": [42]},
                     {"choices": [{"message": {"content": ""}}]}):
            self.assertIsNone(_extract_chat_text(data), repr(data))

    def test_error_string_and_dict(self):
        self.assertEqual(_chat_error_message({"error": "kuota habis"}, 402),
                         "kuota habis")
        self.assertEqual(
            _chat_error_message({"error": {"message": "can only afford 100"}}, 402),
            "can only afford 100")
        self.assertEqual(_chat_error_message("server sibuk", 503), "server sibuk")
        self.assertEqual(_chat_error_message(None, 500), "HTTP 500")


class CallOpenRouterTests(unittest.TestCase):
    def test_success_normal(self):
        resp = FakeResp(200, {"choices": [{"message": {"content": "ok"}}]})
        self.assertEqual(call_with(resp), {"text": "ok", "sources": []})

    def test_success_content_list(self):
        resp = FakeResp(200, {"choices": [{"message": {"content": [
            {"type": "text", "text": "ok"}]}}]})
        self.assertEqual(call_with(resp)["text"], "ok")

    def test_error_string_no_crash(self):
        resp = FakeResp(401, {"error": "invalid api key"})
        self.assertIsNone(call_with(resp))

    def test_data_string_no_crash(self):
        self.assertIsNone(call_with(FakeResp(502, '"upstream error"')))
        self.assertEqual(call_with(FakeResp(200, '"halo"'))["text"], "halo")

    def test_non_json_body_no_crash(self):
        self.assertIsNone(call_with(FakeResp(503, "<html>bad gateway</html>")))


if __name__ == "__main__":
    unittest.main()
