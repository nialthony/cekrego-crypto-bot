# bot/handlers/trading_handlers.py
"""Handler Telegram pipeline day-trading OKX — MULTI-USER.

Aturan:
- Di GRUP: semua perintah trading cuma balas deep-link ke chat pribadi.
  (API key gak boleh ada di grup, dan eksekusi per-user pribadi.)
- Di DM: tiap user pake API key sendiri dari vault (crypto_vault).
  Admin bisa pakai keys dari .env kalau vault-nya kosong.
- Journal per-user (user_id) — admin liat global via /journal all.
"""
import asyncio
import logging
import uuid
from typing import Dict, Optional, Tuple

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

import config
from bot.services.okx import OKXClient, OKXError
from bot.trading import scanner, entry as entry_mod, exitplan, timemachine, sizer, risk, journal
from bot.services import crypto_vault

logger = logging.getLogger(__name__)
router = Router(name="trading")

DB_NAME = getattr(config, "DB_NAME", "crypto_bot.db")

_pending: Dict[int, Dict] = {}  # chat_id -> order draft menunggu konfirmasi


def _fmt(x: float, nd: int = 4) -> str:
    return f"{x:,.{nd}f}".rstrip("0").rstrip(".")


async def _deep_link_kb(bot) -> InlineKeyboardMarkup:
    me = await bot.me()
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🔐 Buka di Chat Pribadi",
                             url=f"https://t.me/{me.username}?start=trade")
    ]])


def _client_env() -> OKXClient:
    return OKXClient(config.OKX_API_KEY, config.OKX_SECRET_KEY,
                     passphrase=config.OKX_PASSPHRASE,
                     testnet=config.OKX_TESTNET,
                     dot_dns_host=config.DOT_DNS_HOST)


def _client_vault(keys) -> OKXClient:
    return OKXClient(keys[0], keys[1], passphrase=keys[2],
                     testnet=config.OKX_TESTNET,
                     dot_dns_host=config.DOT_DNS_HOST)


async def _user_session(message: Message) -> Optional[Tuple[OKXClient, int]]:
    """Gate multi-user. Return (client, user_id) atau None (+ pesan balasan).

    - Grup: tolak + deep-link DM.
    - DM user dengan vault unlocked: client dari vault.
    - DM admin tanpa vault: fallback keys .env (dia pemilik bot, keys-nya sendiri).
    - Lainnya: arahkan /setkeys.
    """
    uid = message.from_user.id if message.from_user else 0
    if message.chat.type != "private":
        await message.answer(
            "🔒 <b>Perintah trading cuma di chat pribadi</b> — biar API key "
            "kamu gak pernah lewat grup. Klik tombol di bawah:",
            reply_markup=await _deep_link_kb(message.bot))
        return None

    keys = crypto_vault.get_keys(uid)
    if keys:
        return _client_vault(keys), uid

    if uid == config.ADMIN_ID and config.OKX_API_KEY and config.OKX_SECRET_KEY:
        # admin tanpa vault: pakai keys .env (miliknya sendiri)
        return _client_env(), uid

    if crypto_vault.has_stored(DB_NAME, uid):
        await message.answer("🔒 Vault kamu locked (mungkin bot baru restart). "
                             "Ketik /unlock dulu.")
    else:
        await message.answer("🔐 Belum ada API key tersimpan. Ketik /setkeys.")
    return None


@router.message(Command("scan"))
async def cmd_scan(message: Message):
    session = await _user_session(message)
    if not session:
        return
    zx, uid = session
    status = await message.answer("🔍 Scan ORB USDT-perp...")
    try:
        tickers = await zx.get_tickers()
        # kandidat: top turnover saja biar hemat request
        cands = [t for t in tickers
                 if t.get("symbol", "").endswith("USDT")
                 and float(t.get("turnover24h") or 0) >= config.SCAN_MIN_TURNOVER_USD][:30]
        klines = {}
        for t in cands:
            try:
                klines[t["symbol"]] = await zx.get_klines(t["symbol"], interval="5", limit=60)
            except OKXError:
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
    except OKXError as e:
        await status.edit_text(f"❌ OKX error: {e}")


@router.message(Command("plan"))
async def cmd_plan(message: Message):
    session = await _user_session(message)
    if not session:
        return
    zx, uid = session
    parts = (message.text or "").split()
    if len(parts) < 2:
        return await message.reply("Pake: /plan SOLUSDT [short]")
    sym = parts[1].upper()
    side = "short" if len(parts) > 2 and parts[2].lower().startswith("s") else "long"
    status = await message.answer(f"⏳ Menyusun plan {sym} {side}...")
    try:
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
        env_mode = "DEMO 🧪" if config.OKX_TESTNET else "LIVE ⚠️"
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
    except (OKXError, ValueError) as e:
        await status.edit_text(f"❌ {e}")


@router.message(Command("sim"))
async def cmd_sim(message: Message):
    session = await _user_session(message)
    if not session:
        return
    zx, uid = session
    parts = (message.text or "").split()
    if len(parts) < 2:
        return await message.reply("Pake: /sim SOLUSDT [short]")
    sym = parts[1].upper()
    side = "short" if len(parts) > 2 and parts[2].lower().startswith("s") else "long"
    status = await message.answer(f"⏳ Time Machine {sym}...")
    try:
        candles = await zx.get_klines(sym, interval="5", limit=300)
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
            f"<i>Simulasi ≠ prediksi. Live ≠ demo.</i>"
        )
        await status.edit_text(text)
    except (OKXError, ValueError) as e:
        await status.edit_text(f"❌ {e}")


@router.message(Command("trade"))
async def cmd_trade(message: Message):
    session = await _user_session(message)
    if not session:
        return
    zx, uid = session
    parts = (message.text or "").split()
    if len(parts) < 3:
        return await message.reply("Pake: /trade SOLUSDT long 10   (10 = max loss USDT)")
    sym = parts[1].upper()
    side = parts[2].lower()
    max_loss = float(parts[3]) if len(parts) > 3 else config.MAX_LOSS_PER_TRADE
    if side not in ("long", "short", "buy", "sell"):
        return await message.reply("Side harus long/buy atau short/sell.")
    side = "long" if side in ("long", "buy") else "short"
    live_wanted = not config.OKX_TESTNET
    if live_wanted and not config.TRADING_LIVE_ENABLED:
        return await message.reply(
            "🔒 Live trading OFF (TRADING_LIVE_ENABLED=0). "
            "Set OKX_TESTNET=1 dulu, atau aktifin flag-nya kalau emang yakin."
        )
    status = await message.answer(f"⏳ Menyiapkan ticket {sym} {side}...")
    try:
        candles = await zx.get_klines(sym, interval="5", limit=288)
        rng = scanner.session_range(candles)
        if rng is None:
            return await status.edit_text("Range hari ini belum ada.")
        price = candles[-1][4]
        plan = exitplan.build_plan(sym, side, price, rng=rng, candles=candles)
        bal = 0.0
        try:
            wallets = await zx.get_wallet_balance()
            for w in wallets:
                for c in (w.get("coin") or []):
                    if c.get("coin") == "USDT":
                        bal = float(c.get("walletBalance") or c.get("equity") or 0)
        except OKXError as e:
            return await status.edit_text(
                f"❌ Saldo wallet gak kebaca — order dibatalkan demi safety: {e}"
            )
        if bal <= 0:
            return await status.edit_text("❌ Saldo USDT kamu 0 / gak kebaca — dibatalkan.")
        order = sizer.size_position(plan, bal, max_loss,
                                    leverage=config.DEFAULT_LEVERAGE)
        if order is None:
            return await status.edit_text("❌ Size gak valid (risk terlalu kecil utk min qty).")
        st = await journal.stats(DB_NAME, user_id=uid)
        passed, reasons = risk.check_order(
            order, balance_usdt=bal,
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
        env_mode = "DEMO 🧪" if config.OKX_TESTNET else "⚠️ LIVE ⚠️"
        ticket = (
            f"🎫 <b>Ticket {sym} {side.upper()}</b> ({env_mode})\n"
            f"Qty: <code>{order['qty']}</code> @ ~{_fmt(order['entry'])}\n"
            f"SL: <code>{_fmt(order['stop'])}</code> → rugi max ${order['loss_at_stop_usdt']}\n"
            f"TP: <code>{_fmt(order['target'])}</code> → profit ~${order['profit_at_target_usdt']}\n"
            f"Leverage: {order['leverage']}x | Notional: ${order['notional_usdt']}\n\n"
            f"Risk check: ✅ PASS\n"
            f"Kirim order?"
        )
        order["_uid"] = uid
        _pending[message.chat.id] = order
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ YA, kirim", callback_data=f"trade:yes:{sym}"),
            InlineKeyboardButton(text="❌ Batal", callback_data="trade:no"),
        ]])
        await status.edit_text(ticket, reply_markup=kb)
    except (OKXError, ValueError) as e:
        await status.edit_text(f"❌ {e}")


@router.callback_query(F.data.startswith("trade:"))
async def cb_trade(call: CallbackQuery):
    if not call.from_user:
        return
    order = _pending.get(call.message.chat.id)
    if not order:
        return await call.answer("Ticket kedaluwarsa. /trade ulang.", show_alert=True)
    if call.from_user.id != order.get("_uid"):
        return await call.answer("Ini bukan ticket kamu.", show_alert=True)
    if call.data == "trade:no":
        _pending.pop(call.message.chat.id, None)
        return await call.message.edit_text("❌ Dibatalkan.")
    if call.data != f"trade:yes:{order['symbol']}":
        return await call.answer("Symbol gak cocok, batal.", show_alert=True)
    await call.answer()
    await call.message.edit_text("📤 Mengirim order ke OKX...")
    keys = crypto_vault.get_keys(call.from_user.id)
    if keys:
        zx = _client_vault(keys)
    elif call.from_user.id == config.ADMIN_ID:
        zx = _client_env()
    else:
        _pending.pop(call.message.chat.id, None)
        return await call.message.edit_text("❌ Sesi vault habis — /unlock lalu ulangi.")
    try:
        # leverage dulu biar akun match yang tertulis di ticket
        try:
            await zx.set_leverage(order["symbol"], order["leverage"])
        except OKXError as e:
            await call.message.edit_text(f"❌ Set leverage gagal, order dibatalkan: {e}")
            return
        side_api = "Buy" if order["side"] == "long" else "Sell"
        res = await zx.place_order(
            order["symbol"], side_api, str(order["qty"]),
            take_profit=str(order["target"]), stop_loss=str(order["stop"]),
            order_link_id=uuid.uuid4().hex[:32],
        )
        await journal.log_trade(DB_NAME, {
            **{k: v for k, v in order.items() if not k.startswith("_")},
            "order_id": str(res.get("ordId", "")),
            "testnet": config.OKX_TESTNET,
            "note": "bracket SL/TP attached",
        }, user_id=call.from_user.id)
        await call.message.edit_text(
            f"✅ Order terkirim {'(DEMO)' if config.OKX_TESTNET else '(LIVE!)'}\n"
            f"OrderId: <code>{res.get('ordId', '?')}</code>\n"
            f"SL/TP attached: {_fmt(order['stop'])} / {_fmt(order['target'])}"
        )
    except OKXError as e:
        await call.message.edit_text(f"❌ Order gagal: {e}")
    finally:
        _pending.pop(call.message.chat.id, None)


@router.message(Command("positions"))
async def cmd_positions(message: Message):
    session = await _user_session(message)
    if not session:
        return
    zx, uid = session
    try:
        positions = await zx.get_positions()
        live = [p for p in positions if float(p.get("size") or 0) > 0]
        if not live:
            return await message.reply("📭 Gak ada posisi terbuka.")
        lines = ["📊 <b>Posisi OKX kamu</b>", ""]
        for p in live:
            pnl = float(p.get("curRealisedPnl") or 0)
            lines.append(
                f"• <b>{p['symbol']}</b> {p.get('side')} {p.get('size')} "
                f"@ {_fmt(float(p.get('avgPrice') or 0))} "
                f"({'+' if pnl >= 0 else ''}${pnl:.2f})"
            )
        await message.reply("\n".join(lines))
    except OKXError as e:
        await message.reply(f"❌ {e}")


@router.message(Command("close"))
async def cmd_close(message: Message):
    session = await _user_session(message)
    if not session:
        return
    zx, uid = session
    parts = (message.text or "").split()
    if len(parts) < 2:
        return await message.reply("Pake: /close SOLUSDT")
    sym = parts[1].upper()
    try:
        positions = await zx.get_positions(symbol=sym)
        live = [p for p in positions if float(p.get("size") or 0) > 0]
        if not live:
            return await message.reply(f"📭 Gak ada posisi {sym}.")
        p = live[0]
        side = "Sell" if p.get("side", "").lower() == "long" else "Buy"
        await zx.place_order(sym, side, str(p["size"]), reduce_only=True)
        await message.reply(f"✅ Market close {sym} {p['size']} terkirim (reduce-only).")
    except OKXError as e:
        await message.reply(f"❌ {e}")


@router.message(Command("journal"))
async def cmd_journal(message: Message):
    session = await _user_session(message)
    if not session:
        return
    zx, uid = session
    want_global = ((message.text or "").split()[-1:] == ["all"]
                   and uid == config.ADMIN_ID)
    try:
        st = await journal.stats(DB_NAME, user_id=None if want_global else uid)
    except Exception:
        try:
            await journal.init(DB_NAME)
            st = await journal.stats(DB_NAME, user_id=None if want_global else uid)
        except Exception as e:
            return await message.reply(f"❌ Journal: {e}")
    title = "GLOBAL (semua user)" if want_global else "KAMU"
    text = (
        f"📒 <b>Trade Journal — {title}</b>\n"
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


# ============================================================ TRADE PANEL
# Satu pintu kontrol: /panel -> satu inline button -> semua kontrol trade.

from aiogram.types import FSInputFile  # noqa: E402
from bot.trading.state import runtime as _runtime  # noqa: E402
import tempfile  # noqa: E402
import os  # noqa: E402


def _panel_uid(call_or_msg) -> int:
    me = call_or_msg.from_user
    return me.id if me else 0


def _panel_kb(uid: int):
    auto_on = _runtime.get("auto_enabled")
    rows = []
    if uid == config.ADMIN_ID:
        rows.append([InlineKeyboardButton(
            text=("⏸ Auto: ON" if auto_on else "▶️ Auto: OFF"),
            callback_data="pnl:toggle_auto")])
    rows.append([InlineKeyboardButton(text="📊 Status", callback_data="pnl:status"),
                 InlineKeyboardButton(text="🚫 Flatten All", callback_data="pnl:flatten")])
    rows.append([InlineKeyboardButton(text="📒 Journal", callback_data="pnl:journal"),
                 InlineKeyboardButton(text="🖼 Share PnL", callback_data="pnl:share")])
    rows.append([InlineKeyboardButton(text="✖️ Tutup", callback_data="pnl:close")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _open_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🎯 Kontrol Trade", callback_data="pnl:open")
    ]])


async def _panel_text(uid: int) -> str:
    env = "DEMO 🧪" if config.OKX_TESTNET else "⚠️ LIVE ⚠️"
    if uid == config.ADMIN_ID:
        loop = "hidup" if _runtime.get("loop_running") else "mati"
        auto = "ON ▶️" if _runtime.get("auto_enabled") else "OFF ⏸"
        head = (f"🎛 <b>Trade Panel</b>  ({env}) — admin\n"
                f"AutoTrader: {auto} (loop {loop})")
    else:
        unlocked = "unlocked ✅" if crypto_vault.is_unlocked(uid) else "locked 🔒"
        head = (f"🎛 <b>Trade Panel</b>  ({env})\n"
                f"Vault kamu: {unlocked}")
    try:
        st = await journal.stats(DB_NAME, user_id=uid)
        stat_line = (f"PnL kamu: ${st['pnl_usdt']} | hari ini ${st['pnl_today_usdt']} "
                     f"| {st['closed']} closed, {st['open']} open")
    except Exception:
        stat_line = "Journal kosong/belum siap"
    return (f"{head}\n{stat_line}\n\n"
            f"AutoTrader = milik admin (keys .env); trade kamu = key vault "
            f"kamu sendiri. Admin: /journal all = global.")


@router.message(Command("panel"))
async def cmd_panel(message: Message):
    if message.chat.type != "private":
        await message.answer("🎛 Panel cuma di chat pribadi 👇",
                             reply_markup=await _deep_link_kb(message.bot))
        return
    await message.answer("🎛", reply_markup=_open_kb())


@router.callback_query(F.data == "pnl:open")
async def cb_panel_open(call: CallbackQuery):
    await call.answer()
    uid = _panel_uid(call)
    await call.message.edit_text(await _panel_text(uid),
                                 reply_markup=_panel_kb(uid))


@router.callback_query(F.data == "pnl:close")
async def cb_panel_close(call: CallbackQuery):
    await call.message.delete()


@router.callback_query(F.data == "pnl:toggle_auto")
async def cb_toggle_auto(call: CallbackQuery):
    uid = _panel_uid(call)
    if uid != config.ADMIN_ID:
        return await call.answer("Toggle auto khusus admin.", show_alert=True)
    _runtime["auto_enabled"] = not _runtime.get("auto_enabled", False)
    await call.answer(f"AutoTrader {'AKTIF' if _runtime['auto_enabled'] else 'PAUSED'}")
    await call.message.edit_text(await _panel_text(uid),
                                 reply_markup=_panel_kb(uid))


def _panel_client(uid: int) -> Optional[OKXClient]:
    keys = crypto_vault.get_keys(uid)
    if keys:
        return _client_vault(keys)
    if uid == config.ADMIN_ID:
        return _client_env()
    return None


@router.callback_query(F.data == "pnl:status")
async def cb_panel_status(call: CallbackQuery):
    uid = _panel_uid(call)
    await call.answer("Cek posisi & saldo...")
    zx = _panel_client(uid)
    if not zx:
        return await call.message.answer("🔒 /unlock dulu buat lihat saldo kamu.")
    try:
        positions = [p for p in await zx.get_positions() if float(p.get("size") or 0) > 0]
        bal = 0.0
        for w in await zx.get_wallet_balance():
            for c in (w.get("coin") or []):
                if c.get("coin") == "USDT":
                    bal = float(c.get("walletBalance") or 0)
        lines = [f"💵 Saldo USDT kamu: <code>{bal:.2f}</code>"]
        if positions:
            lines.append(f"📊 Posisi ({len(positions)}):")
            for p in positions:
                pnl = float(p.get("curRealisedPnl") or 0)
                lines.append(f"• <b>{p['symbol']}</b> {p.get('side')} {p.get('size')}"
                             f" @ {_fmt(float(p.get('avgPrice') or 0))}"
                             f" ({'+' if pnl >= 0 else ''}${pnl:.2f})")
        else:
            lines.append("📭 Gak ada posisi terbuka.")
        await call.message.answer("\n".join(lines))
    except OKXError as e:
        await call.message.answer(f"❌ {e}")


@router.callback_query(F.data == "pnl:flatten")
async def cb_panel_flatten(call: CallbackQuery):
    uid = _panel_uid(call)
    await call.answer("Flatten semua posisi kamu...")
    zx = _panel_client(uid)
    if not zx:
        return await call.message.answer("🔒 /unlock dulu.")
    try:
        positions = [p for p in await zx.get_positions() if float(p.get("size") or 0) > 0]
        if not positions:
            return await call.message.answer("📭 Gak ada posisi buat ditutup.")
        for p in positions:
            side = "Sell" if p.get("side", "").lower() == "long" else "Buy"
            await zx.place_order(p["symbol"], side, str(p["size"]), reduce_only=True)
            await call.message.answer(
                f"🚫 Flat {p['symbol']} {p['size']} (reduce-only) terkirim.")
    except OKXError as e:
        await call.message.answer(f"❌ {e}")


@router.callback_query(F.data == "pnl:journal")
async def cb_panel_journal(call: CallbackQuery):
    await call.answer()
    await call.message.answer("Detail lengkap: /journal  (admin: /journal all)")


@router.callback_query(F.data == "pnl:share")
async def cb_panel_share(call: CallbackQuery):
    uid = _panel_uid(call)
    await call.answer("Render kartu PnL...")
    try:
        from bot.services import pnl_card
        st = await journal.stats(DB_NAME, user_id=uid)
        me = call.from_user
        title = f"CEKREGO // {(me.first_name or 'TRADER').upper()[:12]}"
        path = os.path.join(tempfile.gettempdir(),
                            f"cekrego_pnl_{uid}_{uuid.uuid4().hex[:8]}.png")
        # Render di thread terpisah biar event loop tetap sat-set.
        out = await asyncio.to_thread(pnl_card.render_pnl_card, st, path, title=title)
        if not out:
            return await call.message.answer(
                "❌ matplotlib gak terinstall: pip install matplotlib")
        sign = "+" if st["pnl_usdt"] >= 0 else ""
        caption = (f"📊 {me.first_name} | {st['closed']} trades | "
                   f"WR {st['win_rate']}% | PnL {sign}${st['pnl_usdt']}")
        await call.message.answer_photo(FSInputFile(out), caption=caption)
    except Exception as e:
        await call.message.answer(f"❌ Render gagal: {e}")
