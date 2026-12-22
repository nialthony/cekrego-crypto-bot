# bot/handlers/futures_handlers.py
"""/funding — funding rate, open interest, long/short ratio (OKX, fallback Binance)."""
import asyncio
import html
from datetime import datetime, timedelta, timezone

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from bot.services.futures_data import MAJORS, funding_sentiment, get_futures_data
from bot.utils import fmt_usd_raw, is_rate_limited, send_chat_action_safe

router = Router(name="futures")
WIB = timezone(timedelta(hours=7))


def _fmt_compact_usd(value) -> str:
    if value is None:
        return "-"
    for suffix, scale in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if value >= scale:
            return f"${value / scale:.2f}{suffix}"
    return f"${value:,.0f}"


def _funding_icon(rate_pct: float) -> str:
    if rate_pct >= 0.01:
        return "🔴"  # long crowded
    if rate_pct <= -0.01:
        return "🟢"  # short crowded
    return "⚪"


def _detail_text(data: dict) -> str:
    rate = data["funding_rate_pct"]
    lines = [
        f"📊 <b>{html.escape(data['symbol'])}USDT — {html.escape(data.get('source', 'OKX'))} Futures</b>",
        "",
        f"Mark price: <b>${fmt_usd_raw(data['mark_price'])}</b>",
        f"Funding rate: {_funding_icon(rate)} <b>{rate:+.4f}%</b> "
        f"({funding_sentiment(rate)})",
        f"Open interest: <b>{_fmt_compact_usd(data['open_interest_usd'])}</b>",
    ]
    if data.get("long_ratio") is not None:
        lines.append(
            f"Long/Short akun: <b>{data['long_ratio'] * 100:.1f}% / "
            f"{data['short_ratio'] * 100:.1f}%</b>")
    if data.get("next_funding_time"):
        when = datetime.fromtimestamp(
            data["next_funding_time"] / 1000, tz=WIB)
        lines.append(f"Funding berikutnya: <b>{when.strftime('%H:%M WIB')}</b>")
    lines.append("")
    lines.append("<i>Funding positif = long bayar short. "
                 "Ekstrem = rawan squeeze. NFA. DYOR.</i>")
    return "\n".join(lines)


@router.message(Command("funding", "oi"))
async def cmd_funding(message: Message):
    limited, remain = is_rate_limited(message.from_user.id, "funding")
    if limited:
        await message.reply(f"⏳ Tunggu {remain} detik dulu ya 😄")
        return
    parts = (message.text or "").split()
    await send_chat_action_safe(message, "typing")

    if len(parts) >= 2:
        data = await get_futures_data(parts[1])
        if not data:
            await message.reply(
                f"❌ Pair futures <b>{html.escape(parts[1].upper())}USDT</b> "
                "tidak ditemukan di OKX/Binance.", parse_mode="HTML")
            return
        await message.reply(_detail_text(data), parse_mode="HTML")
        return

    results = await asyncio.gather(
        *(get_futures_data(sym) for sym in MAJORS), return_exceptions=True)
    lines = ["📊 <b>FUNDING &amp; OPEN INTEREST</b>", ""]
    for symbol, data in zip(MAJORS, results):
        if isinstance(data, Exception) or not data:
            lines.append(f"<b>{symbol}</b> — data belum tersedia")
            continue
        rate = data["funding_rate_pct"]
        ls = ""
        if data.get("long_ratio") is not None:
            ls = f" · L/S {data['long_ratio'] * 100:.0f}/{data['short_ratio'] * 100:.0f}"
        lines.append(
            f"{_funding_icon(rate)} <b>{symbol}</b> funding "
            f"<b>{rate:+.4f}%</b> · OI {_fmt_compact_usd(data['open_interest_usd'])}{ls}")
    lines.append("")
    lines.append("<i>Detail: /funding sol · Funding positif = long bayar short.</i>")
    await message.reply("\n".join(lines), parse_mode="HTML")
