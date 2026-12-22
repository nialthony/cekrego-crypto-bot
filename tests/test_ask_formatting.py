# tests/test_ask_formatting.py
"""Offline tests konversi markdown jawaban /ask -> Telegram MarkdownV2.

Regresi: jawaban AI tampil mentah ("### Judul", "---", "*ngejim*")
karena converter lama hanya menangani bullet dan **bold**.
"""
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_helpers():
    # Shim package supaya tidak menarik bot/__init__ (aiosqlite/aiogram).
    for name, rel in (("bot", "bot"), ("bot.handlers", "bot/handlers"),
                      ("bot.utils", "bot/utils")):
        pkg = types.ModuleType(name)
        pkg.__path__ = [str(ROOT / rel)]
        sys.modules[name] = pkg
    formatters = _load("bot.utils.formatters", "bot/utils/formatters.py")
    utils = sys.modules["bot.utils"]
    for attr in ("escape_md", "_safe_float", "_fit_cell", "_fmt_ago_short"):
        setattr(utils, attr, getattr(formatters, attr))
    return _load("bot.handlers.ai_helpers", "bot/handlers/ai_helpers.py")


helpers = _load_helpers()
build = helpers._build_ask_response_markdown


def convert(text, sources=None):
    return build({"text": text, "sources": sources or []})


SAMPLE_KEJANZ = """Perhitungan perkiraan biaya perjalanan pulang-pergi (PP) Batang – Klaten naik Suzuki Satria RU 120 (2-tak):

---

### 1. Estimasi Jarak Tempuh
 Sekali jalan: sekitar 150 – 165 km (tergantung rute, umumnya lewat jalur tengah: Batang – Sukorejo – Temanggung – Magelang – Klaten atau via Ambarawa/Boyolali).
 Total PP: sekitar 300 – 330 km.

---

### 2. Kebutuhan Bensin
 Konsumsi Satria RU 120: Rata-rata 1 liter untuk 22 – 25 km (kondisi mesin sehat dan rute antar-kota/berkelok nanjak).
 Total bensin PP: 320 km ÷ 23 km/L ≈ 14 – 15 Liter.
 Estimasi Biaya Bensin:
 Pakai Pertalite (Rp10.000/L): ~Rp140.000 – Rp150.000
 Pakai Pertamax (~Rp12.500/L): ~Rp175.000 – Rp190.000

### Ringkasan Total Budget
 Paket Ekonomis (Pertalite + oli standar): ± Rp180.000 – Rp200.000
 Paket Aman/Rekomendasi (Pertamax + oli menengah): ± Rp230.000 – Rp270.000

Catatan perjalanan:
Jalur via Sukorejo–Temanggung cukup banyak tanjakan dan tikungan. Pastikan setelan pompa oli samping tidak dicekik terlalu irit agar piston tidak rawan macet (*ngejim*), serta cek kampas rem sebelum berangkat."""


class TestAskFormattingSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = convert(SAMPLE_KEJANZ)

    def test_heading_becomes_bold_without_hashes(self):
        self.assertIn(r"*1\. Estimasi Jarak Tempuh*", self.out)
        self.assertIn(r"*2\. Kebutuhan Bensin*", self.out)
        self.assertIn("*Ringkasan Total Budget*", self.out)
        self.assertNotIn("###", self.out)

    def test_horizontal_rule_not_raw(self):
        self.assertNotIn("\n---", self.out)
        self.assertIn("─" * 12, self.out)

    def test_italic_rendered(self):
        self.assertIn("(_ngejim_)", self.out.replace(r"\(", "(").replace(r"\)", ")"))
        self.assertNotIn("*ngejim*", self.out)

    def test_plain_text_specials_escaped(self):
        self.assertIn(r"\(PP\)", self.out)
        self.assertIn(r"Rp10\.000/L", self.out)
        self.assertIn(r"~Rp140\.000".replace("~", r"\~"), self.out)
        self.assertIn(r"\+ oli standar", self.out)


class TestAskFormattingInline(unittest.TestCase):
    def test_bold_italic_strike(self):
        out = convert("Ini **tebal**, *miring*, _miring2_, ~~coret~~, __tebal2__.")
        self.assertIn("*tebal*", out)
        self.assertIn("_miring_", out)
        self.assertIn("_miring2_", out)
        self.assertIn("~coret~", out)
        self.assertIn("*tebal2*", out)
        self.assertTrue(out.endswith(r"\."))

    def test_bold_with_nested_italic(self):
        out = convert("**penting _banget_** sekali")
        self.assertIn("*penting _banget_*", out)

    def test_snake_case_and_multiplication_not_italic(self):
        out = convert("variabel snake_case_tetap dan 2 * 3 = 6")
        self.assertIn(r"snake\_case\_tetap", out)
        self.assertIn(r"2 \* 3 \= 6", out)

    def test_inline_code_preserved(self):
        out = convert("Jalankan `git pull origin main` lalu cek `a_b.c!`")
        self.assertIn("`git pull origin main`", out)
        self.assertIn("`a_b.c!`", out)

    def test_link_and_bare_url(self):
        out = convert(
            "Lihat [panduan resmi](https://example.com/a_b?x=1.5), "
            "atau https://example.com/path_(baru). Selesai!")
        self.assertIn("[panduan resmi](https://example.com/a_b?x=1.5)", out)
        self.assertIn(r"[https://example\.com/path\_\(baru\)]"
                      r"(https://example.com/path_(baru\))", out)
        self.assertTrue(out.endswith(r"Selesai\!"))

    def test_percent_and_exclamation(self):
        out = convert("Diskon 50% hari ini!")
        self.assertIn(r"50% hari ini\!", out)


class TestAskFormattingBlocks(unittest.TestCase):
    def test_numbered_list(self):
        out = convert("1. Pertama\n2. Kedua (penting)\n10) Kesepuluh")
        self.assertIn(r"1\. Pertama", out)
        self.assertIn(r"2\. Kedua \(penting\)", out)
        self.assertIn(r"10\. Kesepuluh", out)

    def test_bullet_blockquote_preserved(self):
        out = convert("- poin biasa\n* **Judul**: isi poin")
        self.assertIn("> poin biasa", out)
        self.assertIn("> *Judul*", out)
        self.assertIn("> isi poin", out)

    def test_checkbox(self):
        out = convert("- [ ] belum\n- [x] sudah")
        self.assertIn("> ☐ belum", out)
        self.assertIn("> ☑ sudah", out)

    def test_heading_levels_and_hr_variants(self):
        out = convert("# Besar\n## Sedang\n***\n___")
        self.assertIn("*Besar*", out)
        self.assertIn("*Sedang*", out)
        self.assertEqual(out.count("─" * 12), 2)
        self.assertNotIn("#", out)

    def test_fenced_code_block(self):
        out = convert("Contoh:\n```python\nprint('halo.dunia!')\nx = a_b * 2\n```\nSelesai.")
        self.assertIn("```python\nprint('halo.dunia!')\nx = a_b * 2\n```", out)
        self.assertIn(r"Selesai\.", out)

    def test_unclosed_fence_still_valid(self):
        out = convert("```\ncode tanpa penutup")
        self.assertTrue(out.endswith("```"))

    def test_table_becomes_monospace(self):
        out = convert(
            "| Koin | Harga |\n|---|---|\n| SOL | $210.45 |\n| ETH | $3,412.80 |")
        self.assertIn("```", out)
        self.assertIn("Koin", out)
        self.assertIn("SOL", out)
        self.assertIn("$210.45", out)
        self.assertNotIn("|---|", out)

    def test_blockquote(self):
        out = convert("> kutipan **penting**")
        self.assertIn("> kutipan *penting*", out)

    def test_sources_escaped(self):
        out = convert("Jawaban.", sources=[
            {"title": "Sumber (resmi)", "url": "https://example.com/x_(1)"}])
        self.assertIn(r"[Sumber \(resmi\)](https://example.com/x_(1\))", out)

    def test_empty_text(self):
        self.assertEqual(convert(""), "")
        self.assertEqual(convert("   \n\n  "), "")


if __name__ == "__main__":
    unittest.main()
