# bot/trading/sizer.py
"""Position sizer: qty dari max-loss per trade (port trader-budget).

qty = max_loss_usdt / risk_per_unit, dibatasi notional maksimum
(balance * leverage * max_notional_pct) dan dibulatkan ke lot step.
"""
import math
from typing import Dict, Optional


def size_position(plan: Dict, balance_usdt: float, max_loss_usdt: float,
                  leverage: int = 3, max_notional_pct: float = 100.0,
                  min_qty: float = 0.001, qty_step: float = 0.001) -> Optional[Dict]:
    """Return order draft atau None kalau gak muat / gak valid."""
    risk = plan["risk_per_unit"]
    if risk <= 0 or balance_usdt <= 0 or max_loss_usdt <= 0:
        return None
    qty_by_risk = max_loss_usdt / risk
    max_notional = balance_usdt * leverage * (max_notional_pct / 100.0)
    qty_by_notional = max_notional / plan["entry"] if plan["entry"] > 0 else 0
    qty = min(qty_by_risk, qty_by_notional)
    qty = math.floor(qty / qty_step) * qty_step
    if qty < min_qty:
        return None
    notional = qty * plan["entry"]
    loss_at_stop = qty * risk
    return {
        "symbol": plan["symbol"],
        "side": plan["side"],
        "qty": round(qty, 8),
        "entry": plan["entry"],
        "stop": plan["stop"],
        "target": plan["target"],
        "leverage": leverage,
        "notional_usdt": round(notional, 2),
        "loss_at_stop_usdt": round(loss_at_stop, 2),
        "profit_at_target_usdt": round(loss_at_stop * plan["rr"], 2),
    }
