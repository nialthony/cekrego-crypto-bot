# tests/test_pnl_card.py
"""Offline tests kartu share PnL/journal.

Kartu ini harus memakai identitas brand yang sama dengan /ai: logo resmi
Radar Falcon Shield + palet emerald/cyan/obsidian dari brand_card, bukan
aksen kuning lama.
"""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


brand_card = _load("brand_card", "bot/services/brand_card.py")
pnl_card = _load("pnl_card", "bot/services/pnl_card.py")


@unittest.skipUnless(pnl_card.HAS_MPL, "matplotlib tidak terinstall")
class TestPnlCardBrand(unittest.TestCase):
    def test_shares_brand_identity_with_signal_card(self):
        self.assertEqual(pnl_card.BG, "#0B0F17")
        self.assertEqual(pnl_card.EMERALD, "#14F195")
        self.assertEqual(pnl_card.CYAN, "#00D4FF")
        self.assertEqual(pnl_card.FG, "#F8FAFC")
        self.assertNotEqual(pnl_card.ACCENT, "#F0B90B")
        self.assertIsNotNone(brand_card.load_logo())

    def test_subtitle_keeps_trader_name(self):
        self.assertEqual(
            pnl_card._subtitle("CEKREGO // KEJANZ"),
            "TRADE JOURNAL // KEJANZ")
        self.assertEqual(
            pnl_card._subtitle("CEKREGO // TRADE JOURNAL"),
            "TRADE JOURNAL")

    def test_renders_positive_negative_and_empty_journal(self):
        cases = [
            {
                "pnl_usdt": 1284.56, "pnl_today_usdt": 186.20,
                "win_rate": 63.6, "closed": 44, "wins": 28, "open": 3,
                "trades_today": 4,
                "last": [
                    {"symbol": "SOL-USDT-SWAP", "side": "long",
                     "status": "closed", "pnl_usdt": 142.80},
                    {"symbol": "BTC-USDT-SWAP", "side": "short",
                     "status": "open", "pnl_usdt": None},
                ],
            },
            {
                "pnl_usdt": -320.10, "pnl_today_usdt": -75.00,
                "win_rate": 41.7, "closed": 12, "wins": 5, "open": 1,
                "trades_today": 2,
                "last": [
                    {"symbol": "ETH-USDT-SWAP", "side": "short",
                     "status": "closed", "pnl_usdt": -75.00},
                ],
            },
            {"pnl_usdt": 0, "pnl_today_usdt": 0, "win_rate": 0,
             "closed": 0, "wins": 0, "open": 0, "last": []},
        ]
        for stats in cases:
            with tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, "pnl-card.png")
                self.assertEqual(
                    pnl_card.render_pnl_card(
                        stats, out, title="CEKREGO // KEJANZ"),
                    out)
                with open(out, "rb") as fh:
                    self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
                self.assertGreater(os.path.getsize(out), 20_000)


if __name__ == "__main__":
    unittest.main()
