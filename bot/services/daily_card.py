# bot/services/daily_card.py
"""Kartu gambar Daily Market Report dengan identitas brand CekRego.

Menggantikan tabel monospace lama: top movers 24 jam dengan bar
perubahan, plus trending search, dalam satu kartu yang enak di-share.
Render sinkron (matplotlib) — panggil lewat asyncio.to_thread.
"""
import logging
from typing import List, Optional

from .brand_card import (
    BG, BORDER, CYAN, EMERALD, FG, HAS_MPL, MONO, MUTED, PANEL, RED, SANS,
    draw_brand_footer, draw_brand_header, draw_brand_panel, rounded,
)

if HAS_MPL:
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

WIDTH = 1200
PAD = 64


def _fmt_price(price) -> str:
    try:
        value = float(price)
    except (TypeError, ValueError):
        return "$0"
    if value >= 1000:
        return f"${value:,.0f}"
    if value >= 1:
        return f"${value:,.2f}"
    return f"${value:,.6f}".rstrip("0").rstrip(".")


def _fmt_compact(value) -> str:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return "0"
    for suffix, scale in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if number >= scale:
            return f"{number / scale:.2f}{suffix}"
    return f"{number:.0f}"


def render_daily_card(slot_label: str, coins: List[dict],
                      trending: List[dict], out_path: str) -> Optional[str]:
    """Render kartu daily report ke out_path. Return path atau None."""
    if not HAS_MPL:
        return None
    movers = (coins or [])[:10]
    trend_items = []
    for item in (trending or [])[:5]:
        data = item.get("item", item) if isinstance(item, dict) else {}
        if data.get("name"):
            trend_items.append(data)

    row_h = 62
    movers_h = 54 + max(len(movers), 1) * row_h + 18
    trend_h = 54 + max(len(trend_items), 1) * 44 + 18 if trend_items else 0
    height = 196 + movers_h + (24 + trend_h if trend_items else 0) + 120

    fig = plt.figure(figsize=(WIDTH / 100, height / 100), dpi=100)
    fig.patch.set_facecolor(BG)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, WIDTH)
    ax.set_ylim(0, height)
    ax.axis("off")
    ax.set_facecolor(BG)
    try:
        draw_brand_panel(ax, WIDTH, height)
        top_y = height - 52
        logo_y = draw_brand_header(ax, WIDTH, PAD, top_y,
                                   "Daily Market Report")
        ax.text(PAD, logo_y - 42, slot_label, fontsize=14, color=MUTED,
                family=MONO, va="center", zorder=5)

        y = logo_y - 76
        # --- Top movers ---
        panel_y = y - movers_h
        rounded(ax, PAD, panel_y, WIDTH - 2 * PAD, movers_h, PANEL, BORDER,
                linewidth=1.0, radius=18, zorder=1)
        ax.text(PAD + 28, y - 32, "TOP MOVERS 24H", fontsize=15, color=CYAN,
                fontweight="bold", family=MONO, va="center", zorder=5)
        ax.text(WIDTH - PAD - 28, y - 32, "PRICE · 24H · VOL", fontsize=11,
                color=MUTED, family=MONO, ha="right", va="center", zorder=5)
        max_change = max(
            (abs(float(c.get("price_change_percentage_24h") or 0))
             for c in movers), default=1) or 1
        row_y = y - 54
        if not movers:
            ax.text(PAD + 28, row_y - 28, "Data pasar belum tersedia.",
                    fontsize=15, color=MUTED, family=SANS, va="center", zorder=5)
        for i, coin in enumerate(movers, 1):
            change = float(coin.get("price_change_percentage_24h") or 0)
            color = EMERALD if change >= 0 else RED
            center_y = row_y - row_h / 2
            ax.text(PAD + 28, center_y, f"{i:02d}", fontsize=14, color=MUTED,
                    family=MONO, va="center", zorder=5)
            ax.text(PAD + 84, center_y + 11,
                    str(coin.get("symbol") or "?").upper()[:10],
                    fontsize=19, color=FG, fontweight="bold", family=SANS,
                    va="center", zorder=5)
            ax.text(PAD + 84, center_y - 17,
                    str(coin.get("name") or "")[:26],
                    fontsize=12, color=MUTED, family=SANS, va="center", zorder=5)
            # Bar perubahan 24h
            bar_x, bar_w = PAD + 360, 300
            ax.add_patch(Rectangle((bar_x, center_y - 6), bar_w, 12,
                                   facecolor="#1D2A3D", edgecolor="none",
                                   zorder=2))
            fill = bar_w * min(abs(change) / max_change, 1.0)
            ax.add_patch(Rectangle((bar_x, center_y - 6), max(fill, 4), 12,
                                   facecolor=color, edgecolor="none",
                                   zorder=3))
            ax.text(WIDTH - PAD - 28, center_y + 11,
                    f"{change:+.2f}%", fontsize=19, color=color,
                    fontweight="bold", family=MONO, ha="right",
                    va="center", zorder=5)
            ax.text(WIDTH - PAD - 28, center_y - 17,
                    f"{_fmt_price(coin.get('current_price'))} · "
                    f"Vol ${_fmt_compact(coin.get('total_volume'))}",
                    fontsize=12, color=MUTED, family=MONO, ha="right",
                    va="center", zorder=5)
            if i < len(movers):
                ax.plot([PAD + 28, WIDTH - PAD - 28],
                        [row_y - row_h, row_y - row_h],
                        color=BORDER, linewidth=0.8, alpha=0.6, zorder=2)
            row_y -= row_h

        # --- Trending ---
        if trend_items:
            y = panel_y - 24
            panel_y = y - trend_h
            rounded(ax, PAD, panel_y, WIDTH - 2 * PAD, trend_h, PANEL, BORDER,
                    linewidth=1.0, radius=18, zorder=1)
            ax.text(PAD + 28, y - 32, "TRENDING SEARCH", fontsize=15,
                    color=CYAN, fontweight="bold", family=MONO,
                    va="center", zorder=5)
            row_y = y - 54
            for i, item in enumerate(trend_items, 1):
                center_y = row_y - 22
                ax.text(PAD + 28, center_y, f"{i:02d}", fontsize=13,
                        color=MUTED, family=MONO, va="center", zorder=5)
                ax.text(PAD + 84, center_y,
                        str(item.get("name") or "-")[:30],
                        fontsize=16, color=FG, family=SANS, va="center",
                        zorder=5)
                ax.text(PAD + 520, center_y,
                        str(item.get("symbol") or "").upper()[:10],
                        fontsize=14, color=EMERALD, family=MONO,
                        va="center", zorder=5)
                rank = item.get("market_cap_rank")
                ax.text(WIDTH - PAD - 28, center_y,
                        f"Rank #{rank}" if rank else "Rank -",
                        fontsize=13, color=MUTED, family=MONO, ha="right",
                        va="center", zorder=5)
                row_y -= 44

        draw_brand_footer(ax, WIDTH, PAD, 96,
                          "NFA. DYOR. Data CoinGecko, update tiap slot laporan.")
        fig.savefig(out_path, facecolor=BG)
        return out_path
    except Exception:
        logging.exception("[DAILY CARD] render gagal")
        return None
    finally:
        plt.close(fig)
