# tests/test_ai_daytrade.py
"""Offline tests: /ai setup dari mesin day-trade (evaluate + merge).

Fixture candle sintetis deterministik, tanpa network: hari sesi 00:00 UTC,
3 bar opening range 100-110, lalu skenario break/waiting/fakeout/stale.
"""
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Shim package bot.trading supaya relative import di ai_setup jalan
# tanpa menarik bot/__init__ (numpy/pandas/aiogram).
_pkg = types.ModuleType("bot.trading")
_pkg.__path__ = [str(ROOT / "bot" / "trading")]
sys.modules.setdefault("bot", types.ModuleType("bot"))
sys.modules["bot.trading"] = _pkg
_load("bot.trading.scanner", "bot/trading/scanner.py")
_load("bot.trading.entry", "bot/trading/entry.py")
_load("bot.trading.exitplan", "bot/trading/exitplan.py")
ai_setup = _load("bot.trading.ai_setup", "bot/trading/ai_setup.py")

DAY0 = 86_400_000 * 20_833  # align exact ke 00:00 UTC
BAR = 5 * 60 * 1000


def make_candles(closes_after_range):
    """3 bar range 100-110 lalu close-close sesudahnya (h/l = close +/-1)."""
    candles = []
    for i in range(3):
        candles.append((DAY0 + i * BAR, 105.0, 110.0, 100.0, 105.0))
    for j, c in enumerate(closes_after_range):
        candles.append((DAY0 + (3 + j) * BAR, c, c + 1, c - 1, c))
    # padding candle netral di depan hari sebelumnya tidak perlu:
    # evaluate hanya butuh >=20 candle total
    while len(candles) < 24:
        candles.insert(0, (candles[0][0] - BAR, 105.0, 106.0, 104.0, 105.0))
    return candles


AI_LONG = {"action": "LONG", "entry": 111, "stopLoss": 108,
           "takeProfit": 117, "rrr": 2.0, "confidence": 80,
           "setup_quality": 70, "reasoning": "Momentum bagus.",
           "position_risk_pct": "1.0", "risk_score": 4,
           "risk_label": "MED"}


class TestEvaluate(unittest.TestCase):
    def test_long_triggered_fresh(self):
        candles = make_candles([105, 106, 112, 113])  # break, masih di atas
        eng = ai_setup.evaluate_daytrade(candles, "SOLUSDT")
        self.assertEqual(eng["state"], "triggered")
        self.assertEqual(eng["side"], "long")
        self.assertEqual(eng["entry"], 113)
        self.assertEqual(eng["stop"], 105)          # midpoint range
        self.assertEqual(eng["target"], 121)        # entry + 1R (8)
        self.assertEqual(eng["rr"], 1.0)
        self.assertGreaterEqual(eng["score"], 70)

    def test_short_triggered_fresh(self):
        candles = make_candles([104, 98, 97])       # breakdown di bawah 100
        eng = ai_setup.evaluate_daytrade(candles, "SOLUSDT")
        self.assertEqual(eng["state"], "triggered")
        self.assertEqual(eng["side"], "short")
        self.assertEqual(eng["entry"], 97)
        self.assertEqual(eng["stop"], 105)
        self.assertEqual(eng["target"], 89)

    def test_waiting_inside_range(self):
        candles = make_candles([105, 108, 102, 107])
        eng = ai_setup.evaluate_daytrade(candles, "SOLUSDT")
        self.assertEqual(eng["state"], "waiting")
        self.assertIsNone(eng["entry"])

    def test_fakeout_invalid(self):
        candles = make_candles([112, 113, 106])     # break lalu balik masuk
        eng = ai_setup.evaluate_daytrade(candles, "SOLUSDT")
        self.assertEqual(eng["state"], "invalid")

    def test_stale_old_breakout(self):
        # break di bar pertama setelah range, lalu 15 bar bertahan di atas
        candles = make_candles([112] + [113] * 15)
        eng = ai_setup.evaluate_daytrade(candles, "SOLUSDT")
        self.assertEqual(eng["state"], "stale")
        self.assertGreater(eng["bars_since_trigger"], 12)

    def test_chasing_too_far(self):
        candles = make_candles([112, 125])          # lari >1x lebar range
        eng = ai_setup.evaluate_daytrade(candles, "SOLUSDT")
        self.assertEqual(eng["state"], "stale")

    def test_not_enough_data_fallback(self):
        self.assertIsNone(ai_setup.evaluate_daytrade([], "SOLUSDT"))
        self.assertIsNone(ai_setup.evaluate_daytrade(
            make_candles([112])[:10], "SOLUSDT"))


class TestMerge(unittest.TestCase):
    def test_engine_none_keeps_ai(self):
        out = ai_setup.merge_ai_with_engine(dict(AI_LONG), None)
        self.assertEqual(out["setup_source"], "AI")
        self.assertEqual(out["signal"]["entry"], 111)

    def test_triggered_overrides_numbers_keeps_narrative(self):
        eng = ai_setup.evaluate_daytrade(
            make_candles([105, 112, 113]), "SOLUSDT")
        out = ai_setup.merge_ai_with_engine(dict(AI_LONG), eng)
        sig = out["signal"]
        self.assertEqual(out["setup_source"], "mesin day-trade OKX")
        self.assertEqual(sig["action"], "LONG")
        self.assertEqual(sig["entry"], 113)         # mesin, bukan AI 111
        self.assertEqual(sig["stopLoss"], 105)
        self.assertEqual(sig["takeProfit"], 121)
        self.assertIn("Momentum bagus.", sig["reasoning"])
        self.assertIn("searah", sig["reasoning"])

    def test_engine_wait_forces_wait(self):
        eng = ai_setup.evaluate_daytrade(
            make_candles([105, 108, 102]), "SOLUSDT")
        out = ai_setup.merge_ai_with_engine(dict(AI_LONG), eng)
        sig = out["signal"]
        self.assertEqual(sig["action"], "WAIT")
        self.assertEqual(sig["entry"], "N/A")
        self.assertEqual(sig["rrr"], "N/A")
        self.assertIn("Bias AI: LONG", sig["reasoning"])
        self.assertIn("opening range", sig["reasoning"])

    def test_conflicting_ai_noted(self):
        eng = ai_setup.evaluate_daytrade(
            make_candles([98, 97]), "SOLUSDT")      # mesin SHORT
        out = ai_setup.merge_ai_with_engine(dict(AI_LONG), eng)
        self.assertEqual(out["signal"]["action"], "SHORT")
        self.assertIn("berlawanan", out["signal"]["reasoning"])


if __name__ == "__main__":
    unittest.main()
