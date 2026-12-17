# bot/trading/timemachine.py
"""Time Machine: replay peluang sebuah rencana trade SEBELUM eksekusi.

Dua lapis (port dari trader-timemachine, adaptasi crypto 24/7):
1. Monte Carlo: N sesi disimulasikan dengan candle 5m yang di-draw dari
   candle historis symbol pada JAM UTC yang sama (crypto punya pola
   intraday walaupun gak punya opening bell). Seeded => reproducible.
2. Historical replay: jalankan aturan entry yang sama pada tiap hari
   historis dan hitung target-first / stop-first / neither.

Ini simulasi, bukan prediksi. Anggapannya: masa depan mirip riwayat.
"""
import random
from typing import Dict, List, Optional, Tuple

Candle = Tuple[int, float, float, float, float]
BAR_MS = 5 * 60 * 1000


def _bucket_by_hour(candles: List[Candle]) -> Dict[int, List[Candle]]:
    buckets: Dict[int, List[Candle]] = {}
    for ts, o, h, l, c in candles:
        buckets.setdefault(ts % 86_400_000 // 3_600_000, []).append((o, h, l, c))
    return buckets


def _simulate_one(buckets: Dict[int, List[Tuple[float, float, float, float]]],
                  start_hour: int, entry: float, stop: float, target: float,
                  max_bars: int, side: str, rng: random.Random) -> str:
    price = entry
    hour = start_hour
    for _ in range(max_bars):
        pool = buckets.get(hour % 24) or buckets.get((hour + 1) % 24)
        if not pool:
            pool = [c for p in buckets.values() for c in p]
        o, h, l, c = rng.choice(pool)
        # skala pergerakan candle ke harga sekarang
        move = c - o
        hi = price + (h - o)
        lo = price + (l - o)
        if side == "long":
            if lo <= stop:
                return "stop"
            if hi >= target:
                return "target"
        else:
            if hi >= stop:
                return "stop"
            if lo <= target:
                return "target"
        price += move
        hour += 5 / 60
        hour = hour % 24 if hour % 24 != hour else hour
    return "open"


def run_timemachine(plan: Dict, candles: List[Candle], replays: int = 10_000,
                    seed: int = 7, max_bars: int = 12,
                    rng_impl=random.Random) -> Dict:
    """plan: output build_plan(); candles: riwayat 5m (>= beberapa hari).

    Return odds: {"target_pct", "stop_pct", "open_pct",
                  "history": {"fired", "target", "stop", "neither"}, "verdict"}
    max_bars default 12 (= 1 jam) — day trade memang short hold.
    """
    if len(candles) < 100:
        raise ValueError("butuh minimal 100 candle 5m historis")
    entry, stop, target = plan["entry"], plan["stop"], plan["target"]
    side = plan["side"]
    buckets = _bucket_by_hour(candles)
    if not buckets:
        raise ValueError("candle historis kosong")

    rng = rng_impl(seed)
    start_hour = candles[-1][0] % 86_400_000 // 3_600_000
    counts = {"target": 0, "stop": 0, "open": 0}
    for _ in range(replays):
        counts[_simulate_one(buckets, start_hour, entry, stop, target,
                             max_bars, side, rng)] += 1
    sim = {k: round(v / replays * 100, 1) for k, v in counts.items()}

    # --- historical replay: aturan sama tiap hari historis ---
    hist = {"fired": 0, "target": 0, "stop": 0, "neither": 0}
    day_start = candles[-1][0] - (candles[-1][0] % 86_400_000)
    days = sorted({ts - (ts % 86_400_000) for ts, *_ in candles if ts < day_start})
    for d in days:
        day_c = [k for k in candles if d <= k[0] < d + 86_400_000]
        if len(day_c) < 10:
            continue
        rng_day = day_c[0]
        lo_r, hi_r = day_c[1][2], day_c[1][3]  # candle pertama sbg proxy range
        for k in range(1, len(day_c)):
            c = day_c[k][4]
            if side == "long" and c > hi_r:
                hist["fired"] += 1
                e = c
                s, t = e - abs(e - (lo_r + hi_r) / 2), e + abs(e - (lo_r + hi_r) / 2) * plan["rr"]
                out = _walk_history(day_c[k:], e, s, t, max_bars, side)
                hist[out] += 1
                break
            if side == "short" and c < lo_r:
                hist["fired"] += 1
                e = c
                s, t = e + abs((lo_r + hi_r) / 2 - e), e - abs((lo_r + hi_r) / 2 - e) * plan["rr"]
                out = _walk_history(day_c[k:], e, s, t, max_bars, side)
                hist[out] += 1
                break

    verdict = "coin flip"
    edge = sim["target"] - sim["stop"]
    if abs(edge) < 5:
        verdict = "coin flip"
    elif edge >= 5:
        verdict = "target leans"
    else:
        verdict = "stop leans"
    return {"sim": sim, "history": hist, "verdict": verdict}


def _walk_history(day_c: List[Candle], entry: float, stop: float, target: float,
                  max_bars: int, side: str) -> str:
    bars = 0
    for ts, o, h, l, c in day_c:
        if bars >= max_bars:
            return "neither"
        if side == "long":
            if l <= stop:
                return "stop"
            if h >= target:
                return "target"
        else:
            if h >= stop:
                return "stop"
            if l <= target:
                return "target"
        bars += 1
    return "neither"
