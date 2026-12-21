# tests/test_inline_prices.py
"""Offline tests format inline mode harga live."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_inline():
    for name in ("bot", "bot.services", "bot.utils"):
        pkg = types.ModuleType(name)
        pkg.__path__ = []
        sys.modules[name] = pkg
    for name, rel in (("bot.utils.formatters", "bot/utils/formatters.py"),
                      ("bot.services.inline_prices",
                       "bot/services/inline_prices.py")):
        spec = importlib.util.spec_from_file_location(name, ROOT / rel)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules["bot.services.inline_prices"]


SOL = {"id": "solana", "name": "Solana", "symbol": "SOL"}
INFO = {"usd": 210.45, "idr": 3_400_000, "usd_24h_change": 8.42}


class TestInlinePrices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inline = _load_inline()

    def test_parse_query(self):
        parse = self.inline.parse_inline_query
        self.assertEqual(parse("sol"), (1.0, "sol"))
        self.assertEqual(parse("2.5 eth"), (2.5, "eth"))
        self.assertEqual(parse("50rb sol"), (50000.0, "sol"))
        self.assertEqual(parse("1,5 btc"), (1.5, "btc"))
        self.assertEqual(parse(""), (1.0, ""))

    def test_title_and_message_live_price(self):
        title = self.inline.inline_title(SOL, INFO)
        self.assertIn("SOL", title)
        self.assertIn("$210.45", title)
        self.assertIn("+8.42%", title)

        message = self.inline.inline_message(SOL, INFO, amount=2)
        self.assertIn("Solana (SOL)", message)
        self.assertIn("$420.90", message)
        self.assertIn("via CekRego", message)

    def test_missing_price_is_graceful(self):
        self.assertIn("Solana", self.inline.inline_title(SOL, {}))
        self.assertIn("belum tersedia", self.inline.inline_message(SOL, {}))


if __name__ == "__main__":
    unittest.main()
