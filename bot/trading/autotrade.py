# bot/trading/autotrade.py
"""Full-auto trading loop: scan -> gate -> order, tanpa tombol konfirmasi.

DESAIN SAFETY (gak bisa dinego):
- Order cuma lewat jalur ini: fresh ORB trigger -> Time Machine gate ->
  sizer -> risk gate -> bracket order (SL/TP native). Gak ada shortcut.
- Satu entry per symbol per hari (halts re-entry setelah sekali jalan).
- Fresh trigger WAJIB: breakout harus di candle 5m yang BARU close,
  biar bot gak kejar breakout basi.
- Daily halt: daily loss limit / max trades -> loop diem sampai 00:00 UTC.
- Max hold: posisi yang lebih lama dari AUTO_MAX_HOLD_MIN di-close
  reduce-only (hindari funding fee & overnight risk).
- SL/TP nempel di engine Zoomex — bot mati pun posisi tetep ketutup.

evaluate_tick() murni stdlib dan dites offline; AutoTrader cuma bungkus
I/O (kline, wallet, order, notifikasi).
"""
import asyncio
import logging
import time
import uuid
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

from bot.trading import entry as entry_mod
from bot.trading import exitplan, risk, scanner, sizer, timemachine
from bot.trading.state import runtime

logger = logging.getLogger(__name__)

Candle = Tuple[int, float, float, float, float]
Notify = Callable[[str], Awaitable[None]]


def is_fresh_break(candles: List[Candle], rng: Tuple[float, float],
                   side: str = "long", drop_last: bool = True) -> Optional[float]:
    """True breakout kalau candle closed TERAKHIR yang baru pertama kali
    close di luar range. Return harga trigger, atau None.

    drop_last: bar terakhir dari API biasanya masih forming — dibuang
    supaya keputusan cuma pakai candle yang udah close penuh.
    """
    lo, hi = rng
    bars = candles[:-1] if drop_last else list(candles)
    if len(bars) < 2:
        return None
    last_ts, last_o, last_h, last_l, last_c = bars[-1]
    prev_c = bars[-2][4]
    if side == "long":
        if last_c > hi and prev_c <= hi:
            return last_c
    else:
        if last_c < lo and prev_c >= lo:
            return last_c
    return None


def evaluate_tick(symbol: str, candles: List[Candle], *,
                  entered_symbols: set, open_positions: List[str],
                  trades_today: int, pnl_today: float,
                  cfg: Dict) -> Dict:
    """Keputusan murni untuk satu symbol. Return dict action:
    action: none | halt | trade, plus alasan.
    """
    max_trades = cfg["max_trades_per_day"]
    if trades_today >= max_trades or pnl_today <= -cfg["daily_loss_usdt"]:
        return {"action": "none", "reason": "daily halt", "symbol": symbol}
    if symbol in entered_symbols:
        return {"action": "none", "reason": "sudah entry hari ini", "symbol": symbol}
    if symbol in open_positions or len(open_positions) >= cfg["max_open"]:
        return {"action": "none", "reason": "slot posisi penuh", "symbol": symbol}

    rng = scanner.session_range(candles)
    if rng is None:
        return {"action": "none", "reason": "range belum ada", "symbol": symbol}

    side = cfg.get("side", "long")
    trig = is_fresh_break(candles, rng, side=side)
    if trig is None:
        return {"action": "none", "reason": "belum ada fresh break", "symbol": symbol}

    plan = exitplan.build_plan(symbol, side, trig, rng=rng, candles=candles)
    # Time Machine gate: simulasi harus jelas condong ke target
    tm = timemachine.run_timemachine(plan, candles,
                                    replays=cfg.get("tm_replays", 2000))
    edge = tm["sim"]["target"] - tm["sim"]["stop"]
    if edge < cfg["tm_min_edge"]:
        return {"action": "none", "reason": f"TM edge {edge:.1f}% < {cfg['tm_min_edge']}%",
                "symbol": symbol}
    if tm["history"]["fired"] < cfg["tm_min_fired"]:
        return {"action": "none", "reason": "historical replay terlalu sedikit",
                "symbol": symbol}

    return {"action": "trade", "plan": plan, "tm": tm, "symbol": symbol,
            "reason": f"fresh {side} break @ {trig}, TM edge {edge:.1f}%"}


def _is_stale(candles: List[Candle], max_age_ms: int) -> bool:
    return not candles or (time.time() * 1000 - candles[-1][0]) > max_age_ms


class AutoTrader:
    """Runner async. Panggil sekali di startup main.py."""

    def __init__(self, make_client: Callable, notify: Notify,
                 cfg: Dict, journal_stats: Callable, log_trade: Callable,
                 db_path: str):
        self._make_client = make_client          # () -> ZoomexClient
        self._notify = notify                    # async fn(str)
        self.cfg = cfg
        self._journal_stats = journal_stats      # async fn(db_path) -> dict
        self._log_trade = log_trade              # async fn(db_path, dict)
        self.db_path = db_path
        self._entered_symbols: set = set()
        self._halt_notified_day = None

    def _reset_if_new_day(self) -> None:
        day = int(time.time()) // 86_400
        if day != self._halt_notified_day:
            self._halt_notified_day = day
            self._entered_symbols = set()

    async def run_forever(self) -> None:
        bar = 5 * 60
        runtime["loop_running"] = True
        logger.info("AutoTrader start: symbols=%s", self.cfg.get("symbols"))
        while True:
            # align ke menit ke-5 + 3s (pastikan candle closed udah rilis)
            now = time.time()
            wait = bar - (now % bar) + 3
            await asyncio.sleep(wait)
            try:
                await self.tick()
            except Exception as e:  # loop gak boleh mati
                logger.exception("AutoTrader tick error: %s", e)
                try:
                    await self._notify(f"⚠️ AutoTrader error (loop lanjut): {e}")
                except Exception:
                    pass

    async def tick(self) -> None:
        cfg = self.cfg
        if not runtime.get("auto_enabled"):
            return  # dipause dari panel Telegram
        self._reset_if_new_day()
        zx = self._make_client()
        try:
            # 1. posisi terbuka: max-hold check
            positions = await zx.get_positions()
            live = [p for p in positions if float(p.get("size") or 0) > 0]
            open_syms: List[str] = []
            for p in live:
                sym = p["symbol"]
                open_syms.append(sym)
                opened = int(p.get("updatedTime") or p.get("createdTime") or 0)
                hold_min = (time.time() * 1000 - opened) / 60_000
                if hold_min > cfg["max_hold_min"]:
                    side = "Sell" if p.get("side", "").lower() == "buy" else "Buy"
                    await zx.place_order(sym, side, str(p["size"]), reduce_only=True)
                    await self._notify(
                        f"⏱ Auto-flat {sym} setelah {hold_min:.0f}m "
                        f"(max {cfg['max_hold_min']}m) — hindari funding/overnight.")
                    open_syms.remove(sym)

            # 2. daily stats dari journal
            st = await self._journal_stats(self.db_path)
            trades_today = st.get("trades_today", 0)
            pnl_today = st.get("pnl_today_usdt", 0.0)
            if trades_today >= cfg["max_trades_per_day"] or pnl_today <= -cfg["daily_loss_usdt"]:
                day = int(time.time()) // 86_400
                if self._halt_notified_day != -day:
                    await self._notify(
                        f"🛑 AutoTrader HALT hari ini: {trades_today} trade, "
                        f"PnL ${pnl_today}. Lanjut besok 00:00 UTC.")
                    self._halt_notified_day = -day
                return

            # 3. saldo (wajib bisa dibaca, sama seperti /trade)
            bal = 0.0
            for w in await zx.get_wallet_balance():
                if w.get("accountType") == "UNIFIED":
                    for c in (w.get("coin") or []):
                        if c.get("coin") == "USDT":
                            bal = float(c.get("walletBalance") or 0)
            if bal <= 0:
                logger.warning("AutoTrader: saldo wallet 0/gagal dibaca, skip tick")
                return

            # 4. evaluasi tiap symbol
            for sym in cfg["symbols"]:
                candles = await zx.get_klines(sym, interval="5", limit=288)
                if _is_stale(candles, max_age_ms=15 * 60_000):
                    continue
                d = evaluate_tick(
                    sym, candles,
                    entered_symbols=self._entered_symbols,
                    open_positions=open_syms,
                    trades_today=trades_today, pnl_today=pnl_today,
                    cfg=cfg,
                )
                if d["action"] != "trade":
                    continue
                plan = d["plan"]
                order = sizer.size_position(plan, bal, cfg["max_loss_usdt"],
                                            leverage=cfg["leverage"])
                if order is None:
                    continue
                passed, reasons = risk.check_order(
                    order, balance_usdt=bal,
                    max_loss_per_trade=cfg["max_loss_usdt"],
                    daily_loss_limit=cfg["daily_loss_usdt"],
                    daily_pnl_usdt=pnl_today,
                    trades_today=trades_today,
                    max_trades_per_day=cfg["max_trades_per_day"],
                    max_leverage=cfg["max_leverage"],
                    min_rr=cfg.get("min_rr", 1.0),
                )
                if not passed:
                    await self._notify(
                        f"🚫 Auto risk-block {sym}: " + "; ".join(reasons))
                    continue
                # 5. kirim (leverage dulu, lalu bracket order)
                await zx.set_leverage(sym, order["leverage"])
                side_api = "Buy" if order["side"] == "long" else "Sell"
                res = await zx.place_order(
                    sym, side_api, str(order["qty"]),
                    take_profit=str(order["target"]),
                    stop_loss=str(order["stop"]),
                    order_link_id=uuid.uuid4().hex[:32],
                )
                await self._log_trade(self.db_path, {
                    **order, "order_id": str(res.get("orderId", "")),
                    "note": "auto",
                })
                self._entered_symbols.add(sym)
                trades_today += 1
                await self._notify(
                    f"🤖 AUTO {sym} {order['side'].upper()} qty={order['qty']} "
                    f"@ ~{order['entry']}\n"
                    f"SL {order['stop']} (max -${order['loss_at_stop_usdt']}) | "
                    f"TP {order['target']} (+${order['profit_at_target_usdt']})\n"
                    f"TM: {d['tm']['sim']} | {d['reason']}")
        finally:
            await zx.close()
