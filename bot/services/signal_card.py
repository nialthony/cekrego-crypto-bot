# bot/services/signal_card.py
"""Kartu identitas CekRego untuk SEMUA sinyal — output gambar, bukan teks.

Dipakai oleh /ai (AI Market Sniper) dan /signals (x70 quant).
Tema dark konsisten dengan pnl_card; logo CekRego digambar program
(monogram candlestick dalam rounded square) jadi gak butuh file gambar.

Fallback: kalau matplotlib gak ada / render gagal, handler balik ke teks.
"""
import logging
import os
import textwrap
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

BG = "#0B0E14"
CARD = "#12161F"
ACCENT = "#F0B90B"
GREEN = "#0ECB81"
RED = "#F6465D"
GRAY = "#2A3140"
MUTED = "#8A93A5"
FG = "#EAECEF"

try:
    import matplotlib
    matplotlib.use("Agg")
    # $ dalam teks harga/AI JANGAN diinterpretasi sebagai mathtext
    matplotlib.rcParams["text.parse_math"] = False
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, Rectangle
    HAS_MPL = True
except ImportError:  # pragma: no cover
    HAS_MPL = False

SIGNAL_COLORS = {"LONG": GREEN, "SHORT": RED, "WAIT": MUTED,
                 "BULLISH": GREEN, "BEARISH": RED, "NEUTRAL": MUTED}


def _logo(ax, x: float, y: float, s: float):
    """Logo CekRego: rounded square accent + 3 candlestick."""
    ax.add_patch(FancyBboxPatch((x, y), s, s,
                                boxstyle="round,pad=0,rounding_size=6",
                                facecolor=ACCENT, edgecolor="none"))
    # 3 candle: badan + sumbu
    specs = [(0.22, 0.30, 0.34, GREEN), (0.46, 0.18, 0.22, "#0B0E14"), (0.70, 0.42, 0.40, "#0B0E14")]
    for fx, fy, fh, col in specs:
        cx = x + s * fx
        by = y + s * fy
        bw = s * 0.10
        ax.plot([cx + bw / 2, cx + bw / 2], [by - s * 0.05, by + fh + s * 0.06],
                color="#0B0E14", linewidth=2)
        ax.add_patch(Rectangle((cx, by), bw, fh, facecolor=col, edgecolor="none"))


def _wrap(text: str, width: int, max_lines: int) -> List[str]:
    lines = textwrap.wrap(text or "-", width=width)[:max_lines]
    return lines or ["-"]


def render_signal_card(card: Dict, out_path: str) -> Optional[str]:
    """Render kartu sinyal PNG. Return path atau None kalau gagal.

    card = {
      header, coin, symbol, price, change_pct (float),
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
    try:
        W = 1000
        pad = 50
        inner_w = W - 2 * pad
        sig = str(card.get("signal", "WAIT")).upper()
        sig_color = SIGNAL_COLORS.get(sig, MUTED)

        # --- hitung tinggi dinamis ---
        reasoning_lines = _wrap(card.get("reasoning", ""), 92, 6)
        news_lines = _wrap(card.get("news", ""), 92, 4)
        meta = card.get("meta") or []
        meta_rows = (len(meta) + 2) // 3
        h = (pad + 90            # header
             + 130               # identity strip
             + 90                # signal band
             + 30 + len(card.get("rows") or []) * 34 + 20   # rows
             + (60 * len(card.get("bars") or []) if card.get("bars") else 0)
             + 20 + meta_rows * 40
             + 40 + len(reasoning_lines) * 26 + 20
             + 40 + len(news_lines) * 26 + 20
             + 60)              # footer
        h = max(h, 560)

        fig = plt.figure(figsize=(10, h / 100), dpi=100)
        fig.patch.set_facecolor(BG)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, W)
        ax.set_ylim(0, h)
        ax.axis("off")
        ax.add_patch(FancyBboxPatch((20, 20), W - 40, h - 40,
                                    boxstyle="round,pad=0,rounding_size=18",
                                    facecolor=CARD, edgecolor="#1E2430", linewidth=1))

        # --- header: logo + wordmark + timestamp ---
        _logo(ax, pad, h - pad - 60, 60)
        ax.text(pad + 80, h - pad - 22, "CEKREGO", fontsize=22, color=FG,
                fontweight="bold", family="monospace")
        ax.text(pad + 80, h - pad - 46, str(card.get("header", "SIGNAL")).upper(),
                fontsize=11, color=ACCENT, family="monospace")
        stamp = datetime.now(timezone.utc).strftime("%d %b %Y • %H:%M UTC")
        ax.text(W - pad, h - pad - 22, stamp, fontsize=10, color=MUTED,
                ha="right", family="monospace")

        # --- identity strip: coin + harga ---
        y = h - pad - 130
        ax.text(pad, y, str(card.get("coin", "?")).upper(), fontsize=30,
                color=FG, fontweight="bold", family="monospace")
        # offset aman: monospace bold 30pt ≈ 19px/karakter + gap 18px
        sym = str(card.get("symbol", "") or "")
        if sym and sym.upper() != str(card.get("coin", "")).upper():
            sym_x = pad + 19 * len(str(card.get("coin", ""))) + 18
            ax.text(sym_x, y, f"· {sym}", fontsize=22, color=MUTED,
                    family="monospace")
        change = float(card.get("change_pct") or 0)
        ccol = GREEN if change >= 0 else RED
        ax.text(W - pad, y + 6, str(card.get("price", "-")), fontsize=26,
                color=FG, ha="right", family="monospace", fontweight="bold")
        ax.text(W - pad, y - 24, f"{change:+.2f}% 24h", fontsize=13,
                color=ccol, ha="right", family="monospace")

        # --- signal band ---
        y -= 74
        ax.add_patch(FancyBboxPatch((pad, y), inner_w, 56,
                                    boxstyle="round,pad=0,rounding_size=10",
                                    facecolor=sig_color, edgecolor="none", alpha=0.16))
        ax.text(pad + 20, y + 18, sig, fontsize=24, color=sig_color,
                fontweight="bold", family="monospace")
        ax.text(W - pad - 20, y + 18, "SIGNAL", fontsize=11, color=MUTED,
                ha="right", family="monospace")

        # --- rows (entry/tp/sl/lev...) ---
        y -= 44
        for label, value in card.get("rows") or []:
            y -= 34
            ax.text(pad, y, label, fontsize=12, color=MUTED, family="monospace")
            ax.text(W - pad, y, str(value), fontsize=14, color=FG,
                    ha="right", family="monospace", fontweight="bold")
            ax.plot([pad, W - pad], [y - 10, y - 10], color=GRAY, linewidth=0.8)

        # --- bars (confidence/setup) ---
        for label, pct in card.get("bars") or []:
            y -= 62
            ax.text(pad, y + 18, label, fontsize=11, color=MUTED, family="monospace")
            ax.text(W - pad, y + 18, f"{pct}%", fontsize=11, color=FG,
                    ha="right", family="monospace")
            ax.add_patch(FancyBboxPatch((pad, y), inner_w, 8,
                                        boxstyle="round,pad=0,rounding_size=4",
                                        facecolor=GRAY, edgecolor="none"))
            filled = inner_w * max(0, min(100, float(pct))) / 100
            ax.add_patch(FancyBboxPatch((pad, y), max(filled, 4), 8,
                                        boxstyle="round,pad=0,rounding_size=4",
                                        facecolor=sig_color, edgecolor="none"))

        # --- meta grid 3 kolom ---
        meta = card.get("meta") or []
        if meta:
            y -= 50
            for i, (label, value) in enumerate(meta):
                col, row = i % 3, i // 3
                mx = pad + col * (inner_w / 3)
                my = y - row * 40
                ax.text(mx, my, label, fontsize=10, color=MUTED, family="monospace")
                ax.text(mx, my - 20, str(value), fontsize=14, color=FG,
                        family="monospace", fontweight="bold")
            y -= ((len(meta) + 2) // 3) * 40 + 16

        # --- reasoning ---
        if reasoning_lines:
            ax.text(pad, y, "REASONING", fontsize=10, color=MUTED, family="monospace")
            yy = y - 24
            for line in reasoning_lines:
                ax.text(pad, yy, line, fontsize=11.5, color=FG, family="monospace")
                yy -= 24
            y = yy - 16

        # --- news ---
        if news_lines:
            ax.text(pad, y, "MARKET NEWS", fontsize=10, color=MUTED, family="monospace")
            yy = y - 24
            for line in news_lines:
                ax.text(pad, yy, line, fontsize=11, color=MUTED, family="monospace")
                yy -= 24
            y = yy - 16

        # --- footer ---
        ax.text(pad, 42, str(card.get("footer", "NFA. DYOR.")), fontsize=10,
                color=MUTED, family="monospace")
        ax.text(W - pad, 42, "cekrego-crypto-bot", fontsize=10, color=MUTED,
                ha="right", family="monospace")

        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        fig.savefig(out_path, dpi=100, facecolor=BG)
        plt.close(fig)
        return out_path
    except Exception as e:
        logger.exception("render_signal_card gagal: %s", e)
        return None
