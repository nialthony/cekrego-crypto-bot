# bot/services/telethon_feed.py
import re
import os
import time
import asyncio
import logging
import unicodedata
from datetime import datetime, timezone

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from config import (
    TELETHON_API_ID, TELETHON_API_HASH, TELETHON_SESSION_NAME,
    TELETHON_CHANNELS, TELETHON_FETCH_LIMIT, TELETHON_POLL_SEC,
    TELETHON_ENABLED, MARKETFEED_CHANNELS,
    MARKETFEED_CONTEXT_MAX_ITEMS, MARKETFEED_CONTEXT_MAX_AGE_HOURS
)
import bot.database as database


def _normalize_search_text(text):
    s = str(text or "").strip().lower().replace("đ", "d")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")

def _parse_marketfeed_channels(raw: str):
    out = []
    for part in (raw or "").split(","):
        s = part.strip()
        if not s:
            continue
        if "t.me/" in s:
            s = s.split("t.me/", 1)[1]
            s = s.split("/", 1)[0]
        if s.startswith("@"):
            s = s[1:]
        if s:
            out.append(s)
    uniq = []
    seen = set()
    for s in out:
        key = s.lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(s)
    return uniq

def _compact_text(txt: str, max_len: int):
    t = (txt or "").replace("\r", " ").replace("\n", " ").strip()
    if len(t) <= max_len:
        return t
    return t[:max_len].rstrip() + "..."

async def _store_marketfeed_message(channel: str, msg):
    if not msg or not msg.id:
        return False
    text = msg.message or msg.raw_text or ""
    text = _compact_text(text, 2000)
    if not text:
        return False
    ts = int(msg.date.timestamp()) if msg.date else int(time.time())
    permalink = f"https://t.me/{channel}/{msg.id}" if channel else ""
    return await database.upsert_market_feed(channel, msg.id, ts, text, permalink)

# Simbol yang juga kata umum Inggris/Indonesia: match kata polosnya
# rawan false positive ("one", "near"), jadi wajib $/# atau nama koin.
_AMBIGUOUS_SYMBOLS = {
    "one", "near", "atom", "link", "dot", "ada", "sol", "sui", "apt",
    "inj", "ton", "kas", "vet", "fil", "arb", "op", "sei", "tia",
    "wif", "pop", "gas", "move", "core", "beam", "etc", "x", "a",
}
# Kata risiko menaikkan bobot item relevan (bukan membuat item generik
# jadi relevan): berita hack/delisting koin ini lebih penting dari
# sekadar penyebutan harga.
_RISK_KEYWORDS = (
    "hack", "exploit", "delist", "unlock", "lawsuit", "sec ",
    "bankrupt", "insolv", "halt", "suspend", "rug", "drain",
)


def score_marketfeed_relevance(text, symbol="", coin_name="",
                               date_ts=0, now=None):
    """Skor relevansi satu item marketfeed untuk satu koin.

    Murni lokal dari teks yang sudah tersimpan — tanpa API/key baru.
    0 = tidak menyebut koin ini. Penyebutan $SYM/#SYM > nama koin >
    simbol kata polos; kata risiko memberi bonus; skor meluruh dengan
    umur item (recency). Ambang relevan di rank_marketfeed_rows.
    """
    raw = str(text or "")
    if not raw.strip():
        return 0.0
    norm = _normalize_search_text(raw)
    sym = _normalize_search_text(symbol).strip()
    name = _normalize_search_text(coin_name).strip()
    score = 0.0
    if sym:
        if re.search(r"[$#]" + re.escape(sym) + r"\b", norm):
            score += 3.0
        elif len(sym) >= 3 and sym not in _AMBIGUOUS_SYMBOLS and \
                re.search(r"\b" + re.escape(sym) + r"\b", norm):
            score += 2.0
        elif sym in _AMBIGUOUS_SYMBOLS and \
                re.search(r"\b" + re.escape(sym.upper()) + r"\b", raw):
            # Simbol ambigu tapi ditulis kapital semua di teks asli
            # ("SOL breakout") — sinyal ticker, bukan kata umum.
            score += 2.0
    if name and len(name) >= 3 and \
            re.search(r"\b" + re.escape(name) + r"\b", norm):
        score += 2.5
    if score <= 0:
        return 0.0
    if any(k in norm for k in _RISK_KEYWORDS):
        score += 1.0
    now = int(now if now is not None else time.time())
    age_hours = max(0.0, (now - int(date_ts or now)) / 3600.0)
    # Recency: item 0 jam = 1.0, 6 jam ~0.67, 24 jam ~0.33.
    score *= 1.0 / (1.0 + age_hours / 12.0)
    return round(score, 3)


def rank_marketfeed_rows(rows, symbol="", coin_name="",
                         max_items=6, now=None):
    """Urutkan item: relevan (skor >= 1.0) dulu, sisanya generik.

    Kembalikan list (row, skor). Bila tidak ada yang relevan, hasilnya
    item generik terbaru seperti perilaku lama (fallback makro).
    """
    scored = [
        (row, score_marketfeed_relevance(
            row.get("text") or "", symbol, coin_name,
            row.get("date_ts") or 0, now=now))
        for row in (rows or [])
    ]
    relevant = sorted((s for s in scored if s[1] >= 1.0),
                      key=lambda s: s[1], reverse=True)
    generic = [s for s in scored if s[1] < 1.0]  # rows sudah DESC tanggal
    return (relevant + generic)[:max(1, int(max_items or 1))]


async def get_marketfeed_context(max_items=None, max_age_hours=None,
                                 symbol="", coin_name=""):
    if not TELETHON_ENABLED:
        return ""
    max_items = max_items or MARKETFEED_CONTEXT_MAX_ITEMS
    max_age_hours = max_age_hours or MARKETFEED_CONTEXT_MAX_AGE_HOURS
    if symbol or coin_name:
        # Ambil pool lebih besar lalu peringkatkan per koin; item yang
        # menyebut koin ini naik ke atas, generik jadi pengisi makro.
        pool = min(60, max(max_items * 8, 30))
        rows = await database.get_market_feed_recent(pool, max_age_hours)
        if not rows:
            return ""
        ranked = rank_marketfeed_rows(rows, symbol, coin_name, max_items)
    else:
        rows = await database.get_market_feed_recent(max_items,
                                                     max_age_hours)
        if not rows:
            return ""
        ranked = [(row, 0.0) for row in rows]
    lines = []
    for row, score in ranked:
        ts = int(row.get("date_ts") or 0)
        dt = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        text = _compact_text(row.get("text") or "", 180)
        if not text:
            continue
        if symbol or coin_name:
            tag = f"relevansi {score:.1f}" if score >= 1.0 else "umum"
            lines.append(f"- [{dt} | {tag}] {text}")
        else:
            lines.append(f"- [{dt}] {text}")
    return "\n".join(lines)

async def marketfeed_userbot_loop():
    if not TELETHON_ENABLED:
        logging.info("[MF] Telethon disabled via TELETHON_ENABLED.")
        return
    if not TELETHON_API_ID or not TELETHON_API_HASH:
        logging.info("[MF] Telethon credentials missing; skipping userbot.")
        return
    if TelegramClient is None:
        logging.warning("[MF] Telethon not installed; skipping userbot.")
        return

    channels = _parse_marketfeed_channels(TELETHON_CHANNELS)
    if not channels:
        logging.info("[MF] No channels configured; skipping userbot.")
        return

    client = TelegramClient(TELETHON_SESSION_NAME, TELETHON_API_ID, TELETHON_API_HASH)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            logging.warning("[MF] Telethon session belum ter-otorisasi / login. Userbot dilewati agar bot utama tetap berjalan lancar tanpa terhenti.")
            await client.disconnect()
            return
    except Exception as e:
        logging.error(f"[MF] Telethon start failed: {e}")
        return

    logging.info(f"[MF] Userbot started. Channels: {', '.join(channels)}")

    last_ids = {}
    for ch in channels:
        last_ids[ch] = await database.get_market_feed_latest_id(ch)

    try:
        while True:
            for ch in channels:
                try:
                    messages = await client.get_messages(ch, limit=TELETHON_FETCH_LIMIT)
                    if not messages:
                        continue
                    new_count = 0
                    for msg in reversed(messages):
                        if not msg or not msg.id:
                            continue
                        if msg.id <= last_ids.get(ch, 0):
                            continue
                        if await _store_marketfeed_message(ch, msg):
                            new_count += 1
                        if msg.id > last_ids.get(ch, 0):
                            last_ids[ch] = msg.id
                    if new_count:
                        logging.info(f"[MF] {ch}: stored {new_count} new posts")
                except FloodWaitError as e:
                    wait_sec = int(getattr(e, "seconds", 30))
                    logging.warning(f"[MF] Flood wait {wait_sec}s")
                    await asyncio.sleep(min(max(wait_sec, 5), 900))
                except Exception as e:
                    logging.warning(f"[MF] {ch} fetch error: {e}")

            await asyncio.sleep(TELETHON_POLL_SEC)
    except asyncio.CancelledError:
        raise
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass

