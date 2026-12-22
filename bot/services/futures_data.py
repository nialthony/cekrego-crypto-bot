# bot/services/futures_data.py
"""Data futures publik: funding rate, open interest, long/short.

Sumber utama OKX (endpoint publik, tanpa API key) karena Binance fapi
mengembalikan HTTP 451 dari beberapa region. Binance jadi fallback
kalau OKX gagal. Di-cache 60 detik per simbol biar sat-set dan hemat
rate limit. Funding positif = long bayar ke short (crowded long),
negatif = sebaliknya.
"""
import asyncio
import logging
import time

OKX_BASE = "https://www.okx.com"
BINANCE_BASE = "https://fapi.binance.com"
CACHE_TTL = 60
_cache = {}
_locks = {}

MAJORS = ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE"]


def normalize_symbol(raw: str) -> str:
    symbol = (raw or "").strip().upper().replace("-", "").replace("/", "")
    if symbol.endswith("USDT"):
        symbol = symbol[:-4]
    if symbol.endswith("SWAP"):
        symbol = symbol[:-4]
    return symbol


def funding_sentiment(rate_pct: float) -> str:
    if rate_pct >= 0.05:
        return "crowded long, rawan long squeeze"
    if rate_pct >= 0.01:
        return "long dominan"
    if rate_pct <= -0.05:
        return "crowded short, rawan short squeeze"
    if rate_pct <= -0.01:
        return "short dominan"
    return "netral"


async def _fetch_json(session, url, params):
    async with session.get(url, params=params) as resp:
        if resp.status != 200:
            return None
        return await resp.json()


async def get_futures_data(raw_symbol: str, fetch_json=None):
    """Return dict funding/OI/long-short atau None kalau simbol tidak ada."""
    symbol = normalize_symbol(raw_symbol)
    if not symbol:
        return None
    pair = f"{symbol}USDT"
    now = time.time()
    cached = _cache.get(pair)
    if cached and now - cached[0] < CACHE_TTL:
        return cached[1]

    lock = _locks.setdefault(pair, asyncio.Lock())
    async with lock:
        cached = _cache.get(pair)
        if cached and time.time() - cached[0] < CACHE_TTL:
            return cached[1]
        try:
            if fetch_json is None:
                import aiohttp
                timeout = aiohttp.ClientTimeout(total=10)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async def fetch_json(url, params):
                        return await _fetch_json(session, url, params)
                    data = await _collect(symbol, pair, fetch_json)
            else:
                data = await _collect(symbol, pair, fetch_json)
        except Exception as e:
            logging.warning(f"[FUTURES] fetch {pair} gagal: {e}")
            return cached[1] if cached else None
        if data:
            _cache[pair] = (time.time(), data)
        return data


async def _collect(symbol: str, pair: str, fetch_json):
    """OKX dulu; kalau gagal total, fallback Binance."""
    data = await _collect_okx(symbol, pair, fetch_json)
    if data:
        return data
    return await _collect_binance(pair, fetch_json)


def _okx_first(payload):
    """Ambil data[0] dari envelope OKX {code, data:[...]} atau None."""
    if not isinstance(payload, dict) or str(payload.get("code")) != "0":
        return None
    rows = payload.get("data")
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        return rows[0]
    return None


async def _collect_okx(symbol: str, pair: str, fetch_json):
    inst_id = f"{symbol}-USDT-SWAP"
    funding, oi, mark, ratio = await asyncio.gather(
        fetch_json(f"{OKX_BASE}/api/v5/public/funding-rate",
                   {"instId": inst_id}),
        fetch_json(f"{OKX_BASE}/api/v5/public/open-interest",
                   {"instType": "SWAP", "instId": inst_id}),
        fetch_json(f"{OKX_BASE}/api/v5/public/mark-price",
                   {"instType": "SWAP", "instId": inst_id}),
        fetch_json(f"{OKX_BASE}/api/v5/rubik/stat/contracts/"
                   "long-short-account-ratio",
                   {"ccy": symbol, "period": "1H"}),
        return_exceptions=True,
    )
    funding_row = _okx_first(funding)
    if not funding_row or funding_row.get("fundingRate") is None:
        return None
    mark_row = _okx_first(mark)
    mark_price = float(mark_row.get("markPx") or 0) if mark_row else 0.0
    oi_row = _okx_first(oi)
    oi_contracts = oi_usd = None
    if oi_row:
        if oi_row.get("oi") is not None:
            oi_contracts = float(oi_row["oi"])
        if oi_row.get("oiUsd") is not None:
            oi_usd = float(oi_row["oiUsd"])
    # oi kontrak OKX bukan satuan koin; OI USD hanya dari oiUsd resmi.
    long_ratio = short_ratio = None
    if isinstance(ratio, dict) and str(ratio.get("code")) == "0":
        rows = ratio.get("data")
        if isinstance(rows, list) and rows:
            try:
                # Baris terakhir [ts, ratio] dengan ratio = long/short.
                ls = float(rows[-1][1])
                if ls > 0:
                    long_ratio = ls / (1 + ls)
                    short_ratio = 1 - long_ratio
            except (TypeError, ValueError, IndexError):
                pass
    return {
        "symbol": symbol,
        "pair": pair,
        "source": "OKX",
        "mark_price": mark_price,
        "funding_rate_pct": float(funding_row["fundingRate"]) * 100,
        "next_funding_time": int(funding_row.get("nextFundingTime") or 0),
        "open_interest": oi_contracts,
        "open_interest_usd": oi_usd,
        "long_ratio": long_ratio,
        "short_ratio": short_ratio,
    }


async def _collect_binance(pair: str, fetch_json):
    premium, oi, ratio = await asyncio.gather(
        fetch_json(f"{BINANCE_BASE}/fapi/v1/premiumIndex", {"symbol": pair}),
        fetch_json(f"{BINANCE_BASE}/fapi/v1/openInterest", {"symbol": pair}),
        fetch_json(f"{BINANCE_BASE}/futures/data/globalLongShortAccountRatio",
                   {"symbol": pair, "period": "1h", "limit": 1}),
        return_exceptions=True,
    )
    if not isinstance(premium, dict) or "lastFundingRate" not in premium:
        return None
    mark_price = float(premium.get("markPrice") or 0)
    oi_contracts = None
    if isinstance(oi, dict) and oi.get("openInterest") is not None:
        oi_contracts = float(oi["openInterest"])
    long_ratio = short_ratio = None
    if isinstance(ratio, list) and ratio:
        long_ratio = float(ratio[0].get("longAccount") or 0)
        short_ratio = float(ratio[0].get("shortAccount") or 0)
    return {
        "symbol": pair[:-4],
        "pair": pair,
        "source": "Binance",
        "mark_price": mark_price,
        "funding_rate_pct": float(premium["lastFundingRate"]) * 100,
        "next_funding_time": int(premium.get("nextFundingTime") or 0),
        "open_interest": oi_contracts,
        "open_interest_usd": (oi_contracts * mark_price
                              if oi_contracts is not None else None),
        "long_ratio": long_ratio,
        "short_ratio": short_ratio,
    }
