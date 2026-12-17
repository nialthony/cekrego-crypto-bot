# bot/handlers/trading_handlers.py
"""Handler Telegram untuk pipeline day-trading Zoomex.

Commands (khusus ADMIN):
  /scan            - scan ORB seluruh USDT-perp likuid
  /plan <SYM> [short] - entry timer + exit plan (stop/target) untuk symbol
  /sim <SYM> [short]  - Time Machine: odds sebelum risk
  /trade <SYM> <long|short> [max_loss_usdt] - sizing + risk gate + konfirmasi 2 langkah
  /positions       - posisi terbuka di Zoomex
  /close <SYM>     - market close posisi (reduce-only)
  /journal         - statistik trade journal
"""
import logging
import uuid
from typing import Dict, Optional

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

import config
from bot.services.zoomex import ZoomexClient, ZoomexError
from bot.trading import scanner, entry as entry_mod, exitplan, timemachine, sizer, risk, journal

logger = logging.getLogger(__name__)
router = Router(name="trading")

DB_NAME = getattr(config, "DB_NAME", "crypto_bot.db")

_pending: Dict[int, Dict] = {}  # chat_id -> order draft menunggu konfirmasi


def _client() -> ZoomexClient:
    return ZoomexClient(config.ZOOMEX_API_KEY, config.ZOOMEX_SECRET_KEY,
                         testnet=config.ZOOMEX_TESTNET)


def _admin_only(message: Message) -> bool:
    return message.from_user and message.from_user.id == config.ADMIN_ID


def _fmt(x: float, nd: int = 4) -> str:
    return f"{x:,.{nd}f}".rstrip("0").rstrip(".")


@router.message(Command("scan"))
async def cmd_scan(message: Message):
    if not _admin_only(message):
        return
    status = await message.answer("🔍 Scan ORB USDT-perp...")
    try:
        zx = _client()
        tickers = await zx.get_tickers()
        # kandidat: top turnover saja biar hemat request
        cands = [t for t in tickers
                 if t.get("symbol", "").endswith("USDT")
                 and float(t.get("turnover24h") or 0) >= config.SCAN_MIN_TURNOVER_USD][:30]
        klines = {}
        for t in cands:
            try:
                klines[t["symbol"]] = await zx.get_klines(t["symbol"], interval="5", limit=60)
            except ZoomexError:
                continue
        hits = scanner.scan_orb(tickers, klines,
                                min_turnover_usd=config.SCAN_MIN_TURNOVER_USD)
        if not hits:
            return await status.edit_text("📉 Belum ada ORB breakout yang confirmed hari ini.")
        lines = ["🎯 <b>ORB Breakout (confirmed close)</b>", ""]
        for h in hits:
            lines.append(
                f"• <b>{h['symbol']}</b>  {_fmt(h['last'])}  "
                f"(+{h['pct_over_range']:.2f}% over range, "
                f"24h {h['price24hPcnt']:+.1f}%)"
            )
        lines.append("")
        lines.append("Lanjut: /plan <symbol> buat cek entry & exit plan.")
        await status.edit_text("\n".join(lines))
    except ZoomexError as e:
        await status.edit_text(f"❌ Zoomex error: {e}")


@router.message(Command("plan"))
async def cmd_plan(message: Message):
    if not _admin_only(message):
        return
    parts = (message.text or "").split()
    if len(parts) < 2:
        return await message.reply("Pake: /plan BTCUSDT [short]")
    sym = parts[1].upper()
    side = "short" if len(parts) > 2 and parts[2].lower().startswith("s") else "long"
    status = await message.answer(f"⏳ Menyusun plan {sym} {side}...")
    try:
        zx = _client()
        candles = await zx.get_klines(sym, interval="5", limit=288)
        if len(candles) < 20:
            return await status.edit_text("Data candle kurang.")
        rng = scanner.session_range(candles)
        if rng is None:
            return await status.edit_text("Opening range hari ini belum ketemu.")
        state = entry_mod.check_entry(candles, rng, side=side)
        lo, hi = rng
        plan = exitplan.build_plan(sym, side, state["trigger_price"] or candles[-1][4],
                                  rng=rng, candles=candles)
        env_mode = "TESTNET 🧪" if config.ZOOMEX_TESTNET else "LIVE ⚠️"
        text = (
            f"📋 <b>Plan {sym} {side.upper()}</b>  ({env_mode})\n"
            f"Range 00UTC: {_fmt(lo)} – {_fmt(hi)}\n"
            f"Entry timer: <b>{state['state'].upper()}</b>"
            + (f" @ {_fmt(state['trigger_price'])}" if state.get("trigger_price") else "") + "\n"
            f"Stop ({plan['stop_mode']}): <code>{_fmt(plan['stop'])}</code>\n"
            f"Target ({plan['rr']:.1f}R): <code>{_fmt(plan['target'])}</code>\n"
            f"Risk/unit: {_fmt(plan['risk_per_unit'])}\n\n"
            f"Simulasi dulu? /sim {sym}" + (" short" if side == "short" else "")
        )
        await status.edit_text(text)
    except (ZoomexError, ValueError) as e:
        await status.edit_text(f"❌ {e}")


@router.message(Command("sim"))
async def cmd_sim(message: Message):
    if not _admin_only(message):
        return
    parts = (message.text or "").split()
    if len(parts) < 2:
        return await message.reply("Pake: /sim BTCUSDT [short]")
    sym = parts[1].upper()
    side = "short" if len(parts) > 2 and parts[2].lower().startswith("s") else "long"
    status = await message.answer(f"⏳ Time Machine {sym}...")
    try:
        zx = _client()
        candles = await zx.get_klines(sym, interval="5", limit=1000)
        rng = scanner.session_range(candles)
        if rng is None:
            return await status.edit_text("Range hari ini belum ada.")
        price = candles[-1][4]
        plan = exitplan.build_plan(sym, side, price, rng=rng, candles=candles)
        tm = timemachine.run_timemachine(plan, candles,
                                        replays=config.TIMEMACHINE_REPLAYS)
        s, h = tm["sim"], tm["history"]
        text = (
            f"⏮ <b>Time Machine {sym} {side.upper()}</b>\n"
            f"Entry {_fmt(plan['entry'])} | SL {_fmt(plan['stop'])} | TP {_fmt(plan['target'])}\n\n"
            f"<b>Monte Carlo ({config.TIMEMACHINE_REPLAYS:,} replay):</b>\n"
            f"• TP duluan: {s['target']}%\n"
            f"• SL duluan: {s['stop']}%\n"
            f"• Masih open 1 jam: {s['open']}%\n\n"
            f"<b>Historical replay:</b> fired {h['fired']}x — "
            f"TP {h['target']}, SL {h['stop']}, netral {h['neither']}\n\n"
            f"Verdict: <b>{tm['verdict']}</b>\n"
            f"<i>Simulasi ≠ prediksi. Live ≠ testnet.</i>"
        )
        await status.edit_text(text)
    except (ZoomexError, ValueError) as e:
        await status.edit_text(f"❌ {e}")


@router.message(Command("trade"))
async def cmd_trade(message: Message):
    if not _admin_only(message):
        return
    parts = (message.text or "").split()
    if len(parts) < 3:
        return await message.reply("Pake: /trade BTCUSDT long 10   (10 = max loss USDT)")
    sym = parts[1].upper()
    side = parts[2].lower()
    max_loss = float(parts[3]) if len(parts) > 3 else config.MAX_LOSS_PER_TRADE
    if side not in ("long", "short", "buy", "sell"):
        return await message.reply("Side harus long/buy atau short/sell.")
    side = "long" if side in ("long", "buy") else "short"
    live_wanted = not config.ZOOMEX_TESTNET
    if live_wanted and not config.TRADING_LIVE_ENABLED:
        return await message.reply(
            "🔒 Live trading OFF (TRADING_LIVE_ENABLED=0). "
            "Set ZOOMEX_TESTNET=1 dulu, atau aktifin flag-nya kalau emang yakin."
        )
    status = await message.answer(f"⏳ Menyiapkan ticket {sym} {side}...")
    try:
        zx = _client()
        candles = await zx.get_klines(sym, interval="5", limit=288)
        rng = scanner.session_range(candles)
        if rng is None:
            return await status.edit_text("Range hari ini belum ada.")
        price = candles[-1][4]
        plan = exitplan.build_plan(sym, side, price, rng=rng, candles=candles)
        try:
            wallets = await zx.get_wallet_balance()
            for w in wallets:
                if w.get("accountType") == "UNIFIED":
                    for c in (w.get("coin") or []):
                        if c.get("coin") == "USDT":
                            bal = float(c.get("walletBalance") or c.get("equity") or 0)
        except ZoomexError as e:
            return await status.edit_text(
                f"❌ Saldo wallet gak kebaca — order dibatalkan demi safety: {e}"
            )
        order = sizer.size_position(plan, bal or max_loss * 20, max_loss,
                                    leverage=config.DEFAULT_LEVERAGE)
        if order is None:
            return await status.edit_text("❌ Size gak valid (risk terlalu kecil utk min qty).")
        st = await journal.stats(DB_NAME)
        passed, reasons = risk.check_order(
            order, balance_usdt=bal or order["notional_usdt"],
            max_loss_per_trade=config.MAX_LOSS_PER_TRADE,
            daily_loss_limit=config.DAILY_LOSS_LIMIT,
            daily_pnl_usdt=st.get("pnl_today_usdt", 0.0),
            trades_today=st.get("trades_today", 0),
            max_trades_per_day=config.MAX_TRADES_PER_DAY,
            max_leverage=config.MAX_LEVERAGE,
            min_rr=config.MIN_REWARD_RISK,
        )
        if not passed:
            return await status.edit_text("🚫 <b>RISK: BLOCK</b>\n• " + "\n• ".join(reasons))
        env_mode = "TESTNET 🧪" if config.ZOOMEX_TESTNET else "⚠️ LIVE ⚠️"
        ticket = (
            f"🎫 <b>Ticket {sym} {side.upper()}</b> ({env_mode})\n"
            f"Qty: <code>{order['qty']}</code> @ ~{_fmt(order['entry'])}\n"
            f"SL: <code>{_fmt(order['stop'])}</code> → rugi max ${order['loss_at_stop_usdt']}\n"
            f"TP: <code>{_fmt(order['target'])}</code> → profit ~${order['profit_at_target_usdt']}\n"
            f"Leverage: {order['leverage']}x | Notional: ${order['notional_usdt']}\n\n"
            f"Risk check: ✅ PASS\n"
            f"Kirim order?"
        )
        _pending[message.chat.id] = order
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ YA, kirim", callback_data=f"trade:yes:{sym}"),
            InlineKeyboardButton(text="❌ Batal", callback_data="trade:no"),
        ]])
        await status.edit_text(ticket, reply_markup=kb)
    except (ZoomexError, ValueError) as e:
        await status.edit_text(f"❌ {e}")


@router.callback_query(F.data.startswith("trade:"))
async def cb_trade(call: CallbackQuery):
    if not (call.from_user and call.from_user.id == config.ADMIN_ID):
        return await call.answer("Bukan admin.", show_alert=True)
    order = _pending.get(call.message.chat.id)
    if not order:
        return await call.answer("Ticket kedaluwarsa. /trade ulang.", show_alert=True)
    if call.data == "trade:no":
        _pending.pop(call.message.chat.id, None)
        return await call.message.edit_text("❌ Dibatalkan.")
    if call.data != f"trade:yes:{order['symbol']}":
        return await call.answer("Symbol gak cocok, batal.", show_alert=True)
    await call.answer()
    await call.message.edit_text("📤 Mengirim order ke Zoomex...")
    try:
        zx = _client()
        # Pastikan leverage akun match yang tertulis di ticket — jangan
        # biarkan order jalan pakai default akun (bisa jauh lebih tinggi).
        try:
            await zx.set_leverage(order["symbol"], order["leverage"])
        except ZoomexError as e:
            await call.message.edit_text(f"❌ Set leverage gagal, order dibatalkan: {e}")
            return
        side = "Buy" if order["side"] == "long" else "Sell"
        res = await zx.place_order(
            order["symbol"], side, str(order["qty"]),
            take_profit=str(order["target"]), stop_loss=str(order["stop"]),
            order_link_id=uuid.uuid4().hex[:32],
        )
        await journal.log_trade(DB_NAME, {
            **order, "order_id": str(res.get("orderId", "")),
            "testnet": config.ZOOMEX_TESTNET,
            "note": "bracket SL/TP attached",
        })
        await call.message.edit_text(
            f"✅ Order terkirim {'(TESTNET)' if config.ZOOMEX_TESTNET else '(LIVE!)'}\n"
            f"OrderId: <code>{res.get('orderId', '?')}</code>\n"
            f"SL/TP attached: {_fmt(order['stop'])} / {_fmt(order['target'])}"
        )
    except ZoomexError as e:
        await call.message.edit_text(f"❌ Order gagal: {e}")
    finally:
        _pending.pop(call.message.chat.id, None)


@router.message(Command("positions"))
async def cmd_positions(message: Message):
    if not _admin_only(message):
        return
    try:
        zx = _client()
        positions = await zx.get_positions()
        live = [p for p in positions if float(p.get("size") or 0) > 0]
        if not live:
            return await message.reply("📭 Gak ada posisi terbuka.")
        lines = ["📊 <b>Posisi Zoomex</b>", ""]
        for p in live:
            pnl = float(p.get("curRealisedPnl") or 0)
            lines.append(
                f"• <b>{p['symbol']}</b> {p.get('side')} {p.get('size')} "
                f"@ {_fmt(float(p.get('avgPrice') or 0))} "
                f"({'+' if pnl >= 0 else ''}${pnl:.2f})"
            )
        await message.reply("\n".join(lines))
    except ZoomexError as e:
        await message.reply(f"❌ {e}")


@router.message(Command("close"))
async def cmd_close(message: Message):
    if not _admin_only(message):
        return
    parts = (message.text or "").split()
    if len(parts) < 2:
        return await message.reply("Pake: /close BTCUSDT")
    sym = parts[1].upper()
    try:
        zx = _client()
        positions = await zx.get_positions(symbol=sym)
        live = [p for p in positions if float(p.get("size") or 0) > 0]
        if not live:
            return await message.reply(f"📭 Gak ada posisi {sym}.")
        p = live[0]
        side = "Sell" if p.get("side", "").lower() == "buy" else "Buy"
        await zx.place_order(sym, side, str(p["size"]), reduce_only=True)
        await message.reply(f"✅ Market close {sym} {p['size']} terkirim (reduce-only).")
    except ZoomexError as e:
        await message.reply(f"❌ {e}")


@router.message(Command("journal"))
async def cmd_journal(message: Message):
    if not _admin_only(message):
        return
    try:
        st = await journal.stats(DB_NAME)
    except Exception:
        try:
            await journal.init(DB_NAME)
            st = await journal.stats(DB_NAME)
        except Exception as e:
            return await message.reply(f"❌ Journal: {e}")
    text = (
        f"📒 <b>Trade Journal</b>\n"
        f"Total: {st['total']} | Open: {st['open']} | Closed: {st['closed']}\n"
        f"Win rate: {st['win_rate']}%\n"
        f"PnL total: ${st['pnl_usdt']} | Hari ini: ${st['pnl_today_usdt']}\n"
    )
    if st["last"]:
        text += "\n<b>Terakhir:</b>\n"
        for t in st["last"]:
            text += (f"• {t['symbol']} {t['side']} {t['qty']} "
                     f"[{t['status']}] pnl={t['pnl_usdt']}\n")
    await message.reply(text)
