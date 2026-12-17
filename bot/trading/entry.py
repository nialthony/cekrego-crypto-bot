# bot/trading/entry.py
"""Entry timer: pantau setup bar-per-bar, trigger di CLOSE konfirmasi.

Diadaptasi dari trader-entry: sebuah breakout hanya valid kalau candle
5m CLOSE di luar range, bukan cuma wick. Mencegah fakeout.
"""
from typing import List, Optional, Tuple

Candle = Tuple[int, float, float, float, float]


def check_entry(candles: List[Candle], rng: Tuple[float, float],
                side: str = "long", confirm_bars: int = 1,
                bar_ms: int = 5 * 60 * 1000) -> dict:
    """Evaluasi state entry sekarang.

    Return: {"state": waiting|triggered|invalid, "trigger_price": float|None,
             "bars_since_break": int}
    State `triggered` hanya kalau `confirm_bars` candle berturut-turut
    close di luar range searah side.
    """
    lo, hi = rng
    if not candles:
        return {"state": "waiting", "trigger_price": None, "bars_since_break": 0}
    # candle setelah window range (asumsikan range = 3 bar pertama hari sesi)
    day_start = candles[-1][0] - (candles[-1][0] % 86_400_000)
    after = [k for k in candles if k[0] >= day_start + 3 * bar_ms]
    if not after:
        return {"state": "waiting", "trigger_price": None, "bars_since_break": 0}

    def _ok(c: float) -> bool:
        return c > hi if side == "long" else c < lo

    def _bad(c: float) -> bool:
        return c < lo if side == "long" else c > hi

    streak = 0
    for ts, o, h, l, c in after:
        if _ok(c):
            streak += 1
            if streak >= confirm_bars:
                return {"state": "triggered", "trigger_price": c,
                        "bars_since_break": streak}
        elif _bad(c):
            return {"state": "invalid", "trigger_price": c, "bars_since_break": 0}
        else:
            streak = 0
    return {"state": "waiting", "trigger_price": after[-1][4],
            "bars_since_break": streak}
