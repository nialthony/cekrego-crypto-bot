# tests/test_brand_identity.py
"""Guard identitas brand falcon (pengganti Radar Falcon Shield, 2026-12-31).

Logo resmi harus file falcon baru dan permukaan aktif tidak boleh lagi
menyebut identitas shield lama.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLD_MARKERS = ("Radar Falcon Shield", "falcon-shield", "RADAR FALCON SHIELD")


def _load_brand_card():
    spec = importlib.util.spec_from_file_location(
        "brand_card", ROOT / "bot" / "services" / "brand_card.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestFalconBrandIdentity(unittest.TestCase):
    def test_falcon_master_assets_exist(self):
        for name in ("cekrego-falcon.svg", "cekrego-falcon-transparent.png",
                     "cekrego-falcon-dark.png", "cekrego-symbol-color.png",
                     "cekrego-telegram-avatar.png", "cekrego-banner-dark.svg"):
            self.assertTrue((ROOT / "assets" / "logo" / name).is_file(), name)

    def test_brand_card_loads_falcon_logo(self):
        brand_card = _load_brand_card()
        if not brand_card.HAS_MPL:
            self.skipTest("matplotlib tidak terinstall")
        self.assertIsNotNone(brand_card.load_logo())
        self.assertTrue(any(p.is_file() for p in brand_card.logo_candidates()))

    def test_no_old_shield_identity_on_active_surfaces(self):
        surfaces = [ROOT / "README.md",
                    ROOT / "assets" / "logo" / "BRAND-GUIDELINES.md",
                    ROOT / "assets" / "logo" / "presentation-board.html"]
        surfaces += sorted((ROOT / "bot" / "services").glob("*.py"))
        surfaces += sorted((ROOT / "assets" / "logo").glob("*.svg"))
        surfaces += sorted((ROOT / "assets" / "logo" / "variants").glob("*.svg"))
        for path in surfaces:
            text = path.read_text(encoding="utf-8", errors="ignore")
            for marker in OLD_MARKERS:
                self.assertNotIn(marker, text, f"{marker} masih ada di {path}")


if __name__ == "__main__":
    unittest.main()
