# bot/services/pnl_card.py
"""Kartu share PnL/journal CekRego — output gambar PNG.

Identitas visual sama dengan kartu /ai dan /signals: logo resmi Radar
Falcon Shield + palet brand dari ``bot/services/brand_card.py``.
Warna PnL otomatis emerald (positif) / merah (negatif).
"""
import logging
import os
from typing import Dict, Optional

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
    from matplotlib.patches import Polygon, Rectangle, Wedge


def _safe_float(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value, default=0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _money(value: float) -> str:
    sign = "+" if value > 0 else ("-" if value < 0 else "")
    return f"{sign}${abs(value):,.2f}"


def _subtitle(title: str) -> str:
    """'CEKREGO // KEJANZ' -> 'TRADE JOURNAL // KEJANZ'."""
    title = " ".join(str(title or "").split()).upper()
    if "//" in title:
        right = title.split("//", 1)[1].strip()
        if right and right != "TRADE JOURNAL":
            return f"TRADE JOURNAL // {right}"
        return "TRADE JOURNAL"
    return title or "TRADE JOURNAL"


def render_pnl_card(stats: Dict, out_path: str,
                    title: str = "CEKREGO // TRADE JOURNAL") -> Optional[str]:
    """Render kartu PNG dari stats journal. Return path atau None kalau gagal."""
    if not HAS_MPL:
        logger.warning("matplotlib gak ada — kartu PnL gak bisa dirender")
        return None

    fig = None
    try:
        stats = stats or {}
        pnl = _safe_float(stats.get("pnl_usdt"))
        today = _safe_float(stats.get("pnl_today_usdt"))
        win_rate = max(0.0, min(100.0, _safe_float(stats.get("win_rate"))))
        closed = _safe_int(stats.get("closed"))
        wins = _safe_int(stats.get("wins"))
        open_ = _safe_int(stats.get("open"))
        trades_today = _safe_int(stats.get("trades_today"))
        losses = max(closed - wins, 0)
        last = list(stats.get("last") or [])[:3]
        pnl_color = EMERALD if pnl >= 0 else RED
        today_color = EMERALD if today >= 0 else RED

        W = 1200
        pad = 64
        inner_w = W - 2 * pad
        recent_h = 58 + (len(last) * 52 if last else 52)
        h = (54 + 96 + 38          # top + header + gap
             + 208                 # hero PnL panel
             + 28 + 112            # gap + stat tiles
             + 28 + recent_h       # gap + recent trades
             + 34 + 58 + 42)       # divider + footer + bottom
        h = int(h)

        fig = plt.figure(figsize=(12, h / 100), dpi=100)
        fig.patch.set_facecolor(BG)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, W)
        ax.set_ylim(0, h)
        ax.axis("off")

        _brand.draw_brand_panel(ax, W, h)
        y = h - 54
        logo_y = _brand.draw_brand_header(ax, W, pad, y, _subtitle(title))
        y = logo_y - 38

        # --- Hero: total PnL kiri, hari ini + win-rate ring kanan ---
        hero_h = 208
        hero_y = y - hero_h
        _brand.rounded(ax, pad, hero_y, inner_w, hero_h, PANEL, BORDER,
                       alpha=0.94, linewidth=1.0, radius=22, zorder=2)
        ax.add_patch(Rectangle((pad + 3, hero_y + 18), 7, hero_h - 36,
                               facecolor=pnl_color, edgecolor="none", zorder=4))
        ax.text(pad + 36, y - 42, "TOTAL PNL  •  CLOSED TRADES",
                fontsize=12, color=MUTED, family=MONO, va="center", zorder=5)
        pnl_text = _money(pnl)
        pnl_fontsize = 58 if len(pnl_text) <= 9 else (50 if len(pnl_text) <= 11 else 42)
        ax.text(pad + 34, y - 112, pnl_text, fontsize=pnl_fontsize,
                color=pnl_color, fontweight="bold", family=MONO,
                va="center", zorder=5)
        ax.text(pad + 36, y - 170,
                f"{closed} closed  •  {open_} open  •  {wins}W / {losses}L",
                fontsize=13, color=MUTED, family=MONO, va="center", zorder=5)

        divider_x = pad + 660
        ax.plot([divider_x, divider_x], [hero_y + 28, y - 28],
                color=BORDER, linewidth=1.0, zorder=3)
        ax.text(divider_x + 36, y - 42, "TODAY", fontsize=12, color=MUTED,
                family=MONO, va="center", zorder=5)
        today_text = _money(today)
        today_fontsize = 34 if len(today_text) <= 7 else (29 if len(today_text) <= 9 else 24)
        ax.text(divider_x + 34, y - 92, today_text, fontsize=today_fontsize,
                color=today_color, fontweight="bold", family=MONO,
                va="center", zorder=5)
        today_note = (f"{trades_today} trade hari ini" if trades_today
                      else "Belum ada trade hari ini")
        ax.text(divider_x + 36, y - 132, today_note, fontsize=12,
                color=MUTED, family=MONO, va="center", zorder=5)

        # Win-rate ring di pojok kanan hero.
        ring_center = (W - pad - 84, y - hero_h / 2)
        ring_r = 62
        ax.add_patch(Wedge(ring_center, ring_r, 0, 360, width=13,
                           facecolor=TRACK, edgecolor="none", zorder=3))
        if win_rate > 0:
            ax.add_patch(Wedge(
                ring_center, ring_r, 90 - 360 * win_rate / 100, 90,
                width=13, facecolor=EMERALD, edgecolor="none", zorder=4))
        ax.text(ring_center[0], ring_center[1] + 12, f"{win_rate:.1f}%",
                fontsize=19, color=FG, fontweight="bold", family=MONO,
                ha="center", va="center", zorder=5)
        ax.text(ring_center[0], ring_center[1] - 22, "WIN RATE",
                fontsize=9.5, color=MUTED, family=MONO,
                ha="center", va="center", zorder=5)
        y = hero_y

        # --- Stat tiles ---
        y -= 28
        tile_h = 112
        gap = 16
        tile_w = (inner_w - gap * 2) / 3
        tiles = [
            ("WIN RATE", f"{win_rate:.1f}%", EMERALD),
            ("TRADES", f"{closed} closed / {open_} open", FG),
            ("WINS / LOSSES", f"{wins}W / {losses}L", CYAN),
        ]
        for i, (label, value, color) in enumerate(tiles):
            tile_x = pad + i * (tile_w + gap)
            tile_y = y - tile_h
            _brand.rounded(ax, tile_x, tile_y, tile_w, tile_h, PANEL, BORDER,
                           alpha=0.92, linewidth=1.0, radius=18, zorder=2)
            ax.add_patch(Rectangle(
                (tile_x + 20, tile_y + tile_h - 14), 38, 4,
                facecolor=EMERALD if i != 1 else CYAN,
                edgecolor="none", zorder=4))
            ax.text(tile_x + 20, tile_y + 72, label, fontsize=11,
                    color=MUTED, family=MONO, va="center", zorder=5)
            ax.text(tile_x + 20, tile_y + 36, value, fontsize=21,
                    color=color, fontweight="bold", family=MONO,
                    va="center", zorder=5)
        y -= tile_h

        # --- Recent trades ---
        y -= 28
        recent_y = y - recent_h
        _brand.rounded(ax, pad, recent_y, inner_w, recent_h, PANEL, BORDER,
                       alpha=0.92, linewidth=1.0, radius=18, zorder=2)
        diamond = [(pad + 27, y - 24), (pad + 34, y - 31),
                   (pad + 27, y - 38), (pad + 20, y - 31)]
        ax.add_patch(Polygon(diamond, closed=True, facecolor=CYAN,
                             edgecolor="none", zorder=5))
        ax.text(pad + 48, y - 31, "RECENT TRADES", fontsize=12,
                color=MUTED, family=MONO, fontweight="bold",
                va="center", zorder=5)

        row_top = y - 58
        if not last:
            ax.text(pad + 20, row_top - 26, "Belum ada trade tercatat.",
                    fontsize=14, color=MUTED, family=SANS,
                    va="center", zorder=5)
        for i, trade in enumerate(last):
            trade = trade or {}
            row_y = row_top - i * 52 - 26
            symbol = str(trade.get("symbol") or "?").upper()
            if len(symbol) > 24:
                symbol = symbol[:23] + "…"
            side = str(trade.get("side") or "?").upper()
            side_color = EMERALD if side == "LONG" else (
                RED if side == "SHORT" else CYAN)
            status = str(trade.get("status") or "").lower()

            ax.text(pad + 20, row_y, symbol, fontsize=15, color=FG,
                    family=MONO, fontweight="bold", va="center", zorder=5)
            chip_x = pad + 390
            chip_w = max(86, len(side) * 13 + 34)
            _brand.rounded(ax, chip_x, row_y - 19, chip_w, 38, side_color,
                           side_color, alpha=0.14, linewidth=1.0,
                           radius=11, zorder=3)
            ax.text(chip_x + chip_w / 2, row_y, side, fontsize=12,
                    color=side_color, family=MONO, fontweight="bold",
                    ha="center", va="center", zorder=5)

            if status == "open":
                ax.text(W - pad - 20, row_y, "OPEN", fontsize=14,
                        color=CYAN, family=MONO, fontweight="bold",
                        ha="right", va="center", zorder=5)
            else:
                trade_pnl = _safe_float(trade.get("pnl_usdt"))
                ax.text(W - pad - 20, row_y, _money(trade_pnl), fontsize=15,
                        color=EMERALD if trade_pnl >= 0 else RED,
                        family=MONO, fontweight="bold", ha="right",
                        va="center", zorder=5)
            if i < len(last) - 1:
                ax.plot([pad + 20, W - pad - 20], [row_y - 26, row_y - 26],
                        color=BORDER, linewidth=0.9, zorder=2)
        y = recent_y

        # --- Footer ---
        y -= 34
        _brand.draw_brand_footer(
            ax, W, pad, y, "cekrego-crypto-bot  •  NFA. DYOR.",
            right_text="SEE THE MARKET FIRST")

        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        fig.savefig(out_path, dpi=100, facecolor=BG)
        return out_path
    except Exception:
        logger.exception("render_pnl_card gagal")
        return None
    finally:
        if fig is not None:
            plt.close(fig)
