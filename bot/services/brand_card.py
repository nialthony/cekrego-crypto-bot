# bot/services/brand_card.py
"""Identitas visual bersama untuk kartu gambar CekRego.

Satu sumber kebenaran untuk /ai, /signals, dan kartu share PnL/journal:
logo resmi Radar Falcon Shield dari ``assets/logo/cekrego-symbol-color.png``
dan palet ``assets/logo/BRAND-GUIDELINES.md`` — Electric Solana Emerald
``#14F195``, Cyber Radar Cyan ``#00D4FF``, Deep Obsidian ``#0B0F17``, dan
Crisp Slate White ``#F8FAFC``.
"""
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple

logger = logging.getLogger(__name__)

BG = "#0B0F17"          # Deep Obsidian
CARD = "#0E1622"        # panel obsidian turunan
PANEL = "#111B2A"
BORDER = "#1D2A3D"
EMERALD = "#14F195"     # Electric Solana Emerald
CYAN = "#00D4FF"        # Cyber Radar Cyan
FG = "#F8FAFC"          # Crisp Slate White
MUTED = "#94A3B8"
TRACK = "#223146"
RED = "#FB4D6D"         # warna semantik negatif/SHORT saja

ACCENT = EMERALD
GREEN = EMERALD
GRAY = TRACK
SANS = "DejaVu Sans"
MONO = "DejaVu Sans Mono"

try:
    import matplotlib
    matplotlib.use("Agg")
    # $ dalam teks harga/PnL JANGAN diinterpretasi sebagai mathtext
    matplotlib.rcParams["text.parse_math"] = False
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, FancyBboxPatch, Polygon, Rectangle
    HAS_MPL = True
except ImportError:  # pragma: no cover
    HAS_MPL = False

_LOGO_CACHE = None
_LOGO_LOADED = False


def logo_candidates() -> List[Path]:
    """Lokasi logo resmi, dari struktur repo maupun working directory."""
    here = Path(__file__).resolve()
    roots = [here.parents[2], Path.cwd(), Path("/app")]
    seen, out = set(), []
    for root in roots:
        candidate = root / "assets" / "logo" / "cekrego-symbol-color.png"
        if str(candidate) not in seen:
            seen.add(str(candidate))
            out.append(candidate)
    return out


def load_logo():
    """Load PNG Radar Falcon Shield resmi sekali; None kalau tidak ada."""
    global _LOGO_CACHE, _LOGO_LOADED
    if _LOGO_LOADED:
        return _LOGO_CACHE
    _LOGO_LOADED = True
    if not HAS_MPL:
        return None
    for candidate in logo_candidates():
        if candidate.is_file():
            try:
                _LOGO_CACHE = plt.imread(str(candidate))
                return _LOGO_CACHE
            except Exception:
                logger.exception("gagal membaca logo CekRego: %s", candidate)
    logger.warning("logo resmi CekRego tidak ditemukan; pakai fallback shield")
    return None


def logo_image(alpha: float = 1.0):
    """Array RGBA logo resmi dengan alpha diskalakan (buat watermark)."""
    logo = load_logo()
    if logo is None:
        return None
    try:
        image = logo.copy()
        if image.ndim == 3 and image.shape[2] == 4:
            image[:, :, 3] = image[:, :, 3] * max(0.0, min(1.0, alpha))
        return image
    except Exception:
        logger.exception("gagal menyiapkan logo CekRego")
        return None


def hex_rgb(value: str) -> Tuple[float, float, float]:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))


def lerp_color(start: str, end: str, ratio: float) -> Tuple[float, float, float]:
    ratio = max(0.0, min(1.0, ratio))
    a, b = hex_rgb(start), hex_rgb(end)
    return tuple(a[i] + (b[i] - a[i]) * ratio for i in range(3))


def rounded(ax, x, y, w, h, facecolor, edgecolor="none", alpha=1.0,
            linewidth=1.0, radius=14, zorder=1):
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=facecolor, edgecolor=edgecolor, alpha=alpha,
        linewidth=linewidth, zorder=zorder,
    )
    ax.add_patch(patch)
    return patch


def draw_logo(ax, x: float, y: float, size: float, alpha: float = 1.0,
              zorder: int = 5) -> None:
    """Gambar logo resmi; fallback shield emerald + mata cyan bila absen."""
    image = logo_image(alpha)
    if image is not None:
        ax.imshow(
            image, extent=(x, x + size, y, y + size),
            interpolation="antialiased", zorder=zorder,
        )
        return

    # Fallback darurat yang tetap mengikuti konstruksi mark resmi:
    # chamfered shield, falcon negative-space disederhanakan, cyan hunter eye.
    shield = [
        (x + 0.18 * size, y + 0.98 * size),
        (x + 0.82 * size, y + 0.98 * size),
        (x + 0.98 * size, y + 0.82 * size),
        (x + 0.98 * size, y + 0.42 * size),
        (x + 0.50 * size, y + 0.02 * size),
        (x + 0.02 * size, y + 0.42 * size),
        (x + 0.02 * size, y + 0.82 * size),
    ]
    ax.add_patch(Polygon(shield, closed=True, facecolor=EMERALD,
                         edgecolor="none", alpha=alpha, zorder=zorder))
    falcon = [
        (x + 0.22 * size, y + 0.76 * size),
        (x + 0.66 * size, y + 0.76 * size),
        (x + 0.82 * size, y + 0.58 * size),
        (x + 0.66 * size, y + 0.44 * size),
        (x + 0.54 * size, y + 0.56 * size),
        (x + 0.42 * size, y + 0.56 * size),
        (x + 0.58 * size, y + 0.40 * size),
        (x + 0.28 * size, y + 0.40 * size),
        (x + 0.28 * size, y + 0.22 * size),
        (x + 0.28 * size, y + 0.62 * size),
        (x + 0.36 * size, y + 0.70 * size),
        (x + 0.28 * size, y + 0.70 * size),
    ]
    ax.add_patch(Polygon(falcon, closed=True, facecolor=BG,
                         edgecolor="none", alpha=alpha, zorder=zorder + 1))
    eye = [
        (x + 0.46 * size, y + 0.63 * size),
        (x + 0.58 * size, y + 0.63 * size),
        (x + 0.52 * size, y + 0.69 * size),
        (x + 0.40 * size, y + 0.69 * size),
    ]
    ax.add_patch(Polygon(eye, closed=True, facecolor=CYAN,
                         edgecolor="none", alpha=alpha, zorder=zorder + 2))


def draw_brand_panel(ax, width: int, height: int) -> None:
    """Panel obsidian + watermark falcon + gradient emerald→cyan di atas."""
    rounded(ax, 24, 24, width - 48, height - 48, CARD, BORDER,
            linewidth=1.2, radius=26, zorder=0)
    draw_logo(ax, width - 410, height * 0.35, 500, alpha=0.032, zorder=0)

    gradient_x, gradient_w = 52, width - 104
    segments = 72
    for i in range(segments):
        x = gradient_x + gradient_w * i / segments
        ax.add_patch(Rectangle(
            (x, height - 34), gradient_w / segments + 1, 6,
            facecolor=lerp_color(EMERALD, CYAN, i / (segments - 1)),
            edgecolor="none", zorder=3,
        ))


def draw_brand_header(ax, width: int, pad: int, top_y: float,
                      subtitle: str) -> float:
    """Header logo resmi + CEKREGO + subtitle + timestamp. Return logo_y."""
    logo_size = 88
    logo_y = top_y - logo_size
    center = (pad + logo_size / 2, logo_y + logo_size / 2)
    for radius, alpha in ((50, 0.20), (60, 0.11)):
        ax.add_patch(Circle(center, radius, fill=False, edgecolor=CYAN,
                            linewidth=1.1, alpha=alpha, zorder=1))
    ax.plot([center[0], center[0] + 52], [center[1], center[1] + 46],
            color=CYAN, linewidth=1.1, alpha=0.28, zorder=1)
    draw_logo(ax, pad, logo_y, logo_size, zorder=5)

    wordmark_x = pad + logo_size + 28
    ax.text(wordmark_x, top_y - 34, "CEKREGO", fontsize=31, color=FG,
            fontweight="bold", family=SANS, va="center", zorder=5)
    ax.text(wordmark_x + 2, top_y - 70, str(subtitle).upper()[:42],
            fontsize=13, color=CYAN, family=MONO, va="center", zorder=5)
    ax.add_patch(Rectangle((wordmark_x + 2, top_y - 88), 54, 4,
                           facecolor=EMERALD, edgecolor="none", zorder=5))

    now = datetime.now(timezone.utc)
    ax.text(width - pad, top_y - 30, now.strftime("%d %b %Y"),
            fontsize=13, color=FG, ha="right", family=MONO,
            va="center", zorder=5)
    ax.text(width - pad, top_y - 58, now.strftime("%H:%M UTC"),
            fontsize=12, color=MUTED, ha="right", family=MONO,
            va="center", zorder=5)
    ax.text(width - pad, top_y - 84, "RADAR FALCON SHIELD",
            fontsize=9.5, color=EMERALD, ha="right", family=MONO,
            va="center", zorder=5)
    return logo_y


def draw_brand_footer(ax, width: int, pad: int, divider_y: float,
                      left_text: str, right_text: str = "cekrego-crypto-bot") -> None:
    """Divider + mini logo + teks footer kiri/kanan."""
    ax.plot([pad, width - pad], [divider_y, divider_y], color=BORDER,
            linewidth=1.0, zorder=2)
    footer_y = divider_y - 34
    draw_logo(ax, pad, footer_y - 15, 30, zorder=5)
    left = str(left_text)
    if len(left) > 62:
        left = left[:61] + "…"
    ax.text(pad + 44, footer_y, left, fontsize=11.5, color=MUTED,
            family=MONO, va="center", zorder=5)
    ax.text(width - pad, footer_y, right_text, fontsize=11.5, color=CYAN,
            ha="right", family=MONO, va="center", zorder=5)
