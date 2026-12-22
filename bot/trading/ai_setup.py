# bot/trading/ai_setup.py
"""Setup day-trade deterministik untuk /ai — mesin yang sama dengan
pipeline /scan -> /plan (scanner ORB + entry timer + exitplan), tapi
dievaluasi untuk SATU simbol dan digabung dengan output Gemini.

Pembagian kerja:
- Mesin (modul ini): arah, entry, SL, TP, RRR, skor setup. Angka final.
- Gemini: narasi, sentimen, konteks berita. Tidak lagi menebak angka.
- Mesin bilang tidak ada setup valid -> WAIT + alasan mesin.
- Simbol tidak ada di OKX / data gagal -> engine None -> jalur AI lama.

Modul murni stdlib (tanpa network) supaya bisa dites offline; pengambilan
candle publik OKX ada di bot/services/daytrade_setup.py.
"""
from typing import Dict, List, Optional

try:  # package import (runtime bot)
    from .scanner import session_range
    from .entry import check_entry
    from .exitplan import build_plan
except ImportError:  # load langsung dari file (test offline)
    from scanner import session_range  # type: ignore
    from entry import check_entry  # type: ignore
    from exitplan import build_plan  # type: ignore

Candle = tuple  # (start_ms, o, h, l, c)
BAR_MS = 5 * 60 * 1000
MAX_TRIGGER_AGE_BARS = 12  # breakout > 1 jam lalu = entry basi, jangan dikejar


def evaluate_daytrade(candles: List[Candle], symbol: str,
                      target_r: float = 1.0) -> Optional[Dict]:
    """Evaluasi setup ORB 5m hari sesi (00:00 UTC) untuk satu simbol.

    Return None bila data tidak cukup untuk menilai (caller fallback ke
    jalur AI lama). Selain itu dict:
      state: triggered|waiting|invalid|stale
      side: long|short|None, entry/stop/target/rr (hanya triggered),
      score 0..100, reason (Indonesia), range_low/high, last_close,
      bars_since_trigger (triggered/stale saja)
    """
    if not candles or len(candles) < 20:
        return None
    rng = session_range(candles)
    if rng is None:
        return None
    lo, hi = rng
    width = hi - lo
    if width <= 0:
        return None
    last_close = candles[-1][4]

    day_start = candles[-1][0] - (candles[-1][0] % 86_400_000)
    after = [k for k in candles if k[0] >= day_start + 3 * BAR_MS]
    base = {"symbol": symbol, "range_low": lo, "range_high": hi,
            "last_close": last_close, "side": None, "entry": None,
            "stop": None, "target": None, "rr": None,
            "bars_since_trigger": None}
    if not after:
        return {**base, "state": "waiting", "score": 20,
                "reason": "Opening range sesi 00:00 UTC baru terbentuk, "
                          "belum ada candle konfirmasi."}

    # Break pertama hari ini menentukan arah (sama seperti orb_state,
    # tapi dua arah: breakdown dulu = short, bukan sekadar "flat").
    trigger_idx = None
    side = None
    for i, (_ts, _o, _h, _l, c) in enumerate(after):
        if c > hi:
            trigger_idx, side = i, "long"
            break
        if c < lo:
            trigger_idx, side = i, "short"
            break

    if trigger_idx is None:
        return {**base, "state": "waiting", "score": 30,
                "reason": f"Harga masih di dalam opening range "
                          f"({lo:g}–{hi:g}), belum ada close 5m yang break. "
                          f"Mesin menunggu konfirmasi, bukan menebak arah."}

    bars_since = len(after) - 1 - trigger_idx
    base.update({"side": side, "bars_since_trigger": bars_since})
    arah = "atas" if side == "long" else "bawah"

    # Fakeout: sudah break tapi close terakhir balik ke dalam range
    # (atau tembus sisi berlawanan) -> setup batal.
    back_inside = lo <= last_close <= hi
    crossed = last_close < lo if side == "long" else last_close > hi
    if back_inside or crossed:
        return {**base, "state": "invalid", "score": 10,
                "reason": f"Breakout {side} ke {arah} range gagal "
                          f"(fakeout): close terakhir sudah kembali "
                          f"{'ke dalam range' if back_inside else 'menembus sisi berlawanan'}. "
                          f"Setup dibatalkan mesin."}

    if bars_since > MAX_TRIGGER_AGE_BARS:
        return {**base, "state": "stale", "score": 20,
                "reason": f"Breakout {side} sudah lewat {bars_since * 5} menit "
                          f"lalu (>1 jam). Entry di harga sekarang = mengejar; "
                          f"mesin memilih WAIT sampai setup baru terbentuk."}

    # Anti-chasing: harga sudah lari lebih dari 1x lebar range dari tepi.
    dist = (last_close - hi) if side == "long" else (lo - last_close)
    if dist > width:
        return {**base, "state": "stale", "score": 20,
                "reason": f"Harga sudah lari {dist / width:.1f}x lebar opening "
                          f"range dari tepi breakout. Risk jadi tidak sehat; "
                          f"mesin memilih WAIT, jangan FOMO."}

    # Konfirmasi ulang lewat entry timer pipeline /plan (close di luar
    # range searah side) supaya definisi trigger identik dengan /scan.
    state = check_entry(candles, rng, side=side)
    if state["state"] != "triggered":
        return {**base, "state": "invalid", "score": 10,
                "reason": "Entry timer tidak mengonfirmasi breakout "
                          f"({state['state']}). Setup dibatalkan mesin."}

    try:
        plan = build_plan(symbol, side, last_close, rng=rng,
                          candles=candles, target_r=target_r)
    except ValueError:
        return None

    freshness = 20 if bars_since <= 2 else 12 if bars_since <= 6 else 6
    strength = min(15.0, dist / width * 15.0)
    score = int(round(min(95.0, 55 + freshness + strength)))
    return {**base, "state": "triggered", "score": score,
            "entry": plan["entry"], "stop": plan["stop"],
            "target": plan["target"], "rr": plan["rr"],
            "stop_mode": plan["stop_mode"],
            "reason": f"ORB {side}: close 5m break ke {arah} opening range "
                      f"({lo:g}–{hi:g}) {bars_since * 5} menit lalu dan masih "
                      f"bertahan di luar range. Entry di close terakhir, stop "
                      f"di midpoint range, target {target_r:g}R."}


def merge_ai_with_engine(ai_json: Dict, engine: Optional[Dict]) -> Dict:
    """Gabung output Gemini dengan verdict mesin.

    Return {"signal": ai_json_baru, "setup_source": str, "engine": engine}
    - engine None        -> signal apa adanya, sumber "AI" (jalur lama).
    - engine triggered   -> angka setup dari mesin; narasi AI dipertahankan.
    - engine selain itu  -> WAIT dengan alasan mesin; bias AI disebut tapi
                            tidak dieksekusi.
    """
    ai = dict(ai_json or {})
    if engine is None:
        return {"signal": ai, "setup_source": "AI", "engine": None}

    ai_action = str(ai.get("action") or "WAIT").upper()
    ai_reasoning = str(ai.get("reasoning") or "-").strip()

    if engine["state"] == "triggered":
        action = "LONG" if engine["side"] == "long" else "SHORT"
        ai_conf = ai.get("confidence")
        try:
            ai_conf = int(ai_conf)
        except (TypeError, ValueError):
            ai_conf = engine["score"]
        if ai_action == action:
            confidence = round((engine["score"] + ai_conf) / 2)
            note = f"Bias AI searah ({ai_action})."
        elif ai_action == "WAIT":
            confidence = engine["score"] - 5
            note = "AI netral; keputusan dari mesin."
        else:
            confidence = engine["score"] - 15
            note = f"Perhatian: bias AI berlawanan ({ai_action}); " \
                   f"angka setup tetap dari mesin."
        ai.update({
            "action": action,
            "entry": engine["entry"],
            "stopLoss": engine["stop"],
            "takeProfit": engine["target"],
            "rrr": engine["rr"],
            "setup_quality": engine["score"],
            "confidence": max(0, min(100, confidence)),
            "reasoning": f"{engine['reason']} {note} Konteks AI: {ai_reasoning}",
        })
        return {"signal": ai, "setup_source": "mesin day-trade OKX",
                "engine": engine}

    ai.update({
        "action": "WAIT",
        "entry": "N/A", "stopLoss": "N/A", "takeProfit": "N/A",
        "rrr": "N/A", "position_risk_pct": "N/A",
        "risk_score": 0, "risk_label": "N/A",
        "setup_quality": engine["score"],
        "confidence": min(int(ai.get("confidence") or 0)
                          if str(ai.get("confidence") or "").isdigit() else 40, 40),
        "reasoning": f"{engine['reason']} Bias AI: {ai_action} — tidak "
                     f"dieksekusi selama mesin belum memberi setup valid. "
                     f"Konteks AI: {ai_reasoning}",
    })
    return {"signal": ai, "setup_source": "mesin day-trade OKX",
            "engine": engine}
