# bot/services/compare_coins.py
"""Format perbandingan dua koin untuk /compare."""
import html

from bot.utils.formatters import fmt_usd_raw, fmt_pct_raw


def _compact_usd(value) -> str:
    if value is None:
        return "-"
    value = float(value)
    for suffix, scale in (("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if value >= scale:
            return f"${value / scale:.2f}{suffix}"
    return f"${value:,.0f}"


def _row(label, a_text, b_text, winner=None):
    a_mark = " 🏆" if winner == "a" else ""
    b_mark = " 🏆" if winner == "b" else ""
    return (f"{label}\n"
            f"  {a_text}{a_mark}\n"
            f"  {b_text}{b_mark}")


def build_compare_text(coin_a: dict, info_a: dict,
                       coin_b: dict, info_b: dict) -> str:
    sym_a = str(coin_a.get("symbol") or "?").upper()
    sym_b = str(coin_b.get("symbol") or "?").upper()
    name_a = html.escape(str(coin_a.get("name") or sym_a))
    name_b = html.escape(str(coin_b.get("name") or sym_b))
    info_a, info_b = info_a or {}, info_b or {}

    price_a, price_b = info_a.get("usd"), info_b.get("usd")
    change_a = info_a.get("usd_24h_change")
    change_b = info_b.get("usd_24h_change")
    mcap_a, mcap_b = info_a.get("usd_market_cap"), info_b.get("usd_market_cap")
    vol_a, vol_b = info_a.get("usd_24h_vol"), info_b.get("usd_24h_vol")

    def winner(val_a, val_b):
        if val_a is None or val_b is None or val_a == val_b:
            return None
        return "a" if val_a > val_b else "b"

    lines = [
        f"⚔️ <b>{name_a} ({html.escape(sym_a)}) vs "
        f"{name_b} ({html.escape(sym_b)})</b>",
        "",
        _row("💲 Harga",
             f"{sym_a}: <b>${fmt_usd_raw(price_a)}</b>",
             f"{sym_b}: <b>${fmt_usd_raw(price_b)}</b>"),
        _row("📈 Perubahan 24 jam",
             f"{sym_a}: <b>{fmt_pct_raw(change_a)}</b>",
             f"{sym_b}: <b>{fmt_pct_raw(change_b)}</b>",
             winner(change_a, change_b)),
        _row("🏦 Market cap",
             f"{sym_a}: <b>{_compact_usd(mcap_a)}</b>",
             f"{sym_b}: <b>{_compact_usd(mcap_b)}</b>",
             winner(mcap_a, mcap_b)),
        _row("🔊 Volume 24 jam",
             f"{sym_a}: <b>{_compact_usd(vol_a)}</b>",
             f"{sym_b}: <b>{_compact_usd(vol_b)}</b>",
             winner(vol_a, vol_b)),
    ]

    if mcap_a and mcap_b and price_a:
        if mcap_a < mcap_b:
            multiple = mcap_b / mcap_a
            lines += ["",
                      f"🔄 Kalau {sym_a} menyamai market cap {sym_b} "
                      f"({multiple:.1f}x), harga {sym_a} ≈ "
                      f"<b>${fmt_usd_raw(price_a * multiple)}</b>."]
        elif mcap_b < mcap_a and price_b:
            multiple = mcap_a / mcap_b
            lines += ["",
                      f"🔄 Kalau {sym_b} menyamai market cap {sym_a} "
                      f"({multiple:.1f}x), harga {sym_b} ≈ "
                      f"<b>${fmt_usd_raw(price_b * multiple)}</b>."]
    lines.append("<i>NFA. DYOR.</i>")
    return "\n".join(lines)
