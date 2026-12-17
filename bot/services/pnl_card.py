# bot/services/pnl_card.py
"""Template gambar PnL buat di-share (dark card, matplotlib, output PNG).

Ukuran 1000x560 px — pas buat story/preview share. Semua teks dari
stats journal; warna PnL otomatis hijau/merah.
"""
import logging
import os
from datetime import datetime, timezone
from typing import Dict, Optional

logger = logging.getLogger(__name__)

BG = "#0B0E14"
CARD = "#12161F"
ACCENT = "#F0B90B"
GREEN = "#0ECB81"
RED = "#F6465D"
MUTED = "#8A93A5"
FG = "#EAECEF"

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch
    HAS_MPL = True
except ImportError:  # pragma: no cover
    HAS_MPL = False


def render_pnl_card(stats: Dict, out_path: str, title: str = "CEKREGO // TRADE JOURNAL") -> Optional[str]:
    """Render kartu PNG dari stats journal. Return path atau None kalau gagal."""
    if not HAS_MPL:
        logger.warning("matplotlib gak ada — kartu PnL gak bisa dirender")
        return None

    pnl = float(stats.get("pnl_usdt") or 0)
    today = float(stats.get("pnl_today_usdt") or 0)
    win_rate = float(stats.get("win_rate") or 0)
    closed = int(stats.get("closed") or 0)
    wins = int(stats.get("wins") or 0)
    open_ = int(stats.get("open") or 0)
    pnl_color = GREEN if pnl >= 0 else RED
    today_color = GREEN if today >= 0 else RED

    fig = plt.figure(figsize=(10, 6.2), dpi=100)
    fig.patch.set_facecolor(BG)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1000)
    ax.set_ylim(0, 620)
    ax.axis("off")

    # kartu utama
    ax.add_patch(FancyBboxPatch((20, 20), 960, 580,
                                boxstyle="round,pad=0,rounding_size=18",
                                facecolor=CARD, edgecolor="#1E2430", linewidth=1))

    # header
    ax.text(50, 565, title, fontsize=15, color=ACCENT,
            fontweight="bold", family="monospace")
    stamp = datetime.now(timezone.utc).strftime("%d %b %Y • %H:%M UTC")
    ax.text(950, 565, stamp, fontsize=11, color=MUTED, ha="right",
            family="monospace")

    # angka besar PnL
    sign = "+" if pnl >= 0 else ""
    ax.text(50, 445, f"{sign}${abs(pnl):,.2f}", fontsize=58, color=pnl_color,
            fontweight="bold", family="monospace")
    ax.text(50, 395, "TOTAL PNL (CLOSED TRADES)", fontsize=11,
            color=MUTED, family="monospace")

    # baris hari ini
    ax.text(50, 340, f"Today: {'+' if today >= 0 else '-'}${abs(today):,.2f}",
            fontsize=17, color=today_color, family="monospace", fontweight="bold")

    # grid statistik 3 kolom
    cols = [
        ("WIN RATE", f"{win_rate:.1f}%"),
        ("TRADES", f"{closed} closed / {open_} open"),
        ("WINS", f"{wins}W / {max(closed - wins, 0)}L"),
    ]
    x = 50
    for label, val in cols:
        ax.text(x, 265, label, fontsize=11, color=MUTED, family="monospace")
        ax.text(x, 225, val, fontsize=20, color=FG, family="monospace",
                fontweight="bold")
        x += 320

    # footer trades terakhir
    last = stats.get("last") or []
    if last:
        ax.text(50, 165, "RECENT", fontsize=11, color=MUTED, family="monospace")
        y = 137
        for t in last[:3]:
            pnl_t = float(t.get("pnl_usdt") or 0)
            c = GREEN if pnl_t >= 0 else RED
            sym = (t.get("symbol") or "?")[:12]
            side = (t.get("side") or "?").upper()
            ax.text(50, y, f"{sym} {side}", fontsize=12, color=FG, family="monospace")
            sign_t = "+" if pnl_t >= 0 else "-"
            ax.text(700, y, f"{sign_t}${abs(pnl_t):,.2f}",
                    fontsize=12, color=c, family="monospace", ha="left")
            y -= 24

    # footer sendiri — jarak aman di bawah daftar trade terakhir (y=89)
    ax.text(50, 45, "cekrego-crypto-bot • NFA", fontsize=10, color=MUTED,
            family="monospace")

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    fig.savefig(out_path, dpi=100, facecolor=BG)
    plt.close(fig)
    return out_path
