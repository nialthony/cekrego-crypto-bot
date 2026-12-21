# main.py
import asyncio
import logging
import sys
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, Any, Awaitable

from aiogram import Bot, Dispatcher, BaseMiddleware
from aiogram.types import Message, TelegramObject, BotCommand, BufferedInputFile

from config import BOT_TOKEN, ALPHA_CHANNEL
from bot.handlers import router
from bot import services, database

# Full-auto trading (opsional, default OFF)
import config as _config
from bot.services.okx import OKXClient
from bot.services import crypto_vault as _crypto_vault
from bot.trading import autotrade as _autotrade
from bot.trading import journal as _journal
from bot.services.price_alerts import price_alert_loop
from bot.services.daily_card import render_daily_card

UTC7 = timezone(timedelta(hours=7))
DAILY_SLOTS_UTC7 = ((7, 0), (23, 0))

# Konfigurasi Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%H:%M:%S"
)

# --- MIDDLEWARE: CCTV PENCATAT USERNAME ---
class UserLoggingMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        if isinstance(event, Message):
            user = event.from_user
            if user:
                identity = f"@{user.username}" if user.username else f"{user.first_name}"
            else:
                identity = "unknown_user"
            chat_type = event.chat.type.title() if event.chat and event.chat.type else "Unknown"

            msg_text = event.text if event.text else "[Media/Sticker]"
            clean_text = msg_text.replace("\n", " ")[:50]

            logging.info(f"👤 {identity} [{chat_type}] ➔ {clean_text}")
            try:
                await database.track_user_activity(
                    chat_id=event.chat.id,
                    user_id=user.id if user else 0,
                    username=user.username if user else "",
                    first_name=user.first_name if user else "",
                    chat_type=event.chat.type if event.chat else "unknown",
                    text=event.text or event.caption or ""
                )
            except Exception as e:
                logging.warning(f"Track activity gagal: {e}")

        return await handler(event, data)

def _fmt_price(v):
    try:
        n = float(v or 0)
    except Exception:
        return "0"
    if 0 < abs(n) < 1:
        return f"{n:,.6f}"
    return f"{n:,.2f}"

def _fmt_compact(v):
    try:
        n = float(v or 0)
    except Exception:
        return "0"
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.2f}K"
    return f"{n:.2f}"

def _build_daily_report_text(slot_dt_utc7, coins, trending):
    lines = []
    lines.append("DAILY MARKET REPORT (UTC+7)")
    lines.append(f"SLOT : {slot_dt_utc7.strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 72)
    lines.append("TOP MARKET MOVERS")
    lines.append(f"{'No':>2} {'SYM':<8} {'PRICE(USD)':>12} {'24H%':>8} {'VOL24H':>12}")
    lines.append("-" * 72)

    for i, c in enumerate((coins or [])[:10], 1):
        sym = str(c.get("symbol", "")).upper().replace("`", "'")[:8]
        price = _fmt_price(c.get("current_price"))
        chg = float(c.get("price_change_percentage_24h") or 0)
        vol = _fmt_compact(c.get("total_volume") or c.get("usd_24h_vol") or 0)
        lines.append(f"{i:>2} {sym:<8} {price:>12} {chg:>8.2f} {vol:>12}")

    lines.append("")
    lines.append("TRENDING SEARCH")
    lines.append(f"{'No':>2} {'NAME':<24} {'SYM':<8} {'RANK':>6}")
    lines.append("-" * 72)

    for i, item in enumerate((trending or [])[:10], 1):
        d = item.get("item", {})
        name = str(d.get("name") or "-").replace("`", "'")[:24]
        sym = str(d.get("symbol") or "-").upper().replace("`", "'")[:8]
        rank = str(d.get("market_cap_rank") or "-")
        lines.append(f"{i:>2} {name:<24} {sym:<8} {rank:>6}")

    lines.append("")
    lines.append("NFA. DYOR.")
    return "```\n" + "\n".join(lines) + "\n```"

def _next_daily_slot_utc7(now_utc7: datetime):
    candidates = []
    for h, m in DAILY_SLOTS_UTC7:
        dt = now_utc7.replace(hour=h, minute=m, second=0, microsecond=0)
        if dt <= now_utc7:
            dt += timedelta(days=1)
        candidates.append(dt)
    return min(candidates)

async def _broadcast_daily_report(bot: Bot, slot_dt_utc7: datetime):
    chats = await database.get_broadcast_chat_ids("daily")
    if not chats:
        logging.info("Daily report skip: no subscribers.")
        return

    coins = await services.get_top_coins(limit=50)
    trending = await services.get_trending()
    if not coins:
        logging.warning("Daily report skip: market data kosong.")
        return

    sorted_coins = sorted(
        coins,
        key=lambda x: abs(float(x.get("price_change_percentage_24h") or 0)),
        reverse=True
    )
    text = _build_daily_report_text(slot_dt_utc7, sorted_coins[:10], trending[:10] if trending else [])
    slot_label = slot_dt_utc7.strftime("%A, %d %b %Y · %H:%M WIB")
    card_bytes = None
    try:
        import os, tempfile
        fd, card_path = tempfile.mkstemp(suffix=".png", prefix="cekrego_daily_")
        os.close(fd)
        try:
            rendered = await asyncio.to_thread(
                render_daily_card, slot_label, sorted_coins[:10],
                trending[:10] if trending else [], card_path)
            if rendered:
                with open(card_path, "rb") as fh:
                    card_bytes = fh.read()
        finally:
            try:
                os.remove(card_path)
            except OSError:
                pass
    except Exception:
        logging.exception("Daily card render gagal, fallback ke teks")
    caption = (f"📊 <b>Daily Market Report</b> — {slot_label}\n"
               "Top movers 24 jam + trending search. NFA. DYOR.")

    sent = 0
    for chat_id in chats:
        try:
            if card_bytes:
                await bot.send_photo(
                    chat_id,
                    BufferedInputFile(card_bytes, filename="cekrego-daily.png"),
                    caption=caption, parse_mode="HTML")
            else:
                await bot.send_message(chat_id, text, parse_mode="MarkdownV2", disable_web_page_preview=True)
            sent += 1
            await asyncio.sleep(0.05)
        except Exception as e:
            err_str = str(e).lower()
            if "bot was blocked" in err_str or "chat not found" in err_str or "user is deactivated" in err_str:
                await database.set_subscription(chat_id, "daily", False)
                logging.info(f"Unsubscribed dead/blocked chat {chat_id}")
            else:
                logging.warning(f"Daily report gagal kirim ke {chat_id}: {e}")
    logging.info(f"Daily report sent: {sent}/{len(chats)} chats.")

async def _daily_report_loop(bot: Bot):
    while True:
        now_local = datetime.now(UTC7)
        target = _next_daily_slot_utc7(now_local)
        wait_sec = max((target - now_local).total_seconds(), 0) + 2
        logging.info(f"Daily report next slot: {target.strftime('%Y-%m-%d %H:%M')} UTC+7")
        await asyncio.sleep(wait_sec)
        try:
            await _broadcast_daily_report(bot, target)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.error(f"Daily report loop error: {e}")

async def _channel_auto_delete_loop(bot: Bot, channel: str = "@cekrego", max_age_days: int = 7):
    """Loop pembersih otomatis pesan sinyal di channel yang sudah lebih dari 7 hari."""
    logging.info(f"🧹 Auto-delete loop initialized (Target: {channel}, Max age: {max_age_days} days).")
    while True:
        try:
            expired = await database.get_expired_channel_messages(max_age_days=max_age_days)
            if expired:
                deleted = 0
                for item in expired:
                    rec_id = item["id"]
                    chat_id = item["chat_id"]
                    msg_id = item["message_id"]
                    try:
                        await bot.delete_message(chat_id=chat_id, message_id=msg_id)
                        deleted += 1
                        await database.delete_channel_message_record(rec_id)
                    except Exception as del_err:
                        err_str = str(del_err).lower()
                        if "message to delete not found" in err_str or "message can't be deleted" in err_str:
                            await database.delete_channel_message_record(rec_id)
                        else:
                            logging.warning(f"Auto-delete failed for {chat_id}:{msg_id}: {del_err}")
                    await asyncio.sleep(0.1)
                if deleted > 0:
                    logging.info(f"🧹 Auto-delete: cleaned {deleted} messages older than {max_age_days} days from channel.")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.error(f"Auto-delete loop error: {e}")

        # Jalankan pengecekan setiap 1 jam (3600 detik)
        await asyncio.sleep(3600)

async def _maintenance_loop():
    """Maintenance berkala: membersihkan log database lama setiap 12 jam."""
    while True:
        try:
            await asyncio.sleep(43200)
            await database.prune_message_logs(keep_days=30)
            logging.info("🧹 Maintenance: message_logs yang lebih lama dari 30 hari dibersihkan.")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.error(f"Maintenance loop error: {e}")

# --- MAIN FUNCTION ---
async def main():
    # 1. Init Database
    await database.init_db()
    logging.info("💾 Database initialized.")

    # 2. Init HTTP Session
    await services.init_session()

    # 3. Setup Bot & Dispatcher
    bot = Bot(token=BOT_TOKEN or "")
    dp = Dispatcher()

    # Pasang Middleware (CCTV Log)
    dp.message.middleware(UserLoggingMiddleware())

    # 4. Register Router
    dp.include_router(router)

    # 5. Set Telegram Native Command Menu
    try:
        await bot.set_my_commands([
            BotCommand(command="help", description="Menu panduan interaktif & daftar fitur"),
            BotCommand(command="p", description="Cek harga & konversi koin (/p btc, /p 50 sol)"),
            BotCommand(command="c", description="Chart candlestick + indikator (/c btc 1h)"),
            BotCommand(command="dex", description="Scan token DEX & likuiditas real-time"),
            BotCommand(command="rug", description="Audit keamanan kontrak & Top Holders"),
            BotCommand(command="ai", description="Prediksi teknikal + fundamental AI"),
            BotCommand(command="signals", description="Live quant signals & whale flow (x70)"),
            BotCommand(command="fiat", description="Cek kurs & konversi mata uang fiat dunia"),
            BotCommand(command="graduated", description="Radar koin lulus Pump.fun -> Raydium"),
            BotCommand(command="liq", description="Stream likuidasi Binance Futures"),
            BotCommand(command="news", description="Ringkasan berita & sentimen koin"),
            BotCommand(command="thesis", description="Analisis Bull/Bear thesis koin"),
            BotCommand(command="market", description="Daftar bursa CEX & DEX tempat koin listing"),
            BotCommand(command="trend", description="Daftar koin paling trending hari ini"),
            BotCommand(command="gnr", description="Top Gainers 24 jam terakhir"),
            BotCommand(command="lsr", description="Top Losers 24 jam terakhir"),
            BotCommand(command="calendar", description="Jadwal event makro & kripto (UTC/WIB)"),
            BotCommand(command="ask", description="Tanya jawab interaktif dengan AI"),
            BotCommand(command="calc", description="Kalkulator matematika aman"),
            BotCommand(command="daily", description="Langganan laporan harian (/daily on|off)"),
            BotCommand(command="watch", description="Watchlist koin + harga live (/watch sol)"),
            BotCommand(command="alert", description="Price alert (/alert sol > 200)"),
            BotCommand(command="alerts", description="Daftar price alert aktif"),
            BotCommand(command="funding", description="Funding rate & open interest (/funding sol)"),
            BotCommand(command="heatmap", description="Heatmap pasar 30 koin teratas"),
            BotCommand(command="compare", description="Bandingkan dua koin (/compare sol eth)"),
        ])
    except Exception as e:
        logging.warning(f"Gagal set bot commands menu: {e}")

    logging.info("🚀 Bot started! Siap memantau user...")

    async def _autotrader_notify(text: str):
        try:
            await bot.send_message(_config.ADMIN_ID, text)
        except Exception as e:
            logging.warning(f"AutoTrader notify gagal: {e}")

    at_cfg = {
        "symbols": [s.strip().upper() for s in _config.AUTO_SYMBOLS.split(",") if s.strip()],
        "max_loss_usdt": _config.AUTO_MAX_LOSS_USDT,
        "daily_loss_usdt": _config.AUTO_DAILY_LOSS_USDT,
        "max_trades_per_day": _config.AUTO_MAX_TRADES_PER_DAY,
        "max_open": _config.AUTO_MAX_OPEN_POSITIONS,
        "max_leverage": _config.MAX_LEVERAGE,
        "leverage": _config.DEFAULT_LEVERAGE,
        "tm_min_edge": _config.AUTO_TM_MIN_EDGE,
        "tm_min_fired": _config.AUTO_TM_MIN_FIRED,
        "tm_replays": _config.TIMEMACHINE_REPLAYS,
        "max_hold_min": _config.AUTO_MAX_HOLD_MIN,
    }

    bg_tasks = [
        asyncio.create_task(_daily_report_loop(bot), name="daily_report_loop"),
        asyncio.create_task(services.liquidation_ws_loop(), name="liquidation_ws_loop"),
        asyncio.create_task(services.marketfeed_userbot_loop(), name="marketfeed_userbot_loop"),
        asyncio.create_task(services.pump_graduation_scanner_loop(bot, ALPHA_CHANNEL), name="pump_graduation_scanner_loop"),
        asyncio.create_task(_channel_auto_delete_loop(bot, ALPHA_CHANNEL, 7), name="channel_auto_delete_loop"),
        asyncio.create_task(_maintenance_loop(), name="maintenance_loop"),
        asyncio.create_task(price_alert_loop(bot), name="price_alert_loop"),
    ]

    # Journal + vault SELALU di-init (user pake vault meski admin gak isi .env)
    try:
        await _journal.init(_config.DB_NAME)
        _crypto_vault.init_db(_config.DB_NAME)
    except Exception as e:
        logging.warning(f"Journal/vault init: {e}")

    # Loop AutoTrader hidup kalau keys terisi; ON/OFF-nya via panel
    # (initial state dari AUTO_TRADING_ENABLED). Live tetap butuh kill-switch ganda.
    if _config.OKX_API_KEY and _config.OKX_SECRET_KEY:
        _autotrade.runtime["auto_enabled"] = _config.AUTO_TRADING_ENABLED
        trader = _autotrade.AutoTrader(
            make_client=lambda: OKXClient(
                _config.OKX_API_KEY, _config.OKX_SECRET_KEY,
                passphrase=_config.OKX_PASSPHRASE,
                testnet=_config.OKX_TESTNET,
                dot_dns_host=_config.DOT_DNS_HOST),
            notify=_autotrader_notify,
            cfg=at_cfg,
            journal_stats=_journal.stats,
            log_trade=_journal.log_trade,
            db_path=_config.DB_NAME,
        )
        bg_tasks.append(asyncio.create_task(trader.run_forever(), name="autotrader_loop"))
        await _autotrader_notify(
            f"🎛 Panel: /panel — satu tombol buat semua kontrol trade.\n"
            f"AutoTrader initial: {'AKTIF' if _config.AUTO_TRADING_ENABLED else 'PAUSE'} | "
            f"{'TESTNET' if _config.OKX_TESTNET else '⚠️ LIVE ⚠️'}")
    else:
        logging.info("AutoTrader loop OFF (keys OKX kosong)")

    try:
        await dp.start_polling(bot)
    finally:
        for task in bg_tasks:
            task.cancel()
        await asyncio.gather(*bg_tasks, return_exceptions=True)
        await services.close_session()
        await bot.session.close()
        logging.info("🛑 Bot stopped.")

if __name__ == "__main__":
    try:
        if sys.platform == 'win32':
            try:
                sys.stdout.reconfigure(encoding='utf-8', errors='replace')
                sys.stderr.reconfigure(encoding='utf-8', errors='replace')
            except Exception:
                pass
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
