# bot/services/ai_reasoning.py
"""Konteks reasoning /ai: multi-timeframe OKX + futures + confluence.

Sebelum modul ini, prompt /ai hanya menerima satu timeframe CoinGecko
(~48 candle 30m) dan beberapa data yang sudah di-fetch (Fear & Greed,
sentimen, stochastic, Bollinger) tidak pernah masuk prompt; skor
"Tech L0/S0" di kartu selalu nol karena summary poin tidak pernah
diproduksi. Modul ini:

1. Mengambil candle publik OKX 15m/1H/4H (endpoint sama dengan mesin
   day-trade, tanpa API key) -> tren/RSI/EMA/volume relatif per TF.
2. Mengambil funding/OI/long-short dari futures_data (sudah ada).
3. Menghitung skor confluence deterministik (poin long vs short)
   SEBELUM LLM dipanggil; LLM menarasikan skor itu dan hanya boleh
   tidak setuju dengan alasan eksplisit (mis. berita risiko).

Semua fetch gagal / koin tidak ada perp OKX -> konteks kosong, /ai
tetap jalan dengan data CoinGecko seperti sebelumnya. Hasil MTF
di-cache 60 detik per simbol; futures_data sudah cache 60 detik;
analisa keseluruhan juga di-cache 300 detik di coingecko.py.
"""
import asyncio
import logging
import time
from typing import Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

# (label, interval OKX client, limit candle)
TIMEFRAMES = (("15m", "15", 120), ("1H", "60", 120), ("4H", "240", 120))
_CACHE_TTL = 60.0
_mtf_cache: Dict[str, tuple] = {}  # symbol -> (expires_at, mtf dict|None)


# ----------------------------------------------------------------------
# Indikator murni (stdlib, bisa dites offline)
# ----------------------------------------------------------------------

def _ema(values: Sequence[float], span: int) -> float:
    if not values:
        return 0.0
    k = 2.0 / (span + 1)
    ema = float(values[0])
    for v in values[1:]:
        ema = float(v) * k + ema * (1 - k)
    return ema


def _rsi(closes: Sequence[float], period: int = 14) -> float:
    if len(closes) < 2:
        return 50.0
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    window = deltas[-period:]
    gains = [d for d in window if d > 0]
    losses = [-d for d in window if d < 0]
    avg_gain = sum(gains) / len(window)
    avg_loss = sum(losses) / len(window)
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def summarize_timeframe(candles: Sequence[Sequence]) -> Optional[Dict]:
    """Ringkas satu TF dari candle (ts,o,h,l,c[,vol]) oldest-first.

    None bila candle < 30 (EMA50/RSI tidak bermakna).
    """
    if not candles or len(candles) < 30:
        return None
    closes = [float(c[4]) for c in candles]
    close = closes[-1]
    ema9, ema21, ema50 = _ema(closes, 9), _ema(closes, 21), _ema(closes, 50)
    if ema9 > ema21 and close > ema50:
        trend = "UPTREND"
    elif ema9 < ema21 and close < ema50:
        trend = "DOWNTREND"
    else:
        trend = "MIXED"
    # Volume relatif: candle terakhir (mungkin belum tutup) vs rata-rata
    # 20 candle sebelumnya; tanpa volume -> None.
    rel_volume = None
    vols = [float(c[5]) for c in candles if len(c) > 5]
    if len(vols) >= 21 and vols[-1] >= 0:
        baseline = sum(vols[-21:-1]) / 20.0
        if baseline > 0:
            rel_volume = round(vols[-1] / baseline, 2)
    # Perubahan % sepanjang jendela TF (konteks arah, bukan sinyal).
    change_pct = ((close / closes[0] - 1.0) * 100.0) if closes[0] else 0.0
    return {
        "close": close,
        "trend": trend,
        "rsi": round(_rsi(closes), 1),
        "ema_9": ema9,
        "ema_21": ema21,
        "ema_50": ema50,
        "above_ema50": close > ema50,
        "rel_volume": rel_volume,
        "change_pct": round(change_pct, 2),
        "candles": len(candles),
    }


# ----------------------------------------------------------------------
# Skor confluence deterministik
# ----------------------------------------------------------------------

def _f(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def score_confluence(mtf: Optional[Dict], tech: Optional[Dict],
                     market: Optional[Dict],
                     futures: Optional[Dict]) -> Dict:
    """Poin long/short transparan dari TF + indikator + sentimen + futures.

    Aturan (tiap poin bisa ditelusuri di `reasons`):
    - Per TF (15m/1H/4H): EMA9>EMA21 +1 sisi tren, close vs EMA50 +1,
      RSI 55-70 +1 long / 30-45 +1 short (ekstrem = kelelahan, 0 poin).
    - Volume relatif >=1.5 di 15m/1H: +1 mengikuti tren TF itu.
    - Indikator base (CoinGecko): MACD hist, stochastic K vs D,
      Bollinger oversold/overbought (kontrarian).
    - Pasar: perubahan 24h >1%/<-1%, sentimen up >=60/<=40,
      Fear&Greed ekstrem (>=75 kontrarian short, <=25 kontrarian long).
    - Futures (kontrarian squeeze): funding crowded long/short +-2,
      dominan +-1; long ratio >=65% +1 short, <=35% +1 long.

    Verdict LONG/SHORT hanya bila pemimpin >=5 poin dan selisih >=3;
    selain itu WAIT (konflik/lemah) — LLM boleh menarasikan konfliknya.
    """
    long_pts = short_pts = 0
    reasons: List[str] = []

    for label, _interval, _limit in TIMEFRAMES:
        tf = (mtf or {}).get(label)
        if not tf:
            continue
        if tf["ema_9"] > tf["ema_21"]:
            long_pts += 1
            reasons.append(f"{label} EMA9>EMA21 (+L)")
        elif tf["ema_9"] < tf["ema_21"]:
            short_pts += 1
            reasons.append(f"{label} EMA9<EMA21 (+S)")
        if tf["above_ema50"]:
            long_pts += 1
            reasons.append(f"{label} harga di atas EMA50 (+L)")
        else:
            short_pts += 1
            reasons.append(f"{label} harga di bawah EMA50 (+S)")
        rsi = _f(tf.get("rsi"), 50.0)
        if 55 <= rsi <= 70:
            long_pts += 1
            reasons.append(f"{label} RSI {rsi:.0f} momentum naik (+L)")
        elif 30 <= rsi <= 45:
            short_pts += 1
            reasons.append(f"{label} RSI {rsi:.0f} momentum turun (+S)")
        elif rsi > 70:
            reasons.append(f"{label} RSI {rsi:.0f} overbought (0 poin, rawan pullback)")
        elif rsi < 30:
            reasons.append(f"{label} RSI {rsi:.0f} oversold (0 poin, rawan bounce)")
        rel = tf.get("rel_volume")
        if rel is not None and rel >= 1.5 and label in ("15m", "1H"):
            if tf["trend"] == "UPTREND":
                long_pts += 1
                reasons.append(f"{label} volume {rel:.1f}x rata-rata mengonfirmasi uptrend (+L)")
            elif tf["trend"] == "DOWNTREND":
                short_pts += 1
                reasons.append(f"{label} volume {rel:.1f}x rata-rata mengonfirmasi downtrend (+S)")

    tech = tech or {}
    if tech:
        hist = _f(tech.get("macd_hist"))
        if hist > 0:
            long_pts += 1
            reasons.append("MACD histogram positif (+L)")
        elif hist < 0:
            short_pts += 1
            reasons.append("MACD histogram negatif (+S)")
        stoch_k, stoch_d = _f(tech.get("stoch_k"), 50), _f(tech.get("stoch_d"), 50)
        if stoch_k > stoch_d and stoch_k < 80:
            long_pts += 1
            reasons.append(f"Stochastic %K>{'%'}D ({stoch_k:.0f}/{stoch_d:.0f}) (+L)")
        elif stoch_k < stoch_d and stoch_k > 20:
            short_pts += 1
            reasons.append(f"Stochastic %K<{'%'}D ({stoch_k:.0f}/{stoch_d:.0f}) (+S)")
        bb = str(tech.get("bb_position") or "")
        if bb == "Oversold":
            long_pts += 1
            reasons.append("Harga di Bollinger bawah/oversold (+L kontrarian)")
        elif bb == "Overbought":
            short_pts += 1
            reasons.append("Harga di Bollinger atas/overbought (+S kontrarian)")

    market = market or {}
    change = _f(market.get("change_24h",
                            market.get("price_change_percentage_24h")))
    if change > 1:
        long_pts += 1
        reasons.append(f"Perubahan 24h {change:+.1f}% (+L)")
    elif change < -1:
        short_pts += 1
        reasons.append(f"Perubahan 24h {change:+.1f}% (+S)")
    sentiment_up = market.get("sentiment_up")
    if sentiment_up is not None:
        sentiment_up = _f(sentiment_up, 50)
        if sentiment_up >= 60:
            long_pts += 1
            reasons.append(f"Sentimen komunitas {sentiment_up:.0f}% up (+L)")
        elif sentiment_up <= 40:
            short_pts += 1
            reasons.append(f"Sentimen komunitas {sentiment_up:.0f}% up (+S)")
    fng_raw = str(market.get("fng_index") or "")
    fng_value = None
    for token in fng_raw.replace("(", " ").split():
        try:
            fng_value = float(token)
            break
        except ValueError:
            continue
    if fng_value is not None:
        if fng_value >= 75:
            short_pts += 1
            reasons.append(f"Fear&Greed {fng_value:.0f} extreme greed (+S kontrarian)")
        elif fng_value <= 25:
            long_pts += 1
            reasons.append(f"Fear&Greed {fng_value:.0f} extreme fear (+L kontrarian)")

    if futures:
        funding = _f(futures.get("funding_rate_pct"))
        if funding >= 0.05:
            short_pts += 2
            reasons.append(f"Funding {funding:+.3f}% crowded long, rawan long squeeze (+2S)")
        elif funding >= 0.01:
            short_pts += 1
            reasons.append(f"Funding {funding:+.3f}% long dominan (+S kontrarian)")
        elif funding <= -0.05:
            long_pts += 2
            reasons.append(f"Funding {funding:+.3f}% crowded short, rawan short squeeze (+2L)")
        elif funding <= -0.01:
            long_pts += 1
            reasons.append(f"Funding {funding:+.3f}% short dominan (+L kontrarian)")
        long_ratio = futures.get("long_ratio")
        if long_ratio is not None:
            long_ratio = _f(long_ratio)
            if long_ratio >= 0.65:
                short_pts += 1
                reasons.append(f"Long account {long_ratio * 100:.0f}% terlalu ramai (+S kontrarian)")
            elif long_ratio <= 0.35:
                long_pts += 1
                reasons.append(f"Long account hanya {long_ratio * 100:.0f}% (+L kontrarian)")

    if long_pts >= 5 and long_pts - short_pts >= 3:
        action = "LONG"
    elif short_pts >= 5 and short_pts - long_pts >= 3:
        action = "SHORT"
    else:
        action = "WAIT"
    return {
        "long_points": long_pts,
        "short_points": short_pts,
        "action": action,
        "tag": f"L{long_pts}/S{short_pts}",
        "reasons": reasons,
        "has_mtf": bool(mtf),
        "has_futures": bool(futures),
    }


# ----------------------------------------------------------------------
# Fetch konteks (OKX publik + futures), semua kegagalan -> kosong
# ----------------------------------------------------------------------

async def fetch_mtf_context(coin_symbol: str, client=None) -> Optional[Dict]:
    """{label: summary} untuk 15m/1H/4H, atau None bila tidak tersedia."""
    # Import di sini: hindari siklus import saat modul dimuat test offline.
    from bot.services.daytrade_setup import okx_symbol

    symbol = okx_symbol(coin_symbol)
    if symbol is None:
        return None
    now = time.monotonic()
    hit = _mtf_cache.get(symbol)
    if hit and hit[0] > now:
        return hit[1]

    own_client = client is None
    zx = client
    mtf = None
    try:
        if zx is None:
            import config
            from bot.services.okx import OKXClient
            zx = OKXClient("", "", passphrase="", testnet=False,
                           dot_dns_host=config.DOT_DNS_HOST)
        results = await asyncio.gather(
            *(zx.get_klines(symbol, interval=interval, limit=limit,
                            with_volume=True)
              for _label, interval, limit in TIMEFRAMES),
            return_exceptions=True,
        )
        summaries = {}
        for (label, _interval, _limit), candles in zip(TIMEFRAMES, results):
            if isinstance(candles, Exception) or not candles:
                continue
            summary = summarize_timeframe(candles)
            if summary:
                summaries[label] = summary
        mtf = summaries or None
    except Exception as e:  # /ai tidak boleh gagal karena konteks tambahan
        logger.info("MTF context %s tidak tersedia: %s", symbol, e)
        mtf = None
    finally:
        if own_client and zx is not None:
            try:
                await zx.close()
            except Exception:
                pass
    _mtf_cache[symbol] = (now + _CACHE_TTL, mtf)
    return mtf


async def fetch_ai_context(coin_symbol: str, tech: Dict,
                           market: Dict) -> Dict:
    """Konteks lengkap untuk prompt: mtf + futures + confluence."""
    from bot.services.futures_data import get_futures_data

    async def _futures():
        try:
            return await get_futures_data(coin_symbol)
        except Exception as e:
            logger.info("futures context %s tidak tersedia: %s",
                        coin_symbol, e)
            return None

    mtf, futures = await asyncio.gather(
        fetch_mtf_context(coin_symbol), _futures())
    confluence = score_confluence(mtf, tech, market, futures)
    return {"mtf": mtf, "futures": futures, "confluence": confluence}


# ----------------------------------------------------------------------
# Blok teks prompt
# ----------------------------------------------------------------------

def format_mtf_block(mtf: Optional[Dict]) -> str:
    if not mtf:
        return ("MULTI-TIMEFRAME (OKX): tidak tersedia untuk koin ini "
                "(tidak ada USDT-perp / fetch gagal) — jangan mengarang "
                "data timeframe lain.")
    lines = ["MULTI-TIMEFRAME (candle publik OKX, EMA9/21/50 + RSI14):"]
    for label, _interval, _limit in TIMEFRAMES:
        tf = mtf.get(label)
        if not tf:
            lines.append(f"- {label}: data tidak cukup")
            continue
        rel = tf.get("rel_volume")
        rel_str = f"{rel:.2f}x" if rel is not None else "n/a"
        lines.append(
            f"- {label}: {tf['trend']}, RSI {tf['rsi']:.1f}, "
            f"EMA9/21/50 {tf['ema_9']:.6f}/{tf['ema_21']:.6f}/{tf['ema_50']:.6f}, "
            f"harga {'di atas' if tf['above_ema50'] else 'di bawah'} EMA50, "
            f"volume relatif {rel_str}, perubahan jendela {tf['change_pct']:+.2f}%"
        )
    return "\n".join(lines)


def format_futures_block(futures: Optional[Dict]) -> str:
    if not futures:
        return ("FUTURES CONTEXT: tidak tersedia — jangan mengarang "
                "funding/OI/long-short.")
    from bot.services.futures_data import funding_sentiment

    funding = _f(futures.get("funding_rate_pct"))
    oi_usd = futures.get("open_interest_usd")
    oi_str = f"${oi_usd:,.0f}" if oi_usd else "n/a"
    long_ratio = futures.get("long_ratio")
    ratio_str = (f"{long_ratio * 100:.1f}% long / "
                 f"{(1 - long_ratio) * 100:.1f}% short"
                 if long_ratio is not None else "n/a")
    return (
        f"FUTURES CONTEXT ({futures.get('source', 'OKX')} publik): "
        f"funding {funding:+.4f}% ({funding_sentiment(funding)}), "
        f"open interest {oi_str}, long/short account {ratio_str}. "
        "Funding/long-ratio ekstrem = risiko squeeze kontrarian, "
        "bukan sinyal arah sendirian."
    )


def format_confluence_block(confluence: Optional[Dict]) -> str:
    if not confluence:
        return ""
    reasons = confluence.get("reasons") or []
    reason_lines = "\n".join(f"  * {r}" for r in reasons) or "  * (tidak ada poin)"
    return (
        "DETERMINISTIC CONFLUENCE SCORE (dihitung kode dari data di atas, "
        "sebelum kamu):\n"
        f"- Long {confluence['long_points']} poin vs Short "
        f"{confluence['short_points']} poin -> verdict kode: "
        f"{confluence['action']}\n"
        f"- Rincian poin:\n{reason_lines}\n"
        "Tugasmu menarasikan skor ini. Ikuti verdict kode kecuali ada "
        "alasan eksplisit dari berita risiko/konflik timeframe yang kamu "
        "sebut di reasoning; jangan membalik arah tanpa menyebut alasannya."
    )
