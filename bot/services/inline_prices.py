# bot/services/inline_prices.py
"""Format hasil inline mode dengan harga live.

Inline mode lama cuma mengirim teks "1 BTC" yang bergantung bot ada di
grup. Sekarang hasil inline langsung berisi harga + perubahan 24 jam,
jadi bisa dipakai di chat mana pun, termasuk yang tidak ada bot-nya.
"""
import html
import re

from bot.utils.formatters import fmt_usd_raw, fmt_idr_raw, fmt_pct_raw

_AMOUNT_RE = re.compile(
    r"^([0-9]+(?:[.,][0-9]+)?)\s*(rb|k|jt|m)?\s+([a-zA-Z0-9][a-zA-Z0-9\- ]*)$",
    re.IGNORECASE,
)
_MULTIPLIERS = {"rb": 1_000, "k": 1_000, "jt": 1_000_000, "m": 1_000_000}

POPULAR_COINS = [
    {"id": "bitcoin", "name": "Bitcoin", "symbol": "BTC",
     "thumb": "https://assets.coingecko.com/coins/images/1/large/bitcoin.png"},
    {"id": "ethereum", "name": "Ethereum", "symbol": "ETH",
     "thumb": "https://assets.coingecko.com/coins/images/279/large/ethereum.png"},
    {"id": "solana", "name": "Solana", "symbol": "SOL",
     "thumb": "https://assets.coingecko.com/coins/images/4128/large/solana.png"},
    {"id": "binancecoin", "name": "BNB", "symbol": "BNB",
     "thumb": "https://assets.coingecko.com/coins/images/825/large/bnb-icon2_2x.png"},
    {"id": "ripple", "name": "XRP", "symbol": "XRP",
     "thumb": "https://assets.coingecko.com/coins/images/44/large/xrp-symbol-white-128.png"},
    {"id": "dogecoin", "name": "Dogecoin", "symbol": "DOGE",
     "thumb": "https://assets.coingecko.com/coins/images/5/large/dogecoin.png"},
]


def parse_inline_query(text: str):
    """'sol' -> (1.0, 'sol'); '50rb sol' -> (50000.0, 'sol'); '2.5 eth' -> (2.5, 'eth')."""
    cleaned = (text or "").strip()
    match = _AMOUNT_RE.match(cleaned)
    if not match:
        return 1.0, cleaned
    amount = float(match.group(1).replace(",", "."))
    suffix = (match.group(2) or "").lower()
    amount *= _MULTIPLIERS.get(suffix, 1)
    return amount, match.group(3).strip()


def _fmt_amount(amount: float) -> str:
    if amount == int(amount):
        return f"{int(amount):,}"
    return f"{amount:,.6f}".rstrip("0").rstrip(".")


def inline_title(coin: dict, info: dict, amount: float = 1.0) -> str:
    symbol = str(coin.get("symbol") or "?").upper()
    price = (info or {}).get("usd")
    if price is None:
        return f"{coin.get('name') or symbol} ({symbol})"
    change = (info or {}).get("usd_24h_change")
    change_text = f" ({float(change):+.2f}%)" if change is not None else ""
    if amount != 1.0:
        return (f"{_fmt_amount(amount)} {symbol} = "
                f"${fmt_usd_raw(price * amount)}{change_text}")
    return f"{symbol} — ${fmt_usd_raw(price)}{change_text}"


def inline_description(coin: dict, info: dict) -> str:
    name = coin.get("name") or coin.get("id") or ""
    price = (info or {}).get("usd")
    if price is None:
        return f"{name} · harga belum tersedia"
    return f"{name} · tap untuk kirim harga live"


def inline_message(coin: dict, info: dict, amount: float = 1.0) -> str:
    symbol = str(coin.get("symbol") or "?").upper()
    name = html.escape(str(coin.get("name") or symbol))
    info = info or {}
    price = info.get("usd")
    if price is None:
        return (f"👀 <b>{name} ({html.escape(symbol)})</b>\n"
                "Harga live lagi belum tersedia, coba lagi sebentar.\n"
                "<i>via CekRego</i>")
    change = info.get("usd_24h_change")
    icon = "🟢" if (change or 0) >= 0 else "🔴"
    lines = [
        f"{icon} <b>{name} ({html.escape(symbol)})</b>",
        f"Harga: <b>${fmt_usd_raw(price)}</b> "
        f"({fmt_pct_raw(change)} 24h)",
    ]
    if info.get("idr"):
        lines.append(f"Rupiah: <b>Rp{fmt_idr_raw(info['idr'])}</b>")
    if amount != 1.0:
        total_usd = price * amount
        total = f"{_fmt_amount(amount)} {html.escape(symbol)} = " \
                f"<b>${fmt_usd_raw(total_usd)}</b>"
        if info.get("idr"):
            total += f" · <b>Rp{fmt_idr_raw(info['idr'] * amount)}</b>"
        lines.append(total)
    lines.append("<i>via CekRego — radar pasar di Telegram</i>")
    return "\n".join(lines)
