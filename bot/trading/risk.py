# bot/trading/risk.py
"""Risk gate: WAJIB PASS sebelum order live dikirim (port trader-risk).

Semua limit dibaca dari config env. check_order() return (passed, reasons).
Broker handler TIDAK BOLEH mengirim order kalau passed=False.
"""
from typing import Dict, List, Tuple


def check_order(order: Dict, *, balance_usdt: float,
                max_loss_per_trade: float, daily_loss_limit: float,
                daily_pnl_usdt: float, trades_today: int,
                max_trades_per_day: int, max_leverage: int,
                min_rr: float = 1.0) -> Tuple[bool, List[str]]:
    reasons: List[str] = []

    if order.get("leverage", 1) > max_leverage:
        reasons.append(f"Leverage {order.get('leverage')}x > batas {max_leverage}x")
    loss = order.get("loss_at_stop_usdt", 0)
    if loss > max_loss_per_trade:
        reasons.append(f"Loss di stop ${loss:.2f} > max loss per trade ${max_loss_per_trade:.2f}")
    if daily_pnl_usdt <= -daily_loss_limit:
        reasons.append(f"Daily PnL ${daily_pnl_usdt:.2f} sudah tembus limit -${daily_loss_limit:.2f}")
    if trades_today >= max_trades_per_day:
        reasons.append(f"Sudah {trades_today} trade hari ini (max {max_trades_per_day})")
    notional = order.get("notional_usdt", 0)
    if notional > balance_usdt * order.get("leverage", 1):
        reasons.append(f"Notional ${notional:.2f} > buying power ${balance_usdt * order.get('leverage', 1):.2f}")
    # reward-to-risk minimal
    rr = order.get("rr", 0)
    if rr < min_rr:
        reasons.append(f"R:R {rr:.2f} < minimum {min_rr:.2f}")

    return (len(reasons) == 0, reasons)
