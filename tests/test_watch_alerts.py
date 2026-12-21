# tests/test_watch_alerts.py
"""Offline tests watchlist + price alert (DB SQLite temp, tanpa network)."""
import asyncio
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    import aiosqlite  # noqa: F401
    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_stack(db_path):
    config = types.ModuleType("config")
    config.DB_NAME = db_path
    config.ADMIN_ID = 0
    sys.modules["config"] = config

    bot = types.ModuleType("bot")
    bot.__path__ = []
    database_pkg = types.ModuleType("bot.database")
    database_pkg.__path__ = []
    utils_pkg = types.ModuleType("bot.utils")
    utils_pkg.__path__ = []
    services_pkg = types.ModuleType("bot.services")
    services_pkg.__path__ = []
    sys.modules.update({
        "bot": bot, "bot.database": database_pkg,
        "bot.utils": utils_pkg, "bot.services": services_pkg,
    })
    bot.database = database_pkg

    db = _load("bot.database.db", "bot/database/db.py")
    models = _load("bot.database.models", "bot/database/models.py")
    for name in ("add_watch", "remove_watch", "list_watch", "create_alert",
                 "list_alerts", "list_active_alerts", "delete_alert",
                 "mark_alert_triggered", "deactivate_user_alerts"):
        setattr(database_pkg, name, getattr(models, name))
    database_pkg.init_db = db.init_db

    _load("bot.utils.formatters", "bot/utils/formatters.py")
    coingecko = types.ModuleType("bot.services.coingecko")
    coingecko.get_price = None
    sys.modules["bot.services.coingecko"] = coingecko
    alerts = _load("bot.services.price_alerts", "bot/services/price_alerts.py")
    return db, models, alerts


SOL = {"id": "solana", "symbol": "SOL", "name": "Solana"}
BTC = {"id": "bitcoin", "symbol": "BTC", "name": "Bitcoin"}


@unittest.skipUnless(HAS_DEPS, "aiosqlite tidak terinstall")
class TestWatchAlerts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test.db")
        self.db, self.models, self.alerts = _load_stack(self.db_path)
        asyncio.run(self.db.init_db(self.db_path))

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_alert_args(self):
        parse = self.alerts.parse_alert_args
        self.assertEqual(parse("sol > 200"), ("sol", "above", 200.0))
        self.assertEqual(parse("BTC < 90,000"), ("BTC", "below", 90000.0))
        self.assertEqual(parse("eth above 4000.5"), ("eth", "above", 4000.5))
        self.assertIsNone(parse("sol 200"))
        self.assertIsNone(parse("sol > 0"))
        self.assertIsNone(parse(""))

    def test_watchlist_add_list_remove(self):
        async def run():
            m, p = self.models, self.db_path
            self.assertTrue(await m.add_watch(1, 10, SOL, db_path=p))
            self.assertFalse(await m.add_watch(1, 10, SOL, db_path=p))  # duplikat
            self.assertTrue(await m.add_watch(1, 10, BTC, db_path=p))
            self.assertTrue(await m.add_watch(2, 20, SOL, db_path=p))  # user lain
            watch = await m.list_watch(1, db_path=p)
            self.assertEqual([w["symbol"] for w in watch], ["SOL", "BTC"])
            self.assertTrue(await m.remove_watch(1, "solana", db_path=p))
            self.assertFalse(await m.remove_watch(1, "solana", db_path=p))
            self.assertEqual(len(await m.list_watch(1, db_path=p)), 1)
        asyncio.run(run())

    def test_alert_lifecycle_and_trigger(self):
        sent = []

        class FakeBot:
            async def send_message(self, chat_id, text, **kwargs):
                sent.append((chat_id, text))

        async def fake_price(coin_id):
            prices = {"solana": 210.0, "bitcoin": 95000.0}
            return {coin_id: {"usd": prices[coin_id], "usd_24h_change": 5.0}}

        async def run():
            m, p = self.models, self.db_path
            a1 = await m.create_alert(1, 10, SOL, "above", 200, db_path=p)
            a2 = await m.create_alert(1, 10, BTC, "below", 90000, db_path=p)
            self.assertEqual(len(await m.list_alerts(1, db_path=p)), 2)

            # SOL 210 >= 200 terpicu; BTC 95000 belum di bawah 90000.
            # check_alerts_once memakai DB default = db_path dari config stub.
            triggered = await self.alerts.check_alerts_once(
                FakeBot(), price_fn=fake_price)
            self.assertEqual(triggered, 1)
            self.assertEqual(len(sent), 1)
            self.assertIn("SOL", sent[0][1])

            remaining = await m.list_alerts(1, db_path=p)
            self.assertEqual([a["id"] for a in remaining], [a2])

            # Putaran kedua tidak mengirim ulang alert yang sudah bunyi.
            triggered = await self.alerts.check_alerts_once(
                FakeBot(), price_fn=fake_price)
            self.assertEqual(triggered, 0)
            self.assertEqual(len(sent), 1)

            self.assertTrue(await m.delete_alert(1, a2, db_path=p))
            self.assertEqual(await m.list_alerts(1, db_path=p), [])
            self.assertFalse(await m.delete_alert(1, a1, db_path=p))
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
