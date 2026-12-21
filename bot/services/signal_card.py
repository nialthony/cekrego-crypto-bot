# bot/services/signal_card.py
"""Kartu identitas CekRego untuk sinyal — output gambar, bukan teks.

Dipakai oleh /ai (AI Market Sniper) dan /signals (x70 quant). Identitas
visual (logo Radar Falcon Shield resmi + palet brand) diambil dari
``bot/services/brand_card.py`` supaya sama dengan kartu PnL/journal.

Fallback: kalau matplotlib tidak ada / render gagal, handler kembali ke teks.
"""
import logging
import os
import textwrap
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

try:
    from . import brand_card as _brand
except ImportError:  # dimuat langsung dari file (tests/offline)
    import importlib.util as _ilu
    from pathlib import Path as _Path
    _spec = _ilu.spec_from_file_location(
        "brand_card", _Path(__file__).with_name("brand_card.py"))
    _brand = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_brand)

# Re-export untuk kompatibilitas import/test yang sudah ada.
BG, CARD, PANEL, BORDER = _brand.BG, _brand.CARD, _brand.PANEL, _brand.BORDER
EMERALD, CYAN, FG, MUTED = _brand.EMERALD, _brand.CYAN, _brand.FG, _brand.MUTED
TRACK, RED, ACCENT, GREEN, GRAY = (
    _brand.TRACK, _brand.RED, _brand.ACCENT, _brand.GREEN, _brand.GRAY)
SANS, MONO = _brand.SANS, _brand.MONO
HAS_MPL = _brand.HAS_MPL
plt = _brand.plt if HAS_MPL else None
if HAS_MPL:
    from matplotlib.patches import Polygon, Rectangle

_logo_candidates = _brand.logo_candidates
_load_logo = _brand.load_logo
_lerp_color = _brand.lerp_color
_rounded = _brand.rounded
_draw_logo = _brand.draw_logo

SIGNAL_COLORS = {
    "LONG": EMERALD,
    "SHORT": RED,
    "WAIT": CYAN,
    "BULLISH": EMERALD,
    "BEARISH": RED,
    "NEUTRAL": CYAN,
}


def _wrap(text: str, width: int, max_lines: int) -> List[str]:
    text = " ".join(str(text or "").split())
    if not text:
        return []
    return textwrap.wrap(text, width=width)[:max_lines]


def _display_price(value) -> str:
    price = str(value or "-").strip()
    if price and (price[0].isdigit() or (price[0] == "-" and len(price) > 1 and price[1].isdigit())):
        return f"${price}"
    return price


def _value_color(label: str) -> str:
    label = str(label).upper()
    if "TAKE PROFIT" in label or label == "TP":
        return EMERALD
    if "STOP LOSS" in label or label == "SL":
        return RED
    if "RISK" in label or "LEVERAGE" in label:
        return CYAN
    return FG


def render_signal_card(card: Dict, out_path: str) -> Optional[str]:
    """Render kartu sinyal PNG. Return path atau None kalau gagal.

    card = {
      header, coin, symbol, price, change_pct (float|None),
      signal ("LONG"/"SHORT"/"WAIT"/...),
      rows: [(label, value), ...]           # entry/tp/sl/lev dsb
      bars: [(label, pct0_100), ...]        # confidence/setup meter
      meta: [(label, value), ...]           # bias/rsi/risk/rrr
      reasoning: str, news: str,
      footer: str,
    }
    """
    if not HAS_MPL:
        return None

    fig = None
    try:
        W = 1200
        pad = 64
        inner_w = W - 2 * pad
        sig = str(card.get("signal", "WAIT")).upper()
        sig_color = SIGNAL_COLORS.get(sig, CYAN)
        rows = list(card.get("rows") or [])
        bars = list(card.get("bars") or [])
        meta = list(card.get("meta") or [])
        reasoning_lines = _wrap(card.get("reasoning", ""), 88, 6)
        news_lines = _wrap(card.get("news", ""), 88, 4)
        meta_rows = (len(meta) + 2) // 3 if meta else 0

        # Tinggi dihitung dari section yang benar-benar digambar, supaya
        # tidak ada overlap maupun ruang kosong besar di footer.
        h = 54                     # top padding
        h += 96                    # header logo + wordmark
        h += 38                    # gap
        h += 96                    # coin + price identity
        h += 88                    # signal band
        if rows:
            h += 30 + len(rows) * 52
        if bars:
            h += 22 + len(bars) * 66
        if meta:
            h += 28 + meta_rows * 92 + (meta_rows - 1) * 14
        if reasoning_lines:
            h += 34 + 34 + len(reasoning_lines) * 30
        if news_lines:
            h += 30 + 34 + len(news_lines) * 30
        h += 34 + 58 + 42          # divider + footer + bottom padding
        h = max(int(h), 640)

        fig = plt.figure(figsize=(12, h / 100), dpi=100)
        fig.patch.set_facecolor(BG)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, W)
        ax.set_ylim(0, h)
        ax.axis("off")

        _brand.draw_brand_panel(ax, W, h)
        y = h - 54
        logo_y = _brand.draw_brand_header(
            ax, W, pad, y, str(card.get("header", "SIGNAL")))
        y = logo_y - 38

        # --- Identity strip: coin + harga ---
        coin = str(card.get("coin", "?")).upper()
        if len(coin) > 17:
            coin = coin[:16] + "…"
        ax.text(pad, y - 34, coin, fontsize=40, color=FG,
                fontweight="bold", family=SANS, va="center", zorder=5)

        symbol = str(card.get("symbol", "") or "").upper()
        if symbol and symbol != coin:
            # DejaVu Sans Bold 40pt: lebar rata-rata kapital ±42px/karakter.
            chip_x = pad + int(len(coin) * 45) + 18
            chip_w = max(74, len(symbol) * 15 + 30)
            if chip_x + chip_w < W - 360:
                _rounded(ax, chip_x, y - 58, chip_w, 42, PANEL, CYAN,
                         linewidth=1.0, radius=12, zorder=4)
                ax.text(chip_x + chip_w / 2, y - 36, symbol, fontsize=15,
                        color=CYAN, family=MONO, fontweight="bold",
                        ha="center", va="center", zorder=5)

        ax.text(W - pad, y - 30, _display_price(card.get("price", "-")),
                fontsize=36, color=FG, ha="right", family=MONO,
                fontweight="bold", va="center", zorder=5)
        change = card.get("change_pct")
        if change is not None:
            try:
                change_value = float(change)
            except (TypeError, ValueError):
                change_value = 0.0
            change_color = EMERALD if change_value >= 0 else RED
            arrow = "▲" if change_value >= 0 else "▼"
            ax.text(W - pad, y - 72,
                    f"{arrow} {change_value:+.2f}%  24H",
                    fontsize=14, color=change_color, ha="right",
                    family=MONO, fontweight="bold", va="center", zorder=5)

        y -= 96

        # --- Signal band ---
        band_h = 88
        _rounded(ax, pad, y - band_h, inner_w, band_h, sig_color, sig_color,
                 alpha=0.13, linewidth=1.2, radius=18, zorder=2)
        ax.add_patch(Rectangle((pad + 3, y - band_h + 16), 7, band_h - 32,
                               facecolor=sig_color, edgecolor="none", zorder=4))
        ax.text(pad + 34, y - band_h / 2, sig, fontsize=36,
                color=sig_color, fontweight="bold", family=SANS,
                va="center", zorder=5)
        ax.text(W - pad - 28, y - 34, "SIGNAL", fontsize=12,
                color=MUTED, ha="right", family=MONO, va="center", zorder=5)
        ax.text(W - pad - 28, y - 62, "CEKREGO AI", fontsize=11,
                color=CYAN, ha="right", family=MONO, va="center", zorder=5)
        y -= band_h

        # --- Rows (entry/tp/sl/lev...) ---
        if rows:
            y -= 30
            for label, value in rows:
                row_y = y - 26
                ax.text(pad, row_y, str(label).upper(), fontsize=13,
                        color=MUTED, family=MONO, va="center", zorder=5)
                ax.text(W - pad, row_y, str(value), fontsize=17,
                        color=_value_color(str(label)), ha="right",
                        family=MONO, fontweight="bold", va="center", zorder=5)
                ax.plot([pad, W - pad], [y - 52, y - 52], color=BORDER,
                        linewidth=1.0, zorder=2)
                y -= 52

        # --- Bars (confidence/setup) ---
        if bars:
            y -= 22
            for label, pct in bars:
                try:
                    pct_value = max(0.0, min(100.0, float(pct)))
                except (TypeError, ValueError):
                    pct_value = 0.0
                ax.text(pad, y - 14, str(label).upper(), fontsize=12,
                        color=MUTED, family=MONO, va="center", zorder=5)
                ax.text(W - pad, y - 14, f"{pct_value:.0f}%", fontsize=13,
                        color=FG, ha="right", family=MONO,
                        fontweight="bold", va="center", zorder=5)
                track_y = y - 48
                _rounded(ax, pad, track_y, inner_w, 10, TRACK,
                         radius=5, zorder=2)
                filled = inner_w * pct_value / 100
                if filled > 0:
                    # Gradient brand; untuk SHORT mulai dari merah semantik.
                    start = RED if sig in ("SHORT", "BEARISH") else EMERALD
                    bar_segments = max(1, int(filled // 18))
                    for i in range(bar_segments):
                        sx = pad + filled * i / bar_segments
                        ax.add_patch(Rectangle(
                            (sx, track_y), filled / bar_segments + 1, 10,
                            facecolor=_lerp_color(
                                start, CYAN,
                                (i + 0.5) / bar_segments * pct_value / 100),
                            edgecolor="none", zorder=3,
                        ))
                y -= 66

        # --- Meta grid 3 kolom sebagai tile ---
        if meta:
            y -= 28
            gap = 16
            tile_w = (inner_w - gap * 2) / 3
            tile_h = 92
            for i, (label, value) in enumerate(meta):
                col, row = i % 3, i // 3
                tile_x = pad + col * (tile_w + gap)
                tile_y = y - (row + 1) * tile_h - row * 14
                _rounded(ax, tile_x, tile_y, tile_w, tile_h, PANEL, BORDER,
                         alpha=0.92, linewidth=1.0, radius=16, zorder=2)
                ax.add_patch(Rectangle((tile_x + 18, tile_y + tile_h - 12),
                                       34, 4, facecolor=EMERALD if col != 1 else CYAN,
                                       edgecolor="none", zorder=4))
                ax.text(tile_x + 18, tile_y + 58, str(label).upper(),
                        fontsize=11, color=MUTED, family=MONO,
                        va="center", zorder=5)
                value_text = str(value)
                if len(value_text) > 19:
                    value_text = value_text[:18] + "…"
                ax.text(tile_x + 18, tile_y + 28, value_text,
                        fontsize=17, color=FG, family=MONO,
                        fontweight="bold", va="center", zorder=5)
            y -= meta_rows * tile_h + (meta_rows - 1) * 14

        # --- Reasoning / news ---
        for title, lines, marker_color, text_color, top_gap in (
            ("REASONING", reasoning_lines, EMERALD, FG, 34),
            ("MARKET NEWS", news_lines, CYAN, "#C7D2E0", 30),
        ):
            if not lines:
                continue
            y -= top_gap
            diamond = [(pad + 7, y - 7), (pad + 14, y - 14),
                       (pad + 7, y - 21), (pad, y - 14)]
            ax.add_patch(Polygon(diamond, closed=True, facecolor=marker_color,
                                 edgecolor="none", zorder=5))
            ax.text(pad + 26, y - 14, title, fontsize=12, color=MUTED,
                    family=MONO, fontweight="bold", va="center", zorder=5)
            y -= 34
            for line in lines:
                ax.text(pad, y - 15, line, fontsize=15, color=text_color,
                        family=SANS, va="center", zorder=5)
                y -= 30

        # --- Footer ---
        y -= 34
        _brand.draw_brand_footer(
            ax, W, pad, y, str(card.get("footer", "NFA. DYOR.")))

        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        fig.savefig(out_path, dpi=100, facecolor=BG)
        return out_path
    except Exception as e:
        logger.exception("render_signal_card gagal: %s", e)
        return None
    finally:
        if fig is not None:
            plt.close(fig)
