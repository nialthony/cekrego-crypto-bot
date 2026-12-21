# bot/services/heatmap_card.py
"""Kartu heatmap pasar: 30 koin teratas, warna tile = perubahan 24 jam.

Hijau emerald makin pekat makin naik, merah makin pekat makin turun,
sesuai identitas brand CekRego. Render sinkron — panggil via to_thread.
"""
import logging
import math
from typing import List, Optional

from .brand_card import (
    BG, BORDER, EMERALD, FG, HAS_MPL, MONO, MUTED, PANEL, RED, SANS,
    draw_brand_footer, draw_brand_header, draw_brand_panel, lerp_color, rounded,
)

if HAS_MPL:
    import matplotlib.pyplot as plt

WIDTH = 1200
PAD = 64
COLS = 5
MAX_TILES = 30


def tile_color(change_pct: float):
    """Warna tile dari perubahan 24h, jenuh di ±10%."""
    intensity = min(abs(change_pct) / 10.0, 1.0)
    target = EMERALD if change_pct >= 0 else RED
    # Mulai dari panel gelap supaya perubahan kecil tetap kalem.
    return lerp_color(PANEL, target, 0.18 + 0.62 * intensity)


def breadth(coins: List[dict]):
    changes = [float(c.get("price_change_percentage_24h") or 0)
               for c in coins]
    green = sum(1 for c in changes if c >= 0)
    avg = sum(changes) / len(changes) if changes else 0.0
    return green, len(changes) - green, avg


def render_heatmap_card(coins: List[dict], out_path: str) -> Optional[str]:
    if not HAS_MPL:
        return None
    tiles = (coins or [])[:MAX_TILES]
    rows = max(math.ceil(len(tiles) / COLS), 1)
    tile_w = (WIDTH - 2 * PAD - (COLS - 1) * 12) / COLS
    tile_h = 118
    grid_h = rows * tile_h + (rows - 1) * 12
    height = 196 + grid_h + 120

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
        logo_y = draw_brand_header(ax, WIDTH, PAD, top_y, "Market Heatmap 24H")
        green, red, avg = breadth(tiles)
        mood = "risk-on" if avg >= 0 else "risk-off"
        ax.text(PAD, logo_y - 42,
                f"{green} hijau · {red} merah · rata-rata {avg:+.2f}% · {mood}",
                fontsize=14, color=MUTED, family=MONO, va="center", zorder=5)

        grid_top = logo_y - 76
        for idx, coin in enumerate(tiles):
            row, col = divmod(idx, COLS)
            x = PAD + col * (tile_w + 12)
            y = grid_top - (row + 1) * tile_h - row * 12
            change = float(coin.get("price_change_percentage_24h") or 0)
            rounded(ax, x, y, tile_w, tile_h, tile_color(change), BORDER,
                    linewidth=0.8, radius=14, zorder=1)
            ax.text(x + tile_w / 2, y + tile_h - 34,
                    str(coin.get("symbol") or "?").upper()[:8],
                    fontsize=19, color=FG, fontweight="bold", family=SANS,
                    ha="center", va="center", zorder=5)
            ax.text(x + tile_w / 2, y + tile_h - 66,
                    f"{change:+.2f}%", fontsize=16, color=FG,
                    fontweight="bold", family=MONO, ha="center",
                    va="center", zorder=5)
            price = coin.get("current_price")
            if price is not None:
                ax.text(x + tile_w / 2, y + 24,
                        f"${float(price):,.2f}" if float(price) >= 1
                        else f"${float(price):,.4f}",
                        fontsize=11.5, color=FG, alpha=0.85, family=MONO,
                        ha="center", va="center", zorder=5)
        if not tiles:
            ax.text(WIDTH / 2, grid_top - 60, "Data pasar belum tersedia.",
                    fontsize=16, color=MUTED, family=SANS, ha="center",
                    va="center", zorder=5)

        draw_brand_footer(ax, WIDTH, PAD, 96,
                          "30 koin teratas by market cap. NFA. DYOR.")
        fig.savefig(out_path, facecolor=BG)
        return out_path
    except Exception:
        logging.exception("[HEATMAP] render gagal")
        return None
    finally:
        plt.close(fig)
