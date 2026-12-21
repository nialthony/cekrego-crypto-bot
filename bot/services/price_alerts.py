# bot/services/price_alerts.py
"""Price alert engine: cek alert aktif berkala, kirim notifikasi saat kena.

Harga diambil lewat cache CoinGecko yang sama dengan command /p
(single-flight + stale-while-revalidate), jadi loop ini ringan:
satu fetch per koin unik per menit, bukan per alert.
"""
import asyncio
import html
import logging
import re

import bot.database as database
from bot.utils.formatters import fmt_usd_raw, fmt_pct_raw
from .coingecko import get_price

CHECK_INTERVAL_SEC = 60

_CONDITION_WORDS = {
    ">": "above", ">=": "above", "above": "above", "naik": "above",
    "<": "below", "<=": "below", "below": "below", "turun": "below",
}

_ALERT_RE = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9\- ]*?)\s*(>=|<=|>|<|above|below|naik|turun)\s*"
    r"\$?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*$",
    re.IGNORECASE,
)


def parse_alert_args(text: str):
    """Parse 'sol > 200' / 'btc below 90000' -> (symbol, condition, target)."""
    match = _ALERT_RE.match(text or "")
    if not match:
        return None
    symbol = match.group(1).strip()
    condition = _CONDITION_WORDS[match.group(2).lower()]
    try:
        target = float(match.group(3).replace(",", ""))
    except ValueError:
        return None
    if target <= 0:
        return None
    return symbol, condition, target


def should_trigger(condition: str, target_price: float, current_price) -> bool:
    try:
        current = float(current_price)
    except (TypeError, ValueError):
        return False
    if condition == "above":
        return current >= target_price
    if condition == "below":
        return current <= target_price
    return False


def _alert_message(alert: dict, price: float, change_24h) -> str:
    arrow = "🚀" if alert["condition"] == "above" else "📉"
    direction = "naik melewati" if alert["condition"] == "above" else "turun melewati"
    change_line = ""
    if change_24h is not None:
        change_line = f"\nPerubahan 24 jam: <b>{fmt_pct_raw(change_24h)}</b>"
    return (
        f"{arrow} <b>PRICE ALERT — {html.escape(alert['symbol'])}</b>\n\n"
        f"{html.escape(alert['name'])} {direction} target lu.\n"
        f"Harga sekarang: <b>${fmt_usd_raw(price)}</b>\n"
        f"Target alert: <b>${fmt_usd_raw(alert['target_price'])}</b>"
        f"{change_line}\n\n"
        f"<i>Alert #{alert['id']} selesai. Pasang lagi: "
        f"/alert {alert['symbol'].lower()} {'>' if alert['condition'] == 'above' else '<'} "
        f"{fmt_usd_raw(alert['target_price'])}</i>"
    )


async def check_alerts_once(bot, price_fn=None) -> int:
    """Satu putaran cek semua alert aktif. Return jumlah yang terpicu."""
    price_fn = price_fn or get_price
    alerts = await database.list_active_alerts()
    if not alerts:
        return 0

    by_coin = {}
    for alert in alerts:
        by_coin.setdefault(alert["coin_id"], []).append(alert)

    async def _price_for(coin_id):
        data = await price_fn(coin_id)
        info = (data or {}).get(coin_id) or {}
        return info.get("usd"), info.get("usd_24h_change")

    coin_ids = list(by_coin)
    results = await asyncio.gather(
        *(_price_for(cid) for cid in coin_ids), return_exceptions=True)

    triggered = 0
    for coin_id, result in zip(coin_ids, results):
        if isinstance(result, Exception):
            logging.warning(f"[ALERT] fetch harga {coin_id} gagal: {result}")
            continue
        price, change_24h = result
        if price is None:
            continue
        for alert in by_coin[coin_id]:
            if not should_trigger(alert["condition"], alert["target_price"], price):
                continue
            try:
                from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
                kb = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(
                        text="📈 Chart 1D",
                        callback_data=f"chart:{coin_id}:{alert['symbol']}:1"),
                    InlineKeyboardButton(
                        text="🤖 Analisa AI",
                        callback_data=f"ai_run:{coin_id}"),
                ]])
                await bot.send_message(
                    alert["chat_id"], _alert_message(alert, price, change_24h),
                    parse_mode="HTML", reply_markup=kb)
                triggered += 1
            except Exception as e:
                err = str(e).lower()
                if "blocked" in err or "chat not found" in err or "deactivated" in err:
                    await database.deactivate_user_alerts(alert["user_id"])
                    logging.info(f"[ALERT] user {alert['user_id']} tidak terjangkau, alert dimatikan")
                else:
                    logging.warning(f"[ALERT] kirim ke {alert['chat_id']} gagal: {e}")
                    continue
            await database.mark_alert_triggered(alert["id"])
    return triggered


async def price_alert_loop(bot):
    logging.info("🔔 Price alert loop aktif (cek tiap 60 detik).")
    await asyncio.sleep(20)
    while True:
        try:
            await check_alerts_once(bot)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.error(f"[ALERT] loop error: {e}")
        await asyncio.sleep(CHECK_INTERVAL_SEC)
