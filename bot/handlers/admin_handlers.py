import re
import time
import hashlib
import logging
from datetime import datetime

from aiogram import Router, F
from aiogram.types import (
    Message, InlineQuery, InlineQueryResultArticle, InputTextMessageContent
)
from aiogram.filters import Command

from config import ADMIN_ID
from bot.utils import (
    escape_md, fmt_usd_raw, fmt_idr_raw, fmt_pct_raw,
    _fit_cell, _fmt_compact, _safe_float
)

import bot.database as database
import bot.services as services

router = Router()

def _build_admin_stats_text(stats: dict):
    top_rows = stats.get("top_commands") or []
    lines = []
    lines.append("ADMIN ANALYTICS DASHBOARD")
    lines.append("=" * 72)
    lines.append(f"TOTAL CHATS      : {stats.get('total_chats', 0)}")
    lines.append(f"PRIVATE / GROUP  : {stats.get('private_chats', 0)} / {stats.get('group_chats', 0)}")
    lines.append(f"ACTIVE 24H/7D/30D: {stats.get('active_24h', 0)} / {stats.get('active_7d', 0)} / {stats.get('active_30d', 0)}")
    lines.append(f"TOTAL MESSAGES   : {stats.get('total_messages', 0)}")
    lines.append(f"MSG 24H / 7D     : {stats.get('msg_24h', 0)} / {stats.get('msg_7d', 0)}")
    lines.append(f"CMD 24H / 7D     : {stats.get('cmd_24h', 0)} / {stats.get('cmd_7d', 0)}")
    lines.append(f"SUB DAILY       : {stats.get('daily_subscribers', 0)}")
    lines.append("")
    lines.append("TOP COMMANDS (7D)")
    lines.append(f"{'No':>2} {'Command':<20} {'Hits':>6}")
    lines.append("-" * 72)
    for i, row in enumerate(top_rows[:10], 1):
        cmd = str(row[0] or "-")[:20]
        hits = int(row[1] or 0)
        lines.append(f"{i:>2} {cmd:<20} {hits:>6}")
    if not top_rows:
        lines.append("No command data yet.")
    return "```\n" + "\n".join(lines) + "\n```"

def _fmt_ago_short(ts_ms: int):
    try:
        ts = int(ts_ms) / 1000 if int(ts_ms) > 10_000_000_000 else int(ts_ms)
    except:
        return "-"
    delta = max(int(time.time() - ts), 0)
    if delta < 60:
        return f"{delta}s"
    if delta < 3600:
        return f"{delta // 60}m"
    if delta < 86400:
        return f"{delta // 3600}h"
    return f"{delta // 86400}d"

def _build_liq_table_text(events: list, status: dict, label: str = "ALL"):
    header = f"{'No':>2} {'SYM':<10} {'Side':<5} {'Notional':>10} {'Price':>12} {'Ago':>5}"
    lines = ["LIQUIDATION FEED", f"FILTER: {label}", header, "-" * len(header)]

    long_total = 0.0
    short_total = 0.0
    for i, ev in enumerate(events[:20], 1):
        side = str(ev.get("side") or "-").upper()
        notion = _safe_float(ev.get("notional_usd"))
        if side == "LONG":
            long_total += notion
        elif side == "SHORT":
            short_total += notion
        lines.append(
            f"{i:>2} "
            f"{_fit_cell(ev.get('symbol', '-'), 10)} "
            f"{_fit_cell(side, 5)} "
            f"{_fit_cell(_fmt_compact(notion), 10)} "
            f"{_fit_cell(fmt_usd_raw(ev.get('price') or 0), 12)} "
            f"{_fit_cell(_fmt_ago_short(ev.get('timestamp') or 0), 5)}"
        )

    lines.append("")
    lines.append(f"LONG liq : {_fmt_compact(long_total)} USD")
    lines.append(f"SHORT liq: {_fmt_compact(short_total)} USD")
    lines.append(
        f"WS: {'ON' if status.get('connected') else 'OFF'} | "
        f"Buffer: {status.get('buffer_size', 0)} | "
        f"Last: {_fmt_ago_short(status.get('last_ws_ts') or 0)}"
    )
    return "```\n" + "\n".join(lines) + "\n```"



# ==============================================================================
# ⚡ INLINE MODE HANDLER — harga live, bisa dipakai di chat mana pun
# ==============================================================================
@router.inline_query()
async def inline_query_handler(query: InlineQuery):
    try:
        import asyncio
        from bot.services.inline_prices import (
            POPULAR_COINS, inline_description, inline_message, inline_title,
            parse_inline_query,
        )
        text = (query.query or "").strip()
        amount, keyword = parse_inline_query(text)

        if not keyword:
            coins = POPULAR_COINS
        else:
            coins = (await services.search_coin(keyword))[:6]

        async def _info(coin):
            data = await services.get_price(coin.get('id'))
            return (data or {}).get(coin.get('id')) or {}

        infos = await asyncio.gather(
            *(_info(coin) for coin in coins), return_exceptions=True)

        results = []
        for coin, info in zip(coins, infos):
            if isinstance(info, Exception):
                info = {}
            coin_id = coin.get('id')
            result_id = hashlib.md5(
                f"{coin_id}_{amount}".encode()).hexdigest()
            results.append(
                InlineQueryResultArticle(
                    id=result_id,
                    title=inline_title(coin, info, amount),
                    description=inline_description(coin, info),
                    thumbnail_url=coin.get('large') or coin.get('thumb'),
                    input_message_content=InputTextMessageContent(
                        message_text=inline_message(coin, info, amount),
                        parse_mode="HTML",
                    ),
                )
            )

        # cache_time pendek: harga live jangan basi di sisi Telegram.
        await query.answer(results, cache_time=10, is_personal=False)

    except Exception as e:
        logging.error(f"Inline Query Error: {e}")
        await query.answer([], cache_time=5)





