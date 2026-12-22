# bot/services/daytrade_setup.py
"""Ambil setup day-trade untuk /ai dari candle publik OKX.

Endpoint market OKX (/api/v5/market/candles, /api/v5/public/instruments)
tidak butuh tanda tangan, jadi /ai tetap bisa dipakai user TANPA API key
dan tanpa vault — client dibuat dengan key kosong dan tidak pernah
menyentuh endpoint privat/eksekusi. Data selalu live market
(testnet=False) walau pipeline trading user berjalan di demo.

Semua kegagalan (simbol tidak ada di OKX, network, rate limit) -> None,
caller fallback penuh ke jalur AI lama. Hasil di-cache 60 detik per
simbol supaya /ai beruntun tidak menghajar rate limit publik OKX.
"""
import asyncio
import logging
import re
import time
from typing import Dict, Optional

import config
from bot.services.okx import OKXClient, OKXError
from bot.trading.ai_setup import evaluate_daytrade

logger = logging.getLogger(__name__)

_CACHE: Dict[str, tuple] = {}  # symbol -> (expires_at, engine|None)
_CACHE_TTL = 60.0
_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,15}$")


def okx_symbol(coin_symbol: str) -> Optional[str]:
    """SOL -> SOLUSDT; simbol aneh/kosong -> None (fallback AI)."""
    sym = (coin_symbol or "").strip().upper()
    if sym.endswith("USDT"):
        sym = sym[:-4]
    if not _SYMBOL_RE.match(sym):
        return None
    return sym + "USDT"


async def fetch_daytrade_setup(coin_symbol: str,
                               client: Optional[OKXClient] = None
                               ) -> Optional[Dict]:
    """Engine dict dari evaluate_daytrade, atau None untuk fallback AI."""
    symbol = okx_symbol(coin_symbol)
    if symbol is None:
        return None

    now = time.monotonic()
    hit = _CACHE.get(symbol)
    if hit and hit[0] > now:
        return hit[1]

    own_client = client is None
    zx = client or OKXClient("", "", passphrase="", testnet=False,
                             dot_dns_host=config.DOT_DNS_HOST)
    engine = None
    try:
        # Validasi pasangan USDT-perp ada; simbol tak dikenal di OKX
        # mengembalikan list kosong / error -> fallback, bukan WAIT.
        instruments = await zx.get_instruments(symbol)
        if instruments:
            candles = await zx.get_klines(symbol, interval="5", limit=288)
            engine = evaluate_daytrade(
                candles, symbol,
                target_r=float(getattr(config, "MIN_REWARD_RISK", 1.0) or 1.0))
    except (OKXError, asyncio.TimeoutError, OSError) as e:
        logger.info("daytrade setup %s fallback AI: %s", symbol, e)
        engine = None
    except Exception as e:  # jangan pernah menggagalkan /ai
        logger.warning("daytrade setup %s error tak terduga: %s", symbol, e)
        engine = None
    finally:
        if own_client:
            try:
                await zx.close()
            except Exception:
                pass

    _CACHE[symbol] = (now + _CACHE_TTL, engine)
    return engine
