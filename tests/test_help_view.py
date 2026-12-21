# tests/test_help_view.py
"""Pastikan /start & /help menyebut semua command baru."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "bot/handlers/market_handlers.py").read_text()


def _section(start_marker, end_marker):
    start = SOURCE.index(start_marker)
    end = SOURCE.index(end_marker, start)
    return SOURCE[start:end]


class TestHelpView(unittest.TestCase):
    def test_home_highlights_new_features(self):
        home = _section('tab = "home"', 'def _lbl')
        for cmd in ("/watch", "/alert", "/heatmap", "/funding",
                    "/compare", "@bot"):
            self.assertIn(cmd, home)

    def test_all_commands_tab_is_complete(self):
        all_tab = _section('tab == "all"', 'tab = "home"')
        for cmd in ("/heatmap", "/compare", "/funding", "@bot",
                    "/watch", "/alert", "/alerts", "/daily preview"):
            self.assertIn(cmd, all_tab)

    def test_tools_tab_has_daily_preview(self):
        tools = _section('tab == "tools"', 'tab == "all"')
        self.assertIn("/daily preview", tools)
        self.assertIn("/unwatch", tools)
        self.assertIn("/delalert", tools)


if __name__ == "__main__":
    unittest.main()


class TestTrendEscaping(unittest.TestCase):
    def test_rank_hash_escaped_for_markdownv2(self):
        # Telegram MarkdownV2: '#' wajib di-escape, kalau tidak /trend error
        self.assertIn(r'Rank: \\#{rank}', SOURCE)
        self.assertNotIn('Rank: #{rank}', SOURCE)
