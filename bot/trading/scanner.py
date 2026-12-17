# bot/trading/scanner.py
"""Chart scanner: opening-range breakout (ORB) di USDT perpetual.

Pasar crypto 24/7, jadi 'opening range' = N candle pertama setelah
session_start UTC (default 00:00). Setup ORB: candle 5m close pertama
yang break di atas high range (long) atau di bawah low range (short).
"""
from typing import Dict, List, Optional, Tuple

Candle = Tuple[int, float, float, float, float]  # (start_ms, o, h, l, c)


def session_range(candles: List[Candle], session_start_hour: int = 0,
                  bars: int = 3, bar_ms: int = 5 * 60 * 1000) -> Optional[Tuple[float, float]]:
    """High/low dari `bars` candle pertama setelah jam session_start UTC hari ini."""
    if not candles:
        return None
    last = candles[-1][0]
    day_start = last - (last % 86_400_000)  # 00:00 UTC hari candle terakhir
    window_start = day_start + session_start_hour * 3_600_000
    hi, lo = None, None
    for ts, o, h, l, c in candles:
        if window_start <= ts < window_start + bars * bar_ms:
            hi = h if hi is None else max(hi, h)
            lo = l if lo is None else min(lo, l)
    if hi is None:
        return None
    return lo, hi


def orb_state(candles: List[Candle], rng: Tuple[float, float],
              session_start_hour: int = 0, bar_ms: int = 5 * 60 * 1000):
    """Return (state, last_close) dengan state: waiting|triggered|flat.

    triggered long kalau ada candle 5m CLOSE di atas range high
    setelah window range selesai. Kita hanya mendukung long-ORB di scan
    (short-ORB via /plan SHORT).
    """
    lo, hi = rng
    day_start = candles[-1][0] - (candles[-1][0] % 86_400_000)
    after = [k for k in candles if k[0] >= day_start + 3 * bar_ms]
    if not after:
        return "waiting", None
    for ts, o, h, l, c in after:
        if c > hi:
            return "triggered", c
        if c < lo:
            return "flat", c  # range invalid, sudah breakdown dulu
    return "waiting", after[-1][4]


def scan_orb(tickers: List[Dict], klines_by_symbol: Dict[str, List[Candle]],
             min_turnover_usd: float = 5_000_000.0, top: int = 10,
             session_start_hour: int = 0) -> List[Dict]:
    """Scan universe USDT-perp untuk ORB long yang baru trigger.

    tickers: output get_tickers() (symbol, lastPrice, turnover24h, price24hPcnt)
    klines_by_symbol: {symbol: [candle, ...]} 5m hari ini per symbol kandidat.
    """
    results = []
    for t in tickers:
        sym = t.get("symbol", "")
        if not sym.endswith("USDT"):
            continue
        try:
            turnover = float(t.get("turnover24h") or 0)
        except (TypeError, ValueError):
            continue
        if turnover < min_turnover_usd:
            continue
        candles = klines_by_symbol.get(sym)
        if not candles:
            continue
        rng = session_range(candles, session_start_hour)
        if rng is None:
            continue
        state, last_close = orb_state(candles, rng, session_start_hour)
        if state == "triggered" and last_close:
            lo, hi = rng
            results.append({
                "symbol": sym,
                "last": last_close,
                "range_low": lo,
                "range_high": hi,
                "pct_over_range": (last_close - hi) / hi * 100 if hi else 0.0,
                "turnover24h": turnover,
                "price24hPcnt": float(t.get("price24hPcnt") or 0) * 100,
            })
    results.sort(key=lambda r: r["turnover24h"], reverse=True)
    return results[:top]
