"""Nama env AI_* baru harus didahulukan, OPENROUTER_* lama jadi fallback.

Guard untuk rename variabel provider: .env lama di server (OPENROUTER_*)
tidak boleh langsung rusak, dan .env baru (AI_*) harus menang bila
keduanya terisi.
"""
import os
import sys
import types
import unittest
from unittest.mock import patch

# config.py butuh token Telegram dan python-dotenv; stub keduanya supaya
# test ini jalan tanpa .env asli dan tanpa dependensi tambahan.
os.environ.setdefault("TELEGRAM_API_TOKEN", "test-token")
sys.modules.setdefault("dotenv", types.SimpleNamespace(load_dotenv=lambda *a, **k: None))

import config  # noqa: E402


class EnvFirstTests(unittest.TestCase):
    def test_new_name_wins_over_legacy(self):
        env = {"AI_API_KEY": "sk-new", "OPENROUTER_API_KEY": "sk-old"}
        with patch.dict(os.environ, env, clear=False):
            self.assertEqual(
                config._env_first("AI_API_KEY", "OPENROUTER_API_KEY"), "sk-new")

    def test_legacy_name_is_fallback(self):
        env = {"OPENROUTER_BASE_URL": "https://hollowapi.cv/v1/chat/completions"}
        with patch.dict(os.environ, env, clear=False):
            os.environ.pop("AI_BASE_URL", None)
            self.assertEqual(
                config._env_first("AI_BASE_URL", "OPENROUTER_BASE_URL",
                                  default="https://openrouter.ai/api/v1/chat/completions"),
                "https://hollowapi.cv/v1/chat/completions")

    def test_blank_new_name_falls_through_to_legacy(self):
        env = {"AI_MODEL": "   ", "OPENROUTER_MODEL": "gpt-6.1-sol"}
        with patch.dict(os.environ, env, clear=False):
            self.assertEqual(
                config._env_first("AI_MODEL", "OPENROUTER_MODEL",
                                  default="nvidia/nemotron-3-ultra-550b-a55b"),
                "gpt-6.1-sol")

    def test_default_when_nothing_set(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AI_BASE_URL", None)
            os.environ.pop("OPENROUTER_BASE_URL", None)
            self.assertEqual(
                config._env_first("AI_BASE_URL", "OPENROUTER_BASE_URL",
                                  default="https://openrouter.ai/api/v1/chat/completions"),
                "https://openrouter.ai/api/v1/chat/completions")

    def test_legacy_aliases_mirror_new_names(self):
        self.assertEqual(config.OPENROUTER_API_KEY, config.AI_API_KEY)
        self.assertEqual(config.OPENROUTER_MODEL, config.AI_MODEL)
        self.assertEqual(config.OPENROUTER_BASE_URL, config.AI_BASE_URL)


if __name__ == "__main__":
    unittest.main()
