# tests/test_signal_card.py
"""Offline tests untuk kartu gambar /ai dan /signals.

Fokusnya identitas brand: renderer harus memakai logo resmi Radar Falcon
Shield dari assets/logo, bukan monogram program lama, dan tetap bisa render
untuk sinyal LONG/SHORT/WAIT tanpa network.
"""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_signal_card():
    spec = importlib.util.spec_from_file_location(
        "signal_card", ROOT / "bot" / "services" / "signal_card.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


signal_card = _load_signal_card()


@unittest.skipUnless(signal_card.HAS_MPL, "matplotlib tidak terinstall")
class TestSignalCardBrand(unittest.TestCase):
    def test_uses_official_logo_and_brand_palette(self):
        self.assertEqual(signal_card.BG, "#0B0F17")
        self.assertEqual(signal_card.EMERALD, "#14F195")
        self.assertEqual(signal_card.CYAN, "#00D4FF")
        self.assertEqual(signal_card.FG, "#F8FAFC")

        candidates = signal_card._logo_candidates()
        self.assertTrue(any(path.is_file() for path in candidates))
        self.assertIsNotNone(signal_card._load_logo())

    def test_renders_ai_card_png(self):
        card = {
            "header": "AI MARKET SNIPER",
            "coin": "Solana",
            "symbol": "SOL",
            "price": "182.45",
            "change_pct": 4.28,
            "signal": "LONG",
            "rows": [("ENTRY", "$178.20 - $182.50"),
                     ("TAKE PROFIT", "$196.80"),
                     ("STOP LOSS", "$171.40"),
                     ("RISK / TRADE", "1.0%")],
            "bars": [("CONFIDENCE", 78), ("SETUP QUALITY", 84)],
            "meta": [("BIAS", "BULLISH"), ("RSI", "61.4"),
                     ("RISK", "MEDIUM 4/10"), ("RRR", "1.65"),
                     ("TECH", "LONG L4/S1"), ("24H", "+4.28%")],
            "reasoning": "Struktur higher-high masih utuh dan volume naik.",
            "news": "Sentimen ekosistem Solana positif.",
            "footer": "AI Prediction based on Tech+Fund data. DYOR.",
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "ai-card.png")
            self.assertEqual(signal_card.render_signal_card(card, out), out)
            with open(out, "rb") as fh:
                self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
            self.assertGreater(os.path.getsize(out), 20_000)

    def test_renders_short_and_wait_without_optional_sections(self):
        for signal in ("SHORT", "WAIT"):
            card = {
                "header": "X70 QUANT SIGNAL",
                "coin": "BTC",
                "symbol": "BTC",
                "price": "$97,000.00",
                "change_pct": None,
                "signal": signal,
                "rows": [("ENTRY", "$97,000.00")],
                "bars": [("CONFIDENCE", 55)],
                "meta": [("R/R", "1:1.8")],
                "reasoning": "",
                "news": "",
                "footer": "NFA. DYOR.",
            }
            with tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, f"{signal.lower()}.png")
                self.assertEqual(
                    signal_card.render_signal_card(card, out), out)


if __name__ == "__main__":
    unittest.main()
