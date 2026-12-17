# bot/trading/exitplan.py
"""Exit planner: tentukan stop & target SEBELUM entry.

Dua mode stop (dari day-trader-skill, disesuaikan crypto):
- or-mid : midpoint opening range (stop klasik ORB)
- atr    : entry -/+ ATR(14) pada timeframe 5m
Target = entry + risk * target_r (default 1R, konsep 1:1 reward-to-risk).
"""
from typing import List, Optional, Tuple

Candle = Tuple[int, float, float, float, float]


def atr(candles: List[Candle], period: int = 14) -> Optional[float]:
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        _, o, h, l, c = candles[i]
        pc = candles[i - 1][4]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-period:]) / period


def build_plan(symbol: str, side: str, entry: float,
               rng: Optional[Tuple[float, float]] = None,
               candles: Optional[List[Candle]] = None,
               stop_mode: str = "or-mid", target_r: float = 1.0) -> dict:
    """Return plan dict: entry, stop, target, risk_per_unit, rr."""
    side = side.lower()
    if side not in ("long", "short"):
        raise ValueError("side harus 'long' atau 'short'")

    stop = None
    if stop_mode == "or-mid" and rng:
        lo, hi = rng
        mid = (lo + hi) / 2
        # utk long stop di bawah entry, utk short di atas
        stop = mid if (side == "long" and mid < entry) or (side == "short" and mid > entry) else None
    if stop is None:  # fallback / mode atr
        a = atr(candles or [], period=14)
        if a is None:
            raise ValueError("range/ATR gak cukup buat hitung stop")
        stop = entry - a if side == "long" else entry + a

    risk = abs(entry - stop)
    if risk <= 0:
        raise ValueError("risk per unit = 0, plan gak valid")
    target = entry + risk * target_r if side == "long" else entry - risk * target_r
    return {
        "symbol": symbol,
        "side": side,
        "entry": entry,
        "stop": round(stop, 8),
        "target": round(target, 8),
        "risk_per_unit": round(risk, 8),
        "rr": float(target_r),
        "stop_mode": stop_mode,
    }
