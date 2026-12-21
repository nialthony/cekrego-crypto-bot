# bot/handlers/watch_handlers.py
"""Watchlist & price alert per user.

/watch            lihat watchlist + harga live
/watch sol        tambah SOL ke watchlist
/unwatch sol      hapus dari watchlist
/alert sol > 200  kabari kalau SOL naik melewati $200
/alert sol < 150  kabari kalau SOL turun melewati $150
/alerts           daftar alert aktif
/delalert 3       hapus alert #3
"""
import asyncio
import html
import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import (
    Message, InlineKeyboardButton, InlineKeyboardMarkup,
)

import bot.database as database
import bot.services as services
from bot.services.price_alerts import parse_alert_args
from bot.utils import (
    fmt_usd_raw, fmt_pct_raw, is_rate_limited,
    resolve_symbol_candidates, send_chat_action_safe,
)

router = Router(name="watch")

MAX_WATCH = 20
MAX_ALERTS = 20

_WATCH_HELP = (
    "👀 <b>Watchlist CekRego</b>\n\n"
    "<code>/watch</code> — lihat watchlist + harga live\n"
    "<code>/watch sol</code> — tambah koin\n"
    "<code>/unwatch sol</code> — hapus koin\n\n"
    "🔔 <b>Price Alert</b>\n"
    "<code>/alert sol &gt; 200</code> — kabari kalau naik melewati $200\n"
    "<code>/alert sol &lt; 150</code> — kabari kalau turun melewati $150\n"
    "<code>/alerts</code> — daftar alert aktif\n"
    "<code>/delalert 3</code> — hapus alert #3"
)


async def _resolve_coin(message: Message, symbol: str):
    resolved = await resolve_symbol_candidates(symbol)
    if resolved.get("status") == "direct":
        return resolved["coin"]
    matches = resolved.get("matches") or []
    if matches:
        # Ambigu: ambil peringkat teratas, tapi kasih tahu user biar tidak salah koin.
        coin = matches[0]
        await message.reply(
            f"ℹ️ Simbol <b>{html.escape(symbol.upper())}</b> ambigu, gw pakai "
            f"<b>{html.escape(coin.get('name') or coin['id'])}</b> "
            f"({html.escape(str(coin.get('symbol') or '').upper())}).",
            parse_mode="HTML")
        return coin
    await message.reply(
        f"❌ Koin <b>{html.escape(symbol.upper())}</b> tidak ditemukan.",
        parse_mode="HTML")
    return None


@router.message(Command("watch", "watchlist"))
async def cmd_watch(message: Message):
    limited, remain = is_rate_limited(message.from_user.id, "watch")
    if limited:
        await message.reply(f"⏳ Tunggu {remain} detik dulu ya 😄")
        return
    parts = (message.text or "").split()
    user_id = message.from_user.id

    if len(parts) >= 2:
        coin = await _resolve_coin(message, parts[1])
        if not coin:
            return
        current = await database.list_watch(user_id)
        if len(current) >= MAX_WATCH and all(
                w["coin_id"] != coin["id"] for w in current):
            await message.reply(
                f"⚠️ Watchlist penuh (maks {MAX_WATCH} koin). "
                "Hapus dulu pakai <code>/unwatch &lt;koin&gt;</code>.",
                parse_mode="HTML")
            return
        added = await database.add_watch(user_id, message.chat.id, coin)
        symbol = str(coin.get("symbol") or parts[1]).upper()
        if added:
            await message.reply(
                f"👀 <b>{html.escape(symbol)}</b> masuk watchlist. "
                "Lihat semua: <code>/watch</code>", parse_mode="HTML")
        else:
            await message.reply(
                f"ℹ️ <b>{html.escape(symbol)}</b> sudah ada di watchlist lu.",
                parse_mode="HTML")
        return

    watch = await database.list_watch(user_id)
    if not watch:
        await message.reply(
            "👀 Watchlist lu masih kosong.\n\n" + _WATCH_HELP, parse_mode="HTML")
        return

    await send_chat_action_safe(message, "typing")
    results = await asyncio.gather(
        *(services.get_price(w["coin_id"]) for w in watch),
        return_exceptions=True)
    lines = ["👀 <b>WATCHLIST</b>", ""]
    buttons = []
    for item, data in zip(watch, results):
        info = {}
        if not isinstance(data, Exception) and data:
            info = data.get(item["coin_id"]) or {}
        price = info.get("usd")
        change = info.get("usd_24h_change")
        if price is None:
            lines.append(f"<b>{html.escape(item['symbol'])}</b> — harga belum tersedia")
        else:
            icon = "🟢" if (change or 0) >= 0 else "🔴"
            lines.append(
                f"{icon} <b>{html.escape(item['symbol'])}</b> "
                f"${fmt_usd_raw(price)} ({fmt_pct_raw(change)} 24h)")
        buttons.append(InlineKeyboardButton(
            text=f"📈 {item['symbol']}",
            callback_data=f"chart:{item['coin_id']}:{item['symbol']}:1"))
    lines.append("")
    lines.append("<i>Tambah: /watch &lt;koin&gt; • Hapus: /unwatch &lt;koin&gt; • "
                 "Alert: /alert sol &gt; 200</i>")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        buttons[i:i + 4] for i in range(0, len(buttons), 4)])
    await message.reply("\n".join(lines), parse_mode="HTML", reply_markup=kb)


@router.message(Command("unwatch"))
async def cmd_unwatch(message: Message):
    parts = (message.text or "").split()
    if len(parts) < 2:
        await message.reply("Usage: <code>/unwatch sol</code>", parse_mode="HTML")
        return
    coin = await _resolve_coin(message, parts[1])
    if not coin:
        return
    removed = await database.remove_watch(message.from_user.id, coin["id"])
    symbol = str(coin.get("symbol") or parts[1]).upper()
    if removed:
        await message.reply(
            f"🗑️ <b>{html.escape(symbol)}</b> dihapus dari watchlist.",
            parse_mode="HTML")
    else:
        await message.reply(
            f"ℹ️ <b>{html.escape(symbol)}</b> memang tidak ada di watchlist lu.",
            parse_mode="HTML")


@router.message(Command("alert"))
async def cmd_alert(message: Message):
    limited, remain = is_rate_limited(message.from_user.id, "alert")
    if limited:
        await message.reply(f"⏳ Tunggu {remain} detik dulu ya 😄")
        return
    args = (message.text or "").split(maxsplit=1)
    parsed = parse_alert_args(args[1]) if len(args) >= 2 else None
    if not parsed:
        await message.reply(
            "🔔 <b>Price Alert</b>\n\n"
            "<code>/alert sol &gt; 200</code> — kabari kalau naik melewati $200\n"
            "<code>/alert sol &lt; 150</code> — kabari kalau turun melewati $150\n"
            "<code>/alerts</code> — daftar alert aktif",
            parse_mode="HTML")
        return
    symbol, condition, target = parsed
    user_id = message.from_user.id
    active = await database.list_alerts(user_id)
    if len(active) >= MAX_ALERTS:
        await message.reply(
            f"⚠️ Alert aktif lu sudah {MAX_ALERTS} (maks). "
            "Hapus dulu pakai <code>/delalert &lt;id&gt;</code>.",
            parse_mode="HTML")
        return
    coin = await _resolve_coin(message, symbol)
    if not coin:
        return

    # Kasih konteks harga sekarang biar user sadar kalau target sudah terlewati.
    data = await services.get_price(coin["id"])
    current = ((data or {}).get(coin["id"]) or {}).get("usd")
    alert_id = await database.create_alert(
        user_id, message.chat.id, coin, condition, target)
    coin_symbol = str(coin.get("symbol") or symbol).upper()
    sign = ">" if condition == "above" else "<"
    text = (
        f"🔔 Alert <b>#{alert_id}</b> aktif: kabari kalau "
        f"<b>{html.escape(coin_symbol)}</b> {sign} <b>${fmt_usd_raw(target)}</b>."
    )
    if current is not None:
        text += f"\nHarga sekarang: <b>${fmt_usd_raw(current)}</b>."
        already = current >= target if condition == "above" else current <= target
        if already:
            text += "\n⚠️ Targetnya sudah terlewati, alert bakal langsung bunyi."
    text += "\n<i>Dicek tiap menit. Daftar: /alerts</i>"
    await message.reply(text, parse_mode="HTML")


@router.message(Command("alerts"))
async def cmd_alerts(message: Message):
    alerts = await database.list_alerts(message.from_user.id)
    if not alerts:
        await message.reply(
            "🔔 Belum ada alert aktif.\n\n"
            "Pasang: <code>/alert sol &gt; 200</code>", parse_mode="HTML")
        return
    lines = ["🔔 <b>ALERT AKTIF</b>", ""]
    for alert in alerts:
        sign = ">" if alert["condition"] == "above" else "<"
        lines.append(
            f"<b>#{alert['id']}</b> {html.escape(alert['symbol'])} {sign} "
            f"${fmt_usd_raw(alert['target_price'])}")
    lines.append("")
    lines.append("<i>Hapus: /delalert &lt;id&gt;</i>")
    await message.reply("\n".join(lines), parse_mode="HTML")


@router.message(Command("delalert"))
async def cmd_delalert(message: Message):
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].lstrip("#").isdigit():
        await message.reply("Usage: <code>/delalert 3</code>", parse_mode="HTML")
        return
    alert_id = int(parts[1].lstrip("#"))
    deleted = await database.delete_alert(message.from_user.id, alert_id)
    if deleted:
        await message.reply(f"🗑️ Alert <b>#{alert_id}</b> dihapus.", parse_mode="HTML")
    else:
        await message.reply(
            f"ℹ️ Alert <b>#{alert_id}</b> tidak ditemukan di daftar lu.",
            parse_mode="HTML")
