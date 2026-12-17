# bot/trading/state.py
"""Runtime state yang bisa diubah dari panel Telegram (inline buttons).

auto_enabled: kalau False, AutoTrader.tick() langsung return (pause).
Panel toggle mengubah nilai ini tanpa restart bot.
"""
from typing import Dict

runtime: Dict = {
    "auto_enabled": False,   # di-set main.py dari config saat startup
    "loop_running": False,   # True kalau task AutoTrader hidup
}
