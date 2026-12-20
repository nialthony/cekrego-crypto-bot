# bot/trading/journal.py
"""Trade journal: setiap order live & hasilnya dicatat ke SQLite.

Tabel `trades`: id, ts, symbol, side, qty, entry, stop, target,
order_id, status (open|closed), pnl_usdt, note.
"""
import time
from typing import Dict, List, Optional

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty REAL NOT NULL,
    entry REAL NOT NULL,
    stop REAL,
    target REAL,
    leverage INTEGER,
    order_id TEXT,
    testnet INTEGER DEFAULT 0,
    status TEXT DEFAULT 'open',
    pnl_usdt REAL,
    note TEXT,
    user_id INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS trade_settings (
    chat_id INTEGER PRIMARY KEY,
    leverage INTEGER DEFAULT 3,
    max_loss_usdt REAL DEFAULT 10.0
);
"""


async def init(db_path: str) -> None:
    async with aiosqlite.connect(db_path) as db:
        await db.executescript(SCHEMA)
        # migrasi: DB lama tanpa kolom user_id
        try:
            await db.execute("ALTER TABLE trades ADD COLUMN user_id INTEGER DEFAULT 0")
        except Exception:
            pass  # kolom udah ada
        await db.commit()


async def log_trade(db_path: str, trade: Dict, user_id: int = 0) -> int:
    async with aiosqlite.connect(db_path) as db:
        cur = await db.execute(
            """INSERT INTO trades (ts, symbol, side, qty, entry, stop, target,
               leverage, order_id, testnet, status, note, user_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                int(time.time()), trade["symbol"], trade["side"], trade["qty"],
                trade["entry"], trade.get("stop"), trade.get("target"),
                trade.get("leverage"), trade.get("order_id"),
                1 if trade.get("testnet") else 0, "open", trade.get("note", ""),
                user_id,
            ),
        )
        await db.commit()
        return cur.lastrowid or 0


async def close_trade(db_path: str, trade_id: int, pnl_usdt: float) -> None:
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "UPDATE trades SET status='closed', pnl_usdt=? WHERE id=?",
            (pnl_usdt, trade_id),
        )
        await db.commit()


async def stats(db_path: str, user_id: Optional[int] = None) -> Dict:
    """Stats journal. user_id=None = global; user_id=N = user itu aja."""
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        where = " WHERE user_id=? " if user_id is not None else " "
        rows = list(await db.execute_fetchall(
            f"SELECT * FROM trades{where}ORDER BY ts DESC LIMIT 500",
            (user_id,) if user_id is not None else ()))
        closed = [r for r in rows if r["status"] == "closed"]
        wins = [r for r in closed if (r["pnl_usdt"] or 0) > 0]
        pnl = sum(r["pnl_usdt"] or 0 for r in closed)
        # daily pnl: hari UTC hari ini
        day_start = int(time.time()) - (int(time.time()) % 86_400)
        today = [r for r in closed if r["ts"] >= day_start]
        return {
            "total": len(rows),
            "open": sum(1 for r in rows if r["status"] == "open"),
            "closed": len(closed),
            "wins": len(wins),
            "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else 0.0,
            "pnl_usdt": round(pnl, 2),
            "pnl_today_usdt": round(sum(r["pnl_usdt"] or 0 for r in today), 2),
            "trades_today": len([r for r in rows if r["ts"] >= day_start]),
            "last": [dict(r) for r in rows[:5]],
        }
