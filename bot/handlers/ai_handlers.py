# bot/handlers/ai_handlers.py
import asyncio
import logging
import uuid
from aiogram import Router, F
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
)
from aiogram.filters import Command

from bot.utils import (
    escape_md, fmt_usd_raw, fmt_pct_raw, is_rate_limited, resolve_symbol_candidates,
    extract_first_json, _safe_float, _safe_int, _clamp, _parse_ai_number,
    _normalize_action, _derive_risk_label, send_chat_action_safe
)
from .ai_helpers import (
    _refine_ai_signal, _build_ask_response_markdown, _create_ask_thread,
    _get_ask_thread_by_reply, _append_ask_thread_turn, ASK_THREAD_CACHE
)
from bot.services.x70_signals import (
    get_x70_signals, get_x70_signal_for_coin, format_x70_signal_card
)
import bot.services as services
from bot.services import signal_card
from bot.services.daytrade_setup import fetch_daytrade_setup
from bot.trading.ai_setup import merge_ai_with_engine
from aiogram.types import FSInputFile
import os
import tempfile

router = Router()


@router.message(Command("ai"))
async def cmd_ai(message: Message):
    limited, remain = is_rate_limited(message.from_user.id, "ai")
    if limited:
        await message.reply(f"⏳ Santuy bro, tunggu {remain} detik dulu ya 😄", parse_mode=None)
        return

    content = message.text or message.caption or ""
    parts = content.split()

    if len(parts) < 2:
        await message.reply(
            "🤖 *AI Market Sniper* 🎯\n\n"
            "Strategi: _Mesin day\\-trade ORB OKX \\+ konteks AI_\n"
            "Usage: `/ai [symbol]`\n"
            "Example: `/ai sol`",
            parse_mode="MarkdownV2"
        )
        return

    symbol = parts[1].lower()
    msg_wait = await message.reply(
        f"🔍 _Scanning Market & Hype for '{escape_md(symbol)}'\\.\\.\\._",
        parse_mode="MarkdownV2"
    )

    try:
        resolved = await resolve_symbol_candidates(symbol)
        status = resolved.get("status")

        if status == "not_found":
            await msg_wait.edit_text("❌ Koin tidak ditemukan\\.", parse_mode="MarkdownV2")
            return

        if status == "direct":
            coin = resolved.get("coin", {})
            await run_ai_analysis(msg_wait, coin['id'])
            return

        matches = resolved.get("matches", [])[:5]
        if not matches:
            await msg_wait.edit_text("❌ Koin tidak ditemukan\\.", parse_mode="MarkdownV2")
            return

        keyboard = []
        for coin in matches:
            rank = coin.get('market_cap_rank')
            rank_str = f"#{rank}" if rank else "N/A"
            btn_text = f"{coin.get('name')} ({coin.get('symbol')}) {rank_str}"
            keyboard.append([InlineKeyboardButton(text=btn_text[:60], callback_data=f"ai_sel:{coin.get('id')}")])

        kb = InlineKeyboardMarkup(inline_keyboard=keyboard)
        await msg_wait.edit_text(
            "🤖 Pilih koin untuk dianalisa:",
            parse_mode="MarkdownV2",
            reply_markup=kb
        )

    except Exception as e:
        logging.error(f"AI Cmd Error: {e}")
        await msg_wait.edit_text("❌ Terjadi kesalahan sistem\\.", parse_mode="MarkdownV2")


@router.callback_query(F.data.startswith("ai_sel:"))
async def callback_ai_select(call: CallbackQuery):
    await call.answer()
    coin_id = call.data.split(":")[1]
    await call.message.edit_reply_markup(reply_markup=None)
    await call.message.edit_text("_Analyzing Data & Searching News\\.\\.\\._", parse_mode="MarkdownV2")
    await run_ai_analysis(call.message, coin_id)


@router.callback_query(F.data.startswith("ai_run:"))
async def callback_ai_run(call: CallbackQuery):
    await call.answer("Running AI analysis...")
    coin_id = call.data.split(":", 1)[1]
    msg_txt = (call.message.text or call.message.caption or "") if call.message else ""
    if "CEKREGO" in msg_txt.upper() or "AI PREDICTION:" in msg_txt:
        await run_ai_analysis(call.message, coin_id)
    else:
        msg_wait = await call.message.reply("_Analyzing Data & Searching News\\.\\.\\._", parse_mode="MarkdownV2")
        await run_ai_analysis(msg_wait, coin_id)


async def run_ai_analysis(message_obj, coin_id):
    await send_chat_action_safe(message_obj, "upload_photo")
    try:
        analysis = await services.get_market_analysis(coin_id)

        if not analysis or not analysis.get('gemini'):
            await message_obj.edit_text("Data tidak cukup / AI error\\.", parse_mode="MarkdownV2")
            return

        coin = analysis['coin']
        gemini_data = analysis['gemini']  # {text, sources}
        tech = analysis['tech']

        ai_json = extract_first_json(gemini_data.get('text', ''))
        if not ai_json:
            ai_json = {"action": "WAIT", "reasoning": "Parse Error", "confidence": 0}
        validated = _refine_ai_signal(ai_json, tech, coin)
        ai_json = validated["signal"]

        # Setup final dari mesin day-trade (ORB OKX, data publik, tanpa
        # API key user); Gemini tetap narasi/sentimen. Simbol tidak ada
        # di OKX / data gagal -> engine None -> jalur AI lama apa adanya.
        engine = await fetch_daytrade_setup(coin.get('symbol') or '')
        merged = merge_ai_with_engine(ai_json, engine)
        ai_json = merged["signal"]
        setup_source = merged["setup_source"]
        engine = merged["engine"]

        action = _normalize_action(ai_json.get("action"))
        if action == "WAIT":
            sig_icon = "WAIT / NEUTRAL"
            entry_display = "N/A"
            tp_display = "N/A"
            sl_display = "N/A"
        elif action == "LONG":
            sig_icon = "LONG / BUY"
            entry_display = fmt_usd_raw(_safe_float(ai_json.get("entry")))
            tp_display = fmt_usd_raw(_safe_float(ai_json.get("takeProfit")))
            sl_display = fmt_usd_raw(_safe_float(ai_json.get("stopLoss")))
        else:
            sig_icon = "SHORT / SELL"
            entry_display = fmt_usd_raw(_safe_float(ai_json.get("entry")))
            tp_display = fmt_usd_raw(_safe_float(ai_json.get("takeProfit")))
            sl_display = fmt_usd_raw(_safe_float(ai_json.get("stopLoss")))

        risk_score_int = _clamp(_safe_int(ai_json.get("risk_score"), 0), 0, 10)
        risk_label = str(ai_json.get("risk_label") or _derive_risk_label(risk_score_int))
        rrr_raw = ai_json.get("rrr", "N/A")
        rrr = f"{_safe_float(rrr_raw):.2f}" if _parse_ai_number(rrr_raw) is not None and action != "WAIT" else "N/A"
        pos_risk = str(ai_json.get("position_risk_pct", "N/A"))
        confidence = _clamp(_safe_int(ai_json.get('confidence'), 0), 0, 100)
        setup_quality = _clamp(_safe_int(ai_json.get("setup_quality"), 0), 0, 100)
        tech_action = validated.get("tech_action", "WAIT")
        tech_points = validated.get("tech_points", "L0/S0")

        news_summary = escape_md(ai_json.get('news_summary', 'No major news found.'))

        sources_text = ""
        raw_sources = gemini_data.get('sources', []) or []
        if raw_sources:
            sources_text = ">*Sources:*\n"
            for src in raw_sources[:3]:
                title = escape_md(src.get('title', 'Source'))
                url = src.get('url', '')
                sources_text += f"• [{title}]({url})\n"

        price = fmt_usd_raw(coin.get('current_price', 0))
        change = coin.get('price_change_percentage_24h', 0) or 0
        sign = "+" if change >= 0 else ""
        conf_str = f"{confidence}%"
        setup_str = f"{setup_quality}/100"
        sym_lower = (coin.get('symbol') or coin_id).lower()

        final_text = (
            f"```\n"
            f"AI PREDICTION: {coin.get('name','').upper()}\n"
            f"----------------------------------------\n"
            f"Price  : ${price} ({sign}{fmt_pct_raw(change)})\n"
            f"Conf   : {conf_str} | Setup: {setup_str}\n"
            f"Bias   : {tech.get('global_bias','-')} | RSI: {float(tech.get('rsi',0)):.1f}\n"
            f"Risk   : {risk_label} ({risk_score_int}/10) | RRR: {rrr} | Risk/Trade: {pos_risk}\n"
            f"Tech   : {tech_action} ({tech_points})\n"
            f"Setup  : {setup_source}\n"
            f"----------------------------------------\n"
            f"SIGNAL : {sig_icon}\n"
            f"ENTRY  : {entry_display}\n"
            f"TP     : {tp_display}\n"
            f"SL     : {sl_display}\n"
            f"----------------------------------------\n"
            f"Reasoning:\n"
            f"{ai_json.get('reasoning','-')}\n"
            f"```\n"
            f">*Market News:*\n"
            f">_{news_summary}_\n"
            f">{sources_text}\n"
            f"_Disclaimer: AI Prediction based on Tech\\+Fund data\\. DYOR\\._"
        )

        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="Chart 1H", callback_data=f"chart:{coin_id}:{sym_lower}:1h"),
                InlineKeyboardButton(text="Chart 4H", callback_data=f"chart:{coin_id}:{sym_lower}:4h"),
                InlineKeyboardButton(text="Chart 1D", callback_data=f"chart:{coin_id}:{sym_lower}:1"),
            ],
            [
                InlineKeyboardButton(text="Refresh AI", callback_data=f"ai_run:{coin_id}"),
            ]
        ])

        # ---- Kartu identitas CEKREGO (gambar), fallback teks ----
        card = {
            "header": "AI MARKET SNIPER",
            "coin": coin.get('name', coin_id),
            "symbol": coin.get('symbol', ''),
            "price": price,
            "change_pct": change,
            "signal": sig_icon.split(" /")[0],
            "rows": [("ENTRY", entry_display), ("TAKE PROFIT", tp_display),
                     ("STOP LOSS", sl_display),
                     ("RISK / TRADE", pos_risk)],
            "bars": [("CONFIDENCE", confidence), ("SETUP QUALITY", setup_quality)],
            "meta": [("BIAS", tech.get('global_bias', '-')),
                     ("RSI", f"{float(tech.get('rsi', 0)):.1f}"),
                     ("RISK", f"{risk_label} {risk_score_int}/10"),
                     ("RRR", rrr), ("TECH", f"{tech_action} {tech_points}"),
                     ("24H", f"{sign}{fmt_pct_raw(change)}%")]
                    + ([("SETUP", "MESIN OKX"),
                        ("ORB 5M", str(engine.get('state', '-')).upper()),
                        ("RANGE", f"{fmt_usd_raw(engine.get('range_low') or 0)}"
                                  f"-{fmt_usd_raw(engine.get('range_high') or 0)}")]
                       if engine else [("SETUP", "AI")]),
            "reasoning": str(ai_json.get('reasoning', '-')),
            "news": str(ai_json.get('news_summary', 'No major news found.')),
            "footer": ("Setup mesin day-trade OKX (ORB 5m) + konteks AI. DYOR."
                       if engine else
                       "AI Prediction based on Tech+Fund data. DYOR."),
        }
        img_path = os.path.join(tempfile.gettempdir(),
                                f"cekrego_ai_{coin_id}_{uuid.uuid4().hex[:8]}.png")
        # Render matplotlib ~0,5 dtk: jangan blokir event loop user lain.
        rendered = await asyncio.to_thread(signal_card.render_signal_card, card, img_path)
        if rendered:
            caption = (f"🤖 <b>{coin.get('name', coin_id)}</b> — {sig_icon} @ ${price}\n"
                       f"Setup: {setup_source}")
            if raw_sources:
                caption += "\n\nSources:\n" + "\n".join(
                    f"• <a href=\"{s.get('url', '')}\">{str(s.get('title', 'Source'))[:60]}</a>"
                    for s in raw_sources[:3])
            await message_obj.answer_photo(
                FSInputFile(rendered), caption=caption, parse_mode="HTML",
                reply_markup=kb)
            try:
                await message_obj.delete()
            except Exception:
                pass
            return

        await message_obj.edit_text(final_text, parse_mode="MarkdownV2", reply_markup=kb, disable_web_page_preview=True)

    except Exception as e:
        logging.error(f"Run AI Error: {e}")
        await message_obj.edit_text(f"Error: `{escape_md(str(e))}`", parse_mode="MarkdownV2")


@router.message(Command("ask"))
async def cmd_ask_general(message: Message):
    limited, remain = is_rate_limited(message.from_user.id, "ask")
    if limited:
        await message.reply(f"⏳ Tunggu {remain} detik dulu ya, biar bot gak ngos-ngosan 😅", parse_mode=None)
        return

    content = message.text or message.caption or ""
    parts = content.split(maxsplit=1)

    if len(parts) < 2:
        await message.reply(
            "🤖 *Fitur Tanya AI*\n\n"
            "Gunakan command ini untuk bertanya apa saja (Umum, Coding, Sejarah, dll\\.)\n"
            "Contoh:\n"
            "`/ask Siapa penemu lampu pijar?`\n"
            "`/ask Buatkan resep nasi goreng`",
            parse_mode="MarkdownV2"
        )
        return

    query = parts[1].strip()
    msg_wait = await message.reply("🤔 _Sedang berpikir\\.\\.\\._", parse_mode="MarkdownV2")

    await message.bot.send_chat_action(message.chat.id, "typing")

    try:
        response = await services.ask_general_question(query)

        if not response or not response.get('text'):
            await msg_wait.edit_text("❌ Maaf, AI sedang sibuk atau error\\.", parse_mode="MarkdownV2")
            return

        final_response = _build_ask_response_markdown(response)
        await msg_wait.edit_text(final_response, parse_mode="MarkdownV2", disable_web_page_preview=True)
        _create_ask_thread(
            chat_id=message.chat.id,
            bot_message_id=msg_wait.message_id,
            user=message.from_user,
            user_text=query,
            bot_text=(response or {}).get("text", "")
        )

    except Exception as e:
        logging.error(f"Ask Cmd Error: {e}")
        await msg_wait.edit_text("❌ Terjadi kesalahan sistem\\.", parse_mode="MarkdownV2")


# --- ASK THREAD CONTINUATION (fallback reply handler, keep near end) ---
@router.message(F.reply_to_message, F.text)
async def handle_ask_reply_thread(message: Message):
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return

    replied = message.reply_to_message
    if not replied or not replied.from_user or not replied.from_user.is_bot:
        return

    _, thread = _get_ask_thread_by_reply(message.chat.id, replied.message_id)
    if not thread:
        return

    limited, remain = is_rate_limited(message.from_user.id, "ask")
    if limited:
        await message.reply(f"⏳ Tunggu {remain} detik dulu ya, biar bot gak ngos-ngosan 😅", parse_mode=None)
        return

    msg_wait = await message.reply("🤔 _Sedang berpikir\\.\\.\\._", parse_mode="MarkdownV2")
    await message.bot.send_chat_action(message.chat.id, "typing")

    try:
        response = await services.ask_general_question(text, history=thread.get("history") or [])
        if not response or not response.get("text"):
            await msg_wait.edit_text("❌ Maaf, AI sedang sibuk atau error\\.", parse_mode="MarkdownV2")
            return

        final_response = _build_ask_response_markdown(response)
        await msg_wait.edit_text(final_response, parse_mode="MarkdownV2", disable_web_page_preview=True)
        _append_ask_thread_turn(
            chat_id=message.chat.id,
            replied_bot_message_id=replied.message_id,
            new_bot_message_id=msg_wait.message_id,
            user=message.from_user,
            user_text=text,
            bot_text=(response or {}).get("text", "")
        )
    except Exception as e:
        logging.error(f"Ask Reply Thread Error: {e}")
        await msg_wait.edit_text("❌ Terjadi kesalahan sistem\\.", parse_mode="MarkdownV2")


def _x70_to_card(signal) -> dict:
    """Map sinyal x70 ke format kartu gambar CekRego."""
    direction = str(signal.get("direction", "NEUTRAL")).upper()
    sig = {"BULLISH": "LONG", "BEARISH": "SHORT"}.get(direction, "WAIT")
    entry = float(signal.get("entryPrice") or 0.0)
    sl = float(signal.get("stopLoss") or 0.0)
    tp = float(signal.get("takeProfit") or 0.0)
    lev = int(signal.get("leverage") or 2)
    rrr = float(signal.get("riskRewardRatio") or 0.0)

    def _fmt(val):
        if val >= 100:
            return f"${val:,.2f}"
        if val >= 1:
            return f"${val:,.4f}"
        return f"${val:,.6f}"

    md = signal.get("marketData") or ["Volume & orderbook analysis active"]
    tags = signal.get("tags") or []
    return {
        "header": "X70 QUANT SIGNAL",
        "coin": str(signal.get("coin", "CRYPTO")).upper(),
        "symbol": str(signal.get("coin", "")).upper(),
        "price": _fmt(entry),
        "change_pct": None,  # x70 tidak memberi perubahan 24h; jangan tampilkan +0.00%
        "signal": sig,
        "rows": [("ENTRY", _fmt(entry)), ("TAKE PROFIT", _fmt(tp)),
                 ("STOP LOSS", _fmt(sl)), ("LEVERAGE", f"{lev}x")],
        "bars": [("CONFIDENCE", int(signal.get("confidence") or 0))],
        "meta": [("R/R", f"1:{rrr:.1f}"), ("SOURCE", "signals.x70.ai"),
                 ("TAGS", ", ".join(f"#{t}" for t in tags[:3]) or "-")],
        "reasoning": " | ".join(str(i) for i in md[:3]),
        "news": "",
        "footer": "Quant signal via signals.x70.ai. NFA. DYOR.",
    }


@router.message(Command("signals", "x70"))
async def cmd_x70_signals(message: Message):
    """Live quant signals dari signals.x70.ai — dikirim sebagai KARTU GAMBAR."""
    user_id = message.from_user.id if message.from_user else 0
    limited, remain = is_rate_limited(user_id, "signals")
    if limited:
        await message.reply(f"⏳ Tunggu {remain} detik...")
        return

    parts = (message.text or "").strip().split()
    target_coin = parts[1].upper() if len(parts) > 1 else None

    if target_coin:
        signal = await get_x70_signal_for_coin(target_coin)
        if not signal:
            await message.reply(
                f"Belum ada sinyal quant aktif untuk #{target_coin} di <code>signals.x70.ai</code>.\n"
                f"Gunakan <code>/signals</code> untuk melihat seluruh sinyal quant yang sedang aktif.",
                parse_mode="HTML"
            )
            return
        await _send_x70_image(message, signal)
        return

    signals = await get_x70_signals(limit=3)
    if not signals:
        await message.reply(
            "Belum ada sinyal quant aktif di <code>signals.x70.ai</code> saat ini. Coba beberapa saat lagi.",
            parse_mode="HTML"
        )
        return
    for s in signals[:2]:
        await _send_x70_image(message, s)


async def _send_x70_image(message: Message, signal):
    """Kirim satu sinyal x70 sebagai kartu gambar; fallback teks HTML."""
    await send_chat_action_safe(message, "upload_photo")
    card = _x70_to_card(signal)
    img_path = os.path.join(tempfile.gettempdir(),
                            f"cekrego_x70_{card['coin']}_{uuid.uuid4().hex[:8]}.png")
    rendered = await asyncio.to_thread(signal_card.render_signal_card, card, img_path)
    if rendered:
        try:
            await message.reply_photo(
                FSInputFile(rendered),
                caption=f"📡 <b>{card['coin']}</b> — {card['signal']} "
                        f"(x70 quant signal)",
                parse_mode="HTML")
            return
        except Exception:
            logging.warning("kirim kartu x70 gagal, fallback teks")
    await message.reply(format_x70_signal_card(signal), parse_mode="HTML")
