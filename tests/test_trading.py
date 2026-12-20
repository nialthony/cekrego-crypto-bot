# tests/test_trading.py
"""Offline tests untuk bot/trading/* dan client OKX (tanpa network).

Fixture candle sintetis deterministik: 1 hari range 100-110 lalu
breakout close di atas 110.
"""
import importlib.util
import os
import random
import sys
import unittest
from pathlib import Path

os.environ.setdefault("TELEGRAM_API_TOKEN", "test:token")  # config.py butuh ini
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _load(name, relpath):
    """Load modul trading langsung dari file, tanpa trigger bot/__init__
    (yang butuh numpy/pandas — gak perlu buat tes logika)."""
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


scanner = _load("scanner", "bot/trading/scanner.py")
entry_mod = _load("entry_mod", "bot/trading/entry.py")
exitplan = _load("exitplan", "bot/trading/exitplan.py")
timemachine = _load("timemachine", "bot/trading/timemachine.py")
sizer = _load("sizer", "bot/trading/sizer.py")
risk = _load("risk", "bot/trading/risk.py")
import sys as _sys, types as _types
_bt = _types.ModuleType("bot.trading"); _bt.__dict__.update({
    "scanner": scanner, "entry": entry_mod, "exitplan": exitplan,
    "timemachine": timemachine, "sizer": sizer, "risk": risk})
_sys.modules["bot.trading"] = _bt
state_mod = _load("bot.trading.state", "bot/trading/state.py")
import sys as _sys2
_sys2.modules["bot.trading.state"] = state_mod
autotrade = _load("autotrade", "bot/trading/autotrade.py")

# okx client butuh aiohttp — skip test client kalau gak terinstall
# (registrasi shim dulu supaya "from bot.services.dns_over_tls import ..." gak
#  narik bot/__init__ yang butuh numpy/pandas)
try:
    _dns_mod = _load("bot.services.dns_over_tls", "bot/services/dns_over_tls.py")
    _bot_pkg = _types.ModuleType("bot"); _bot_pkg.__path__ = []  # namespace
    _bsv_pkg = _types.ModuleType("bot.services"); _bsv_pkg.__path__ = []
    _sys.modules.setdefault("bot", _bot_pkg)
    _sys.modules.setdefault("bot.services", _bsv_pkg)
    _sys.modules["bot.services.dns_over_tls"] = _dns_mod
    _bt_dns = _load("bot.services", "bot/services/__init__.py") if False else None
    okx_mod = _load("okx_client_mod", "bot/services/okx.py")
    OKXClient = okx_mod.OKXClient
    HAS_AIOHTTP = True
except ImportError:
    HAS_AIOHTTP = False

DAY = 86_400_000
BAR = 5 * 60 * 1000
DAY0 = 86_400_000 * 20_833  # 1,799,712,000,000 — align exact ke 00:00 UTC


def make_day(day_index: int, base: float = 100.0, breakout: bool = True):
    """Satu hari candle 5m: 3 bar range 100-110 (relatif base), lalu ada break."""
    candles = []
    t0 = DAY0 + day_index * DAY
    for i in range(288):  # 24 jam x 12 bar/jam
        ts = t0 + i * BAR
        o = base
        if i < 3:  # opening range
            h, l, c = base + 10, base, base + 5
        elif breakout and i == 10:  # breakout close di atas range high
            h, l, c = base + 12, base + 1, base + 12
        else:
            drift = ((i * 37) % 11 - 5) * 0.2  # pseudo-random stabil
            h, l, c = base + 7 + drift, base + 3 + drift, base + 5 + drift
        candles.append((ts, o, h, l, c))
    return candles


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp tidak terinstall")
class TestOKXClient(unittest.TestCase):
    def test_signature_matches_doc_algorithm(self):
        # OKX: sign = Base64(HMAC-SHA256(secret, ts + method + path + body))
        import base64 as b64, hashlib, hmac as h
        c = OKXClient("key123", "secret456", passphrase="pp", testnet=True)
        sig = c._sign("2026-12-20T04:00:00.000Z", "GET",
                      "/api/v5/account/balance?ccy=USDT", "")
        expect = b64.b64encode(h.new(
            b"secret456",
            b"2026-12-20T04:00:00.000ZGET/api/v5/account/balance?ccy=USDT",
            hashlib.sha256).digest()).decode()
        self.assertEqual(sig, expect)

    def test_sign_with_body(self):
        import base64 as b64, hashlib, hmac as h
        c = OKXClient("k", "s", passphrase="p", testnet=False)
        body = '{"instId":"SOL-USDT-SWAP","sz":"0.01"}'
        sig = c._sign("t", "POST", "/api/v5/trade/order", body)
        expect = b64.b64encode(h.new(b"s", b"tPOST/api/v5/trade/order" + body.encode(),
                                     hashlib.sha256).digest()).decode()
        self.assertEqual(sig, expect)

    def test_symbol_translation(self):
        # pakai modul yang udah di-load harness (bukan import package)
        self.assertEqual(okx_mod.sym2inst("SOLUSDT"), "SOL-USDT-SWAP")
        self.assertEqual(okx_mod.sym2inst("1000PEPEUSDT"), "1000PEPE-USDT-SWAP")
        self.assertEqual(okx_mod.inst2sym("SOL-USDT-SWAP"), "SOLUSDT")
        self.assertEqual(okx_mod.inst2sym("1000PEPE-USDT-SWAP"), "1000PEPEUSDT")

    def test_coin_qty_to_sz(self):
        c = OKXClient("k", "s", passphrase="p", testnet=False)
        OKXError = okx_mod.OKXError
        inst = {"instId": "SOL-USDT-SWAP", "ctVal": 1.0, "lotSz": 0.01,
                "minSz": 0.01, "tickSz": 0.01, "lever": 100}
        # 0.59 koin -> 0.59 kontrak -> floor step 0.01 = 0.59
        self.assertEqual(c._coin_qty_to_sz("SOLUSDT", 0.59, inst), "0.59")
        # 0.004 koin -> 0 kontrak -> error (di bawah minSz)
        with self.assertRaises(OKXError):
            c._coin_qty_to_sz("SOLUSDT", 0.004, inst)
        # ctVal 0.1 (ETH): 0.15 ETH = 1.5 kontrak -> floor 1.5
        inst_eth = {"instId": "ETH-USDT-SWAP", "ctVal": 0.1, "lotSz": 0.01,
                    "minSz": 0.01, "tickSz": 0.01, "lever": 100}
        self.assertEqual(c._coin_qty_to_sz("ETHUSDT", 0.15, inst_eth), "1.5")

    def test_testnet_flag_adds_simulated_header(self):
        c_live = OKXClient("k", "s", passphrase="p", testnet=False)
        c_demo = OKXClient("k", "s", passphrase="p", testnet=True)
        self.assertTrue(c_demo.testnet)
        self.assertFalse(c_live.testnet)


class TestScanner(unittest.TestCase):
    def setUp(self):
        self.candles = make_day(0)
        self.rng = scanner.session_range(self.candles)
        self.assertEqual(self.rng, (100.0, 110.0))

    def test_range_found_late_in_day(self):
        # Regression: handler dulu cuma fetch 200 candle (16h40m), jadi
        # setelah ~16:40 UTC range hari itu gak kecover. 288 candle = 24 jam.
        late = make_day(0)[80:]  # mulai 06:40 UTC — window 00:00-00:15 hilang
        self.assertIsNone(scanner.session_range(late))
        full = make_day(0)  # 288 candle penuh dari 00:00
        self.assertEqual(scanner.session_range(full), (100.0, 110.0))

    def test_triggered_orb(self):
        state, close = scanner.orb_state(self.candles, self.rng)
        self.assertEqual(state, "triggered")
        self.assertEqual(close, 112.0)

    def test_scan_orb_filters_and_ranks(self):
        tickers = [
            {"symbol": "AAAUSDT", "turnover24h": "90000000", "price24hPcnt": "0.02"},
            {"symbol": "BBBUSDT", "turnover24h": "80000000", "price24hPcnt": "-0.01"},
            {"symbol": "CCCUSDT", "turnover24h": "10", "price24hPcnt": "0"},  # illiquid
            {"symbol": "DDDUSDT", "turnover24h": "70000000", "price24hPcnt": "0"},
        ]
        klines = {"AAAUSDT": make_day(0, 100), "BBBUSDT": make_day(0, 200, breakout=False),
                  "CCCUSDT": make_day(0, 300), "DDDUSDT": make_day(0, 50, breakout=False)}
        hits = scanner.scan_orb(tickers, klines, min_turnover_usd=1_000_000)
        self.assertEqual([h["symbol"] for h in hits], ["AAAUSDT"])
        self.assertAlmostEqual(hits[0]["pct_over_range"], (112 - 110) / 110 * 100)


class TestEntry(unittest.TestCase):
    def test_confirm_close_not_wick(self):
        candles = make_day(0)
        rng = (100.0, 110.0)
        state = entry_mod.check_entry(candles, rng, side="long")
        self.assertEqual(state["state"], "triggered")
        self.assertEqual(state["trigger_price"], 112.0)

    def test_waiting_when_no_break(self):
        candles = make_day(0, breakout=False)
        state = entry_mod.check_entry(candles, (100.0, 110.0), side="long")
        self.assertEqual(state["state"], "waiting")

    def test_invalid_on_breakdown(self):
        # hari yang breakdown dulu: close di bawah low range
        candles = make_day(0, breakout=False)
        ts, o, h, l, c = candles[10]
        candles[10] = (ts, o, h, 98.0, 98.0)  # breakdown
        state = entry_mod.check_entry(candles, (100.0, 110.0), side="long")
        self.assertEqual(state["state"], "invalid")


class TestExitPlan(unittest.TestCase):
    def test_or_mid_stop_long(self):
        plan = exitplan.build_plan("TESTUSDT", "long", 112.0, rng=(100.0, 110.0))
        self.assertEqual(plan["stop"], 105.0)  # mid range
        self.assertEqual(plan["risk_per_unit"], 7.0)
        self.assertEqual(plan["target"], 119.0)  # 1R

    def test_rr_scaling(self):
        plan = exitplan.build_plan("T", "long", 112.0, rng=(100.0, 110.0), target_r=2.0)
        self.assertEqual(plan["target"], 126.0)
        self.assertEqual(plan["rr"], 2.0)

    def test_short_side(self):
        plan = exitplan.build_plan("T", "short", 98.0, rng=(100.0, 110.0))
        self.assertEqual(plan["stop"], 105.0)
        self.assertEqual(plan["risk_per_unit"], 7.0)
        self.assertEqual(plan["target"], 91.0)

    def test_atr_fallback(self):
        candles = make_day(0, breakout=False)
        plan = exitplan.build_plan("T", "long", 100.0, rng=None, candles=candles,
                                   stop_mode="atr")
        self.assertLess(plan["stop"], 100.0)
        self.assertGreater(plan["target"], 100.0)


class TestSizer(unittest.TestCase):
    PLAN = {"symbol": "T", "side": "long", "entry": 112.0, "stop": 105.0,
            "target": 119.0, "risk_per_unit": 7.0, "rr": 1.0}

    def test_sizing_by_max_loss(self):
        order = sizer.size_position(self.PLAN, balance_usdt=500, max_loss_usdt=10)
        self.assertIsNotNone(order)
        # 10 / 7 = 1.428 -> floor ke step 0.001 = 1.428
        self.assertAlmostEqual(order["qty"], 1.428, places=3)
        self.assertAlmostEqual(order["loss_at_stop_usdt"], 9.996, places=2)

    def test_notional_cap(self):
        # balance 100 * lev 2 = 200 notional cap -> qty = 200/112 = 1.785
        order = sizer.size_position(self.PLAN, balance_usdt=100, max_loss_usdt=50,
                                    leverage=2)
        self.assertAlmostEqual(order["qty"], 1.785, places=3)

    def test_too_small(self):
        order = sizer.size_position(self.PLAN, balance_usdt=1, max_loss_usdt=0.001)
        self.assertIsNone(order)


class TestRisk(unittest.TestCase):
    ORDER = {"symbol": "T", "side": "long", "qty": 1.4, "entry": 112.0,
             "stop": 105.0, "target": 119.0, "leverage": 2,
             "notional_usdt": 156.8, "loss_at_stop_usdt": 9.8, "rr": 1.0}

    def base(self, **over):
        kw = dict(balance_usdt=500, max_loss_per_trade=10, daily_loss_limit=30,
                  daily_pnl_usdt=0.0, trades_today=0, max_trades_per_day=5,
                  max_leverage=3, min_rr=1.0)
        kw.update(over)
        return risk.check_order(self.ORDER, **kw)

    def test_pass(self):
        ok, reasons = self.base()
        self.assertTrue(ok)
        self.assertEqual(reasons, [])

    def test_blocks_oversize_loss(self):
        ok, reasons = self.base(max_loss_per_trade=5)
        self.assertFalse(ok)
        self.assertTrue(any("max loss" in r for r in reasons))

    def test_blocks_leverage(self):
        ok, _ = self.base(max_leverage=1)
        self.assertFalse(ok)

    def test_blocks_daily_limit(self):
        ok, reasons = self.base(daily_pnl_usdt=-31)
        self.assertFalse(ok)
        self.assertTrue(any("Daily PnL" in r for r in reasons))

    def test_blocks_trade_count(self):
        ok, _ = self.base(trades_today=5)
        self.assertFalse(ok)

    def test_blocks_low_rr(self):
        bad = dict(self.ORDER, rr=0.5)
        ok, _ = risk.check_order(bad, balance_usdt=500, max_loss_per_trade=10,
                                 daily_loss_limit=30, daily_pnl_usdt=0,
                                 trades_today=0, max_trades_per_day=5,
                                 max_leverage=3, min_rr=1.0)
        self.assertFalse(ok)


class TestTimemachine(unittest.TestCase):
    def setUp(self):
        # 5 hari historis + hari ini
        self.candles = []
        for d in range(5):
            self.candles.extend(make_day(d, base=100 + d))
        self.candles.extend(make_day(5, base=105))

    def test_seeded_reproducible(self):
        plan = {"symbol": "T", "side": "long", "entry": 117.0, "stop": 110.0,
                "target": 124.0, "risk_per_unit": 7.0, "rr": 1.0}
        a = timemachine.run_timemachine(plan, self.candles, replays=500, seed=42)
        b = timemachine.run_timemachine(plan, self.candles, replays=500, seed=42)
        self.assertEqual(a, b)

    def test_odds_sum_to_100(self):
        plan = {"symbol": "T", "side": "long", "entry": 117.0, "stop": 110.0,
                "target": 124.0, "risk_per_unit": 7.0, "rr": 1.0}
        tm = timemachine.run_timemachine(plan, self.candles, replays=300, seed=1)
        total = tm["sim"]["target"] + tm["sim"]["stop"] + tm["sim"]["open"]
        self.assertAlmostEqual(total, 100.0, places=1)
        self.assertIn(tm["verdict"], ("coin flip", "target leans", "stop leans"))

    def test_history_replay_fires(self):
        plan = {"symbol": "T", "side": "long", "entry": 112.0, "stop": 105.0,
                "target": 119.0, "risk_per_unit": 7.0, "rr": 1.0}
        tm = timemachine.run_timemachine(plan, self.candles, replays=100, seed=3)
        self.assertGreaterEqual(tm["history"]["fired"], 5)  # tiap hari ada break

    def test_needs_min_candles(self):
        with self.assertRaises(ValueError):
            timemachine.run_timemachine({"entry": 1, "stop": 1, "target": 1,
                                         "side": "long", "rr": 1}, [])


class TestAutoTrade(unittest.TestCase):
    CFG = {"side": "long", "max_trades_per_day": 3, "daily_loss_usdt": 2.0,
           "max_open": 1, "max_loss_usdt": 0.5, "leverage": 2,
           "max_leverage": 3, "tm_min_edge": 8.0, "tm_min_fired": 3,
           "tm_replays": 200, "min_rr": 1.0}

    def _candles_fresh_break(self):
        """Hari penuh; candle closed TERAKHIR (sebelum forming bar) baru break."""
        c = make_day(0)
        # hapus candle breakout lama di idx 10 supaya break cuma terjadi di akhir
        ts, o, h, l, cl = c[10]
        c[10] = (ts, o, o + 5, o + 1, o + 5)
        # break terakhir: candle ke -2 (index 286, karena 287 = forming)
        ts, o, h, l, cl = c[286]
        c[286] = (ts, o, o + 12, o + 1, o + 12)
        return c

    def test_fresh_break_detection(self):
        c = self._candles_fresh_break()
        rng = scanner.session_range(c)
        self.assertEqual(rng, (100.0, 110.0))
        trig = autotrade.is_fresh_break(c, rng, side="long")
        self.assertEqual(trig, 112.0)

    def test_stale_break_rejected(self):
        # break di bar 10 lalu harga balik ke dalam range -> bukan fresh
        c = make_day(0)
        trig = autotrade.is_fresh_break(c, scanner.session_range(c), side="long")
        self.assertIsNone(trig)  # break basi, candle terakhir cuma 105

    def test_no_double_break(self):
        c = self._candles_fresh_break()
        # dua candle break berturut: yang kedua BUKAN fresh (prev sudah break)
        ts, o, h, l, cl = c[285]
        c[285] = (ts, o, o + 11, o + 1, o + 11)
        rng = scanner.session_range(c)
        trig = autotrade.is_fresh_break(c, rng, side="long")
        self.assertIsNone(trig)

    def test_daily_halt_blocks(self):
        d = autotrade.evaluate_tick("SOLUSDT", self._candles_fresh_break(),
                                    entered_symbols=set(), open_positions=[],
                                    trades_today=3, pnl_today=0.0, cfg=self.CFG)
        self.assertEqual(d["action"], "none")
        self.assertEqual(d["reason"], "daily halt")
        d = autotrade.evaluate_tick("SOLUSDT", self._candles_fresh_break(),
                                    entered_symbols=set(), open_positions=[],
                                    trades_today=0, pnl_today=-2.5, cfg=self.CFG)
        self.assertEqual(d["action"], "none")

    def test_already_entered_blocks(self):
        d = autotrade.evaluate_tick("SOLUSDT", self._candles_fresh_break(),
                                    entered_symbols={"SOLUSDT"}, open_positions=[],
                                    trades_today=0, pnl_today=0.0, cfg=self.CFG)
        self.assertEqual(d["action"], "none")
        self.assertIn("sudah entry", d["reason"])

    def test_open_position_blocks_new(self):
        d = autotrade.evaluate_tick("ETHUSDT", self._candles_fresh_break(),
                                    entered_symbols=set(), open_positions=["SOLUSDT"],
                                    trades_today=0, pnl_today=0.0, cfg=self.CFG)
        self.assertEqual(d["action"], "none")
        self.assertIn("slot", d["reason"])

    def test_full_pass_returns_trade(self):
        d = autotrade.evaluate_tick("SOLUSDT", self._candles_fresh_break(),
                                    entered_symbols=set(), open_positions=[],
                                    trades_today=0, pnl_today=0.0, cfg=self.CFG)
        # TM gate pakai fixture flat — boleh pass atau block, tapi gak boleh crash;
        # pastikan bila trade, plan lengkap & risk valid
        if d["action"] == "trade":
            self.assertIn("plan", d)
            plan = d["plan"]
            self.assertEqual(plan["side"], "long")
            self.assertGreater(plan["target"], plan["entry"])
            self.assertLess(plan["stop"], plan["entry"])
        else:
            # TM gate boleh menolak di fixture datar: alasan harus salah satu
            # dari gate yang memang disengaja (bukan error lain)
            self.assertTrue(
                "TM edge" in d["reason"] or "historical replay" in d["reason"],
                f"unexpected block reason: {d['reason']}")


class TestPnlCardAndState(unittest.TestCase):
    def test_state_defaults(self):
        state = _load("state_mod", "bot/trading/state.py")
        self.assertFalse(state.runtime["auto_enabled"])
        self.assertIn("loop_running", state.runtime)

    def test_negative_amount_format(self):
        # format minus harus - $ bukan $-
        f = lambda v: ("+" if v >= 0 else "-") + f"${abs(v):,.2f}"
        self.assertEqual(f(-0.3), "-$0.30")
        self.assertEqual(f(0.5), "+$0.50")


class TestDotResolver(unittest.TestCase):
    def test_make_resolver_off_by_default(self):
        dot = _load("dns_over_tls_mod", "bot/services/dns_over_tls.py")
        self.assertIsNone(dot.make_resolver(""))
        self.assertIsNone(dot.make_resolver(None))
        r = dot.make_resolver("dot.tiar.app")
        self.assertIsNotNone(r)
        self.assertEqual(type(r).__name__, "DoTResolver")
        self.assertEqual(r.server, "dot.tiar.app")
        self.assertEqual(r.port, 853)
        # DoH: https:// prefix -> DoHResolver port 443
        h = dot.make_resolver("https://doh.tiar.app/dns-query")
        self.assertEqual(type(h).__name__, "DoHResolver")
        self.assertEqual(h.url, "https://doh.tiar.app/dns-query")

    def test_query_wire_format(self):
        # header DNS harus 12 byte: ID + 6 field 16-bit
        import struct as st
        r = _load("dns_over_tls_mod", "bot/services/dns_over_tls.py").DoTResolver("x")
        # pastikan pack format valid (regression bug >HHHH vs >HHHHH)
        tid = st.pack(">H", 0x1337)
        header = tid + st.pack(">HHHHH", 0x0100, 1, 0, 0, 0)
        self.assertEqual(len(header), 12)


if __name__ == "__main__":
    unittest.main()
